"""
fiscalite.py
============

Impôt sur le revenu des valeurs mobilières (IRVM) retenu sur les dividendes, et profil fiscal du
membre. Une seule définition, lue par le scraper des dividendes et par tous les lecteurs de data/.

Depuis l'exercice 2024, la BRVM publie le dividende **brut** des titres ivoiriens, l'IRVM n'étant
plus le même pour tous : 12 % pour un particulier (personne physique), 10 % pour une personne morale
ou un institutionnel. Orange CI, exercice 2024 : 750 FCFA brut, 660 net pour un particulier, 675
pour une personne morale. Un dividende **exceptionnel** publié brut (marqué « # » au calendrier de
paiement de la BRVM) supporte 17 % (particulier) et 15 % (personne morale) : FILTISAC, exercice
2024, 680,67 FCFA brut exceptionnel en plus des 1 320 FCFA ordinaires (détachement du
26/09/2025). Les autres dividendes sont publiés nets, retenue unique déjà faite : le
même net vaut pour tous les profils.

``data/dividendes/dividendes.csv`` garde le brut (``Montant_Brut_FCFA``) quand il est connu, et un
net au taux par défaut du particulier (``Montant_Net_FCFA``). À la lecture, ``appliquer`` recalcule
ce net au taux du profil actif. Le profil actif vaut pour le fil d'exécution courant (un script,
une application qui lit ces données) ; ``regler`` le change. Par défaut : particulier, taux par défaut.

Ne dépend d'aucune interface ; n'écrit rien.
"""

from __future__ import annotations

from contextvars import ContextVar

import pandas as pd

PROFILS = {"particulier": "Particulier (personne physique)",
           "institutionnel": "Personne morale ou institutionnel"}
PROFIL_DEFAUT = "particulier"
TAUX_DEFAUT = {"particulier": 12.0, "institutionnel": 10.0}  # IRVM sur les dividendes, en %
TAUX_EXCEPTIONNEL = {"particulier": 17.0, "institutionnel": 15.0}  # IRVM d'un dividende exceptionnel, en %
NATURE_EXCEPTIONNEL = "brut_exceptionnel"   # colonne Nature_Montant du fichier des dividendes

_actif: ContextVar[tuple[str, float]] = ContextVar(
    "fiscalite_dividendes", default=(PROFIL_DEFAUT, TAUX_DEFAUT[PROFIL_DEFAUT]))


def taux_valides(taux: dict | None) -> dict[str, float]:
    """Taux par profil, en %, complétés par les taux par défaut ; un taux hors de [0, 50] est ignoré."""
    out = dict(TAUX_DEFAUT)
    for profil, valeur in (taux or {}).items():
        try:
            v = float(valeur)
        except (TypeError, ValueError):
            continue
        if profil in PROFILS and 0 <= v <= 50:
            out[profil] = v
    return out


def regler(profil: str | None, taux: dict | None = None) -> tuple[str, float]:
    """Règle le profil fiscal du fil courant ; ``taux`` : {profil: taux en %} de l'administrateur."""
    p = profil if profil in PROFILS else PROFIL_DEFAUT
    valeur = (p, taux_valides(taux)[p])
    _actif.set(valeur)
    return valeur


def actif() -> tuple[str, float]:
    """(profil, taux en %) du fil courant : à mettre dans la clé de cache de tout calcul qui crédite
    un dividende."""
    return _actif.get()


def taux_exceptionnel(profil: str | None = None) -> float:
    """IRVM (en %) d'un dividende exceptionnel publié brut, pour ``profil`` (par défaut le profil actif)."""
    return TAUX_EXCEPTIONNEL.get(profil or actif()[0], TAUX_EXCEPTIONNEL[PROFIL_DEFAUT])


def net(brut, taux: float | None = None, exceptionnel: bool = False):
    """Montant net d'IRVM au taux donné (par défaut, celui du profil actif ; dividende exceptionnel :
    17 % ou 15 % selon le profil)."""
    t = (taux_exceptionnel() if exceptionnel else actif()[1]) if taux is None else float(taux)
    return brut * (1 - t / 100)


def appliquer(df: pd.DataFrame | None, brut: str = "Montant_Brut_FCFA",
              net_col: str = "Montant_Net_FCFA") -> pd.DataFrame | None:
    """Net au taux du profil actif là où le brut est connu ; un montant publié net reste tel quel. Une ligne
    dont ``Nature_Montant`` vaut ``brut_exceptionnel`` est nette au taux du dividende exceptionnel."""
    if df is None or brut not in df.columns or net_col not in df.columns:
        return df
    b = pd.to_numeric(df[brut], errors="coerce")
    out = df.copy()
    exc = (out["Nature_Montant"].astype(str).str.strip().eq(NATURE_EXCEPTIONNEL) if "Nature_Montant" in out.columns
           else pd.Series(False, index=out.index))
    calcule = net(b).where(~exc, net(b, exceptionnel=True))
    out[net_col] = pd.to_numeric(out[net_col], errors="coerce").where(b.isna(), calcule.round(4))
    return out
