"""Mesures de performance et de risque, aux conventions de BRVM app.

Mêmes formules que l'application (utils.py, pages Performances & Risques et
Simulation Portefeuille) : rendements simples, écart-type sur n-1, 252 séances
par an, bêta = Cov / Var sur des dates communes (20 observations au moins).
Tout chiffre cité par une skill passe par ce module, jamais par les ratios
maison de vectorbt ou de quantstats (autres conventions).

Unités : volatilité et pertes en pourcentage (arrondies à 2 décimales) ; VaR
en fraction (négative) ; ratios sans unité ; `None` quand l'échantillon ne
suffit pas.
"""

from __future__ import annotations

import math

import numpy as np

SEANCES_PAR_AN = 252
OBSERVATIONS_MIN_CORRELATION = 31
OBSERVATIONS_MIN_BETA = 20  # utils.calculate_beta


def _tableau(x) -> np.ndarray:
    a = np.asarray(x, dtype=float)
    return a[~np.isnan(a)]


def rendements(valeurs) -> np.ndarray:
    """Rendements simples d'une suite de valeurs."""
    v = _tableau(valeurs)
    return v[1:] / v[:-1] - 1 if len(v) > 1 else np.array([])


def volatilite_annualisee(r, periodes: int = SEANCES_PAR_AN) -> float | None:
    """std(r, n-1) × sqrt(252) × 100, comme calculate_descriptive_stats."""
    r = _tableau(r)
    if len(r) < 2:
        return None
    return round(float(np.std(r, ddof=1)) * math.sqrt(periodes) * 100, 2)


def sharpe(r, taux_sans_risque: float = 0.0, periodes: int = SEANCES_PAR_AN) -> float | None:
    """(moyenne × 252 − taux) / (std × sqrt(252)). Taux nul : formule de la page Simulation."""
    r = _tableau(r)
    if len(r) < 2 or np.std(r, ddof=1) == 0:
        return None
    return round((float(np.mean(r)) * periodes - taux_sans_risque)
                 / (float(np.std(r, ddof=1)) * math.sqrt(periodes)), 4)


def sortino(r, taux_sans_risque: float = 0.0, periodes: int = SEANCES_PAR_AN) -> float | None:
    """Comme sharpe, avec l'écart-type des seuls rendements négatifs (page Simulation)."""
    r = _tableau(r)
    baisse = r[r < 0]
    if len(baisse) < 2 or np.std(baisse, ddof=1) == 0:
        return None
    return round((float(np.mean(r)) * periodes - taux_sans_risque)
                 / (float(np.std(baisse, ddof=1)) * math.sqrt(periodes)), 4)


def var_historique(r, niveau: float = 0.95) -> float | None:
    """Quantile 1 − niveau des rendements (fraction négative) : la perte d'une période sur 20."""
    r = _tableau(r)
    if len(r) < 20:
        return None
    return float(np.quantile(r, 1 - niveau))


def courbe_drawdown(points) -> list[tuple]:
    """[(date, perte en % depuis le plus haut, ≤ 0)] ; None pour une valeur manquante."""
    rendu, sommet = [], None
    for date, v in points:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            rendu.append((date, None))
            continue
        sommet = v if sommet is None else max(sommet, v)
        rendu.append((date, round((v / sommet - 1) * 100, 4) if sommet else None))
    return rendu


def drawdown_maximum(valeurs) -> float | None:
    """Plus forte baisse depuis un plus haut, en % positif."""
    v = _tableau(valeurs)
    if len(v) < 2:
        return None
    return round(float(-(v / np.maximum.accumulate(v) - 1).min()) * 100, 2)


def calmar(performance_pct: float, jours: int, drawdown_pct: float | None) -> float | None:
    """Performance annualisée (sur la durée calendaire) / perte maximale."""
    if not drawdown_pct or jours <= 0 or performance_pct is None:
        return None
    annuelle = ((1 + performance_pct / 100) ** (365 / jours) - 1) * 100
    return round(annuelle / drawdown_pct, 4)


def correlation(a, b) -> float | None:
    """Corrélation de Pearson, séries alignées par la fin ; None sous 31 observations."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    n = min(len(a), len(b))
    a, b = a[len(a) - n:], b[len(b) - n:]
    ok = ~(np.isnan(a) | np.isnan(b))
    a, b = a[ok], b[ok]
    if len(a) < OBSERVATIONS_MIN_CORRELATION or a.std() == 0 or b.std() == 0:
        return None
    return round(float(np.corrcoef(a, b)[0, 1]), 4)


def beta_glissant(prix: dict, prix_reference: dict, fenetre: int) -> list[tuple]:
    """Bêta glissant [(date, bêta)] sur les dates communes aux deux séries de prix.

    Rendements d'une date commune à la suivante ; bêta = Cov / Var (n-1) sur
    `fenetre` rendements, comme utils.calculate_rolling_beta ; None sous 20.
    `fenetre = nombre de dates - 1` donne un seul bêta, sur toute la période.
    """
    dates = sorted(set(prix) & set(prix_reference))
    if len(dates) < 2:
        return []
    p = np.array([prix[x] for x in dates], dtype=float)
    q = np.array([prix_reference[x] for x in dates], dtype=float)
    ra, rb = p[1:] / p[:-1] - 1, q[1:] / q[:-1] - 1
    rendu = []
    for i in range(fenetre, len(ra) + 1):
        x, y = ra[i - fenetre:i], rb[i - fenetre:i]
        ok = ~(np.isnan(x) | np.isnan(y))
        x, y = x[ok], y[ok]
        if len(x) < OBSERVATIONS_MIN_BETA or np.var(y, ddof=1) == 0:
            rendu.append((dates[i], None))
        else:
            rendu.append((dates[i], round(float(np.cov(x, y, ddof=1)[0, 1] / np.var(y, ddof=1)), 4)))
    return rendu
