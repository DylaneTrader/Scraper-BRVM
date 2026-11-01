"""
Liste centralisée des tickers BRVM (actions + indices).
Source de vérité unique partagée entre les scrapers.

Actions : 49 sociétés cotées (BBGC.ci, Bridge Bank Group CI, cotée depuis le 23/09/2026) (source : https://www.sikafinance.com/marches/aaz)
  Note : SVOC.ci (Solibra) a une fiche société mais pas d'historique de cours
  exposé par l'API Sikafinance (toujours 'nodata').
  Les nouvelles introductions sont détectées automatiquement (`decouvrir_actions`,
  appelée au début du scraping quotidien) et enregistrées dans
  data/titres_decouverts.json : tous les scrapers les reprennent via ACTIONS.

Indices : 13 indices vivants sur Sikafinance (les anciens indices sectoriels
BRVMAG/BRVMAS/BRVMDI/BRVMFI/BRVMIN/BRVMTR/BRVMSP ont été remplacés par la
refonte sectorielle BRVM 2023 → BRVM-CB/CD/EN/IN/SF/SP/TEL).
"""

import html
import json
import re
from datetime import date
from pathlib import Path

URL_LISTE = "https://www.sikafinance.com/marches/aaz"
FICHIER_DECOUVERTS = Path(__file__).resolve().parent.parent / "data" / "titres_decouverts.json"
# En dessous, la page a sans doute changé de structure : on n'en tire rien.
MIN_TITRES_LISTE = 30

ACTIONS_FIXES = [
    "ABJC.ci",
    "BBGC.ci",
    "BICC.ci",
    "BICB.bj",
    "BNBC.ci",
    "BOAB.bj",
    "BOABF.bf",
    "BOAC.ci",
    "BOAM.ml",
    "BOAN.ne",
    "BOAS.sn",
    "CABC.ci",
    "CBIBF.bf",
    "CFAC.ci",
    "CIEC.ci",
    "ECOC.ci",
    "ETIT.tg",
    "FTSC.ci",
    "LNBB.bj",
    "NEIC.ci",
    "NSBC.ci",
    "NTLC.ci",
    "ONTBF.bf",
    "ORAC.ci",
    "ORGT.tg",
    "PALC.ci",
    "PRSC.ci",
    "SAFC.ci",
    "SCRC.ci",
    "SDCC.ci",
    "SDSC.ci",
    "SEMC.ci",
    "SGBC.ci",
    "SHEC.ci",
    "SIBC.ci",
    "SICC.ci",
    "SIVC.ci",
    "SLBC.ci",
    "SMBC.ci",
    "SNTS.sn",
    "SOGC.ci",
    "SPHC.ci",
    "STAC.ci",
    "STBC.ci",
    "SVOC.ci",
    "TTLC.ci",
    "TTLS.sn",
    "UNLC.ci",
    "UNXC.ci",
]


def titres_decouverts() -> dict:
    """Titres ajoutés automatiquement : {ticker: {"nom", "decouvert_le"}}."""
    try:
        return json.loads(FICHIER_DECOUVERTS.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


ACTIONS = ACTIONS_FIXES + sorted(t for t in titres_decouverts() if t not in ACTIONS_FIXES)


def lire_liste_sikafinance(page: str) -> dict[str, str]:
    """Actions de la page « A à Z » de Sikafinance : {ticker: nom}.

    Les actions sont les liens /marches/cotation_<TICKER>.<pays> ; le nom vient
    de la liste déroulante de la même page (<option value="TICKER">NOM</option>).
    """
    tickers = set(re.findall(r"/marches/cotation_([A-Za-z0-9]+\.[a-z]{2})(?![a-z])", page))
    noms = {v: html.unescape(n).strip() for v, n in re.findall(r'<option value="([^"]+)">([^<]+)</option>', page)}
    return {t: noms.get(t, t) for t in sorted(tickers)}


def decouvrir_actions(session) -> tuple[list[str], list[str]]:
    """Compare la cote de Sikafinance à ACTIONS.

    Les nouveaux titres sont ajoutés à ACTIONS (en place, pour le scraping en
    cours) et à data/titres_decouverts.json (pour les scrapers suivants et les
    jours d'après). Les titres absents de la cote ne sont jamais retirés
    automatiquement (suspension possible) : ils sont seulement signalés.

    Rend (nouveaux, absents_de_la_cote).
    """
    resp = session.get(URL_LISTE, timeout=30)
    resp.raise_for_status()
    cote = lire_liste_sikafinance(resp.text)
    if len(cote) < MIN_TITRES_LISTE:
        raise ValueError(f"liste Sikafinance incomplète ({len(cote)} titres) : structure de page changée ?")

    nouveaux = [t for t in cote if t not in ACTIONS]
    absents = [t for t in ACTIONS if t not in cote]
    if nouveaux:
        connus = titres_decouverts()
        for t in nouveaux:
            connus[t] = {"nom": cote[t], "decouvert_le": date.today().isoformat()}
            ACTIONS.append(t)
        FICHIER_DECOUVERTS.parent.mkdir(parents=True, exist_ok=True)
        FICHIER_DECOUVERTS.write_text(json.dumps(connus, ensure_ascii=False, indent=2), encoding="utf-8")
    return nouveaux, absents

INDICES = [
    "BRVMC",
    "BRVM30",
    "BRVMPR",
    "BRVMPA",
    "BRVM-CB",
    "BRVM-CD",
    "BRVM-EN",
    "BRVM-IN",
    "BRVM-SF",
    "BRVM-TEL",
    "CAPIBRVM",
    "SIKAIDX",
    "SIKATR",
]


def safe_filename(ticker: str) -> str:
    """Convertit un ticker en nom de fichier sûr (ex: BRVM-CB -> BRVM_CB)."""
    return ticker.replace(".", "_").replace("-", "_")
