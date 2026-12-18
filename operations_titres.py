"""
operations_titres.py
====================

Opérations sur titres qui changent le nombre d'actions : divisions du nominal (fractionnements) et
regroupements. Une seule table, appliquée au chargement par tous les lecteurs de ``data/`` : cours
et volumes, dividendes, nombre de titres, portefeuilles simulés.

Pourquoi au chargement : le scraper ne réécrit pas un historique que Sikafinance a réajusté
(``scraper/scraper_brvm.py``, ``ecarter_reajustement``). Après une division, le fichier du titre
garde donc les cours bruts d'avant et montre une baisse brute (÷ 10 pour Sonatel). La table dit
quoi corriger ; les données disent quand : la première séance au nouveau nominal est celle où la
clôture est divisée par le rapport (à 25 % près, la limite de variation étant de 7,5 %), entre
7 jours avant et 60 jours après la date annoncée. Tant que cette séance n'est pas dans les données
(opération à venir, reportée ou annulée), rien n'est modifié.

Conventions : tous les montants par action sont exprimés au nominal le plus récent, comme le fait
Sikafinance pour les divisions anciennes, déjà intégrées aux fichiers.

- cours (ouverture, plus haut, plus bas, clôture) et dividendes crédités par action d'avant
  l'opération (``lecture_donnees.dividendes_controles`` et ce qui en dépend) : divisés par le
  rapport ; les dividendes affichés restent ceux publiés (``lecture_donnees.dividendes``) ;
- volumes en nombre d'actions et quantités détenues : multipliés par le rapport ;
- montants (FCFA échangés, valeur d'un portefeuille, dividendes perçus) : inchangés.

Les opérations anciennes (``INTEGREES``, 2016 à 2024) sont déjà intégrées par Sikafinance à
l'historique des cours : rien n'est ajusté au chargement. Seuls les dividendes que la BRVM a
publiés avant chacune d'elles restent au nominal de l'époque ; ``scraper/scraper_dividendes.py``
les convertit à la source (``rapport_integre``) et garde le montant publié à côté.

Ne dépend pas de Streamlit ; n'écrit rien sur le disque.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

import pandas as pd

_log = logging.getLogger("brvm.operations")

RACINE = Path(__file__).resolve().parent
ACTIONS = RACINE / "data" / "actions"

FENETRE_AVANT = pd.Timedelta(days=7)
FENETRE_APRES = pd.Timedelta(days=60)
TOLERANCE = 0.25
COLONNES_COURS = ("Ouverture", "Plus_Haut", "Plus_Bas", "Cloture")
SANS_LIMITE = 10 ** 11            # « reste » d'un ordre d'achat sans quantité fixée (moteur de stratégies)


@dataclass(frozen=True)
class Operation:
    ticker: str
    date: pd.Timestamp            # première séance annoncée au nouveau nominal
    rapport: float                # 10 : une action devient dix ; 0,1 : dix actions deviennent une
    titres_avant: Optional[int]   # nombre d'actions avant (corrige une fiche société pas encore mise à jour)
    source: str

    @property
    def cle(self) -> str:
        return f"{self.ticker}:{self.date:%Y-%m-%d}:{self.rapport:g}"


OPERATIONS: tuple[Operation, ...] = (
    Operation("SNTS.sn", pd.Timestamp("2026-10-26"), 10, 100_000_000,
              "Fractionnement de l'action Sonatel par dix (nominal de 500 à 50 FCFA) : bulletin officiel "
              "de la cote du 17/09/2026, assemblée générale extraordinaire du 08/10/2026, effet le "
              "26/10/2026."),
    Operation("ONTBF.bf", pd.Timestamp("2018-02-05"), 2, None,
              "Division par deux de l'action ONATEL BF : date déduite des cours (clôture de 8 100 FCFA le "
              "02/02/2018, 4 050 FCFA le 05/02/2018, sans retour), retenue le 18/12/2026. Aucun avis de la "
              "BRVM retrouvé ; richbourse.com la date du 29/08/2018, sans baisse ce jour-là dans les cours."),
)


def operations(ticker: str) -> list[Operation]:
    return [op for op in OPERATIONS if op.ticker == ticker]


# ---------------------------------------------------------------------------
# Opérations anciennes, déjà intégrées aux cours par Sikafinance
# ---------------------------------------------------------------------------
#
# Fractionnements et attributions d'actions gratuites relevés dans les avis de la BRVM (rubriques
# « Fractionnement » et « Augmentation de capital » de brvm.org, dates d'effet ; la veille, l'avis
# de valeur théorique). Vérification : le cours réel des bulletins officiels de la cote (31/05/2016,
# 29/07/2016, 01/06/2017, 07/07/2017) divisé par le cours de data/actions du même jour vaut, pour
# chaque titre, le produit des rapports des opérations postérieures de cette table.
#
# Non intégrées, donc absentes (le cours de data/actions montre la baisse brute, ou ne l'ajuste pas) :
# SOLIBRA ÷ 2 le 30/12/2014 et PALM CI ÷ 2 le 03/11/2017 (« ruptures » de d.anomalies()),
# attributions de BOA NIGER (1 pour 19, 07/06/2016) et BOA CI (9 pour 41, 10/06/2016), augmentations
# de capital en numéraire (BOA MALI 2021, SAFCA 2026). ONATEL BF ÷ 2 le 05/02/2018, absente de
# l'historique de Sikafinance, est ajustée au chargement (``OPERATIONS``).

def _integree(ticker: str, date: str, rapport: float, source: str) -> Operation:
    return Operation(ticker, pd.Timestamp(date), rapport, None, source)


INTEGREES: tuple[Operation, ...] = (
    _integree("ABJC.ci", "2016-09-30", 20, "Fractionnement SERVAIR ABIDJAN CI : 20 actions nouvelles pour 1"),
    _integree("SHEC.ci", "2016-11-04", 50, "Fractionnement VIVO ENERGY CI : 50 pour 1 (nominal de 2 500 à 50 FCFA)"),
    _integree("BOAC.ci", "2017-06-23", 2, "Avis BRVM n° 072 du 08/06/2017 : BOA CI, attribution gratuite, 1 pour 1"),
    _integree("BOAB.bj", "2017-06-23", 2, "Avis BRVM n° 071 de juin 2017 : BOA BENIN, attribution gratuite, 1 pour 1"),
    _integree("BOAN.ne", "2017-06-26", 1.3, "Avis BRVM n° 073 du 08/06/2017 : BOA NIGER, attribution gratuite, 3 pour 10"),
    _integree("BOABF.bf", "2017-06-29", 2, "Avis BRVM n° 077 du 13/06/2017 : BOA BURKINA FASO, attribution gratuite, 1 pour 1"),
    _integree("BOAS.sn", "2017-06-29", 2, "Avis BRVM n° 078 du 13/06/2017 : BOA SENEGAL, attribution gratuite, 1 pour 1"),
    _integree("SPHC.ci", "2017-07-21", 5, "Avis BRVM n° 105 du 06/07/2017 : fractionnement SAPH CI, 5 pour 1"),
    _integree("BNBC.ci", "2017-07-27", 20, "Avis BRVM n° 106 du 06/07/2017 : fractionnement BERNABE CI, 20 pour 1"),
    _integree("SDSC.ci", "2017-07-31", 50, "Avis BRVM n° 129 du 28/07/2017 (valeur théorique) : fractionnement BOLLORE TL CI, 50 pour 1"),
    _integree("NEIC.ci", "2017-08-10", 25, "Avis BRVM n° 124 du 25/07/2017 : fractionnement NEI-CEDA CI, 25 pour 1"),
    _integree("UNXC.ci", "2017-08-11", 5, "Avis BRVM n° 140 du 10/08/2017 (valeur théorique) : fractionnement UNIWAX CI, 5 pour 1"),
    _integree("CABC.ci", "2017-08-16", 40, "Avis BRVM n° 122 du 17/07/2017 : fractionnement SICABLE CI, 40 pour 1"),
    _integree("SOGC.ci", "2017-08-18", 10, "Avis BRVM n° 126 du 26/07/2017 : fractionnement SOGB CI, 10 pour 1"),
    _integree("SGBC.ci", "2017-08-25", 10, "Avis BRVM n° 139 du 10/08/2017 : fractionnement SGB CI, 10 pour 1"),
    _integree("NTLC.ci", "2017-09-08", 20, "Avis BRVM n° 164 du 07/09/2017 (valeur théorique) : fractionnement NESTLE CI, 20 pour 1"),
    _integree("BOAM.ml", "2017-09-20", 1.5, "Avis BRVM n° 165 du 08/09/2017 : BOA MALI, attribution gratuite, 1 pour 2"),
    _integree("CBIBF.bf", "2017-09-25", 128 / 125, "Avis BRVM n° 152 du 28/08/2017 : CORIS BANK, attribution gratuite, 3 pour 125"),
    _integree("BICC.ci", "2017-10-06", 10, "Avis BRVM n° 179 du 22/09/2017 : fractionnement BICI CI, 10 pour 1"),
    _integree("SAFC.ci", "2017-10-16", 2.5, "Avis BRVM n° 192 du 02/10/2017 : SAFCA CI, attribution gratuite, 3 pour 2"),
    _integree("CIEC.ci", "2017-10-19", 20, "Avis BRVM n° 194 du 03/10/2017 : fractionnement CIE CI, 20 pour 1"),
    _integree("BOABF.bf", "2017-10-24", 10, "Avis BRVM n° 197 du 10/10/2017 : fractionnement BOA BURKINA FASO, 10 pour 1"),
    _integree("STAC.ci", "2017-10-25", 100, "Avis BRVM n° 196 du 05/10/2017 : fractionnement SETAO CI, 100 pour 1"),
    _integree("BOAC.ci", "2017-10-26", 10, "Avis BRVM n° 199 du 11/10/2017 : fractionnement BOA CI, 10 pour 1"),
    _integree("BOAN.ne", "2017-10-27", 10, "Avis BRVM n° 200 du 11/10/2017 : fractionnement BOA NIGER, 10 pour 1"),
    _integree("BOAS.sn", "2017-10-30", 10, "Avis BRVM n° 204 du 12/10/2017 : fractionnement BOA SENEGAL, 10 pour 1"),
    _integree("BOAB.bj", "2017-10-31", 10, "Avis BRVM n° 203 du 12/10/2017 : fractionnement BOA BENIN, 10 pour 1"),
    _integree("TTLS.sn", "2017-11-02", 10, "Avis BRVM n° 206 du 16/10/2017 : fractionnement TOTAL SENEGAL, 10 pour 1"),
    _integree("SCRC.ci", "2017-12-04", 4, "Avis BRVM n° 233 du 16/11/2017 : fractionnement SUCRIVOIRE, 4 pour 1"),
    _integree("CFAC.ci", "2017-12-13", 100, "Avis BRVM n° 236 du 23/11/2017 : fractionnement CFAO MOTORS CI, 100 pour 1 "
                                            "(effet le 13/12/2017, bulletin de la cote du jour)"),
    _integree("CBIBF.bf", "2017-12-14", 5, "Avis BRVM n° 240 du 27/11/2017 : fractionnement CORIS BANK, 5 pour 1"),
    _integree("SIVC.ci", "2017-12-21", 10, "Avis BRVM n° 243 du 29/11/2017 et n° 264 du 20/12/2017 : fractionnement AIR LIQUIDE CI, 10 pour 1"),
    _integree("BOAM.ml", "2017-12-22", 5, "Avis BRVM n° 252 du 08/12/2017 : fractionnement BOA MALI, 5 pour 1"),
    _integree("SDCC.ci", "2017-12-28", 10, "Avis BRVM n° 254 du 12/12/2017 : fractionnement SODECI, 10 pour 1"),
    _integree("FTSC.ci", "2018-01-31", 4, "Avis BRVM n° 009 du 10/01/2018 : fractionnement FILTISAC CI, 4 pour 1"),
    _integree("TTLC.ci", "2018-02-12", 5, "Avis BRVM n° 011 du 22/01/2018 : fractionnement TOTAL CI, 5 pour 1"),
    _integree("SIBC.ci", "2018-06-15", 5, "Avis BRVM n° 072 du 18/05/2018 : fractionnement SIB CI, 5 pour 1"),
    _integree("STBC.ci", "2018-07-27", 20, "Avis BRVM n° 115 du 12/07/2018 : fractionnement SITAB CI, 20 pour 1"),
    _integree("SEMC.ci", "2018-12-20", 40, "Avis BRVM n° 179 du 05/12/2018 : fractionnement CROWN SIEM CI, 40 pour 1"),
    _integree("SAFC.ci", "2018-12-24", 5, "Avis BRVM n° 178 du 28/11/2018 : fractionnement SAFCA CI, 5 pour 1"),
    _integree("ECOC.ci", "2018-12-27", 5, "Avis BRVM n° 180 du 11/12/2018 : fractionnement ECOBANK CI, 5 pour 1"),
    _integree("SMBC.ci", "2019-02-25", 4, "Avis BRVM n° 016 du 11/02/2019 : fractionnement SMB CI, 4 pour 1"),
    _integree("PRSC.ci", "2019-10-25", 64, "Avis BRVM n° 162 du 10/10/2019 : fractionnement TRACTAFRIC MOTORS CI, 64 pour 1"),
    _integree("BOABF.bf", "2024-08-28", 2, "BOA BURKINA FASO : valeur théorique du droit d'attribution du 27/08/2024, 1 pour 1"),
    _integree("BOAM.ml", "2024-08-28", 1.5, "BOA MALI : valeur théorique du droit d'attribution du 27/08/2024, 1 pour 2"),
    _integree("BOAS.sn", "2024-08-29", 1.5, "BOA SENEGAL : valeur théorique du droit d'attribution du 28/08/2024, 1 pour 2"),
    _integree("BOAB.bj", "2024-09-05", 2, "BOA BENIN : communiqué BRVM du 22/08/2024, attribution gratuite, 1 pour 1"),
    _integree("BOAN.ne", "2024-09-06", 1.6, "Avis BRVM n° 205 du 23/08/2024 : BOA NIGER, attribution gratuite, 3 pour 5"),
    _integree("SLBC.ci", "2024-09-12", 10, "SOLIBRA : fractionnement par 10 (AGE du 11/09/2024), reprise de cotation le 12/09/2024"),
    _integree("BOAC.ci", "2024-10-29", 2, "Avis BRVM n° 257 du 15/10/2024 : BOA CI, attribution gratuite, 1 pour 1"),
    _integree("SIBC.ci", "2024-11-19", 2, "Avis BRVM n° 273 du 30/10/2024 : SIB CI, attribution gratuite, 1 pour 1"),
)


def rapport_integre(ticker: str, jour) -> float:
    """Produit des rapports des opérations de ``INTEGREES`` qui suivent ``jour`` : un montant par action
    publié ce jour-là, divisé par ce rapport, est dans l'unité des cours de data/actions. 1 sans date."""
    j = pd.to_datetime(jour, errors="coerce")
    if pd.isna(j):
        return 1.0
    r = 1.0
    for op in INTEGREES:
        if op.ticker == ticker and j < op.date:
            r *= op.rapport
    return r


