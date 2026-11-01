"""Contrôle de qualité des cotations BRVM, avant tout calcul.

Par titre : séances attendues, jours sans échange, bougies incohérentes, volumes
nuls, bougies plates, cours figés, variations au-delà de la limite de séance
(avec le détachement de dividende retenu le plus proche, et à part un
détachement dont le montant n'est pas retenu), anomalies de
`donnees.anomalies()`. Lecture seule, par le module `donnees` de brvm-quant.

    .venv/Scripts/python -W ignore controler_cotations.py SNTS SGBC ORAC ETIT --debut 2023-01-01
    .venv/Scripts/python -W ignore controler_cotations.py --debut 2023-01-01      # tous les titres
    .venv/Scripts/python -W ignore controler_cotations.py ETIT --detail           # la liste des séances en cause
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

FENETRE_DETACHEMENT = 5  # séances de part et d'autre d'une variation pour chercher un détachement
# Le cours est arrondi au pas de cotation : +7,51 % est une hausse plafonnée, pas un dépassement.
SEUIL_HORS_LIMITE = d.LIMITE_VARIATION + 0.005


def detachements(ticker: str) -> tuple[pd.DatetimeIndex, pd.DatetimeIndex]:
    """Dates de détachement d'un titre : dividendes retenus (montant cohérent avec les cours, règle de
    l'application), puis les autres (montant écarté, inconnu ou invérifiable)."""
    dv = d.dividendes([ticker]).dropna(subset=["date_detachement"])
    return tuple(pd.DatetimeIndex(dv.loc[garde, "date_detachement"]).sort_values()
                 for garde in (dv["retenu"], ~dv["retenu"]))


def _proche(jours: pd.DatetimeIndex, jour: pd.Timestamp, dates_div: pd.DatetimeIndex):
    """Premier détachement à ±FENETRE_DETACHEMENT séances de `jour`, ou None."""
    i = jours.searchsorted(jour)
    fenetre = jours[max(i - FENETRE_DETACHEMENT, 0): i + FENETRE_DETACHEMENT + 1]
    dans = dates_div[(dates_div >= fenetre.min()) & (dates_div <= fenetre.max())] if len(fenetre) else []
    return dans[0].date() if len(dans) else None


def controler(ticker: str, debut=None, fin=None) -> tuple[dict, pd.DataFrame]:
    """Compteurs de qualité d'un titre, et le détail des variations hors limite."""
    brut = d.ohlcv(ticker, debut, fin, calendrier=False)  # lignes présentes seulement
    if brut.empty:
        return {"titre": ticker.split(".")[0], "seances": 0}, pd.DataFrame()
    calendrier = d.seances()
    jours = calendrier[(calendrier >= brut.index.min()) & (calendrier <= brut.index.max())]
    o, h, b, c = (brut[k] for k in ("ouverture", "plus_haut", "plus_bas", "cloture"))

    incoherentes = (h < b) | (c > h) | (c < b) | (o > h) | (o < b)
    plates = (o == h) & (h == b) & (b == c)
    # Même règle que quant/data_loader.py de BRVM app : figé au-delà de 3 clôtures égales.
    figees = d._serie_figee(c, d.COURS_FIGE_SEANCES)
    variation = c.pct_change()
    hors_limite = variation[variation.abs() > SEUIL_HORS_LIMITE]

    detail = pd.DataFrame({"variation": hors_limite})
    # Seul un dividende retenu explique une variation ; un détachement non retenu (BOA, SIBC, SLBC de 2020
    # à 2024 : montant de 17 à 30 % du cours, baisse de 8 à 11 %) reste signalé à part.
    retenus, autres = detachements(ticker)
    detail["detachement_proche"] = [_proche(jours, jour, retenus) for jour in detail.index]
    detail["detachement_non_retenu"] = [_proche(jours, jour, autres) for jour in detail.index]

    anom = d.anomalies([ticker], debut, fin)
    compteurs = {
        "titre": ticker.split(".")[0],
        "seances": len(jours),
        "presence": round(len(brut) / max(len(jours), 1), 3),
        "sans_echange": len(jours.difference(brut.index)),
        "volume_nul": int((brut["volume_titres"] <= 0).sum()),
        "plates": round(float(plates.mean()), 3),
        "figees": round(float(figees.mean()), 3),
        "incoherentes": int(incoherentes.sum()),
        "hors_limite": len(detail),
        "dont_detachement": int(detail["detachement_proche"].notna().sum()),
        "allers_retours": int((anom["type"] == "aller-retour").sum()),
        "ruptures": int((anom["type"] == "rupture").sum()),
        "hors_calendrier": len(brut.index.difference(calendrier)),
        "derniere": brut.index.max().date(),
    }
    return compteurs, detail


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("titres", nargs="*", help="SNTS, SGBC… (tous les titres si vide)")
    parser.add_argument("--debut")
    parser.add_argument("--fin")
    parser.add_argument("--detail", action="store_true", help="liste des variations hors limite et des anomalies")
    args = parser.parse_args()

    lignes, details, sans_cotation = [], {}, []
    for ticker in d.tickers(args.titres or None):
        compteurs, detail = controler(ticker, args.debut, args.fin)
        if compteurs["seances"] == 0:
            sans_cotation.append(compteurs["titre"])
            continue
        lignes.append(compteurs)
        details[ticker] = detail
    if not lignes:
        print("Aucune cotation sur la période.")
        return
    table = pd.DataFrame(lignes).set_index("titre")
    with pd.option_context("display.width", 200, "display.max_rows", 100):
        print(table.drop(columns="derniere").to_string())
    if sans_cotation:
        print(f"Sans aucune cotation sur la période : {', '.join(sans_cotation)}")

    derniere = max(table["derniere"])
    print(f"\nDernière séance lue : {derniere}"
         )
    print(f"Hors limite : variation au-delà de {SEUIL_HORS_LIMITE:.1%} (limite {d.LIMITE_VARIATION:.1%} et arrondi) ; "
          f"détachement d'un dividende retenu cherché à ±{FENETRE_DETACHEMENT} séances")

    if args.detail:
        for ticker, detail in details.items():
            anom = d.anomalies([ticker], args.debut, args.fin)
            if detail.empty and anom.empty:
                continue
            print(f"\n== {ticker}")
            if not detail.empty:
                print(detail.assign(variation=detail["variation"].map("{:+.2%}".format)).to_string())
            if not anom.empty:
                print(anom.to_string(index=False))


if __name__ == "__main__":
    main()
