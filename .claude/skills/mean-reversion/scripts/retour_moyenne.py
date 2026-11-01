#!/usr/bin/env python3
"""Une série revient-elle à sa moyenne ? ADF, Hurst, ratio de variance, demi-vie, OU, écart normé.

    .venv/Scripts/python -W ignore retour_moyenne.py SGBC --debut 2019-01-01
    .venv/Scripts/python -W ignore retour_moyenne.py SGBC --reference SIKATR --debut 2019-01-01
    .venv/Scripts/python -W ignore retour_moyenne.py ETIT --forcer

Série testée : le logarithme du cours sur les séances d'échange, ou avec
`--reference` le logarithme du rapport titre / référence sur les dates communes.
Un titre hors `d.univers()` est refusé : ses cours figés fabriquent un faux
retour à la moyenne (`--forcer` pour le voir quand même).
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm
from statsmodels.tsa.stattools import adfuller

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402


def cloture(code, debut, fin, ajuste):
    try:
        t = d.tickers(code)[0]
    except KeyError:
        return d.indices(code, debut, fin)[code].dropna(), None
    cl = d.cours(t, debut, fin, ajuste=ajuste)[t]
    ech = d.echanges(t, debut, fin)[t].reindex(cl.index, fill_value=False)
    return cl[ech], t


def adf(x: np.ndarray) -> dict:
    stat, p, retards, n, crit, _ = adfuller(x, regression="c", autolag="AIC")
    return {"stat": stat, "p": p, "retards": retards, "crit5": crit["5%"]}


def hurst(x: np.ndarray, kmax: int = 100) -> float:
    """Pente de log écart-type(x[t+k] - x[t]) contre log k, sur le NIVEAU (log-cours ou écart).

    0,5 pour une marche aléatoire. Sur 1 000 points simulés, une marche aléatoire
    donne entre 0,36 et 0,58 (5e et 95e centiles) : seul un H nettement sous 0,36
    est un indice. Le R/S d'origine, appliqué aux cours, vaut 1,0 sur une marche
    aléatoire : il ne s'applique qu'aux rendements.
    """
    ks = np.arange(2, min(kmax, len(x) // 4))
    ecarts = [np.std(x[k:] - x[:-k]) for k in ks]
    return float(np.polyfit(np.log(ks), np.log(ecarts), 1)[0])


def ratio_variance(x: np.ndarray, q: int) -> tuple[float, float]:
    """Lo-MacKinlay, rendements q séances qui se chevauchent, statistique robuste à l'hétéroscédasticité."""
    r = np.diff(x)
    n = len(r)
    mu = r.mean()
    e2 = (r - mu) ** 2
    rq = x[q:] - x[:-q]
    vr = np.mean((rq - q * mu) ** 2) / (q * np.mean(e2))
    theta = sum((2 * (q - j) / q) ** 2 * n * np.sum(e2[j:] * e2[:-j]) / np.sum(e2) ** 2
                for j in range(1, q))
    z = np.sqrt(n) * (vr - 1) / np.sqrt(theta)
    return float(vr), float(2 * (1 - norm.cdf(abs(z))))


