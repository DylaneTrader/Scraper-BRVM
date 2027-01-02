"""Catalogue des données : écrit data/CATALOGUE.md (dossiers, fichiers, colonnes, période couverte).

Lancé par le workflow controle-qualite.yml après le contrôle, et à la main :

    python qualite/catalogue_donnees.py [--data DOSSIER]

Le catalogue est recalculé à partir des fichiers : il ne peut pas être en retard sur les données.
Les descriptions des dossiers viennent de ``DESCRIPTIONS`` ci-dessous ; un dossier nouveau apparaît
avec « à décrire ».
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

RACINE = Path(__file__).resolve().parent.parent

DESCRIPTIONS = {
    "actions": "Historique quotidien OHLCV d'une action par fichier (`<CODE>_<pays>_historique.csv`).",
    "indices": "Historique quotidien des indices (`<INDICE>_historique.csv`) et leur fiche (`<INDICE>_info.json`).",
    "composition": "Pondérations quotidiennes des titres dans la capitalisation (`ponderations.csv`) "
                   "et contrôle du total contre l'indice de capitalisation (`verification.csv`).",
    "dividendes": "Dividendes passés et à venir, bruts et nets, au nominal actuel.",
    "avis_dividendes": "Avis de paiement de dividendes publiés par la bourse (PDF d'origine, un dossier par titre).",
    "fondamentaux": "Données fondamentales sur cinq ans, un JSON par société.",
    "societes": "Fiche de chaque société (capitalisation, flottant, secteur, nombre de titres), un JSON par société.",
    "news": "Actualités financières (une ligne par article).",
    "rapports_societes": "Catalogue des rapports publiés par les sociétés cotées et chiffres extraits de leurs tableaux.",
    "signals": "Signaux de marché générés (Prophet, Black-Litterman) et leur historique.",
    "algo": "Paramètres et sorties des algorithmes.",
    "qualite": "Rapport du contrôle qualité (`rapport.md`) et liste des défauts récents (`anomalies.csv`).",
}
FORMAT = ("CSV : séparateur « ; », décimale « , », UTF-8 avec BOM, dates AAAA-MM-JJ, sauf les fichiers "
          "de `composition/` et `qualite/` (séparateur « , », point décimal).")


def lire_entete(chemin: Path) -> tuple[list[str], str, int]:
    texte = chemin.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    if not texte:
        return [], ";", 0
    sep = ";" if texte[0].count(";") >= texte[0].count(",") else ","
    return [c.strip() for c in texte[0].split(sep)], sep, len(texte) - 1


def periode(chemin: Path, sep: str, colonnes: list[str]) -> str:
    col = next((c for c in colonnes if c.lower() in ("date", "date_publication", "date_detachement")), None)
    if col is None:
        return ""
    try:
        d = pd.to_datetime(pd.read_csv(chemin, sep=sep, usecols=[col], encoding="utf-8-sig")[col],
                           errors="coerce", format="mixed").dropna()
    except Exception:  # noqa: BLE001
        return ""
    return f"{d.min():%Y-%m-%d} au {d.max():%Y-%m-%d}" if len(d) else ""


def taille(octets: int) -> str:
    return f"{octets / 1e6:.1f} Mo" if octets >= 1e5 else f"{octets / 1e3:.0f} Ko"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=RACINE / "data")
    args = ap.parse_args(argv)
    data: Path = args.data

    lignes = ["# Catalogue des données", "",
              "Généré par `qualite/catalogue_donnees.py` à partir des fichiers : ne pas modifier à la main.", "",
              f"Format : {FORMAT}", "",
              "| Dossier | Contenu | Fichiers | Taille | Colonnes (fichier type) | Période |", "|---|---|---|---|---|---|"]
    for dossier in sorted(p for p in data.iterdir() if p.is_dir() and not p.name.startswith(".")):
        fichiers = [f for f in dossier.rglob("*") if f.is_file()]
        csvs = sorted(f for f in fichiers if f.suffix == ".csv")
        cols, per = "", ""
        if csvs:
            type_ = max(csvs, key=lambda f: f.stat().st_size) if dossier.name not in ("actions", "indices") else csvs[0]
            c, sep, _ = lire_entete(type_)
            cols = f"`{type_.name}` : " + ", ".join(c[:12]) + (" …" if len(c) > 12 else "")
            per = periode(type_, sep, c)
        exts = sorted({f.suffix or "(sans)" for f in fichiers})
        lignes.append(f"| `{dossier.name}/` | {DESCRIPTIONS.get(dossier.name, 'à décrire')} "
                      f"| {len(fichiers)} ({', '.join(exts)}) | {taille(sum(f.stat().st_size for f in fichiers))} "
                      f"| {cols} | {per} |")
    racine = sorted(p for p in data.iterdir() if p.is_file() and p.name != "CATALOGUE.md")
    if racine:
        lignes += ["", "Fichiers à la racine de `data/` : " +
                   ", ".join(f"`{p.name}` ({taille(p.stat().st_size)})" for p in racine) + "."]
    (data / "CATALOGUE.md").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    print("\n".join(lignes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
