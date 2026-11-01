"""Balayage des fenêtres d'un croisement de moyennes, choisi sur 70 % des séances, jugé sur 30 %.

Toutes les combinaisons rapide < lente tournent en une passe vectorbt. La
meilleure est choisie sur la période d'apprentissage, puis jugée sur la période
de test qu'elle n'a pas vue. Un seul découpage : c'est un premier tri, la
validation se fait avec walk-forward-validation (plusieurs fenêtres, Sharpe
dégonflé, PBO).

Usage (calcul lourd, plafond mémoire) :
    .venv/Scripts/python -W ignore \\
        balayage_parametres.py --titre SNTS
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vectorbt" / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import regles_brvm as rb  # noqa: E402
import vectorbt as vbt  # noqa: E402
from regles_brvm import d  # noqa: E402

FENETRES = [5, 10, 20, 30, 50, 100, 150, 200]


def positions_voulues(cl: pd.Series, fenetres=FENETRES) -> pd.DataFrame:
    """Une colonne par couple (rapide, lente) : vrai quand MM rapide > MM lente."""
    rapide, lente = vbt.MA.run_combs(cl, window=fenetres, r=2, short_names=["rapide", "lente"])
    return rapide.ma_above(lente)


def sharpe_par_colonne(rends: pd.DataFrame) -> pd.Series:
    """Sharpe annualisé sur 252 séances, pour classer des variantes entre elles."""
    ecart = rends.std(ddof=1).replace(0, np.nan)
    return (rends.mean() - d.TAUX_SANS_RISQUE / d.SEANCES_PAR_AN) / ecart * np.sqrt(d.SEANCES_PAR_AN)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--titre", default="SNTS")
    p.add_argument("--debut", default="2010-01-01")
    p.add_argument("--part-apprentissage", type=float, default=0.7)
    a = p.parse_args()

    cl = d.cours(a.titre, a.debut).iloc[:, 0].dropna()
    ech = d.echanges(a.titre, a.debut).iloc[:, 0].reindex(cl.index, fill_value=False)
    voulu = positions_voulues(cl)
    pf = rb.simuler(cl, voulu, ech)  # toutes les combinaisons, frais d.FRAIS_ALLER
    rends = pf.returns()
    coupe = int(len(cl) * a.part_apprentissage)
    app, test = rends.iloc[:coupe], rends.iloc[coupe:]
    achats = pf.trades.records_readable
    achats = achats[achats["Entry Timestamp"] < cl.index[coupe]]
    ops_app = achats.groupby("Column").size().reindex(voulu.columns, fill_value=0)

    tableau = pd.DataFrame({
        "sharpe_app": sharpe_par_colonne(app),
        "operations_app": ops_app,
        "sharpe_test": sharpe_par_colonne(test),
    })
    tableau["rang_test"] = tableau["sharpe_test"].rank(ascending=False).astype(int)
    print(f"{a.titre} : {len(cl)} séances du {cl.index[0].date()} au {cl.index[-1].date()}")
    print(f"Apprentissage jusqu'au {cl.index[coupe - 1].date()} ({coupe} séances), "
          f"test ensuite ({len(cl) - coupe} séances)")
    print(f"{len(tableau)} combinaisons essayées : c'est le nombre d'essais à déclarer au Sharpe dégonflé.\n")
    print("Les cinq meilleures sur l'apprentissage :")
    print(tableau.sort_values("sharpe_app", ascending=False).head(5).round(2).to_string())

    retenue = tableau["sharpe_app"].idxmax()
    rapide, lente = retenue
    print(f"\nRetenue : MM{rapide}/MM{lente}. Rang sur la période de test : "
          f"{tableau.loc[retenue, 'rang_test']} sur {len(tableau)}")
    print(f"Corrélation des rangs apprentissage / test : "
          f"{tableau['sharpe_app'].corr(tableau['sharpe_test'], method='spearman'):.2f}")

    # Bilan complet de la combinaison retenue sur la seule période de test.
    periode = cl.index[coupe:]
    b = rb.bilan(f"MM{rapide}/MM{lente} sur {a.titre}, période de test", cl.loc[periode],
                 voulu[retenue].loc[periode], ech.loc[periode])
    rb.afficher(b)


if __name__ == "__main__":
    main()
