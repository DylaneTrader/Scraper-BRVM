"""Accès en lecture seule aux données de BRVM app, pour toutes les skills quant.

Source unique : le dossier `data/` du dépôt BRVM app (CSV `;` et décimale `,`,
fiches JSON), mis à jour par les scrapers de l'application. Aucune base, aucun
serveur. La règle des cours figés et le seuil d'illiquidité viennent de
`quant/data_loader.py` de l'application, le contrôle des dividendes de
`lecture_donnees.py`, importés tels quels.

    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
    import donnees as d

Conventions :
- calendrier des séances : les dates publiées de BRVMC (`seances()`) ;
- jour sans échange : ligne absente du CSV du titre (ou volume nul) ;
- `cours()` reporte la dernière clôture les jours sans échange ; `echanges()`
  dit quels jours le titre s'est réellement échangé ; `rendements()` ne donne
  un rendement que les jours d'échange (il couvre toute l'absence qui précède) ;
- dividendes : `dividendes()` les rend tels que publiés, avec le verdict de la
  règle de l'application (`retenu`) ; tout calcul qui crédite un dividende
  (cours ajustés, rendement, baisse expliquée) lit `dividendes_retenus()`.

Le dépôt est trouvé à partir de ce fichier
(`<dépôt>/.claude/skills/brvm-quant/scripts/`, BRVM app ou Scraper-BRVM), ou par
la variable d'environnement BRVM_APP_DIR. Dans Scraper-BRVM, il n'y a ni
portefeuilles simulés ni stratégies enregistrées : `portefeuilles()` et
`strategies()` rendent un dictionnaire vide.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

for _flux in (sys.stdout, sys.stderr):  # console Windows : accents lisibles
    if hasattr(_flux, "reconfigure") and (_flux.encoding or "").lower() != "utf-8":
        _flux.reconfigure(encoding="utf-8")

RACINE = Path(os.environ.get("BRVM_APP_DIR") or Path(__file__).resolve().parents[4])
DATA = RACINE / "data"
ACTIONS_DIR = DATA / "actions"
INDICES_DIR = DATA / "indices"
SOCIETES_DIR = DATA / "societes"
FONDAMENTAUX_DIR = DATA / "fondamentaux"

if not ACTIONS_DIR.exists():
    raise FileNotFoundError(f"Données BRVM introuvables : {ACTIONS_DIR} (régler BRVM_APP_DIR)")

sys.path.insert(0, str(RACINE))
from quant import data_loader as _dl  # noqa: E402  (règle de l'application, jamais recopiée)
import lecture_donnees as _lecture  # noqa: E402  (règle des dividendes de l'application, jamais recopiée)
import operations_titres as _ot  # noqa: E402  (divisions du nominal : la table de l'application)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mesures  # noqa: E402,F401  (d.mesures.*)

# ---------------------------------------------------------------- constantes
SEANCES_PAR_AN = 252
FRAIS_ALLER = 0.01  # par ordre : frais de courtage par défaut des portefeuilles simulés de l'app
TAUX_SANS_RISQUE = 0.03  # annuel, celui de quant/portfolio.py
LIMITE_VARIATION = 0.075  # variation maximale d'une séance, à la hausse comme à la baisse
SEUIL_ANOMALIE = 0.40  # variation d'une séance d'échange à la suivante au-delà : anomalie
RETOUR_ALLER_RETOUR = 0.10  # revenu à moins de 10 % du niveau d'avant : aller-retour
COURS_FIGE_SEANCES = _dl.DEFAULT_FLAT_STREAK  # figé au-delà de 3 clôtures égales (data_loader)
PART_ILLIQUIDE_MAX = _dl.MAX_ILLIQUID_RATIO  # 40 % : au-delà, titre écarté de univers()
DIVIDENDE_MAX = _lecture.DIVIDENDE_MAX  # 15 % du cours de la veille : au-delà, un dividende n'est retenu...
CONFIRMATION = _lecture.CONFIRMATION  # ... que si le cours a baissé d'au moins 60 % de son montant
PLAFOND_EMETTEUR = 0.15  # Instruction n° 66/CREPMF/2021, art. 41
PLAFOND_EMETTEUR_DEROGATION = 0.20  # titre de plus de 10 % de l'indice
POIDS_INDICE_DEROGATION = 0.10
PLAFOND_CUMUL_DEROGATION = 0.50  # somme des lignes au-delà de 15 %

_COLONNES = {
    "Date": "date", "Ouverture": "ouverture", "Plus_Haut": "plus_haut", "Plus_Bas": "plus_bas",
    "Cloture": "cloture", "Volume_Titres": "volume_titres", "Volume_FCFA": "volume_fcfa",
    "Variation_Pct": "variation_pct",
}
_OHLC = ["ouverture", "plus_haut", "plus_bas", "cloture"]


# ---------------------------------------------------------------- lecture brute
def _code_fichier(chemin: Path) -> str:
    """Même reconstruction que utils._ticker_from_filename : SGBC_ci -> SGBC.ci, BRVM_CB -> BRVM-CB."""
    stem = chemin.name.replace(_dl.HISTORIQUE_SUFFIX, "")
    morceaux = stem.rsplit("_", 1)
    if len(morceaux) == 2 and morceaux[1].islower() and len(morceaux[1]) <= 3:
        return f"{morceaux[0]}.{morceaux[1]}"
    return stem.replace("_", "-")


@lru_cache(maxsize=None)
def _fichiers(dossier: str) -> dict[str, Path]:
    return {_code_fichier(p): p for p in _dl.discover_tickers(Path(dossier))}


@lru_cache(maxsize=None)
def _historique(chemin: str) -> pd.DataFrame:
    """Lignes présentes du CSV, une par date, colonnes en minuscules."""
    df = pd.read_csv(chemin, sep=";", decimal=",", encoding="utf-8-sig")
    df = _ot.ajuster_cours(df, _ot.ticker_du_fichier(chemin))   # cours au nominal le plus récent
    df = df.rename(columns=_COLONNES)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["date", "cloture"]).drop_duplicates("date", keep="last")
    df = df.set_index("date").sort_index()
    for c in df.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["volume_titres"] = df["volume_titres"].fillna(0)
    df["volume_fcfa"] = df.get("volume_fcfa", pd.Series(0.0, index=df.index)).fillna(0)
    return df


def _brut(ticker: str) -> pd.DataFrame:
    return _historique(str(_fichiers(str(ACTIONS_DIR))[ticker]))


def _bornes(debut, fin):
    return (pd.Timestamp(debut) if debut is not None else None,
            pd.Timestamp(fin) if fin is not None else None)


def _couper(obj, debut, fin):
    a, b = _bornes(debut, fin)
    if a is not None:
        obj = obj[obj.index >= a]
    if b is not None:
        obj = obj[obj.index <= b]
    return obj


# ---------------------------------------------------------------- référentiel
def tickers(codes=None) -> list[str]:
    """Codes complets (`SNTS.sn`) à partir de `SNTS`, `snts` ou `SNTS.sn`. Tous si `codes` est vide.

    Lève KeyError pour un code inconnu (un indice, par exemple).
    """
    tous = sorted(_fichiers(str(ACTIONS_DIR)))
    if codes is None or (not isinstance(codes, str) and len(codes) == 0):
        return tous
    if isinstance(codes, str):
        codes = [codes]
    par_base = {t.split(".")[0].upper(): t for t in tous}
    rendu = []
    for c in codes:
        c = str(c).strip()
        t = c if c in tous else par_base.get(c.split(".")[0].upper())
        if t is None:
            raise KeyError(f"titre inconnu dans data/actions : {c}")
        rendu.append(t)
    return rendu


def codes_indices() -> list[str]:
    return sorted(_fichiers(str(INDICES_DIR)))


def _nombre(texte) -> float:
    """'31 111 110' ou '43,35%' ou '1 004,93' -> float ; NaN si vide."""
    if texte is None or (isinstance(texte, float) and np.isnan(texte)):
        return np.nan
    t = re.sub(r"[\s  %]|MFCFA|FCFA", "", str(texte)).replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return np.nan


@lru_cache(maxsize=1)
def actions() -> pd.DataFrame:
    """Fiche des titres (data/societes) : nom, secteur, pays, ISIN, nombre d'actions, flottant."""
    pays = {"ci": "Côte d'Ivoire", "sn": "Sénégal", "bf": "Burkina Faso", "bj": "Bénin",
            "ml": "Mali", "ne": "Niger", "tg": "Togo", "gw": "Guinée-Bissau"}
    lignes = []
    for t in tickers():
        chemin = SOCIETES_DIR / f"{t.replace('.', '_')}_societe.json"
        info = json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else {}
        lignes.append({
            "ticker": t,
            "nom": info.get("Nom") or t,
            "secteur": info.get("Secteur") or "Non classé",
            "pays": pays.get(t.split(".")[-1], t.split(".")[-1]),
            "isin": info.get("ISIN", ""),
            "nombre_actions": _ot.titres(t, _nombre(info.get("Nombre_Actions") or info.get("Nombre de titres")),
                                         dossier=ACTIONS_DIR),
            "flottant_pct": _nombre(info.get("Flottant_Pct") or info.get("Flottant")),
        })
    return pd.DataFrame(lignes).set_index("ticker")


