"""
lecture_donnees.py
==================

Accès en **lecture seule** aux données de ``data/`` : cours et volumes des
actions, indices, fiches société, fondamentaux, dividendes et actualités.

Utilisé par les pipelines (``pipeline/``), les modules ``quant/``, les skills
(``.claude/skills/``) et tout consommateur des données du dépôt. Aucune
fonction n'écrit sur le disque. Ne dépend d'aucune interface (tourne dans
GitHub Actions).

Conventions : codes au format du dépôt (``SNTS.sn``, ``BRVMC``), dates
``pandas.Timestamp`` sans fuseau, montants en FCFA.

Dividendes : ``dividendes()`` rend le fichier du scraper, montants au nominal
des cours (``Montant_Publie_FCFA`` : montant publié), nets d'IRVM au taux du
profil fiscal actif (``fiscalite``) ; tout calcul qui crédite un dividende
(rendement total, test de stratégie, portefeuille) lit ``dividendes_retenus()``,
dont le montant est contrôlé contre les cours.
"""

from __future__ import annotations

import html
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

import fiscalite as F
import operations_titres as OT
from typographie import sans_cadratin

_log = logging.getLogger("brvm.donnees")

RACINE = Path(__file__).resolve().parent
DATA = RACINE / "data"
ACTIONS = DATA / "actions"
INDICES = DATA / "indices"
DIVIDENDES_CSV = DATA / "dividendes" / "dividendes.csv"
MAJ = DATA / "maj.json"                # heure UTC du dernier relevé des cours (scraper)
CLOTURE_UTC = pd.Timedelta(hours=16)   # séance close après 15 h 30 GMT, avec une marge

DIVIDENDE_MAX = 0.15                   # au-delà (part du cours de la veille), le dividende doit se voir...
CONFIRMATION = 0.60                    # ... dans une baisse du cours d'au moins 60 % de son montant
DELAI_BAISSE = pd.Timedelta(days=10)   # première clôture cherchée au plus 10 jours après le détachement


def _lire_csv(chemin: Path) -> pd.DataFrame:
    df = pd.read_csv(chemin, sep=";", decimal=",", encoding="utf-8-sig")
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    for col in ("Ouverture", "Plus_Haut", "Plus_Bas", "Cloture", "Volume_Titres", "Volume_FCFA", "Variation_Pct"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    propre = df.dropna(subset=["Date", "Cloture"])
    if len(propre) < len(df):  # date ou clôture illisible : ligne écartée, mais comptée
        _log.warning("%s : %d ligne(s) écartée(s), date ou clôture illisible", chemin.name, len(df) - len(propre))
    return propre.drop_duplicates("Date").sort_values("Date").set_index("Date")


def _cle(dossier: Path) -> float:
    """Change quand un fichier du dossier est modifié (invalide les caches)."""
    try:
        return max(p.stat().st_mtime for p in dossier.glob("*_historique.csv"))
    except ValueError:
        return 0.0


# ---------------------------------------------------------------------------
# Titres et indices
# ---------------------------------------------------------------------------

def tickers() -> list[str]:
    """Codes des actions : ``SNTS.sn``…"""
    return sorted(p.name.replace("_historique.csv", "").replace("_", ".", 1)
                  for p in ACTIONS.glob("*_historique.csv"))


def codes_indices() -> list[str]:
    return sorted(p.name.replace("_historique.csv", "") for p in INDICES.glob("*_historique.csv"))


def resoudre(code: str) -> Optional[str]:
    """``snts`` / ``SNTS`` / ``SNTS.sn`` -> ``SNTS.sn`` ; indice -> son code ; sinon None."""
    c = (code or "").strip().upper()
    for t in tickers():
        if t.upper() == c or t.split(".")[0].upper() == c:
            return t
    for i in codes_indices():
        if i.upper() == c.replace(" ", "_"):
            return i
    return None


@lru_cache(maxsize=128)
def _action(ticker: str, _cle_cache: float) -> pd.DataFrame:
    return OT.ajuster_cours(_lire_csv(ACTIONS / f"{ticker.replace('.', '_', 1)}_historique.csv"), ticker)


def action(ticker: str) -> pd.DataFrame:
    """OHLCV d'une action : une ligne par séance où le titre a coté, au nominal le plus récent
    (divisions du nominal appliquées, voir ``operations_titres``)."""
    return _action(ticker, _cle(ACTIONS)).copy()


@lru_cache(maxsize=32)
def _indice(code: str, _cle_cache: float) -> pd.DataFrame:
    return _lire_csv(INDICES / f"{code}_historique.csv")


def indice(code: str) -> pd.DataFrame:
    return _indice(code, _cle(INDICES)).copy()


def seances() -> pd.DatetimeIndex:
    """Calendrier de la bourse : les dates de l'indice BRVM Composite."""
    return indice("BRVMC").index


def heure_releve() -> Optional[pd.Timestamp]:
    """Heure UTC (sans fuseau) du dernier relevé des cours, si le scraper l'a notée."""
    try:
        return pd.Timestamp(json.loads(MAJ.read_text(encoding="utf-8"))["cours"]).tz_localize(None)
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError) as exc:
        _log.warning("%s illisible : %s", MAJ.name, exc)
        return None


