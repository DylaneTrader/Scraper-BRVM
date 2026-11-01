"""Tester en portefeuille les prédictions hors échantillon de entrainer_classifieur.py.

Chaque signal (probabilité au-dessus du seuil de sa fenêtre) achète le titre en
J+1 et le garde h séances, comme l'étiquette ; un nouveau signal prolonge la
détention. Un sous-compte égal par titre (regles_brvm, grouper=True), frais
d.FRAIS_ALLER et sa sensibilité. Références sur les mêmes séances :
achat-conservation des mêmes titres, BRVMC, et les mêmes signaux décalés au
hasard dans le temps (même rotation, même exposition).

Usage :
    .venv/Scripts/python -W ignore tester_signaux.py --predictions /tmp/predictions.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vectorbt" / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import regles_brvm as rb  # noqa: E402
from regles_brvm import d  # noqa: E402


def investi(cl, voulu, ech) -> float:
    """Part moyenne du capital placée en titres : le Sharpe d'un portefeuille surtout liquide trompe."""
    pf = rb.simuler(cl, voulu, ech, grouper=True)
    return float((pf.asset_value() / pf.value()).mean())


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--predictions", required=True)
    p.add_argument("--graine", type=int, default=0)
    p.add_argument("--tirages", type=int, default=20)
    a = p.parse_args()

    pr = pd.read_csv(a.predictions, parse_dates=["date"])
    h = int(pr["horizon"].iloc[0])
    debut, fin = pr["date"].min(), pr["date"].max()
    signal = pr.assign(s=(pr["proba"] >= pr["seuil"]).astype(float)).pivot_table(
        index="date", columns="titre", values="s")
    cl = d.cours(list(signal.columns), debut, fin)
    signal = signal.reindex(cl.index).fillna(0.0)
    voulu = signal.rolling(h, min_periods=1).max().astype(bool)  # garder h séances après le signal
    ech = d.echanges(list(voulu.columns), debut, fin).reindex(cl.index, fill_value=False)
    cl = cl.bfill()  # avant sa 1re cotation, un titre n'est pas échangé : aucun ordre, valeur neutre
    print(f"{voulu.shape[1]} titres, du {debut.date()} au {fin.date()} ; {int(signal.to_numpy().sum())} signaux, "
          f"détention de {h} séances après chacun")

    b = rb.bilan("Classifieur, un sous-compte par titre", cl, voulu, ech, grouper=True)
    rb.afficher(b)
    print(f"  Capital investi en moyenne : {investi(cl, voulu, ech):.0%} (le reste en liquidités non rémunérées)")

    # Témoin : chaque titre garde ses signaux, décalés d'un nombre de séances tiré au hasard.
    ref = b["mesures"]["rendement_annuel_pct"]
    alea = np.random.default_rng(a.graine)
    tirages = []
    for _ in range(a.tirages):
        decale = voulu.apply(lambda s: pd.Series(np.roll(s.to_numpy(), alea.integers(60, len(s) - 60)), index=s.index))
        tirages.append(rb.mesures(rb.simuler(cl, decale, ech, grouper=True).value())["rendement_annuel_pct"])
    tirages = np.array(tirages)
    print(f"\nMêmes signaux décalés au hasard, {a.tirages} tirages : rendement annuel médian "
          f"{np.median(tirages):.2f} %, de {tirages.min():.2f} à {tirages.max():.2f} % ; "
          f"{np.mean(tirages >= ref):.0%} font au moins aussi bien que le classifieur ({ref:.2f} %)")
    print("Au-dessus de 5 %, le classifieur ne se distingue pas du hasard.")


if __name__ == "__main__":
    main()
