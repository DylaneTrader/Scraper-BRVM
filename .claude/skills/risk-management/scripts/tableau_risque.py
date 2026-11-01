#!/usr/bin/env python3
"""Tableau de risque d'une poche d'actions BRVM détenue.

Les lignes viennent d'un portefeuille simulé de BRVM app (page Simulation,
data/portefeuilles.json : quantités détenues, actif net = titres + liquidités)
ou sont saisies en montants FCFA. Le risque de
marché est une simulation historique : les quantités détenues aujourd'hui,
valorisées à chaque séance de l'année écoulée.

    .venv/Scripts/python -W ignore tableau_risque.py --portefeuille Dynamite
    .venv/Scripts/python -W ignore tableau_risque.py --lignes SNTS=6e8,SGBC=2e8,ORAC=1.1e8,ETIT=5e7 --actif-net 5e9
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

# Seuils d'alerte PROPOSÉS sur la perte depuis le plus haut : internes, aucun n'est réglementaire.
SEUILS_ALERTE = [(0.05, "vigilance"), (0.10, "alerte : revoir les lignes en perte"),
                 (0.15, "revue par la gestion"), (0.20, "comité des risques")]


def fcfa(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def pct(x, dec=2) -> str:
    return "n.d." if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.{dec}f} %".replace(".", ",")


def niveau_alerte(perte: float) -> str:
    rendu = "normal"
    for seuil, libelle in SEUILS_ALERTE:
        if perte >= seuil:
            rendu = libelle
    return rendu


def lignes_portefeuille(nom: str) -> tuple[pd.Series, float, str]:
    """Quantités détenues par un portefeuille simulé, et sa valeur totale (liquidités comprises)."""
    quantites = d.positions(nom)
    if quantites.empty:
        raise SystemExit(f"{nom} : aucune ligne détenue dans data/portefeuilles.json")
    valeur = d.valeur_portefeuille(nom)
    return quantites, float(valeur.iloc[-1]), str(valeur.index[-1].date())


def lignes_saisies(texte: str, prix: pd.Series) -> pd.Series:
    montants = {}
    for morceau in texte.split(","):
        code, montant = morceau.split("=")
        montants[d.tickers(code.strip())[0]] = float(montant)
    m = pd.Series(montants)
    return m / prix.reindex(m.index)


def series_sans_echange(echange: pd.Series) -> tuple[int, int]:
    """Plus longue suite de séances sans échange, et celle en cours."""
    sans = ~echange.astype(bool)
    if not sans.any():
        return 0, 0
    longueurs = sans.groupby((~sans).cumsum()).sum()
    return int(longueurs.max()), int(longueurs.iloc[-1]) if sans.iloc[-1] else 0


def seances_minimales(baisse: float) -> int:
    """Séances qu'il faut au moins pour une baisse donnée, à 7,5 % par séance au plus."""
    return math.ceil(math.log(1 - baisse) / math.log(1 - d.LIMITE_VARIATION))


