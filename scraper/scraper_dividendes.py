"""
Scraper Dividendes BRVM - Unifié (brvm.org + sikafinance.com)
=============================================================
Source unique de vérité pour les dividendes BRVM. Consomme les deux
sources et produit UN SEUL jeu de fichiers fusionné.

Sources :
  - brvm.org  : paiements officiels (pagination complète), avec PDF d'avis
  - sikafinance.com : dividendes à venir + historique pluriannuel + rendements

Règles de fusion (BRVM = officiel, prioritaire), clé = (Ticker, Exercice) :
  - Date_Detachement / Date_Paiement : BRVM si date ISO valide, sinon Sika
  - Montant_Net_FCFA                : BRVM (warning si écart > 0.01 vs Sika), au nominal actuel,
                                      net au taux par défaut du particulier si le publié est brut
  - Montant_Brut_FCFA, Nature_Montant : brut au nominal actuel quand le montant publié est brut
                                      (titres ivoiriens, exercice 2024 et suivants : ``fiscalite``)
  - Montant_Publie_FCFA             : montant publié par la source retenue
  - Rapport_Division                : rapport des divisions intégrées appliqué au montant publié
  - Origine_Montant                 : brvm.org, sikafinance.com ou correction
  - Rendement_Pct                   : Sika uniquement (BRVM ne le publie pas)
  - Avis_URL / Avis_Path            : BRVM uniquement
  - Statut                          : recalculé après fusion (A venir / Passé / A préciser)
  - deux lignes brvm.org pour un même (Ticker, Exercice) : la plus complète (date ex-dividende,
    montant, date de paiement, avis), complétée par l'autre ; brvm.org double parfois une ligne
    complète d'une ligne sans date ex-dividende ou au montant illisible (« 78 FCFÀ »)
  - exercice du tableau contredit par le nom de l'avis (« exercice_2023 ») et par l'année de
    paiement moins un : celui de l'avis (SGBCI, payé le 25/06/2024, étiqueté 2022)

Après la fusion :
  - corrections vérifiées de ``corrections_dividendes.csv`` (dates, montant publié, nature), avec leur
    motif dans la colonne Correction ;
  - date de détachement manquante d'un dividende payé : 2 séances avant le paiement (1 à partir de
    2026), écart observé 9 fois sur 10 sur brvm.org de 2016 à 2025 ; Detachement_Estime vrai.

Nominal actuel : la BRVM publie chaque dividende au nominal de l'époque, alors que l'historique des
cours de data/actions (Sikafinance) intègre les fractionnements et attributions d'actions gratuites
passés. Un montant BRVM détaché avant une de ces opérations (``operations_titres.INTEGREES``) est
divisé par leur rapport : SITAB, 07/06/2016, 8 150 FCFA publiés, 407,50 FCFA après le
fractionnement par 20 du 27/07/2018. Les montants de Sikafinance sont déjà au nominal actuel. Une
opération à venir (``operations_titres.OPERATIONS``) n'est pas convertie ici : les lecteurs de
data/ l'appliquent au chargement.

Sorties dans data/dividendes/ :
  - dividendes.csv          : tout (toutes années, tous statuts)
  - dividendes.json         : snapshot complet avec métadonnées
  - dividendes_a_venir.csv  : vue filtrée (Statut = 'A venir')
  - dividendes_passes.csv   : vue filtrée (Statut = 'Passé')
Les PDF d'avis BRVM sont téléchargés dans data/avis_dividendes/<TICKER>/.

Lance simplement : python scraper_dividendes.py
"""

from __future__ import annotations

import bisect
import json
import re
import sys
import time
import urllib3
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup

from brvm_emetteur_mapping import lookup_ticker, lookup_brvm
from brvm_common import (
    create_session as _create_session,
    setup_logging,
    parse_date_slash as parse_date,
    parse_date_fr,
    parse_float,
)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fiscalite as F  # noqa: E402  (IRVM : brut et net, définition unique du dépôt)
import operations_titres as OT  # noqa: E402  (opérations sur titres : table unique du dépôt)

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SIKA_BASE = "https://www.sikafinance.com"
SIKA_URL = SIKA_BASE + "/marches/dividendes"

BRVM_BASE = "https://www.brvm.org"
BRVM_URL = BRVM_BASE + "/fr/esv/paiement-de-dividendes"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "dividendes"
AVIS_DIR = PROJECT_ROOT / "data" / "avis_dividendes"
CORRECTIONS_CSV = Path(__file__).resolve().parent / "corrections_dividendes.csv"

BRUT_DEPUIS_EXERCICE = 2024  # brvm.org publie le brut des titres ivoiriens : l'IRVM dépend du porteur

# brvm.org impose « Crawl-delay: 10 » dans son robots.txt : la session (conformite.SessionPolie)
# espace automatiquement les requêtes de 10 s au moins. Ces délais s'y ajoutent.
REQUEST_DELAY = 0.8   # politesse entre pages
AVIS_DELAY = 0.5      # politesse entre téléchargements PDF
MAX_PAGES = 100       # garde-fou pagination
TIMEOUT = 30

# Anciens fichiers produits par les versions précédentes (mono-source) : nettoyés.
LEGACY_FILES = [
    "dividendes_historique.csv",
    "dividendes_brvm.csv",
    "dividendes_brvm.json",
]

log = setup_logging()

# Cache-buster d'en-têtes commun aux deux sources (contournement caches CDN)
_NO_CACHE = {"Cache-Control": "no-cache", "Pragma": "no-cache"}