# ---------------------------------------------------------------- calendrier et cours
@lru_cache(maxsize=1)
def _calendrier() -> pd.DatetimeIndex:
    return pd.DatetimeIndex(_historique(str(_fichiers(str(INDICES_DIR))["BRVMC"])).index, name="date")


def seances(debut=None, fin=None) -> pd.DatetimeIndex:
    """Séances BRVM : les dates publiées de BRVMC."""
    return _couper(pd.Series(0, index=_calendrier()), debut, fin).index


def indices(codes=None, debut=None, fin=None) -> pd.DataFrame:
    """Clôtures d'indices, une colonne par code, sur leurs propres dates de publication.

    Un code inconnu donne une colonne vide (`d.indices("XYZ").empty` est vrai).
    """
    connus = _fichiers(str(INDICES_DIR))
    if codes is None:
        codes = sorted(connus)
    elif isinstance(codes, str):
        codes = [codes]
    vide = pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    series = {c: _historique(str(connus[c]))["cloture"] if c in connus else vide for c in codes}
    df = pd.DataFrame(series)
    df.index = pd.DatetimeIndex(df.index, name="date")
    return _couper(df, debut, fin).dropna(how="all")


def ohlcv(code: str, debut=None, fin=None, calendrier: bool = True) -> pd.DataFrame:
    """OHLCV d'un titre. `calendrier=False` : lignes présentes seulement.

    `calendrier=True` : une ligne par séance BRVM depuis la première cotation ;
    un jour sans échange reporte la dernière clôture sur O, H, B, C avec des
    volumes nuls, et `echange` vaut False.
    """
    t = tickers(code)[0]
    brut = _brut(t)[_OHLC + ["volume_titres", "volume_fcfa"]]
    if not calendrier:
        return _couper(brut, debut, fin).copy()
    jours = seances(brut.index.min(), fin)
    df = brut.reindex(jours)
    df["echange"] = df.index.isin(brut.index) & (df["volume_titres"] > 0)
    df["cloture"] = df["cloture"].ffill()
    for c in ("ouverture", "plus_haut", "plus_bas"):
        df[c] = df[c].fillna(df["cloture"])
    df[["volume_titres", "volume_fcfa"]] = df[["volume_titres", "volume_fcfa"]].fillna(0)
    return _couper(df, debut, fin)


