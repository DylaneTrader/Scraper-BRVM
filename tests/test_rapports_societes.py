"""Rapports des sociétés cotées (brvm.org) : catalogue, lecture des tableaux des PDF, contrôle des unités.

La lecture de ces fichiers par l'application est testée dans brvm-app."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))
import extraction_rapports as E  # noqa: E402
import scraper_rapports_societes as S  # noqa: E402
from brvm_emetteur_mapping import SLUG_RAPPORTS_TO_TICKER  # noqa: E402
from brvm_tickers import ACTIONS_FIXES  # noqa: E402


# ---------------------------------------------------------------- catalogue

def test_chaque_action_a_une_page_de_rapports():
    assert set(ACTIONS_FIXES) <= set(SLUG_RAPPORTS_TO_TICKER.values())


def test_lecture_d_une_page_emetteur():
    page = """
    <tr class="odd views-row-first"><td class="views-field views-field-nothing"><strong>BOA CI : Rapport d&#039;activités - 3e trimestre 2026</strong></td>
    <td class="views-field views-field-field-fichier views-align-right"><a href="https://www.brvm.org/sites/default/files/20261102_-_rapport_dactivites_-_3e_trimestre_2026_-_boa_ci.pdf">Télécharger</a></td></tr>
    <a href="/fr/rapports-societe-cotes/bank-africa-ci?page=1">2</a>"""
    lignes = S.lire_page(page)
    assert lignes == [("BOA CI : Rapport d'activités - 3e trimestre 2026",
                       "https://www.brvm.org/sites/default/files/20261102_-_rapport_dactivites_-_3e_trimestre_2026_-_boa_ci.pdf")]
    assert S.a_page_suivante(page, 0) and not S.a_page_suivante(page, 1)


@pytest.mark.parametrize("titre, fichier, attendu", [
    ("BOA CI : Rapport d'activités - 3e trimestre 2026", "20261102_-_rapport_dactivites_-_3e_trimestre_2026_-_boa_ci.pdf",
     ("rapport_activite", "T3", "2026", "", "2026-11-02")),
    ("BOA CI : Rapport des commissaires aux comptes et états financiers annuels - Exercice 2025",
     "20260612_-_rapport_des_commissaires_aux_comptes_et_etats_financiers_annuels_-_exercice_2025_-_boa_ci.pdf",
     ("etats_financiers", "A", "2025", "audite", "2026-06-12")),
    ("Etats financiers provisoires - SOLIBRA CI - Exercice 2009 (rectificatif)", "a.pdf",
     ("etats_financiers", "A", "2009", "provisoire", "")),
    ("SAFCA CI : Rapport d'activités - 4ème trimestre 2023", "20240215_-_x.pdf",
     ("rapport_activite", "T4", "2023", "", "2024-02-15")),
    ("Rapport semestriel - SAPH CI - Exercice 2004", "x.pdf", ("rapport_semestriel", "S1", "2004", "", "")),
    ("SAPH CI : Rapport spécial des Commissaires Aux Comptes sur les conventions règlementées",
     "20250601_-_x.pdf", ("rapport_cac", "A", "2024", "audite", "2025-06-01")),
    ("Etats financiers du 1er semestre SIB CI", "20161216_etats_financiers_du_1er_semestre_sib_ci.pdf",
     ("etats_financiers", "S1", "2016", "", "2016-12-16")),
])
def test_classement_des_rapports(titre, fichier, attendu):
    c = S.classer(titre, "https://www.brvm.org/sites/default/files/" + fichier)
    assert (c["type"], c["periode"], c["exercice"], c["statut"], c["date_publication"]) == attendu


def test_fusion_du_catalogue_ajoute_les_seuls_rapports_inconnus():
    ancien = [{"url": "u1", "titre": "a"}, {"url": "u2", "titre": "b"}]
    cat, ajoutes = S.fusionner(ancien, [{"url": "u2", "titre": "b'"}, {"url": "u3", "titre": "c"}])
    assert ajoutes == 1 and {r["url"] for r in cat} == {"u1", "u2", "u3"}


# ---------------------------------------------------------------- lecture des tableaux

@pytest.mark.parametrize("cellule, valeur", [
    ("1 157 419", 1157419), ("19 536-", -19536), ("(6 792)", -6792), ("- 20 631", -20631),
    ("12,5", 12.5), ("1.075.479", 1075479), ("-", None),
])
def test_nombres(cellule, valeur):
    assert E.nombre(cellule) == valeur


def test_ligne_de_tableau_sans_les_pourcentages():
    lib, montants = E.separer("  9  CAPITAUX PROPRES ET RESSOURCES ASSIMILEES  95 800  112 644  16 844  17,6%")
    assert lib == "9 CAPITAUX PROPRES ET RESSOURCES ASSIMILEES" and montants == [95800, 112644, 16844]


def test_annees_d_en_tete():
    assert E.annees_entete("  31/12/2023  31/12/2024  MONTANT  %") == [2023, 2024]
    assert E.annees_entete("  Indicateurs  sept-26  sept-25  Var") == [2026, 2025]
    assert E.annees_entete("RESULTAT NET 12 492 623") == []


BILAN_BANQUE = """Bilan (en millions de FCFA)
 Poste  ACTIF  MONTANTS NETS  VARIATION
  31/12/2023  31/12/2024  MONTANT  %
  4  CREANCES SUR LA CLIENTELE  453 494  432 069  21 425-  -4,7%
  TOTAL DE L'ACTIF  938 738  1 075 479  136 741  14,6%
  9  CAPITAUX PROPRES ET RESSOURCES ASSIMILEES  95 800  112 644  16 844  17,6%
  16  RESULTAT DE L'EXERCICE  27 001  32 044  5 043  18,7%"""