def create_session(verify: bool = True) -> requests.Session:
    """Session requests partagée. verify=False pour brvm.org (chaîne de certif intermédiaire)."""
    return _create_session(extra_headers=_NO_CACHE, verify=verify, logger=log)


# ---------------------------------------------------------------------------
# Helpers de parsing
# ---------------------------------------------------------------------------

TICKER_RE = re.compile(r"cotation_([A-Za-z0-9\-]+\.[a-z]{2})", re.IGNORECASE)


def extract_ticker(a_tag) -> str:
    """Extrait le ticker depuis un href /marches/cotation_XXX.yy"""
    if not a_tag:
        return ""
    m = TICKER_RE.search(a_tag.get("href", ""))
    return m.group(1) if m else ""


def _is_iso(d) -> bool:
    return isinstance(d, str) and bool(re.match(r"^\d{4}-\d{2}-\d{2}$", d))


def _year_from_iso(date_iso: str) -> str:
    return date_iso[:4] if _is_iso(date_iso) else ""


# ---------------------------------------------------------------------------
# Scraping sikafinance.com
# ---------------------------------------------------------------------------


def fetch_sika_page(session: requests.Session) -> BeautifulSoup:
    # Cache-buster en query string pour contourner tout cache CDN
    url = f"{SIKA_URL}?_={int(time.time())}"
    resp = session.get(url, timeout=TIMEOUT)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "lxml")


def parse_sika_a_venir(soup: BeautifulSoup, today: datetime) -> list[dict]:
    """Table #tbdDiv : Date détachement | Nom | Montant | Rendement."""
    table = soup.find("table", id="tbdDiv")
    if not table:
        log.warning("[SIKA] Table 'tbdDiv' introuvable")
        return []

    data = []
    for tr in table.find_all("tr")[1:]:
        tds = tr.find_all("td")
        if len(tds) < 4:
            continue
        nom_cell = tds[1]
        ticker = extract_ticker(nom_cell.find("a"))
        date_iso = parse_date(tds[0].get_text(strip=True))

        if _is_iso(date_iso):
            d = datetime.strptime(date_iso, "%Y-%m-%d")
            statut = "Passé" if d.date() < today.date() else "A venir"
        else:
            statut = "A préciser"

        data.append({
            "Date_Detachement": date_iso,
            "Statut": statut,
            "Ticker": ticker,
            "Nom_Canonique": lookup_ticker(ticker),
            "Nom": nom_cell.get_text(strip=True),
            "Source": "sikafinance.com",
            "Montant_Net_FCFA": parse_float(tds[2].get_text(strip=True)),
            "Rendement_Pct": parse_float(tds[3].get_text(strip=True)),
        })
    return data


def parse_sika_historique(soup: BeautifulSoup) -> list[dict]:
    """Table #tblDiv2 : Nom | Div. YYYY | Rend. YYYY | Div. YYYY+1 | ..."""
    table = soup.find("table", id="tblDiv2")
    if not table:
        log.warning("[SIKA] Table 'tblDiv2' introuvable")
        return []

    rows = table.find_all("tr")
    headers = [th.get_text(strip=True) for th in rows[0].find_all(["th", "td"])]

    # Identifier les colonnes (Div. YYYY, Rend. YYYY)
    year_cols: list[tuple[int, int, str]] = []
    i = 1
    while i < len(headers):
        m_div = re.match(r"Div\.\s*(\d{4})", headers[i])
        if m_div:
            year = m_div.group(1)
            idx_rend = i + 1
            if idx_rend < len(headers) and re.match(rf"Rend\.\s*{year}", headers[idx_rend]):
                year_cols.append((i, idx_rend, year))
                i = idx_rend + 1
                continue
        i += 1

    data = []
    for tr in rows[1:]:
        tds = tr.find_all("td")
        if not tds:
            continue
        nom_cell = tds[0]
        ticker = extract_ticker(nom_cell.find("a"))
        row = {
            "Ticker": ticker,
            "Nom_Canonique": lookup_ticker(ticker),
            "Nom": nom_cell.get_text(strip=True).replace("\xa0", " "),
            "Source": "sikafinance.com",
        }
        for idx_div, idx_rend, year in year_cols:
            div_txt = tds[idx_div].get_text(strip=True) if idx_div < len(tds) else ""
            rend_txt = tds[idx_rend].get_text(strip=True) if idx_rend < len(tds) else ""
            row[f"Div_{year}"] = parse_float(div_txt)
            row[f"Rend_{year}_Pct"] = parse_float(rend_txt)
        data.append(row)
    return data


# ---------------------------------------------------------------------------
# Scraping brvm.org
# ---------------------------------------------------------------------------


def fetch_brvm_page(session: requests.Session, page: int) -> BeautifulSoup:
    url = BRVM_URL if page == 0 else f"{BRVM_URL}?page={page}"
    resp = session.get(url, timeout=TIMEOUT)
    resp.raise_for_status()
    resp.encoding = "utf-8"
    return BeautifulSoup(resp.text, "lxml")


def find_dividend_table(soup: BeautifulSoup):
    """Identifie le tableau des dividendes par ses en-têtes."""
    for table in soup.find_all("table"):
        headers = [th.get_text(strip=True).lower() for th in table.find_all("th")]
        if any("emetteur" in h for h in headers) and any("dividende" in h for h in headers):
            return table
    return None


def detect_last_page(soup: BeautifulSoup) -> int:
    """Lit le pager pour connaître l'index de page max."""
    last = 0
    for a in soup.find_all("a", href=True):
        m = re.search(r"[?&]page=(\d+)", a["href"])
        if m:
            last = max(last, int(m.group(1)))
    return last


