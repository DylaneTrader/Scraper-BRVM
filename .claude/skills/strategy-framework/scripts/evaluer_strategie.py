"""Juger les bilans d'une stratégie BRVM : à écarter, non prouvée, ou à présenter à l'utilisateur.

Lit les bilans produits par regles_brvm.bilan() (exemple_test.py --json de la
skill vectorbt, ou tout script qui l'appelle). Un bilan peut porter, en plus,
`hors_echantillon` (vrai si ses séances n'ont servi à aucun réglage, par
walk-forward-validation), `essais` et `dsr` (Sharpe dégonflé). Les seuils
sont des points de départ à discuter, pas des règles de gestion.

Usage :
    .venv/Scripts/python -W ignore evaluer_strategie.py --bilans /tmp/bilans.json
    .venv/Scripts/python -W ignore evaluer_strategie.py --demo
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vectorbt" / "scripts"))

import regles_brvm as rb  # noqa: E402
from regles_brvm import d  # noqa: E402

DSR_MIN = 0.95


def juger(b: dict) -> tuple[str, list[str]]:
    s, ac, ref = b["mesures"], b["achat_conservation"], b["brvmc"]
    haut = b["sensibilite_frais"].get(f"{max(rb.FRAIS_TESTES):.3f}", {})
    motifs, ecarter, prouver = [], False, []

    if s["rendement_annuel_pct"] <= 0:
        ecarter = True
        motifs.append(f"rendement annuel {s['rendement_annuel_pct']:.2f} % à {b['frais_aller']:.1%} de frais")
    if s["rendement_annuel_pct"] < ac["rendement_annuel_pct"] and (s["sharpe"] or -9) < (ac["sharpe"] or -9):
        ecarter = True
        motifs.append(f"moins bien que l'achat-conservation en rendement ({s['rendement_annuel_pct']:.2f} % "
                      f"contre {ac['rendement_annuel_pct']:.2f} %) et en Sharpe ({s['sharpe']} contre {ac['sharpe']})")
    elif s["rendement_annuel_pct"] < ac["rendement_annuel_pct"]:
        motifs.append(f"rendement sous l'achat-conservation ({s['rendement_annuel_pct']:.2f} % contre "
                      f"{ac['rendement_annuel_pct']:.2f} %) : ne se défend que par le risque "
                      f"(perte max {s['perte_max_pct']} % contre {ac['perte_max_pct']} %)")
    if haut and haut["rendement_annuel_pct"] <= 0 < s["rendement_annuel_pct"]:
        motifs.append(f"négative à {max(rb.FRAIS_TESTES):.1%} de frais : dépend du niveau de frais")
    if (s["sharpe"] or -9) < (ref["sharpe"] or -9):
        motifs.append(f"Sharpe sous BRVMC ({s['sharpe']} contre {ref['sharpe']})")

    if b["operations"] < rb.OPERATIONS_MIN:
        prouver.append(f"{b['operations']} opérations, moins de {rb.OPERATIONS_MIN}")
    if not b.get("hors_echantillon"):
        prouver.append("aucun résultat hors échantillon (walk-forward-validation)")
    if b.get("dsr") is None:
        prouver.append(f"Sharpe dégonflé non calculé (essais : {b.get('essais', 'non déclarés')})")
    elif b["dsr"] < DSR_MIN:
        prouver.append(f"Sharpe dégonflé {b['dsr']:.2f}, sous {DSR_MIN}")

    if ecarter:
        return "À ÉCARTER", motifs + prouver
    if prouver:
        return "NON PROUVÉE", motifs + prouver
    return "À PRÉSENTER À L'UTILISATEUR", motifs or ["tous les contrôles passent"]


def demo() -> list[dict]:
    """Bilans réels : croisement MM20/MM100 sur trois titres, cours bruts."""
    from exemple_test import croisement
    bilans = []
    for code in ("SNTS", "SGBC", "ORAC"):
        cl = d.cours(code, "2010-01-01").iloc[:, 0].dropna()
        ech = d.echanges(code, "2010-01-01").iloc[:, 0].reindex(cl.index, fill_value=False)
        bilans.append(rb.bilan(f"MM20/MM100 sur {code}", cl, croisement(cl), ech) | {"essais": 1})
    return bilans


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--bilans", help="JSON : un bilan ou une liste de bilans")
    p.add_argument("--demo", action="store_true")
    a = p.parse_args()
    if a.demo:
        bilans = demo()
    elif a.bilans:
        with open(a.bilans, encoding="utf-8") as fh:
            bilans = json.load(fh)
        bilans = bilans if isinstance(bilans, list) else [bilans]
    else:
        p.error("--bilans ou --demo")
    for b in bilans:
        verdict, motifs = juger(b)
        print(f"\n{b['strategie']} ({b['debut']} au {b['fin']}, {b['operations']} opérations) : {verdict}")
        for m in motifs:
            print(f"  - {m}")
    print("\nLa décision d'enregistrer une stratégie dans l'app appartient à l'utilisateur (brvm-quant §5).")


if __name__ == "__main__":
    main()