RESULTAT_SYSCOHADA = """COMPTE DE RESULTAT (en milliers de FCFA)
  REF  LIBELLES  Note  EXERCICE 2025  EXERCICE 2024
  XB  CHIFFRE D'AFFAIRES (A + B + C + D)  21  98 617 885  104 133 207
  XI  RESULTAT NET (total des produits - total des charges)  12 492 623  13 110 790"""


def test_colonne_choisie_par_l_en_tete():
    indics, u = E.extraire([BILAN_BANQUE], 2024)
    v = {i["indicateur"]: i["valeur"] for i in indics}
    assert u == "millions"
    assert v == {"credits_clientele": 432069, "total_bilan": 1075479, "capitaux_propres": 112644,
                 "resultat_net": 32044}


def test_colonne_note_ecartee_et_ordre_inverse():
    indics, u = E.extraire([RESULTAT_SYSCOHADA], 2025)
    v = {i["indicateur"]: i["valeur"] for i in indics}
    assert u == "milliers" and v == {"chiffre_affaires": 98617885, "resultat_net": 12492623}
    # le tableau ne contient pas l'exercice 2023 : rien n'est retenu
    assert E.extraire([RESULTAT_SYSCOHADA], 2023)[0] == []


def test_unite_controlee_contre_sikafinance(monkeypatch):
    monkeypatch.setattr(E, "reference_sika", lambda t: {"ca": {2025: 98618.0}, "rn": {2025: 12493.0}})
    doc = {"ticker": "SOGC.ci", "exercice": "2025", "periode": "A", "type": "etats_financiers",
           "date_publication": "2026-04-22", "url": "u"}
    lignes, _ = E.chiffres_du_document(doc, [RESULTAT_SYSCOHADA])
    v = {l["indicateur"]: (l["valeur"], l["controle"]) for l in lignes}
    assert v["resultat_net"] == (12492.623, "concordant")
    assert v["chiffre_affaires"] == (98617.885, "concordant")


def test_unite_deduite_quand_le_document_ne_la_dit_pas(monkeypatch):
    texte = BILAN_BANQUE.replace(" (en millions de FCFA)", "")
    monkeypatch.setattr(E, "reference_sika", lambda t: {"rn": {2024: 32044.0}})
    doc = {"ticker": "BOAC.ci", "exercice": "2024", "periode": "A", "type": "etats_financiers",
           "date_publication": "2025-04-02", "url": "u"}
    lignes, u = E.chiffres_du_document(doc, [texte])
    assert u == "" and {l["unite_source"] for l in lignes} == {"millions (deduite)"}
    rn = next(l for l in lignes if l["indicateur"] == "resultat_net")
    assert rn["controle"] == "concordant"


def test_texte_enregistre_puis_relu(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "TEXTES", tmp_path)
    doc = {"ticker": "BOAC.ci", "url": "https://x/files/20250402_-_etats_financiers.pdf"}
    E.ecrire_texte(doc, ["page un\n  ligne", "page deux"])
    assert E.lire_texte(doc) == ["page un\n  ligne", "page deux"]


# ---------------------------------------------------------------- fichiers du dépôt

