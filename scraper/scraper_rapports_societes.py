"""
Catalogue des rapports publiés par les sociétés cotées (brvm.org)
=================================================================
Source : https://www.brvm.org/fr/rapports-societes-cotees, une page par
émetteur (https://www.brvm.org/fr/rapports-societe-cotes/<slug>, paginée par
?page=N). Chaque ligne donne un titre et un lien direct vers le PDF
(sites/default/files/AAAAMMJJ_-_....pdf).

Le scraper ne télécharge pas les PDF : il tient à jour la liste des rapports,
classée par type et par période. Le téléchargement et la lecture des chiffres
sont faits par extraction_rapports.py.

Sortie :
  data/rapports_societes/catalogue.csv
    ticker, slug, titre, type, periode, exercice, statut, date_publication, url

Types : etats_financiers, rapport_activite, rapport_semestriel, rapport_annuel,
        rapport_cac, rse, autre
Périodes : T1, S1, T3, T4 (cumul annuel non audité), A (exercice complet), '' (inconnue)
Statut : provisoire, audite, ''

brvm.org demande 10 s entre deux requêtes (Crawl-delay) : SessionPolie s'y
tient. Un passage complet (environ 130 pages) prend donc une vingtaine de
minutes ; le mode quotidien ne lit que la première page de chaque émetteur
(les rapports y sont classés du plus récent au plus ancien).

Utilisation :
  python scraper/scraper_rapports_societes.py            # première page de chaque émetteur
  python scraper/scraper_rapports_societes.py complet    # toutes les pages
  python scraper/scraper_rapports_societes.py test sonatel
"""

from __future__ import annotations

import csv
import html
import re
import sys
from pathlib import Path

import urllib3

from brvm_common import create_session, setup_logging, clean_ws
from brvm_emetteur_mapping import SLUG_RAPPORTS_TO_TICKER

BASE = "https://www.brvm.org/fr/rapports-societe-cotes/"
DOSSIER = Path(__file__).resolve().parent.parent / "data" / "rapports_societes"
CATALOGUE = DOSSIER / "catalogue.csv"
COLONNES = ["ticker", "slug", "titre", "type", "periode", "exercice", "statut",
            "date_publication", "url"]
MAX_PAGES = 15

log = setup_logging(Path(__file__).parent / "scraper_rapports_societes.log")
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

_LIGNE = re.compile(
    r"<strong>(.*?)</strong>\s*</td>\s*<td[^>]*>\s*<a href=\"([^\"]+?\.pdf)\"", re.S | re.I)


# ---------------------------------------------------------------------------
# Lecture d'une page
# ---------------------------------------------------------------------------

def lire_page(contenu_html: str) -> list[tuple[str, str]]:
    """Renvoie les couples (titre, url du PDF) d'une page émetteur."""
    lignes = []
    for titre, url in _LIGNE.findall(contenu_html):
        titre = clean_ws(html.unescape(re.sub(r"<[^>]+>", " ", titre)))
        if url.startswith("/"):
            url = "https://www.brvm.org" + url
        lignes.append((titre, url))
    return lignes


def a_page_suivante(contenu_html: str, page: int) -> bool:
    return f"page={page + 1}" in contenu_html


# ---------------------------------------------------------------------------
# Classement d'un rapport
# ---------------------------------------------------------------------------

def _sans_accents(t: str) -> str:
    table = str.maketrans("àâäéèêëîïôöûüùçÀÂÉÈÊÎÔÛÇ’", "aaaeeeeiioouuucAAEEEIOUC'")
    return t.translate(table).lower()