# Colonnes du tableau brvm.org, repérées par leur titre : certaines pages insèrent « Date ex-coupon »
# avant « Date ex-dividende », ce qui décale la date et le montant d'une colonne.
_TITRES_BRVM = {"emetteur": "emetteur", "obligation": "obligation", "action": "action", "exercice": "exercice",
                "paiement": "paiement", "ex_coupon": "excoupon", "ex_dividende": "exdividende", "montant": "montant"}
_ORDRE_BRVM = {"emetteur": 0, "obligation": 1, "action": 2, "exercice": 3, "paiement": 4, "ex_dividende": 5,
               "montant": 6}


def colonnes_brvm(table) -> dict[str, int]:
    """Position de chaque colonne d'après les titres du tableau ; à défaut, l'ordre habituel
    (Emetteur | Obligation | Action | Exercice | Date paiement | Date ex-div | Montant | Avis)."""
    titres = [re.sub(r"[\s\-‐‑]", "", th.get_text(" ", strip=True).lower()) for th in table.find_all("th")]
    pos = {}
    for cle, motif in _TITRES_BRVM.items():
        i = next((k for k, t in enumerate(titres) if motif in t), None)
        if i is not None:
            pos[cle] = i
    return pos if {"emetteur", "exercice", "paiement", "ex_dividende", "montant"} <= pos.keys() else dict(_ORDRE_BRVM)


_UNITE_FCFA = re.compile(r"F\s*C\s*F\s*[AÀ]|F\s*CFA|FCA|CFA|XOF", re.IGNORECASE)
_DEVISE_ETRANGERE = re.compile(r"\$|dollar|cent", re.IGNORECASE)


def montant_fcfa(texte) -> float | None:
    """Montant du tableau de brvm.org, saisi à la main : « 1 740 FCFA », « 425 F CFA », « XOF 8 »,
    « 79,58 FCA », « 113,5125 FCF A », « 3 839 FCA net par action ». None pour un montant en dollars
    (ETI : « 0,16 cents de dollars », converti par corrections_dividendes.csv) ou illisible."""
    if texte is None:
        return None
    t = str(texte)
    if _DEVISE_ETRANGERE.search(t):
        return None
    t = re.sub(r"net\s+par\s+action", "", t, flags=re.IGNORECASE)
    return parse_float(_UNITE_FCFA.sub("", t))


def parse_brvm_table(table) -> list[dict]:
    """Lignes du tableau des paiements, colonnes repérées par leur titre (``colonnes_brvm``). Date de
    détachement : la date ex-dividende, à défaut la date ex-coupon."""
    rows = table.find_all("tr")
    if not rows:
        return []
    pos = colonnes_brvm(table)
    out = []
    for tr in rows[1:]:
        tds = tr.find_all("td")
        if not tds:
            continue
        cells = [td.get_text(" ", strip=True) for td in tds]
        if len(cells) <= pos["montant"]:
            continue

        def cellule(cle: str) -> str:
            i = pos.get(cle)
            return cells[i] if i is not None and i < len(cells) else ""

        # Lien PDF "Avis"
        avis_link = ""
        for td in tds:
            a = td.find("a", href=True)
            if a and "telecharger" in a.get_text(strip=True).lower():
                avis_link = urljoin(BRVM_BASE, a["href"])
                break
            if a and a["href"].lower().endswith(".pdf"):
                avis_link = urljoin(BRVM_BASE, a["href"])
                break

        emetteur = cellule("emetteur")
        date_exdiv_raw = cellule("ex_dividende") or cellule("ex_coupon")
        ticker, nom_canonique = lookup_brvm(emetteur)
        if not ticker and emetteur:
            log.warning(f"[BRVM] Emetteur sans ticker mappé : '{emetteur}'")

        out.append({
            "Ticker": ticker,
            "Nom_Canonique": nom_canonique,
            "Emetteur": emetteur,
            "Source": "brvm.org",
            "Obligation": cellule("obligation"),
            "Action": cellule("action"),
            "Exercice": cellule("exercice"),
            "Date_Paiement_Raw": cellule("paiement"),
            "Date_Paiement": parse_date_fr(cellule("paiement")),
            # Alias homogène avec Sika
            "Date_Detachement": parse_date_fr(date_exdiv_raw),
            "Date_Ex_Dividende_Raw": date_exdiv_raw,
            "Date_Ex_Dividende": parse_date_fr(date_exdiv_raw),
            "Montant_Net_FCFA": montant_fcfa(cellule("montant")),
            "Montant_Net_Raw": cellule("montant"),
            "Avis_URL": avis_link,
        })
    return out


# ---------------------------------------------------------------------------
# Collecte des sources
# ---------------------------------------------------------------------------