def ticker_du_fichier(chemin: Path | str) -> str:
    """``SNTS_sn_historique.csv`` -> ``SNTS.sn`` (les indices n'ont pas d'opération)."""
    return Path(chemin).name.replace("_historique.csv", "").replace("_societe.json", "").replace("_", ".", 1)


# ---------------------------------------------------------------------------
# Première séance au nouveau nominal
# ---------------------------------------------------------------------------

def premiere_seance(op: Operation, cloture: pd.Series) -> Optional[pd.Timestamp]:
    """Première séance où la clôture brute est divisée par le rapport ; None si elle n'y est pas
    (opération à venir, ou historique déjà ajusté à la source)."""
    s = pd.to_numeric(cloture, errors="coerce").dropna()
    s = s[s > 0].sort_index()
    s = s[~s.index.duplicated(keep="last")]
    r = (s / s.shift(1)).dropna()
    fen = r[(r.index >= op.date - FENETRE_AVANT) & (r.index <= op.date + FENETRE_APRES)]
    ok = fen[(fen * op.rapport - 1).abs() <= TOLERANCE]
    return pd.Timestamp(ok.index[0]) if len(ok) else None


@lru_cache(maxsize=64)
def _cloture(ticker: str, _mtime: float, dossier: str) -> pd.Series:
    df = pd.read_csv(Path(dossier) / f"{ticker.replace('.', '_', 1)}_historique.csv", sep=";", decimal=",",
                     encoding="utf-8-sig", usecols=["Date", "Cloture"])
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    return df.dropna(subset=["Date"]).set_index("Date")["Cloture"]