def _ajustement(t: str, cl: pd.Series) -> pd.Series:
    """Facteur multiplicatif des cours antérieurs à chaque détachement (dividendes retenus réinvestis)."""
    dv = dividendes_retenus([t])
    # ordinaire et exceptionnel détachés le même jour : une seule baisse, de leur somme
    par_jour = dv.groupby("date_detachement")["montant_net_fcfa"].sum()
    facteur = pd.Series(1.0, index=cl.index)
    for jour, montant in par_jour.items():
        jour = pd.Timestamp(jour)
        avant = cl[cl.index < jour].dropna()
        if avant.empty or jour > cl.index.max():
            continue
        f = 1 - float(montant) / float(avant.iloc[-1])
        if 0 < f < 1:
            facteur[facteur.index < jour] *= f
    return facteur


def cours(codes=None, debut=None, fin=None, champ: str = "cloture", ajuste: bool = False) -> pd.DataFrame:
    """Cours sur le calendrier des séances, une colonne par titre.

    Clôture reportée les jours sans échange (NaN avant la première cotation).
    Autre `champ` (`ouverture`…) : NaN les jours sans échange. `ajuste=True` :
    clôtures corrigées des dividendes retenus (`dividendes_retenus()`).
    """
    rendu = {}
    for t in tickers(codes):
        brut = _brut(t)
        s = brut[champ].reindex(seances(brut.index.min(), fin))
        if champ == "cloture":
            s = s.ffill()
            if ajuste:
                s = s * _ajustement(t, s)
        rendu[t] = s
    df = pd.DataFrame(rendu).reindex(seances(debut, fin))
    df.index.name = "date"
    return df