def collect_brvm() -> tuple[list[dict], list[int]]:
    """Récupère tous les paiements depuis brvm.org (pagination complète) ; rend aussi les
    pages qui n'ont pas pu être lues."""
    session = create_session(verify=False)
    log.info("[BRVM] Scraping brvm.org/fr/esv/paiement-de-dividendes")
    soup = fetch_brvm_page(session, 0)
    last = min(detect_last_page(soup), MAX_PAGES)
    log.info(f"[BRVM] Dernière page : {last} ({last + 1} pages)")

    records: list[dict] = []
    seen: set[tuple] = set()
    ratees: list[int] = []
    for page in range(0, last + 1):
        if page > 0:
            time.sleep(REQUEST_DELAY)
            try:
                soup = fetch_brvm_page(session, page)
            except Exception as e:
                log.error(f"[BRVM] Page {page} : {e}")
                ratees.append(page)
                continue
        table = find_dividend_table(soup)
        if not table:
            log.error(f"[BRVM] Page {page} : table introuvable (mise en page changée ?)")
            ratees.append(page)
            continue
        for r in parse_brvm_table(table):
            sig = (r["Ticker"], r["Exercice"], r["Date_Paiement"], r["Montant_Net_Raw"])
            if sig in seen:
                continue
            seen.add(sig)
            records.append(r)
    log.info(f"[BRVM] {len(records)} paiements collectés")
    return records, ratees


def lignes_existantes() -> int:
    """Nombre de lignes du dernier dividendes.json (0 s'il n'existe pas)."""
    chemin = OUTPUT_DIR / "dividendes.json"
    if not chemin.exists():
        return 0
    return int(json.loads(chemin.read_text(encoding="utf-8")).get("nb_records") or 0)


def collect_sika() -> tuple[list[dict], list[dict]]:
    """Récupère a_venir + historique depuis sikafinance.com."""
    session = create_session(verify=True)
    log.info("[SIKA] Scraping sikafinance.com/marches/dividendes")
    soup = fetch_sika_page(session)
    a_venir = parse_sika_a_venir(soup, datetime.now())
    historique = parse_sika_historique(soup)
    log.info(f"[SIKA] À venir : {len(a_venir)} | Historique : {len(historique)} sociétés")
    return a_venir, historique


# ---------------------------------------------------------------------------
# Normalisation vers le schéma unifié
# ---------------------------------------------------------------------------

_EXERCICE_FROM_PDF = re.compile(r"exercice[_\-]?(\d{4})", re.IGNORECASE)


def _clean_exercice(val) -> str:
    """Normalise l'exercice en string sans suffixe '.0'."""
    if val is None:
        return ""
    s = str(val).strip()
    if not s or s.lower() == "nan":
        return ""
    return s[:-2] if s.endswith(".0") else s


def _present(v) -> bool:
    return v is not None and not (isinstance(v, float) and pd.isna(v))


def au_nominal_actuel(montant, rapport: float):
    """Montant par action publié, divisé par le rapport des opérations intégrées aux cours depuis."""
    if not _present(montant) or rapport == 1:
        return montant
    return round(float(montant) / rapport, 4)


def nature_publiee(ticker: str, exercice) -> str:
    """« brut » pour un dividende ivoirien de l'exercice 2024 ou suivant tel que brvm.org le publie
    (l'IRVM dépend du porteur : 12 % pour un particulier, 10 % pour une personne morale), « net »
    sinon (retenue unique déjà faite). Exceptions : corrections_dividendes.csv (BOA CI 2024)."""
    e = str(exercice)
    return "brut" if ticker.endswith(".ci") and e.isdigit() and int(e) >= BRUT_DEPUIS_EXERCICE else "net"


def _ramener(r: dict) -> dict:
    """Ligne dont le montant est publié par la BRVM (ou corrigé) : rapport des opérations intégrées
    aux cours après le détachement (à défaut, après le paiement), montant au nominal actuel, brut et
    net au taux par défaut du particulier si le montant publié est brut."""
    publie = r.get("Montant_Publie_FCFA")
    jour = r.get("Date_Detachement") or r.get("Date_Paiement") or ""
    r["Rapport_Division"] = OT.rapport_integre(r["Ticker"], jour) if _present(publie) else 1.0
    montant = au_nominal_actuel(publie, r["Rapport_Division"])
    r["Nature_Montant"] = r.get("Nature_Montant") or nature_publiee(r["Ticker"], r.get("Exercice", ""))
    exceptionnel = r["Nature_Montant"] == F.NATURE_EXCEPTIONNEL
    brut = r["Nature_Montant"] in ("brut", F.NATURE_EXCEPTIONNEL) and _present(montant)
    r["Montant_Brut_FCFA"] = montant if brut else None
    taux = (F.TAUX_EXCEPTIONNEL if exceptionnel else F.TAUX_DEFAUT)[F.PROFIL_DEFAUT]
    r["Montant_Net_FCFA"] = round(F.net(float(montant), taux), 4) if brut else montant
    r.setdefault("Origine_Montant", "brvm.org")
    return r


def _completude(r: dict) -> tuple:
    return (_is_iso(r.get("Date_Detachement", "")), _present(r.get("Montant_Publie_FCFA")),
            _is_iso(r.get("Date_Paiement", "")), bool(r.get("Avis_URL")))


def _completer_brvm(a: dict, b: dict) -> dict:
    """Deux lignes BRVM pour un même (titre, exercice) : brvm.org publie parfois une ligne incomplète
    (date ex-dividende vide, montant illisible comme « 78 FCFÀ ») à côté de la ligne complète. La
    plus complète est gardée, complétée par l'autre ; le montant est ramené au nominal actuel."""
    meilleure, autre = (a, b) if _completude(a) >= _completude(b) else (b, a)
    out = {**meilleure, "_src": set(a["_src"]) | set(b["_src"])}
    for champ in ("Date_Detachement", "Date_Paiement", "Avis_URL"):
        if not out.get(champ):
            out[champ] = autre.get(champ, "")
    if not _present(out.get("Montant_Publie_FCFA")):
        out["Montant_Publie_FCFA"] = autre.get("Montant_Publie_FCFA")
    return _ramener(out)


