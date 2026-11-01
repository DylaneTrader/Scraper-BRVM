#!/usr/bin/env python3
"""Pertes depuis un sommet d'un titre, d'un indice ou d'un portefeuille simulé : chaque épisode, et l'état présent.

La perte maximale citée vient de `d.mesures.drawdown_maximum`, la courbe de
`d.mesures.courbe_drawdown`. Un portefeuille simulé de BRVM app (page
Simulation) est valorisé chaque séance par `d.valeur_portefeuille`.

    .venv/Scripts/python -W ignore pertes_maximales.py --titre SNTS --debut 2015-01-01
    .venv/Scripts/python -W ignore pertes_maximales.py --indice BRVMC --seuil 0.15
    .venv/Scripts/python -W ignore pertes_maximales.py --portefeuille Dynamite
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

SEUILS_ALERTE = [(0.05, "vigilance"), (0.10, "alerte"), (0.15, "revue par la gestion"), (0.20, "comité des risques")]


def serie(a) -> tuple[pd.Series, str, bool]:
    if a.titre:
        t = d.tickers(a.titre)[0]
        return (d.cours(t, a.debut, ajuste=a.ajuste)[t].dropna(),
                f"titre {t}{', dividendes réinvestis' if a.ajuste else ', cours bruts'}", True)
    if a.indice:
        return d.indices(a.indice, a.debut)[a.indice].dropna(), f"indice {a.indice}", True
    v = d.valeur_portefeuille(a.portefeuille)
    v = v[v.index >= pd.Timestamp(a.debut)] if a.debut else v
    return v, f"portefeuille simulé « {a.portefeuille} »", True


def episodes(s: pd.Series) -> list[dict]:
    """Découpe la courbe de BRVM app en épisodes : sommet, creux, retour au sommet."""
    courbe = d.mesures.courbe_drawdown(list(zip(s.index, s.to_numpy())))
    rendu, en_cours, sommet, i_sommet = [], None, courbe[0][0], 0
    for i, (date, dd) in enumerate(courbe):
        if dd is None or dd >= 0:
            if en_cours:
                en_cours.update(reprise=date, obs_reprise=i - en_cours.pop("_i_creux"))
                rendu.append(en_cours)
                en_cours = None
            sommet, i_sommet = date, i
        elif en_cours is None or dd < en_cours["profondeur"]:
            if en_cours is None:
                en_cours = {"sommet": sommet, "creux": date, "profondeur": dd, "obs_baisse": i - i_sommet,
                            "_i_creux": i}
            else:
                en_cours.update(creux=date, profondeur=dd, obs_baisse=i - i_sommet, _i_creux=i)
    if en_cours:
        en_cours.update(reprise=None, obs_reprise=len(courbe) - 1 - en_cours.pop("_i_creux"))
        rendu.append(en_cours)
    return rendu


def main() -> None:
    p = argparse.ArgumentParser(description="Pertes depuis un sommet, épisode par épisode.")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--titre")
    g.add_argument("--indice")
    g.add_argument("--portefeuille", help="nom dans data/portefeuilles.json")
    p.add_argument("--debut")
    p.add_argument("--seuil", type=float, default=0.10, help="profondeur minimale d'un épisode listé")
    p.add_argument("--nombre", type=int, default=10)
    p.add_argument("--ajuste", action="store_true", help="titre : cours corrigés des dividendes")
    a = p.parse_args()

    s, nom, en_seances = serie(a)
    unite = "séances" if en_seances else "valorisations"
    dd_max = d.mesures.drawdown_maximum(s.to_numpy())
    eps = [e for e in episodes(s) if e["profondeur"] <= -a.seuil * 100]
    print(f"{nom}, du {s.index[0].date()} au {s.index[-1].date()} ({len(s)} {unite})")
    print(f"Perte maximale depuis un sommet : {str(dd_max).replace('.', ',')} %")
    print(f"Épisodes de plus de {a.seuil:.0%} : {len(eps)}, les {min(a.nombre, len(eps))} plus profonds :")
    if eps:
        t = pd.DataFrame(sorted(eps, key=lambda e: e["profondeur"])[: a.nombre])
        t["sommet"] = t["sommet"].dt.date
        t["creux"] = t["creux"].dt.date
        t["reprise"] = t["reprise"].map(lambda x: "en cours" if x is None or pd.isna(x) else x.date())
        t = t.rename(columns={"profondeur": "perte_%", "obs_baisse": f"{unite}_de_baisse",
                              "obs_reprise": f"{unite}_de_reprise"})
        if en_seances:
            t["minimum_a_7,5%"] = [math.ceil(math.log(1 + x / 100) / math.log(1 - d.LIMITE_VARIATION))
                                   for x in t["perte_%"]]
        print(t.to_string(index=False, float_format=lambda x: f"{x:.2f}".replace(".", ",")))

    pires = {k: (s / s.shift(k) - 1).min() for k in (1, 5, 20)}
    print(f"\nPires baisses sur 1, 5 et 20 {unite} : "
          + " ; ".join(f"{v:.2%}".replace(".", ",") for v in pires.values()))

    courant = 1 - s.iloc[-1] / s.max()
    niveau = "normal"
    for seuil, libelle in SEUILS_ALERTE:
        if courant >= seuil:
            niveau = libelle
    gain = courant / (1 - courant) if courant < 1 else float("inf")
    print(f"\nAujourd'hui : {courant:.2%} sous le plus haut du {s.idxmax().date()} ; "
          f"gain nécessaire pour y revenir : {gain:.2%} ; niveau d'alerte proposé : {niveau}".replace(".", ","))
    print("Seuils internes proposés (5, 10, 15, 20 %), à valider par la gestion : aucun n'est réglementaire.")


if __name__ == "__main__":
    main()
