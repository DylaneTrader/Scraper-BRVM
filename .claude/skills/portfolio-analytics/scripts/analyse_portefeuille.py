#!/usr/bin/env python3
"""Performance et risque d'un portefeuille d'actions BRVM ou d'une stratégie.

Deux entrées : des poids (portefeuille acheté à la première séance puis
conservé, frais d'entrée d.FRAIS_ALLER déduits), ou une ou plusieurs courbes
de valeur en CSV (colonnes date, valeur), par exemple la sortie d'un test
vectorbt. Toutes les mesures citées viennent de `d.mesures` (BRVM app) ;
quantstats ne sert qu'à comparer.

    .venv/Scripts/python -W ignore analyse_portefeuille.py --poids SNTS=0.4,SGBC=0.3,ORAC=0.2,ETIT=0.1
    .venv/Scripts/python -W ignore analyse_portefeuille.py --courbe a.csv --courbe b.csv
    .venv/Scripts/python -W ignore analyse_portefeuille.py --poids SNTS=1 --rapport-html snts.html
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

MOIS = ["janv", "févr", "mars", "avr", "mai", "juin", "juil", "août", "sept", "oct", "nov", "déc"]


def fr(x, dec=2, suffixe="") -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n.d."
    return f"{x:.{dec}f}{suffixe}".replace(".", ",")


def lire_poids(texte: str) -> dict[str, float]:
    poids = {}
    for morceau in texte.split(","):
        code, valeur = morceau.split("=")
        poids[d.tickers(code.strip())[0]] = float(valeur)
    total = sum(poids.values())
    if abs(total - 1) > 1e-6:
        print(f"Poids ramenés à 100 % (somme saisie : {total:.4f})")
    return {k: v / total for k, v in poids.items()}


def courbe_poids(poids: dict[str, float], debut, fin, ajuste: bool) -> pd.Series:
    """Achat à la clôture de la première séance où tous les titres ont un cours, puis conservation."""
    px = d.cours(list(poids), debut, fin, ajuste=ajuste).dropna()
    if px.empty:
        raise SystemExit("aucune séance où tous les titres ont un cours")
    nombre = pd.Series(poids) * 100 * (1 - d.FRAIS_ALLER) / px.iloc[0]
    return (px * nombre).sum(axis=1).rename("portefeuille")


def courbe_csv(chemin: str) -> pd.Series:
    df = pd.read_csv(chemin)
    df.iloc[:, 0] = pd.to_datetime(df.iloc[:, 0])
    df = df.set_index(df.columns[0]).sort_index()
    colonne = "valeur" if "valeur" in df.columns else df.columns[0]
    return df[colonne].astype(float).rename(Path(chemin).stem)


def plus_longue_baisse(v: pd.Series) -> int:
    """Nombre de séances de la plus longue période sous un sommet précédent."""
    sous = (v / v.cummax() - 1) < 0
    groupes = (~sous).cumsum()
    return int(sous.groupby(groupes).sum().max()) if sous.any() else 0


def mesures(v: pd.Series, ref: pd.Series | None) -> dict:
    v = v.dropna()
    r = d.mesures.rendements(v.to_numpy())
    jours = (v.index[-1] - v.index[0]).days
    perf = v.iloc[-1] / v.iloc[0] - 1
    dd = d.mesures.drawdown_maximum(v.to_numpy())
    var = d.mesures.var_historique(r)
    m = {
        "Période": f"{v.index[0].date()} au {v.index[-1].date()}",
        "Séances": str(len(v)),
        "Performance": fr(perf * 100, suffixe=" %"),
        "Performance annualisée": fr(((1 + perf) ** (365 / jours) - 1) * 100, suffixe=" %") if jours > 0 else "n.d.",
        "Volatilité annualisée": fr(d.mesures.volatilite_annualisee(r), suffixe=" %"),
        "Sharpe": fr(d.mesures.sharpe(r, d.TAUX_SANS_RISQUE)),
        "Sortino": fr(d.mesures.sortino(r, d.TAUX_SANS_RISQUE)),
        "VaR historique 95 % (une séance)": fr(var * 100, suffixe=" %") if var is not None else "n.d.",
        "Perte maximale": fr(-dd, suffixe=" %") if dd is not None else "n.d.",
        "Calmar": fr(d.mesures.calmar(perf * 100, jours, dd)),
        "Plus longue période sous le sommet (séances)": str(plus_longue_baisse(v)),
        "Meilleure / pire séance": f"{fr(r.max() * 100)} / {fr(r.min() * 100)} %",
    }
    if ref is not None:
        communes = v.index.intersection(ref.dropna().index)
        beta = d.mesures.beta_glissant(v[communes].to_dict(), ref[communes].to_dict(), len(communes) - 1)
        m["Bêta contre la référence"] = fr(beta[-1][1], 3) if beta and beta[-1][1] is not None else "n.d."
        corr = d.mesures.correlation(v[communes].pct_change().dropna().to_numpy(),
                                     ref[communes].pct_change().dropna().to_numpy())
        m["Corrélation avec la référence"] = fr(corr, 3)
    return m


def mesures_quantstats(v: pd.Series) -> dict:
    """Mêmes notions calculées par quantstats (écart-type sur n-1) : pour comparer, jamais pour citer."""
    logging.getLogger("matplotlib.font_manager").disabled = True
    import quantstats as qs

    r = v.dropna().pct_change().dropna()
    return {
        "Volatilité (quantstats)": fr(qs.stats.volatility(r, periods=d.SEANCES_PAR_AN) * 100, suffixe=" %"),
        "Sharpe (quantstats)": fr(qs.stats.sharpe(r, rf=d.TAUX_SANS_RISQUE, periods=d.SEANCES_PAR_AN)),
    }


def rapport_html(v: pd.Series, ref: pd.Series | None, chemin: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    logging.getLogger("matplotlib.font_manager").disabled = True
    import quantstats as qs

    r = v.dropna().pct_change().dropna()
    rb = ref.pct_change().reindex(r.index) if ref is not None else None
    qs.reports.html(r, benchmark=rb, output=chemin, title=f"{v.name} (quantstats, pour comparaison)",
                    rf=d.TAUX_SANS_RISQUE, periods_per_year=d.SEANCES_PAR_AN)
    print(f"Rapport quantstats écrit : {chemin} (ses ratios diffèrent de ceux de BRVM app)")


def tableau_mensuel(v: pd.Series) -> pd.DataFrame:
    fin_mois = v.dropna().resample("ME").last()
    r = fin_mois.pct_change().dropna()
    t = pd.DataFrame({"a": r.index.year, "m": r.index.month, "r": r.to_numpy() * 100}).pivot(
        index="a", columns="m", values="r")
    t.columns = [MOIS[m - 1] for m in t.columns]
    t.index.name = None
    fin_annee = v.dropna().groupby(v.dropna().index.year).last()
    t["année"] = ((fin_annee / fin_annee.shift().fillna(v.dropna().iloc[0]) - 1) * 100).reindex(t.index)
    return t.round(2)


def main() -> None:
    p = argparse.ArgumentParser(description="Performance et risque d'un portefeuille ou d'une stratégie BRVM.")
    p.add_argument("--poids", help="SNTS=0.4,SGBC=0.3,... (achat puis conservation)")
    p.add_argument("--courbe", action="append", default=[], help="CSV date,valeur ; répétable pour comparer")
    p.add_argument("--debut", default="2023-01-01")
    p.add_argument("--fin")
    p.add_argument("--ajuste", action="store_true", help="cours corrigés des dividendes (période d'un mois ou plus)")
    p.add_argument("--reference", default="BRVMC", help="indice de comparaison, 'aucune' pour s'en passer")
    p.add_argument("--quantstats", action="store_true", help="ajouter les chiffres de quantstats, pour comparer")
    p.add_argument("--rapport-html", help="rapport quantstats de la première courbe")
    a = p.parse_args()

    courbes = []
    if a.poids:
        courbes.append(courbe_poids(lire_poids(a.poids), a.debut, a.fin, a.ajuste))
    courbes += [courbe_csv(c) for c in a.courbe]
    if not courbes:
        p.error("donner --poids ou au moins une --courbe")

    ref = None
    if a.reference.lower() != "aucune":
        debut = min(c.dropna().index[0] for c in courbes)
        fin = max(c.dropna().index[-1] for c in courbes)
        ref = d.indices(a.reference, debut, fin)[a.reference].rename(a.reference)

    colonnes = {c.name: mesures(c, ref) for c in courbes}
    if a.quantstats:
        for c in courbes:
            colonnes[c.name].update(mesures_quantstats(c))
    if ref is not None:
        fenetre = ref[(ref.index >= courbes[0].dropna().index[0]) & (ref.index <= courbes[0].dropna().index[-1])]
        colonnes[f"{a.reference} (référence)"] = mesures(fenetre, None)
    t = pd.DataFrame(colonnes)
    print(f"Hypothèses : rendements {'dividendes compris' if a.ajuste else 'bruts, hors dividendes'} ; "
          f"frais d'entrée {d.FRAIS_ALLER:.0%} pour --poids ; "
          f"taux sans risque {d.TAUX_SANS_RISQUE:.0%} ; annualisation {d.SEANCES_PAR_AN} séances.")
    print(t.fillna("").to_string())
    if len(courbes) == 1:
        print("\nRendements mensuels (%) :")
        print(tableau_mensuel(courbes[0]).to_string(na_rep="", float_format=lambda x: f"{x:.2f}".replace(".", ",")))
    if a.rapport_html:
        rapport_html(courbes[0], ref, a.rapport_html)


if __name__ == "__main__":
    main()