def echanges(codes=None, debut=None, fin=None) -> pd.DataFrame:
    """Vrai les séances où le titre s'est échangé (ligne présente, volume positif)."""
    jours = seances(debut, fin)
    rendu = {}
    for t in tickers(codes):
        brut = _brut(t)
        rendu[t] = pd.Series(jours.isin(brut.index[brut["volume_titres"] > 0]), index=jours)
    return pd.DataFrame(rendu, index=jours)


def rendements(codes=None, debut=None, fin=None) -> pd.DataFrame:
    """Rendement d'une séance d'échange à la précédente, posé le jour de l'échange ; NaN sinon."""
    jours = seances(debut, fin)
    rendu = {}
    for t in tickers(codes):
        brut = _brut(t)
        cl = brut.loc[brut["volume_titres"] > 0, "cloture"]
        rendu[t] = cl.pct_change().reindex(jours)
    return pd.DataFrame(rendu, index=jours)


def volumes(codes=None, debut=None, fin=None, champ: str = "volume_fcfa") -> pd.DataFrame:
    """Volumes par séance (FCFA par défaut), 0 les jours sans échange."""
    jours = seances(debut, fin)
    return pd.DataFrame({t: _brut(t)[champ].reindex(jours).fillna(0) for t in tickers(codes)}, index=jours)


# ---------------------------------------------------------------- qualité et liquidité
def _serie_figee(cloture: pd.Series, seuil: int = COURS_FIGE_SEANCES) -> pd.Series:
    """Vrai dans une suite de plus de `seuil` clôtures égales (quant/data_loader)."""
    return _dl._flat_streak_mask(cloture, seuil)


def liquidite(codes=None, debut=None, fin=None) -> pd.DataFrame:
    """Liquidité par titre sur les séances de la période (depuis sa première cotation).

    `part_illiquide` : séances sans échange, à volume nul ou dans un cours figé
    (règle de quant/data_loader, comptée sur le calendrier BRVM) ;
    `ecarte` : part illiquide au-delà de 40 % ; `volume_median_fcfa` : médiane
    des séances d'échange. Titres sans séance sur la période omis.
    """
    lignes = []
    for t in tickers(codes):
        brut = _brut(t)
        a, b = _bornes(debut, fin)
        jours = seances(max(a, brut.index.min()) if a is not None else brut.index.min(), fin)
        jours = jours[jours <= brut.index.max()] if b is None else jours
        if len(jours) == 0:
            continue
        present = brut.reindex(jours)
        echange = present["volume_titres"].fillna(0) > 0
        figee = _serie_figee(brut["cloture"]).reindex(jours).fillna(False).astype(bool)
        illiquide = ~echange | figee
        vol = present.loc[echange, "volume_fcfa"]
        lignes.append({
            "ticker": t,
            "seances": len(jours),
            "echanges": int(echange.sum()),
            "part_illiquide": float(illiquide.mean()),
            "volume_median_fcfa": float(vol.median()) if len(vol) else 0.0,
            "premiere": brut.index.min().date(),
            "derniere": brut.index.max().date(),
        })
    df = pd.DataFrame(lignes).set_index("ticker") if lignes else pd.DataFrame(
        columns=["seances", "echanges", "part_illiquide", "volume_median_fcfa", "premiere", "derniere"])
    df["ecarte"] = df["part_illiquide"] > PART_ILLIQUIDE_MAX
    return df


