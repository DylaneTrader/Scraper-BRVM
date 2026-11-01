"""Calculs de la page Simulation Portefeuille, isolés de Streamlit.

Un portefeuille simulé (data/portefeuilles.json) garde ses lignes ouvertes
dans `lignes` et ses ventes dans `ventes`. Une vente retire tout ou partie de
la ligne : l'achat des titres vendus ne subsiste que dans la vente
(`date_achat`, `prix_achat`, `quantite`). Le journal le rejoue, sinon la
valeur passée oublie leur coût et la performance est surestimée.

Conventions (celles des skills quant de l'app, brvm-quant) :
- calendrier : les séances publiées de BRVMC ;
- valorisation : dernier cours connu, reporté les jours sans échange ;
- rendements quotidiens simples, écart-type sur n-1, 252 séances par an ;
- performance annualisée sur les jours calendaires (365).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

import lecture_donnees as L
import operations_titres as OT

from .data_loader import HISTORIQUE_SUFFIX, _read_brvm_csv

SEANCES_PAR_AN = 252
PARTICIPATION = 0.20  # part du volume médian qu'on s'autorise à vendre par séance


def seances_brvm(indices_dir: Path) -> pd.DatetimeIndex:
    """Dates publiées de BRVMC, sans les jours ouvrés reportés par utils._load_historique."""
    df = _read_brvm_csv(Path(indices_dir) / f"BRVMC{HISTORIQUE_SUFFIX}")
    return pd.DatetimeIndex(df["Date"].drop_duplicates().sort_values())


def charger_dividendes(dividendes_dir: Path) -> pd.DataFrame:
    """Dividendes datés de data/dividendes/dividendes.csv : un détachement par ligne, montant net par action.

    Seulement ceux que la règle commune retient (``lecture_donnees.dividendes_retenus``, contrôle
    contre les cours de data/actions) : un montant exprimé dans les unités d'avant une division du
    nominal (8 150 FCFA pour un cours de 8 825 FCFA) n'est pas crédité au portefeuille.
    """
    chemin = Path(dividendes_dir) / "dividendes.csv"
    if not chemin.exists():
        return pd.DataFrame(columns=["ticker", "exercice", "date_detachement", "date_paiement", "montant"])
    # net au taux du profil fiscal actif (fiscalite), comme lecture_donnees.dividendes_retenus
    df = L.preparer_dividendes(pd.read_csv(chemin, sep=";", decimal=",", encoding="utf-8-sig"))
    df = pd.DataFrame({
        "ticker": df["Ticker"],
        "exercice": df["Exercice"],
        "date_detachement": df["Date_Detachement"],
        "date_paiement": df["Date_Paiement"],
        "montant": df["Montant_Net_FCFA"],
    })
    # par action au nominal le plus récent, comme les cours et les quantités (operations_titres)
    df = OT.ajuster_dividendes(df, ticker="ticker", date="date_detachement", montants=("montant",))
    df = df.dropna(subset=["date_detachement", "montant"])
    df = df[df["montant"] > 0].drop_duplicates(["ticker", "date_detachement"])
    r = L.dividendes_retenus()
    retenus = set(zip(r["Ticker"], r["Date_Detachement"], r["Montant_Net_FCFA"]))
    df = df[np.array([c in retenus for c in zip(df["ticker"], df["date_detachement"], df["montant"])], dtype=bool)]
    return df.sort_values("date_detachement").reset_index(drop=True)


def lots(pf: dict) -> pd.DataFrame:
    """Chaque achat, avec sa date de sortie : lignes ouvertes (sortie vide) et titres vendus."""
    rows = [(l["ticker"], float(l["quantite"]), l["date_achat"], None) for l in pf.get("lignes", [])]
    rows += [(v["ticker"], float(v["quantite"]), v["date_achat"], v["date_vente"]) for v in pf.get("ventes", [])]
    df = pd.DataFrame(rows, columns=["ticker", "quantite", "date_achat", "date_vente"])
    df["date_achat"] = pd.to_datetime(df["date_achat"])
    df["date_vente"] = pd.to_datetime(df["date_vente"])
    return df


def dividendes_percus(pf: dict, dividendes: pd.DataFrame | None, jusqu_a: pd.Timestamp) -> pd.DataFrame:
    """Dividendes dus au portefeuille : titres achetés avant le détachement, pas vendus avant.

    Acheté le jour du détachement ou après : pas de droit (le titre cote
    ex-dividende). Vendu le jour du détachement ou après : le droit reste acquis.
    Le montant est net d'IRVM (profil fiscal actif, ``fiscalite``) ; il compte au détachement,
    même si le paiement n'est pas encore arrivé (`statut` « à recevoir »).
    """
    colonnes = ["date_detachement", "date_paiement", "ticker", "quantite", "montant_unitaire", "montant", "statut"]
    if dividendes is None or dividendes.empty:
        return pd.DataFrame(columns=colonnes)
    rows = []
    for lot in lots(pf).itertuples():
        d = dividendes[(dividendes["ticker"] == lot.ticker)
                       & (dividendes["date_detachement"] > lot.date_achat)
                       & (dividendes["date_detachement"] <= jusqu_a)]
        if pd.notna(lot.date_vente):
            d = d[d["date_detachement"] <= lot.date_vente]
        for x in d.itertuples():
            paye = pd.notna(x.date_paiement) and x.date_paiement <= jusqu_a
            rows.append((x.date_detachement, x.date_paiement, lot.ticker, lot.quantite, x.montant,
                         lot.quantite * x.montant, "payé" if paye else "à recevoir"))
    df = pd.DataFrame(rows, columns=colonnes)
    if df.empty:
        return df
    return (df.groupby(["date_detachement", "date_paiement", "ticker", "montant_unitaire", "statut"],
                       as_index=False, dropna=False)
              .agg(quantite=("quantite", "sum"), montant=("montant", "sum"))[colonnes]
              .sort_values("date_detachement").reset_index(drop=True))


def journal(pf: dict, dividendes: pd.DataFrame | None = None, jusqu_a: pd.Timestamp | None = None) -> pd.DataFrame:
    """Opérations du portefeuille : quantité et flux de liquidité, frais compris.

    Achats des lignes ouvertes, achats des titres vendus (reconstitués depuis
    la vente, frais au taux du portefeuille), ventes (montant net), et, si
    `dividendes` est donné, dividendes perçus au détachement. `origine` :
    « manuel » (saisi ou transmis par le membre) ou « auto » (décidé par une
    stratégie pilote) ; `motif` : décision à l'origine de l'ordre.
    """
    frais = float(pf.get("frais_courtage_pct", 0)) / 100
    ops = []
    for l in pf.get("lignes", []):
        ops.append((l["date_achat"], l["ticker"], float(l["quantite"]),
                    -(l["quantite"] * l["prix_achat"] + l.get("frais_achat", 0.0)), "achat",
                    l.get("origine", "manuel"), l.get("motif", "")))
    for v in pf.get("ventes", []):
        ops.append((v["date_achat"], v["ticker"], float(v["quantite"]),
                    -v["quantite"] * v["prix_achat"] * (1 + frais), "achat (vendu depuis)",
                    v.get("origine_achat", "manuel"), ""))
        ops.append((v["date_vente"], v["ticker"], -float(v["quantite"]), float(v["montant_net"]), "vente",
                    v.get("origine", "manuel"), v.get("motif", "")))
    if dividendes is not None:
        fin = jusqu_a if jusqu_a is not None else pd.Timestamp.today().normalize()
        for x in dividendes_percus(pf, dividendes, fin).itertuples():
            ops.append((x.date_detachement, x.ticker, 0.0, float(x.montant), "dividende", "", ""))
    j = pd.DataFrame(ops, columns=["date", "ticker", "quantite", "cash", "type", "origine", "motif"])
    j["date"] = pd.to_datetime(j["date"])
    return j.sort_values("date", kind="stable").reset_index(drop=True)


def valeur_quotidienne(pf: dict, cours: pd.DataFrame, seances: pd.DatetimeIndex,
                       dividendes: pd.DataFrame | None = None) -> pd.Series:
    """Valeur totale (liquidités + titres) à chaque séance depuis la première opération.

    `cours` : clôtures, une colonne par titre (historique_actions de utils).
    Une opération datée d'un jour sans séance compte à la séance suivante.
    Avec `dividendes`, le dividende entre en liquidités le jour du détachement,
    quand le cours baisse d'autant : la courbe ne montre pas de fausse perte.
    """
    j = journal(pf, dividendes, seances.max())
    if j.empty:
        return pd.Series(dtype=float)
    fin = max(seances.max(), cours.index.max())
    jours = seances[(seances >= j["date"].min()) & (seances <= fin)]
    if jours.empty:
        return pd.Series(dtype=float)
    pos = jours.searchsorted(j["date"])
    j["jour"] = jours[np.minimum(pos, len(jours) - 1)]
    titres = sorted(j["ticker"].unique())
    px = cours.reindex(columns=titres).ffill().reindex(jours, method="ffill")
    q = (j.pivot_table(index="jour", columns="ticker", values="quantite", aggfunc="sum")
          .reindex(index=jours, columns=titres).fillna(0).cumsum())
    liquidite = float(pf["montant_initial"]) + j.groupby("jour")["cash"].sum().reindex(jours).fillna(0).cumsum()
    return (liquidite + (q * px).sum(axis=1, min_count=0)).rename("valeur")


def mesures(valeurs: pd.Series, montant_initial: float, reference: pd.Series | None = None,
            taux_sans_risque: float = 0.0) -> dict:
    """Performance et risque de la courbe de valeur, base = montant initial.

    Sharpe et Sortino : (moyenne × 252 − taux) / (écart-type × √252) ;
    Sortino sur l'écart-type des seules séances en baisse. VaR : 5e centile des
    rendements d'une séance. Bêta, corrélation et écart de suivi face à la
    référence, sur les mêmes séances.
    """
    v = valeurs.dropna()
    r = v.pct_change().dropna()
    jours = max((v.index[-1] - v.index[0]).days, 1)
    perf = v.iloc[-1] / montant_initial - 1
    std = r.std()
    baisse = r[r < 0].std()
    sommet = v.cummax()
    dd = float(((v - sommet) / sommet).min())
    m = {
        "jours": jours,
        "seances": len(v),
        "perf": perf,
        "perf_annualisee": (1 + perf) ** (365 / jours) - 1,
        "volatilite": std * math.sqrt(SEANCES_PAR_AN) if len(r) > 1 else np.nan,
        "sharpe": (r.mean() * SEANCES_PAR_AN - taux_sans_risque) / (std * math.sqrt(SEANCES_PAR_AN))
        if len(r) > 1 and std > 0 else np.nan,
        "sortino": (r.mean() * SEANCES_PAR_AN - taux_sans_risque) / (baisse * math.sqrt(SEANCES_PAR_AN))
        if (r < 0).sum() > 1 and baisse > 0 else np.nan,
        "var95": float(np.quantile(r, 0.05)) if len(r) >= 20 else np.nan,
        "perte_max": dd,
        "perte_courante": float(v.iloc[-1] / sommet.iloc[-1] - 1),
        "rendements": len(r),
    }
    m["calmar"] = m["perf_annualisee"] / -dd if dd < 0 else np.nan
    if reference is not None:
        b = reference.reindex(v.index).ffill()
        rb = b.pct_change().reindex(r.index)
        ok = rb.notna()
        m["perf_reference"] = b.iloc[-1] / b.dropna().iloc[0] - 1
        if ok.sum() > 20 and rb[ok].var() > 0:
            m["beta"] = float(np.cov(r[ok], rb[ok])[0, 1] / rb[ok].var())
            m["correlation"] = float(np.corrcoef(r[ok], rb[ok])[0, 1])
            m["ecart_suivi"] = float((r[ok] - rb[ok]).std() * math.sqrt(SEANCES_PAR_AN))
        else:
            m["beta"] = m["correlation"] = m["ecart_suivi"] = np.nan
    return m


def contributions(pf: dict, dernier_cours: dict[str, float], dividendes_recus: pd.DataFrame | None = None) -> pd.DataFrame:
    """Gain de chaque titre depuis l'achat, frais d'achat et de vente déduits.

    `latent` : lignes détenues au dernier cours ; `realise` : ventes, net des
    frais d'achat des titres vendus ; `dividendes` : dividendes perçus
    (sortie de `dividendes_percus`) ; `points` : contribution à la
    performance, en points du montant initial.
    """
    frais = float(pf.get("frais_courtage_pct", 0)) / 100
    rows = {}
    vide = {"latent": 0.0, "realise": 0.0, "dividendes": 0.0}
    for l in pf.get("lignes", []):
        c = rows.setdefault(l["ticker"], dict(vide))
        cours = dernier_cours.get(l["ticker"])
        if cours:
            c["latent"] += l["quantite"] * (cours - l["prix_achat"]) - l.get("frais_achat", 0.0)
    for v in pf.get("ventes", []):
        c = rows.setdefault(v["ticker"], dict(vide))
        c["realise"] += v["montant_net"] - v["quantite"] * v["prix_achat"] * (1 + frais)
    if dividendes_recus is not None:
        for x in dividendes_recus.itertuples():
            rows.setdefault(x.ticker, dict(vide))["dividendes"] += x.montant
    df = pd.DataFrame.from_dict(rows, orient="index")
    if df.empty:
        return df
    df["total"] = df["latent"] + df["realise"] + df["dividendes"]
    df["points"] = df["total"] / float(pf["montant_initial"]) * 100
    return df.sort_values("total")


def liquidite_ligne(csv_path: Path, quantite: float, depuis: pd.Timestamp,
                    participation: float = PARTICIPATION) -> dict:
    """Volume médian (titres, séances d'échange depuis `depuis`) et séances pour vendre `quantite`."""
    df = _read_brvm_csv(Path(csv_path))
    vol = df.loc[(df["Date"] >= depuis) & (df["Volume_Titres"] > 0), "Volume_Titres"]
    med = float(vol.median()) if len(vol) else 0.0
    seances = math.ceil(quantite / (participation * med)) if med > 0 else None
    return {"volume_median": med, "seances_sortie": seances}


def seance_execution(csv_path: Path, jour: pd.Timestamp) -> dict | None:
    """Ce qui s'est passé pour le titre à la date d'un ordre, pour juger si l'exécution est réaliste.

    `echange` : le titre a coté ce jour-là ; sinon, `date_cours` est la
    dernière séance d'échange avant. `bas`, `haut` : fourchette du jour ;
    `cloture_veille` : clôture de la séance d'échange précédente, qui fixe la
    limite de ±7,5 % ; `volume` : titres échangés ce jour-là (0 sans échange).
    """
    df = _read_brvm_csv(Path(csv_path)).set_index("Date")
    avant = df[df.index <= pd.Timestamp(jour)]
    if avant.empty:
        return None
    ligne = avant.iloc[-1]
    echange = avant.index[-1] == pd.Timestamp(jour) and ligne["Volume_Titres"] > 0
    veille = avant["Cloture"].iloc[-2] if len(avant) > 1 else np.nan
    return {
        "date_cours": avant.index[-1],
        "echange": bool(echange),
        "cloture": float(ligne["Cloture"]),
        "bas": float(ligne.get("Plus_Bas", np.nan)),
        "haut": float(ligne.get("Plus_Haut", np.nan)),
        "cloture_veille": float(veille),
        "volume": float(ligne["Volume_Titres"]) if echange else 0.0,
    }


def avertissements_ordre(seance: dict | None, prix: float, quantite: int, sens: str = "achat") -> list[str]:
    """Écarts entre l'ordre saisi et ce que le marché permettait ce jour-là. N'empêche rien."""
    if seance is None:
        return ["Aucun cours connu à cette date."]
    msgs = []
    jour = seance["date_cours"].strftime("%d/%m/%Y")
    if not seance["echange"]:
        msgs.append(f"Le titre ne s'est pas échangé ce jour-là : cours de la dernière séance d'échange ({jour}). "
                    f"Un ordre réel aurait attendu la séance suivante.")
    bas, haut, veille = seance["bas"], seance["haut"], seance["cloture_veille"]
    if seance["echange"] and not (np.isnan(bas) or np.isnan(haut)) and not (bas - 1e-9 <= prix <= haut + 1e-9):
        msgs.append(f"Prix hors de la fourchette du {jour} ({bas:,.0f} – {haut:,.0f} FCFA).".replace(",", " "))
    if not np.isnan(veille) and veille > 0 and abs(prix / veille - 1) > 0.075 + 0.005:
        msgs.append(f"Prix à {prix / veille - 1:+.1%} de la clôture précédente : au-delà de la limite de ±7,5 % par séance.")
    if seance["echange"] and seance["volume"] > 0 and quantite > seance["volume"]:
        msgs.append(f"{quantite:,} titres pour {seance['volume']:,.0f} échangés ce jour-là : "
                    f"l'{sens} aurait pris plusieurs séances.".replace(",", " "))
    elif seance["echange"] and seance["volume"] > 0 and quantite > PARTICIPATION * seance["volume"]:
        msgs.append(f"L'ordre représente {quantite / seance['volume']:.0%} du volume du jour : "
                    f"il aurait probablement fait bouger le cours.")
    return msgs


def avertissements_reglement(pf: dict, seances: pd.DatetimeIndex, jour, sens: str, ticker: str,
                             quantite: int, montant: float, delai: int = 2) -> list[str]:
    """Règlement-livraison à J+``delai`` : alerte (sans bloquer) si un achat est financé par des
    ventes pas encore réglées, ou si une vente porte sur des titres pas encore livrés."""
    jour = pd.Timestamp(jour)

    def regle(date) -> pd.Timestamp:
        i = seances.searchsorted(pd.Timestamp(date))
        return seances[min(i + delai, len(seances) - 1)] if len(seances) else pd.Timestamp(date)

    alertes = []
    if sens == "achat":
        attente = sum(v.get("montant_net", 0.0) for v in pf.get("ventes", [])
                      if pd.Timestamp(v["date_vente"]) <= jour < regle(v["date_vente"]))
        if attente > 0 and montant > pf.get("liquidite", 0.0) - attente + 1e-6:
            alertes.append(f"achat financé en partie par des ventes pas encore réglées : {attente:,.0f} FCFA "
                           f"ne seront disponibles qu'à J+{delai} de ces ventes".replace(",", " "))
    else:
        a_recevoir = sum(l["quantite"] for l in pf.get("lignes", [])
                         if l["ticker"] == ticker and pd.Timestamp(l["date_achat"]) <= jour < regle(l["date_achat"]))
        if a_recevoir > 0:
            alertes.append(f"{a_recevoir} titre(s) {ticker.split('.')[0]} achetés il y a moins de {delai} séances "
                           f"ne sont pas encore livrés (J+{delai}) : ils ne peuvent pas être revendus avant")
    return alertes