def seance_en_cours(maintenant: Optional[pd.Timestamp] = None) -> Optional[dict]:
    """La dernière séance des fichiers si elle n'est pas close : relevée avant la clôture (cours
    provisoires), ou, sans heure de relevé, datée d'aujourd'hui avant la clôture. Rend
    {"seance", "releve"} ou None."""
    derniere = seances().max()
    cloture = derniere.normalize() + CLOTURE_UTC
    releve = heure_releve()
    if releve is not None:
        return {"seance": derniere, "releve": releve} if releve < cloture else None
    maintenant = maintenant if maintenant is not None else pd.Timestamp.now(tz="UTC").tz_localize(None)
    return {"seance": derniere, "releve": None} if maintenant < cloture else None


def seances_closes() -> pd.DatetimeIndex:
    """Séances closes : le calendrier sans la séance en cours, s'il y en a une."""
    s = seances()
    return s[:-1] if seance_en_cours() else s


@lru_cache(maxsize=4)
def _panneau(champ: str, _cle_cache: float) -> pd.DataFrame:
    return pd.DataFrame({t: _action(t, _cle_cache)[champ] for t in tickers()})


def panneau(champ: str = "Cloture") -> pd.DataFrame:
    """Une colonne par titre, une ligne par date de cotation d'au moins un titre.
    NaN les jours où le titre n'a pas coté."""
    return _panneau(champ, _cle(ACTIONS)).copy()


# ---------------------------------------------------------------------------
# Sociétés
# ---------------------------------------------------------------------------

def _json(chemin: Path) -> dict:
    try:
        return json.loads(chemin.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}


def fiche(ticker: str) -> dict:
    """Fiche société (nom, ISIN, nombre d'actions, flottant, secteur, description…)."""
    return _json(DATA / "societes" / f"{ticker.replace('.', '_', 1)}_societe.json")


def fondamentaux(ticker: str) -> dict:
    """Indicateurs par exercice (CA, résultat net, BNPA, dividende…) tels que publiés."""
    return _json(DATA / "fondamentaux" / f"{ticker.replace('.', '_', 1)}_fondamentaux.json")


def nom(ticker: str) -> str:
    return sans_cadratin(fiche(ticker).get("Nom")) or ticker


# ---------------------------------------------------------------------------
# Dividendes
# ---------------------------------------------------------------------------

def statut(dates: pd.Series, aujourd_hui=None) -> pd.Series:
    """« A venir » jusqu'au jour du détachement compris, « Passé » ensuite, « A préciser » sans date.
    Recalculé à la lecture : le fichier ne le met à jour qu'à chaque scraping."""
    jour = pd.Timestamp(aujourd_hui if aujourd_hui is not None else pd.Timestamp.today()).normalize()
    d = pd.to_datetime(dates, errors="coerce")
    return pd.Series(np.where(d.isna(), "A préciser", np.where(d < jour, "Passé", "A venir")), index=dates.index)