def univers(debut=None, fin=None) -> list[str]:
    """Titres assez liquides sur la période : part illiquide d'au plus 40 %."""
    liq = liquidite(None, debut, fin)
    return list(liq.index[~liq["ecarte"]])


def _type_rupture(ticker: str, jour: pd.Timestamp, avant: float, apres: float) -> str:
    """« détachement » si un dividende retenu détaché ce jour-là explique au moins la moitié de la baisse."""
    dv = dividendes_retenus([ticker])
    dv = dv[dv["date_detachement"] == jour]
    if not dv.empty and avant > apres and float(dv["montant_net_fcfa"].sum()) >= 0.5 * (avant - apres):
        return "détachement"
    return "rupture"


def anomalies(codes=None, debut=None, fin=None) -> pd.DataFrame:
    """Variations de plus de 40 % d'une séance d'échange à la suivante.

    `aller-retour` : la séance suivante revient à moins de 10 % du niveau
    d'avant (erreur de saisie probable) ; `détachement` : un dividende retenu
    détaché ce jour-là explique la baisse (FTSC, 1 320 FCFA le 2025-09-26) ;
    `rupture` sinon (division de titre, erreur durable).
    """
    lignes = []
    for t in tickers(codes):
        cl = _brut(t)["cloture"]
        var = cl.pct_change()
        for i in np.flatnonzero(var.abs().to_numpy() > SEUIL_ANOMALIE):
            avant, apres = cl.iloc[i - 1], (cl.iloc[i + 1] if i + 1 < len(cl) else np.nan)
            retour = abs(apres / avant - 1) < RETOUR_ALLER_RETOUR if pd.notna(apres) else False
            lignes.append({"ticker": t, "date": cl.index[i], "variation": float(var.iloc[i]),
                           "avant": float(avant), "cours": float(cl.iloc[i]),
                           "type": "aller-retour" if retour else _type_rupture(t, cl.index[i], float(avant), float(cl.iloc[i]))})
    df = pd.DataFrame(lignes, columns=["ticker", "date", "variation", "avant", "cours", "type"])
    if df.empty:
        return df
    a, b = _bornes(debut, fin)
    if a is not None:
        df = df[df["date"] >= a]
    if b is not None:
        df = df[df["date"] <= b]
    return df.reset_index(drop=True)


