"""Trois stratégies classiques testées sur un titre BRVM, avec les règles de regles_brvm.

    croisement de moyennes   détenir quand MM20 > MM100
    retour à la moyenne      entrer quand RSI(14) < 30, sortir quand RSI(14) > 70
    cassure                  entrer au-dessus du plus haut de 50 séances,
                             sortir sous le plus bas de 20 séances

Usage :
    .venv/Scripts/python -W ignore exemple_test.py --titre SNTS
    .venv/Scripts/python -W ignore exemple_test.py --titre ORAC --prix ouverture --json /tmp/bilans.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vectorbt" / "scripts"))

import pandas as pd  # noqa: E402
import pandas_ta as ta  # noqa: E402
import regles_brvm as rb  # noqa: E402
import vectorbt as vbt  # noqa: E402
from regles_brvm import d  # noqa: E402


def avec_hysteresis(allumer: pd.Series, eteindre: pd.Series) -> pd.Series:
    """Position voulue qui s'allume sur une condition et s'éteint sur une autre."""
    etat = pd.Series(float("nan"), index=allumer.index)
    etat[eteindre] = 0.0
    etat[allumer] = 1.0
    return etat.ffill().fillna(0.0).astype(bool)


def croisement(cl: pd.Series, rapide=20, lente=100) -> pd.Series:
    return vbt.MA.run(cl, rapide).ma > vbt.MA.run(cl, lente).ma.to_numpy()


def retour_moyenne(cl: pd.Series, bas=30, haut=70) -> pd.Series:
    rsi = ta.rsi(cl, length=14)  # RSI de Wilder
    return avec_hysteresis(rsi < bas, rsi > haut)


def cassure(cl: pd.Series, entree=50, sortie=20) -> pd.Series:
    plus_haut = cl.rolling(entree).max().shift(1)
    plus_bas = cl.rolling(sortie).min().shift(1)
    return avec_hysteresis(cl > plus_haut, cl < plus_bas)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--titre", default="SNTS")
    p.add_argument("--debut", default="2010-01-01", help="après la rupture SGBC d'octobre 2009")
    p.add_argument("--fin", default=None)
    p.add_argument("--prix", choices=["cloture", "ouverture"], default="cloture",
                   help="prix d'exécution en J+1")
    p.add_argument("--dividendes", action="store_true",
                   help="valoriser en cours ajustés des dividendes retenus (signaux toujours sur cours bruts)")
    p.add_argument("--json", help="écrire les bilans dans ce fichier")
    a = p.parse_args()

    cl = d.cours(a.titre, a.debut, a.fin).iloc[:, 0].dropna()
    ech = d.echanges(a.titre, a.debut, a.fin).iloc[:, 0].reindex(cl.index, fill_value=False)
    prix = d.cours(a.titre, a.debut, a.fin, champ="ouverture").iloc[:, 0].reindex(cl.index) \
        if a.prix == "ouverture" else None
    # Cours ajustés (d.dividendes_retenus) : juste sur la durée du test, faux au jour près autour d'un détachement.
    valo = d.cours(a.titre, a.debut, a.fin, ajuste=True).iloc[:, 0].reindex(cl.index) \
        if a.dividendes else cl
    if a.dividendes and prix is not None:
        prix = prix * valo / cl

    liq = d.liquidite(a.titre, a.debut, a.fin).iloc[0]
    anom = d.anomalies(a.titre, a.debut, a.fin)
    print(f"{liq.name} : {len(cl)} séances, dernière date {cl.index[-1].date()}, "
          f"part illiquide {liq['part_illiquide']:.0%}, volume médian {liq['volume_median_fcfa']:,.0f} FCFA")
    if liq["ecarte"]:
        print("  ⚠️ titre écarté par d.univers() : cours figés ou absents plus de 40 % du temps.")
    if len(anom):
        print(f"  ⚠️ {len(anom)} variation(s) de plus de 40 % dans la période : voir d.anomalies().")

    bilans = []
    for nom, voulu in (("Croisement MM20/MM100", croisement(cl)),
                       ("RSI(14) 30/70", retour_moyenne(cl)),
                       ("Cassure 50/20", cassure(cl))):
        suffixe = ", dividendes compris" if a.dividendes else ", cours bruts"
        b = rb.bilan(f"{nom} sur {a.titre}, exécution {a.prix} J+1{suffixe}", valo, voulu, ech, prix)
        rb.afficher(b)
        bilans.append(b)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(bilans, f, ensure_ascii=False, indent=1)
        print(f"\nBilans écrits dans {a.json}")


if __name__ == "__main__":
    main()
