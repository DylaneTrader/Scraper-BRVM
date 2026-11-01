"""Aucun tiret cadratin dans les textes du dépôt : ni dans ses fichiers (code, documents, workflows),
ni dans les textes venus d'ailleurs qu'il publie."""

import subprocess
from pathlib import Path

import pandas as pd

import lecture_donnees as L
from typographie import CADRATIN, sans_cadratin

RACINE = Path(__file__).resolve().parents[1]
# Interfaces et rapports hérités (simulateur Next.js, tableau de bord HTML, cahier Power BI) : hors
# du périmètre « données » du dépôt, pas encore relus.
EXCLUS = ("simulateur-bourse/", "dashboard/", "docs/POWERBI_SPEC.md")
BINAIRES = {".abf", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".xlsx", ".pptx", ".docx", ".joblib", ".pkl"}


def test_aucun_cadratin_dans_le_depot():
    """Le caractère s'écrit « \\u2014 » dans le code qui doit le reconnaître ; jamais tel quel. Les
    données collectées (data/) sont nettoyées à la lecture (voir les tests suivants)."""
    fichiers = subprocess.run(["git", "ls-files", "-z"], cwd=RACINE, capture_output=True, text=True,
                              check=True).stdout.split("\0")
    fautifs = []
    for nom in fichiers:
        if not nom or nom.startswith(("data/", *EXCLUS)) or Path(nom).suffix.lower() in BINAIRES:
            continue
        try:
            texte = (RACINE / nom).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        fautifs += [f"{nom}:{i}" for i, ligne in enumerate(texte.splitlines(), 1) if CADRATIN in ligne]
    assert not fautifs, ("Tiret cadratin interdit (virgule, parenthèses ou deux-points à la place) :\n"
                         + "\n".join(fautifs[:50]))


def test_sans_cadratin():
    assert sans_cadratin(f"Hausse {CADRATIN} modérée") == "Hausse, modérée"
    assert sans_cadratin(CADRATIN) == "n.d."
    assert sans_cadratin(None) is None and sans_cadratin("sans") == "sans"


def test_presse_et_noms_nettoyes(tmp_path, monkeypatch):
    (tmp_path / "news").mkdir()
    pd.DataFrame([{"date_publication": "2026-10-26T09:00:00+00:00", "titre": f"BRVM {CADRATIN} séance record",
                   "contenu": f"Le marché {CADRATIN} en hausse.", "url": "https://x"}]).to_csv(
        tmp_path / "news" / "actualites_brvm.csv", sep=";", index=False, encoding="utf-8-sig")
    monkeypatch.setattr(L, "DATA", tmp_path)
    a = L.actualites()
    assert a.loc[0, "titre"] == "BRVM, séance record" and CADRATIN not in a.loc[0, "resume"]
    monkeypatch.setattr(L, "fiche", lambda t: {"Nom": f"SONATEL {CADRATIN} SA"})
    assert L.nom("SNTS.sn") == "SONATEL, SA"
