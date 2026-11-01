"""Bêta de la page Performances & Risques (quant/beta.py) : régression, périodes en dates du calendrier,
rendements hebdomadaires, bêta glissant et bêtas de tous les titres."""

import numpy as np
import pandas as pd
import pytest

from quant import beta as B
from quant import performances as P


def _paire(beta=1.5, n=400, bruit=0.01, graine=7):
    rng = np.random.default_rng(graine)
    jours = pd.bdate_range("2020-01-01", periods=n)
    x = pd.Series(rng.normal(0.0005, 0.01, n), index=jours)
    y = beta * x + pd.Series(rng.normal(0, bruit, n), index=jours)
    return y, x


def test_regression():
    """Pente retrouvée, intervalle à 95 % qui la contient, R² cohérent avec le bruit ; sans bruit, alpha
    annualisé exact (excès de rendement non expliqué par le bêta)."""
    y, x = _paire()
    e = B.estimer(y, x, "J", taux=0.0)
    assert e["beta"] == pytest.approx(1.5, abs=0.1) and e["ic_bas"] < 1.5 < e["ic_haut"]
    assert e["r2"] == pytest.approx(e["correlation"] ** 2) and e["r2"] > 0.6 and e["n"] == 400
    exact = B.estimer(1.5 * x + 0.0002, x, "J", taux=0.0)
    assert exact["beta"] == pytest.approx(1.5) and exact["alpha"] == pytest.approx(0.0002 * 252)
    rf = (1 + 0.03) ** (1 / 252) - 1                # avec un taux sans risque : alpha de Jensen
    assert B.estimer(1.5 * x + 0.0002, x, "J", taux=0.03)["alpha"] == pytest.approx((0.0002 + 0.5 * rf) * 252)
    assert B.lecture(e["beta"]) == "Offensif" and B.lecture(0.3) == "Très défensif" and B.lecture(-0.2).startswith("Inverse")
    assert np.isnan(B.estimer(y.iloc[:20], x.iloc[:20], "J")["beta"])             # trop peu d'observations


def test_periodes_calendaires_et_semaines():
    """« 1 an » : du même jour l'an dernier, quel que soit le nombre de séances ; semaines au vendredi."""
    fin = pd.Timestamp("2026-10-02")
    assert B.periode("1A", fin) == pd.Timestamp("2025-10-02")
    assert B.periode("6M", fin) == pd.Timestamp("2026-04-02")
    assert B.periode("MAX", fin, pd.Timestamp("2008-01-02")) == pd.Timestamp("2008-01-02")
    prix = P.cours(False)["SNTS.sn"]
    r = B.rendements(prix.loc["2025-01-01":], "S")
    assert (r.index.dayofweek == 4).all()


def test_beta_glissant():
    """Un bêta constant donne un bêta glissant constant, publié une fois la fenêtre remplie."""
    y, x = _paire(beta=0.8, n=600, bruit=0.002)
    g = B.glissant(y, x, 182, "J")
    assert g.index[0] >= x.index[0] + pd.Timedelta(days=181)
    assert g.between(0.7, 0.9).all()


def test_tous_les_titres():
    """Une ligne par titre qui a une référence ; Sonatel suit le BRVM Composite (bêta entre 0,5 et 1,6)."""
    prix = P.cours(False)
    ix = P.indices()["BRVMC"]
    fin = prix.index.max()
    t = B.tous(prix[["SNTS.sn", "SGBC.ci", "ORAC.ci"]], {"SNTS.sn": ix, "SGBC.ci": ix}, B.periode("2A", fin), fin)
    assert list(t.index) == ["SNTS.sn", "SGBC.ci"]
    assert 0.5 < t.loc["SNTS.sn", "beta"] < 1.6 and t.loc["SNTS.sn", "n"] >= 100
