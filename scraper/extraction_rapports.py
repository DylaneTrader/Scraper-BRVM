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
  python scraper/extraction_rapports.py ocr --max 20     # PDF scannés, par OCR (pip install rapidocr_onnxruntime)
"""

from __future__ import annotations

import argparse
import csv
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
    ("capitaux_propres", r"total capitaux propres|capitaux propres (et ressources assimilees|totaux|part du groupe)|"
                         r"^capitaux propres$|^fonds propres\b|^\w{0,2}\s*capitaux propres\b",
     r"/|ratio|variation|rentabilite|\btaux\b|retour|minoritaires|flux|tableau"),
    ("depots_clientele", r"dettes a l.?egard de la clientele|depots (de la )?clientele|ressources clientele",
     r"/|ratio|\btaux\b"),
    ("credits_clientele", r"creances sur la clientele|credits? (nets? )?(a|sur) la clientele|"
                          r"encours (de )?credits?|prets et creances sur la clientele",
     r"/|ratio|\btaux\b|provision|douteu"),
    ("dettes_financieres", r"^(da\s+)?emprunts et dettes financieres|dettes financieres et ressources assimilees|"
                           r"^emprunt$",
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
_ANNEE_COURTE = re.compile(r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-]|[a-z]{3,9}\.?\s*[ .'-]\s*)(\d{2})\b")


def annees_entete(ligne: str) -> list[int]:
    """Années d'une ligne d'en-tête de colonnes ('31/12/2023  31/12/2024', 'Exercice 2025  Exercice 2024', 'sept-25')."""
    n = normaliser(ligne)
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


def extraire(pages: list[str], exercice: int) -> tuple[list[dict], str]:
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
        for ligne in texte.splitlines():
            if not ligne.strip():
                continue
            u = unite(ligne)
            if u:
                unite_page = u
            a = annees_entete(ligne)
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
            for libelle, montants in segments(ligne):
                _retenir(trouves, libelle, montants, annees, exercice, colonne_note, no_page, unite_page)
    for i in extraire_commentaire(pages):
        t = trouves.get(i["indicateur"])
        if t is None or not (t.get("unite") or unite_doc):     # tableau sans unité : le commentaire la donne
            trouves[i["indicateur"]] = i
    return list(trouves.values()), unite_doc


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
        if nom in trouves or not motif.search(lib) or (exclu and exclu.search(lib)):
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
        trouves[nom] = {"indicateur": nom, "valeur": v, "page": no_page, "libelle": libelle[:120],
                        "colonne": ordre, "unite": unite_page}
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
    indics, unite_doc = extraire(pages, exercice)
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
    return lignes, unite_doc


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


def ocr_page(image) -> str:
    """Texte d'une image de page par RapidOCR, en lignes dont les blocs sont séparés par deux espaces
    (même forme que le texte « layout », pour la même lecture des tableaux)."""
    global _moteur_ocr
    import numpy as np
    if _moteur_ocr is None:
        from rapidocr_onnxruntime import RapidOCR      # dépendance facultative : mode ocr seulement
        _moteur_ocr = RapidOCR()
    resultat, _ = _moteur_ocr(np.array(image.convert("RGB")))
    if not resultat:
        return ""
    blocs = []
    for boite, texte, _score in resultat:
        ys = [p[1] for p in boite]
        blocs.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(p[0] for p in boite), texte))
    hauteur = sorted(b[1] for b in blocs)[len(blocs) // 2] or 10
    blocs.sort()
    lignes, courante, y_ligne = [], [], None
    for y, _h, x, texte in blocs:
        if y_ligne is not None and abs(y - y_ligne) > 0.6 * hauteur:
            lignes.append(courante)
            courante = []
        courante.append((x, texte))
        y_ligne = y if len(courante) == 1 else (y_ligne + y) / 2
    lignes.append(courante)
    return "\n".join("  ".join(t for _x, t in sorted(l)) for l in lignes if l)


def texte_pdf_ocr(contenu: bytes, pages_max: int) -> list[str]:
    """Pages d'un PDF scanné : plus grande image de chaque page passée à l'OCR (texte gardé s'il existe)."""
    from PIL import Image
    from pypdf import PdfReader
    lecteur = PdfReader(io.BytesIO(contenu))
    pages = []
    for p in lecteur.pages[:pages_max]:
        texte = re.sub(r"[ \t]{3,}", "  ", p.extract_text(extraction_mode="layout") or "").strip()
        if len(texte) >= MIN_CARACTERES_PAGE:
            pages.append(texte)
            continue
        try:
            images = sorted(p.images, key=lambda im: len(im.data), reverse=True)
            image = Image.open(io.BytesIO(images[0].data)) if images else None
        except Exception:  # noqa: BLE001 - format d'image non lu par Pillow
            image = None
        if image is None:
            pages.append("")
            continue
        if max(image.size) > 2600:                         # au-delà, l'OCR ralentit sans gagner en lecture
            image.thumbnail((2600, 2600))
        pages.append(ocr_page(image))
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
    chiffres = []
    for d in docs:
        pages = lire_texte(d)
        if not pages:
            continue
        lignes, u = chiffres_du_document(d, pages)
        d["unite"], d["nb_indicateurs"] = u, len(lignes)
        chiffres += lignes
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


def executer_ocr(depuis: int, maximum: int | None, tickers: list[str] | None, pages_max: int) -> None:
    """Lit par OCR les PDF scannés déjà inventoriés (nature « scan »). Nécessite rapidocr_onnxruntime."""
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        sys.exit("Mode ocr : installer d'abord le moteur OCR (pip install rapidocr_onnxruntime).")
    session, log = _session_et_journal()
    docs = {d["url"]: d for d in lire_csv(DOCUMENTS)}
    chiffres = lire_csv(CHIFFRES)
    a_faire = [d for d in docs.values() if d["nature"] == "scan" and d["exercice"].isdigit()
               and int(d["exercice"]) >= depuis and (not tickers or d["ticker"] in tickers)
               and d["type"] in TYPES_CHIFFRES | {"rapport_cac"}]
    a_faire.sort(key=lambda d: d["date_publication"], reverse=True)
    if maximum:
        a_faire = a_faire[:maximum]
    log.info(f"OCR : {len(a_faire)} PDF scannés (au plus {pages_max} pages chacun)")
    for n, doc in enumerate(a_faire, 1):
        try:
            pages = texte_pdf_ocr(_pdf(session, doc, True), pages_max)
            doc["pages_texte"] = sum(1 for t in pages if len(t) >= MIN_CARACTERES_PAGE)
            doc["nature"], doc["erreur"] = "scan_ocr", ""
            doc["traite_le"] = date.today().isoformat()
            ecrire_texte(doc, pages)
            lignes, doc["unite"] = chiffres_du_document(doc, pages)
            doc["nb_indicateurs"] = len(lignes)
            chiffres = [c for c in chiffres if c["url"] != doc["url"]] + lignes
        except Exception as e:  # noqa: BLE001
            doc["erreur"] = f"ocr : {e}"[:200]
        log.info(f"[{n}/{len(a_faire)}] {doc['ticker']} {doc['type']} {doc['periode']} {doc['exercice']} : "
                 f"{doc.get('nb_indicateurs') or 0} indicateurs")
        ecrire_csv(DOCUMENTS, sorted(docs.values(), key=lambda d: (d["ticker"], d["date_publication"])),
                   COLS_DOCUMENTS)
        ecrire_csv(CHIFFRES, trier_chiffres(chiffres), COLS_CHIFFRES)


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
    p.add_argument("--pages-ocr", type=int, default=12, help="mode ocr : pages lues par PDF (défaut 12)")
    a = p.parse_args()
    if a.mode == "relire":
        relire()
    elif a.mode == "ocr":
        executer_ocr(a.depuis, a.max, a.ticker, a.pages_ocr)
    else:
        executer(a.depuis, a.max, a.ticker, not a.sans_cache)
