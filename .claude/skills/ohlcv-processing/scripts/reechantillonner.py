"""Barres hebdomadaires ou mensuelles d'un titre BRVM, et rendements par période.

Une période sans échange garde des cours vides (NaN) et un volume nul : elle
n'est jamais remplacée par une barre plate. Le rendement d'une période sans
échange vaut NaN, et le suivant couvre les deux, comme `donnees.rendements()`.

    .venv/Scripts/python -W ignore reechantillonner.py SNTS --frequence W-FRI --debut 2025-01-01
    .venv/Scripts/python -W ignore reechantillonner.py UNLC --frequence W-FRI --debut 2023-01-01
    .venv/Scripts/python -W ignore reechantillonner.py SGBC --frequence ME
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

PERIODES_PAR_AN = {"W-FRI": 52, "ME": 12, "QE": 4}


def barres(code: str, frequence: str = "W-FRI", debut=None, fin=None) -> pd.DataFrame:
    """OHLCV par période, à partir des seules séances d'échange du titre.

    `seances_echange` : séances où le titre s'est échangé ; `seances_marche` :
    séances BRVM de la période ; `derniere_seance` : date réelle de la dernière
    clôture (le libellé de période reste le vendredi ou la fin de mois, même
    férié). `en_cours` : la période n'est pas terminée à la dernière séance lue.
    """
    brut = d.ohlcv(code, debut, fin, calendrier=False)
    groupes = brut.resample(frequence)
    rendu = groupes.agg(
        {"ouverture": "first", "plus_haut": "max", "plus_bas": "min", "cloture": "last",
         "volume_titres": "sum", "volume_fcfa": "sum"}
    )
    rendu["seances_echange"] = groupes["cloture"].count()
    rendu["derniere_seance"] = brut.index.to_series().resample(frequence).max()
    calendrier = d.seances(rendu.index.min() - pd.Timedelta(days=40), brut.index.max())
    rendu["seances_marche"] = pd.Series(1, index=calendrier).resample(frequence).sum().reindex(rendu.index).fillna(0).astype(int)
    rendu["en_cours"] = rendu.index > d.seances().max()
    return rendu


def rendements_periodes(codes, frequence: str = "W-FRI", debut=None, fin=None) -> pd.DataFrame:
    """Rendement de la dernière clôture échangée d'une période à celle de la précédente.

    NaN pour une période sans échange : le rendement suivant couvre toute
    l'absence. Ne pas passer ces rendements à `d.mesures`, qui annualise avec
    252 séances : `volatilite_periodes` annualise avec le bon nombre de périodes.
    """
    cours = d.cours(codes, debut, fin)
    echange = d.echanges(codes, debut, fin).reindex_like(cours).fillna(False).astype(bool)
    fins = cours.where(echange).resample(frequence).last()  # last() saute les NaN
    return fins.apply(lambda s: s.dropna().pct_change()).reindex(fins.index)


def volatilite_periodes(rends: pd.Series, frequence: str) -> float:
    """Écart-type annualisé en pourcentage, sur le modèle de `risque.volatilite_annualisee`."""
    valeurs = rends.dropna()
    return round(float(valeurs.std(ddof=1)) * math.sqrt(PERIODES_PAR_AN[frequence]) * 100, 2)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("titre")
    parser.add_argument("--frequence", default="W-FRI", choices=sorted(PERIODES_PAR_AN))
    parser.add_argument("--debut")
    parser.add_argument("--fin")
    args = parser.parse_args()

    b = barres(args.titre, args.frequence, args.debut, args.fin)
    print(f"{args.titre} en {args.frequence} : {len(b)} périodes, "
          f"{int(b['cloture'].isna().sum())} sans aucun échange, "
          f"{int((b['seances_echange'] < b['seances_marche']).sum())} incomplètes, "
          f"{int(b['en_cours'].sum())} en cours")
    colonnes = ["cloture", "volume_fcfa", "seances_echange", "seances_marche", "derniere_seance", "en_cours"]
    with pd.option_context("display.width", 160):
        print(b[colonnes].tail(8).to_string())

    ticker = d.tickers(args.titre)[0]
    r = rendements_periodes(args.titre, args.frequence, args.debut, args.fin)[ticker]
    r_zero = r.fillna(0.0)
    print(f"\nVolatilité annualisée ({PERIODES_PAR_AN[args.frequence]} périodes par an) : "
          f"{volatilite_periodes(r, args.frequence)} % avec les NaN, "
          f"{volatilite_periodes(r_zero, args.frequence)} % si on les remplace par 0 (faux)")
    rj = d.rendements(args.titre, args.debut, args.fin)[ticker].dropna()
    print(f"Pour comparaison, quotidien par d.mesures : {d.mesures.volatilite_annualisee(rj.to_numpy())} %")


if __name__ == "__main__":
    main()
