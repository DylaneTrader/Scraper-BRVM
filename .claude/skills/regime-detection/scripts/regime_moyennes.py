#!/usr/bin/env python3
"""Régime de marché par la méthode de l'app : moyennes 50 et 200 filtrées (six régimes).

    .venv/Scripts/python -W ignore regime_moyennes.py                 # tous les indices + participation
    .venv/Scripts/python -W ignore regime_moyennes.py BRVMC           # historique d'un indice
    .venv/Scripts/python -W ignore regime_moyennes.py SNTS --debut 2019-01-01

La règle de classement n'est PAS recopiée : `classer`, `REGIMES` et la méthode
active viennent de brvm-quant/scripts/regime.py, qui importe quant/regime.py de
l'app (page Overview) : une seule définition du régime.
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

import regime as REGLE  # noqa: E402

HORIZON = 20  # séances de rendement suivant, pour la lecture descriptive


def methode_active() -> dict:
    m = REGLE.METHODE_ACTIVE
    if m["methode"] != "moyennes_filtrees":
        raise RuntimeError(f"méthode active inattendue dans regime.py : {m}")
    return {"code": m["code"], **m["parametres"]}


def clotures(code: str, debut=None, fin=None) -> pd.Series:
    """Indice : une valeur par séance publiée. Titre : une clôture par séance d'échange."""
    try:
        ticker = d.tickers(code)[0]
    except KeyError:
        return d.indices(code, debut, fin)[code].dropna()
    return d.ohlcv(ticker, debut, fin, calendrier=False)["cloture"]


def classer_serie(cl: pd.Series) -> pd.DataFrame:
    """Le régime à chaque date (colonnes cloture, mm_moyen, mm_long, regime, camp)."""
    return REGLE.classer(cl)


def participation_du_jour() -> tuple[pd.Timestamp, float]:
    """Participation MM200 à la dernière séance, calculée comme la page Overview."""
    sys.path.insert(0, str(d.RACINE))
    from quant import fear_greed as FG  # chargement des cours de l'app (séances de BRVMC)
    cours, _, _ = FG.charger(d.DATA)
    p = REGLE.participation(cours).dropna()
    return p.index[-1], float(p.iloc[-1])


def tableau_indices() -> None:
    m = methode_active()
    codes = [c for c in d.codes_indices() if c != "CAPIBRVM"]  # CAPIBRVM : capitalisation, pas un indice
    print(f"{'indice':<9} {'points':>6} {'date':>10} {'dernier':>10} {'MM' + str(m['mm_moyen']):>10} "
          f"{'MM' + str(m['mm_long']):>10}  régime")
    for code in codes:
        cl = clotures(code)
        l = classer_serie(cl).iloc[-1]
        mms = " ".join(f"{l[c]:10.2f}" if pd.notna(l[c]) else f"{'-':>10}" for c in ("mm_moyen", "mm_long"))
        print(f"{code:<9} {len(cl):>6} {cl.index.max():%Y-%m-%d} {l['cloture']:10.2f} {mms}  "
              f"{REGLE.REGIMES[l['regime']]['libelle']}")
    jour, pct = participation_du_jour()
    print(f"\nParticipation MM{m['mm_long']} au {jour:%Y-%m-%d} : {pct:.0f} % des titres "
          f"({REGLE.zone_participation(pct).lower()} ; large ≥ {REGLE.PART_HAUT} %, faible ≤ {REGLE.PART_BAS} %)")
    print("Chaque indice a sa dernière date : un indice publié en retard garde le régime de la veille.")


def historique(code: str, debut, fin) -> None:
    cl = clotures(code, debut, fin)
    df = classer_serie(cl)
    connu = df[df["regime"] != "indetermine"].copy()
    if connu.empty:
        sys.exit(f"{code} : {len(cl)} points, moins que la MM{methode_active()['mm_long']} : régime indéterminé")
    lib = {k: v["libelle"] for k, v in REGLE.REGIMES.items()}
    l = df.iloc[-1]
    change = connu["regime"].ne(connu["regime"].shift())
    depuis = connu.index[change][-1]
    print(f"{code} : {len(cl)} points du {cl.index.min().date()} au {cl.index.max().date()} ; "
          f"régime connu depuis le {connu.index.min().date()}")
    print(f"Aujourd'hui : {lib[l['regime']]} ({REGLE.REGIMES[l['regime']]['forme']}), "
          f"depuis le {depuis.date()} ({(connu.index >= depuis).sum()} séances)")

    # rendement des HORIZON séances suivantes, exécuté à J+1 (brvm-quant, §3)
    connu["suivant"] = (cl.shift(-(HORIZON + 1)) / cl.shift(-1) - 1).reindex(connu.index)
    segments = change.cumsum()
    durees = connu.groupby(segments)["regime"].agg(["first", "size"])
    stats = connu.groupby("regime").agg(part=("regime", "size"), moyen=("suivant", "mean"),
                                        positif=("suivant", lambda s: (s.dropna() > 0).mean()))
    stats["part"] /= len(connu)
    stats["duree_mediane"] = durees.groupby("first")["size"].median()
    stats["episodes"] = durees.groupby("first").size()
    print(f"\n{'régime':<21} {'temps':>6} {'épisodes':>9} {'durée méd.':>10} "
          f"{'rdt ' + str(HORIZON) + ' séances':>16} {'positif':>8}")
    for c in [c for c in REGLE.ORDRE if c in stats.index]:
        s = stats.loc[c]
        print(f"{lib[c]:<21} {s['part']:6.0%} {int(s['episodes']):9d} {s['duree_mediane']:10.0f} "
              f"{s['moyen']:16.2%} {s['positif']:8.0%}")
    tous = connu["suivant"].dropna()
    ans = len(connu) / d.SEANCES_PAR_AN
    print(f"{'ensemble':<21} {'100%':>6} {int(change.sum()):9d} {'':>10} {tous.mean():16.2%} {(tous > 0).mean():8.0%}")
    print(f"\n{change.sum() / ans:.1f} changements de régime par an. Fenêtres de {HORIZON} séances qui se "
          f"chevauchent : l'effectif réel est ~{len(tous) // HORIZON} observations indépendantes. "
          "Lecture descriptive, pas une preuve.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("code", nargs="?", help="indice ou titre ; sans code : tous les indices publiés")
    p.add_argument("--debut", default=None)
    p.add_argument("--fin", default=None)
    a = p.parse_args()
    m = methode_active()
    print(f"Méthode active (brvm-quant/scripts/regime.py -> quant/regime.py) : {m['code']}, "
          f"MM{m['mm_moyen']}/MM{m['mm_long']}, bande {m['bande']:.0%}, confirmation {m['confirmation']} séances\n")
    if a.code is None:
        tableau_indices()
    else:
        historique(a.code, a.debut, a.fin)


if __name__ == "__main__":
    main()
