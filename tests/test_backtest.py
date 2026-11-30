"""Tests du backtest walk-forward : un mois non optimisable ne doit pas faire échouer le tout."""
from __future__ import annotations

import numpy as np
import pandas as pd
from pypfopt.exceptions import OptimizationError

import quant.backtest as B
from quant.data_loader import LoadResult


def _resultat(ticker: str, seed: int) -> LoadResult:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2025-01-01", "2026-06-30")
    prix = 100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(dates))))
    df = pd.DataFrame({"ds": dates, "y": prix, "volume": 100})
    return LoadResult(ticker=ticker, df=df, illiquid_ratio=0.0,
                      rows_raw=len(df), rows_kept=len(df), excluded=False)


def test_walk_forward_saute_un_mois_dont_l_optimisation_est_infaisable(monkeypatch):
    results = [_resultat("A", 1), _resultat("B", 2), _resultat("C", 3)]
    monkeypatch.setattr(B, "forecast_ticker", lambda r, as_of: object())
    monkeypatch.setattr(B, "estimate_covariance", lambda results, as_of: object())

    appels = {"n": 0}

    def optimiser(cov, signals, **kw):
        appels["n"] += 1
        if appels["n"] == 2:
            raise OptimizationError("Solver status: infeasible_inaccurate")
        return {"allocation": {"A": 0.5, "B": 0.5}}

    monkeypatch.setattr(B, "optimize_portfolio", optimiser)

    bt = B.run_walk_forward(results, pd.Timestamp("2025-06-01"), pd.Timestamp("2026-03-01"))

    assert appels["n"] >= 3                      # le backtest a continué après l'échec
    assert len(bt.dates) == len(bt.algo) > 3