def _mtime(chemin: Path) -> float:
    try:
        return chemin.stat().st_mtime
    except OSError:
        return 0.0


@lru_cache(maxsize=16)
def _actives(dossier: str, ops: tuple[Operation, ...], _mtimes: tuple[float, ...]) -> tuple:
    out = []
    for op in ops:
        chemin = Path(dossier) / f"{op.ticker.replace('.', '_', 1)}_historique.csv"
        try:
            cl = _cloture(op.ticker, _mtime(chemin), dossier)
        except (OSError, ValueError, KeyError) as exc:
            # Opération ignorée : dividendes antérieurs et nombre de titres non ajustés
            _log.warning("opération sur %s ignorée, cours illisibles : %s", op.ticker, exc)
            continue
        debut = premiere_seance(op, cl)
        if debut is not None:
            out.append((op, debut))
    return tuple(out)


def actives(dossier: Path | None = None) -> list[tuple[Operation, pd.Timestamp]]:
    """Opérations visibles dans les cours, avec leur première séance au nouveau nominal (calcul
    gardé tant que les fichiers des titres concernés ne changent pas)."""
    dossier = Path(dossier or ACTIONS)
    mtimes = tuple(_mtime(dossier / f"{op.ticker.replace('.', '_', 1)}_historique.csv") for op in OPERATIONS)
    return list(_actives(str(dossier), OPERATIONS, mtimes))