# ---------------------------------------------------------------- événements et fondamentaux
@lru_cache(maxsize=1)
def _dividendes() -> pd.DataFrame:
    """data/dividendes/dividendes.csv (dividendes_passes.csv n'en est qu'une vue), lu et contrôlé par
    lecture_donnees : la règle n'est écrite qu'à cet endroit."""
    controle = _lecture.dividendes_controles()
    # date publiée (ou estimée) pour la jointure ; une date estimée peut être recalée sur la baisse du cours
    publiee = (controle["Date_Detachement_Estimee"].fillna(controle["Date_Detachement"])
               if "Date_Detachement_Estimee" in controle.columns else controle["Date_Detachement"])
    cles = ["Ticker", "Exercice", "Date_Detachement"] + (["Nature_Montant"] if "Nature_Montant" in controle.columns
                                                        else [])
    controle = controle.assign(Date_Retenue=controle["Date_Detachement"], Date_Detachement=publiee)[
        cles + ["Date_Retenue", "part_du_cours", "baisse_du_jour", "date_baisse", "retenu"]]
    df = _lecture.dividendes().merge(controle, on=cles, how="left")
    df["Date_Detachement"] = df["Date_Retenue"].fillna(df["Date_Detachement"])
    df = df.drop(columns="Date_Retenue")
    df = df.rename(columns={c: c.lower() for c in df.columns})
    df["exercice"] = pd.to_numeric(df["exercice"], errors="coerce").astype("Int64")
    df = df.drop_duplicates(["ticker", "exercice", "date_detachement"]
                            + (["nature_montant"] if "nature_montant" in df.columns else []), keep="first")
    df["retenu"] = df["retenu"].eq(True)  # sans date, sans montant ou sans cours la veille : non retenu
    # Date d'où le verdict se lit sans regarder l'avenir, comme ctx.dividendes() des stratégies : le
    # détachement, ou au-delà de DIVIDENDE_MAX la clôture qui confirme la baisse.
    df["connu_le"] = (df["date_detachement"].where(df["part_du_cours"] <= DIVIDENDE_MAX, df["date_baisse"])
                      .where(df["retenu"]))
    # montant par action dans l'unité des cours (divisions du nominal, operations_titres)
    df = _ot.ajuster_dividendes(df, ticker="ticker", date="date_detachement",
                                montants=("montant_net_fcfa", "montant_brut_fcfa"), dossier=ACTIONS_DIR)
    colonnes = ["ticker", "nom_canonique", "exercice", "statut", "date_detachement", "detachement_estime",
                "date_paiement", "montant_net_fcfa", "montant_brut_fcfa", "nature_montant", "montant_publie_fcfa",
                "rapport_division", "origine_montant", "correction", "rendement_pct", "part_du_cours",
                "baisse_du_jour", "date_baisse", "retenu", "connu_le"]
    return df[[c for c in colonnes if c in df.columns]].sort_values(["ticker", "date_detachement"])


def dividendes(codes=None) -> pd.DataFrame:
    """Dividendes (data/dividendes) : détachement, paiement, montant net par action au nominal des cours.

    Le scraper ramène au nominal actuel un montant publié avant un fractionnement ou une attribution
    gratuite intégrés aux cours : `montant_publie_fcfa` et `rapport_division` (fichier régénéré).
    Dividende ivoirien de l'exercice 2024 ou suivant : publié brut (`montant_brut_fcfa`,
    `nature_montant`), `montant_net_fcfa` net d'IRVM au taux du particulier (profil par défaut hors de
    l'app, `fiscalite`). `detachement_estime` : date estimée 2 jours ouvrés avant le paiement ;
    `correction` : motif d'une correction vérifiée (`scraper/corrections_dividendes.csv`).
    Contrôle de l'application (`lecture_donnees.dividendes_controles`) : `part_du_cours` (montant /
    clôture de la veille du détachement), `baisse_du_jour` et `date_baisse` (première clôture à partir
    du détachement), `retenu` (montant cohérent avec les cours, ou corrigé à la main ; faux sans date,
    sans montant ou sans cours la veille), `connu_le` (date d'où un dividende retenu se lit sans
    regarder l'avenir). Pour créditer un dividende : `dividendes_retenus()`.
    """
    df = _dividendes()
    if codes is not None:
        df = df[df["ticker"].isin(tickers(codes))]
    return df.reset_index(drop=True).copy()


def dividendes_retenus(codes=None) -> pd.DataFrame:
    """Dividendes à créditer (cours ajustés, rendement, baisse expliquée) : `retenu` vrai.

    Au-delà de 15 % du cours de la veille, un dividende n'est retenu que si le cours a baissé d'au
    moins 60 % de son montant. Écarté tel que publié : SITAB (STBC), 2016-06-07, 8 150 FCFA pour une
    clôture de veille de 8 825 FCFA, montant d'avant le fractionnement par 20 de 2018 (le scraper le
    ramène à 407,50 FCFA). Retenu : FILTISAC (FTSC), 2025-09-26, 1 320 FCFA, 35 % du cours, cours en
    baisse de 42 %.
    """
    df = dividendes(codes)
    return df[df["retenu"]].reset_index(drop=True)


