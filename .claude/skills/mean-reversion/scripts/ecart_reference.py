#!/usr/bin/env python3
"""Écart d'un titre à sa référence : cointégration en diagnostic, écart normé pour un acheteur.

    .venv/Scripts/python -W ignore ecart_reference.py SGBC --reference SIKATR
    .venv/Scripts/python -W ignore ecart_reference.py SNTS --reference BRVMC
    .venv/Scripts/python -W ignore ecart_reference.py --scanner --reference SIKATR

Repris de cointegration-analysis, sans la jambe vendeuse : on ne vend jamais la
référence à découvert. L'écart sert à choisir QUAND acheter un titre
sous-évalué face à sa référence, ou QUAND alléger un titre détenu devenu cher.

Écart du jour = log(titre) - alpha - beta * log(référence), avec alpha et beta
estimés sur les `--estimation` séances PRÉCÉDENTES seulement : aucun
paramètre ne connaît l'avenir. Cours corrigés des dividendes par défaut : sans
cela, chaque détachement fait passer le titre pour sous-évalué.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller, coint
from statsmodels.tsa.vector_ar.vecm import coint_johansen

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mean-reversion" / "scripts"))
import donnees as d  # noqa: E402
from retour_moyenne import ar1, cloture  # noqa: E402


def paire(code, ref, debut, fin, ajuste):
    y, _ = cloture(code, debut, fin, ajuste)
    x, _ = cloture(ref, debut, fin, ajuste)
    dates = y.index.intersection(x.index)
    return np.log(y[dates]), np.log(x[dates])


def diagnostic(y: pd.Series, x: pd.Series) -> dict:
    p_yx = coint(y, x, trend="c", autolag="aic")[1]
    p_xy = coint(x, y, trend="c", autolag="aic")[1]
    beta, alpha = np.polyfit(x, y, 1)
    residu = (y - alpha - beta * x).values
    jo = coint_johansen(np.column_stack([y, x]), det_order=0, k_ar_diff=1)
    return {"p_yx": p_yx, "p_xy": p_xy, "beta": beta, "alpha": alpha,
            "johansen_r0": jo.lr1[0] > jo.cvt[0, 1], "trace": jo.lr1[0], "seuil_trace": jo.cvt[0, 1],
            "demi_vie": ar1(residu)["demi_vie"], "p_adf_residu": adfuller(residu, autolag="AIC")[1]}


def ecart_glissant(y: pd.Series, x: pd.Series, fenetre: int) -> pd.DataFrame:
    """alpha, beta et dispersion estimés sur [t - fenetre, t - 1], appliqués au jour t."""
    vx = x.rolling(fenetre).var(ddof=0).shift()
    vy = y.rolling(fenetre).var(ddof=0).shift()
    cxy = y.rolling(fenetre).cov(x, ddof=0).shift()
    beta = cxy / vx
    alpha = y.rolling(fenetre).mean().shift() - beta * x.rolling(fenetre).mean().shift()
    dispersion = np.sqrt((vy - cxy**2 / vx).clip(lower=1e-12))
    ecart = y - alpha - beta * x
    return pd.DataFrame({"beta": beta, "ecart": ecart, "z": ecart / dispersion}).dropna()


def une_paire(a) -> None:
    y, x = paire(a.code, a.reference, a.debut, a.fin, not a.brut)
    print(f"log({a.code}) contre log({a.reference}) : {len(y)} dates communes du {y.index.min().date()} "
          f"au {y.index.max().date()}, cours {'bruts' if a.brut else 'corrigés des dividendes'}")
    if len(y) < a.estimation + 60:
        print(f"⚠️ historique trop court pour une estimation sur {a.estimation} séances : réduire --estimation")
    g = diagnostic(y, x)
    print(f"\nEngle-Granger : p = {g['p_yx']:.3f} (titre sur référence), {g['p_xy']:.3f} (sens inverse)")
    print(f"Johansen, trace pour r = 0 : {g['trace']:.1f} contre {g['seuil_trace']:.1f} à 95 % "
          f"({'une relation' if g['johansen_r0'] else 'aucune relation'})")
    print(f"Sur toute la période : beta {g['beta']:.2f}, demi-vie de l'écart "
          f"{g['demi_vie']:.0f} séances" if np.isfinite(g["demi_vie"]) else
          f"Sur toute la période : beta {g['beta']:.2f}, demi-vie infinie")
    eg = min(g["p_yx"], g["p_xy"]) < 0.05
    cointegre = eg and g["johansen_r0"]
    if eg != g["johansen_r0"]:
        print(">>> les deux tests se contredisent : PAS de conclusion, donc pas de signal")
    else:
        print(">>> " + ("cointégrés à 5 % : l'écart a tendance à se refermer" if cointegre else
                        "PAS cointégrés : l'écart peut dériver sans limite, un écart normé n'y est pas un signal"))

    e = ecart_glissant(y, x, a.estimation)
    if e.empty:
        return
    b = e["beta"].iloc[-252:]
    print(f"\nBeta estimé sur les {a.estimation} séances précédentes : aujourd'hui {e['beta'].iloc[-1]:.2f}, "
          f"sur un an de {b.min():.2f} à {b.max():.2f}")
    z = e["z"].iloc[-1]
    print(f"Écart normé au {e.index[-1].date()} : {z:+.2f}")
    if cointegre and z < -a.seuil:
        print(f"   {a.code} sous-évalué face à {a.reference} : candidat à l'achat en J+1, un jour d'échange")
    elif cointegre and z > a.seuil:
        print(f"   {a.code} cher face à {a.reference} : alléger s'il est détenu ; ne rien vendre à découvert")
    else:
        print("   pas de signal")
    print(f"   Séances passées sous -{a.seuil} : {int((e['z'] < -a.seuil).sum())} sur {len(e)}")


def scanner(a) -> None:
    lignes = []
    for t in d.univers(a.debut, a.fin):
        y, x = paire(t, a.reference, a.debut, a.fin, not a.brut)
        if len(y) < a.estimation + 60:
            continue
        g = diagnostic(y, x)
        z = ecart_glissant(y, x, a.estimation)["z"]
        lignes.append({"titre": t, "p": min(g["p_yx"], g["p_xy"]), "beta": g["beta"],
                       "demi_vie": g["demi_vie"], "z": z.iloc[-1] if len(z) else np.nan})
    df = pd.DataFrame(lignes).sort_values("p")
    print(f"{len(df)} titres de l'univers contre {a.reference}, depuis {a.debut}")
    print(f"Au seuil de 5 %, le hasard seul en déclare environ {0.05 * len(df):.0f} cointégrés.\n")
    print(f"{'titre':<10} {'p EG':>6} {'beta':>6} {'demi-vie':>9} {'écart normé':>12}")
    for _, l in df[df["p"] < 0.10].iterrows():
        dv = f"{l['demi_vie']:.0f}" if np.isfinite(l["demi_vie"]) else "infinie"
        print(f"{l['titre']:<10} {l['p']:6.3f} {l['beta']:6.2f} {dv:>9} {l['z']:+12.2f}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("code", nargs="?")
    p.add_argument("--reference", default="BRVMC", help="indice (BRVMC, SIKATR, BRVM-TEL...) ou titre")
    p.add_argument("--debut", default="2019-01-01")
    p.add_argument("--fin", default=None)
    p.add_argument("--estimation", type=int, default=504, help="séances d'estimation de alpha et beta")
    p.add_argument("--seuil", type=float, default=2.0)
    p.add_argument("--brut", action="store_true")
    p.add_argument("--scanner", action="store_true", help="tout l'univers contre la référence")
    a = p.parse_args()
    if a.scanner:
        scanner(a)
    elif a.code:
        une_paire(a)
    else:
        p.error("un titre, ou --scanner")


if __name__ == "__main__":
    main()
