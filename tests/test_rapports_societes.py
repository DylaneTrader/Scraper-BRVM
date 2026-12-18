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
        assert set(ch.loc[ch["type"] != "saisie_manuelle", "url"]) <= set(cat["url"])
        # un chiffre par document, indicateur et exercice (le total du bilan d'une banque peut venir aussi de la
        # colonne de l'exercice précédent : ``E.est_comparatif``)
        assert not ch.duplicated(["url", "exercice", "indicateur"]).any()
        propres = ch[~ch["libelle"].str.endswith(E.SUFFIXE_COMPARATIF)]
        assert not propres.duplicated(["url", "indicateur"]).any()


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


# ---------------------------------------------------------------- états présentés côte à côte

BILAN_COTE_A_COTE = """BILAN (Millions XOF)
 ACTIF ( en millions FCFA)  Dec.-24  Dec.-25  PASSIF ( en millions F C FA)  Dec.-24  Dec.-25
 Créances sur la clientèle  2 474 604  2 546 290  Dettes à l'égard de la clientèle  2 747 507  2 907 675
 Comptes de régularisation  13 456  10 025  Capitaux propres et ressources assimilées  451 721  495 113"""


def test_annee_courte_avec_point():
    assert E.annees_entete(" ACTIF  Dec.-24  Dec.-25  PASSIF  Dec.-24  Dec.-25") == [2024, 2025, 2024, 2025]


def test_bilan_actif_et_passif_sur_la_meme_ligne():
    indics, _ = E.extraire([BILAN_COTE_A_COTE], 2025)
    v = {i["indicateur"]: i["valeur"] for i in indics}
    assert v == {"credits_clientele": 2546290, "depots_clientele": 2907675, "capitaux_propres": 495113}


def test_commentaire_apres_les_montants_n_est_pas_un_second_tableau():
    ligne = " Résultat Avant impôt  127 561  126 507  -1 054  -0,8%  Dans cet environnement, la banque affiche un total bilan de 3 769"
    assert E.segments(ligne) == [("Résultat Avant impôt", [127561, 126507, -1054])]
    # une seule case de montant (phrase découpée en mots) : pas de second segment
    phrase = "Au  terme  du  trimestre  2022,  NSIA  Banque  réalise  un  résultat  net  de  15,1  milliards"
    assert len(E.segments(phrase)) == 1


def test_creances_tresorerie_et_dettes_en_deux_lignes():
    page = """BILAN (en millions de FCFA)
  31/12/2024  31/12/2025
  Clients  2 556  2 801
  Titres de placement  2 276  2 410
  Passifs financiers non courants  241 468  232 000
  Passifs financiers courants  219 081  170 000
  Revenus financiers et produits assimilés  150  175"""
    v = {i["indicateur"]: i["valeur"] for i in E.extraire([page], 2025)[0]}
    assert v == {"creances_clients": 2801, "titres_placement": 2410, "dettes_fin_non_courantes": 232000,
                 "dettes_fin_courantes": 170000, "revenus_financiers": 175}


def test_valeur_ajoutee_n_est_pas_le_chiffre_d_affaires():
    ligne = "  XC  VALEUR AJOUTEE (XB + RA + RB)+(somme TE à RJ)  4 413 828 092  3 421 809 136"
    page = "COMPTE DE RESULTAT (en FCFA)\n  EXERCICE 2022  EXERCICE 2021\n" + ligne
    v = {i["indicateur"] for i in E.extraire([page], 2022)[0]}
    assert "chiffre_affaires" not in v and "valeur_ajoutee" in v


def test_renvoi_a_une_note_sans_en_tete_note():
    page = "BILAN (en millions de FCFA)\n  EXERCICE 2025  EXERCICE 2024\n  BI Clients  7  75 171  70 012"
    v = {i["indicateur"]: i["valeur"] for i in E.extraire([page], 2025)[0]}
    assert v == {"creances_clients": 75171}


