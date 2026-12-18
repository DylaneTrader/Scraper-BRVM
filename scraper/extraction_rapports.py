"""
Lecture des chiffres des rapports des sociétés cotées (PDF de brvm.org)
======================================================================
Part du catalogue tenu par scraper_rapports_societes.py et, pour chaque
rapport chiffré (états financiers, rapports d'activité trimestriels et
semestriels) :

1. télécharge le PDF dans un cache local, ignoré par git
   (data/rapports_societes/pdf/<TICKER>/<fichier>.pdf) ;
2. extrait le texte page par page avec pypdf, en gardant les colonnes
   (mode « layout »), et l'enregistre dans
   data/rapports_societes/textes/<TICKER>/<fichier>.txt ; un PDF sans texte
   (scan) est noté « scan » et reste à lire par OCR ;
3. repère les indicateurs (chiffre d'affaires ou PNB, résultat net, total du
   bilan, capitaux propres, dépôts et crédits de la clientèle...) dans les
   tableaux, choisit la colonne de l'exercice du rapport, ramène les montants
   en millions de FCFA et contrôle le chiffre d'affaires et le résultat net
   annuels contre data/fondamentaux (Sikafinance).

Sorties versionnées :
  data/rapports_societes/documents.csv   un PDF par ligne (nature, pages, statut)
  data/rapports_societes/chiffres.csv    un indicateur par ligne, avec la page et
                                         le libellé d'origine
  data/rapports_societes/textes/...      texte extrait (relecture sans réseau)

Utilisation :
  python scraper/extraction_rapports.py                  # rapports nouveaux depuis 2018
  python scraper/extraction_rapports.py --depuis 2015 --max 200
  python scraper/extraction_rapports.py --ticker SNTS.sn
  python scraper/extraction_rapports.py relire           # relit les textes enregistrés, sans réseau
  python scraper/extraction_rapports.py ocr --max 20     # PDF scannés ou tableaux en images, par OCR
                                                         # (apt install tesseract-ocr tesseract-ocr-fra)
"""

from __future__ import annotations

import argparse
import csv
import functools
import io
import json
import logging
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

logging.getLogger("pypdf").setLevel(logging.ERROR)     # « Rotated text discovered » à chaque page

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "data" / "rapports_societes"
CATALOGUE = DOSSIER / "catalogue.csv"
DOCUMENTS = DOSSIER / "documents.csv"
CHIFFRES = DOSSIER / "chiffres.csv"
TEXTES = DOSSIER / "textes"
CACHE_PDF = DOSSIER / "pdf"
FONDAMENTAUX = RACINE / "data" / "fondamentaux"

COLS_DOCUMENTS = ["url", "ticker", "type", "periode", "exercice", "statut", "date_publication", "titre",
                  "nature", "pages", "pages_texte", "taille_ko", "unite", "nb_indicateurs", "traite_le", "erreur"]
COLS_CHIFFRES = ["ticker", "exercice", "periode", "indicateur", "valeur", "valeur_source", "unite_source", "controle",
                 "ecart_pct", "type", "statut", "date_publication", "page", "libelle", "url"]

TYPES_CHIFFRES = {"etats_financiers", "rapport_activite", "rapport_semestriel"}
TAILLE_MAX = 30 * 1024 * 1024          # au-delà, le PDF est un rapport annuel illustré : non lu
PAGES_MAX = 60
MIN_CARACTERES_PAGE = 150              # en dessous, la page est une image (scan)
TEXTE_PAGE_PLEINE = 2500               # au-delà, la page a ses tableaux en texte : pas d'OCR

# ---------------------------------------------------------------------------
# Indicateurs : libellés reconnus (texte sans accents, en minuscules)
# ---------------------------------------------------------------------------
# (indicateur, motif du libellé, motif exclu). Le premier tableau qui donne un
# indicateur l'emporte : c'est en général le tableau principal du rapport.
INDICATEURS: list[tuple[str, str, str | None]] = [
    ("produit_net_bancaire", r"produit net bancaire|\bpnb\b", r"variation|evolution|croissance|/|ratio|coefficient"),
    # « Ventes de marchandises » n'est qu'une partie du chiffre d'affaires SYSCOHADA (ligne XB) : non retenu.
    ("chiffre_affaires", r"chiffre d.?affaires?|\bxb\b|revenus? (total|consolide)",
     r"variation|evolution|croissance|marge|/|ratio|\btaux\b|hors|export|local|\bpar\b|segment|valeur ajoutee|"
     r"\(\s*xb"),
    ("valeur_ajoutee", r"^(xc\s+)?valeur ajoutee\b", r"\btaux\b"),
    ("excedent_brut_exploitation", r"excedent brut d.?exploitation|\bebitda\b", r"marge|\btaux\b|/"),
    ("resultat_brut_exploitation", r"resultat brut d.?exploitation", r"marge|/"),
    ("resultat_exploitation", r"resultat (net )?d.?exploitation|resultat operationnel", r"brut|marge|/|\btaux\b"),
    ("cout_du_risque", r"cout (net )?du risque", r"/|\btaux\b"),
    ("resultat_avant_impot", r"resultat (net )?avant (impots?|is\b)|resultat des activites ordinaires", r"/|\btaux\b"),
    ("resultat_net", r"resultat net|benefice net|resultat de l.?exercice|benefice ou perte|\bxi\b",
     r"hao|par action|avant|/|marge|\btaux\b|minoritaires|attribuable aux (participations|interets)|variation|evolution|"
     r"croissance|affectation|report|activites? ordinaires|d.?exploitation|financier|differes?|reclasse|"
     r"progresse|augmente|recule|diminue|hausse de|baisse de|part dans|associees|mises? en equivalence|"
     r"affecter|dividende"),
    ("total_bilan", r"^total (de l.?|general de l.?)?actif\b|^total general\b|^total bilan\b|^total du bilan\b",
     r"immobilise|circulant|courant"),
    # Bilan bancaire (plan comptable bancaire UMOA) : l'actif et le passif se terminent par une ligne « TOTAL »
    # sans autre mot. Candidat seulement : retenu comme total du bilan pour un document qui donne crédits et
    # dépôts de la clientèle, et s'il est cohérent avec eux (``recouper_total_banque``).
    # Le libellé est comparé sans ses espaces (« TOTA L », « TOTAL A CTIF S » des PDF mal découpés) :
    # ``TOTAL_BANQUE``.
    ("total_bilan_banque", r"^total$", None),
    ("capitaux_propres", r"total capitaux propres|capitaux propres (et ressources assimilees|totaux|part du groupe)|"
                         r"^capitaux propres$|^fonds propres\b|^\w{0,2}\s*capitaux propres\b",
     r"/|ratio|variation|rentabilite|\btaux\b|retour|minoritaires|flux|tableau"),
    ("depots_clientele", r"dettes a l.?egard de la clientele|depots (de la )?clientele|ressources clientele",
     r"/|ratio|\btaux\b"),
    ("credits_clientele", r"creances sur la clientele|credits? (nets? )?(a|sur) la clientele|"
                          r"encours (de )?credits?|prets et creances sur la clientele",
     r"/|ratio|\btaux\b|provision|douteu"),
    ("dettes_financieres", r"^(da\s+)?emprunts (et|&) dettes financieres|dettes financieres et ressources assimilees|"
                           r"^emprunt$|^[#*\W]*dettes financieres$",
     r"/|ratio|autres|courant"),
    # Bilan IFRS ou SYSCOHADA révisé en deux lignes : la dette financière est leur somme (lecture_donnees).
    ("dettes_fin_non_courantes", r"^(emprunts et )?dettes financieres non courant|^passifs financiers non courant",
     r"/|ratio|autres"),
    ("dettes_fin_courantes", r"^(emprunts et )?dettes financieres courant|^passifs financiers courant",
     r"/|ratio|autres|non courant"),
    # Pour le DCF et la dette nette : impôt, amortissements, flux de trésorerie (TFT SYSCOHADA ou IFRS),
    # investissements et trésorerie du bilan.
    ("impot_resultat", r"^(rs\s+)?impots? sur (le |les )?(resultat|benefices?)|^impot sur les societes|"
                       r"^(charge d.?)?impots? (exigibles?|sur le resultat)",
     r"avant|differes?|/|\btaux\b|apres|retenue"),
    ("dotations_amortissements", r"^(rl\s+)?dotations? aux amortissements|^amortissements et (depreciations|provisions)",
     r"reprises?|/|cumul|hao|financier"),
    ("capacite_autofinancement", r"capacite d.?autofinancement", r"/|\btaux\b|ratio"),
    ("flux_tresorerie_operationnel",
     r"flux (nets? )?de tresorerie (net )?(provenant|lies?|genere|issus?|degage)s? (des |de l.?|par l.?|aux |par les )?"
     r"(activites? |operations )?(operationnel|d.?exploitation|activite)|^(zb\s+)?flux de tresorerie des activites operationnelles|"
     r"^tresorerie generee par les activites d.?exploitation",
     r"/|investissement|financement"),
    ("flux_investissement",
     r"flux (nets? )?de tresorerie (net )?(provenant|lies?|issus?|affecte)s? (des |aux |par les )?"
     r"(activites? |operations )?d.?investissement|^(zc\s+)?flux de tresorerie des activites d.?investissement|"
     r"^tresorerie generee par les (activites|operations) d.?investissement",
     r"/|financement|operationnel"),
    ("acquisitions_immo_corporelles", r"acquisitions? (d.?|des )?immobilisations corporelles(?! et)|"
                                      r"^(fg\s+)?decaissements lies aux acquisitions d.?immobilisations corporelles",
     r"/|cessions?|financees?"),
    ("acquisitions_immo_incorporelles", r"acquisitions? (d.?|des )?immobilisations incorporelles(?! et)|"
                                        r"^(ff\s+)?decaissements lies aux acquisitions d.?immobilisations incorporelles",
     r"/|cessions?"),
    ("acquisitions_immobilisations", r"acquisitions? (d.?|des )?immobilisations corporelles et incorporelles|"
                                     r"investissements? corporels? et incorporels?|\be?capex\b",
     r"/|cessions?|\btaux\b|ratio|%"),
    # Bilan et compte de résultat détaillés : créances clients, titres de placement et revenus financiers
    # (filtres de conformité charia : créances et liquidités face à la capitalisation, part des revenus
    # financiers dans le chiffre d'affaires).
    ("creances_clients", r"^(bi\s+)?clients?$|^(bi\s+)?clients? et comptes rattaches|^creances clients|"
                         r"^clients? et autres debiteurs|^creances commerciales",
     r"avances|recues|douteu|/|ratio|\btaux\b|delai|produits? constates|chiffre|variation"),
    # Bilan SYSCOHADA simplifié : clients et autres créances en une ligne (majorant des créances clients).
    ("creances_emplois_assimiles", r"^(bg\s+)?creances et emplois assimiles", r"variation|/|ratio"),
    ("titres_placement", r"^(bq\s+)?titres de placement|^valeurs mobilieres de placement",
     r"/|provisions?|depreciations?|cessions?|acquisitions?|variation|revenus?|produits?"),
    ("revenus_financiers", r"^(tk\s+)?revenus financiers( et produits assimiles)?$|"
                           r"^(tk\s+)?revenus financiers et produits assimiles|^produits financiers$|"
                           r"^interets et produits assimiles",
     r"/|net|charges?|frais|\btaux\b|resultat"),
    ("tresorerie_actif", r"^(total )?(bt\s+)?tresorerie ?.? ?actif|^(total )?tresorerie et equivalents de tresorerie$|"
                         r"^disponibilites$|^disponibilites et quasi.?disponibilites|^caisse,? banques?",
     r"nette|passif|variation|flux|debut|\bfin\b|ouvert|cloture|1er|31|centrale"),
    ("tresorerie_passif", r"^(total )?(dt\s+)?tresorerie ?.? ?passif|^banques,? (decouverts|credits de tresorerie)|"
                          r"concours bancaires courants",
     r"/|variation|nette|actif"),
]

