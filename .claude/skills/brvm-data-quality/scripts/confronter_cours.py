"""Confronte les cours de data/actions aux cours officiels d'une séance (bulletin officiel de la cote de
la BRVM, ou toute source datée).

Le fichier d'un titre garde les cours tels que Sikafinance les donne : ajustés des opérations anciennes
(table INTEGREES de operations_titres.py), bruts pour une division récente (table OPERATIONS, appliquée
au chargement). Pour chaque titre : cours officiel / cours du fichier = produit des opérations
INTEGREES postérieures à la séance. Un écart signale une opération manquante ou fausse dans la table,
ou un cours faux. C'est la méthode de test_operations_integrees_contre_les_bulletins_de_la_cote.

    .venv/Scripts/python -W ignore confronter_cours.py 2017-06-01 BOAC=173000 BOAN=89500 SGBC=150000
    .venv/Scripts/python -W ignore confronter_cours.py 2017-06-01 --fichier cours.csv      # titre;cours
    python confronter_cours.py --pdf boc_20170601.pdf BOA SGBCI                           # lignes du PDF

Lire un bulletin : --pdf (chemin ou URL brvm.org, téléchargée par la session polie) imprime les
lignes qui contiennent les motifs donnés ; pypdf est requis (installé dans le Python du système, pas
dans le .venv).
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import controler_donnees as Q  # noqa: E402

d, OT = Q.d, Q.OT
TOLERANCE = 0.005  # cours ajustés arrondis par Sikafinance


def confronter(jour, officiels: dict[str, float]) -> pd.DataFrame:
    """Une ligne par titre : cours officiel, cours du fichier à la même date (ou la dernière clôture
    avant, un titre non échangé gardant son cours de référence), rapports observé et attendu."""
    jour = pd.Timestamp(jour)
    lignes = []
    for code, officiel in officiels.items():
        t = d.tickers([code])[0]
        cl = Q._cloture(t)
        avant = cl[cl.index <= jour]
        if avant.empty:
            lignes.append({"titre": t, "verdict": f"pas de cours au {jour.date()} dans le fichier"})
            continue
        observe = officiel / avant.iloc[-1]
        attendu = OT.rapport_integre(t, jour)
        ecart = observe / attendu
        ops = [f"{op.rapport:g} le {op.date.date()}" for op in OT.INTEGREES if op.ticker == t and jour < op.date]
        if abs(ecart - 1) <= TOLERANCE:
            verdict = "conforme"
        else:
            k = Q._division_probable(ecart, 1.0)
            verdict = (f"écart : facteur {k:g} manquant dans INTEGREES ?" if k and k > 1 else
                       f"écart : facteur {1 / k:g} en trop dans INTEGREES ?" if k else "écart : cours ou table à vérifier")
        lignes.append({"titre": t, "date_fichier": avant.index[-1].date(), "officiel": officiel,
                       "fichier": avant.iloc[-1], "rapport_observe": round(observe, 4), "rapport_attendu": round(attendu, 4),
                       "operations_apres": ", ".join(ops) or "aucune", "verdict": verdict})
    return pd.DataFrame(lignes)


def lignes_pdf(source: str, motifs: list[str]) -> None:
    try:
        from pypdf import PdfReader
    except ImportError:
        sys.exit("pypdf absent : lancer ce mode avec le Python du système (py -3.11), ou pip install pypdf.")
    chemin = Path(source)
    if source.startswith("http"):
        sys.path.insert(0, str(d.RACINE / "scraper"))
        import conformite
        conformite.JOURNAL = Path(tempfile.gettempdir()) / "brvm_data_quality_conformite.json"
        from brvm_common import create_session  # session polie : robots.txt, Crawl-delay de 10 s
        reponse = create_session(verify=False).get(source, timeout=60)
        reponse.raise_for_status()
        chemin = Path(tempfile.gettempdir()) / source.rsplit("/", 1)[-1]
        chemin.write_bytes(reponse.content)
        print(f"Téléchargé : {chemin}")
    for n, page in enumerate(PdfReader(chemin).pages, 1):
        for ligne in (page.extract_text() or "").splitlines():
            if not motifs or any(m.lower() in ligne.lower() for m in motifs):
                print(f"p{n}  {ligne}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("jour", nargs="?", help="séance du bulletin (AAAA-MM-JJ)")
    parser.add_argument("cours", nargs="*", help="TITRE=cours officiel (BOAC=173000)")
    parser.add_argument("--fichier", help="CSV titre;cours")
    parser.add_argument("--pdf", help="bulletin à lire (chemin ou URL) ; les arguments suivants sont des motifs")
    args = parser.parse_args()

    if args.pdf:
        lignes_pdf(args.pdf, [a for a in [args.jour, *args.cours] if a])
        return
    if not args.jour:
        parser.error("donner la séance et des cours, ou --pdf")
    officiels = {}
    if args.fichier:
        f = pd.read_csv(args.fichier, sep=";", decimal=",", header=None, names=["titre", "cours"])
        officiels |= dict(zip(f["titre"], f["cours"].astype(float)))
    for paire in args.cours:
        code, _, valeur = paire.partition("=")
        officiels[code] = float(valeur.replace(" ", "").replace(",", "."))
    table = confronter(args.jour, officiels)
    with pd.option_context("display.width", 220, "display.max_columns", 20):
        print(table.to_string(index=False))
    n = int((table["verdict"] == "conforme").sum())
    print(f"\n{n} conformes sur {len(table)} ; tolérance {TOLERANCE:.1%} (arrondis de Sikafinance)")


if __name__ == "__main__":
    main()
