#!/usr/bin/env python3
"""Volatilité d'un titre ou d'un indice BRVM : estimateurs, fenêtres, cône.

    .venv/Scripts/python -W ignore volatilite.py SNTS
    .venv/Scripts/python -W ignore volatilite.py BRVMC --debut 2015-01-01

La volatilité simple est celle de BRVM app (`d.mesures.volatilite_annualisee` :
écart-type population, 252 séances). Les estimateurs sur cours extrêmes
(Parkinson, Garman-Klass, Yang-Zhang) ne sont calculés que depuis 2019 : avant,
la table ne porte que la clôture recopiée dans les quatre cours.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

AN = d.SEANCES_PAR_AN
DEBUT_OHLC = "2019-01-01"  # avant : ouverture = plus haut = plus bas = clôture sur 100 % des lignes
LAMBDA_EWMA = 0.94
FENETRES = (20, 60, 120, 252)
CENTILES = (5, 25, 50, 75, 95)


def est_indice(code: str) -> bool:
    try:
        d.tickers(code)
        return False
    except KeyError:
        return True


def rendements(code: str, debut=None, fin=None) -> pd.Series:
    """Rendements entre deux séances d'échange, sans les jours sans échange."""
    if est_indice(code):
        return d.indices(code, debut, fin)[code].pct_change().dropna()
    return d.rendements(code, debut, fin).iloc[:, 0].dropna()


def seances_couvertes(code: str, r: pd.Series) -> pd.Series:
    """Nombre de séances BRVM couvertes par chaque rendement (1, ou plus après un jour sans échange)."""
    cal = d.seances(r.index.min() - pd.Timedelta(days=15), r.index.max())
    pos = pd.Series(np.searchsorted(cal, r.index), index=r.index)
    ech = d.echanges(code, cal.min(), cal.max()).iloc[:, 0] if not est_indice(code) else None
    if ech is None:
        return pd.Series(1, index=r.index)
    jours = ech.index[ech]
    pj = np.searchsorted(cal, jours)
    ecart = pd.Series(np.diff(pj), index=jours[1:])
    return ecart.reindex(r.index).fillna(1).astype(int)


def vol_glissante(r: pd.Series, fenetre: int) -> pd.Series:
    """Écart-type (n-1) glissant, annualisé : même convention que d.mesures et BRVM app."""
    return r.rolling(fenetre).std(ddof=1) * np.sqrt(AN)


def ewma(r: pd.Series, lam: float = LAMBDA_EWMA) -> pd.Series:
    """RiskMetrics : s2_t = lam * s2_{t-1} + (1 - lam) * r2_{t-1}, annualisée."""
    v = np.empty(len(r))
    v[0] = np.var(r.values[:20])
    for t in range(1, len(r)):
        v[t] = lam * v[t - 1] + (1 - lam) * r.values[t - 1] ** 2
    return pd.Series(np.sqrt(v * AN), index=r.index)


def estimateurs_extremes(o: pd.DataFrame) -> dict:
    """Parkinson, Garman-Klass, Yang-Zhang sur les lignes échangées, annualisés."""
    hl = np.log(o.plus_haut / o.plus_bas)
    co = np.log(o.cloture / o.ouverture)
    nuit = np.log(o.ouverture / o.cloture.shift()).dropna()
    rs = (np.log(o.plus_haut / o.cloture) * np.log(o.plus_haut / o.ouverture)
          + np.log(o.plus_bas / o.cloture) * np.log(o.plus_bas / o.ouverture))
    n = len(o) - 1
    k = 0.34 / (1.34 + (n + 1) / (n - 1))
    yz = nuit.var() + k * co.iloc[1:].var() + (1 - k) * rs.iloc[1:].mean()
    return {
        "Parkinson": np.sqrt((hl**2).mean() / (4 * np.log(2)) * AN),
        "Garman-Klass": np.sqrt(max((0.5 * hl**2 - (2 * np.log(2) - 1) * co**2).mean(), 0) * AN),
        "Yang-Zhang": np.sqrt(max(yz, 0) * AN),
        "dont saut d'ouverture": nuit.std() * np.sqrt(AN),
    }


