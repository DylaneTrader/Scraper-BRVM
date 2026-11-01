#!/usr/bin/env python3
"""Diversification d'un portefeuille de BRVM app : corrélations entre ses lignes et avec BRVMC.

Deux sources, lues dans data/ sans rien y écrire :
- un portefeuille simulé (page Simulation, data/portefeuilles.json) : poids
  des lignes détenues au dernier cours ;
- une stratégie enregistrée (page Stratégie, data/strategies.json) : ses poids.

    .venv/Scripts/python -W ignore diversification_portefeuille.py Dynamite
    .venv/Scripts/python -W ignore diversification_portefeuille.py --strategie "Max sharpe Marowitz"
    .venv/Scripts/python -W ignore diversification_portefeuille.py Dynamite --debut 2023-01-01

Chaque paire est calculée sur les séances où les DEUX titres se sont échangés,
rendements d'une date commune à la suivante (convention de correlation_titres.py),
`d.mesures.correlation` rendant None sous 31 observations. Le ratio de
diversification compare la volatilité moyenne pondérée des lignes à celle du
portefeuille : 1 = aucune diversification.
"""

import argparse
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402


def poids_portefeuille(nom: str) -> pd.Series:
    q = d.positions(nom)
    px = d.cours(list(q.index)).ffill().iloc[-1]
    montants = q * px.reindex(q.index)
    return (montants / montants.sum()).sort_values(ascending=False)


def poids_strategie(nom: str) -> pd.Series:
    s = d.strategies()
    if nom not in s:
        raise SystemExit(f"stratégie inconnue : {nom} (connues : {', '.join(s) or 'aucune'})")
    w = pd.Series(s[nom]["weights"], dtype=float)
    w.index = d.tickers(list(w.index))
    return (w / w.sum()).sort_values(ascending=False)


def correlation_commune(cl: pd.DataFrame, ech: pd.DataFrame, x: str, y: str) -> float | None:
    communes = ech[x] & ech[y]
    r = cl.loc[communes, [x, y]].pct_change().dropna()
    return d.mesures.correlation(r[x].values, r[y].values)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("portefeuille", nargs="?", help="nom dans data/portefeuilles.json")
    p.add_argument("--strategie", help="nom dans data/strategies.json")
    p.add_argument("--debut", default=None, help="défaut : trois ans avant la dernière séance")
    p.add_argument("--fin", default=None)
    a = p.parse_args()
    if a.strategie:
        w, source = poids_strategie(a.strategie), f"stratégie « {a.strategie} »"
    elif a.portefeuille:
        w, source = poids_portefeuille(a.portefeuille), f"portefeuille simulé « {a.portefeuille} »"
    else:
        p.error(f"donner un portefeuille ({', '.join(d.portefeuilles()) or 'aucun'}) ou --strategie")
    debut = a.debut or (d.seances().max() - pd.DateOffset(years=3)).date()

    codes = list(w.index)
    cl = d.cours(codes, debut, a.fin)
    ech = d.echanges(codes, debut, a.fin)
    cl["BRVMC"] = d.indices("BRVMC", debut, a.fin)["BRVMC"].reindex(cl.index)
    ech["BRVMC"] = cl["BRVMC"].notna()
    liq = d.liquidite(codes, debut, a.fin)
    fiche = d.actions()

    print(f"{source} : {len(codes)} lignes ; du {cl.index.min().date()} au {cl.index.max().date()}\n")
    print(f"{'titre':<10} {'poids':>6} {'vol. an.':>8} {'corr BRVMC':>10} {'illiquide':>9}  secteur")
    vols = {}
    for t in codes:
        r = d.rendements(t, debut, a.fin)[t].dropna()
        vols[t] = d.mesures.volatilite_annualisee(r.values)
        c = correlation_commune(cl, ech, t, "BRVMC")
        secteur = str(fiche.loc[t, "secteur"]).replace("BRVM - ", "")
        print(f"{t:<10} {w[t]:6.1%} {vols[t] if vols[t] is not None else float('nan'):7.1f}% "
              f"{'-' if c is None else f'{c:+.2f}':>10} {liq.loc[t, 'part_illiquide']:9.0%}  {secteur}")

    if len(codes) > 1:
        m = pd.DataFrame(np.eye(len(codes)), index=codes, columns=codes)
        for x, y in itertools.combinations(codes, 2):
            v = correlation_commune(cl, ech, x, y)
            m.loc[x, y] = m.loc[y, x] = np.nan if v is None else v
        hors = ~np.eye(len(codes), dtype=bool)
        poids_paires = np.outer(w.values, w.values)[hors]
        valeurs = m.values[hors]
        ok = ~np.isnan(valeurs)
        print(f"\nCorrélation moyenne entre lignes : {np.nanmean(valeurs):.2f} "
              f"(pondérée par les poids : {np.average(valeurs[ok], weights=poids_paires[ok]):.2f})")
        paires = sorted(((x, y, m.loc[x, y]) for x, y in itertools.combinations(codes, 2)),
                        key=lambda t: -np.nan_to_num(t[2], nan=-9))
        print("Paires les plus liées :")
        for x, y, v in paires[:5]:
            print(f"  {x:<10} {y:<10} {v:+.2f}")

    # Portefeuille à poids constants, rebalancé chaque séance : volatilité face à la moyenne des lignes.
    rj = d.rendements(codes, debut, a.fin).fillna(0.0)  # jour sans échange : cours inchangé
    rp = (rj * w).sum(axis=1)
    vol_pf = d.mesures.volatilite_annualisee(rp.values)
    vol_moy = sum(w[t] * vols[t] for t in codes if vols[t] is not None)
    print(f"\nVolatilité du portefeuille (poids constants) : {vol_pf:.1f} % ; moyenne pondérée des lignes : "
          f"{vol_moy:.1f} % ; ratio de diversification : {vol_moy / vol_pf:.2f}")
    secteurs = w.groupby(fiche.reindex(codes)["secteur"].str.replace("BRVM - ", "", regex=False)).sum()
    print("Par secteur : " + " ; ".join(f"{s} {v:.0%}" for s, v in secteurs.sort_values(ascending=False).items()))


if __name__ == "__main__":
    main()
