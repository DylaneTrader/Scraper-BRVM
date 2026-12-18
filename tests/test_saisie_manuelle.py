"""Saisie manuelle des états financiers (scraper/saisie_manuelle.py) : classeur, contrôles, priorité."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))
import saisie_manuelle as S  # noqa: E402

DOCS = [
    {"ticker": "BOAB.bj", "societe": "BANK OF AFRICA BENIN", "categorie": "banque", "exercice_rapport": "2025",
     "exercices_a_saisir": "2025 2024", "type": "etats_financiers", "date_publication": "2026-04-15",
     "url": "https://www.brvm.org/x_boa_bn.pdf", "fichier": "BOAB_bj/2025_etats_financiers.pdf", "remarque": ""},
    {"ticker": "NTLC.ci", "societe": "NESTLE CI", "categorie": "entreprise", "exercice_rapport": "2025",
     "exercices_a_saisir": "2025", "type": "etats_financiers", "date_publication": "2026-04-30",
     "url": "https://www.brvm.org/x_nestle.pdf", "fichier": "NTLC_ci/2025_etats_financiers.pdf", "remarque": ""},
]
SIKA = {"BOAB.bj": {"rn": {2025: 20000.0}}, "NTLC.ci": {"ca": {2025: 300000.0}}}


def _remplir(chemin, valeurs):
    from openpyxl import load_workbook
    wb = load_workbook(chemin)
    s = wb["Saisie"]
    entete = [c.value for c in s[1]]
    for (ligne, lib), v in valeurs.items():
        s.cell(row=ligne, column=entete.index(lib) + 1, value=v)
    wb.save(chemin)


@pytest.fixture
def classeur(tmp_path):
    return S.classeur(tmp_path / "saisie.xlsx", DOCS)


def test_classeur_a_remplir(classeur):
    from openpyxl import load_workbook
    wb = load_workbook(classeur)
    assert wb.sheetnames[:2] == ["Consignes", "Saisie"]
    s = wb["Saisie"]
    lignes = [[c.value for c in r][:7] for r in s.iter_rows(min_row=2)]
    assert [(l[0], l[3]) for l in lignes] == [("BOAB.bj", 2025), ("BOAB.bj", 2024), ("NTLC.ci", 2025)]
    assert s["A2"].font.name == "Times New Roman" and lignes[0][5] == "millions de FCFA"
    entete = [c.value for c in s[1]]
    # case grisée : le chiffre d'affaires ne concerne pas une banque
    assert s.cell(row=2, column=entete.index("Chiffre d'affaires") + 1).fill.fgColor.rgb.endswith("D9D9D9")
    assert len(s.data_validations.dataValidation) == 3
    assert S.classeur(classeur, []) == classeur          # jamais écrasé sans le demander


def test_saisie_retenue_controlee_et_prioritaire(classeur, tmp_path):
    _remplir(classeur, {
        (2, "Résultat net"): 20_100_000_000, (2, "Unité des montants"): "FCFA",          # 20 100 MFCFA : 0,5 % de Sika
        (2, "Total du bilan"): 964_662_725_647, (2, "Créances sur la clientèle (crédits)"): 408_395_955_500,
        (2, "Dettes à l'égard de la clientèle (dépôts)"): 734_344_110_214, (2, "Page(s)"): "2",
        (3, "Total du bilan"): 940_187, (3, "Unité des montants"): "millions de FCFA",
        (4, "Chiffre d'affaires"): 250_000,                                               # écart de 17 % avec Sika
        (4, "Capitaux propres"): 900_000, (4, "Total du bilan"): 500_000,                 # supérieur au total
    })
    lecture_auto = {"ticker": "BOAB.bj", "exercice": 2025, "periode": "A", "indicateur": "total_bilan",
                    "valeur": "", "controle": "ocr_non_confirme", "type": "etats_financiers",
                    "url": "https://www.brvm.org/x_boa_bn.pdf"}
    autre = {**lecture_auto, "indicateur": "resultat_net", "valeur": 19000.0, "controle": "ecart"}
    controle = tmp_path / "controle.csv"
    out = S.integrer([lecture_auto, autre], classeur, controle, reference_sika=lambda t: SIKA.get(t, {}))
    v = {(c["ticker"], c["exercice"], c["indicateur"]): (c["valeur"], c["type"]) for c in out}
    assert v[("BOAB.bj", 2025, "total_bilan")] == (964662.726, "saisie_manuelle")      # remplace la lecture OCR
    assert v[("BOAB.bj", 2025, "resultat_net")] == (20100.0, "saisie_manuelle")
    assert v[("BOAB.bj", 2024, "total_bilan")] == (940187.0, "saisie_manuelle")
    assert ("NTLC.ci", 2025, "chiffre_affaires") not in v and ("NTLC.ci", 2025, "capitaux_propres") not in v
    assert v[("NTLC.ci", 2025, "total_bilan")] == (500000.0, "saisie_manuelle")
    assert sum(1 for c in out if c["indicateur"] == "total_bilan" and c["exercice"] == 2025
               and c["ticker"] == "BOAB.bj") == 1
    texte = controle.read_text(encoding="utf-8")
    assert "écart de -16,7 %" in texte.replace(".", ",") and "supérieur au total du bilan" in texte


def test_banque_proportions_invraisemblables(classeur, tmp_path):
    _remplir(classeur, {(2, "Total du bilan"): 9_000, (2, "Créances sur la clientèle (crédits)"): 408_395,
                        (2, "Dettes à l'égard de la clientèle (dépôts)"): 734_344})
    out = S.integrer([], classeur, None, reference_sika=lambda t: {})
    assert out == []                     # total trop petit face aux crédits : rien n'est retenu


def test_sans_classeur_rien_ne_change(tmp_path):
    chiffres = [{"url": "u", "exercice": 2024, "indicateur": "resultat_net"}]
    assert S.integrer(chiffres, tmp_path / "absent.xlsx", None) == chiffres


def test_manifeste_du_depot():
    docs = S.lire_manifeste()
    assert docs, "documents.csv absent"
    assert all(d["categorie"] in ("banque", "entreprise") for d in docs)
    assert all(not d["url"] or d["fichier"].endswith(".pdf") for d in docs)
