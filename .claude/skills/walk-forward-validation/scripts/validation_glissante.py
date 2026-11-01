"""Validation glissante (walk-forward) sur la BRVM, fenêtres comptées en séances.

    --compter        combien de fenêtres l'historique de chaque titre permet
    --titre SNTS     optimisation walk-forward d'un croisement de moyennes :
                     dans chaque fenêtre d'apprentissage, le meilleur couple
                     est choisi, puis appliqué à la fenêtre de test suivante ;
                     les périodes de test mises bout à bout font le résultat.

Usage :
    .venv/Scripts/python -W ignore validation_glissante.py --compter
    .venv/Scripts/python -W ignore \\
        validation_glissante.py --titre SNTS --apprentissage 756 --test 252
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vectorbt" / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import regles_brvm as rb  # noqa: E402
from balayage_parametres import positions_voulues, sharpe_par_colonne  # noqa: E402
from regles_brvm import d  # noqa: E402

AN = d.SEANCES_PAR_AN
CONFIGURATIONS = {  # nom : (apprentissage, test), en séances
    "3 ans / 1 an": (3 * AN, AN),
    "3 ans / 6 mois": (3 * AN, AN // 2),
    "2 ans / 6 mois": (2 * AN, AN // 2),
    "5 ans / 1 an": (5 * AN, AN),
}


def decouper(n, apprentissage, test, pas=None, croissante=False, purge=0):
    """Couples (indices d'apprentissage, indices de test), dans l'ordre du temps.

    Glissante : l'apprentissage garde sa longueur et avance. Croissante : il
    part toujours du début. `purge` : séances retirées à la fin de
    l'apprentissage quand une étiquette y regarde au-delà du début du test
    (étiquette à h séances : purge h + 1).
    """
    pas = pas or test
    debut_test = apprentissage
    while debut_test + test <= n:
        debut_app = 0 if croissante else debut_test - apprentissage
        yield np.arange(debut_app, debut_test - purge), np.arange(debut_test, debut_test + test)
        debut_test += pas


def nombre_fenetres(n, apprentissage, test, pas=None) -> int:
    pas = pas or test
    return max(0, (n - apprentissage - test) // pas + 1)


def compter(debut=None) -> None:
    cl = d.cours(None, debut)
    seances = cl.notna().sum()
    premieres = cl.apply(lambda s: s.first_valid_index())
    ecartes = set(d.liquidite(None, "2023-01-01").query("ecarte").index)
    lignes = [{"titre": "BRVMC (indice)", "premiere": d.seances(debut).min().date(),
               "seances_depuis": len(d.seances(debut))}]
    lignes += [{"titre": t + (" (écarté)" if t in ecartes else ""), "premiere": premieres[t].date(),
                "seances_depuis": int(seances[t])} for t in cl.columns]
    tab = pd.DataFrame(lignes).set_index("titre")
    for nom, (app, test) in CONFIGURATIONS.items():
        tab[nom] = [nombre_fenetres(n, app, test) for n in tab["seances_depuis"]]
    print(tab.sort_values("seances_depuis", ascending=False).to_string())
    print("seances_depuis : séances BRVM depuis la première cotation, échangées ou non.")
    titres = tab.iloc[1:]
    print(f"\n{len(titres)} titres avec historique. Fenêtres « 3 ans / 1 an » : médiane "
          f"{int(titres['3 ans / 1 an'].median())}, "
          f"{int((titres['3 ans / 1 an'] >= 8).sum())} titres en permettent au moins 8, "
          f"{int((titres['3 ans / 1 an'] == 0).sum())} aucune.")


def walk_forward(cl, ech, apprentissage, test, croissante=False):
    """Choix du couple dans chaque apprentissage, positions de test mises bout à bout."""
    voulu = positions_voulues(cl)
    rends = rb.simuler(cl, voulu, ech).returns()  # frais d.FRAIS_ALLER compris
    lignes, morceaux = [], []
    for i_app, i_test in decouper(len(cl), apprentissage, test, croissante=croissante):
        # Sharpe indéfini = aucune position de toute la fenêtre : compté zéro.
        sh_app = sharpe_par_colonne(rends.iloc[i_app]).fillna(0.0)
        sh_test = sharpe_par_colonne(rends.iloc[i_test]).fillna(0.0)
        choix = sh_app.idxmax()
        lignes.append({
            "test_du": cl.index[i_test[0]].date(), "au": cl.index[i_test[-1]].date(),
            "retenue": f"MM{choix[0]}/MM{choix[1]}",
            "sharpe_app": round(sh_app[choix], 2), "sharpe_test": round(sh_test[choix], 2),
            "rang_test": int(sh_test.rank(ascending=False)[choix]),
            "investi_test_pct": round(float(voulu[choix].iloc[i_test].mean()) * 100),
        })
        morceaux.append(voulu[choix].iloc[i_test])
    return pd.DataFrame(lignes), pd.concat(morceaux), voulu.shape[1]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--compter", action="store_true")
    p.add_argument("--titre")
    p.add_argument("--debut", default="2010-01-01")
    p.add_argument("--apprentissage", type=int, default=3 * AN, help="séances")
    p.add_argument("--test", type=int, default=AN, help="séances")
    p.add_argument("--croissante", action="store_true", help="apprentissage depuis le début")
    a = p.parse_args()
    if a.compter:
        compter(a.debut)
        return
    if not a.titre:
        p.error("--compter ou --titre")

    cl = d.cours(a.titre, a.debut).iloc[:, 0].dropna()
    ech = d.echanges(a.titre, a.debut).iloc[:, 0].reindex(cl.index, fill_value=False)
    n = nombre_fenetres(len(cl), a.apprentissage, a.test)
    print(f"{a.titre} : {len(cl)} séances du {cl.index[0].date()} au {cl.index[-1].date()} ; "
          f"apprentissage {a.apprentissage}, test {a.test} séances, "
          f"{'croissante' if a.croissante else 'glissante'} : {n} fenêtres")
    if n == 0:
        print("Historique trop court pour cette configuration : raccourcir ou renoncer.")
        return
    fenetres, voulu_test, essais = walk_forward(cl, ech, a.apprentissage, a.test, a.croissante)
    print(fenetres.to_string(index=False))
    moy_app, moy_test = fenetres["sharpe_app"].mean(), fenetres["sharpe_test"].mean()
    print(f"\nSharpe moyen : apprentissage {moy_app:.2f}, test {moy_test:.2f} ; "
          f"{fenetres['retenue'].nunique()} couples différents retenus en {len(fenetres)} fenêtres ; "
          f"{essais} couples essayés à chaque fois.")
    print("Un Sharpe mesuré sur 252 séances a un écart-type d'environ 1 : "
          "une fenêtre seule ne dit rien, leur suite oui.")
    periode = voulu_test.index
    b = rb.bilan(f"Walk-forward MM sur {a.titre}, périodes de test bout à bout",
                 cl.loc[periode], voulu_test, ech.loc[periode])
    rb.afficher(b)


if __name__ == "__main__":
    main()