def test_nombre_apres_un_mot_n_est_pas_une_annee_courte():
    assert E.annees_entete(" Obligations et autres titres à revenu fixe  64 503  14 007  Autres passifs  75 196") == []


def test_note_au_dessus_d_un_en_tete_sur_deux_lignes():
    page = ("Etat du résultat global\n  Note  31-déc  31-déc\n(en millions FCFA)  2022  2021\n"
            "Dotations aux amortissements et dépréciations  21  (429)  (465)")
    v = {i["indicateur"]: i["valeur"] for i in E.extraire([page], 2022)[0]}
    assert v == {"dotations_amortissements": -429}


def test_milliers_a_l_anglaise():
    assert E.nombre("66,402,585,487") == 66402585487 and E.nombre("-2,656,069,951") == -2656069951
    assert E.nombre("12,5") == 12.5 and E.nombre("1,234") == 1.234          # un seul groupe : décimale
    lib, m = E.separer("Trésorerie Actif  2,501,296,504  785,099,460  Report à nouveau  439,114,303  181,999,481")
    assert lib == "Trésorerie Actif" and m == [2501296504, 785099460]


# ---------------------------------------------------------------- OCR (états financiers scannés)

def _mot(x, texte, y=100, h=20, largeur=None, ligne=1):
    largeur = largeur or 11 * len(texte)
    return (y, h, x, x + largeur, texte, ligne)


def test_ocr_groupes_de_milliers_et_colonnes():
    mots = [_mot(0, "Impôts"), _mot(75, "sur"), _mot(115, "le"), _mot(140, "résultat"),
            _mot(400, "-4", largeur=20), _mot(426, "711534", largeur=66),      # « -4 711 534 » mal espacé
            _mot(600, "-6257", largeur=55), _mot(661, "700", largeur=33)]
    texte = E.lignes_ocr(mots)
    assert texte == "Impôts sur le résultat  -4711534  -6257700"
    assert E.segments(texte) == [("Impôts sur le résultat", [-4711534.0, -6257700.0])]


def test_ocr_deux_montants_voisins_restent_deux_colonnes():
    mots = [_mot(0, "Capitaux"), _mot(100, "propres"), _mot(300, "616,7", largeur=50),
            _mot(356, "616,3", largeur=50), _mot(412, "0,4", largeur=30)]
    assert E.lignes_ocr(mots) == "Capitaux propres  616,7  616,3  0,4"


def test_ocr_lignes_a_la_meme_hauteur_reunies():
    mots = [_mot(0, "Total", ligne=1), _mot(60, "actif", ligne=1), _mot(400, "12", y=103, ligne=2, largeur=22),
            _mot(426, "500", y=103, ligne=2, largeur=33), _mot(0, "Exercice", y=160, ligne=3)]
    assert E.lignes_ocr(mots).split("\n") == ["Total actif  12500", "Exercice"]


def test_ocr_ponctuation_des_taches_ecartee():
    assert E.nettoyer_mot_ocr("8705.", 90) == "8705"
    assert E.nettoyer_mot_ocr("‘01", 90) == "01"
    assert E.nettoyer_mot_ocr(".", 90) == ""
    assert E.nettoyer_mot_ocr("é", 20) == ""
    assert E.nettoyer_mot_ocr("-4", 20) == "-4"             # un chiffre peu sûr reste : le contrôle tranche


def _ligne(indic, valeur, controle, exercice=2024):
    return {"indicateur": indic, "valeur": valeur, "controle": controle, "exercice": exercice}


def test_ocr_confirme_par_un_chiffre_concordant_du_document():
    lignes = E.confirmer_ocr([_ligne("resultat_net", 120.0, "concordant"), _ligne("total_bilan", 1000.0, "non_controle"),
                              _ligne("creances_clients", 300.0, "non_controle"),
                              _ligne("tresorerie_actif", 3000.0, "non_controle")])       # plus que le bilan
    assert [(l["valeur"], l["controle"]) for l in lignes] == [
        (120.0, "concordant"), (1000.0, "ocr_coherent"), (300.0, "ocr_coherent"), ("", "ocr_non_confirme")]