@lru_cache(maxsize=1)
def _fondamentaux() -> pd.DataFrame:
    noms = {"Chiffre d'affaires": "chiffre_affaires_mfcfa", "Croissance CA": "croissance_ca_pct",
            "Résultat net": "resultat_net_mfcfa", "Croissance RN": "croissance_rn_pct",
            "BNPA": "bnpa_fcfa", "PER": "per_publie", "Dividende": "dividende_fcfa"}
    lignes = {}
    for chemin in sorted(FONDAMENTAUX_DIR.glob("*_fondamentaux.json")):
        j = json.loads(chemin.read_text(encoding="utf-8"))
        for metrique, valeurs in j.get("metrics", {}).items():
            for annee, v in valeurs.items():
                cle = (j["ticker"], int(annee))
                lignes.setdefault(cle, {"ticker": j["ticker"], "exercice": int(annee)})[
                    noms.get(metrique, metrique)] = _nombre(v)
    return pd.DataFrame(list(lignes.values())).sort_values(["ticker", "exercice"]).reset_index(drop=True)


def fondamentaux(codes=None) -> pd.DataFrame:
    """Fondamentaux par exercice (data/fondamentaux, Sikafinance), en millions de FCFA pour CA et RN.

    `per_publie` est calculé par la source au cours de sa date de collecte :
    ne jamais l'utiliser comme variable datée.
    """
    df = _fondamentaux()
    if codes is not None:
        df = df[df["ticker"].isin(tickers(codes))]
    return df.reset_index(drop=True).copy()


@lru_cache(maxsize=1)
def _nouvelles() -> pd.DataFrame:
    df = pd.read_csv(DATA / "news" / "actualites_brvm.csv", sep=";", encoding="utf-8-sig")
    for c in ("titre", "contenu", "auteur", "categorie"):
        df[c] = df[c].fillna("").astype(str).map(html.unescape)
    df["date_publication"] = pd.to_datetime(df["date_publication"].astype(str).map(html.unescape),
                                            utc=True, errors="coerce", format="ISO8601")
    return df.dropna(subset=["date_publication"]).sort_values("date_publication").reset_index(drop=True)


def nouvelles(motifs=None, debut=None, fin=None) -> pd.DataFrame:
    """Articles de data/news (Sikafinance). `motifs` : mots cherchés dans titre et contenu (ou)."""
    df = _nouvelles()
    a, b = _bornes(debut, fin)
    jour = df["date_publication"].dt.tz_convert(None).dt.normalize()
    if a is not None:
        df = df[jour >= a]
    if b is not None:
        df = df[jour.loc[df.index] <= b]
    if motifs:
        motifs = [motifs] if isinstance(motifs, str) else motifs
        texte = df["titre"] + " " + df["contenu"]
        df = df[texte.str.contains("|".join(map(re.escape, motifs)), case=False)]
    return df.copy()


# ---------------------------------------------------------------- règles de gestion
def poids_indice(ticker: str) -> float:
    """Poids approché du titre dans BRVMC : capitalisation (nombre d'actions × dernier cours)."""
    fiche = actions()
    dernier = cours(None).iloc[-1]
    capi = (fiche["nombre_actions"] * dernier.reindex(fiche.index)).dropna()
    t = tickers(ticker)[0]
    return float(capi.get(t, np.nan) / capi.sum()) if t in capi.index else np.nan


def plafond_emetteur(ticker: str) -> tuple[float, str]:
    """Plafond d'une ligne (art. 41) : 15 %, ou 20 % pour un titre de plus de 10 % de BRVMC."""
    p = poids_indice(ticker)
    if np.isnan(p):
        return PLAFOND_EMETTEUR, "poids dans l'indice inconnu : 15 % retenus"
    if p > POIDS_INDICE_DEROGATION:
        return PLAFOND_EMETTEUR_DEROGATION, f"{p:.1%} de la capitalisation : dérogation à 20 %"
    return PLAFOND_EMETTEUR, f"{p:.1%} de la capitalisation : 15 %"


