#!/usr/bin/env python3
"""Taille d'une ligne d'actions BRVM dans un portefeuille : chaque borne, et la plus petite.

Bornes calculées, en part de l'actif net :
  perte      perte acceptée / perte au pire cas d'un stop qui glisse (limite ±7,5 %, sortie à J+1)
  volatilité contribution maximale de la ligne à la volatilité annuelle du portefeuille
  liquidité  ce que le marché absorbe en N séances à un taux de participation donné
  Kelly      borne théorique, seulement si on donne un taux de réussite et un gain relatif
  émetteur   plafond de l'article 41 de l'Instruction n° 66/CREPMF/2021 : 15 % des
             actifs, 20 % pour un titre de plus de 10 % de l'indice (d.plafond_emetteur)

    .venv/Scripts/python -W ignore taille_ligne.py SNTS --portefeuille Dynamite
    .venv/Scripts/python -W ignore taille_ligne.py ETIT --actif-net 5e9 --kelly 0.55,1.8
    .venv/Scripts/python -W ignore taille_ligne.py --univers --actif-net 5e9
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402


def fcfa(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def pct(x, dec=2) -> str:
    return "n.d." if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.{dec}f} %".replace(".", ",")


def debut_un_an() -> pd.Timestamp:
    return d.seances().max() - pd.DateOffset(years=1)


def valeur_portefeuille(nom: str) -> tuple[float, str]:
    """Valeur du portefeuille simulé à la dernière séance (titres + liquidités)."""
    v = d.valeur_portefeuille(nom)
    return float(v.iloc[-1]), str(v.index[-1].date())


def capital(ticker: str) -> tuple[float, float]:
    """Nombre d'actions et flottant (fraction), fiche data/societes."""
    x = d.actions().loc[ticker]
    return float(x["nombre_actions"]), float(x["flottant_pct"]) / 100


def perte_pire_cas(stop: float) -> float:
    """Perte d'une ligne dont le stop est jugé sur la clôture de J et exécuté en J+1.

    Le cours peut clôturer J jusqu'à 7,5 % sous le seuil, puis perdre encore
    7,5 % en J+1 : la perte réelle vaut 1 - (1 - stop)(1 - 7,5 %)², frais
    d'aller et retour en plus. Elle grandit encore si la sortie prend
    plusieurs séances.
    """
    return 1 - (1 - stop) * (1 - d.LIMITE_VARIATION) ** 2 + 2 * d.FRAIS_ALLER


def taille(a) -> None:
    ticker = d.tickers(a.titre)[0]
    debut = a.debut or debut_un_an()
    if a.portefeuille:
        actif_net, date_an = valeur_portefeuille(a.portefeuille)
        source_an = f"valeur du portefeuille simulé « {a.portefeuille} » au {date_an}"
    elif a.actif_net:
        actif_net, source_an = a.actif_net, "actif net saisi"
    else:
        raise SystemExit("donner --portefeuille ou --actif-net")

    px = d.cours(ticker, debut)[ticker].dropna()
    prix, date_prix = float(px.iloc[-1]), px.index[-1].date()
    liq = d.liquidite(ticker, debut).loc[ticker]
    vol_med = float(liq["volume_median_fcfa"])
    r = d.rendements(ticker, debut)[ticker].dropna().to_numpy()
    vol = d.mesures.volatilite_annualisee(r)
    perte = perte_pire_cas(a.stop)
    par_seance = a.participation * vol_med

    bornes = [
        ("perte", a.risque / perte,
         f"{pct(a.risque)} de l'actif net / perte au pire cas {pct(perte, 1)} (stop {pct(a.stop, 0)})"),
        ("volatilité", a.vol_ligne / (vol / 100) if vol else None,
         f"{pct(a.vol_ligne)} de volatilité apportée / volatilité du titre {vol:.1f} %".replace(".", ",", 1).replace(".", ",")),
        ("liquidité", par_seance * a.seances / actif_net,
         f"{pct(a.participation, 0)} de {fcfa(vol_med)} FCFA par séance, {a.seances} séances"),
    ]
    if a.kelly:
        p, b = (float(x) for x in a.kelly.split(","))
        f = p - (1 - p) / b
        bornes.append(("Kelly", max(f, 0.0) * a.fraction_kelly / perte,
                       f"f* = {f:.3f} ; {a.fraction_kelly:g} × f* / perte au pire cas ; borne théorique".replace(".", ",")))
    plafond, motif = (a.plafond_emetteur, "plafond saisi") if a.plafond_emetteur else d.plafond_emetteur(ticker)
    bornes.append(("émetteur", plafond, f"{pct(plafond, 0)} des actifs, {motif}"))

    print(f"{ticker} : cours {fcfa(prix)} FCFA au {date_prix} ; {source_an} : {fcfa(actif_net)} FCFA")
    print(f"Sur un an depuis {pd.Timestamp(debut).date()} : volume médian {fcfa(vol_med)} FCFA par séance, "
          f"part illiquide {pct(float(liq['part_illiquide']), 1)}, volatilité {str(vol).replace('.', ',')} % "
          f"({len(r)} rendements)")
    print()
    lignes = []
    for nom, poids, detail in bornes:
        if poids is None:
            continue
        montant = poids * actif_net
        lignes.append({"borne": nom, "poids": pct(poids), "montant_fcfa": fcfa(montant),
                       "titres": fcfa(math.floor(montant / prix)),
                       "seances": math.ceil(montant / par_seance) if par_seance else None,
                       "détail": detail, "_p": poids})
    t = pd.DataFrame(lignes)
    lie = t.loc[t["_p"].idxmin()]
    print(t.drop(columns="_p").to_string(index=False))
    print(f"\nBorne qui lie : {lie['borne']}, soit {lie['poids']} de l'actif net, {lie['montant_fcfa']} FCFA, "
          f"{lie['titres']} titres, {lie['seances']} séances pour entrer ou sortir.")
    nb_actions, flottant = capital(ticker)
    titres = math.floor(lie["_p"] * actif_net / prix)
    print(f"Emprise : {pct(titres / nb_actions, 3)} du capital, {pct(titres / (nb_actions * flottant), 3)} "
          f"du flottant ({flottant:.2%} du capital)".replace(".", ","))
    print("Emprise (art. 44.1, pour un FCP) : les FCP d'une même société de gestion, ensemble, ne peuvent détenir d'actions "
          "donnant une influence notable sur l'émetteur ; l'instruction ne chiffre pas ce seuil. "
          "Additionner les lignes de tous les portefeuilles avant de conclure.")