def test_ocr_sans_confirmation_ou_avec_un_ecart_rien_n_est_garde():
    seul = E.confirmer_ocr([_ligne("total_bilan", 1000.0, "non_controle")])
    assert seul[0]["valeur"] == "" and seul[0]["controle"] == "ocr_non_confirme"
    ecart = E.confirmer_ocr([_ligne("resultat_net", 120.0, "concordant"), _ligne("chiffre_affaires", 99.0, "ecart"),
                             _ligne("total_bilan", 1000.0, "non_controle")])
    assert [(l["valeur"], l["controle"]) for l in ecart] == [
        (120.0, "concordant"), ("", "ecart"), ("", "ocr_non_confirme")]


def test_documents_a_passer_a_l_ocr():
    base = {"exercice": "2024", "type": "etats_financiers", "nb_indicateurs": "", "erreur": ""}
    assert E.a_lire_par_ocr({**base, "nature": "scan"}, 2022)
    assert E.a_lire_par_ocr({**base, "nature": "texte", "nb_indicateurs": "0"}, 2022)    # tableaux en images
    assert not E.a_lire_par_ocr({**base, "nature": "texte", "nb_indicateurs": "12"}, 2022)
    assert not E.a_lire_par_ocr({**base, "nature": "scan_ocr"}, 2022)                   # déjà lu
    assert not E.a_lire_par_ocr({**base, "nature": "scan", "exercice": "2019"}, 2022)
    assert not E.a_lire_par_ocr({**base, "nature": "texte", "type": "rapport_activite"}, 2022)


@pytest.mark.skipif(E.moteur_ocr() != "tesseract", reason="Tesseract absent")
def test_ocr_d_une_page_image():
    from PIL import Image, ImageDraw, ImageFont
    try:
        police = ImageFont.truetype("DejaVuSans.ttf", 28)
    except OSError:
        pytest.skip("police absente")
    image = Image.new("L", (1400, 300), 255)
    d = ImageDraw.Draw(image)
    d.text((40, 40), "BILAN AU 31/12/2024", fill=0, font=police)
    d.text((40, 120), "Total actif", fill=0, font=police)
    d.text((700, 120), "12 345 678", fill=0, font=police)
    d.text((1000, 120), "11 002 003", fill=0, font=police)
    texte = E.ocr_page(image)
    assert "Total actif  12345678  11002003" in texte


def test_adresse_n_est_pas_un_en_tete_d_annees():
    assert E.annees_entete("Siège social : Abidjan - 01 BP 1322 Abidjan 01") == []
    assert E.annees_entete("  Dec.-24  Dec.-23") == [2024, 2023]


def test_en_tete_exercice_n_et_n_moins_1():
    pages = ["ETATS FINANCIERS AU 31/12/2024\nEn XOF\n"
             "Libellés  Exercice N  Exercice N-1  Libellés  Exercice N  Exercice N-1\n"
             "Stocks et encours  71 470 510 285  51 896 307 464  CHIFFRE D'AFFAIRES  279 437 727 425  206 469 431 933\n"]
    trouves = {i["indicateur"]: i for i in E.extraire(pages, 2024)[0]}
    assert trouves["chiffre_affaires"]["valeur"] == 279437727425.0
    assert trouves["chiffre_affaires"]["colonne"] == "entete"


def test_dettes_financieres_sur_une_ligne_simple_et_chiffres_cles_ecartes():
    pages = ["BILAN  2024  2023\nStocks  13 439 847  15 441 962  Dettes financières  3 531 444  4 201 704\n"
             "Clients  22 506 307  +8,6% YoY\n"]
    trouves = {i["indicateur"]: i["valeur"] for i in E.extraire(pages, 2024)[0]}
    assert trouves["dettes_financieres"] == 3531444.0
    assert "creances_clients" not in trouves          # nombre de clients d'une présentation