def main() -> None:
    p = argparse.ArgumentParser(description="Tableau de risque d'une poche d'actions BRVM.")
    p.add_argument("--portefeuille", help="nom dans data/portefeuilles.json (page Simulation)")
    p.add_argument("--lignes", help="SNTS=6e8,SGBC=2e8,... en FCFA")
    p.add_argument("--actif-net", type=float, help="FCFA, pour les poids dans le portefeuille ou le fonds")
    p.add_argument("--debut", help="défaut : un an avant la dernière séance")
    p.add_argument("--participation", type=float, default=0.20, help="part du volume médian vendable par séance")
    p.add_argument("--seances-alerte", type=int, default=20, help="au-delà, la ligne est signalée")
    a = p.parse_args()
    debut = a.debut or d.seances().max() - pd.DateOffset(years=1)

    if a.portefeuille:
        quantites, actif_net, date_inv = lignes_portefeuille(a.portefeuille)
        print(f"Portefeuille simulé « {a.portefeuille} » : lignes détenues au {date_inv}, "
              f"actif net {fcfa(actif_net)} FCFA liquidités comprises")
    elif a.lignes:
        codes = [d.tickers(m.split("=")[0].strip())[0] for m in a.lignes.split(",")]
        quantites = lignes_saisies(a.lignes, d.cours(codes, debut).iloc[-1])
        actif_net, date_inv = a.actif_net, None
    else:
        p.error("donner --portefeuille ou --lignes")
    tickers = list(quantites.index)
    # Un an de plus en amont : un titre sans échange au début de la fenêtre y garde son dernier cours.
    px = d.cours(tickers, pd.Timestamp(debut) - pd.DateOffset(years=1))
    px = px[px.index >= pd.Timestamp(debut)]
    dernier = px.iloc[-1]
    montants = quantites * dernier
    total = float(montants.sum())
    ref_actif = actif_net or total

    # 1. Composition et concentration
    ref = d.actions().reindex(tickers)
    compo = pd.DataFrame({"montant": montants, "poids_poche": montants / total,
                          "poids_actif_net": montants / ref_actif,
                          "secteur": ref["secteur"].str.replace("BRVM - ", ""), "pays": ref["pays"]})
    print(f"Valorisation au {px.index[-1].date()} : {fcfa(total)} FCFA, {len(tickers)} lignes"
          + (f", {pct(total / actif_net)} de l'actif net" if actif_net else ""))
    print(f"Nombre effectif de lignes (1 / somme des poids au carré) : {1 / (compo['poids_poche'] ** 2).sum():.1f}"
          .replace(".", ","))
    for axe in ("secteur", "pays"):
        g = compo.groupby(axe)["poids_poche"].sum().sort_values(ascending=False)
        print(f"Par {axe} : " + " ; ".join(f"{k} {pct(v, 1)}" for k, v in g.items()))

    # 2. Risque de marché : quantités d'aujourd'hui, cours de l'année écoulée
    complet = px.dropna()
    valeur = (complet * quantites).sum(axis=1)
    r = d.mesures.rendements(valeur.to_numpy())
    var = d.mesures.var_historique(r)
    queue = r[r <= var].mean() if var is not None else None
    dd = d.mesures.drawdown_maximum(valeur.to_numpy())
    perte_courante = 1 - valeur.iloc[-1] / valeur.max()
    brvmc = d.indices("BRVMC", complet.index[0], complet.index[-1])["BRVMC"]
    beta = d.mesures.beta_glissant(valeur.to_dict(), brvmc.to_dict(), len(valeur) - 1)
    print(f"\nRisque de marché, simulation historique du {complet.index[0].date()} au {complet.index[-1].date()} "
          f"({len(r)} rendements) :")
    premieres = px.apply(lambda s: s.first_valid_index())
    if premieres.max() > px.index[0]:
        print(f"  départ limité par la première cotation en base de {premieres.idxmax()}")
    lignes = [
        ("VaR historique 95 %, une séance", f"{pct(var)} soit {fcfa(-var * total)} FCFA" if var is not None else "n.d."),
        ("Perte moyenne au-delà de la VaR (calcul de la skill)", pct(queue) if queue is not None else "n.d."),
        ("Pire séance", f"{pct(r.min())} le {valeur.index[int(np.argmin(r)) + 1].date()}"),
        ("Volatilité annualisée", f"{d.mesures.volatilite_annualisee(r)} %".replace(".", ",")),
        ("Perte maximale depuis un sommet", f"{str(dd).replace('.', ',')} %"),
        ("Bêta contre BRVMC", str(beta[-1][1]).replace(".", ",") if beta else "n.d."),
        ("Toutes les lignes à -7,5 % une séance", f"{fcfa(total * d.LIMITE_VARIATION)} FCFA"),
        ("Trois séances de suite à -7,5 %", f"{pct(1 - (1 - d.LIMITE_VARIATION) ** 3, 1)}, "
                                           f"{fcfa(total * (1 - (1 - d.LIMITE_VARIATION) ** 3))} FCFA"),
    ]
    for libelle, valeur_txt in lignes:
        print(f"  {libelle:<54} {valeur_txt}")
    print(f"  Séances minimales pour une baisse de 10 / 20 / 30 % à ±7,5 % par séance : "
          f"{seances_minimales(0.10)} / {seances_minimales(0.20)} / {seances_minimales(0.30)}")

    # 3. Liquidité et emprise
    liq = d.liquidite(tickers, debut).reindex(tickers)
    ech = d.echanges(tickers, debut)
    capital = d.actions()["nombre_actions"].astype(float)  # data/societes
    par_seance = a.participation * liq["volume_median_fcfa"]
    t = pd.DataFrame({
        "poids": compo["poids_poche"].map(lambda x: pct(x, 1)),
        "montant": montants.map(fcfa),
        "vol_median": liq["volume_median_fcfa"].map(fcfa),
        "seances_sortie": np.ceil(montants / par_seance).astype(int),
        "sans_echange_max": pd.Series({c: series_sans_echange(ech[c])[0] for c in tickers}),
        "sans_echange_en_cours": pd.Series({c: series_sans_echange(ech[c])[1] for c in tickers}),
        "illiquide": liq["part_illiquide"].map(lambda x: pct(x, 0)),
        "emprise": (quantites / capital.reindex(tickers)).map(lambda x: pct(x, 3)),
    }).sort_values("seances_sortie", ascending=False)
    t["signal"] = np.where(t["seances_sortie"] > a.seances_alerte, "⚠️", "")
    cinq = float(np.minimum(montants, 5 * par_seance).sum()) / total
    print(f"\nLiquidité à {a.participation:.0%} du volume médian par séance "
          f"(⚠️ au-delà de {a.seances_alerte} séances pour sortir) :")
    print(t.to_string())
    print(f"Part de la poche vendable en 5 séances : {pct(cinq, 1)}")

    # 4. Seuils d'alerte
    print(f"\nPerte depuis le plus haut de l'année (portefeuille d'aujourd'hui) : {pct(perte_courante)} ; "
          f"niveau : {niveau_alerte(perte_courante)}")
    print("Seuils proposés : " + " ; ".join(f"{pct(s, 0)} {l}" for s, l in SEUILS_ALERTE)
          + ". Internes, à valider par la gestion : aucun n'est réglementaire.")

    # 5. Ratios par émetteur de l'Instruction n° 66/CREPMF/2021, sur la seule poche actions
    if not actif_net:
        print("\nRatios par émetteur (art. 41) : donner --actif-net pour les contrôler.")
        return
    plafonds = {c: d.plafond_emetteur(c) for c in tickers}
    reg = pd.DataFrame({"poids_actif_net": compo["poids_actif_net"],
                        "plafond": pd.Series({c: p for c, (p, _) in plafonds.items()})})
    reg["ecart"] = reg["poids_actif_net"] - reg["plafond"]
    cumul = reg.loc[reg["poids_actif_net"] > d.PLAFOND_EMETTEUR, "poids_actif_net"].sum()
    print("\nRatios par émetteur, Instruction n° 66/CREPMF/2021, en part de l'actif net :")
    proches = reg[reg["poids_actif_net"] > d.PLAFOND_EMETTEUR - 0.05].sort_values("ecart", ascending=False)
    for c, l in proches.iterrows():
        etat = "⚠️ au-delà du plafond" if l["ecart"] > 0 else f"marge {pct(-l['ecart'], 1)}"
        print(f"  {c:<9} {pct(l['poids_actif_net'], 1)} pour un plafond de {pct(l['plafond'], 0)} : {etat} "
              f"({plafonds[c][1]})")
    if proches.empty:
        print(f"  aucune ligne au-dessus de {pct(d.PLAFOND_EMETTEUR - 0.05, 0)} ; plus grosse : "
              f"{reg['poids_actif_net'].idxmax()} à {pct(reg['poids_actif_net'].max(), 1)}")
    print(f"  Lignes au-delà de 15 % : {pct(cumul, 1)} au total, plafond {pct(d.PLAFOND_CUMUL_DEROGATION, 0)} (art. 41.3)"
          + (" ⚠️" if cumul > d.PLAFOND_CUMUL_DEROGATION else ""))
    print("  Seules les actions sont vues ici : obligations et dépôts d'un même émetteur comptent aussi "
          "(15 % en titres, 40 % au total, art. 41.1 et 41.5). Un dépassement subi se régularise en "
          "priorité, avec un plan de remédiation (art. 45.2).")


if __name__ == "__main__":
    main()