def ar1(x: np.ndarray) -> dict:
    """dx_t = a + b x_{t-1} + e ; demi-vie = -ln 2 / ln(1 + b) ; OU : theta = -ln(1 + b), mu = -a / b."""
    X = np.column_stack([np.ones(len(x) - 1), x[:-1]])
    (a, b), *_ = np.linalg.lstsq(X, np.diff(x), rcond=None)
    if not -1 < b < 0:
        return {"b": b, "demi_vie": np.inf}
    theta = -np.log(1 + b)
    e = np.diff(x) - (a + b * x[:-1])
    sigma = e.std() * np.sqrt(2 * theta / (1 - np.exp(-2 * theta)))
    return {"b": b, "demi_vie": np.log(2) / theta, "theta": theta, "mu": -a / b, "sigma": sigma}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("code")
    p.add_argument("--reference", default=None, help="indice ou titre : teste log(code / référence)")
    p.add_argument("--debut", default="2019-01-01")
    p.add_argument("--fin", default=None)
    p.add_argument("--brut", action="store_true", help="cours non corrigés des dividendes")
    p.add_argument("--seuil", type=float, default=2.0, help="écart normé d'entrée")
    p.add_argument("--forcer", action="store_true")
    a = p.parse_args()

    y, ticker = cloture(a.code, a.debut, a.fin, not a.brut)
    if ticker and ticker not in d.univers(a.debut, a.fin):
        liq = d.liquidite(ticker, a.debut, a.fin).iloc[0]
        print(f"⚠️ {ticker} hors d.univers() : part illiquide {liq['part_illiquide']:.0%}. "
              "Un cours figé revient mécaniquement à lui-même : tout résultat ci-dessous est un artefact.")
        if not a.forcer:
            sys.exit(1)
    nom = a.code
    if a.reference:
        ref, _ = cloture(a.reference, a.debut, a.fin, not a.brut)
        dates = y.index.intersection(ref.index)
        y, ref = y[dates], ref[dates]
        serie = np.log(y) - np.log(ref)
        nom = f"log({a.code} / {a.reference})"
    else:
        serie = np.log(y)
    x = serie.values
    print(f"{nom} : {len(x)} points du {serie.index.min().date()} au {serie.index.max().date()}, "
          f"cours {'bruts' if a.brut else 'corrigés des dividendes'}")

    t = adf(x)
    print(f"\n1. ADF (constante, retards par AIC = {t['retards']}) : statistique {t['stat']:.2f}, "
          f"seuil 5 % {t['crit5']:.2f}, p = {t['p']:.3f}")
    stationnaire = t["p"] < 0.05
    print("   " + ("stationnaire à 5 % : retour à la moyenne plausible" if stationnaire
                  else "racine unitaire non rejetée : AUCUN retour à la moyenne établi"))
    h = hurst(x)
    print(f"2. Hurst (différences décalées sur le niveau) : {h:.2f}  "
          f"({'sous la zone du hasard' if h < 0.36 else 'dans la zone du hasard, 0,36 à 0,58' if h <= 0.58 else 'persistant'})")
    print("3. Ratio de variance (Lo-MacKinlay robuste) :")
    for q in (2, 5, 10, 20):
        vr, pv = ratio_variance(x, q)
        print(f"   q = {q:>2} : {vr:.2f}  p = {pv:.3f}")
    o = ar1(x)
    if np.isfinite(o["demi_vie"]):
        print(f"4. Demi-vie AR(1) : {o['demi_vie']:.0f} séances ; OU : theta {o['theta']:.4f}, "
              f"moyenne {np.exp(o['mu']):.4g}, sigma {o['sigma']:.4f}")
        if not stationnaire:
            print("   ⚠️ sans ADF significatif, cette demi-vie ne prouve rien : une marche aléatoire "
                  "de 1 000 points en donne une finie 95 fois sur 100 (médiane 160 séances)")
    else:
        print(f"4. Demi-vie : infinie (b = {o['b']:.4f})")

    fen = int(min(max(20, round(2 * o["demi_vie"])) if np.isfinite(o["demi_vie"]) else 60, len(x) // 4))
    z = (serie - serie.rolling(fen).mean()) / serie.rolling(fen).std()
    print(f"\n5. Écart normé sur {fen} séances : {z.iloc[-1]:+.2f} au {serie.index[-1].date()}")
    if stationnaire and z.iloc[-1] < -a.seuil:
        print(f"   sous -{a.seuil} : candidat à l'achat, ordre au plus tôt à la séance suivante (J+1)")
    elif stationnaire and z.iloc[-1] > a.seuil:
        print(f"   au-dessus de +{a.seuil} : alléger si le titre est détenu ; jamais de vente à découvert")
    else:
        print("   pas de signal" + ("" if stationnaire else " (série non stationnaire)"))
    print(f"   Séances passées sous -{a.seuil} : {int((z < -a.seuil).sum())} ; "
          "à tester avec vectorbt avant d'en faire une règle")


if __name__ == "__main__":
    main()
