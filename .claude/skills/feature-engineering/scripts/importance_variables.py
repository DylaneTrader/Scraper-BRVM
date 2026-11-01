"""Importance des variables d'un panneau, sur une période de test jamais vue.

Découpage par dates (jamais au hasard), embargo de `horizon` + 1 séances entre
apprentissage et test pour que les cibles ne se recouvrent pas. Étiquette :
hausse de J+1 à J+1+h supérieure aux frais aller-retour supposés. Le modèle
(`HistGradientBoostingClassifier`) accepte les valeurs vides : les jours sans
échange restent vides, jamais remplacés par 0.

    .venv/Scripts/python -W ignore importance_variables.py --debut 2019-01-01
    .venv/Scripts/python -W ignore importance_variables.py --csv /chemin/panneau.csv --test 0.3
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Le serveur est aussi la production : deux fils de calcul au plus.
os.environ.setdefault("OMP_NUM_THREADS", "2")

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "feature-engineering" / "scripts"))
from construire_variables import HORIZON, d, panneau  # noqa: E402

REDONDANCE = 0.90  # corrélation de rang au-delà : deux variables disent la même chose


def decouper(pan: pd.DataFrame, part_test: float, horizon: int):
    dates = pan.index.get_level_values("date").unique().sort_values()
    coupe = int(len(dates) * (1 - part_test))
    fin_app, debut_test = dates[coupe - horizon - 1], dates[coupe]
    niveau = pan.index.get_level_values("date")
    return pan[niveau <= fin_app], pan[niveau >= debut_test], fin_app, debut_test


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--csv", help="panneau écrit par construire_variables.py --csv")
    parser.add_argument("--debut", default="2019-01-01")
    parser.add_argument("--horizon", type=int, default=HORIZON)
    parser.add_argument("--test", type=float, default=0.3, help="part des dernières dates gardée pour le test")
    parser.add_argument("--liquidite", type=float, default=0.6,
                        help="part minimale de séances échangées sur les 60 dernières, connue à la date")
    args = parser.parse_args()

    if args.csv:
        pan = pd.read_csv(args.csv, parse_dates=["date"]).set_index(["date", "ticker"])
    else:
        pan = panneau(None, args.debut, horizon=args.horizon)
    pan = pan[pan["cible"].notna() & (pan["part_echange_60"] >= args.liquidite)]
    variables = [c for c in pan.columns if c != "cible"]
    seuil = 2 * d.FRAIS_ALLER  # aller-retour au taux retenu (brvm-quant)
    app, test, fin_app, debut_test = decouper(pan, args.test, args.horizon)
    y_app, y_test = (app["cible"] > seuil).astype(int), (test["cible"] > seuil).astype(int)
    print(f"Apprentissage : {len(app)} lignes jusqu'au {fin_app.date()} ; test : {len(test)} lignes "
          f"à partir du {debut_test.date()} (embargo de {args.horizon + 1} séances)")
    print(f"Étiquette : hausse de J+1 à J+1+{args.horizon} au-delà de {seuil:.0%} ; "
          f"positives {y_app.mean():.0%} en apprentissage, {y_test.mean():.0%} en test")

    modele = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200,
                                            l2_regularization=1.0, random_state=0)
    modele.fit(app[variables], y_app)
    auc_app = roc_auc_score(y_app, modele.predict_proba(app[variables])[:, 1])
    auc_test = roc_auc_score(y_test, modele.predict_proba(test[variables])[:, 1])
    print(f"AUC apprentissage {auc_app:.3f}, test {auc_test:.3f} (0,5 = hasard)")

    perm = permutation_importance(modele, test[variables], y_test, scoring="roc_auc",
                                  n_repeats=5, random_state=0, n_jobs=1)
    table = pd.DataFrame({"importance": perm.importances_mean, "ecart_type": perm.importances_std},
                         index=variables).sort_values("importance", ascending=False).round(4)
    table["lisible"] = np.where(table["importance"] > 2 * table["ecart_type"], "oui", "")
    print("\nImportance par permutation sur le test (baisse d'AUC quand la variable est mélangée) :")
    print(table.to_string())

    corr = app[variables].rank().corr().abs()
    paires = [(a, b, round(corr.loc[a, b], 3)) for i, a in enumerate(variables) for b in variables[i + 1:]
              if corr.loc[a, b] > REDONDANCE]
    print("\nPaires redondantes (corrélation de rang > 0,9 en apprentissage) :")
    for a, b, c in sorted(paires, key=lambda p: -p[2]) or [("aucune", "", "")]:
        print(f"  {a} {b} {c}")
    print("\nUne seule coupe : indicatif. La preuve demande plusieurs fenêtres (skill walk-forward-validation).")


if __name__ == "__main__":
    main()