def test_fichiers_du_depot_coherents():
    dossier = Path(__file__).resolve().parents[1] / "data" / "rapports_societes"
    if not (dossier / "catalogue.csv").exists():
        pytest.skip("catalogue absent")
    cat = pd.read_csv(dossier / "catalogue.csv", dtype=str, keep_default_na=False)
    assert cat["url"].is_unique
    assert set(cat["ticker"]) <= set(SLUG_RAPPORTS_TO_TICKER.values())
    if (dossier / "chiffres.csv").exists():
        ch = pd.read_csv(dossier / "chiffres.csv", dtype=str, keep_default_na=False)
        assert set(ch["url"]) <= set(cat["url"])
        assert not ch.duplicated(["url", "indicateur"]).any()


TFT_ET_BILAN = """TABLEAU DES FLUX DE TRESORERIE (en millions de FCFA)
  REF  LIBELLES  EXERCICE 2025  EXERCICE 2024
  ZA  Trésorerie nette au 1er janvier (Trésorerie actif N-1 - Trésorerie passif N-1)  12 000  9 000
  FA  Capacité d'Autofinancement Globale (CAFG)  48 000  45 000
  ZB  Flux de trésorerie provenant des activités opérationnelles  41 500  39 800
  FF  Décaissements liés aux acquisitions d'immobilisations incorporelles  (1 200)  (900)
  FG  Décaissements liés aux acquisitions d'immobilisations corporelles  (18 300)  (15 100)
  ZC  Flux de trésorerie provenant des activités d'investissement  (19 000)  (15 700)
BILAN
  REF  ACTIF  31/12/2025  31/12/2024
  BT  TRESORERIE-ACTIF  25 400  12 000
  DT  TRESORERIE-PASSIF  3 100  2 500
  RS  Impôts sur le résultat  (9 800)  (9 100)"""


def test_flux_de_tresorerie_et_tresorerie_du_bilan():
    v = {i["indicateur"]: i["valeur"] for i in E.extraire([TFT_ET_BILAN], 2025)[0]}
    assert v == {"capacite_autofinancement": 48000, "flux_tresorerie_operationnel": 41500,
                 "acquisitions_immo_incorporelles": -1200, "acquisitions_immo_corporelles": -18300,
                 "flux_investissement": -19000, "tresorerie_actif": 25400, "tresorerie_passif": 3100,
                 "impot_resultat": -9800}


def test_en_tete_sur_plusieurs_lignes():
    texte = """Tableau de Résultat  Variation en  Variation en  Rappel à fin
  Juin 2026  Juin 2025  valeur  %  décembre
Nb : données en F CFA  (6 mois)  (6 mois)  (Juin 2026 -  (Juin 2026 -  2025
  Juin 2025)  Juin 2025)
Chiffre d'affaires  680 332 341  2 271 125 021  -1 590 792 680  -70 %  3 878 254 920
Résultat net  -1 821 139 763  -556 761 512  -1 264 378 251  -227 %  -96 559 607"""
    indics, u = E.extraire([texte], 2026)
    assert u == "fcfa"
    assert {i["indicateur"]: i["valeur"] for i in indics} == {"chiffre_affaires": 680332341, "resultat_net": -1821139763}


def test_pas_de_colonne_note_sans_en_tete_note():
    texte = """Données (en Milliards de FCFA)  30/09/2025  30/09/2026  Variation
  Résultat net  43,0  45,7  2,7  6%"""
    assert E.extraire([texte], 2026)[0][0]["valeur"] == 45.7


def test_annees_courtes_et_cellules_illisibles():
    assert E.annees_entete("  Septembre -25  Septembre -26  Valeur  %") == [2025, 2026]
    assert E.separer("  Chiffre d'affaires  258 69 1 309  t t74 537 800  5 139 206 354")[1] == [None, None, 5139206354]


def test_commentaire_quand_le_tableau_est_une_image():
    texte = """Au 30 septembre 2026, les dépôts de la clientèle s'établissent à  996 279 MXOF, en hausse de 9,1 %.
Le Produit Net Bancaire (PNB) s'établit à 65 169 MXOF, en hausse de 12,1 %.
Sur le semestre le résultat net s'établit à −4,79 milliards FCFA.
La société affiche un résultat net de (-) 864 millions de FCFA au 1er semestre 2026."""
    v = {i["indicateur"]: (i["valeur"], i["unite"]) for i in E.extraire([texte], 2026)[0]}
    assert v["depots_clientele"] == (996279, "millions") and v["produit_net_bancaire"] == (65169, "millions")
    assert v["resultat_net"] == (-4.79, "milliards")