# ---------------------------------------------------------------------------
# Texte et nombres
# ---------------------------------------------------------------------------

def normaliser(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return t.replace("’", "'").replace("\xa0", " ").lower()


_NOMBRE = re.compile(r"^\(?[-–−]?\s?\d{1,3}(?:[ . ]\d{3})*(?:,\d+)?\)?\s?[-–−]?$|^\(?[-–−]?\d+(?:,\d+)?\)?[-–−]?$"
                     r"|^\(?[-–−]?\d{1,3}(?:,\d{3}){2,}\)?[-–−]?$")     # « 66,402,585,487 » (milliers à l'anglaise)
_TIRET = re.compile(r"^[-–−]+$")


def nombre(cellule: str) -> float | None:
    """'1 157 419' -> 1157419 ; '19 536-' ou '(19 536)' -> -19536 ; '12,5' -> 12.5."""
    c = cellule.strip().replace(" ", " ")
    negatif = c.startswith("(") and c.endswith(")") or c.endswith(("-", "–", "−")) or c.startswith(("-", "–", "−"))
    c = c.strip("()-–− ")
    if not c:
        return None
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", c):       # séparateur de milliers « . »
        c = c.replace(".", "")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3}){2,}", c):   # séparateur de milliers « , » (au moins deux groupes)
        c = c.replace(",", "")
    c = c.replace(" ", "").replace(",", ".")
    try:
        v = float(c)
    except ValueError:
        return None
    return -v if negatif else v


def cellules(ligne: str) -> list[str]:
    """Découpe une ligne du texte « layout » en cellules (séparées par 2 espaces ou plus)."""
    return [c.strip() for c in re.split(r"\s{2,}|\t", ligne.strip()) if c.strip()]