def normalize_brvm(brvm_rows: list[dict]) -> list[dict]:
    """Convertit chaque ligne BRVM vers le schéma unifié, montant au nominal actuel."""
    out = []
    for r in brvm_rows:
        ticker = r.get("Ticker", "")
        if not ticker:
            continue  # lignes orphelines (Emetteur vide)
        exercice = _clean_exercice(r.get("Exercice"))
        m = _EXERCICE_FROM_PDF.search(r.get("Avis_URL", "") or "")
        avis = m.group(1) if m else ""
        dp = r.get("Date_Paiement", "") or ""
        # Fallback : inférer l'exercice depuis l'URL du PDF Avis
        if not exercice:
            exercice = avis
        # Tableau mal étiqueté : le nom de l'avis et l'année de paiement moins un concordent (SGBCI,
        # payé le 25/06/2024, avis « exercice_2023 », étiqueté 2022). Le nom seul ne suffit pas : il
        # se trompe aussi (SIB CI, payé le 19/06/2020 pour l'exercice 2019, avis « exercice_2020 »).
        elif avis and avis != exercice and _is_iso(dp) and int(avis) == int(dp[:4]) - 1:
            exercice = avis
        # Dernier recours : déduire de la Date_Paiement (année - 1)
        if not exercice and _is_iso(dp):
            exercice = str(int(dp[:4]) - 1)
        out.append(_ramener({
            "Ticker": ticker,
            "Nom_Canonique": r.get("Nom_Canonique") or lookup_ticker(ticker),
            "Exercice": exercice,
            "Date_Detachement": r.get("Date_Detachement", "") or "",
            "Date_Paiement": r.get("Date_Paiement", "") or "",
            "Montant_Publie_FCFA": r.get("Montant_Net_FCFA"),
            "Origine_Montant": "brvm.org",
            "Rendement_Pct": None,
            "Avis_URL": r.get("Avis_URL", "") or "",
            "_src": {"brvm.org"},
        }))
    return out


def normalize_sika(a_venir: list[dict], historique: list[dict]) -> list[dict]:
    """Convertit Sika (a_venir + historique) vers le schéma unifié.

    Convention BRVM : un dividende détaché en année N correspond à l'exercice N-1.
    L'historique est éclaté en lignes (Ticker, Exercice). Montants déjà au nominal actuel.
    """
    out: list[dict] = []

    for r in a_venir:
        ticker = r.get("Ticker", "")
        if not ticker:
            continue
        date_det = r.get("Date_Detachement", "")
        year_det = _year_from_iso(date_det)
        exercice = str(int(year_det) - 1) if year_det else str(datetime.now().year - 1)
        out.append({
            "Ticker": ticker,
            "Nom_Canonique": r.get("Nom_Canonique") or lookup_ticker(ticker),
            "Exercice": exercice,
            "Date_Detachement": date_det if _is_iso(date_det) else "",
            "Date_Paiement": "",
            "Montant_Net_FCFA": r.get("Montant_Net_FCFA"),
            "Montant_Publie_FCFA": r.get("Montant_Net_FCFA"),
            "Rapport_Division": 1.0,
            "Nature_Montant": "net",
            "Montant_Brut_FCFA": None,
            "Origine_Montant": "sikafinance.com",
            "Rendement_Pct": r.get("Rendement_Pct"),
            "Avis_URL": "",
            "_src": {"sikafinance.com"},
        })

    for r in historique:
        ticker = r.get("Ticker", "")
        if not ticker:
            continue
        for key, val in r.items():
            m = re.match(r"^Div_(\d{4})$", key)
            if not m or val in (None, "", "nan"):
                continue
            try:
                if pd.isna(val):
                    continue
            except Exception:
                pass
            year = m.group(1)
            out.append({
                "Ticker": ticker,
                "Nom_Canonique": r.get("Nom_Canonique") or lookup_ticker(ticker),
                "Exercice": year,
                "Date_Detachement": "",
                "Date_Paiement": "",
                "Montant_Net_FCFA": val,
                "Montant_Publie_FCFA": val,
                "Rapport_Division": 1.0,
                "Nature_Montant": "net",
                "Montant_Brut_FCFA": None,
                "Origine_Montant": "sikafinance.com",
                "Rendement_Pct": r.get(f"Rend_{year}_Pct"),
                "Avis_URL": "",
                "_src": {"sikafinance.com"},
            })
    return out


# ---------------------------------------------------------------------------
# Fusion BRVM > Sika
# ---------------------------------------------------------------------------


def _coalesce_date(brvm_val: str, sika_val: str) -> str:
    if _is_iso(brvm_val):
        return brvm_val
    if _is_iso(sika_val):
        return sika_val
    return ""


def _coalesce_montant(brvm_val, sika_val, ticker: str, exercice: str) -> float | None:
    """BRVM (au nominal actuel) gagne. Log warning si écart > 0.01 FCFA avec Sika."""
    if _present(brvm_val):
        if _present(sika_val):
            try:
                if abs(float(brvm_val) - float(sika_val)) > 0.01:
                    log.warning(
                        f"[FUSION] Montant divergent {ticker} exercice {exercice} : "
                        f"BRVM={brvm_val} vs Sika={sika_val} → BRVM gagne"
                    )
            except (TypeError, ValueError):
                pass
        return float(brvm_val)
    if _present(sika_val):
        return float(sika_val)
    return None


