"""Black-Litterman allocation using calibrated Prophet signals as views.

Configuration (revue de novembre 2026, tests dans le moteur de la page Stratégie de BRVM app) :

- A priori : rendements d'équilibre du portefeuille 1/N, ``pi = delta * Sigma * w_eq``. Sans vue,
  l'optimum est le portefeuille équipondéré (sous le plafond par titre). L'ancien a priori nul
  laissait les vues décider seules et rendait ``max_sharpe`` infaisable quand elles étaient toutes
  baissières.
- Vues : la prévision Prophet à 30 jours est recalibrée par régression du rendement réalisé sur le
  rendement prévu, estimée sur les seules prévisions passées dont le résultat est connu
  (``calibrate_views``). Brutes, ces prévisions sont environ 15 fois trop amples (pente proche de
  0,07 sur 2021-2026) et leurs intervalles à 80 % ne contiennent le cours réalisé qu'une fois sur
  trois. Sans pouvoir prédictif mesuré (pente nulle ou négative, moins de 12 dates), pas de vue.
- Incertitude des vues : ``Omega = tau * diag(Sigma)`` (He & Litterman, 1999).
- Optimisation : utilité quadratique avec ``delta = 25`` (inclinaisons modestes autour de 1/N,
  toujours faisable). Avec un a priori nul et ``max_sharpe``, la rotation atteignait 7 fois l'actif
  par an et les frais de 1 % par ordre absorbaient tout l'apport des vues.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Iterable, Mapping, Optional

import numpy as np
import pandas as pd

from .covariance import CovarianceResult
from .signals import TickerSignal

log = logging.getLogger(__name__)

MAX_WEIGHT = 0.25  # cap matches the empirical 0.25 ceiling in the existing HTML
MIN_WEIGHT = 0.0
RISK_AVERSION = 25.0
TAU = 0.05
VIEW_CLIP = 0.30           # prévision brute bornée à ±30 % avant recalibrage
HORIZON_DAYS = 30
CALIBRATION_MIN_DATES = 12
CALIBRATION_MAX_MONTHS = 36
RF_30D = 1.03 ** (HORIZON_DAYS / 365) - 1.0


@dataclass
class Calibration:
    slope: float
    intercept: float
    n_dates: int
    n_obs: int


def calibrate_views(pairs: pd.DataFrame, min_dates: int = CALIBRATION_MIN_DATES) -> Optional[Calibration]:
    """Régression ``réalisé = intercept + pente * prévu`` sur des prévisions passées.

    ``pairs`` : colonnes ``as_of``, ``predicted``, ``realized`` (rendements à 30 jours). Rend None
    s'il y a moins de ``min_dates`` dates de prévision distinctes."""
    if pairs is None or pairs.empty or pairs["as_of"].nunique() < min_dates:
        return None
    x = pairs["predicted"].clip(-VIEW_CLIP, VIEW_CLIP).to_numpy(float)
    y = pairs["realized"].clip(-0.5, 0.5).to_numpy(float)
    if np.ptp(x) <= 0:
        return None
    slope, intercept = np.polyfit(x, y, 1)
    return Calibration(float(slope), float(intercept), int(pairs["as_of"].nunique()), int(len(pairs)))


def realized_pairs(
    forecasts: Iterable[tuple[str, pd.Timestamp, float, float]],
    prices: Mapping[str, pd.Series],
    as_of: pd.Timestamp,
    horizon_days: int = HORIZON_DAYS,
    max_months: int = CALIBRATION_MAX_MONTHS,
) -> pd.DataFrame:
    """Prévisions dont le résultat est connu à ``as_of``, avec leur rendement réalisé.

    ``forecasts`` : (titre, date de prévision, dernier cours, cible à 30 jours). Le rendement réalisé
    est pris sur le dernier cours échangé à date + ``horizon_days``, strictement avant ``as_of``."""
    bas = as_of - pd.DateOffset(months=max_months)
    lignes = []
    for ticker, d, last, target in forecasts:
        d = pd.Timestamp(d)
        fin = d + pd.Timedelta(days=horizon_days)
        s = prices.get(ticker)
        if s is None or d < bas or fin >= as_of or not last or last <= 0:
            continue
        s = s.loc[:fin].dropna()
        if s.empty:
            continue
        lignes.append((d, target / last - 1.0, float(s.iloc[-1]) / last - 1.0))
    return pd.DataFrame(lignes, columns=["as_of", "predicted", "realized"])


