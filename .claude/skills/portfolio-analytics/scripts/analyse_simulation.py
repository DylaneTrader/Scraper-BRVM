#!/usr/bin/env python3
"""Performance et risque d'un portefeuille simulé de BRVM app (page Simulation Portefeuille).

La valeur quotidienne est reconstituée à partir de data/portefeuilles.json :
montant initial, achats et ventes à leur date, frais compris, titres valorisés
au dernier cours connu (`d.valeur_portefeuille`). Les mesures sont celles de
`d.mesures` ; le Sharpe à taux nul est celui qu'affiche la page Simulation.

    .venv/Scripts/python -W ignore analyse_simulation.py Dynamite
    .venv/Scripts/python -W ignore analyse_simulation.py Dynamite --reference BRVM30
    .venv/Scripts/python -W ignore analyse_simulation.py --tous
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

MOIS = ["janv", "févr", "mars", "avr", "mai", "juin", "juil", "août", "sept", "oct", "nov", "déc"]


def pct(x, dec=2) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n.d."
    return f"{x:.{dec}f} %".replace(".", ",")


def nombre(x, dec=2) -> str:
    return "n.d." if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{dec}f}".replace(".", ",")


def serie(nom: str, debut, fin) -> pd.Series:
    v = d.valeur_portefeuille(nom, fin)
    return v[v.index >= pd.Timestamp(debut)] if debut else v


def mesures(v: pd.Series) -> dict:
    r = d.mesures.rendements(v.to_numpy())
    jours = (v.index[-1] - v.index[0]).days
    perf = v.iloc[-1] / v.iloc[0] - 1
    dd = d.mesures.drawdown_maximum(v.to_numpy())
    var = d.mesures.var_historique(r)
    return {
        "debut": v.index[0].date(), "fin": v.index[-1].date(), "rendements": len(r),
        "perf": perf * 100, "perf_an": ((1 + perf) ** (365 / jours) - 1) * 100 if jours > 0 else None,
        "vol": d.mesures.volatilite_annualisee(r),
        "sharpe": d.mesures.sharpe(r, d.TAUX_SANS_RISQUE), "sharpe_page": d.mesures.sharpe(r, 0.0),
        "sortino": d.mesures.sortino(r, d.TAUX_SANS_RISQUE),
        "var95": var * 100 if var is not None else None, "dd": dd,
        "calmar": d.mesures.calmar(perf * 100, jours, dd),
    }


def comparer(v: pd.Series, code_ref: str) -> dict | None:
    ref = d.indices(code_ref, v.index[0] - pd.Timedelta(days=40), v.index[-1])[code_ref].dropna()
    b = ref.reindex(ref.index.union(v.index)).ffill().reindex(v.index)
    if b.notna().sum() < 3:
        return None
    rf, rb = v.pct_change().dropna(), b.pct_change().dropna()
    beta = d.mesures.beta_glissant(v.to_dict(), b.to_dict(), len(v) - 1)
    actif = (rf - rb).dropna().to_numpy()
    ecart_suivi = float(np.std(actif, ddof=1)) * math.sqrt(d.SEANCES_PAR_AN)
    return {
        "reference": code_ref, "points": len(v),
        "perf_pf": (v.iloc[-1] / v.iloc[0] - 1) * 100, "perf_ref": (b.iloc[-1] / b.iloc[0] - 1) * 100,
        "beta": beta[-1][1] if beta else None,
        "correlation": d.mesures.correlation(rf.to_numpy(), rb.to_numpy()),
        "ecart_suivi": ecart_suivi * 100,
        "ratio_information": float(np.mean(actif)) * d.SEANCES_PAR_AN / ecart_suivi if ecart_suivi else None,
    }


def tableau_mensuel(v: pd.Series) -> pd.DataFrame:
    fin_mois = v.resample("ME").last()
    r = fin_mois.pct_change().dropna()
    t = pd.DataFrame({"annee": r.index.year, "mois": r.index.month, "r": r.to_numpy() * 100})
    t = t.pivot(index="annee", columns="mois", values="r")
    t.columns = [MOIS[m - 1] for m in t.columns]
    t.index.name = None
    return t.round(2)


def rapport(nom: str, debut, fin, reference: str) -> None:
    pf = d.portefeuille(nom)
    v = serie(nom, debut, fin)
    if len(v) < 3:
        raise SystemExit(f"{nom} : {len(v)} séances sur la période, rien à mesurer")
    m = mesures(v)
    q = d.positions(nom)
    print(f"Portefeuille simulé « {nom} », du {m['debut']} au {m['fin']} ({len(v)} séances)")
    montant = f"{pf['montant_initial']:,.0f}".replace(",", " ")
    print(f"Montant initial {montant} FCFA ; frais {pf['frais_courtage_pct']} % par ordre ; "
          f"{len(q)} lignes détenues, {len(pf.get('ventes', []))} vente(s)")
    if m["rendements"] < 30:
        print(f"⚠️ {m['rendements']} rendements seulement : aucune de ces mesures n'est citable")
    print()
    lignes = [
        ("Valeur finale (FCFA)", f"{v.iloc[-1]:,.0f}".replace(",", " ")),
        ("Performance de la période", pct(m["perf"])),
        ("Performance annualisée (composée, 365 j)", pct(m["perf_an"])),
        ("Volatilité annualisée", pct(m["vol"])),
        (f"Sharpe (taux sans risque {d.TAUX_SANS_RISQUE:.0%})", nombre(m["sharpe"])),
        ("Sharpe à taux nul (page Simulation)", nombre(m["sharpe_page"])),
        (f"Sortino (cible {d.TAUX_SANS_RISQUE:.0%})", nombre(m["sortino"])),
        ("VaR historique 95 %, une séance", pct(m["var95"]) if m["var95"] is not None else "n.d. (20 requis)"),
        ("Perte maximale depuis un sommet", pct(-m["dd"]) if m["dd"] is not None else "n.d."),
        ("Calmar", nombre(m["calmar"])),
    ]
    for libelle, valeur in lignes:
        print(f"  {libelle:<48} {valeur:>14}")
    print()
    c = comparer(v, reference)
    if c is None:
        print(f"Référence {reference} : moins de 3 points sur la période, comparaison impossible.")
    else:
        print(f"Référence {c['reference']} : {c['points']} séances")
        print(f"  {'Performance portefeuille / référence':<48} {pct(c['perf_pf']):>14} / {pct(c['perf_ref'])}")
        print(f"  {'Bêta sur la période':<48} {nombre(c['beta'], 3):>14}")
        corr = nombre(c["correlation"], 3) if c["correlation"] is not None else "n.d. (31 requis)"
        print(f"  {'Corrélation':<48} {corr:>14}")
        print(f"  {'Écart de suivi annualisé':<48} {pct(c['ecart_suivi']):>14}")
        print(f"  {'Ratio d information':<48} {nombre(c['ratio_information']):>14}")
    print()
    print("Rendements mensuels (%, dernière valeur du mois) :")
    print(tableau_mensuel(v).to_string(na_rep="", float_format=lambda x: f"{x:.2f}".replace(".", ",")))


def synthese(debut, fin) -> None:
    lignes = []
    for nom in d.portefeuilles():
        try:
            v = serie(nom, debut, fin)
        except ValueError:
            continue
        if len(v) < 3:
            continue
        m = mesures(v)
        lignes.append({"portefeuille": nom, "debut": m["debut"], "rendements": m["rendements"],
                       "perf_%": m["perf"], "perf_an_%": m["perf_an"], "vol_%": m["vol"],
                       "sharpe": m["sharpe"], "sortino": m["sortino"], "var95_%": m["var95"],
                       "perte_max_%": m["dd"]})
    if not lignes:
        raise SystemExit("aucun portefeuille simulé mesurable dans data/portefeuilles.json")
    print(pd.DataFrame(lignes).set_index("portefeuille").to_string(
        na_rep="n.d.", float_format=lambda x: f"{x:.2f}".replace(".", ",")))


def main() -> None:
    p = argparse.ArgumentParser(description="Performance et risque d'un portefeuille simulé de BRVM app.")
    p.add_argument("portefeuille", nargs="?", help="nom dans data/portefeuilles.json, par exemple Dynamite")
    p.add_argument("--tous", action="store_true", help="une ligne par portefeuille simulé")
    p.add_argument("--debut", help="défaut : création du portefeuille")
    p.add_argument("--fin")
    p.add_argument("--reference", default="BRVMC", help="indice de comparaison (BRVMC par défaut, comme la page)")
    a = p.parse_args()
    if a.tous:
        synthese(a.debut, a.fin)
    elif a.portefeuille:
        rapport(a.portefeuille, a.debut, a.fin, a.reference)
    else:
        p.error(f"donner un portefeuille ({', '.join(d.portefeuilles()) or 'aucun'}) ou --tous")


if __name__ == "__main__":
    main()
