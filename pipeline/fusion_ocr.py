"""Reporte les lectures OCR d'un passage sur l'état le plus récent du dépôt.

Le passage OCR dure plus d'une heure ; pendant ce temps d'autres commits peuvent modifier
data/rapports_societes (scraping quotidien, relectures). Plutôt que de fusionner des CSV, on part
de la version distante et on y reporte seulement ce que le passage a produit : le texte OCR des
documents lus depuis le début du passage et leurs lignes de documents.csv. chiffres.csv est ensuite recalculé par
``extraction_rapports.py relire`` (sans réseau).

Utilisation : python pipeline/fusion_ocr.py <dossier sauvegardé> [AAAA-MM-JJ du début du passage]
  le dossier contient documents.csv et textes/ copiés avant la remise à niveau.
"""
from __future__ import annotations

import shutil
import sys
from datetime import date
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "scraper"))
import extraction_rapports as E  # noqa: E402


def fusionner(sauvegarde: Path, jour: str) -> int:
    lus = {d["url"]: d for d in E.lire_csv(sauvegarde / "documents.csv")
           if d.get("nature", "").endswith("_ocr") and d.get("traite_le", "") >= jour}
    docs = E.lire_csv(E.DOCUMENTS)
    for i, d in enumerate(docs):
        if d["url"] in lus:
            ancien = E.chemin_texte(d).relative_to(E.TEXTES)
            source = sauvegarde / "textes" / ancien
            if source.exists():
                E.chemin_texte(d).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, E.chemin_texte(d))
                docs[i] = {**d, **{k: lus[d["url"]].get(k, "") for k in E.COLS_DOCUMENTS}}
    E.ecrire_csv(E.DOCUMENTS, docs, E.COLS_DOCUMENTS)
    return sum(1 for d in docs if d["url"] in lus)


if __name__ == "__main__":
    n = fusionner(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else date.today().isoformat())
    print(f"{n} documents lus par OCR reportés")
