"""Confronte data/dividendes aux sources publiques : Sikafinance (une page) et, avec --brvm, le tableau
des paiements de brvm.org (une quarantaine de pages, 10 s entre deux d'après son robots.txt : 8 minutes).

Lecture par les fonctions du scraper de l'application (scraper/scraper_dividendes.py : colonnes repérées
par leur titre, doublons complétés, montants au nominal actuel), dans une session polie (robots.txt,
Crawl-delay). Le journal de conformité va dans le dossier temporaire : rien n'est écrit dans data/.

    .venv/Scripts/python -W ignore comparer_sources.py                          # Sikafinance seulement
    .venv/Scripts/python -W ignore comparer_sources.py --brvm --garder brvm.json # et brvm.org, lecture gardée
    .venv/Scripts/python -W ignore comparer_sources.py --relire brvm.json        # brvm.org déjà lu, sans réseau

Montants : Sikafinance donne le net d'un particulier au nominal actuel, arrondi au franc, et seulement
les quatre derniers exercices. brvm.org donne le montant de l'avis au nominal de l'époque ; depuis
l'exercice 2024, pour les titres ivoiriens, c'est le brut (IRVM : 12 % pour un particulier, 10 % pour
une personne morale).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controler_donnees as Q  # noqa: E402  (constats, affichage, accès aux données)

d, L, OT = Q.d, Q.L, Q.OT
sys.path.insert(0, str(d.RACINE / "scraper"))
import conformite  # noqa: E402

conformite.JOURNAL = Path(tempfile.gettempdir()) / "brvm_data_quality_conformite.json"
import scraper_dividendes as SD  # noqa: E402

IRVM = {"brut / net d'un particulier (IRVM 12 %)": 0.88, "brut / net d'une personne morale (IRVM 10 %)": 0.90}
USD = ("$", "dollar", "cent")


def _egal(a: float, b: float) -> bool:
    """Égalité à l'arrondi de Sikafinance près (au franc) ou à 0,5 %."""
    return abs(a - b) <= max(0.5, 0.005 * abs(b))


def classer(fichier: float, sika: float, ticker: str) -> str:
    """Nature d'un écart entre le montant du fichier et celui de Sikafinance."""
    if _egal(fichier, sika):
        return "égal"
    for nom, taux in IRVM.items():
        if _egal(fichier * taux, sika):
            return nom
    for op in OT.INTEGREES:
        if op.ticker == ticker and abs(fichier / sika / op.rapport - 1) < 0.01:
            return f"rapport d'une opération intégrée ({op.rapport:g}) : montant non converti"
    return "autre"


def _cle(df: pd.DataFrame) -> pd.Series:
    return df["Ticker"] + " " + df["Exercice"].astype(str).str.removesuffix(".0")


def sikafinance(fichier: pd.DataFrame) -> list[dict]:
    s, out = "sikafinance", []
    a_venir, historique = SD.collect_sika()
    sika = pd.DataFrame(SD.normalize_sika(a_venir, historique))
    sika = sika[sika["Montant_Net_FCFA"].notna()].assign(cle=_cle)
    sika = sika.drop_duplicates("cle", keep="first").set_index("cle")
    f = fichier.assign(cle=_cle).drop_duplicates("cle").set_index("cle")
    communs = sika.index.intersection(f.index[f["Montant_Net_FCFA"].notna()])
    natures = pd.Series({c: classer(float(f.at[c, "Montant_Net_FCFA"]), float(sika.at[c, "Montant_Net_FCFA"]),
                                    f.at[c, "Ticker"]) for c in communs}, dtype=object)
    out.append(_resume(s, natures, len(sika)))
    for c in natures.index[natures != "égal"]:
        niveau = "info" if natures[c] == "autre" and "brvm.org" not in str(f.at[c, "Sources"]) else "alerte"
        out.append(Q._c(s, niveau, f"montant différent de Sikafinance : {natures[c]}", c,
                        f"fichier {f.at[c, 'Montant_Net_FCFA']:g} ({f.at[c, 'Sources']}), Sikafinance "
                        f"{sika.at[c, 'Montant_Net_FCFA']:g}"))
    for c in sika.index.difference(f.index):
        out.append(Q._c(s, "alerte", "dividende de Sikafinance absent du fichier", c,
                        f"{sika.at[c, 'Montant_Net_FCFA']:g} FCFA : relancer le scraping"))
    deux = sika.index.intersection(f.index)
    for c in deux:
        a, b = f.at[c, "Date_Detachement"], pd.to_datetime(sika.at[c, "Date_Detachement"] or None, errors="coerce")
        if pd.notna(a) and pd.notna(b) and a != b:
            out.append(Q._c(s, "alerte", "date de détachement différente de Sikafinance", c,
                            f"fichier {Q._jour(a)}, Sikafinance {Q._jour(b)}"))
    return out


