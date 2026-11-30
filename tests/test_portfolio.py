"""Tests de l'allocation Black-Litterman : a priori 1/N, vues recalibrées, toujours faisable."""
from __future__ import annotations

import numpy as np
import pandas as pd

from quant.covariance import CovarianceResult
from quant.portfolio import (Calibration, build_views, calibrate_views, history_forecasts,
                             optimize_portfolio, realized_pairs)
from quant.signals import TickerSignal

TICKERS = ["A", "B", "C", "D", "E"]


def _cov() -> CovarianceResult:
    rng = np.random.default_rng(0)
    r = rng.normal(0, 0.015, (400, len(TICKERS)))
    c = np.cov(r.T) * 21
    return CovarianceResult(pd.DataFrame(c, index=TICKERS, columns=TICKERS), TICKERS, 1.0, 1.0, False)


def _sig(t: str, chg: float) -> TickerSignal:
    return TickerSignal(t, 100.0, "2026-11-27", "NEUTRE", "Basse", 100 * (1 + chg), "UP", 100 * (1 + chg),
                        90.0, 110.0, "2023-11-27", "2026-11-27", 700, 0.1)


def test_sans_calibrage_allocation_d_equilibre_proche_de_1_sur_n():
    opt = optimize_portfolio(_cov(), [_sig(t, 0.05) for t in TICKERS], calibration=None)
    w = pd.Series(opt["allocation"]).reindex(TICKERS).fillna(0)
    assert opt["n_views"] == 0
    assert np.allclose(w, 0.2, atol=0.02)


def test_vues_toutes_baissieres_restent_optimisables():
    cal = Calibration(slope=0.07, intercept=0.0, n_dates=24, n_obs=500)
    opt = optimize_portfolio(_cov(), [_sig(t, -0.15) for t in TICKERS], calibration=cal)
    assert abs(sum(opt["allocation"].values()) - 1) < 1e-3


def test_vue_haussiere_incline_le_portefeuille():
    cal = Calibration(slope=0.07, intercept=0.0, n_dates=24, n_obs=500)
    sigs = [_sig("A", 0.25)] + [_sig(t, 0.0) for t in TICKERS[1:]]
    w = pd.Series(optimize_portfolio(_cov(), sigs, calibration=cal)["allocation"])
    assert w["A"] > w.drop("A").max()
    assert w["A"] <= 0.25 + 1e-6


def test_vues_ignorees_si_pente_negative():
    cal = Calibration(slope=-0.02, intercept=0.0, n_dates=24, n_obs=500)
    assert build_views([_sig("A", 0.1)], ["A"], cal) == {}


def test_calibrage_retrouve_la_pente():
    rng = np.random.default_rng(1)
    dates = np.repeat(pd.date_range("2024-01-01", periods=24, freq="MS"), 30)
    prevu = rng.normal(0, 0.06, len(dates))
    realise = 0.01 + 0.1 * prevu + rng.normal(0, 0.01, len(dates))
    cal = calibrate_views(pd.DataFrame({"as_of": dates, "predicted": prevu, "realized": realise}))
    assert abs(cal.slope - 0.1) < 0.02 and cal.n_dates == 24
    assert calibrate_views(pd.DataFrame({"as_of": dates[:30], "predicted": prevu[:30],
                                         "realized": realise[:30]})) is None   # une seule date


def test_realized_pairs_sans_information_future():
    prix = pd.Series([100.0, 110.0, 120.0], index=pd.to_datetime(["2026-01-02", "2026-01-30", "2026-03-02"]))
    fc = [("A", pd.Timestamp("2026-01-02"), 100.0, 105.0)]
    # au 31/01 le résultat (02/02) n'est pas encore connu
    assert realized_pairs(fc, {"A": prix}, pd.Timestamp("2026-01-31")).empty
    p = realized_pairs(fc, {"A": prix}, pd.Timestamp("2026-03-15"))
    assert abs(p["realized"].iloc[0] - 0.10) < 1e-12 and abs(p["predicted"].iloc[0] - 0.05) < 1e-12


def test_history_forecasts_un_par_mois():
    h = {"tickers": {"A": [{"as_of": "2026-01-02", "last_price": 10, "target_30d": 11},
                           {"as_of": "2026-01-15", "last_price": 10, "target_30d": 9},
                           {"as_of": "2026-02-02", "last_price": 10, "target_30d": 10}]}}
    out = history_forecasts(h)
    assert [d.day for _, d, _, _ in out] == [2, 2] and out[0][3] == 11