def history_forecasts(history: dict) -> list[tuple[str, pd.Timestamp, float, float]]:
    """(titre, date, dernier cours, cible) lus dans signals_history.json, un par titre et par mois
    (le premier du mois) pour ne pas surpondérer les mois où le pipeline a tourné chaque jour."""
    out, vus = [], set()
    for ticker, recs in (history or {}).get("tickers", {}).items():
        for r in sorted(recs, key=lambda r: r.get("as_of", "")):
            d = pd.Timestamp(r["as_of"])
            if (ticker, d.year, d.month) in vus:
                continue
            vus.add((ticker, d.year, d.month))
            out.append((ticker, d, float(r.get("last_price") or 0), float(r.get("target_30d") or 0)))
    return out


def build_views(
    signals: Iterable[TickerSignal],
    tickers: list[str],
    calibration: Optional[Calibration],
) -> dict[str, float]:
    """Vues absolues recalibrées {titre: rendement attendu à 30 jours} ; vide sans calibrage utile."""
    if calibration is None or calibration.slope <= 0:
        return {}
    by_ticker = {s.ticker: s for s in signals}
    views = {}
    for t in tickers:
        s = by_ticker.get(t)
        if s is None or s.last_price <= 0:
            continue
        brut = float(np.clip(s.target_30d / s.last_price - 1.0, -VIEW_CLIP, VIEW_CLIP))
        views[t] = calibration.intercept + calibration.slope * brut
    return views


def optimize_portfolio(
    cov_result: CovarianceResult,
    signals: Iterable[TickerSignal],
    max_weight: float = MAX_WEIGHT,
    calibration: Optional[Calibration] = None,
    risk_aversion: float = RISK_AVERSION,
) -> dict:
    from pypfopt import BlackLittermanModel, EfficientFrontier

    tickers = cov_result.tickers
    cov = cov_result.cov
    w_eq = pd.Series(1.0 / len(tickers), index=tickers)
    pi = risk_aversion * cov.dot(w_eq)                     # équilibre du portefeuille 1/N

    views = build_views(signals, tickers, calibration)
    if views:
        omega = np.diag([TAU * float(cov.loc[t, t]) for t in views])
        bl = BlackLittermanModel(cov_matrix=cov, pi=pi, absolute_views=views, omega=omega, tau=TAU)
        mu, sigma = bl.bl_returns(), bl.bl_cov()
    else:
        log.info("Black-Litterman sans vue (calibrage : %s) : allocation d'équilibre", calibration)
        mu, sigma = pi, cov

    ef = EfficientFrontier(mu, sigma, weight_bounds=(MIN_WEIGHT, max(max_weight, 1.0 / len(tickers))))
    ef.max_quadratic_utility(risk_aversion=risk_aversion)
    weights = ef.clean_weights(cutoff=1e-4)
    perf = ef.portfolio_performance(risk_free_rate=RF_30D, verbose=False)
    return {
        "allocation": {t: float(w) for t, w in weights.items() if w > 0},
        "expected_return_30d": float(perf[0]),
        "expected_volatility_30d": float(perf[1]),
        "sharpe_ratio_30d": float(perf[2]),
        "horizon_days": HORIZON_DAYS,
        "n_views": len(views),
        "calibration": asdict(calibration) if calibration else None,
        "risk_aversion": risk_aversion,
        "covariance": {
            "cond_number_raw": cov_result.cond_number_raw,
            "cond_number_shrunk": cov_result.cond_number_shrunk,
            "used_diagonal_fallback": cov_result.used_fallback,
        },
    }
