"""Contrôle de qualité des données BRVM de l'application (dossier data/), en lecture seule.

Rassemble les contrôles établis en octobre 2026 : fraîcheur des sources, structure des cotations,
ruptures et divisions du nominal (tables OPERATIONS et INTEGREES de operations_titres.py), dividendes
(règle commune de lecture_donnees, conversion au nominal actuel, dates, montants, brut ou net),
fiches société et fondamentaux. Niveaux : `erreur` (donnée fausse que l'application lit, à corriger
à la source), `alerte` (à vérifier), `info` (constat connu ou sans effet sur les calculs).

    .venv/Scripts/python -W ignore controler_donnees.py                       # tout, 5 lignes par contrôle
    .venv/Scripts/python -W ignore controler_donnees.py --section dividendes --detail
    .venv/Scripts/python -W ignore controler_donnees.py --sortie constats.csv   # jamais dans data/

Code de sortie 1 s'il y a au moins une erreur. Aucun accès réseau : la confrontation aux sources se
fait avec comparer_sources.py (brvm.org, Sikafinance) et confronter_cours.py (bulletins de la cote).
"""

from __future__ import annotations

import argparse
import json
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402
import fiscalite as F  # noqa: E402  (IRVM : brut et net selon le profil fiscal)
import lecture_donnees as L  # noqa: E402  (règle des dividendes de l'application)
import operations_titres as OT  # noqa: E402  (divisions du nominal de l'application)

SECTIONS = ("fraicheur", "cotations", "divisions", "dividendes", "fiches")
NIVEAUX = ("erreur", "alerte", "info")

FRAICHEUR_JOURS = 7          # au-delà, une source n'a pas été relue : scraping arrêté ?
SANS_COTATION_JOURS = 30     # titre sans aucune ligne depuis : suspension, radiation ou fichier figé
RETARD_INDICE_SEANCES = 5
ECART_PAIEMENT_JOURS = 15    # détachement et paiement plus éloignés : date douteuse (ONATEL BF 2018 : 33 jours)
VOLUME_MANQUANT_TITRES = 20  # titres au volume nul un même jour, cours qui bougent : volume non publié
TOLERANCE_DIVISION = 0.08    # rupture dont le rapport est à 8 % d'un entier : division probable
RAPPORT_VISIBLE = 1.3        # en deçà, une opération ne se distingue pas d'une séance ordinaire
IRVM_DEPUIS_EXERCICE = 2024  # brvm.org publie le brut des titres ivoiriens (IRVM 12 % ou 10 %)


def _c(section: str, niveau: str, controle: str, objet="", detail="") -> dict:
    return {"section": section, "niveau": niveau, "controle": controle, "objet": str(objet), "detail": str(detail)}


def _jour(x) -> str:
    return "" if pd.isna(x) else f"{pd.Timestamp(x).date()}"