def test_creances_et_emplois_assimiles_du_bilan_simplifie():
    pages = ["BILAN  2024  2023\nCréances et emplois assimilés  82 699 056  73 471 424  Production immobilisée  7 248 166  4 835 496\n"
             "-  Variation des créances  4 428 908  -9 374 969\n"]
    trouves = {i["indicateur"]: i["valeur"] for i in E.extraire(pages, 2024)[0]}
    assert trouves["creances_emplois_assimiles"] == 82699056.0
    assert "creances_clients" not in trouves


def test_document_ocr_contredit_par_un_rapport_en_texte():
    base = {"ticker": "X.ci", "exercice": 2022, "periode": "A"}
    chiffres = [
        {**base, "indicateur": "creances_clients", "valeur": 93812.0, "controle": "non_controle", "url": "texte.pdf"},
        {**base, "indicateur": "creances_clients", "valeur": 3812.0, "controle": "ocr_coherent", "url": "scan.pdf"},
        {**base, "indicateur": "total_bilan", "valeur": 500000.0, "controle": "ocr_coherent", "url": "scan.pdf"},
        {**base, "indicateur": "resultat_net", "valeur": 120.0, "controle": "concordant", "url": "scan.pdf"},
        {**base, "indicateur": "total_bilan", "valeur": 7000.0, "controle": "ocr_coherent", "url": "autre_scan.pdf"},
    ]
    E.recouper_ocr(chiffres, {"scan.pdf", "autre_scan.pdf"})
    assert [(c["valeur"], c["controle"]) for c in chiffres[1:]] == [
        ("", "ocr_non_confirme"), ("", "ocr_non_confirme"), (120.0, "concordant"), (7000.0, "ocr_coherent")]


def test_colonne_de_l_exercice_precedent_sous_en_tete_n_et_n_moins_1():
    # « Exercice N / N-1 » : N est l'exercice du rapport, même quand on lit la colonne de N-1.
    pages = ["ETATS FINANCIERS AU 31/12/2024\nEn millions de FCFA\n"
             "Libellés  Exercice N  Exercice N-1\nCHIFFRE D'AFFAIRES  279 437  206 469\n"]
    trouves = {i["indicateur"]: i["valeur"] for i in E.extraire(pages, 2023, exercice_rapport=2024)[0]}
    assert trouves["chiffre_affaires"] == 206469.0


def _ref(indic, valeur, url, periode="S1", exercice="2024", controle="ocr_coherent"):
    return {"ticker": "X.ci", "exercice": exercice, "periode": periode, "indicateur": indic,
            "valeur": valeur, "controle": controle, "url": url}


def test_chiffre_ocr_recoupe_par_un_autre_rapport_de_brvm_org():
    refs = {("X.ci", "2024", "S1", "chiffre_affaires"): [(5000.0, "s1_2025.pdf")],
            ("X.ci", "2024", "S1", "resultat_net"): [(400.0, "s1_2025.pdf")],
            ("X.ci", "2024", "S1", "total_bilan"): [(6906.0, "s1_2025.pdf")],     # lecture tronquée
            ("X.ci", "2024", "S1", "impot_resultat"): [(-90.0, "scan.pdf")]}      # le document lui-même
    lignes = [_ref("chiffre_affaires", 5010.0, "scan.pdf"), _ref("resultat_net", 450.0, "scan.pdf"),
              _ref("total_bilan", 696306.0, "scan.pdf"), _ref("impot_resultat", -90.0, "scan.pdf")]
    E.recouper_brvm(lignes, refs)
    assert [l["controle"] for l in lignes] == ["recoupe_brvm", "ecart_brvm", "ocr_coherent", "ocr_coherent"]