# ---------------------------------------------------------------------------
# Cours et volumes
# ---------------------------------------------------------------------------

def ajuster_cours(df: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """OHLCV d'un titre au nominal le plus récent. ``df`` : colonnes du CSV (``Cloture``…), dates en
    index ou dans une colonne ``Date``. Rend ``df`` lui-même s'il n'y a rien à ajuster."""
    ops = operations(ticker)
    if not ops or df is None or df.empty or "Cloture" not in df.columns:
        return df
    dates = pd.DatetimeIndex(pd.to_datetime(df["Date"] if "Date" in df.columns else df.index, errors="coerce"))
    cloture = pd.Series(pd.to_numeric(df["Cloture"], errors="coerce").to_numpy(), index=dates)
    facteur = pd.Series(1.0, index=range(len(df)))
    for op in ops:
        debut = premiere_seance(op, cloture)
        if debut is not None:
            facteur[(dates < debut)] /= op.rapport
    if (facteur == 1.0).all():
        return df
    out = df.copy()
    f = facteur.to_numpy()
    for col in COLONNES_COURS:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce") * f
    if "Volume_Titres" in out.columns:
        out["Volume_Titres"] = (pd.to_numeric(out["Volume_Titres"], errors="coerce") / f).round()
    if "Variation_Pct" in out.columns:
        # variation recalculée sur les clôtures ajustées, dans l'ordre des dates
        cl = pd.Series(out["Cloture"].to_numpy(), index=dates)
        ordre = cl.sort_index()
        var = (ordre.pct_change() * 100).round(2)
        out["Variation_Pct"] = var.reindex(dates).to_numpy() if dates.is_unique else out["Variation_Pct"]
    return out


# ---------------------------------------------------------------------------
# Dividendes, nombre de titres, portefeuilles
# ---------------------------------------------------------------------------

def ajuster_dividendes(df: pd.DataFrame, ticker: str = "Ticker", date: str = "Date_Detachement",
                       montants: tuple[str, ...] = ("Montant_Net_FCFA", "Montant_Brut_FCFA"),
                       dossier: Path | None = None) -> pd.DataFrame:
    """Dividendes par action au nominal le plus récent : ceux détachés avant la première séance au
    nouveau nominal sont divisés par le rapport (les dividendes publiés ne sont jamais ajustés)."""
    act = actives(dossier)
    if not act or df is None or df.empty or ticker not in df.columns or date not in df.columns:
        return df
    out = df.copy()
    jours = pd.to_datetime(out[date], errors="coerce")
    for op, debut in act:
        m = (out[ticker] == op.ticker) & (jours < debut)
        for col in montants:
            if col in out.columns:
                out.loc[m, col] = pd.to_numeric(out.loc[m, col], errors="coerce") / op.rapport
    return out


def titres(ticker: str, nombre, dossier: Path | None = None):
    """Nombre d'actions dans l'unité des cours chargés : une fiche société pas encore mise à jour
    (``titres_avant``) est multipliée par le rapport une fois l'opération visible dans les cours ;
    une fiche mise à jour avant (``titres_avant`` × rapport) est divisée tant qu'elle ne l'est pas.
    Capitalisation = cours × titres reste ainsi juste avant, pendant et après."""
    if nombre is None or not operations(ticker):
        return nombre
    try:
        n = int(round(float(nombre)))
    except (TypeError, ValueError):
        return nombre
    visibles = {op.cle for op, _debut in actives(dossier)}
    for op in operations(ticker):
        if not op.titres_avant:
            continue
        if op.cle in visibles and n == int(op.titres_avant):
            nombre = type(nombre)(round(float(nombre) * op.rapport))
        elif op.cle not in visibles and n == int(round(op.titres_avant * op.rapport)):
            nombre = type(nombre)(round(float(nombre) / op.rapport))
    return nombre


def ajuster_portefeuille(pf: dict, dossier: Path | None = None) -> bool:
    """Exprime au nouveau nominal ce qu'un portefeuille simulé a enregistré avant l'opération, une
    seule fois (clé ajoutée à ``pf["operations_titres"]``) : lignes achetées et ventes faites avant
    (quantités × rapport, prix ÷ rapport), ordres en attente transmis avant (quantité restante ×
    rapport). Montants, frais et liquidités ne changent pas. Modifie ``pf`` ; rend True si ajusté."""
    if not isinstance(pf, dict):
        return False
    faites = set(pf.get("operations_titres") or [])
    change = False
    for op, debut in actives(dossier):
        if op.cle in faites:
            continue
        r = op.rapport

        def avant(valeur) -> bool:
            d = pd.to_datetime(valeur, errors="coerce")
            return pd.notna(d) and d < debut

        for l in pf.get("lignes") or []:
            if l.get("ticker") == op.ticker and avant(l.get("date_achat")):
                l["quantite"] = int(round(float(l["quantite"]) * r))
                l["prix_achat"] = float(l["prix_achat"]) / r
        for v in pf.get("ventes") or []:
            if v.get("ticker") == op.ticker and avant(v.get("date_vente")):
                v["quantite"] = int(round(float(v["quantite"]) * r))
                v["prix_vente"] = float(v["prix_vente"]) / r
                v["prix_achat"] = float(v["prix_achat"]) / r
        for o in pf.get("ordres") or []:
            if (o.get("ticker") == op.ticker and avant(o.get("cree_le"))
                    and 0 < float(o.get("reste", 0)) < SANS_LIMITE):
                o["reste"] = int(round(float(o["reste"]) * r))
        pf["operations_titres"] = sorted(faites | {op.cle})
        faites.add(op.cle)
        change = True
    return change