def classer(titre: str, url: str) -> dict:
    """Type, période, exercice, statut et date de publication d'un rapport."""
    fichier = url.rsplit("/", 1)[-1]
    t = _sans_accents(titre + " " + fichier.replace("_", " ").replace("-", " "))

    if re.search(r"\brse\b|responsabilite societale|developpement durable", t):
        type_ = "rse"
    elif re.search(r"commissaires aux comptes?|\bcac\b|rapport (general|special)|auditeurs?|auditor|examen limite"
                   r"|rapport de carence", t) and not re.search(r"et (les )?etats financiers|etats financiers (certifies|.*et attestation|.*certifies par)", t):
        type_ = "rapport_cac"
    elif re.search(r"etats? financiers?|bilans? (annuel|semestriel|au)|comptes? (annuels|sociaux|consolides|individuels|"
                   r"de resultats?)|syscohada|resultats? (annuels|semestriels|financiers?|provisoires|consolides|"
                   r"de l.?exercice)|financial (statements|results?)|presentation des resultats|rapport financier", t):
        type_ = "etats_financiers"
    elif re.search(r"rapport d.?activites?|rapport dactivites?|rapport (et tab\w+ d.?)?activites?|rapport des activites|"
                   r"commentaires? sur|indicateurs d.?activite|tableau d.?activites?|"
                   r"rapport (premier|deuxieme|troisieme|quatrieme) trimestre|"
                   r"activites? (trimestrielles?|semestrielles?|annuelles?)|chiffres? d.?affaires|"
                   r"resultats?\W+(du|au|de fin|1er|premier|semestre|onatel)", t):
        type_ = "rapport_activite"
    elif re.search(r"rapport semestriel|\brs\b", t):
        type_ = "rapport_semestriel"
    elif re.search(r"rapports? annuels?|rapport (annuel )?de gestion|\bra\b|conseil d.?administration|annual report", t):
        type_ = "rapport_annuel"
    else:
        type_ = "autre"

    if re.search(r"(1er|1ier|premier|1e|1ere|1)\s*(trimestre|t\b)|\bt1\b|first quarter|31 mars", t):
        periode = "T1"
    elif re.search(r"(3\s*e|3\s*eme|3ieme|3ier|troisieme|3)\s*trimestre|\bt3\b|30 septembre|third quarter", t):
        periode = "T3"
    elif re.search(r"(4\s*e|4\s*eme|4ieme|quatrieme|4)\s*trimestre|\bt4\b|fourth quarter", t):
        periode = "T4"
    elif re.search(r"(2e|2eme|deuxieme|second)\s*trimestre|semestr|\bs1\b|30 juin|\brs\b", t):
        periode = "S1"
    elif re.search(r"annuel|exercice|31 decembre|fin d.?annee|\bra\b|rapport de gestion", t) \
            or type_ in ("etats_financiers", "rapport_cac", "rapport_annuel", "rse"):
        periode = "A"
    else:
        periode = ""

    # Exercice : année citée dans le titre (« exercice 2025 », « 1er semestre 2026 ») ;
    # à défaut, dernière année du nom de fichier hors date de publication.
    exercice = ""
    m = re.search(r"(?:exercice|trimestre|semestre|annee|au 3[01] \w+)\s*(?:clos le \S+\s*)?((?:19|20)\d{2})", t)
    if m:
        exercice = m.group(1)
    else:
        annees = re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", _sans_accents(titre))
        if not annees:
            annees = re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", re.sub(r"^\d{8}", "", fichier))
        if annees:
            exercice = annees[-1]

    date_pub = ""
    m = re.match(r"((?:19|20)\d{2})(\d{2})(\d{2})", fichier)
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31:
        date_pub = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    if not exercice and date_pub:
        # Comptes annuels publiés avant octobre : exercice précédent ; rapports infra-annuels : même année.
        an, mois = int(date_pub[:4]), int(date_pub[5:7])
        exercice = str(an - 1 if periode in ("A", "T4") and mois <= 9 else an)

    if re.search(r"provisoire|non audite|non certifie", t):
        statut = "provisoire"
    elif re.search(r"approuve|certifie|audite|commissaires aux comptes|definitif|apres ago", t):
        statut = "audite"
    else:
        statut = ""

    return {"type": type_, "periode": periode, "exercice": exercice,
            "statut": statut, "date_publication": date_pub}


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------

def charger_catalogue(chemin: Path = CATALOGUE) -> list[dict]:
    if not chemin.exists():
        return []
    with open(chemin, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def enregistrer_catalogue(lignes: list[dict], chemin: Path = CATALOGUE) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    lignes = sorted(lignes, key=lambda r: (r["ticker"], r["date_publication"], r["url"]), reverse=False)
    lignes.sort(key=lambda r: r["ticker"])
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLONNES, extrasaction="ignore")
        w.writeheader()
        w.writerows(lignes)


def fusionner(existant: list[dict], nouveaux: list[dict]) -> tuple[list[dict], int]:
    """Ajoute les rapports inconnus (clé : URL) et reclasse les autres. Renvoie (catalogue, nb ajoutés)."""
    par_url = {r["url"]: r for r in existant}
    ajoutes = 0
    for r in nouveaux:
        if r["url"] not in par_url:
            ajoutes += 1
        par_url[r["url"]] = r
    return list(par_url.values()), ajoutes


def lire_emetteur(session, slug: str, complet: bool) -> list[dict]:
    ticker = SLUG_RAPPORTS_TO_TICKER[slug]
    lignes, page = [], 0
    while page < MAX_PAGES:
        r = session.get(BASE + slug, params={"page": page} if page else None, timeout=60)
        r.raise_for_status()
        trouves = lire_page(r.text)
        for titre, url in trouves:
            lignes.append({"ticker": ticker, "slug": slug, "titre": titre, "url": url,
                           **classer(titre, url)})
        if not complet or not trouves or not a_page_suivante(r.text, page):
            break
        page += 1
    return lignes


def executer(complet: bool = False, slugs: list[str] | None = None) -> None:
    session = create_session(verify=False, logger=log)
    slugs = slugs or list(SLUG_RAPPORTS_TO_TICKER)
    catalogue = charger_catalogue()
    if not catalogue:
        complet = True          # premier passage : on lit tout l'historique
    log.info(f"RAPPORTS SOCIÉTÉS : {len(slugs)} émetteurs, mode {'complet' if complet else 'première page'}")
    total = 0
    for i, slug in enumerate(slugs, 1):
        try:
            lignes = lire_emetteur(session, slug, complet)
        except Exception as e:  # noqa: BLE001
            log.error(f"[{i}/{len(slugs)}] {slug} : {e}")
            continue
        catalogue, ajoutes = fusionner(catalogue, lignes)
        total += ajoutes
        log.info(f"[{i}/{len(slugs)}] {slug} -> {SLUG_RAPPORTS_TO_TICKER[slug]} : "
                 f"{len(lignes)} rapports lus, {ajoutes} nouveaux")
        enregistrer_catalogue(catalogue)        # sauvegarde au fil de l'eau
    log.info(f"Terminé : {total} nouveaux rapports, {len(catalogue)} au catalogue")


if __name__ == "__main__":
    args = [a.lower() for a in sys.argv[1:]]
    if args and args[0] == "test":
        executer(complet=True, slugs=args[1:] or ["sonatel"])
    else:
        executer(complet=bool(args and args[0] == "complet"))