def test_ecart_avec_brvm_org_ne_vide_que_la_ligne():
    lignes = E.confirmer_ocr([_ligne("chiffre_affaires", 5000.0, "recoupe_brvm"),
                              _ligne("resultat_net", 450.0, "ecart_brvm"),
                              _ligne("impot_resultat", -90.0, "non_controle")])
    assert [(l["valeur"], l["controle"]) for l in lignes] == [
        (5000.0, "recoupe_brvm"), ("", "ecart_brvm"), (-90.0, "ocr_coherent")]


def test_cumuls_trimestriels_dans_l_ordre():
    chiffres = [_ref("chiffre_affaires", 100.0, "t1.pdf", "T1", controle="non_controle"),
                _ref("chiffre_affaires", 90.0, "s1_scan.pdf", "S1"),                 # S1 sous le T1 : mal lu
                _ref("chiffre_affaires", 300.0, "t3_scan.pdf", "T3"),
                _ref("chiffre_affaires", 99.0, "s1_texte.pdf", "S1", controle="non_controle")]
    E.controler_cumuls(chiffres, {"s1_scan.pdf", "t3_scan.pdf"})
    assert [(c["valeur"], c["controle"]) for c in chiffres] == [
        (100.0, "non_controle"), ("", "ocr_incoherent"), (300.0, "ocr_coherent"), (99.0, "non_controle")]


def test_comptes_annuels_publies_avant_la_cloture_ignores():
    doc = {"ticker": "SIVC.ci", "exercice": "2025", "periode": "A", "type": "rapport_cac",
           "date_publication": "2025-12-05", "url": "u", "statut": ""}
    assert E.chiffres_du_document(doc, ["Compte de résultat  2025  2024\nRésultat net  376 957  179 293\n"]) == ([], "")


# ---------------------------------------------------------------- total du bilan des banques (ligne « TOTAL »)

BILAN_BANQUE_TOTAL = BILAN_COTE_A_COTE + """
 TOTA L  3 614 195  3 769 174  TOTA L  3 614 195  3 769 174"""


def _doc_banque(exercice="2025", periode="A"):
    return {"ticker": "SGBC.ci", "exercice": exercice, "periode": periode, "type": "etats_financiers",
            "date_publication": "2026-04-21", "url": "u", "statut": ""}


def test_ligne_total_d_un_bilan_bancaire_recoupee(monkeypatch):
    monkeypatch.setattr(E, "reference_sika", lambda t: {})
    lignes, _ = E.chiffres_du_document(_doc_banque(), [BILAN_BANQUE_TOTAL])
    tb = [(l["exercice"], l["valeur"], l["controle"]) for l in lignes if l["indicateur"] == "total_bilan"]
    # 2025 : crédits 68 %, dépôts 77 %, capitaux propres 13 % du total ; 2024 : colonne de l'exercice précédent
    assert tb == [(2025, 3769174.0, "bilan_recoupe"), (2024, 3614195.0, "bilan_recoupe_comparatif")]


def test_ligne_total_non_recoupee_videe(monkeypatch):
    monkeypatch.setattr(E, "reference_sika", lambda t: {})
    texte = BILAN_BANQUE_TOTAL.replace("3 769 174", "3 769")       # montant mal découpé : 3 769 au lieu de 3 769 174
    lignes, _ = E.chiffres_du_document(_doc_banque(), [texte])
    tb = [(l["valeur"], l["controle"]) for l in lignes if l["indicateur"] == "total_bilan"]
    assert tb == [("", "bilan_non_recoupe")]


def test_ligne_total_ignoree_hors_bilan_bancaire(monkeypatch):
    monkeypatch.setattr(E, "reference_sika", lambda t: {})
    texte = "(en millions de FCFA)  2025  2024\nRésultat net  1 200  1 000\nTOTAL  9 000  8 000\n"
    lignes, _ = E.chiffres_du_document({**_doc_banque(), "ticker": "SNTS.sn"}, [texte])
    assert "total_bilan" not in {l["indicateur"] for l in lignes}