# ---------------------------------------------------------------- stratégies et portefeuilles de l'app
def strategies() -> dict:
    """Stratégies enregistrées par la page Stratégie (data/strategies.json), lecture seule."""
    chemin = DATA / "strategies.json"
    return json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else {}


def portefeuilles() -> dict:
    """Portefeuilles simulés de la page Simulation (data/portefeuilles.json), lecture seule."""
    chemin = DATA / "portefeuilles.json"
    tous = json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else {}
    for pf in tous.values():
        _ot.ajuster_portefeuille(pf, dossier=ACTIONS_DIR)   # quantités au nominal le plus récent
    return tous


def portefeuille(nom: str) -> dict:
    tous = portefeuilles()
    if nom not in tous:
        raise KeyError(f"portefeuille inconnu : {nom} (connus : {', '.join(tous) or 'aucun'})")
    return tous[nom]


def positions(nom: str) -> pd.Series:
    """Quantités détenues aujourd'hui par un portefeuille simulé, par titre."""
    pf = portefeuille(nom)
    q = pd.Series({}, dtype=float)
    for l in pf.get("lignes", []):
        q[l["ticker"]] = q.get(l["ticker"], 0.0) + float(l["quantite"])
    return q[q > 0]


def valeur_portefeuille(nom: str, fin=None, dividendes: bool = True) -> pd.Series:
    """Valeur quotidienne d'un portefeuille simulé : liquidités + titres au dernier cours.

    Calcul de l'app (quant/simulation.py, celui de la page Simulation) : achats
    et ventes rejoués à leur date, frais compris, titres vendus compris, et
    dividendes retenus perçus au détachement (`dividendes=False` pour les ignorer).
    """
    from quant import simulation as _sim

    pf = portefeuille(nom)
    jours = seances(None, fin)
    tous = sorted({l["ticker"] for l in pf.get("lignes", [])} | {v["ticker"] for v in pf.get("ventes", [])})
    px = cours(tous, None, fin)
    divs = _sim.charger_dividendes(DATA / "dividendes") if dividendes else None
    v = _sim.valeur_quotidienne(pf, px, jours, divs)
    if v.empty:
        raise ValueError(f"{nom} : aucune opération")
    return v.rename(nom)


# ---------------------------------------------------------------- contrôle
def verifier() -> None:
    """État des données de BRVM app : fraîcheur, fichiers, titres en retard."""
    jours = seances()
    print(f"Données : {DATA}")
    print(f"Séances (BRVMC) : {len(jours)}, du {jours.min().date()} au {jours.max().date()}")
    retard = []
    for t in tickers():
        derniere = _brut(t).index.max()
        if derniere < jours.max():
            retard.append(f"{t} ({derniere.date()})")
    print(f"Actions : {len(tickers())} ; en retard sur BRVMC : {', '.join(retard) or 'aucune'}")
    ix = indices()
    print("Indices : " + " ; ".join(f"{c} {ix[c].last_valid_index().date()}" for c in ix.columns))
    sans_fiche = [t for t in tickers() if not (SOCIETES_DIR / f"{t.replace('.', '_')}_societe.json").exists()]
    dv = dividendes()
    print(f"Fiches société manquantes : {', '.join(sans_fiche) or 'aucune'} ; "
          f"fondamentaux : {fondamentaux()['ticker'].nunique()} titres ; dividendes : {len(dv)} lignes, "
          f"{int(dv['retenu'].sum())} retenus, {len(_lecture.dividendes_ecartes())} écartés "
          f"(montant incohérent avec les cours)")
    n = nouvelles()
    print(f"Actualités : {len(n)}, du {n['date_publication'].min().date()} au {n['date_publication'].max().date()}")
    print(f"Portefeuilles simulés : {', '.join(portefeuilles()) or 'aucun'} ; "
          f"stratégies : {', '.join(strategies()) or 'aucune'}")
    print(f"univers() sur un an : {len(univers(jours.max() - pd.DateOffset(years=1)))} titres")


if __name__ == "__main__":
    if "--verifier" in sys.argv:
        verifier()
    else:
        print(__doc__)