def merge(rows: list[dict]) -> list[dict]:
    """Fusionne les lignes par clé (Ticker, Exercice). BRVM prioritaire."""
    bucket: dict[tuple[str, str], dict] = {}
    for r in rows:
        key = (r["Ticker"], r["Exercice"])
        if key not in bucket:
            bucket[key] = {**r, "_src": set(r["_src"])}
            continue
        cur = bucket[key]
        if cur["_src"] == {"brvm.org"} and r["_src"] == {"brvm.org"}:
            bucket[key] = _completer_brvm(cur, r)           # doublon brvm.org, souvent une ligne incomplète
            continue
        cur_is_brvm = "brvm.org" in cur["_src"]
        new_is_brvm = "brvm.org" in r["_src"]
        brvm_row = cur if cur_is_brvm else (r if new_is_brvm else {})
        sika_row = cur if not cur_is_brvm else (r if not new_is_brvm else {})
        # la ligne dont vient le montant donne aussi le montant publié et le rapport appliqué
        origine = brvm_row if _present(brvm_row.get("Montant_Net_FCFA")) or not sika_row else sika_row

        bucket[key] = {
            "Ticker": cur["Ticker"],
            "Exercice": cur["Exercice"],
            "Nom_Canonique": cur.get("Nom_Canonique") or r.get("Nom_Canonique"),
            "Date_Detachement": _coalesce_date(
                brvm_row.get("Date_Detachement", ""), sika_row.get("Date_Detachement", "")),
            "Date_Paiement": _coalesce_date(
                brvm_row.get("Date_Paiement", ""), sika_row.get("Date_Paiement", "")),
            "Montant_Net_FCFA": _coalesce_montant(
                brvm_row.get("Montant_Net_FCFA"), sika_row.get("Montant_Net_FCFA"),
                cur["Ticker"], cur["Exercice"]),
            "Montant_Publie_FCFA": origine.get("Montant_Publie_FCFA"),
            "Rapport_Division": origine.get("Rapport_Division", 1.0),
            "Nature_Montant": origine.get("Nature_Montant", "net"),
            "Montant_Brut_FCFA": origine.get("Montant_Brut_FCFA"),
            "Origine_Montant": origine.get("Origine_Montant", ""),
            "Rendement_Pct": (
                sika_row.get("Rendement_Pct") if sika_row else cur.get("Rendement_Pct")),
            "Avis_URL": brvm_row.get("Avis_URL", "") or cur.get("Avis_URL", ""),
            "_src": cur["_src"] | r["_src"],
        }
    return list(bucket.values())


# ---------------------------------------------------------------------------
# Après la fusion : corrections vérifiées, dates de détachement estimées
# ---------------------------------------------------------------------------

_CHAMPS_CORRECTION = ["Ticker", "Exercice", "Date_Detachement", "Date_Paiement", "Montant_Publie_FCFA",
                      "Nature_Montant", "Motif"]


def lire_corrections(chemin: Path = CORRECTIONS_CSV) -> list[dict]:
    """corrections_dividendes.csv : une ligne par (titre, exercice) ; un champ vide ne change rien. Une
    ligne de nature ``brut_exceptionnel`` ajoute un dividende exceptionnel à côté de l'ordinaire du même
    exercice (FILTISAC, exercice 2024 : 1 320 FCFA ordinaires et 680,67 FCFA exceptionnels)."""
    if not Path(chemin).exists():
        return []
    df = pd.read_csv(chemin, sep=";", dtype=str, encoding="utf-8-sig", keep_default_na=False)
    manque = set(_CHAMPS_CORRECTION) - set(df.columns)
    if manque:
        raise ValueError(f"{Path(chemin).name} : colonnes absentes {sorted(manque)}")
    return [{k: str(v).strip() for k, v in r.items()} for r in df.to_dict("records")]


def appliquer_corrections(records: list[dict], corrections: list[dict]) -> int:
    """Remplace dates, montant publié (au nominal de l'époque) et nature du montant par les valeurs
    vérifiées ; un (titre, exercice) absent est créé. Le montant est recalculé (nominal actuel, brut et
    net) si la BRVM ou la correction le donne ; un montant de Sikafinance, déjà au nominal actuel,
    n'est pas touché. Le motif va dans la colonne Correction. Rend le nombre de corrections appliquées."""
    def _cle(r: dict) -> tuple:
        exc = r.get("Nature_Montant") == F.NATURE_EXCEPTIONNEL
        return (r["Ticker"], r["Exercice"]) + (("exceptionnel",) if exc else ())

    index = {_cle(r): r for r in records}
    for c in corrections:
        cle = _cle(c)
        r = index.get(cle)
        if r is None:
            r = {"Ticker": cle[0], "Nom_Canonique": lookup_ticker(cle[0]), "Exercice": cle[1],
                 "Date_Detachement": "", "Date_Paiement": "", "Montant_Net_FCFA": None,
                 "Montant_Publie_FCFA": None, "Rendement_Pct": None, "Avis_URL": "", "_src": set()}
            records.append(r)
            index[cle] = r
        for champ in ("Date_Detachement", "Date_Paiement"):
            if c.get(champ):
                if not _is_iso(c[champ]):
                    raise ValueError(f"Correction {cle} : {champ} « {c[champ]} » n'est pas une date AAAA-MM-JJ")
                r[champ] = c[champ]
        if c.get("Montant_Publie_FCFA"):
            r["Montant_Publie_FCFA"] = float(c["Montant_Publie_FCFA"].replace(",", "."))
            r["Origine_Montant"] = "correction"
        if c.get("Nature_Montant"):
            if c["Nature_Montant"] not in ("brut", "net", F.NATURE_EXCEPTIONNEL):
                raise ValueError(f"Correction {cle} : Nature_Montant « {c['Nature_Montant']} » "
                                 f"(brut, net ou {F.NATURE_EXCEPTIONNEL})")
            r["Nature_Montant"] = c["Nature_Montant"]
        if r.get("Origine_Montant", "brvm.org") in ("brvm.org", "correction"):
            _ramener(r)
        r["Correction"] = c.get("Motif", "")
        r["_src"] = set(r.get("_src", set())) | {"correction"}
    return len(corrections)


