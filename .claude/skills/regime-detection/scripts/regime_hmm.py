#!/usr/bin/env python3
"""Méthode d'ÉTUDE : régimes de volatilité par modèle de Markov caché (statsmodels).

    .venv/Scripts/python -W ignore regime_hmm.py BRVMC --debut 2010-01-01
    .venv/Scripts/python -W ignore regime_hmm.py BRVMC --etats 3

Ce n'est pas la méthode active (`mm_50_200_filtre`, celle de la page Overview).
Elle ne devient une méthode de l'app qu'après décision de l'utilisateur.

Modèle : rendement gaussien dont la moyenne et la variance changent avec un
état caché markovien (`MarkovRegression`, switching_variance). hmmlearn ne
s'installe pas sous le Python 3.14 de BRVM app ; statsmodels donne le même
modèle, et directement les deux lectures de l'état du jour : FILTRÉE (données
jusqu'au jour même, ce qu'on savait) et LISSÉE (toute la série, avenir
compris). Seule la première sert à un test de stratégie ; les paramètres
restent estimés sur toute la période, ce qui est encore une fuite : refaire
l'estimation en fenêtre glissante (walk-forward-validation) avant toute
conclusion.
"""

import argparse
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from statsmodels.tsa.regime_switching.markov_regression import MarkovRegression

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "regime-detection" / "scripts"))
import donnees as d  # noqa: E402
from regime_moyennes import classer_serie, clotures  # noqa: E402

AN = d.SEANCES_PAR_AN
ESSAIS = 10
NOMS = {2: ["calme", "agité"], 3: ["calme", "intermédiaire", "agité"]}


def ajuster(x: np.ndarray, etats: int):
    """Meilleur de ESSAIS départs aléatoires : l'estimation dépend de l'initialisation."""
    modele = MarkovRegression(x, k_regimes=etats, trend="c", switching_variance=True)
    meilleur = None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for graine in range(ESSAIS):
            np.random.seed(graine)
            try:
                res = modele.fit(search_reps=20, disp=False)
            except (np.linalg.LinAlgError, ValueError):
                continue
            if np.isfinite(res.llf) and (meilleur is None or res.llf > meilleur.llf):
                meilleur = res
    if meilleur is None:
        sys.exit("aucune estimation n'a convergé")
    return meilleur


def parametres(res, etats: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Moyennes et variances par état (en %), matrice de transition P[i, j] = P(j demain | i aujourd'hui)."""
    p = pd.Series(res.params, index=res.model.param_names)
    moy = np.array([p[f"const[{i}]"] for i in range(etats)])
    var = np.array([p[f"sigma2[{i}]"] for i in range(etats)])
    trans = np.asarray(res.regime_transition)[:, :, 0].T  # statsmodels : [état suivant, état courant]
    return moy, var, trans


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("code", help="indice (BRVMC conseillé : le plus long historique)")
    p.add_argument("--debut", default="2010-01-01")
    p.add_argument("--fin", default=None)
    p.add_argument("--etats", type=int, choices=(2, 3), default=2)
    a = p.parse_args()

    cl = clotures(a.code, a.debut, a.fin)
    r = cl.pct_change().dropna()
    if len(r) < 500:
        sys.exit(f"{a.code} : {len(r)} rendements ; un HMM en demande au moins 500 (les indices sectoriels n'en ont pas 450)")
    x = r.values * 100  # en pourcentage : même raison que pour le GARCH
    res = ajuster(x, a.etats)
    moy, var, trans = parametres(res, a.etats)

    # états rangés par volatilité croissante
    ordre = np.argsort(var)
    noms = {int(e): NOMS[a.etats][i] for i, e in enumerate(ordre)}
    filtre = np.asarray(res.filtered_marginal_probabilities)
    lisse = np.asarray(res.smoothed_marginal_probabilities)
    etat_f = filtre.argmax(axis=1)
    etat_l = lisse.argmax(axis=1)

    print(f"{a.code} : {len(r)} rendements du {r.index.min().date()} au {r.index.max().date()}, "
          f"{a.etats} états, log-vraisemblance {res.llf:.0f}")
    print(f"\n{'état':<14} {'rdt annuel':>10} {'vol. annuelle':>13} {'temps':>6} {'durée attendue':>15}")
    for e in ordre:
        rdt = moy[e] / 100 * AN
        vol = np.sqrt(var[e]) / 100 * np.sqrt(AN)
        duree = 1 / (1 - trans[e, e])
        print(f"{noms[e]:<14} {rdt:10.1%} {vol:13.1%} {(etat_f == e).mean():6.0%} {duree:12.0f} séances")

    print("\nMatrice de transition (ligne : état du jour, colonne : état du lendemain) :")
    print(pd.DataFrame(trans[np.ix_(ordre, ordre)], index=[noms[e] for e in ordre],
                       columns=[noms[e] for e in ordre]).round(3).to_string())

    print(f"\nÉtat du {r.index[-1].date()} : filtré « {noms[etat_f[-1]]} » "
          f"(probabilité {filtre[-1, etat_f[-1]]:.0%}), lissé « {noms[etat_l[-1]]} »")
    print(f"Jours où filtré et lissé divergent : {(etat_f != etat_l).mean():.1%} "
          "(ce que la lecture lissée doit à l'avenir)")

    mm = classer_serie(cl)["camp"].reindex(r.index)
    croise = pd.crosstab(pd.Series([noms[e] for e in etat_f], index=r.index, name="HMM filtré"),
                         mm.fillna("indéterminé").rename("camp MM200"), normalize="index")
    print("\nCroisement avec le camp de la méthode maison (part des jours de chaque état HMM) :")
    print(croise.round(2).to_string())


if __name__ == "__main__":
    main()