def separer(ligne: str) -> tuple[str, list[float | None]]:
    """Libellé et montants d'une ligne de tableau. Les pourcentages sont écartés."""
    libelle, montants = [], []
    for c in cellules(ligne):
        if "%" in c:
            continue
        if _TIRET.match(c):
            if libelle:
                montants.append(None)
            continue
        if _NOMBRE.match(c) and libelle:
            montants.append(nombre(c))
            continue
        if libelle and sum(ch.isdigit() for ch in c) >= max(3, len(c.replace(" ", "")) // 2):
            montants.append(None)     # « 258 69 1 309 », « t t74 537 800 » : chiffres mal reconnus
            continue
        if montants:          # texte après des montants : commentaire, on s'arrête
            break
        libelle.append(c)
    return " ".join(libelle), montants


def segments(ligne: str) -> list[tuple[str, list[float | None]]]:
    """Libellés et montants d'une ligne qui porte deux tableaux côte à côte (actif à gauche, passif à droite,
    ou compte de résultat et hors bilan) : [(libellé, montants), ...].

    Le premier segment est celui de ``separer``. Un segment suivant n'est retenu que s'il a autant de cases
    de montants que le premier (même mise en page de colonnes), dont un au moins lisible, et si le premier en
    a au moins deux : un commentaire qui suit les montants (« Dans cet environnement, la banque affiche un total bilan
    de 3 769 ») n'est pas un second tableau.
    """
    out: list[tuple[str, list[float | None]]] = []
    libelle: list[str] = []
    montants: list[float | None] = []
    for c in cellules(ligne):
        if "%" in c:
            continue
        if _TIRET.match(c):
            if libelle:
                montants.append(None)
            continue
        if _NOMBRE.match(c) and libelle:
            montants.append(nombre(c))
            continue
        if libelle and sum(ch.isdigit() for ch in c) >= max(3, len(c.replace(" ", "")) // 2):
            montants.append(None)
            continue
        if montants:
            out.append((" ".join(libelle), montants))
            libelle, montants = [], []
        libelle.append(c)
    if libelle or montants:
        out.append((" ".join(libelle), montants))
    if not out:
        return [("", [])]
    premier = out[0]
    if len(premier[1]) < 2:
        return [premier]          # un état financier côte à côte a au moins deux colonnes (N et N-1)
    return [premier] + [s for s in out[1:] if len(s[1]) == len(premier[1]) and any(m is not None for m in s[1])]


_ANNEE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
# Ligne « total » d'un bilan, libellé sans espaces : total, total actif / passif, total général, total bilan.
TOTAL_BANQUE = re.compile(r"total(general)?(de(l.?|s)?|du)?(actifs?|passifs?|bilan)?")
_MOIS = (r"(?:janv?\w*|fevr?\w*|feb\w*|mars?|avr\w*|apr\w*|mai|may|juin|june?|juil\w*|july?|aout|aug\w*|"
         r"sept?\w*|oct\w*|nov\w*|dec\w*)")
# « 31/12/24 » ou un mois puis deux chiffres (« Dec.-24 », « sept-25 ») ; pas « Abidjan 01 »
_ANNEE_COURTE = re.compile(r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-]|" + _MOIS + r"\.?\s*[ .'-]\s*)(\d{2})\b")


_ANNEE_COUPEE = re.compile(r"(?<!\d)(20[0-3])\s{1,3}(\d)(?!\d)")


def recoller_annees(ligne: str) -> str:
    """« Déc  202  4  Déc  202 5 » (texte d'un PDF aux caractères espacés) -> « Déc  2024  Déc  2025 ».

    Seulement sur une ligne d'en-tête : au moins deux années coupées et aucun autre nombre que des années, pour
    ne pas prendre « 200  1 479 » (montants) pour 2001."""
    if len(_ANNEE_COUPEE.findall(ligne)) < 2:
        return ligne
    recolle = _ANNEE_COUPEE.sub(r"\1\2", ligne)
    nombres = re.findall(r"\d+", recolle)
    return recolle if all(len(x) == 4 and 1990 <= int(x) <= 2035 for x in nombres) else ligne


def page_coupee(texte: str) -> bool:
    """Page dont un en-tête de tableau a ses années coupées : ses montants le sont souvent aussi."""
    return any(recoller_annees(l) != l for l in texte.splitlines())


def recoller_montants(ligne: str) -> str:
    """Montants coupés par des espaces en trop (page de ``page_coupee``) : « 1 050  803 » -> « 1 050 803 »,
    « 2 05 4  491 » -> « 2054491 », « 132  725 » -> « 132 725 ». Lue de droite à gauche, une cellule de trois
    chiffres exactement qui suit un montant en est la fin."""
    cel = [c.strip() for c in re.split(r"\s{2,}|\t", ligne.strip()) if c.strip()]
    for k, c in enumerate(cel):
        if re.fullmatch(r"\d[\d ]*\d", c) and not _NOMBRE.match(c) and sum(ch.isdigit() for ch in c) >= 4:
            cel[k] = c.replace(" ", "")
    signes: list[str] = []          # « -  2 935 » : signe détaché du montant
    for c in cel:
        if signes and _TIRET.match(signes[-1]) and re.fullmatch(r"\d[\d ]*", c) and len(signes) > 1:
            signes[-1] = "-" + c
        else:
            signes.append(c)
    cel = signes
    out: list[str] = []
    k = len(cel) - 1
    while k >= 0:
        c = cel[k]
        if k > 0 and re.fullmatch(r"\d{3}", c) and re.fullmatch(r"\(?[-–−]?\s?[\d ]*\d", cel[k - 1]):
            fusion = cel[k - 1] + " " + c
            out.append(fusion if _NOMBRE.match(fusion) else fusion.replace(" ", ""))
            k -= 2
            continue
        out.append(c)
        k -= 1
    return "  ".join(reversed(out))


def annees_entete(ligne: str) -> list[int]:
    """Années d'une ligne d'en-tête de colonnes ('31/12/2023  31/12/2024', 'Exercice 2025  Exercice 2024', 'sept-25')."""
    n = normaliser(recoller_annees(ligne))
    annees = [int(a) for a in _ANNEE.findall(n)]
    if len(annees) < 2:
        # « fixe  64 503 » n'est pas une année : années courtes plausibles seulement (jusqu'à l'an prochain)
        courtes = [2000 + int(a) for a in _ANNEE_COURTE.findall(n) if 2000 + int(a) <= date.today().year + 1]
        if len(courtes) >= 2:
            annees = courtes
    return annees


def unite(texte: str) -> str:
    """Unité des montants annoncée dans le texte : 'millions', 'milliers', 'milliards', 'fcfa' ou ''."""
    n = normaliser(texte)
    # sans \b après les mots : l'OCR colle les mots (« enmillionsdefcfa »)
    m = re.search(r"(?:en|montants?\s*en|chiffres\s*en|\()\s*(millions?|milliers?|milliards?|"
                  r"(?:mds|mrds?|k\s?f\s?cfa|m\s?f\s?cfa|kfcfa|mfcfa|m\s?xof|k\s?xof|f\s?cfa|fcfa|xof|francs cfa)\b)", n)
    if not m:
        return ""
    u = m.group(1).replace(" ", "")
    if u.startswith(("million", "mfcfa", "mxof")):
        return "millions"
    if u.startswith(("millier", "kfcfa", "kxof")):
        return "milliers"
    if u.startswith(("milliard", "md", "mrd")):
        return "milliards"
    return "fcfa"


FACTEUR = {"millions": 1.0, "milliers": 1e-3, "milliards": 1e3, "fcfa": 1e-6}

# Un zéro n'est plausible que pour ces postes ; ailleurs c'est une case vide ou mal lue.
ZERO_POSSIBLE = {"dettes_financieres", "dettes_fin_non_courantes", "dettes_fin_courantes", "tresorerie_passif",
                 "cout_du_risque"}

# Motifs compilés ; une espace du motif accepte zéro ou plusieurs espaces (texte OCR aux mots collés).
_INDICATEURS = [(nom, re.compile(m.replace(" ", r"\s*")), re.compile(e.replace(" ", r"\s*")) if e else None)
                for nom, m, e in INDICATEURS]


# ---------------------------------------------------------------------------
# Lecture d'un rapport
# ---------------------------------------------------------------------------

def colonne_exercice(annees: list[int], exercice: int, n_montants: int) -> int | None:
    """Index de la colonne de l'exercice voulu ; None si l'en-tête ne permet pas de le dire."""
    if exercice in annees:
        i = annees.index(exercice)
        return i if i < n_montants else None
    return None


def extraire(pages: list[str], exercice: int, exercice_rapport: int | None = None) -> tuple[list[dict], str]:
    """Indicateurs trouvés dans les pages (texte « layout ») d'un rapport, montants bruts.

    Renvoie ([{indicateur, valeur, page, libelle, colonne}], unité du document).
    La colonne est choisie par l'en-tête le plus proche au-dessus de la ligne ; sans en-tête lisible,
    la première colonne de montants est retenue (convention la plus fréquente : exercice courant d'abord).
    """
    trouves: dict[str, dict] = {}
    unite_doc = ""
    for no_page, texte in enumerate(pages, 1):
        unite_page = unite(texte) or unite_doc
        unite_doc = unite_doc or unite_page
        annees: list[int] = []
        colonne_note = False
        note_au_dessus = False      # ligne « Note » juste au-dessus de l'en-tête des années
        entete_ouvert = False       # en-tête sur plusieurs lignes (« Juin 2026 Juin 2025 » puis « (6 mois) Juin 2025) »)
        coupee = page_coupee(texte)
        for ligne in texte.splitlines():
            if not ligne.strip():
                continue
            if coupee and recoller_annees(ligne) == ligne:
                ligne = recoller_montants(ligne)
            u = unite(ligne)
            if u:
                unite_page = u
            a = annees_entete(ligne)
            if not a and re.search(r"exercice\s*n\b", normaliser(ligne)) and re.search(r"\bn\s*-\s*1\b", normaliser(ligne)) \
                    and not separer(ligne)[1]:
                n = exercice_rapport or exercice     # « Exercice N  Exercice N-1 » : N est l'exercice du rapport
                a = [n, n - 1]
            if len(a) >= 2 or (entete_ouvert and a and not separer(ligne)[1]):
                if not (entete_ouvert and exercice in annees and exercice not in a):
                    annees = a if len(a) >= 2 else annees
                if not entete_ouvert:
                    colonne_note = note_au_dessus
                colonne_note = colonne_note or bool(re.search(r"\bnotes?\b", normaliser(ligne)))
                entete_ouvert, note_au_dessus = True, False
                continue
            note_au_dessus = False
            if not entete_ouvert and re.search(r"\bnotes?\b", normaliser(ligne)) and not separer(ligne)[1]:
                colonne_note = note_au_dessus = True   # « REF  LIBELLES  Note » sur la ligne au-dessus des années
            entete_ouvert = False
            if re.search(r"\byoy\b", normaliser(ligne)):
                continue            # chiffres clés d'une présentation (« Clients 22 506 307 +8,6% YoY ») : pas un tableau
            for libelle, montants in segments(ligne):
                _retenir(trouves, libelle, montants, annees, exercice, colonne_note, no_page, unite_page)
    for i in extraire_commentaire(pages):
        t = trouves.get(i["indicateur"])
        if t is None or not (t.get("unite") or unite_doc):     # tableau sans unité : le commentaire la donne
            trouves[i["indicateur"]] = i
    out = []
    for v in trouves.values():
        out += v if isinstance(v, list) else [v]
    return out, unite_doc


def _retenir(trouves: dict, libelle: str, montants: list, annees: list[int], exercice: int, colonne_note: bool,
             no_page: int, unite_page: str) -> None:
    """Retient l'indicateur d'un segment de ligne (libellé et montants), s'il est reconnu et pas encore trouvé."""
    if not montants or montants[0] is None and all(m is None for m in montants):
        return
    lib = normaliser(libelle)
    lib = re.sub(r"^[\divx]{1,4}[\s.)-]+(?=[a-z])", "", lib).strip()   # numéro de poste
    lib = re.sub(r"(?<=[a-z])\s+\d{1,2}(\s?[.,]\s?\d{1,2})*$", "", lib)     # renvoi à une note (« 6.1 »)
    if len(lib) < 3 or len(lib) > 140 or _PROSE.search(lib):
        return                    # phrase du commentaire, pas une ligne de tableau
    for nom, motif, exclu in _INDICATEURS:
        if nom == "total_bilan_banque":
            compact = re.sub(r"[\s'’.]", "", lib)
            compact = re.sub(r"^(?:[a-z]{0,4}_?[\d\[\]/|]+)+", "", compact)   # code de poste (« E90 », « RBA_0150[15 »)
            if not TOTAL_BANQUE.fullmatch(compact):
                continue
        elif nom in trouves or not motif.search(lib) or (exclu and exclu.search(lib)):
            continue
        # colonne « Note » (petit entier) en tête, annoncée par l'en-tête du tableau
        if colonne_note and len(montants) > max(len(annees), 2) and montants[0] is not None \
                and float(montants[0]).is_integer() and 0 < abs(montants[0]) < 60:
            montants = montants[1:]
        # renvoi à une note sans en-tête « Note » (« BI Clients  7  2 806 521  1 549 727 ») : petit entier
        # suivi d'au moins deux montants d'un autre ordre de grandeur
        if len(montants) > max(len(annees), 2) and montants[0] is not None and float(montants[0]).is_integer() \
                and 0 < abs(montants[0]) < 60 and all(m is None or abs(m) >= 1000 for m in montants[1:]) \
                and any(m is not None for m in montants[1:]):
            montants = montants[1:]
        col = colonne_exercice(annees, exercice, len(montants))
        ordre = "entete"
        if col is None:
            if annees and exercice not in annees:
                continue            # tableau d'un autre exercice
            col, ordre = 0, "suppose"
        v = montants[col]
        if v is None or (v == 0 and nom not in ZERO_POSSIBLE) or (1990 <= v <= 2035 and v.is_integer()):
            continue          # case vide, ou année prise pour un montant (« 2021 »)
        trouve = {"indicateur": nom, "valeur": v, "page": no_page, "libelle": libelle[:120],
                  "colonne": ordre, "unite": unite_page}
        if nom == "total_bilan_banque":
            # plusieurs candidats (chiffres clés, actif, passif) : le premier recoupé l'emporte ; colonne de
            # l'exercice précédent gardée quand l'en-tête la donne
            cp = colonne_exercice(annees, exercice - 1, len(montants)) if ordre == "entete" else None
            trouve["valeur_prec"] = montants[cp] if cp is not None else None
            trouves.setdefault(nom, []).append(trouve)
        else:
            trouves[nom] = trouve
        break


_PROSE = re.compile(r"\b(ressort|realise|s.etablit|s.eleve|atteint|affiche|contre|est de|soit|passe de|en hausse|en baisse)\b"
                    r"|^[•▪●]|:\s*\w+[^:]*\bde$")

# Commentaire de la direction : « les dépôts de la clientèle s'établissent à 996 279 MXOF ». Lu en dernier
# recours, quand le tableau est une image ; seul un montant suivi de son unité est retenu.
INDICATEURS_COMMENTAIRE = {"chiffre_affaires", "produit_net_bancaire", "resultat_net", "resultat_avant_impot",
                           "resultat_exploitation", "depots_clientele", "credits_clientele", "total_bilan",
                           "excedent_brut_exploitation", "capitaux_propres"}
_MONTANT_UNITE = re.compile(
    r"(-?\d{1,3}(?:[ . ]\d{3})+(?:,\d+)?|-?\d+(?:,\d+)?)\s*"
    r"(mxof|mfcfa|m\s?f\s?cfa|millions?\s*(?:de\s*)?(?:f\s?cfa|xof|francs)|milliards?\s*(?:de\s*)?(?:f\s?cfa|xof|francs)?|"
    r"mds|mrds?|f\s?cfa|fcfa|xof)\b")


def extraire_commentaire(pages: list[str]) -> list[dict]:
    trouves: dict[str, dict] = {}
    for no_page, texte in enumerate(pages, 1):
        prose = normaliser(re.sub(r"\s+", " ", texte))
        for phrase in re.split(r"(?<=[a-z\)])\.\s|;\s|\s[•▪]\s", prose):
            for nom, motif, exclu in _INDICATEURS:
                if nom in trouves or nom not in INDICATEURS_COMMENTAIRE:
                    continue
                for m in motif.finditer(phrase):
                    suite = phrase[m.end():m.end() + 160]
                    n = _MONTANT_UNITE.search(suite)
                    if not n or "%" in suite[:n.start()] or re.search(r"\d", suite[:n.start()]):
                        continue                   # premier nombre rencontré : un pourcentage, une date...
                    if re.search(r"progress|hausse|baisse|augment|recul|diminu|variation|ecart|de plus|de moins|"
                                 r"amelior|degrad|repli|passant|passe de", suite[:n.start()]):
                        continue                   # montant d'une variation, pas du niveau
                    if exclu and exclu.search(phrase[max(0, m.start() - 30):m.end() + n.start()]):
                        continue
                    break
                else:
                    continue
                u = n.group(2).replace(" ", "")
                unite_m = "milliards" if u.startswith(("milliard", "md", "mrd")) else \
                          "fcfa" if u in ("fcfa", "xof") else "millions"
                v = nombre(n.group(1))
                avant = suite[:n.start()]
                if v is not None and v > 0 and (re.search(r"(\(-\)|[-–−])\s*$", avant)
                                                or re.search(r"\b(perte|deficit)", avant)):
                    v = -v                         # « (-) 864 millions », « à – 354 millions », « perte de 1,2 Md »
                if v is None:
                    continue
                trouves[nom] = {"indicateur": nom, "valeur": v, "page": no_page,
                                "libelle": phrase[max(0, m.start() - 20):m.end() + n.end()][:120],
                                "colonne": "commentaire", "unite": unite_m}
    return list(trouves.values())


# ---------------------------------------------------------------------------
# Contrôle contre data/fondamentaux (Sikafinance, millions de FCFA)
# ---------------------------------------------------------------------------

def reference_sika(ticker: str) -> dict[str, dict[int, float]]:
    chemin = FONDAMENTAUX / f"{ticker.replace('.', '_', 1)}_fondamentaux.json"
    if not chemin.exists():
        return {}
    m = json.loads(chemin.read_text(encoding="utf-8")).get("metrics", {})
    out: dict[str, dict[int, float]] = {}
    for cle, nom in (("Chiffre d'affaires", "ca"), ("Résultat net", "rn")):
        for an, v in (m.get(cle) or {}).items():
            x = nombre(str(v))
            if x is not None and an.isdigit():
                out.setdefault(nom, {})[int(an)] = x
    return out


# Sociétés qui publient dans une autre monnaie : montants gardés tels quels, non convertis.
DEVISE_ETRANGERE = {"ETIT.tg": "USD"}       # Ecobank Transnational : milliers de dollars
TOLERANCE = 2.0               # % d'écart toléré contre Sikafinance (arrondis, retraitements mineurs)
TOLERANCE_COMMENTAIRE = 5.0   # montants du commentaire, arrondis (« 3,6 milliards »)
FCFA_SUR = 1e10               # au-delà, un montant lu en millions (ou sans unité) est en FCFA ; en milliers, les plus
                              # gros postes de la cote restent sous 4e9 (bilan d'une grande banque)
MILLIONS_MAX = 1e8            # en millions, aucun poste n'atteint 1e8 (100 000 milliards) : unité fausse
VALEUR_MAX = 1e7              # millions de FCFA (10 000 milliards) : aucun poste d'une société cotée ne l'atteint
ECHELLE_MAX = 50              # un poste de bilan reste sous 50 fois le chiffre d'affaires (ou PNB) de la société,
ECHELLE_FLUX = 5              # un résultat ou un flux sous 5 fois
POSTES_DE_BILAN = {"total_bilan", "capitaux_propres", "depots_clientele", "credits_clientele", "creances_clients",
                   "creances_emplois_assimiles",
                   "titres_placement", "dettes_fin_non_courantes", "dettes_fin_courantes",
                   "dettes_financieres", "tresorerie_actif", "tresorerie_passif"}


def _cle_ref(indic: str) -> str | None:
    return "rn" if indic == "resultat_net" else            "ca" if indic in ("chiffre_affaires", "produit_net_bancaire") else None


def calibrer(indics: list[dict], ref: dict, exercice: int, unite_doc: str,
             periode: str = "A") -> tuple[float | None, str]:
    """Facteur vers les millions de FCFA et son origine :

    1. comptes annuels : unité qui fait concorder à 2 % le CA (ou PNB) et le résultat net avec Sikafinance ;
    2. unité annoncée par le document ;
    3. à défaut, ordre de grandeur : CA ou PNB comparé à celui de l'exercice (ou du précédent) chez
       Sikafinance, entre la moitié et le double pour un exercice, entre 8 % et 150 % pour un cumul infra-annuel.
    """
    annuel = periode in ("A", "T4")
    tableau = [i for i in indics if i.get("colonne") != "commentaire" and i["valeur"]]
    if annuel:
        paires = [ref[c][exercice] / i["valeur"] for i in tableau
                  if (c := _cle_ref(i["indicateur"])) and exercice in ref.get(c, {})]
        for f in (1.0, 1e-3, 1e3, 1e-6):
            if paires and all(abs(p / f - 1) < TOLERANCE / 100 for p in paires):
                return f, "deduite"
    if unite_doc:
        return FACTEUR[unite_doc], "annoncee"
    bas, haut = (0.5, 2.0) if annuel else (0.08, 1.5)
    for i in tableau:
        if _cle_ref(i["indicateur"]) != "ca" or i["valeur"] <= 0:
            continue
        r = ref.get("ca", {}).get(exercice) or ref.get("ca", {}).get(exercice - 1)
        if not r:
            continue
        possibles = [f for f in (1.0, 1e-3, 1e3, 1e-6) if bas <= i["valeur"] * f / r <= haut]
        if len(possibles) == 1:
            return possibles[0], "ordre_de_grandeur"
    return None, ""


def facteur_propre(i: dict, ref: dict, exercice: int) -> float | None:
    """Unité d'un seul chiffre annuel quand elle le fait concorder avec Sikafinance (tableau d'une autre unité)."""
    c = _cle_ref(i["indicateur"])
    r = ref.get(c, {}).get(exercice) if c else None
    if not r or not i["valeur"]:
        return None
    for f in (1.0, 1e-3, 1e3, 1e-6):
        if abs(r / (i["valeur"] * f) - 1) < TOLERANCE / 100:
            return f
    return None


def controler(indic: str, valeur_m: float, ref: dict, exercice: int, periode: str,
              tolerance: float = TOLERANCE) -> tuple[str, str]:
    """('concordant' | 'ecart' | 'non_controle', écart en %)."""
    if periode not in ("A", "T4"):
        return "non_controle", ""
    cle = _cle_ref(indic)
    if not cle or exercice not in ref.get(cle, {}):
        return "non_controle", ""
    r = ref[cle][exercice]
    if not r:
        return "non_controle", ""
    ecart = (valeur_m - r) / abs(r) * 100
    return ("concordant" if abs(ecart) <= tolerance else "ecart"), f"{ecart:.2f}"


def chiffres_du_document(doc: dict, pages: list[str]) -> tuple[list[dict], str]:
    """Lignes de chiffres.csv pour un document dont le texte est connu."""
    try:
        exercice = int(doc["exercice"])
    except (TypeError, ValueError):
        return [], ""
    if doc["periode"] in ("A", "T4") and str(doc.get("date_publication") or "9999") <= f"{exercice}-12-31":
        return [], ""           # comptes annuels publiés avant la clôture : exercice mal rattaché au catalogue
    rapport = doc.get("_exercice_rapport")
    indics, unite_doc = extraire(pages, exercice, int(rapport) if rapport else None)
    indics = total_banque_candidat(indics)
    if not indics:
        return [], unite_doc
    ref = reference_sika(doc["ticker"])
    devise = DEVISE_ETRANGERE.get(doc["ticker"])
    echelle = max((abs(v) for v in ref.get("ca", {}).values()), default=0)
    facteur, origine = calibrer(indics, ref, exercice, unite_doc, doc["periode"])
    noms = {v: k for k, v in FACTEUR.items()}
    lignes = []
    for i in indics:
        f, orig = facteur, origine
        commentaire = i.get("colonne") == "commentaire"
        if commentaire or (i.get("unite") and i["unite"] != unite_doc and origine != "deduite"):
            f, orig = FACTEUR[i["unite"]], "annoncee"
        if doc["periode"] in ("A", "T4") and not commentaire and not devise:
            fp = facteur_propre(i, ref, exercice)
            if fp is not None and fp != f:
                f, orig = fp, "deduite"
        if f in (None, 1.0, 1e3) and abs(i["valeur"]) >= FCFA_SUR:
            f, orig = 1e-6, "ordre_de_grandeur"           # montant écrit en FCFA
        elif f in (1.0, 1e3) and abs(i["valeur"]) >= MILLIONS_MAX:
            f = None                                      # milliers ou FCFA : impossible à trancher
        if f is not None and abs(i["valeur"] * f) > VALEUR_MAX:
            f = None                                      # plus que le bilan de toute la cote : unité fausse
        plafond = (ECHELLE_MAX if i["indicateur"] in POSTES_DE_BILAN else ECHELLE_FLUX) * echelle
        if f is not None and echelle and abs(i["valeur"] * f) > plafond:
            # au-delà de l'échelle de la société (chiffre d'affaires ou PNB connu) : unité lue trop grande
            f = f / 1000 if abs(i["valeur"] * f / 1000) <= plafond else None
            orig = "ordre_de_grandeur"
        if devise:
            valeur, unite_src, ctrl, ecart = "", f"{noms.get(f, '')} {devise}".strip(), "devise_etrangere", ""
        elif f is None:
            valeur, unite_src, ctrl, ecart = "", "inconnue", "unite_inconnue", ""
        else:
            valeur = round(i["valeur"] * f, 3)
            unite_src = noms.get(f, "") + {"deduite": " (deduite)", "ordre_de_grandeur": " (ordre de grandeur)"}.get(orig, "")
            ctrl, ecart = controler(i["indicateur"], valeur, ref, exercice, doc["periode"],
                                    TOLERANCE_COMMENTAIRE if commentaire else TOLERANCE)
        if i["colonne"] == "suppose" and ctrl == "non_controle":
            ctrl = "colonne_supposee"
        lignes.append({"ticker": doc["ticker"], "exercice": exercice, "periode": doc["periode"],
                       "indicateur": i["indicateur"], "valeur": valeur, "valeur_source": i["valeur"],
                       "unite_source": unite_src.strip(), "controle": ctrl, "ecart_pct": ecart,
                       "type": doc["type"], "statut": doc.get("statut", ""),
                       "date_publication": doc["date_publication"], "page": i["page"],
                       "libelle": i["libelle"], "url": doc["url"]})
        if i.get("total_banque"):
            lignes[-1]["_total_banque"] = True
            if i.get("valeur_prec") is not None and valeur not in ("", None):
                lignes[-1]["_valeur_prec"] = abs(i["valeur_prec"] * f)
                lignes[-1]["_prec_source"] = i["valeur_prec"]
    return recouper_total_banque(lignes), unite_doc


BANQUE_CREDITS = (0.15, 0.95)       # crédits à la clientèle / total du bilan d'une banque
BANQUE_DEPOTS = (0.30, 0.95)        # dépôts de la clientèle / total du bilan
BANQUE_FONDS_PROPRES = (0.02, 0.35)  # capitaux propres / total du bilan
BANQUE_VARIATION = (0.6, 1.5)       # total de N face à N-1 (colonne comparative du même tableau)
SUFFIXE_COMPARATIF = " (colonne de l'exercice précédent)"   # marque le total de N-1 lu dans le rapport de N


def est_comparatif(c: dict) -> bool:
    return str(c.get("libelle", "")).endswith(SUFFIXE_COMPARATIF)


def total_banque_candidat(indics: list[dict]) -> list[dict]:
    """Lignes « TOTAL » d'un bilan bancaire : candidates au total du bilan quand le document donne les crédits
    ou les dépôts de la clientèle ; écartées sinon."""
    noms = {i["indicateur"] for i in indics}
    banque = bool(noms & {"credits_clientele", "depots_clientele"})
    return [i if i["indicateur"] != "total_bilan_banque" else {**i, "indicateur": "total_bilan", "total_banque": True}
            for i in indics if i["indicateur"] != "total_bilan_banque" or banque]


def _recoupe(total: float, postes: dict) -> bool:
    if total <= 0 or "credits_clientele" not in postes or "depots_clientele" not in postes:
        return False
    for poste, (bas, haut) in (("credits_clientele", BANQUE_CREDITS), ("depots_clientele", BANQUE_DEPOTS),
                               ("capitaux_propres", BANQUE_FONDS_PROPRES)):
        if poste in postes and not bas <= postes[poste] / total <= haut:
            return False
    return True


def recouper_total_banque(lignes: list[dict]) -> list[dict]:
    """Total du bilan d'une banque lu sur une ligne « TOTAL » (candidats de ``total_banque_candidat``).

    Ignoré si le document donne déjà un total du bilan lisible. Sinon le premier candidat recoupé par la
    structure du bilan bancaire du même document est gardé (« bilan_recoupe ») : crédits et dépôts de la
    clientèle lus, entre 15 et 95 % (crédits) et 30 et 95 % (dépôts) du total, capitaux propres (s'ils sont
    lus) entre 2 et 35 %. Il remplace alors un total lu ailleurs dans le document mais vidé (unité
    inconnue). Aucun candidat recoupé : le premier reste, vidé (« bilan_non_recoupe »), sauf si le document a
    déjà sa ligne de total du bilan.
    Comptes annuels : la colonne de l'exercice précédent du même tableau donne aussi le total de N-1
    (« bilan_recoupe_comparatif »), s'il reste entre 60 % et 150 % de celui de N."""
    autres = [l for l in lignes if not l.get("_total_banque")]
    candidats = [l for l in lignes if l.get("_total_banque")]
    deja = {l["exercice"] for l in autres if l["indicateur"] == "total_bilan" and l["valeur"] not in ("", None)}
    vides = {l["exercice"] for l in autres if l["indicateur"] == "total_bilan" and l["valeur"] in ("", None)}
    garde = []
    for ex in dict.fromkeys(l["exercice"] for l in candidats):
        if ex in deja:
            continue
        postes = {x["indicateur"]: abs(float(x["valeur"])) for x in autres
                  if x["exercice"] == ex and x["valeur"] not in ("", None)}
        cands = [l for l in candidats if l["exercice"] == ex]
        bon = next((l for l in cands if l["valeur"] not in ("", None) and _recoupe(abs(float(l["valeur"])), postes)),
                   None)
        if bon is None:
            if ex not in vides:
                l = cands[0]
                l["valeur"], l["controle"] = "", "bilan_non_recoupe"
                garde.append(l)
            continue
        if ex in vides:          # total lu ailleurs dans le document mais vidé : remplacé par le total recoupé
            autres = [l for l in autres if not (l["indicateur"] == "total_bilan" and l["exercice"] == ex)]
        bon["controle"] = "bilan_recoupe"
        garde.append(bon)
        prec = bon.get("_valeur_prec")
        if bon["periode"] == "A" and prec is not None and \
                BANQUE_VARIATION[0] <= prec / abs(float(bon["valeur"])) <= BANQUE_VARIATION[1]:
            garde.append({**bon, "exercice": ex - 1, "valeur": round(prec, 3), "valeur_source": bon["_prec_source"],
                          "controle": "bilan_recoupe_comparatif", "page": bon["page"],
                          "libelle": bon["libelle"][:120] + SUFFIXE_COMPARATIF})
    for l in garde:
        for k in ("_total_banque", "_valeur_prec", "_prec_source"):
            l.pop(k, None)
    return autres + garde


def garder_comparatifs(chiffres: list[dict]) -> list[dict]:
    """Un total du bilan tiré de la colonne de l'exercice précédent (``est_comparatif``) ne sert que s'il
    est lisible et qu'aucun rapport de cet exercice ne donne de total du bilan lisible."""
    propres = {(c["ticker"], str(c["exercice"]), c["periode"]) for c in chiffres
               if c["indicateur"] == "total_bilan" and not est_comparatif(c) and c["valeur"] not in ("", None)}
    return [c for c in chiffres if not est_comparatif(c)
            or (c["valeur"] not in ("", None) and (c["ticker"], str(c["exercice"]), c["periode"]) not in propres)]


def confirmer_ocr(lignes: list[dict]) -> list[dict]:
    """Garde-fou des chiffres lus par OCR : une erreur de lecture donne un montant plausible mais faux.

    Un chiffre lu par OCR n'est gardé que s'il concorde avec Sikafinance (« concordant ») ou avec le même
    chiffre d'un autre rapport de brvm.org (« recoupe_brvm », voir ``recouper_brvm``), ou si le même
    document a au moins un tel chiffre et aucun écart (lecture des montants, de l'unité et de la
    colonne confirmée) et que le chiffre reste cohérent avec le total du bilan lu dans ce document
    (« ocr_coherent »). Sinon sa valeur est vidée (``valeur_source`` reste pour vérification) avec le
    contrôle « ocr_non_confirme » ; un écart avec Sikafinance est vidé aussi.
    """
    # Un écart avec Sikafinance condamne tout le document (colonne ou unité mal lue) ; un écart avec un
    # autre rapport de brvm.org ne vide que la ligne, car l'exercice précédent peut avoir été retraité.
    confirme = (any(l["controle"] in ("concordant", "recoupe_brvm") for l in lignes)
                and not any(l["controle"] == "ecart" for l in lignes))
    bilans = {l["exercice"]: abs(float(l["valeur"])) for l in lignes
              if l["indicateur"] == "total_bilan" and l["valeur"] not in ("", None)}
    for l in lignes:
        if l["controle"] in ("concordant", "recoupe_brvm") or l["valeur"] in ("", None):
            continue
        if l["controle"] in ("ecart", "ecart_brvm"):
            l["valeur"] = ""
            continue
        total = bilans.get(l["exercice"])
        incoherent = (l["indicateur"] in POSTES_DE_BILAN and l["indicateur"] != "total_bilan"
                      and total is not None and abs(float(l["valeur"])) > total * 1.01)
        if not confirme or incoherent:
            l["valeur"], l["controle"] = "", "ocr_non_confirme"
        else:
            l["controle"] = "ocr_coherent"
    return lignes


_CONTROLES_REFERENCE = ("non_controle", "concordant")   # chiffres sûrs d'un rapport, pour recouper
TOLERANCE_RECOUPEMENT = 0.5     # % : même chiffre publié dans deux rapports
ECART_RECOUPEMENT = 5.0         # % : au-delà, deux rapports se contredisent


def _cle(l: dict) -> tuple:
    return (l["ticker"], str(l["exercice"]), l["periode"], l["indicateur"])


def references_brvm(lectures: list[tuple[dict, list[str], list[dict]]]) -> dict:
    """Chiffres publiés par brvm.org qui servent à en recouper d'autres : {clé: [(valeur, url)]}.

    Deux sources, toutes deux des rapports de brvm.org : les chiffres lus en texte (pas par OCR) d'un
    document, et la colonne de l'exercice précédent de chaque rapport (le T1 2025 republie le T1 2024),
    lue seulement sous un en-tête d'années (pas de colonne supposée)."""
    refs: dict = {}
    for doc, pages, lignes in lectures:
        if not doc["nature"].endswith("_ocr"):
            for l in lignes:
                if l["valeur"] not in ("", None) and l["controle"] in _CONTROLES_REFERENCE:
                    refs.setdefault(_cle(l), []).append((float(l["valeur"]), doc["url"]))
        if not str(doc.get("exercice", "")).isdigit():
            continue
        precedent, _ = chiffres_du_document({**doc, "exercice": str(int(doc["exercice"]) - 1),
                                             "_exercice_rapport": doc["exercice"]}, pages)
        for l in precedent:
            if l["valeur"] not in ("", None) and l["controle"] in _CONTROLES_REFERENCE:
                refs.setdefault(_cle(l), []).append((float(l["valeur"]), doc["url"]))
    return refs


def recouper_brvm(lignes: list[dict], refs: dict) -> list[dict]:
    """Chiffres lus par OCR comparés au même chiffre d'un autre rapport de brvm.org : identique à 0,5 %
    près, il est confirmé (« recoupe_brvm ») ; écarté de plus de 5 % de toutes les autres lectures du
    même ordre de grandeur (rapport de 1 à 10), il est jugé mal lu (« ecart_brvm »). Un rapport de plus
    de 10 ne tranche pas : on ne sait pas laquelle des deux lectures a perdu des chiffres.
    À appliquer avant ``confirmer_ocr``."""
    for l in lignes:
        if l["valeur"] in ("", None) or l["controle"] in ("concordant", "ecart"):
            continue
        autres = [v for v, url in refs.get(_cle(l), []) if url != l["url"]]
        if not autres:
            continue
        v = float(l["valeur"])
        ecarts = [abs(v - r) / max(abs(r), 1e-9) * 100 for r in autres]
        meme_echelle = [r for r in autres if r and 0.1 <= abs(v / r) <= 10]
        if min(ecarts) <= TOLERANCE_RECOUPEMENT:
            l["controle"] = "recoupe_brvm"
        elif meme_echelle and min(ecarts) > ECART_RECOUPEMENT:
            l["controle"] = "ecart_brvm"
    return lignes


_ORDRE_CUMUL = {"T1": 1, "S1": 2, "T3": 3, "A": 4, "T4": 4}


def controler_cumuls(chiffres: list[dict], urls_ocr: set) -> list[dict]:
    """Chiffre d'affaires et PNB cumulés depuis le début de l'exercice : T1 <= S1 <= T3 <= année.
    Un chiffre lu par OCR et seulement jugé cohérent avec son document (« ocr_coherent ») qui casse cet
    ordre face aux autres périodes du même exercice (2 % de marge) est vidé (« ocr_incoherent »)."""
    valeurs: dict = {}
    for c in chiffres:
        if c["indicateur"] in ("chiffre_affaires", "produit_net_bancaire") and c["valeur"] not in ("", None) \
                and c["periode"] in _ORDRE_CUMUL and float(c["valeur"]) > 0:
            valeurs.setdefault((c["ticker"], str(c["exercice"]), c["indicateur"]), []).append(
                (_ORDRE_CUMUL[c["periode"]], float(c["valeur"]), c["url"]))
    for c in chiffres:
        if c["url"] not in urls_ocr or c["controle"] != "ocr_coherent" or c["valeur"] in ("", None) \
                or c["indicateur"] not in ("chiffre_affaires", "produit_net_bancaire") or c["periode"] not in _ORDRE_CUMUL:
            continue
        rang, v = _ORDRE_CUMUL[c["periode"]], float(c["valeur"])
        for r, w, url in valeurs.get((c["ticker"], str(c["exercice"]), c["indicateur"]), []):
            if url != c["url"] and ((r < rang and w > v * 1.02) or (r > rang and w < v * 0.98)):
                c["valeur"], c["controle"] = "", "ocr_incoherent"
                break
    return chiffres


def recouper_ocr(chiffres: list[dict], urls_ocr: set) -> list[dict]:
    """Second garde-fou : un document lu par OCR dont un chiffre retenu s'écarte de plus de 5 % du même
    chiffre lu en texte dans un autre rapport (même société, exercice, période) est jugé mal lu ; ses
    chiffres « ocr_coherent » sont vidés (« ocr_non_confirme »). Les concordants avec Sikafinance restent."""
    texte: dict = {}
    for c in chiffres:
        if c["url"] not in urls_ocr and c["valeur"] not in ("", None):
            texte.setdefault((c["ticker"], str(c["exercice"]), c["periode"], c["indicateur"]), []).append(float(c["valeur"]))
    douteux = set()
    for c in chiffres:
        if c["url"] in urls_ocr and c["valeur"] not in ("", None):
            ref = texte.get((c["ticker"], str(c["exercice"]), c["periode"], c["indicateur"]))
            if ref:
                r = sorted(ref)[len(ref) // 2]
                if abs(float(c["valeur"]) - r) > 0.05 * max(abs(r), 1e-9):
                    douteux.add(c["url"])
    for c in chiffres:
        if c["url"] in douteux and c["controle"] == "ocr_coherent":
            c["valeur"], c["controle"] = "", "ocr_non_confirme"
    return chiffres


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def texte_pdf(contenu: bytes) -> tuple[list[str], int]:
    """Pages en texte « layout » (espaces répétés réduits à deux) et nombre de pages lisibles."""
    from pypdf import PdfReader
    lecteur = PdfReader(io.BytesIO(contenu))
    pages = []
    for p in lecteur.pages[:PAGES_MAX]:
        try:
            t = p.extract_text(extraction_mode="layout") or ""
        except Exception:  # noqa: BLE001 - certaines pages font échouer le mode layout
            t = p.extract_text() or ""
        t = re.sub(r"[ \t]{3,}", "  ", t)
        t = re.sub(r"\n\s*\n+", "\n", t)
        pages.append(t.strip())
    lisibles = sum(1 for t in pages if len(t) >= MIN_CARACTERES_PAGE)
    return pages, lisibles


_moteur_ocr = None
_NOMBRE_OCR = r"\(?[-–−]?\d[\d.,]*\)?[-–−]?%?"


def lignes_ocr(mots: list[tuple]) -> str:
    """Texte « layout » à partir des mots lus par OCR : (y_centre, hauteur, x_début, x_fin, texte, ligne).

    Les mots d'une même ligne (ligne de l'OCR, ou même hauteur à une demi-ligne près) sont mis bout à
    bout ; deux espaces séparent les colonnes, comme dans le texte extrait d'un PDF. Un groupe de trois
    chiffres collé à un montant le prolonge (« -4 711 534 ») ; un montant après un libellé, ou deux
    montants voisins, ouvrent une nouvelle colonne.
    """
    if not mots:
        return ""
    groupes: dict = {}
    for m in mots:
        groupes.setdefault(m[5], []).append(m)
    lignes = []
    for g in groupes.values():
        lignes.append([sum(m[0] for m in g) / len(g), sorted(m[1] for m in g)[len(g) // 2], g])
    lignes.sort(key=lambda x: x[0])
    fusion: list = []
    for y, h, g in lignes:
        if fusion and abs(y - fusion[-1][0]) < 0.5 * max(h, fusion[-1][1]):
            fusion[-1][2] += g
        else:
            fusion.append([y, h, list(g)])
    sortie = []
    for _y, h, g in fusion:
        g.sort(key=lambda m: m[2])
        cellules: list = []                           # [texte, séparateur avant]
        fin = None
        for m in g:
            t = m[4]
            if fin is None:
                cellules.append([t, ""])
            else:
                ecart, c = m[2] - fin, cellules[-1][0]
                if (re.fullmatch(r"\(?[-–−]?\d[\d ]*", c) and re.fullmatch(r"(\d{3})+([.,]\d+)?\)?[-–−]?", t)
                        and ecart < 0.9 * h):
                    cellules[-1][0] = c.replace(" ", "") + t          # groupe de milliers du même montant
                elif re.search(r"[^\W\d_]", c) and re.fullmatch(_NOMBRE_OCR, t) and len(re.sub(r"\D", "", t)) >= 3:
                    cellules.append([t, "  "])                        # libellé puis montant
                elif re.fullmatch(_NOMBRE_OCR, c.split(" ")[-1]) and re.fullmatch(_NOMBRE_OCR, t):
                    cellules.append([t, "  "])                        # deux montants voisins : deux colonnes
                elif ecart > 1.2 * h:
                    cellules.append([t, "  "])
                else:
                    cellules[-1][0] = c + " " + t
            fin = m[3]
        sortie.append("".join(sep + t for t, sep in cellules))
    return "\n".join(sortie)


def nettoyer_mot_ocr(texte: str, confiance: float) -> str:
    """Mot lu par OCR, sans la ponctuation que les taches du scan collent aux montants ; vide s'il n'en
    reste rien d'utile."""
    t = re.sub(r"^[‘’'`|:;,.]+(?=[\w(])", "", texte.strip())
    t = re.sub(r"(?<=[\d)])[.,:;'’|]+$", "", t)
    if not t or confiance < 0 or not re.search(r"\w", t):
        return ""
    if confiance < 40 and len(t) <= 2 and not re.search(r"\d", t):
        return ""
    return t


@functools.lru_cache(maxsize=1)
def _langue_tesseract() -> str:
    import subprocess
    langues = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True).stdout.split()
    return "fra" if "fra" in langues else "eng"


def _mots_tesseract(image, psm: int = 6) -> list[tuple]:
    import subprocess
    import tempfile
    from PIL import Image, ImageFilter, ImageOps
    img = ImageOps.grayscale(image).filter(ImageFilter.MedianFilter(3))   # taches du scan
    if max(img.size) < 3000:                    # petits scans : agrandis vers 300 points par pouce (A4)
        f = 3000 / max(img.size)
        img = img.resize((int(img.width * f), int(img.height * f)), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as d:
        chemin = Path(d) / "page.png"
        img.save(chemin)
        sortie = subprocess.run(["tesseract", str(chemin), "stdout", "-l", _langue_tesseract(), "--psm", str(psm), "tsv"],
                                capture_output=True, text=True, timeout=600).stdout
    mots = []
    for r in csv.DictReader(io.StringIO(sortie), delimiter="\t", quoting=csv.QUOTE_NONE):
        try:
            t = nettoyer_mot_ocr(r.get("text") or "", float(r["conf"]))
            if not t:
                continue
            l, tp, w, h = (int(r[k]) for k in ("left", "top", "width", "height"))
        except (KeyError, TypeError, ValueError):
            continue
        mots.append((tp + h / 2, h, l, l + w, t, (r["block_num"], r["par_num"], r["line_num"]), float(r["conf"])))
    return mots


def moteur_ocr() -> str:
    """« tesseract » si le programme est installé (apt install tesseract-ocr tesseract-ocr-fra), sinon
    « rapidocr » si le paquet est là, sinon « »."""
    import shutil
    if shutil.which("tesseract"):
        return "tesseract"
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return "rapidocr"
    except ImportError:
        return ""


def ocr_page(image) -> str:
    """Texte d'une image de page, en lignes dont les colonnes sont séparées par deux espaces (même forme
    que le texte « layout », pour la même lecture des tableaux). Une page couchée est redressée : on garde
    le sens qui donne le plus de mots lus."""
    if moteur_ocr() == "tesseract":
        def score(mots):        # mots et montants lus avec assurance : le bon sens en a le plus (le charabia
            return sum(len(m[4]) for m in mots     # d'une page couchée est lu avec une confiance faible)
                       if m[6] >= 70 and re.fullmatch(r"[^\W\d_]{3,}|[\d.,]{3,}", m[4]))
        meilleur, note = [], -1
        for angle in (0, 90, 270):
            mots = _mots_tesseract(image.rotate(angle, expand=True) if angle else image)
            if score(mots) > note:
                meilleur, note = mots, score(mots)
            if angle == 0 and note >= 400:
                break                                  # page droite : inutile d'essayer les autres sens
        return lignes_ocr(meilleur)
    return _ocr_rapidocr(image)


def _ocr_rapidocr(image) -> str:
    global _moteur_ocr
    import numpy as np
    if _moteur_ocr is None:
        from rapidocr_onnxruntime import RapidOCR      # dépendance facultative : mode ocr seulement
        _moteur_ocr = RapidOCR()
    resultat, _ = _moteur_ocr(np.array(image.convert("RGB")))
    if not resultat:
        return ""
    mots = []
    for boite, texte, _score in resultat:
        ys = [p[1] for p in boite]
        mots.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(p[0] for p in boite),
                     max(p[0] for p in boite), texte, id(boite), 100 * float(_score)))
    return lignes_ocr(mots)


def _grande_image(page):
    """Plus grande image d'une page si elle peut porter un tableau (au moins 800 x 600 points), sinon None."""
    from PIL import Image
    try:
        images = sorted(page.images, key=lambda im: len(im.data), reverse=True)
        image = Image.open(io.BytesIO(images[0].data)) if images else None
    except Exception:  # noqa: BLE001 - format d'image non lu par Pillow
        return None
    if image is None or min(image.size) < 600 or max(image.size) < 800:
        return None
    if max(image.size) > 3500:                         # au-delà, l'OCR ralentit sans gagner en lecture
        image.thumbnail((3500, 3500))
    return image


def texte_pdf_ocr(contenu: bytes, pages_max: int) -> list[str]:
    """Pages d'un PDF scanné ou mixte. Une page sans texte est lue par OCR ; une page dont le texte est
    court (en-tête, titres) mais qui porte une grande image (tableau collé en image) garde son texte,
    suivi de la lecture OCR de l'image."""
    from pypdf import PdfReader
    lecteur = PdfReader(io.BytesIO(contenu))
    pages = []
    for p in lecteur.pages[:pages_max]:
        texte = re.sub(r"[ \t]{3,}", "  ", p.extract_text(extraction_mode="layout") or "").strip()
        texte = re.sub(r"\n\s*\n+", "\n", texte)
        if len(texte) >= TEXTE_PAGE_PLEINE:
            pages.append(texte)
            continue
        image = _grande_image(p)
        if image is None:
            pages.append(texte)
            continue
        lu = ocr_page(image)
        pages.append(f"{texte}\n{lu}".strip() if len(texte) >= MIN_CARACTERES_PAGE else lu)
    return pages


def nature(pages: list[str], lisibles: int) -> str:
    if not pages:
        return "vide"
    if lisibles == 0:
        return "scan"
    return "texte" if lisibles >= len(pages) / 2 else "mixte"


def chemin_texte(doc: dict) -> Path:
    fichier = doc["url"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return TEXTES / doc["ticker"].replace(".", "_", 1) / f"{fichier[:150]}.txt"


def ecrire_texte(doc: dict, pages: list[str]) -> None:
    p = chemin_texte(doc)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(f"\n=== page {i} ===\n{t}\n" for i, t in enumerate(pages, 1)).lstrip(), encoding="utf-8")


def lire_texte(doc: dict) -> list[str] | None:
    p = chemin_texte(doc)
    if not p.exists():
        return None
    morceaux = re.split(r"^=== page \d+ ===$", p.read_text(encoding="utf-8"), flags=re.M)
    return [m.strip("\n") for m in morceaux[1:]]


# ---------------------------------------------------------------------------
# Fichiers CSV
# ---------------------------------------------------------------------------

def lire_csv(chemin: Path) -> list[dict]:
    if not chemin.exists():
        return []
    with open(chemin, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def ecrire_csv(chemin: Path, lignes: list[dict], colonnes: list[str]) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=colonnes, extrasaction="ignore")
        w.writeheader()
        w.writerows(lignes)


def a_lire(r: dict) -> bool:
    """Rapport susceptible de contenir des tableaux chiffrés."""
    if r["type"] in TYPES_CHIFFRES:
        return True
    return r["type"] == "rapport_cac" and bool(re.search(
        r"activit|tableau|etats? financiers|resultat", normaliser(r["titre"])))


def trier_chiffres(lignes: list[dict]) -> list[dict]:
    return sorted(lignes, key=lambda r: (r["ticker"], str(r["exercice"]), r["periode"], r["indicateur"],
                                         r["date_publication"]))


# ---------------------------------------------------------------------------
# Exécution
# ---------------------------------------------------------------------------

def relire() -> None:
    """Recalcule chiffres.csv à partir des textes enregistrés (aucune requête réseau)."""
    docs = lire_csv(DOCUMENTS)
    lectures = []
    for d in docs:
        pages = lire_texte(d)
        if not pages:
            continue
        lignes, u = chiffres_du_document(d, pages)
        d["unite"] = u
        lectures.append((d, pages, lignes))
    refs = references_brvm(lectures)
    chiffres = []
    for d, _pages, lignes in lectures:
        if d["nature"].endswith("_ocr"):
            lignes = confirmer_ocr(recouper_brvm(lignes, refs))
            d["nb_indicateurs"] = sum(1 for l in lignes if l["valeur"] not in ("", None))
        else:
            d["nb_indicateurs"] = len(lignes)
        chiffres += lignes
    urls_ocr = {d["url"] for d in docs if d["nature"].endswith("_ocr")}
    chiffres = garder_comparatifs(controler_cumuls(recouper_ocr(chiffres, urls_ocr), urls_ocr))
    import saisie_manuelle   # saisie à la main des états financiers illisibles : prioritaire sur la lecture
    chiffres = saisie_manuelle.integrer(chiffres)
    for d in docs:
        if d["url"] in urls_ocr:
            d["nb_indicateurs"] = sum(1 for c in chiffres if c["url"] == d["url"] and c["valeur"] not in ("", None))
    ecrire_csv(DOCUMENTS, docs, COLS_DOCUMENTS)
    ecrire_csv(CHIFFRES, trier_chiffres(chiffres), COLS_CHIFFRES)
    print(f"{len(docs)} documents relus, {len(chiffres)} chiffres")


def _session_et_journal():
    from brvm_common import create_session, setup_logging
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    log = setup_logging(Path(__file__).parent / "extraction_rapports.log")
    return create_session(verify=False, logger=log, accept="application/pdf,*/*"), log


def _pdf(session, r: dict, garder: bool) -> bytes:
    cache = CACHE_PDF / r["ticker"].replace(".", "_", 1) / r["url"].rsplit("/", 1)[-1]
    if cache.exists():
        return cache.read_bytes()
    rep = session.get(r["url"], timeout=120)
    rep.raise_for_status()
    if garder:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(rep.content)
    return rep.content


def a_lire_par_ocr(d: dict, depuis: int, refaire: bool = False) -> bool:
    """Document à passer à l'OCR : scan, ou états financiers en texte dont aucun chiffre n'a été lu
    (tableaux insérés en images dans un PDF par ailleurs lisible)."""
    if not (d["exercice"].isdigit() and int(d["exercice"]) >= depuis):
        return False
    if d["nature"] == "scan" or (refaire and d["nature"] == "scan_ocr"):
        return d["type"] in TYPES_CHIFFRES | {"rapport_cac"}
    if refaire and d["nature"] == "mixte_ocr":
        return d["type"] == "etats_financiers"
    return (d["nature"] in ("texte", "mixte") and d["type"] == "etats_financiers"
            and str(d.get("nb_indicateurs") or "0") in ("", "0") and not d.get("erreur"))


def executer_ocr(depuis: int, maximum: int | None, tickers: list[str] | None, pages_max: int,
                 minutes: float | None = None, garder_pdf: bool = True, refaire: bool = False,
                 types: list[str] | None = None) -> None:
    """Lit par OCR les PDF scannés déjà inventoriés et les états financiers dont les tableaux sont des
    images. Moteur : Tesseract (apt install tesseract-ocr tesseract-ocr-fra) ou, à défaut, RapidOCR.
    Les chiffres lus passent par ``confirmer_ocr``. États financiers d'abord, les plus récents en tête ;
    avec ``minutes``, s'arrête proprement une fois ce temps passé (fichiers écrits après chaque PDF)."""
    import time
    debut = time.monotonic()
    if not moteur_ocr():
        sys.exit("Mode ocr : installer d'abord un moteur OCR (apt install tesseract-ocr tesseract-ocr-fra).")
    session, log = _session_et_journal()
    docs = {d["url"]: d for d in lire_csv(DOCUMENTS)}
    chiffres = lire_csv(CHIFFRES)
    a_faire = [d for d in docs.values() if a_lire_par_ocr(d, depuis, refaire) and (not types or d["type"] in types) and (not tickers or d["ticker"] in tickers)]
    a_faire.sort(key=lambda d: d["date_publication"], reverse=True)
    a_faire.sort(key=lambda d: d["type"] != "etats_financiers")          # tri stable : dates gardées
    if maximum:
        a_faire = a_faire[:maximum]
    log.info(f"OCR ({moteur_ocr()}) : {len(a_faire)} PDF (au plus {pages_max} pages chacun)")
    for n, doc in enumerate(a_faire, 1):
        if minutes and time.monotonic() - debut > minutes * 60:
            log.info(f"Temps écoulé : arrêt après {n - 1} PDF, la suite au prochain passage")
            break
        try:
            pages = texte_pdf_ocr(_pdf(session, doc, garder_pdf), pages_max)
            doc["pages_texte"] = sum(1 for t in pages if len(t) >= MIN_CARACTERES_PAGE)
            doc["nature"] = "scan_ocr" if doc["nature"] in ("scan", "scan_ocr") else "mixte_ocr"
            doc["erreur"], doc["traite_le"] = "", date.today().isoformat()
            ecrire_texte(doc, pages)
            lignes, doc["unite"] = chiffres_du_document(doc, pages)
            lignes = confirmer_ocr(lignes)
            doc["nb_indicateurs"] = sum(1 for l in lignes if l["valeur"] not in ("", None))
            chiffres = [c for c in chiffres if c["url"] != doc["url"]] + lignes
        except Exception as e:  # noqa: BLE001
            doc["erreur"] = f"ocr : {e}"[:200]
        log.info(f"[{n}/{len(a_faire)}] {doc['ticker']} {doc['type']} {doc['periode']} {doc['exercice']} : "
                 f"{doc.get('nb_indicateurs') or 0} indicateurs confirmés")
        ecrire_csv(DOCUMENTS, sorted(docs.values(), key=lambda d: (d["ticker"], d["date_publication"])),
                   COLS_DOCUMENTS)
        ecrire_csv(CHIFFRES, trier_chiffres(chiffres), COLS_CHIFFRES)
    relire()                    # recoupement des documents lus par OCR avec les rapports en texte


def executer(depuis: int, maximum: int | None, tickers: list[str] | None, garder_pdf: bool) -> None:
    session, log = _session_et_journal()

    catalogue = lire_csv(CATALOGUE)
    docs = {d["url"]: d for d in lire_csv(DOCUMENTS)}
    chiffres = [c for c in lire_csv(CHIFFRES)]
    candidats = [r for r in catalogue
                 if a_lire(r) and docs.get(r["url"], {}).get("nature") in (None, "erreur") and r["exercice"].isdigit() and int(r["exercice"]) >= depuis
                 and (not tickers or r["ticker"] in tickers)]
    candidats.sort(key=lambda r: r["date_publication"], reverse=True)       # les plus récents d'abord
    if maximum:
        candidats = candidats[:maximum]
    log.info(f"EXTRACTION RAPPORTS : {len(candidats)} PDF à lire (exercices depuis {depuis})")

    for n, r in enumerate(candidats, 1):
        doc = {k: r.get(k, "") for k in COLS_DOCUMENTS}
        doc["traite_le"] = date.today().isoformat()
        try:
            contenu = _pdf(session, r, garder_pdf)
            doc["taille_ko"] = len(contenu) // 1024
            if len(contenu) > TAILLE_MAX or not contenu.startswith(b"%PDF"):
                doc["nature"], doc["erreur"] = "non_lu", "trop lourd" if len(contenu) > TAILLE_MAX else "pas un PDF"
            else:
                pages, lisibles = texte_pdf(contenu)
                doc["pages"], doc["pages_texte"], doc["nature"] = len(pages), lisibles, nature(pages, lisibles)
                if lisibles:
                    ecrire_texte(doc, pages)
                    lignes, doc["unite"] = chiffres_du_document(doc, pages)
                    doc["nb_indicateurs"] = len(lignes)
                    chiffres = [c for c in chiffres if c["url"] != doc["url"]] + lignes
        except Exception as e:  # noqa: BLE001
            doc["nature"], doc["erreur"] = "erreur", str(e)[:200]
        docs[doc["url"]] = doc
        log.info(f"[{n}/{len(candidats)}] {r['ticker']} {r['type']} {r['periode']} {r['exercice']} : "
                 f"{doc['nature']}, {doc.get('nb_indicateurs') or 0} indicateurs")
        if n % 10 == 0 or n == len(candidats):
            ecrire_csv(DOCUMENTS, sorted(docs.values(), key=lambda d: (d["ticker"], d["date_publication"])),
                       COLS_DOCUMENTS)
            ecrire_csv(CHIFFRES, trier_chiffres(chiffres), COLS_CHIFFRES)
    if not candidats:
        log.info("Aucun nouveau rapport à lire")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", nargs="?", default="lire", choices=["lire", "relire", "ocr"])
    p.add_argument("--depuis", type=int, default=2018, help="premier exercice lu (défaut 2018)")
    p.add_argument("--max", type=int, default=None, help="nombre maximal de PDF lus")
    p.add_argument("--ticker", action="append", help="limiter à un ou plusieurs tickers")
    p.add_argument("--sans-cache", action="store_true", help="ne pas garder les PDF dans data/rapports_societes/pdf")
    p.add_argument("--pages-ocr", type=int, default=20, help="mode ocr : pages lues par PDF (défaut 20)")
    p.add_argument("--type", action="append", dest="types",
                   help="mode ocr : limiter à un type de rapport (etats_financiers, rapport_activite, rapport_cac...)")
    p.add_argument("--refaire", action="store_true", help="mode ocr : relit aussi les PDF déjà lus par OCR")
    p.add_argument("--minutes", type=float, default=None, help="mode ocr : arrêt propre après ce temps")
    a = p.parse_args()
    if a.mode == "relire":
        relire()
    elif a.mode == "ocr":
        executer_ocr(a.depuis, a.max, a.ticker, a.pages_ocr, a.minutes, not a.sans_cache, a.refaire, a.types)
    else:
        executer(a.depuis, a.max, a.ticker, not a.sans_cache)