@lru_cache(maxsize=1)
def _seances_brvm() -> tuple[str, ...]:
    """Séances de la BRVM (dates de BRVMC dans data/indices), vide si le fichier manque."""
    try:
        dates = pd.read_csv(PROJECT_ROOT / "data" / "indices" / "BRVMC_historique.csv", sep=";",
                            usecols=["Date"], encoding="utf-8-sig")["Date"]
    except Exception:  # noqa: BLE001 (fichier absent ou illisible : jours ouvrés)
        return ()
    return tuple(sorted(pd.to_datetime(dates, errors="coerce").dropna().dt.strftime("%Y-%m-%d").unique()))


def detachement_estime(paiement: str) -> str:
    """Date de détachement d'après la date de paiement : 2 séances avant (1 à partir de 2026), l'écart
    publié par brvm.org 9 fois sur 10 de 2016 à 2025 (1 en 2026). Séances de BRVMC (un jour férié est
    sauté : SOLIBRA, paiement le 06/06/2019, détachement le 03/06 et non le 04, Korité), à défaut
    jours ouvrés."""
    jours = 1 if paiement[:4] >= "2026" else 2
    seances = _seances_brvm()
    if seances and seances[0] <= paiement <= seances[-1]:
        i = bisect.bisect_left(seances, paiement)          # séances strictement avant le paiement : [:i]
        if i >= jours:
            return seances[i - jours]
    return str(np.busday_offset(np.datetime64(paiement), -jours, roll="backward"))


def estimer_detachements(records: list[dict]) -> int:
    """Dividende payé, montant connu, détachement inconnu : date estimée (``detachement_estime``),
    Detachement_Estime vrai. Sans elle, le dividende n'est crédité nulle part. Rend le nombre estimé."""
    n = 0
    for r in records:
        if _is_iso(r.get("Date_Detachement", "")) or not _is_iso(r.get("Date_Paiement", "")) \
                or not _present(r.get("Montant_Net_FCFA")):
            continue
        r["Date_Detachement"] = detachement_estime(r["Date_Paiement"])
        r["Detachement_Estime"] = True
        if r.get("Origine_Montant", "brvm.org") in ("brvm.org", "correction"):
            _ramener(r)  # le rapport des divisions intégrées dépend de la date
        n += 1
    return n


# ---------------------------------------------------------------------------
# Avis PDF
# ---------------------------------------------------------------------------


def _avis_local_path(ticker: str, exercice: str, avis_url: str) -> Path:
    """data/avis_dividendes/<TICKER>/<EXERCICE>_<basename>.pdf"""
    basename = avis_url.rsplit("/", 1)[-1] or "avis.pdf"
    if not basename.lower().endswith(".pdf"):
        basename += ".pdf"
    prefix = f"{exercice}_" if exercice else ""
    return AVIS_DIR / ticker / f"{prefix}{basename}"


def download_avis(records: list[dict]) -> dict[tuple[str, str], str]:
    """Télécharge les PDF d'avis BRVM (skip si déjà présent).

    Retourne un mapping (Ticker, Exercice) -> chemin local relatif au projet.
    """
    AVIS_DIR.mkdir(parents=True, exist_ok=True)
    session = create_session(verify=False)

    paths: dict[tuple[str, str], str] = {}
    n_download = n_skip = n_fail = 0

    for r in records:
        url = r.get("Avis_URL", "")
        ticker = r.get("Ticker", "")
        if not url or not ticker:
            continue
        exercice = r.get("Exercice", "")
        path = _avis_local_path(ticker, exercice, url)
        rel = path.relative_to(PROJECT_ROOT).as_posix()

        if path.exists() and path.stat().st_size > 0:
            paths[(ticker, exercice)] = rel
            n_skip += 1
            continue

        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            resp = session.get(url, timeout=60, stream=True)
            resp.raise_for_status()
            with open(path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=16384):
                    if chunk:
                        f.write(chunk)
            if path.stat().st_size == 0:
                raise RuntimeError("fichier vide")
            paths[(ticker, exercice)] = rel
            n_download += 1
            log.info(f"[AVIS] {ticker} {exercice} -> {rel}")
        except Exception as e:
            log.warning(f"[AVIS] échec {ticker} {exercice} ({url}) : {e}")
            n_fail += 1
            if path.exists() and path.stat().st_size == 0:
                path.unlink()
        finally:
            time.sleep(AVIS_DELAY)

    log.info(f"[AVIS] téléchargés : {n_download} | cache : {n_skip} | échecs : {n_fail}")
    return paths


# ---------------------------------------------------------------------------
# Statut & sortie
# ---------------------------------------------------------------------------


def compute_statut(row: dict, today: datetime) -> str:
    d = row.get("Date_Detachement", "")
    if not _is_iso(d):
        return "A préciser"
    dt = datetime.strptime(d, "%Y-%m-%d").date()
    return "Passé" if dt < today.date() else "A venir"


