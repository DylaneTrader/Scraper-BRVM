"""Régime de marché `mm_50_200_filtre` : la règle de BRVM app (quant/regime.py), importée.

Trois comparaisons, chacune filtrée (écart de plus de 1 % pendant 3 séances
consécutives, sinon l'état précédent est conservé) :

    direction   : prix vs MM200  -> camp BULL (au-dessus) ou BEAR (au-dessous)
    structure   : MM50 vs MM200
    court terme : prix vs MM50

    BULL : MM50 > MM200 et prix > MM50 -> strong_bull
           MM50 > MM200 et prix < MM50 -> correction
           MM50 < MM200                -> transition_haussiere
    BEAR : MM50 > MM200                -> transition_baissiere
           MM50 < MM200 et prix > MM50 -> rebond
           MM50 < MM200 et prix < MM50 -> strong_bear

« indetermine » tant que la MM200 manque. La règle n'est PAS recopiée ici :
elle vient de quant/regime.py (page Overview de l'app), la seule définition du
régime pour l'app et toutes les skills. Une autre méthode reste une étude tant
que l'utilisateur ne l'a pas adoptée dans l'app.
"""

from __future__ import annotations

import sys

import pandas as pd

from donnees import RACINE

sys.path.insert(0, str(RACINE))
from quant import regime as _app  # noqa: E402  (règle de l'application, jamais recopiée)

METHODE_ACTIVE = {"code": "mm_50_200_filtre", "methode": "moyennes_filtrees",
                  "parametres": {"mm_moyen": _app.MM_MOYEN, "mm_long": _app.MM_LONG,
                                 "bande": _app.BANDE_DEFAUT, "confirmation": _app.CONFIRMATION_DEFAUT}}

# code -> libellé de l'app
_CODES = {"Strong Bull": "strong_bull", "Correction": "correction",
          "Transition haussière": "transition_haussiere", "Transition baissière": "transition_baissiere",
          "Rebond": "rebond", "Strong Bear": "strong_bear"}
_FORMES = {
    "strong_bull": "P > MM200 ; MM50 > MM200 ; P > MM50",
    "correction": "P > MM200 ; MM50 > MM200 ; P < MM50",
    "transition_haussiere": "P > MM200 ; MM50 < MM200",
    "transition_baissiere": "P < MM200 ; MM50 > MM200",
    "rebond": "P < MM200 ; MM50 < MM200 ; P > MM50",
    "strong_bear": "P < MM200 ; MM50 < MM200 ; P < MM50",
}
REGIMES = {code: {"libelle": lib, "camp": "BULL" if _app.HAUSSIER[lib] else "BEAR", "forme": _FORMES[code],
                  "lecture": _app.LECTURE[lib]}
           for lib, code in _CODES.items()}
REGIMES["indetermine"] = {"libelle": "Indéterminé", "camp": None, "forme": "MM200 incomplète", "lecture": ""}
ORDRE = list(_CODES.values())
PART_BAS, PART_HAUT = _app.PART_BAS, _app.PART_HAUT


def classer(cloture: pd.Series, **parametres) -> pd.DataFrame:
    """Régime de chaque date d'une série de clôtures (colonnes cloture, mm_moyen, mm_long, regime, camp).

    `parametres` : mm_moyen, mm_long, bande, confirmation ; par défaut ceux de METHODE_ACTIVE.
    """
    p = {**METHODE_ACTIVE["parametres"], **parametres}
    df = _app.classer(cloture, p["mm_moyen"], p["mm_long"], p["bande"], p["confirmation"])
    df = df.rename(columns={"prix": "cloture"})
    df["regime"] = df["regime"].map(_CODES).fillna("indetermine")
    df["camp"] = df["regime"].map(lambda c: REGIMES[c]["camp"])
    return df


def participation(cours: pd.DataFrame, mm_long: int | None = None) -> pd.Series:
    """% des titres cotés depuis au moins `mm_long` séances au-dessus de leur propre MM `mm_long`."""
    return _app.participation(cours, mm_long or METHODE_ACTIVE["parametres"]["mm_long"])


def zone_participation(pct: float) -> str:
    """Large (≥ 60 %), Mitigée ou Faible (≤ 40 %)."""
    return _app.zone_participation(pct)
