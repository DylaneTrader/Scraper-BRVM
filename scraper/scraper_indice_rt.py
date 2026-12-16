"""
BRVM Composite Total Return (dividendes réinvestis)
===================================================

La BRVM publie depuis 2025 un indice « BRVM – COMPOSITE TOTAL RETURN » : le Composite, dividendes
réinvestis. Sikafinance (source des historiques de ``scraper_brvm.py``) ne le diffuse pas, et
brvm.org n'en donne pas l'historique : seule la page des indices affiche la clôture de la dernière
séance. Ce relevé la recopie chaque jour dans ``data/indices/BRVMC_TR_historique.csv``, au format
des autres indices, pour construire l'historique au fil des séances.

Date de la séance : la page n'affiche que l'heure de mise à jour. La clôture du BRVM Composite lue
sur la même page est rapprochée des dernières séances de ``BRVMC_historique.csv`` (mis à jour juste
avant par ``scraper_brvm.py``) ; sans correspondance exacte, rien n'est écrit, pour ne jamais
attribuer une valeur à la mauvaise date.

Lancement : python scraper/scraper_indice_rt.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import pandas as pd
from bs4 import BeautifulSoup

try:
    from brvm_common import clean_ws, create_session, parse_float, setup_logging
except ImportError:  # pragma: no cover
    from scraper.brvm_common import clean_ws, create_session, parse_float, setup_logging

URL = "https://www.brvm.org/fr/indices/1000"
DOSSIER = Path(__file__).resolve().parents[1] / "data" / "indices"
FICHIER = DOSSIER / "BRVMC_TR_historique.csv"
COMPOSITE = DOSSIER / "BRVMC_historique.csv"
COLONNES = ["Date", "Ouverture", "Plus_Haut", "Plus_Bas", "Cloture", "Volume_Titres", "Volume_FCFA",
            "Variation_Pct"]
SEANCES_RAPPROCHEES = 5        # dernières séances du Composite où chercher la clôture lue
TOLERANCE = 0.005              # écart admis entre les deux clôtures (arrondi au centième)

log = setup_logging(Path(__file__).parent / "scraper.log", name="brvm.indice_rt")


def _nom(texte: str) -> str:
    """Nom d'indice comparable : majuscules, tirets et espaces normalisés."""
    t = clean_ws(texte).upper()
    for tiret in ("\u2013", "\u2014", "-"):      # demi-cadratin, cadratin, trait d'union
        t = t.replace(tiret, " ")
    return " ".join(t.split())


def lire_page(html: str) -> dict[str, float]:
    """Clôtures lues dans les tableaux de la page des indices : {nom normalisé: fermeture}.

    Colonnes attendues : Nom, Fermeture précédente, Fermeture, Variation (%), Variation 31 décembre (%)."""
    soup = BeautifulSoup(html, "html.parser")
    clotures: dict[str, float] = {}
    for table in soup.find_all("table"):
        lignes = table.find_all("tr")
        if not lignes:
            continue
        # en-tête : cellules th, ou première ligne en td selon le gabarit de la page
        entetes = [_nom(c.get_text()) for c in (table.find_all("th") or lignes[0].find_all(["th", "td"]))]
        if "FERMETURE" not in entetes:
            continue
        i = entetes.index("FERMETURE")
        for tr in lignes:
            cellules = [c.get_text() for c in tr.find_all("td")]
            if len(cellules) <= i:
                continue
            valeur = parse_float(cellules[i])
            if valeur is not None and valeur > 0:
                clotures[_nom(cellules[0])] = valeur
    return clotures


def date_de_seance(cloture_composite: float, composite: pd.DataFrame) -> Optional[pd.Timestamp]:
    """Séance la plus récente, parmi les dernières, dont la clôture du Composite est celle lue."""
    dernieres = composite.dropna(subset=["Cloture"]).sort_values("Date").tail(SEANCES_RAPPROCHEES)
    egales = dernieres[(dernieres["Cloture"] - cloture_composite).abs() <= TOLERANCE]
    return None if egales.empty else pd.Timestamp(egales["Date"].iloc[-1])


def _lire_csv(chemin: Path) -> pd.DataFrame:
    if not chemin.exists():
        return pd.DataFrame(columns=COLONNES)
    df = pd.read_csv(chemin, sep=";", decimal=",", encoding="utf-8-sig")
    df["Date"] = pd.to_datetime(df["Date"])
    return df


def enregistrer(date: pd.Timestamp, cloture: float, fichier: Path = FICHIER) -> pd.DataFrame:
    """Ajoute (ou remplace) la clôture de la séance et recalcule les variations quotidiennes."""
    df = _lire_csv(fichier)
    df = df[df["Date"] != date]
    ligne = {"Date": date, "Ouverture": cloture, "Plus_Haut": cloture, "Plus_Bas": cloture,
             "Cloture": cloture, "Volume_Titres": 0, "Volume_FCFA": 0.0}
    df = pd.concat([df, pd.DataFrame([ligne])], ignore_index=True)
    df["Date"] = pd.to_datetime(df["Date"])
    for c in ("Ouverture", "Plus_Haut", "Plus_Bas", "Cloture", "Volume_FCFA"):
        df[c] = df[c].astype(float)
    df["Volume_Titres"] = df["Volume_Titres"].astype(int)
    df = df.sort_values("Date")
    df["Variation_Pct"] = (df["Cloture"].pct_change() * 100).round(2)
    df = df[COLONNES]
    fichier.parent.mkdir(parents=True, exist_ok=True)
    sortie = df.assign(Date=df["Date"].dt.strftime("%Y-%m-%d"))
    sortie.to_csv(fichier, index=False, encoding="utf-8-sig", sep=";", decimal=",")
    return df


def releve(html: str, composite: pd.DataFrame, fichier: Path = FICHIER) -> Optional[pd.Timestamp]:
    """Lit la page, date la valeur et l'enregistre ; rend la date écrite, ou None si rien n'est écrit."""
    clotures = lire_page(html)
    rt = next((v for k, v in clotures.items() if "COMPOSITE" in k and "TOTAL RETURN" in k), None)
    prix = clotures.get("BRVM COMPOSITE")
    if rt is None or prix is None:
        log.error("Composite Total Return ou Composite introuvable sur la page des indices")
        return None
    date = date_de_seance(prix, composite)
    if date is None:
        log.warning(f"Clôture du Composite lue ({prix}) absente des {SEANCES_RAPPROCHEES} dernières séances "
                    f"de {COMPOSITE.name} : relevé non daté, rien n'est écrit")
        return None
    enregistrer(date, rt, fichier)
    log.info(f"BRVM Composite Total Return au {date:%d/%m/%Y} : {rt} (Composite {prix})")
    return date


def main() -> int:
    session = create_session(verify=False, logger=log)      # brvm.org : chaîne de certificats incomplète
    try:
        r = session.get(URL, timeout=30)
        r.raise_for_status()
    except Exception as e:
        log.error(f"Page des indices injoignable : {e}")
        return 1
    return 0 if releve(r.text, _lire_csv(COMPOSITE)) is not None else 1


if __name__ == "__main__":
    sys.exit(main())