def preparer_dividendes(df: pd.DataFrame) -> pd.DataFrame:
    """Types des colonnes du fichier des dividendes (CSV ou JSON), net au taux du profil fiscal actif
    là où le brut est connu, statut du jour."""
    for col in ("Date_Detachement", "Date_Paiement"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    for col in ("Montant_Net_FCFA", "Montant_Brut_FCFA", "Montant_Publie_FCFA", "Rapport_Division", "Rendement_Pct"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if "Detachement_Estime" in df.columns:
        df["Detachement_Estime"] = df["Detachement_Estime"].astype(str).str.lower().isin(("true", "1"))
    if "Date_Detachement" in df.columns:
        df["Statut"] = statut(df["Date_Detachement"])
    return F.appliquer(df)


def dividendes() -> pd.DataFrame:
    """Tous les dividendes connus (passés et à venir), montants nets en FCFA par action au nominal des
    cours de data/actions : le scraper divise un montant publié avant un fractionnement ou une
    attribution gratuite intégrés aux cours (``operations_titres.INTEGREES``) ; ``Montant_Publie_FCFA``
    garde le montant publié, ``Rapport_Division`` le rapport. Montant publié brut (titres ivoiriens,
    exercice 2024 et suivants) : ``Montant_Brut_FCFA``, et ``Montant_Net_FCFA`` net au taux du profil
    fiscal actif (``fiscalite``). ``Statut`` d'après la date du jour. Pour créditer un dividende,
    lire ``dividendes_retenus()``."""
    df = pd.read_csv(DIVIDENDES_CSV, sep=";", decimal=",", encoding="utf-8-sig")
    return preparer_dividendes(df).sort_values("Date_Detachement")


def _mtime(chemin: Path) -> float:
    try:
        return chemin.stat().st_mtime
    except OSError:
        return 0.0


@lru_cache(maxsize=4)
def _dividendes_controles(_cle_cache: tuple) -> pd.DataFrame:
    # montants par action au nominal des cours chargés (divisions du nominal, operations_titres)
    d = OT.ajuster_dividendes(dividendes()).dropna(subset=["Date_Detachement", "Montant_Net_FCFA"])
    d = d[d["Montant_Net_FCFA"] > 0]
    cles = ["Ticker", "Exercice", "Date_Detachement"] + (["Nature_Montant"] if "Nature_Montant" in d.columns else [])
    d = d.drop_duplicates(cles).sort_values("Date_Detachement")   # ordinaire et exceptionnel le même jour : deux lignes
    s = seances()
    brut = panneau("Cloture")
    veilles = brut.reindex(brut.index.union(s)).ffill().reindex(s)     # dernier cours connu à chaque séance
    clotures = {t: brut[t].dropna() for t in d["Ticker"].unique() if t in brut.columns}
    part, baisse, date_baisse = [], [], []
    for x in d.itertuples():
        k = int(s.searchsorted(x.Date_Detachement))                     # première séance au détachement ou après
        p, b, j = np.nan, np.nan, pd.NaT
        if 0 < k < len(s) and x.Ticker in clotures:
            veille = veilles[x.Ticker].iloc[k - 1]
            if np.isfinite(veille) and veille > 0:
                p = float(x.Montant_Net_FCFA) / veille
                cl = clotures[x.Ticker]
                jour = cl[(cl.index >= s[k]) & (cl.index <= s[k] + DELAI_BAISSE)]
                if len(jour):
                    b, j = float(1 - jour.iloc[0] / veille), jour.index[0]
        part.append(p)
        baisse.append(b)
        date_baisse.append(j)
    d["part_du_cours"], d["baisse_du_jour"], d["date_baisse"] = part, baisse, pd.to_datetime(date_baisse)
    # corrigé et confirmé à la main (corrections_dividendes.csv du scraper) : retenu s'il est vérifiable
    corrige = d["Correction"].fillna("").astype(str).str.len().gt(0) if "Correction" in d.columns else False
    d["retenu"] = ((d["part_du_cours"] <= DIVIDENDE_MAX) | (d["baisse_du_jour"] >= CONFIRMATION * d["part_du_cours"])
                   | (corrige & d["part_du_cours"].notna()))
    return d


def dividendes_controles() -> pd.DataFrame:
    """Dividendes datés (détachement et montant net connus), contrôlés contre les cours, montants
    par action au nominal des cours chargés (``operations_titres`` : Sonatel ÷ 10 avant le 26/10/2026).

    Garde-fou : un montant exprimé dans les unités d'avant une division du nominal, alors que
    l'historique des cours en est ajusté, est écarté. SITAB, détachement du 07/06/2016 : 8 150 FCFA
    publiés pour une clôture de veille de 8 825 FCFA, sans baisse du cours ce jour-là ; le créditer
    reviendrait à verser 92 % du cours. Le scraper ramène ces montants au nominal actuel (407,50 FCFA
    pour SITAB, fractionnement par 20 de 2018) ; la règle écarte ceux qu'aucune opération connue
    n'explique. Colonnes ajoutées :

    - ``part_du_cours`` : montant net / clôture de la séance qui précède le détachement ;
    - ``baisse_du_jour`` : 1 - première clôture à partir du détachement (au plus 10 jours après)
      / clôture de la veille ; ``date_baisse`` : date de cette clôture ;
    - ``retenu`` : un dividende de 15 % du cours de la veille ou moins est retenu ; au-delà, il ne
      l'est que si le cours a baissé d'au moins 60 % de son montant (dividende exceptionnel de
      FILTISAC, 26/09/2025 : 35 % du cours, cours en baisse de 42 %), ou s'il a été corrigé et
      confirmé à la main (colonne ``Correction`` : ONATEL BF, 04/06/2018, 16 % du cours, baisse
      arrêtée à 7,8 % par la limite de séance). Sans cours la veille du détachement, ou pour un
      détachement à venir, rien n'est vérifiable : non retenu.

    Le cache dépend du profil fiscal actif : le net d'un dividende publié brut en dépend.
    """
    cle = (_cle(ACTIONS), _cle(INDICES), _mtime(DIVIDENDES_CSV), F.actif(), pd.Timestamp.today().normalize())
    return _dividendes_controles(cle).copy()


def dividendes_retenus() -> pd.DataFrame:
    """Dividendes à créditer : datés, montant cohérent avec les cours (``dividendes_controles``)."""
    d = dividendes_controles()
    return d[d["retenu"]]


def dividendes_ecartes() -> pd.DataFrame:
    """Dividendes écartés : montant incohérent avec les cours de la veille et du jour du détachement
    (hors dividendes invérifiables, faute de cours la veille)."""
    d = dividendes_controles()
    return d[d["part_du_cours"].notna() & ~d["retenu"]]


def montants_incoherents(d: pd.DataFrame) -> pd.Series:
    """Pour des lignes de ``dividendes()`` : True quand ``dividendes_ecartes()`` les écarte. Les
    tableaux affichés tels que publiés gardent le montant et le signalent."""
    e = dividendes_ecartes()
    ecartes = set(zip(e["Ticker"], e["Date_Detachement"], e["Montant_Net_FCFA"]))
    a = OT.ajuster_dividendes(d)                     # comparés dans l'unité de la règle
    return pd.Series([c in ecartes for c in zip(a["Ticker"], a["Date_Detachement"], a["Montant_Net_FCFA"])],
                     index=d.index, dtype=bool)


# ---------------------------------------------------------------------------
# Actualités
# ---------------------------------------------------------------------------

def actualites(depuis: Optional[pd.Timestamp] = None, recherche: str = "",
               n: int = 20) -> pd.DataFrame:
    """Articles Sikafinance les plus récents (titre, date, url, résumé)."""
    df = pd.read_csv(DATA / "news" / "actualites_brvm.csv", sep=";", encoding="utf-8-sig")
    dates = df["date_publication"].astype(str).map(html.unescape)
    df["date"] = pd.to_datetime(dates, errors="coerce", utc=True).dt.tz_convert(None)
    df = df.dropna(subset=["date"]).sort_values("date", ascending=False)
    if depuis is not None:
        df = df[df["date"] >= pd.Timestamp(depuis)]
    if recherche:
        motif = re.escape(recherche.strip())
        masque = (df["titre"].astype(str).str.contains(motif, case=False, regex=True)
                  | df["contenu"].astype(str).str.contains(motif, case=False, regex=True))
        df = df[masque]
    df = df.head(n).copy()
    df["resume"] = (df["contenu"].astype(str).map(html.unescape)
                    .str.replace(r"\s+", " ", regex=True).str.slice(0, 400).map(sans_cadratin))
    df["titre"] = df["titre"].astype(str).map(html.unescape).map(sans_cadratin)
    return df[["date", "titre", "resume", "url"]].reset_index(drop=True)