def to_dataframe(records: list[dict], now: datetime) -> pd.DataFrame:
    rows = [{
        "Ticker": r["Ticker"],
        "Nom_Canonique": r.get("Nom_Canonique", ""),
        "Exercice": r["Exercice"],
        "Statut": compute_statut(r, now),
        "Date_Detachement": r.get("Date_Detachement", ""),
        "Detachement_Estime": bool(r.get("Detachement_Estime", False)),
        "Date_Paiement": r.get("Date_Paiement", ""),
        "Montant_Net_FCFA": r.get("Montant_Net_FCFA"),
        "Montant_Brut_FCFA": r.get("Montant_Brut_FCFA"),
        "Nature_Montant": r.get("Nature_Montant", "net"),
        "Montant_Publie_FCFA": r.get("Montant_Publie_FCFA"),
        "Rapport_Division": r.get("Rapport_Division", 1.0),
        "Origine_Montant": r.get("Origine_Montant", ""),
        "Rendement_Pct": r.get("Rendement_Pct"),
        "Avis_URL": r.get("Avis_URL", ""),
        "Avis_Path": r.get("Avis_Path", ""),
        "Correction": r.get("Correction", ""),
        "Sources": ",".join(sorted(r.get("_src", set()))),
    } for r in records]
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df = df.sort_values(
        by=["Exercice", "Date_Paiement", "Ticker"],
        ascending=[False, False, True],
        na_position="last",
    ).reset_index(drop=True)
    df.insert(0, "Date_Scraping", now.strftime("%Y-%m-%d"))
    return df


def cleanup_legacy():
    for name in LEGACY_FILES:
        path = OUTPUT_DIR / name
        if path.exists():
            path.unlink()
            log.info(f"[CLEANUP] supprimé : {path.name}")


def save(df: pd.DataFrame, now: datetime):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cleanup_legacy()

    csv_path = OUTPUT_DIR / "dividendes.csv"
    df.to_csv(csv_path, index=False, encoding="utf-8-sig", sep=";", decimal=",")
    log.info(f"-> {csv_path} ({len(df)} lignes)")

    avenir = df[df["Statut"] == "A venir"]
    passes = df[df["Statut"] == "Passé"]
    apreciser = df[df["Statut"] == "A préciser"]

    p1 = OUTPUT_DIR / "dividendes_a_venir.csv"
    avenir.to_csv(p1, index=False, encoding="utf-8-sig", sep=";", decimal=",")
    log.info(f"-> {p1} ({len(avenir)} à venir)")

    p2 = OUTPUT_DIR / "dividendes_passes.csv"
    passes.to_csv(p2, index=False, encoding="utf-8-sig", sep=";", decimal=",")
    log.info(f"-> {p2} ({len(passes)} passés)")

    snapshot = {
        "date_scraping": now.strftime("%Y-%m-%d %H:%M:%S"),
        "sources": ["brvm.org", "sikafinance.com"],
        "nb_records": len(df),
        "nb_a_venir": len(avenir),
        "nb_passes": len(passes),
        "nb_a_preciser": len(apreciser),
        "records": df.where(pd.notna(df), None).to_dict(orient="records"),
    }
    json_path = OUTPUT_DIR / "dividendes.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2, default=str)
    log.info(f"-> {json_path}")


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


def run() -> int:
    """Code de sortie : 1 (et fichiers inchangés) si la collecte est incomplète."""
    start = time.time()
    now = datetime.now()

    brvm_raw, pages_ratees = collect_brvm()
    if pages_ratees:
        log.error(f"[BRVM] {len(pages_ratees)} page(s) non lue(s) ({pages_ratees}) : collecte incomplète, "
                  "fichiers des dividendes conservés tels quels")
        return 1
    sika_avenir, sika_hist = collect_sika()

    brvm_norm = normalize_brvm(brvm_raw)
    sika_norm = normalize_sika(sika_avenir, sika_hist)
    log.info(f"[NORMALISE] BRVM={len(brvm_norm)} | Sika={len(sika_norm)}")
    convertis = sum(1 for r in brvm_norm if r["Rapport_Division"] != 1)
    log.info(f"[NOMINAL] {convertis} montants BRVM ramenés au nominal actuel (operations_titres.INTEGREES)")

    merged = merge(brvm_norm + sika_norm)
    log.info(f"[FUSION] {len(merged)} lignes uniques (Ticker, Exercice)")
    n_corr = appliquer_corrections(merged, lire_corrections())
    n_est = estimer_detachements(merged)
    n_brut = sum(1 for r in merged if r.get("Nature_Montant") == "brut")
    log.info(f"[CORRECTIONS] {n_corr} appliquées ; {n_est} dates de détachement estimées ; "
             f"{n_brut} montants bruts (net au taux du profil fiscal à la lecture)")

    avis_paths = download_avis(merged)
    for r in merged:
        r["Avis_Path"] = avis_paths.get((r["Ticker"], r["Exercice"]), "")

    df = to_dataframe(merged, now)
    if not df.empty:
        log.info(
            f"[STATUT] À venir : {(df['Statut'] == 'A venir').sum()} | "
            f"Passés : {(df['Statut'] == 'Passé').sum()} | "
            f"À préciser : {(df['Statut'] == 'A préciser').sum()}"
        )

    avant = lignes_existantes()
    if len(df) < avant:
        log.error(f"[CONTROLE] {len(df)} lignes contre {avant} dans le fichier actuel : collecte jugée "
                  "incomplète, fichiers des dividendes conservés tels quels")
        return 1
    save(df, now)
    log.info(f"Terminé en {time.time() - start:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(run())