def test_code_de_poste_et_libelle_coupe():
    for lib in ("E90  TOTAL DE L'ACTIF", "RBP_0170/10 TOTAL DU PASSIF", "TOTAL A  CTIF S", "18 TOTAL PASSIF"):
        indics, _ = E.extraire([f"(en millions de FCFA)  2025  2024\n{lib}  900 000  850 000\n"], 2025)
        assert [(i["indicateur"], i["valeur"]) for i in indics] in ([("total_bilan_banque", 900000)],
                                                                    [("total_bilan", 900000)]), lib


def test_total_deja_lu_prime_sur_la_ligne_total(monkeypatch):
    monkeypatch.setattr(E, "reference_sika", lambda t: {})
    texte = BILAN_BANQUE_TOTAL + "\n Total bilan  3 614 195  3 769 174"
    lignes, _ = E.chiffres_du_document(_doc_banque(), [texte])
    tb = [(l["valeur"], l["controle"], l["libelle"]) for l in lignes if l["indicateur"] == "total_bilan"]
    assert tb == [(3769174.0, "non_controle", "Total bilan")]


def test_comparatif_ignore_si_l_exercice_a_son_propre_total():
    base = {"ticker": "X.ci", "periode": "A", "indicateur": "total_bilan"}
    comp = "TOTAL" + E.SUFFIXE_COMPARATIF
    chiffres = [{**base, "exercice": 2024, "valeur": 100.0, "controle": "bilan_recoupe", "libelle": "TOTAL"},
                {**base, "exercice": 2024, "valeur": 101.0, "controle": "bilan_recoupe_comparatif", "libelle": comp},
                {**base, "exercice": 2023, "valeur": 90.0, "controle": "ocr_coherent", "libelle": comp},
                {**base, "exercice": 2022, "valeur": "", "controle": "ocr_non_confirme", "libelle": comp}]
    assert [c["valeur"] for c in E.garder_comparatifs(chiffres)] == [100.0, 90.0]


# ---------------------------------------------------------------- PDF aux caractères espacés (Ecobank CI 2025)

BILAN_COUPE = """(en millions de FCFA)  Déc  202 4  Déc  202 5
ACTIF
CREANCES SUR LA CLIENTELE  972 571  1 050  803
TOTAL DE L’ACTIF  2 050 681  2 05 4  491
DETTES A L'EGARD DE LA CLIENTELE  1 412 512  1 626223
 Produit Net Bancaire  122 316  132  725  +8,5%  10  409
 Coût du risque  -  2 935  -  1799  - 38,7%  1136"""


def test_annees_coupees_de_l_en_tete():
    assert E.annees_entete("(en millions de FCFA)  Déc  202  4  Déc  202  5  (%)  Valeur") == [2024, 2025]
    assert E.recoller_annees("Ventes  200  1 479  200  3") == "Ventes  200  1 479  200  3"     # montants, pas des années


def test_montants_coupes_recolles():
    assert E.separer(E.recoller_montants(" Produit Net Bancaire  122 316  132  725  +8,5%  10  409"))[1] == \
        [122316, 132725, 10409]
    assert E.separer(E.recoller_montants(" Coût du risque  -  2 935  -  1799  - 38,7%  1136"))[1] == [-2935, -1799, 1136]


def test_page_coupee_lue_dans_la_bonne_colonne():
    indics, _ = E.extraire([BILAN_COUPE], 2025)
    v = {i["indicateur"]: i["valeur"] for i in indics}
    assert v["credits_clientele"] == 1050803 and v["depots_clientele"] == 1626223
    assert v["total_bilan"] == 2054491 and v["produit_net_bancaire"] == 132725 and v["cout_du_risque"] == -1799
    # page normale : rien n'est recollé
    assert E.extraire(["(en millions de FCFA)  2025  2024\nRésultat net  1 200  803\n"], 2025)[0][0]["valeur"] == 1200
