#!/usr/bin/env python3
"""Prévision de volatilité EWMA et GARCH(1,1) sur un titre ou un indice BRVM.

    .venv/Scripts/python -W ignore prevision_volatilite.py BRVMC --debut 2015-01-01
    .venv/Scripts/python -W ignore prevision_volatilite.py BRVMC --debut 2015-01-01 --loi student

Le GARCH est estimé par la bibliothèque `arch` (8.0), loi normale par défaut.
La loi de Student (`--loi student`) convient ou non selon la liquidité du
titre, la fréquence des rendements et le traitement des rendements nuls
(séances échangées à cours inchangé) : sur les rendements quotidiens bruts de
2019-2026, elle rend une persistance de 1 pour SNTS, SGBC, ORAC et ETIT. Le
script signale ces cas ; mesures dans references/estimateurs.md, §4.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from arch import arch_model
from statsmodels.stats.diagnostic import het_arch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "volatility-modeling" / "scripts"))
import donnees as d  # noqa: E402
from volatilite import rendements  # noqa: E402

AN = d.SEANCES_PAR_AN
HORIZONS = (1, 5, 20, 60, 120, 252)


def ajuster_garch(r_decimal: np.ndarray, loi: str = "normale") -> dict:
    """GARCH(1,1) : s2_t = omega + alpha * r2_{t-1} + beta * s2_{t-1}, estimé par `arch`.

    Estimé sur des rendements en POURCENTAGE : en décimal, omega vaut 1e-6 et
    l'optimiseur s'arrête sur son point de départ. Moyenne nulle : les
    rendements arrivent centrés.
    """
    res = arch_model(r_decimal * 100, mean="Zero", vol="GARCH", p=1, q=1,
                     dist="t" if loi == "student" else "normal", rescale=False).fit(disp="off")
    p, se = res.params, res.std_err
    omega, alpha, beta = p["omega"], p["alpha[1]"], p["beta[1]"]
    persistance = alpha + beta
    # variance attendue à chaque horizon, de la séance suivante à max(HORIZONS)
    previsions = res.forecast(horizon=max(HORIZONS), reindex=False).variance.values[-1] / 1e4
    return {
        "alpha": alpha, "beta": beta, "persistance": persistance,
        "se_alpha": se["alpha[1]"], "se_beta": se["beta[1]"], "nu": p.get("nu", np.nan),
        "v_long": omega / (1 - persistance) / 1e4 if persistance < 1 else np.inf,
        "previsions": previsions, "residus": np.asarray(res.std_resid),
        "converge": res.convergence_flag == 0,
        "demi_vie": np.log(0.5) / np.log(persistance) if 0 < persistance < 1 else np.inf,
    }


def prevision(g: dict, h: int) -> float:
    """Variance attendue dans h séances : V_L + (alpha + beta)^(h-1) * (s2_{t+1} - V_L), calculée par arch."""
    return g["previsions"][h - 1]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("code")
    p.add_argument("--debut", default=None)
    p.add_argument("--fin", default=None)
    p.add_argument("--lambda-ewma", type=float, default=0.94)
    p.add_argument("--loi", choices=("normale", "student"), default="normale")
    a = p.parse_args()

    r = rendements(a.code, a.debut, a.fin)
    if len(r) < 250:
        sys.exit(f"{a.code} : {len(r)} rendements ; un GARCH en demande au moins 250")
    nuls = (r == 0).mean()
    print(f"{a.code} : {len(r)} rendements du {r.index.min().date()} au {r.index.max().date()}, "
          f"{nuls:.0%} nuls")
    if nuls > 0.3:
        print("⚠️ plus de 30 % de rendements nuls : le GARCH y lit du calme qui n'est que de l'absence d'échange")
    if (r.abs() >= d.LIMITE_VARIATION - 1e-3).mean() > 0.01:
        print(f"Séances à la limite de ±{d.LIMITE_VARIATION:.1%} : {(r.abs() >= d.LIMITE_VARIATION - 1e-3).mean():.1%} "
              "(la limite tronque les chocs, qui s'étalent sur plusieurs séances)")

    x = (r - r.mean()).values
    stat, pval, _, _ = het_arch(x, nlags=5)
    print(f"Test ARCH d'Engle (5 retards) : p = {pval:.3g} "
          + ("(grappes de volatilité : un GARCH a un sens)" if pval < 0.05 else "(pas d'effet ARCH détecté)"))

    lam = a.lambda_ewma
    v = np.empty(len(x))
    v[0] = np.var(x[:20])
    for t in range(1, len(x)):
        v[t] = lam * v[t - 1] + (1 - lam) * x[t - 1] ** 2
    v_ewma = lam * v[-1] + (1 - lam) * x[-1] ** 2

    g = ajuster_garch(x, a.loi)
    print(f"\nGARCH(1,1), loi {a.loi}, {'convergé' if g['converge'] else '⚠️ NON convergé'} : "
          f"alpha {g['alpha']:.3f} (± {g['se_alpha']:.3f}), beta {g['beta']:.3f} (± {g['se_beta']:.3f}), "
          f"persistance {g['persistance']:.3f}, demi-vie d'un choc {g['demi_vie']:.0f} séances")
    if a.loi == "student":
        print(f"Degrés de liberté de la loi de Student : {g['nu']:.1f} "
              "(sous 10 : queues épaisses ; sous 4 : chocs extrêmes fréquents)")
    long_terme = f"{np.sqrt(g['v_long'] * AN) * 100:.1f} %" if np.isfinite(g["v_long"]) else "indéfinie (persistance ≥ 1)"
    print(f"Volatilité de long terme : {long_terme} ; "
          f"historique sur la période : {d.mesures.volatilite_annualisee(r.values):.1f} %")
    z = g["residus"]
    print(f"Résidus standardisés : écart-type {z.std():.2f}, kurtosis en excès {pd.Series(z).kurt():.1f}")
    rapport = np.sqrt(g["v_long"]) / r.std(ddof=1)
    if (not g["converge"] or g["alpha"] >= 0.5 or g["persistance"] > 0.995 or g["nu"] < 3
            or not 0.7 < rapport < 1.4):
        print("⚠️ GARCH mal ajusté (alpha ≥ 0,5, persistance proche de 1, moins de 3 degrés de liberté "
              "ou long terme loin de l'historique) : s'en tenir à la volatilité historique et à l'EWMA")

    print(f"\nPrévision (volatilité annualisée d'une séance, puis cumulée jusqu'à l'horizon) :")
    print("  horizon   EWMA   GARCH   GARCH cumulée")
    cumul = 0.0
    for h in range(1, max(HORIZONS) + 1):
        vh = prevision(g, h)
        cumul += vh
        if h in HORIZONS:
            print(f"  {h:>7}  {np.sqrt(v_ewma * AN) * 100:5.1f}  {np.sqrt(vh * AN) * 100:6.1f}  "
                  f"{np.sqrt(cumul / h * AN) * 100:12.1f}")
    print("\nEWMA : prévision plate. GARCH : retour vers la volatilité de long terme.")


if __name__ == "__main__":
    main()
