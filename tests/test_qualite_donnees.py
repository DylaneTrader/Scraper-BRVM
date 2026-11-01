"""Skill de contrôle de qualité des données (.claude/skills/brvm-data-quality), sans réseau, sur les
données du dépôt : l'audit tourne et retrouve les constats établis, la confrontation aux bulletins de
la cote reconnaît une table juste et une table fausse, les écarts avec Sikafinance sont bien classés."""

import sys
from pathlib import Path

import pandas as pd
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "brvm-data-quality" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import comparer_sources as S  # noqa: E402
import confronter_cours as C  # noqa: E402
import controler_donnees as Q  # noqa: E402


@pytest.fixture(scope="module")
def constats() -> pd.DataFrame:
    return Q.controler(aujourd_hui="2026-10-02")


def test_audit_hors_ligne(constats):
    """Niveaux et sections connus ; tables d'opérations disjointes et opérations INTEGREES lissées dans les
    cours (sinon Sikafinance a cessé de les intégrer) ; verdict de la règle commune rapporté."""
    assert set(constats["niveau"]) <= set(Q.NIVEAUX) and set(constats["section"]) <= set(Q.SECTIONS)
    divisions = constats[constats["section"] == "divisions"]
    assert not (divisions["niveau"] == "erreur").any(), divisions.to_string()
    assert divisions["controle"].str.contains("lissées").any()
    assert (constats["controle"] == "règle commune (lecture_donnees)").sum() == 1


def test_ruptures_au_rapport_d_une_division(constats):
    """PALM CI ÷ 2 (03/11/2017), absente des tables : rupture du 06/11/2017 reconnue comme une division."""
    ruptures = constats[constats["controle"].str.startswith("ruptures au rapport d'une division")]
    palc = ruptures[ruptures["objet"] == "PALC.ci"]
    assert len(palc) == 1 and "2017-11-06" in palc["detail"].iloc[0] and "rapport 2" in palc["detail"].iloc[0]
    assert Q._division_probable(100.0, 50.5) == 2 and Q._division_probable(100.0, 93.0) is None


def test_confronter_aux_bulletins_de_la_cote():
    """Bulletin du 01/06/2017 : conforme avec la table ; un cours officiel divisé par 2 (attribution
    gratuite oubliée ou en trop) est signalé."""
    t = C.confronter("2017-06-01", {"BOAC": 173000, "STBC": 77000, "PALC": 12000, "BOAN": 89500})
    assert (t["verdict"] == "conforme").all(), t.to_string()
    faux = C.confronter("2017-06-01", {"BOAC": 173000 / 2})
    assert faux["verdict"].iloc[0] == "écart : facteur 2 en trop dans INTEGREES ?"


def test_classer_les_ecarts_avec_sikafinance():
    """Orange CI 2024 : 750 FCFA brut (brvm.org), 660 net d'un particulier (Sikafinance) ; BOA Bénin 2023 :
    706 FCFA publiés avant l'attribution gratuite de 2024, 353 au nominal actuel."""
    assert S.classer(750, 660, "ORAC.ci") == "brut / net d'un particulier (IRVM 12 %)"
    assert S.classer(750, 675, "ORAC.ci") == "brut / net d'une personne morale (IRVM 10 %)"
    assert S.classer(96.67, 97, "SHEC.ci") == "égal"
    assert S.classer(706, 353, "BOAB.bj").startswith("rapport d'une opération intégrée (2)")
    assert S.classer(124, 229, "ABJC.ci") == "autre"