def cone(r: pd.Series, fenetres=FENETRES, centiles=CENTILES) -> pd.DataFrame:
    lignes = []
    for f in fenetres:
        vg = vol_glissante(r, f).dropna()
        if len(vg) < 2 * f:
            continue
        ligne = {"fenetre": f, **{f"c{c}": np.percentile(vg, c) for c in centiles}}
        ligne["actuelle"] = vg.iloc[-1]
        ligne["rang"] = (vg < vg.iloc[-1]).mean()
        lignes.append(ligne)
    return pd.DataFrame(lignes).set_index("fenetre")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("code", help="titre (SNTS) ou indice (BRVMC)")
    p.add_argument("--debut", default=None)
    p.add_argument("--fin", default=None)
    a = p.parse_args()

    r = rendements(a.code, a.debut, a.fin)
    if len(r) < 60:
        sys.exit(f"{a.code} : {len(r)} rendements, trop peu pour une volatilité")
    print(f"{a.code} : {len(r)} rendements du {r.index.min().date()} au {r.index.max().date()}")

    simple = d.mesures.volatilite_annualisee(r.values)
    print(f"\nVolatilité simple (convention BRVM app) : {simple:.1f} %")
    nulles = (r == 0).mean()
    print(f"Rendements nuls : {nulles:.0%}" + ("  ⚠️ titre souvent figé : vérifier d.univers()" if nulles > 0.3 else ""))

    k = seances_couvertes(a.code, r)
    if (k > 1).any():
        norm = d.mesures.volatilite_annualisee((r / np.sqrt(k)).values)
        print(f"Rendements couvrant plus d'une séance : {(k > 1).mean():.1%} ; "
              f"volatilité ramenée à une séance : {norm:.1f} %")

    mens = (1 + r).cumprod().resample("ME").last().pct_change().dropna()
    if len(mens) >= 24:
        vm = mens.std(ddof=1) * np.sqrt(12) * 100
        print(f"Volatilité sur rendements mensuels : {vm:.1f} % "
              f"(rapport mensuelle / quotidienne : {vm / simple:.2f})")

    print(f"\nFenêtres récentes (séances d'échange) :")
    for f in FENETRES:
        vg = vol_glissante(r, f).dropna()
        if len(vg):
            print(f"  {f:>4} : {vg.iloc[-1] * 100:5.1f} %")
    print(f"  EWMA lambda {LAMBDA_EWMA} : {ewma(r).iloc[-1] * 100:5.1f} %")

    if not est_indice(a.code):
        debut = max(pd.Timestamp(a.debut or DEBUT_OHLC), pd.Timestamp(DEBUT_OHLC))
        o = d.ohlcv(a.code, debut, a.fin, calendrier=False)
        fige = (o.ouverture == o.plus_haut) & (o.plus_haut == o.plus_bas) & (o.plus_bas == o.cloture)
        rc = o.cloture.pct_change().dropna()
        print(f"\nEstimateurs sur cours extrêmes, depuis le {o.index.min().date()} "
              f"({len(o)} séances, {fige.mean():.0%} figées O=H=B=C) :")
        print(f"  Clôture à clôture, même période : {d.mesures.volatilite_annualisee(rc.values):5.1f} %")
        for nom, v in estimateurs_extremes(o).items():
            print(f"  {nom:<32}: {v * 100:5.1f} %")
    else:
        print("\nIndice : clôture seule, pas d'estimateur sur cours extrêmes.")

    c = cone(r)
    if not c.empty:
        print("\nCône de volatilité (annualisée, %) :")
        print("  fenêtre    5e   25e   50e   75e   95e  actuelle  rang")
        for f, l in c.iterrows():
            print(f"  {f:>7} " + " ".join(f"{l[f'c{x}'] * 100:5.1f}" for x in CENTILES)
                  + f"  {l['actuelle'] * 100:8.1f}  {l['rang']:4.0%}")


if __name__ == "__main__":
    main()