@lru_cache(maxsize=None)
def _brut(chemin: str) -> pd.DataFrame:
    """CSV tel qu'écrit par le scraper : aucune division appliquée, doublons gardés."""
    df = pd.read_csv(chemin, sep=";", decimal=",", encoding="utf-8-sig")
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    for col in df.columns.drop("Date"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _actions() -> dict[str, str]:
    return {t: str(p) for t, p in d._fichiers(str(d.ACTIONS_DIR)).items()}


def _cloture(ticker: str) -> pd.Series:
    df = _brut(_actions()[ticker]).dropna(subset=["Date", "Cloture"])
    return df.drop_duplicates("Date", keep="last").set_index("Date")["Cloture"].sort_index()


# ---------------------------------------------------------------- fraîcheur
def fraicheur(aujourd_hui: pd.Timestamp) -> list[dict]:
    s, out = "fraicheur", []
    jours = d.seances()
    derniere = jours.max()
    out.append(_c(s, "info", "dernière séance lue (BRVMC)", "BRVMC", _jour(derniere)))
    manquees = int(np.busday_count((derniere + pd.Timedelta(days=1)).date(), aujourd_hui.date()))
    if manquees > 1:
        out.append(_c(s, "alerte", "séances ouvrées sans données depuis la dernière séance", "BRVMC",
                      f"{manquees} jours ouvrés entre le {_jour(derniere)} et le {_jour(aujourd_hui)}"))

    for t in d.tickers():
        cl = _cloture(t)
        if cl.empty:
            out.append(_c(s, "alerte", "titre sans aucune cotation", t, "fichier vide : à exclure des listes"))
        elif (derniere - cl.index.max()).days > SANS_COTATION_JOURS:
            out.append(_c(s, "alerte", f"titre sans cotation depuis plus de {SANS_COTATION_JOURS} jours", t,
                          f"dernière ligne le {_jour(cl.index.max())} : suspension ou fichier figé ?"))

    ix = d.indices()
    for code in ix.columns:
        dern = ix[code].last_valid_index()
        retard = len(jours[jours > dern]) if dern is not None else len(jours)
        if retard > RETARD_INDICE_SEANCES:
            out.append(_c(s, "alerte", "indice en retard sur BRVMC", code, f"dernière valeur le {_jour(dern)}, {retard} séances"))

    resume = d.DATA / "resume_scraping.csv"
    if resume.exists():
        r = pd.read_csv(resume, sep=";", decimal=",", encoding="utf-8-sig")
        for _, ligne in r.iterrows():
            dossier = d.ACTIONS_DIR if ligne["Type"] == "Action" else d.INDICES_DIR
            chemin = dossier / f"{str(ligne['Ticker']).replace('.', '_')}_historique.csv"
            if not chemin.exists():
                out.append(_c(s, "alerte", "résumé du scraping sans fichier", ligne["Ticker"], str(chemin.name)))
                continue
            vrai = _brut(str(chemin))["Date"].max()
            if _jour(vrai) != str(ligne["Date_Max"]):
                out.append(_c(s, "alerte", "résumé du scraping différent du fichier", ligne["Ticker"],
                              f"résumé {ligne['Date_Max']}, fichier {_jour(vrai)}"))

    csv = L.dividendes()
    scrape_csv = pd.to_datetime(csv.get("Date_Scraping"), errors="coerce").max() if "Date_Scraping" in csv else pd.NaT
    chemin_json = d.DATA / "dividendes" / "dividendes.json"
    if chemin_json.exists():
        js = json.loads(chemin_json.read_text(encoding="utf-8"))
        scrape_json = pd.to_datetime(js.get("date_scraping"), errors="coerce")
        out.append(_c(s, "info", "dernier scraping des dividendes", "dividendes.csv",
                      f"{_jour(scrape_csv)} ; dividendes.json : {scrape_json}"))
        if pd.notna(scrape_csv) and (aujourd_hui - scrape_csv.normalize()).days > FRAICHEUR_JOURS:
            out.append(_c(s, "alerte", f"dividendes non relus depuis plus de {FRAICHEUR_JOURS} jours", "dividendes.csv",
                          f"dernier scraping {scrape_csv}"))
        # utils.load_data (page d'accueil, Overview) lit le JSON ; lecture_donnees (portefeuilles,
        # stratégies, Performances, ChatBot) lit le CSV : ils doivent dire la même chose.
        cles = ["Ticker", "Exercice", "Date_Detachement", "Montant_Net_FCFA"]
        a = pd.DataFrame(js.get("records", []))
        if set(cles) <= set(a.columns):
            a = a[cles].assign(Exercice=a["Exercice"].astype(str).str.removesuffix(".0"),
                               Date_Detachement=pd.to_datetime(a["Date_Detachement"], errors="coerce"),
                               Montant_Net_FCFA=pd.to_numeric(a["Montant_Net_FCFA"], errors="coerce").round(4))
            b = csv[cles].assign(Exercice=csv["Exercice"].astype(str).str.removesuffix(".0"),
                                 Montant_Net_FCFA=csv["Montant_Net_FCFA"].round(4))
            ecart = a.merge(b, how="outer", indicator=True).query("_merge != 'both'")
            if len(ecart):
                out.append(_c(s, "erreur", "dividendes.json et dividendes.csv différents", "data/dividendes",
                              f"{len(ecart)} lignes d'un seul côté : l'accueil et les portefeuilles divergent"))

    journal = d.DATA / "sources_conformite.json"
    if journal.exists():
        for hote, j in json.loads(journal.read_text(encoding="utf-8")).items():
            le = pd.to_datetime(j.get("controle_le"), errors="coerce", utc=True)
            if pd.notna(le) and (aujourd_hui.tz_localize("UTC") - le).days > FRAICHEUR_JOURS:
                out.append(_c(s, "alerte", f"source non consultée depuis plus de {FRAICHEUR_JOURS} jours", hote, _jour(le)))
            if not j.get("robots_lu"):
                out.append(_c(s, "alerte", "robots.txt non lu", hote, j.get("robots_injoignable") or ""))
            if j.get("urls_refusees"):
                out.append(_c(s, "alerte", "URL refusées par robots.txt", hote, ", ".join(j["urls_refusees"][:3])))

    n = d.nouvelles()
    if len(n):
        dern = pd.Timestamp(n["date_publication"].max()).tz_localize(None)
        if (aujourd_hui - dern).days > FRAICHEUR_JOURS:
            out.append(_c(s, "alerte", f"actualités non relues depuis plus de {FRAICHEUR_JOURS} jours", "news", _jour(dern)))
    return out


# ---------------------------------------------------------------- cotations
def _division_probable(avant: float, apres: float) -> float | None:
    """Rapport entier (≥ 2) dont un saut de cours est proche : division (avant / après) ou regroupement."""
    r = avant / apres
    k = round(r) if r >= 1 else 1 / round(1 / r)
    if (k >= 2 or k <= 0.5) and abs(r / k - 1) < TOLERANCE_DIVISION:
        return k
    return None


def cotations() -> list[dict]:
    s, out = "cotations", []
    calendrier = d.seances()
    lignes_par_jour, volumes_nuls = {}, {}
    for t, chemin in _actions().items():
        df = _brut(chemin)
        if df.empty:
            continue
        dup = df["Date"].duplicated(keep=False)
        if dup.any():
            out.append(_c(s, "erreur", "dates en double", t, f"{int(dup.sum())} lignes, ex. {_jour(df.loc[dup, 'Date'].iloc[0])}"))
        we = df["Date"].dt.dayofweek >= 5
        if we.any():
            out.append(_c(s, "alerte", "date un samedi ou un dimanche", t, _jour(df.loc[we, "Date"].iloc[0])))
        o, h, b, c = (df[k] for k in ("Ouverture", "Plus_Haut", "Plus_Bas", "Cloture"))
        mauvaise = (h < b) | (c > h) | (c < b) | (o > h) | (o < b)
        if mauvaise.any():
            out.append(_c(s, "erreur", "bougie incohérente (plus haut sous plus bas, cours hors bornes)", t,
                          f"{int(mauvaise.sum())} lignes, ex. {_jour(df.loc[mauvaise, 'Date'].iloc[0])}"))
        vide = c.isna() | (c <= 0)
        if vide.any():
            out.append(_c(s, "erreur", "clôture manquante ou nulle", t, f"{int(vide.sum())} lignes"))
        for jour in df["Date"].dropna():
            lignes_par_jour[jour] = lignes_par_jour.get(jour, 0) + 1
        bouge = df["Cloture"].diff().ne(0)
        for jour in df.loc[(df["Volume_Titres"].fillna(0) <= 0) & bouge, "Date"]:
            volumes_nuls[jour] = volumes_nuls.get(jour, 0) + 1

    for jour, n in sorted(volumes_nuls.items()):
        if n >= VOLUME_MANQUANT_TITRES:
            out.append(_c(s, "info", "volume nul sur toute la cote, cours qui bougent (volume non publié)", _jour(jour),
                          f"{n} titres : exclure la date des moyennes de volume"))
    jours_titres = pd.DatetimeIndex(sorted(lignes_par_jour))
    for jour in calendrier.difference(jours_titres):
        if jour >= jours_titres.min():
            out.append(_c(s, "info", "séance BRVMC sans aucune ligne d'action", _jour(jour), "laisser le trou"))
    for jour in jours_titres.difference(calendrier):
        out.append(_c(s, "info", "lignes d'actions un jour sans BRVMC", _jour(jour),
                      f"{lignes_par_jour[jour]} titres ; absente de d.seances(), gardée par d.cours()"))

    an = d.anomalies()
    for t, g in an[an["type"] == "aller-retour"].groupby("ticker"):
        out.append(_c(s, "alerte", "allers-retours (erreur de saisie probable)", t, f"{_periode(g['date'])} : ne pas traverser"))
    for _, r in an[an["type"] == "détachement"].iterrows():
        out.append(_c(s, "info", "baisse expliquée par un dividende retenu", r["ticker"],
                      f"{_jour(r['date'])} : {r['variation']:+.1%}"))
    ruptures = an[an["type"] == "rupture"].copy()
    ruptures["division"] = [_division_probable(a, c) for a, c in zip(ruptures["avant"], ruptures["cours"])]
    for t, g in ruptures[ruptures["division"].notna()].groupby("ticker"):
        rapports = ", ".join(f"{k:g}" if k >= 1 else f"1/{round(1 / k)}" for k in sorted(g["division"].unique()))
        out.append(_c(s, "alerte", "ruptures au rapport d'une division (opération non déclarée ?)", t,
                      f"{_periode(g['date'])}, rapport {rapports} : chercher l'avis BRVM ; une seule rupture durable "
                      f"va dans OPERATIONS, des sauts qui alternent mêlent deux nominaux"))
    for _, r in ruptures[ruptures["division"].isna()].iterrows():
        out.append(_c(s, "alerte", "rupture inexpliquée", r["ticker"],
                      f"{_jour(r['date'])} : {r['variation']:+.1%} ({r['avant']:g} puis {r['cours']:g})"))
    return out


def _periode(dates: pd.Series) -> str:
    a, b = _jour(dates.min()), _jour(dates.max())
    return f"1 le {a}" if len(dates) == 1 else f"{len(dates)} du {a} au {b}"


# ---------------------------------------------------------------- divisions du nominal
def divisions(aujourd_hui: pd.Timestamp) -> list[dict]:
    s, out = "divisions", []
    commun = {op.cle for op in OT.OPERATIONS} & {op.cle for op in OT.INTEGREES}
    for cle in sorted(commun):
        out.append(_c(s, "erreur", "opération à la fois dans OPERATIONS et INTEGREES", cle,
                      "appliquée au chargement alors que les cours l'intègrent déjà"))

    lissees, invisibles = 0, 0
    for op in OT.INTEGREES:
        if op.ticker not in _actions():
            out.append(_c(s, "alerte", "opération intégrée d'un titre sans fichier de cours", op.cle, op.source))
            continue
        if max(op.rapport, 1 / op.rapport) < RAPPORT_VISIBLE:
            invisibles += 1
            continue
        cl = _cloture(op.ticker)
        avant, apres = cl[cl.index < op.date], cl[cl.index >= op.date]
        if avant.empty or apres.empty:
            out.append(_c(s, "info", "opération intégrée invérifiable : pas de cours de part et d'autre", op.cle,
                          f"cours du {_jour(cl.index.min())} au {_jour(cl.index.max())}"))
            continue
        saut = float(np.log(apres.iloc[0] / avant.iloc[-1]))
        attendu = -float(np.log(op.rapport))
        if abs(saut - attendu) < abs(saut):
            out.append(_c(s, "erreur", "opération INTEGREES visible dans les cours (non lissée)", op.cle,
                          f"{avant.iloc[-1]:g} le {_jour(avant.index[-1])} puis {apres.iloc[0]:g} le {_jour(apres.index[0])} : "
                          f"la déplacer dans OPERATIONS"))
        else:
            lissees += 1
    out.append(_c(s, "info", "opérations INTEGREES lissées dans l'historique des cours", "INTEGREES",
                  f"{lissees} contrôlées ; {invisibles} de rapport trop faible pour se voir"))

    actives = {op.cle: debut for op, debut in OT.actives(d.ACTIONS_DIR)}
    for op in OT.OPERATIONS:
        if op.cle in actives:
            out.append(_c(s, "info", "division appliquée au chargement", op.cle,
                          f"première séance au nouveau nominal : {_jour(actives[op.cle])}"))
        elif op.date > aujourd_hui:
            out.append(_c(s, "info", "division à venir", op.cle, f"annoncée pour le {_jour(op.date)} : rien d'ajusté d'ici là"))
        elif aujourd_hui > op.date + OT.FENETRE_APRES:
            out.append(_c(s, "alerte", "division annoncée, jamais vue dans les cours", op.cle,
                          "reportée, annulée, ou historique déjà réajusté par Sikafinance ?"))
        else:
            out.append(_c(s, "info", "division en attente de sa première séance", op.cle, f"annoncée pour le {_jour(op.date)}"))
    return out


# ---------------------------------------------------------------- dividendes
def _baisse_probable(ticker: str, paiement, montant) -> str:
    """Piste pour une date de détachement douteuse : la séance de plus forte baisse dans les 12 jours
    qui précèdent le paiement (le détachement précède le paiement de quelques séances)."""
    if pd.isna(paiement) or ticker not in _actions():
        return ""
    cl = _cloture(ticker)
    var = cl.pct_change()[(cl.index > paiement - pd.Timedelta(days=12)) & (cl.index <= paiement)]
    if var.dropna().empty:
        return ""
    jour = var.idxmin()
    veille = cl[cl.index < jour].iloc[-1]
    part = f", dividende {montant / veille:.1%} du cours" if pd.notna(montant) else ""
    return f" ; plus forte baisse avant le paiement : {_jour(jour)} ({var[jour]:+.1%}{part})"


def dividendes(aujourd_hui: pd.Timestamp) -> list[dict]:
    s, out = "dividendes", []
    dv = L.dividendes()
    dv["Exercice"] = dv["Exercice"].astype(str).str.removesuffix(".0")
    if "Origine_Montant" in dv.columns:          # montant publié par la BRVM ou corrigé : au nominal de l'époque
        brvm = dv["Origine_Montant"].fillna("").isin(("brvm.org", "correction"))
    else:
        brvm = dv["Sources"].fillna("").str.contains("brvm.org") if "Sources" in dv else pd.Series(False, index=dv.index)

    def nom(r) -> str:
        return f"{r['Ticker']} {r['Exercice']}"

    if "Nature_Montant" not in dv.columns:
        out.append(_c(s, "alerte", "fichier pas encore régénéré par le scraper corrigé", "dividendes.csv",
                      "montants d'avant les divisions non convertis, bruts ivoiriens crédités bruts, dates manquantes "
                      "et corrections absentes : relancer le scraping (dividendes_only)"))
    else:
        publie = dv["Montant_Publie_FCFA"]
        jour = dv["Date_Detachement"].fillna(dv["Date_Paiement"])
        attendu = pd.Series([OT.rapport_integre(t, j) if b else 1.0 for t, j, b in zip(dv["Ticker"], jour, brvm)],
                            index=dv.index)
        net = (publie / attendu).where(dv["Nature_Montant"] != "brut", F.net(publie / attendu))
        faux = brvm & publie.notna() & (((dv["Rapport_Division"] - attendu).abs() > 1e-9)
                                        | ((dv["Montant_Net_FCFA"] - net).abs() > 1e-3))
        for _, r in dv[faux].iterrows():
            out.append(_c(s, "erreur", "montant pas au nominal actuel de la table INTEGREES", nom(r),
                          f"publié {r['Montant_Publie_FCFA']:g}, rapport {r['Rapport_Division']:g} au lieu de "
                          f"{attendu[r.name]:g} : relancer le scraping"))
        convertis = int((dv["Rapport_Division"] != 1).sum())
        out.append(_c(s, "info", "montants ramenés au nominal actuel par le scraper", "dividendes.csv",
                      f"{convertis} lignes (montant publié dans Montant_Publie_FCFA)"))
        bruts = dv["Nature_Montant"] == "brut"
        profil, taux = F.actif()
        out.append(_c(s, "info", "montants publiés bruts, crédités nets d'IRVM", f"{int(bruts.sum())} lignes",
                      f"net au taux du profil fiscal ({profil}, {taux:g} % ici ; taux réglés par l'administrateur, "
                      f"profil choisi par chaque membre)"))
        sans_correction = dv["Correction"].fillna("").eq("") if "Correction" in dv.columns else True
        anormal = (brvm & ~bruts & dv["Ticker"].str.endswith(".ci") & sans_correction
                   & pd.to_numeric(dv["Exercice"], errors="coerce").ge(IRVM_DEPUIS_EXERCICE))
        for _, r in dv[anormal].iterrows():
            out.append(_c(s, "alerte", "dividende ivoirien récent de brvm.org traité comme net", nom(r),
                          f"{r['Montant_Publie_FCFA']:g} FCFA : brut attendu, à confirmer par l'avis"))
        if "Detachement_Estime" in dv.columns:
            estimees = dv[dv["Detachement_Estime"]]
            out.append(_c(s, "info", "dates de détachement estimées (2 séances avant le paiement)",
                          f"{len(estimees)} lignes", ", ".join(estimees["Ticker"] + " " + estimees["Exercice"])[:160]))
        if "Correction" in dv.columns:
            corrigees = dv[dv["Correction"].fillna("") != ""]
            out.append(_c(s, "info", "corrections vérifiées appliquées (scraper/corrections_dividendes.csv)",
                          f"{len(corrigees)} lignes", ", ".join(corrigees["Ticker"] + " " + corrigees["Exercice"])))

    ct = L.dividendes_controles()
    ecartes = ct[ct["part_du_cours"].notna() & ~ct["retenu"]]
    out.append(_c(s, "info", "règle commune (lecture_donnees)", "retenus",
                  f"{int(ct['retenu'].sum())} retenus, {len(ecartes)} écartés"))
    for _, r in ecartes.iterrows():
        ecart = (r["Date_Paiement"] - r["Date_Detachement"]).days if pd.notna(r["Date_Paiement"]) else None
        piste = ("date de détachement douteuse" + _baisse_probable(r["Ticker"], r["Date_Paiement"], r["Montant_Net_FCFA"])
                 if ecart is not None and ecart > ECART_PAIEMENT_JOURS
                 else "montant d'avant une division ?" if r["part_du_cours"] >= 0.5 else "à vérifier")
        out.append(_c(s, "alerte", "dividende écarté par la règle (non crédité)", f"{r['Ticker']} {_jour(r['Date_Detachement'])}",
                      f"{r['Montant_Net_FCFA']:g} FCFA, {r['part_du_cours']:.0%} du cours, baisse {r['baisse_du_jour']:.1%} "
                      f"le {_jour(r['date_baisse'])} : {piste}"))

    sans_date = dv[dv["Date_Detachement"].isna() & dv["Montant_Net_FCFA"].notna()]
    premiere = {t: _cloture(t).index.min() for t in sans_date["Ticker"].unique() if t in _actions()}
    for _, r in sans_date.iterrows():
        cote = premiere.get(r["Ticker"])
        annee = int(r["Exercice"]) + 1 if r["Exercice"].isdigit() else None
        if cote is None or pd.isna(cote) or (annee is not None and annee < cote.year):
            out.append(_c(s, "info", "dividende d'avant la première cotation, sans date", nom(r),
                          f"{r['Montant_Net_FCFA']:g} FCFA ; cotation depuis le {_jour(cote) or 'jamais'}"))
            continue
        if annee is not None and annee >= aujourd_hui.year and pd.isna(r["Date_Paiement"]):
            out.append(_c(s, "info", "dividende annoncé, dates pas encore publiées", nom(r),
                          f"{r['Montant_Net_FCFA']:g} FCFA (Sikafinance)"))
            continue
        out.append(_c(s, "alerte", "montant sans date de détachement (ignoré des portefeuilles)", nom(r),
                      f"{r['Montant_Net_FCFA']:g} FCFA, paiement {_jour(r['Date_Paiement']) or 'inconnu'}"))
    sans_montant = dv[dv["Date_Detachement"].notna() & dv["Montant_Net_FCFA"].isna()]
    for _, r in sans_montant.iterrows():
        out.append(_c(s, "alerte", "détachement sans montant lisible", nom(r), f"détachement {_jour(r['Date_Detachement'])}"))
    for _, r in dv[dv["Montant_Net_FCFA"] <= 0].iterrows():
        out.append(_c(s, "erreur", "montant nul ou négatif", nom(r), f"{r['Montant_Net_FCFA']:g}"))

    datees = dv.dropna(subset=["Date_Detachement", "Date_Paiement"])
    ecart = (datees["Date_Paiement"] - datees["Date_Detachement"]).dt.days

    def dates(r) -> str:
        return (f"détachement {_jour(r['Date_Detachement'])}, paiement {_jour(r['Date_Paiement'])}"
                f"{_baisse_probable(r['Ticker'], r['Date_Paiement'], r['Montant_Net_FCFA'])}")

    for _, r in datees[ecart < 0].iterrows():
        out.append(_c(s, "erreur", "détachement après le paiement", nom(r), dates(r)))
    for _, r in datees[ecart > ECART_PAIEMENT_JOURS].iterrows():
        out.append(_c(s, "alerte", f"détachement plus de {ECART_PAIEMENT_JOURS} jours avant le paiement", nom(r), dates(r)))
    seances = d.seances()
    passe = dv["Date_Detachement"].notna() & (dv["Date_Detachement"] <= seances.max())
    for _, r in dv[passe & ~dv["Date_Detachement"].isin(seances)].iterrows():
        we = r["Date_Detachement"].dayofweek >= 5
        out.append(_c(s, "alerte" if we else "info", "détachement un jour sans séance", nom(r),
                      f"{_jour(r['Date_Detachement'])}{' (week-end)' if we else ' (férié ?)'}"
                      f"{_baisse_probable(r['Ticker'], r['Date_Paiement'], r['Montant_Net_FCFA']) if we else ''}"))

    doublons = dv.dropna(subset=["Date_Detachement"]).duplicated(["Ticker", "Date_Detachement"], keep=False)
    for (t, j), g in dv.dropna(subset=["Date_Detachement"])[doublons].groupby(["Ticker", "Date_Detachement"]):
        out.append(_c(s, "alerte", "deux dividendes le même jour", f"{t} {_jour(j)}",
                      f"exercices {', '.join(g['Exercice'])} : doublon ou exercice mal étiqueté"))
    for t, g in dv.groupby("Ticker"):
        annees = sorted({int(e) for e in g["Exercice"] if e.isdigit()})
        trous = sorted(set(range(annees[0], annees[-1] + 1)) - set(annees)) if annees else []
        if trous:
            out.append(_c(s, "info", "exercice sans dividende entre deux exercices versés", t,
                          f"{', '.join(map(str, trous))} : année sans dividende, ou exercice mal étiqueté par brvm.org"))

    if "Statut" in dv.columns:
        perime = dv[(dv["Statut"] == "A venir") & (dv["Date_Detachement"] < aujourd_hui.normalize())]
        for _, r in perime.iterrows():
            out.append(_c(s, "info", "statut « A venir » dépassé (recalculé au prochain scraping)", nom(r),
                          f"détachement {_jour(r['Date_Detachement'])}"))

    if "Nature_Montant" not in dv.columns:
        brut = dv[brvm & dv["Ticker"].str.endswith(".ci") & dv["Montant_Net_FCFA"].notna()
                  & pd.to_numeric(dv["Exercice"], errors="coerce").ge(IRVM_DEPUIS_EXERCICE)]
        if len(brut):
            out.append(_c(s, "alerte", "montants ivoiriens de brvm.org crédités bruts (fichier pas régénéré)",
                          "dividendes.csv", f"{len(brut)} lignes d'exercices {IRVM_DEPUIS_EXERCICE} et suivants, "
                          f"crédités 13,6 % au-dessus du net d'un particulier jusqu'au prochain scraping"))

    if "Avis_URL" in dv.columns:
        avec_avis = dv[dv["Avis_URL"].fillna("").str.len() > 0]
        chemins = avec_avis.get("Avis_Path", pd.Series("", index=avec_avis.index)).fillna("")
        manquants = [nom(r) for (_, r), p in zip(avec_avis.iterrows(), chemins)
                     if not p or not (d.RACINE / p).exists()]
        if manquants:
            out.append(_c(s, "info", "avis BRVM non téléchargés dans data/avis_dividendes", f"{len(manquants)} lignes",
                          ", ".join(manquants[:8])))
    return out


# ---------------------------------------------------------------- fiches
def fiches() -> list[dict]:
    s, out = "fiches", []
    titres = set(d.tickers())
    for t in sorted(titres):
        base = t.replace(".", "_")
        fiche = d.SOCIETES_DIR / f"{base}_societe.json"
        if not fiche.exists():
            out.append(_c(s, "alerte", "fiche société absente", t, fiche.name))
        else:
            info = json.loads(fiche.read_text(encoding="utf-8"))
            nombre = d._nombre(info.get("Nombre_Actions") or info.get("Nombre de titres"))
            if not nombre or pd.isna(nombre) or nombre <= 0:
                out.append(_c(s, "alerte", "nombre d'actions absent de la fiche", t, "capitalisation et plafonds faux"))
            for champ in ("ISIN", "Secteur", "Nom"):
                if not info.get(champ):
                    out.append(_c(s, "info", f"{champ} absent de la fiche", t))
        fond = d.FONDAMENTAUX_DIR / f"{base}_fondamentaux.json"
        if not fond.exists():
            out.append(_c(s, "info", "fondamentaux absents", t, fond.name))
    for dossier, suffixe in ((d.SOCIETES_DIR, "_societe.json"), (d.FONDAMENTAUX_DIR, "_fondamentaux.json")):
        for p in sorted(dossier.glob(f"*{suffixe}")):
            t = p.name.removesuffix(suffixe).replace("_", ".", 1)
            if t not in titres:
                out.append(_c(s, "info", "fiche d'un titre sans fichier de cours", t, f"{dossier.name}/{p.name}"))
    return out


# ---------------------------------------------------------------- ensemble
def controler(sections=SECTIONS, aujourd_hui=None) -> pd.DataFrame:
    """Tous les constats des sections demandées, du plus grave au moins grave."""
    jour = pd.Timestamp(aujourd_hui or pd.Timestamp.now(tz="UTC").tz_localize(None)).normalize()
    lignes = []
    for section in sections:
        f = {"fraicheur": fraicheur, "divisions": divisions, "dividendes": dividendes}.get(section)
        lignes += f(jour) if f else {"cotations": cotations, "fiches": fiches}[section]()
    df = pd.DataFrame(lignes, columns=["section", "niveau", "controle", "objet", "detail"])
    df["_rang"] = df["section"].map(SECTIONS.index) * 10 + df["niveau"].map(NIVEAUX.index)
    return df.sort_values("_rang", kind="stable").drop(columns="_rang").reset_index(drop=True)


def afficher(df: pd.DataFrame, detail: bool, n: int = 5) -> None:
    """Constats par section, puis par contrôle ; ``n`` lignes par contrôle sans ``detail``."""
    for section in df["section"].unique():
        sous = df[df["section"] == section]
        print(f"\n== {section}")
        for (niveau, controle), g in sous.groupby(["niveau", "controle"], sort=False):
            print(f"  [{niveau}] {controle} : {len(g)}")
            for _, r in (g if detail else g.head(n)).iterrows():
                print(f"      {r['objet']}  {r['detail']}".rstrip())
            if not detail and len(g) > n:
                print(f"      ... et {len(g) - n} autres (--detail)")
    compte = df["niveau"].value_counts()
    print(f"\nDonnées : {d.DATA} ; dernière séance lue : {d.seances().max().date()}")
    print("Constats : " + ", ".join(f"{compte.get(n, 0)} {n}" + ("s" if compte.get(n, 0) > 1 else "") for n in NIVEAUX))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--section", nargs="*", choices=SECTIONS, help="sections à contrôler (toutes si vide)")
    parser.add_argument("--detail", action="store_true", help="toutes les lignes de chaque contrôle")
    parser.add_argument("--sortie", help="CSV des constats (hors de data/)")
    parser.add_argument("--aujourdhui", help="date du contrôle (AAAA-MM-JJ), par défaut aujourd'hui")
    args = parser.parse_args()

    df = controler(args.section or SECTIONS, args.aujourdhui)
    afficher(df, args.detail)
    if args.sortie:
        sortie = Path(args.sortie).resolve()
        if d.DATA.resolve() in sortie.parents:
            sys.exit("Refusé : la skill n'écrit jamais dans data/.")
        df.to_csv(sortie, index=False, sep=";", encoding="utf-8-sig")
        print(f"Constats écrits dans {sortie}")
    sys.exit(1 if (df["niveau"] == "erreur").any() else 0)


if __name__ == "__main__":
    main()