def _resume(section: str, natures: pd.Series, n: int) -> dict:
    compte = natures.value_counts()
    return Q._c(section, "info", "montants comparés", f"{len(natures)} sur {n} dividendes de la source",
                " ; ".join(f"{k} : {v}" for k, v in compte.items()))


def brvm_org(fichier: pd.DataFrame, brut: list[dict]) -> list[dict]:
    s, out = "brvm.org", []
    for r in brut:              # montants relus par le parseur du scraper : une lecture gardée peut être ancienne
        if "Montant_Net_Raw" in r:
            r["Montant_Net_FCFA"] = SD.montant_fcfa(r.get("Montant_Net_Raw"))
    out.append(Q._c(s, "info", "lignes lues sur brvm.org", f"{len(brut)} lignes"))
    for emetteur in sorted({r["Emetteur"] for r in brut if r.get("Emetteur") and not r.get("Ticker")}):
        out.append(Q._c(s, "alerte", "émetteur sans titre (scraper/brvm_emetteur_mapping.py à compléter)", emetteur))
    for r in brut:
        if r.get("Ticker") and r.get("Montant_Net_FCFA") is None and r.get("Montant_Net_Raw"):
            usd = any(m in r["Montant_Net_Raw"].lower() for m in USD)
            out.append(Q._c(s, "info" if usd else "alerte",
                            "montant en dollars (repris d'une ligne en FCFA en double, ou corrections_dividendes.csv)" if usd
                            else "montant illisible par le scraper (montant_fcfa)",
                            f"{r['Ticker']} {r['Exercice']}", f"« {r['Montant_Net_Raw']} », paiement {r['Date_Paiement'] or '?'}"))

    for r in brut:
        m = SD._EXERCICE_FROM_PDF.search(r.get("Avis_URL") or "")
        if r.get("Ticker") and m and r.get("Exercice") and m.group(1) != str(r["Exercice"]):
            dp = r.get("Date_Paiement") or ""
            repris = SD._is_iso(dp) and int(m.group(1)) == int(dp[:4]) - 1   # règle de normalize_brvm
            out.append(Q._c(s, "info" if repris else "alerte",
                            "exercice repris du nom de l'avis par le scraper" if repris
                            else "exercice du tableau différent de celui du nom de l'avis",
                            f"{r['Ticker']} {r['Exercice']}",
                            f"avis « exercice {m.group(1)} », paiement {dp or '?'}, {r['Montant_Net_Raw']}"
                            + ("" if repris else " : lire l'avis (le nom se trompe aussi)")))

    # exercices tels que le scraper les retient (nom de l'avis compris) : la fusion n'en garde qu'un paiement
    lignes = pd.DataFrame(SD.normalize_brvm(brut))
    for (t, e), g in lignes.groupby(["Ticker", "Exercice"]):
        paiements = pd.to_datetime(g["Date_Paiement"].replace("", None), errors="coerce").dropna().unique()
        if len(paiements) > 1 and (max(paiements) - min(paiements)).days > 60:
            out.append(Q._c(s, "alerte", "deux paiements éloignés pour un même exercice (exercice mal étiqueté ?)",
                            f"{t} {e}", ", ".join(Q._jour(p) for p in sorted(paiements))
                            + " : le fichier n'en garde qu'un"))

    fusionnees = SD.merge(SD.normalize_brvm(brut))
    SD.appliquer_corrections(fusionnees, SD.lire_corrections())   # écarts voulus : comme le scraper
    fusion = pd.DataFrame(fusionnees)
    fusion = fusion.assign(cle=_cle(fusion)).set_index("cle")
    f = fichier.assign(cle=_cle).drop_duplicates("cle").set_index("cle")
    for c in fusion.index.difference(f.index):
        out.append(Q._c(s, "alerte", "dividende de brvm.org absent du fichier", c, "relancer le scraping"))
    for c in fusion.index.intersection(f.index):
        a, b = fusion.loc[c], f.loc[c]
        jour = pd.to_datetime(a["Date_Detachement"] or None, errors="coerce")
        if pd.notna(jour) and pd.isna(b["Date_Detachement"]):
            out.append(Q._c(s, "alerte", "date de détachement sur brvm.org, absente du fichier", c,
                            f"{Q._jour(jour)} : relancer le scraping"))
        if SD._present(a["Montant_Net_FCFA"]) and pd.notna(b["Montant_Net_FCFA"]) \
                and not _egal(float(a["Montant_Net_FCFA"]), float(b["Montant_Net_FCFA"])) \
                and "sikafinance.com" not in str(b["Sources"]):
            out.append(Q._c(s, "alerte", "montant du fichier différent de brvm.org", c,
                            f"fichier {b['Montant_Net_FCFA']:g}, brvm.org {a['Montant_Net_FCFA']:g} : relancer le scraping"))
    sans = fusion[(fusion["Date_Detachement"] == "") & fusion["Montant_Net_FCFA"].notna()]
    out.append(Q._c(s, "info", "lignes de brvm.org sans date ex-dividende", f"{len(sans)} (titre, exercice)",
                    ", ".join(sorted(sans.index)[:12]) + (" ..." if len(sans) > 12 else "")))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--brvm", action="store_true", help="lire aussi brvm.org (8 minutes environ)")
    parser.add_argument("--garder", help="JSON où garder la lecture de brvm.org (hors de data/)")
    parser.add_argument("--relire", help="JSON d'une lecture de brvm.org gardée : pas de réseau pour brvm.org")
    parser.add_argument("--sans-sika", action="store_true", help="ne pas lire Sikafinance")
    parser.add_argument("--detail", action="store_true")
    args = parser.parse_args()
    logging.getLogger().setLevel(logging.ERROR)  # le scraper journalise chaque page ; les constats suffisent

    fichier = L.dividendes()
    lignes = [] if args.sans_sika else sikafinance(fichier)
    brut = None
    if args.relire:
        brut = json.loads(Path(args.relire).read_text(encoding="utf-8"))
    elif args.brvm:
        brut, ratees = SD.collect_brvm()
        if ratees:
            print(f"Attention : pages brvm.org non lues {ratees}, comparaison partielle.")
        if args.garder:
            garde = Path(args.garder).resolve()
            if d.DATA.resolve() in garde.parents:
                sys.exit("Refusé : la skill n'écrit jamais dans data/.")
            garde.write_text(json.dumps(brut, ensure_ascii=False, default=str, indent=1), encoding="utf-8")
    if brut is not None:
        lignes += brvm_org(fichier, brut)
    df = pd.DataFrame(lignes, columns=["section", "niveau", "controle", "objet", "detail"])
    df["_rang"] = df["niveau"].map(Q.NIVEAUX.index)
    Q.afficher(df.sort_values(["section", "_rang"], kind="stable").drop(columns="_rang"), args.detail)


if __name__ == "__main__":
    main()