def univers(a) -> None:
    debut = a.debut or debut_un_an()
    codes = d.univers(debut)
    liq = d.liquidite(codes, debut)
    px = d.cours(codes, debut).iloc[-1]
    t = pd.DataFrame({
        "cours": px.reindex(liq.index),
        "volume_median_fcfa": liq["volume_median_fcfa"],
        "part_illiquide_%": liq["part_illiquide"] * 100,
        f"max_{a.seances}_seances_fcfa": a.participation * liq["volume_median_fcfa"] * a.seances,
    })
    if a.actif_net:
        t["part_actif_net_%"] = t[f"max_{a.seances}_seances_fcfa"] / a.actif_net * 100
    t = t.sort_values("volume_median_fcfa", ascending=False)
    print(f"{len(codes)} titres retenus par d.univers() depuis le {pd.Timestamp(debut).date()} ; "
          f"participation {a.participation:.0%} du volume médian, {a.seances} séances")
    print(t.to_string(float_format=lambda x: f"{x:,.1f}".replace(",", " ").replace(".", ",")))


def main() -> None:
    p = argparse.ArgumentParser(description="Taille d'une ligne d'actions BRVM dans un portefeuille.")
    p.add_argument("titre", nargs="?", help="SNTS ou SNTS.sn")
    p.add_argument("--univers", action="store_true", help="capacité de chaque titre de l'univers")
    p.add_argument("--portefeuille", help="nom dans data/portefeuilles.json : sa valeur sert d'actif net")
    p.add_argument("--actif-net", type=float, help="en FCFA, si pas de --portefeuille")
    p.add_argument("--risque", type=float, default=0.005, help="perte acceptée sur la ligne, part de l'actif net")
    p.add_argument("--stop", type=float, default=0.15, help="baisse depuis l'entrée qui décide la sortie")
    p.add_argument("--vol-ligne", type=float, default=0.01, help="volatilité annuelle que la ligne peut apporter")
    p.add_argument("--participation", type=float, default=0.20, help="part du volume médian d'une séance")
    p.add_argument("--seances", type=int, default=10, help="séances acceptées pour entrer ou sortir")
    p.add_argument("--kelly", help="taux de réussite,gain moyen/perte moyenne ; par exemple 0.55,1.8")
    p.add_argument("--fraction-kelly", type=float, default=0.25)
    p.add_argument("--plafond-emetteur", type=float, help="remplace le plafond de l'article 41, en part des actifs")
    p.add_argument("--debut", help="défaut : un an avant la dernière séance")
    a = p.parse_args()
    if a.univers:
        univers(a)
    elif a.titre:
        taille(a)
    else:
        p.error("donner un titre ou --univers")


if __name__ == "__main__":
    main()
