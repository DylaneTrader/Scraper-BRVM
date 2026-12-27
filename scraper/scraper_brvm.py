"""
Scraper BRVM - Historique de cours (Sikafinance.com)
=====================================================
Récupère les données historiques quotidiennes (OHLCV) pour toutes
les actions et indices de la BRVM.

Les métadonnées (fiche société, secteur, conseil, infos indice) sont gérées
par le script séparé scraper_info_societes.py.
La liste des tickers est centralisée dans brvm_tickers.py.

API découverte : POST /api/general/GetHistos
- Body JSON : {"ticker": "SGBC.ci", "datedeb": "YYYY-MM-DD", "datefin": "YYYY-MM-DD"}
- IMPORTANT : ne PAS inclure le champ "xperiod" sinon les dates sont ignorées
- Limite : 3 mois max par requête (91 jours), sinon erreur "toolong"
- Réponse : {"lst": [{"Date": "DD/MM/YYYY", "Open": x, "High": x, "Low": x, "Close": x, "Volume": x}], "error": ""}
- Données disponibles depuis ~2008

Stratégie : itérer par fenêtres de 90 jours en remontant dans le temps.

Relecture : en mode incrémental, chaque passage relit les RELECTURE_JOURS derniers jours déjà
enregistrés et les réécrit. Une ligne prise en cours de séance (lancement manuel avant la clôture,
comme le 17/04/2026 à 11 h 14 UTC ou le 27/04/2026 à 10 h 24 UTC) est ainsi remplacée par le cours
de clôture au passage suivant, et une correction publiée après coup par Sikafinance est reprise.
BRVM_RELECTURE_JOURS=400 relit une année entière (réparation ponctuelle). Un historique que
Sikafinance a réajusté (coefficient commun, voir ecarter_reajustement) n'est pas réécrit.

Jours sans séance : un jour férié tombé un jour ouvré (25/12/2026), Sikafinance recopie la séance de la
veille. Ces dates sont retirées de tous les historiques en fin de passage (seances_recopiees).

Utilisation :
  python scraper_brvm.py              # Scraping complet (incrémental si CSV existant)
  python scraper_brvm.py full         # Alias identique
  python scraper_brvm.py test [TICKER]  # Test sur un seul ticker (défaut SGBC.ci)
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pandas as pd
import requests

from brvm_tickers import ACTIONS, INDICES, decouvrir_actions, safe_filename
from brvm_common import create_session as _create_session, setup_logging

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BASE_URL = "https://www.sikafinance.com"
API_HISTOS = BASE_URL + "/api/general/GetHistos"

# Plage temporelle
START_DATE = datetime(2008, 1, 1)
END_DATE = datetime.now()

# Fenêtre de 90 jours (< 91 jours pour éviter l'erreur "toolong")
WINDOW_DAYS = 90

# Pause entre requêtes (secondes)
REQUEST_DELAY = 1.0

# Arrêter après N fenêtres vides consécutives
MAX_EMPTY_WINDOWS = 4

# Jours déjà enregistrés relus et réécrits à chaque passage (voir l'en-tête)
RELECTURE_JOURS = int(os.environ.get("BRVM_RELECTURE_JOURS") or 10)

# Dossiers de sortie
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "data"
ACTIONS_DIR = OUTPUT_DIR / "actions"
INDICES_DIR = OUTPUT_DIR / "indices"

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

log = setup_logging(Path(__file__).parent / "scraper.log")

# ---------------------------------------------------------------------------
# Session HTTP
# ---------------------------------------------------------------------------


def create_session() -> requests.Session:
    return _create_session(
        accept="application/json, text/html, */*",
        origin=BASE_URL,
        referer=BASE_URL + "/marches/historiques/BRVMC",
        warmup_url=BASE_URL,
        logger=log,
    )


# ---------------------------------------------------------------------------
# Scraping historique via API JSON
# ---------------------------------------------------------------------------


class ErreurAPI(RuntimeError):
    """L'API n'a pas répondu ou a refusé la requête : ce n'est pas une absence de données."""


def fetch_window(
    session: requests.Session,
    ticker: str,
    date_start: datetime,
    date_end: datetime,
) -> list[dict]:
    """Appelle l'API GetHistos pour une fenêtre de dates."""
    payload = {
        "ticker": ticker,
        "datedeb": date_start.strftime("%Y-%m-%d"),
        "datefin": date_end.strftime("%Y-%m-%d"),
    }

    try:
        resp = session.post(API_HISTOS, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        raise ErreurAPI(f"API injoignable pour {ticker} ({payload['datedeb']} -> {payload['datefin']}) : {e}") from e

    error = data.get("error", "")
    if error == "nodata":
        return []
    if error:  # toolong, baddt ou inconnue : la fenêtre n'a pas été lue
        raise ErreurAPI(f"API en erreur « {error} » pour {ticker} ({payload['datedeb']} -> {payload['datefin']})")

    return data.get("lst", [])


def parse_api_date(date_str: str) -> str:
    """Convertit DD/MM/YYYY en YYYY-MM-DD."""
    parts = date_str.split("/")
    if len(parts) == 3:
        return f"{parts[2]}-{parts[1]}-{parts[0]}"
    return date_str


def load_existing_data(ticker: str, is_index: bool) -> pd.DataFrame:
    """Charge le CSV existant d'un ticker s'il existe."""
    output_dir = INDICES_DIR if is_index else ACTIONS_DIR
    filepath = output_dir / f"{safe_filename(ticker)}_historique.csv"
    if not filepath.exists():
        return pd.DataFrame()
    # Illisible : on lève plutôt que de tout retélécharger et réécrire le fichier
    df = pd.read_csv(filepath, sep=";", decimal=",", parse_dates=["Date"])
    log.info(
        f"  Données existantes : {len(df)} lignes jusqu'au {df['Date'].max().strftime('%Y-%m-%d')}"
    )
    return df


def scrape_history(
    session: requests.Session,
    ticker: str,
    is_index: bool = False,
    since: Optional[datetime] = None,
) -> pd.DataFrame:
    """Scrape l'historique d'un ticker par fenêtres de 90 jours.

    Si `since` est fourni, ne télécharge que les données à partir de cette date
    (mode incrémental). Sinon, télécharge tout depuis START_DATE.
    """
    start_from = since if since else START_DATE
    all_rows = []
    seen_dates = set()

    current_end = END_DATE
    empty_count = 0
    total_requests = 0

    while current_end > start_from and empty_count < MAX_EMPTY_WINDOWS:
        current_start = current_end - timedelta(days=WINDOW_DAYS)
        if current_start < start_from:
            current_start = start_from

        log.info(
            f"  {current_start.strftime('%Y-%m-%d')} -> {current_end.strftime('%Y-%m-%d')}"
        )

        raw_rows = fetch_window(session, ticker, current_start, current_end)
        total_requests += 1

        added = 0
        for r in raw_rows:
            date_iso = parse_api_date(r["Date"])
            if date_iso not in seen_dates:
                seen_dates.add(date_iso)
                row = {
                    "Date": date_iso,
                    "Ouverture": r.get("Open"),
                    "Plus_Haut": r.get("High"),
                    "Plus_Bas": r.get("Low"),
                    "Cloture": r.get("Close"),
                    "Volume_Titres": r.get("Volume"),
                }
                all_rows.append(row)
                added += 1

        if added == 0:
            empty_count += 1
        else:
            empty_count = 0
            log.info(f"    +{added} lignes")

        # Reculer la fenêtre
        current_end = current_start - timedelta(days=1)
        time.sleep(REQUEST_DELAY)

    if not all_rows:
        if since:
            log.info(
                f"  Pas de nouvelles données pour {ticker} depuis {since.strftime('%Y-%m-%d')}"
            )
        else:
            log.warning(f"  Aucune donnée pour {ticker}")
        return pd.DataFrame()

    df = pd.DataFrame(all_rows)
    df["Date"] = pd.to_datetime(df["Date"])
    df = df.sort_values("Date").drop_duplicates(subset=["Date"]).reset_index(drop=True)

    log.info(
        f"  Nouvelles données {ticker}: {len(df)} lignes, "
        f"{df['Date'].min().strftime('%Y-%m-%d')} -> {df['Date'].max().strftime('%Y-%m-%d')} "
        f"({total_requests} requêtes)"
    )
    return df


def debut_relecture(existing_df: pd.DataFrame) -> Optional[pd.Timestamp]:
    """Première date à télécharger : aucune (tout l'historique) sans fichier existant, sinon la
    dernière date enregistrée moins RELECTURE_JOURS jours, que la fusion réécrit."""
    if existing_df.empty:
        return None
    return existing_df["Date"].max() - timedelta(days=RELECTURE_JOURS)


def ecarter_reajustement(existing_df: pd.DataFrame, new_df: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """Lignes relues à garder. Si Sikafinance a réajusté l'historique du titre (division du nominal,
    droit préférentiel de souscription), les séances déjà enregistrées ne sont pas réécrites.

    Un réajustement multiplie les cours passés par un même coefficient et les volumes par son
    inverse, sans changer le montant échangé : SAFCA (Alios Finance), cours × 5/7 et volumes × 7/5
    après son augmentation de capital d'avril 2026, et sur une partie seulement des dates. Le relire
    mélangerait cours ajustés et cours bruts, d'où de faux écarts de 40 % d'une séance à l'autre.
    Une ligne prise en cours de séance, elle, est réécrite : sa clôture change sans coefficient
    commun, ou son volume augmente, et l'écart reste sous 16 % (deux fois la limite de 7,5 %).
    Elle l'est aussi quand d'autres séances de la fenêtre sont réajustées : Sonatel, séance du
    27/10/2026 relevée à 10 h 13 UTC (4 700 FCFA au lieu de 4 425), dans la même relecture que les
    séances d'avant la division par 10 du 26/10, divisées par Sikafinance ; seules celles-ci sont
    écartées."""
    if existing_df.empty or new_df.empty:
        return new_df
    avant = existing_df.set_index("Date")
    relu = new_df.set_index("Date")
    commun = avant.index.intersection(relu.index)
    ratio = (relu.loc[commun, "Cloture"] / avant.loc[commun, "Cloture"]).dropna()
    change = ratio[(ratio - 1).abs() > 1e-9]
    if change.empty:
        return new_df
    j = change.index
    montant_avant = avant.loc[j, "Cloture"] * avant.loc[j, "Volume_Titres"].fillna(0)
    montant_relu = relu.loc[j, "Cloture"] * relu.loc[j, "Volume_Titres"].fillna(0)
    montant_garde = bool(((montant_relu - montant_avant).abs() <= 0.01 * montant_avant.abs()).all())
    coefficient = change.max() - change.min() < 0.002 and abs(change.median() - 1) > 0.01
    if coefficient and montant_garde:
        reajustees = avant.index                               # coefficient commun : rien de relu
    else:
        reajustees = change[(change - 1).abs() > 0.16].index   # au-delà de deux limites de séance
    if reajustees.empty:
        return new_df
    log.warning(
        f"  {ticker} : historique réajusté par Sikafinance (coefficient "
        f"{change[change.index.isin(reajustees)].median():.4f} sur "
        f"{int(change.index.isin(reajustees).sum())} séances) ; séances réajustées conservées telles "
        f"qu'enregistrées, les autres relues, nouvelles séances ajoutées. S'il s'agit d'une division "
        f"du nominal, l'inscrire dans operations_titres.py"
    )
    return new_df[~new_df["Date"].isin(reajustees)]


def merge_and_finalize(existing_df: pd.DataFrame, new_df: pd.DataFrame) -> pd.DataFrame:
    """Fusionne anciennes et nouvelles données, recalcule les colonnes dérivées."""
    if existing_df.empty and new_df.empty:
        return pd.DataFrame()

    if existing_df.empty:
        combined = new_df
    elif new_df.empty:
        combined = existing_df
    else:
        cols_brutes = [
            "Date",
            "Ouverture",
            "Plus_Haut",
            "Plus_Bas",
            "Cloture",
            "Volume_Titres",
        ]
        existing_clean = existing_df[
            [c for c in cols_brutes if c in existing_df.columns]
        ].copy()
        new_clean = new_df[[c for c in cols_brutes if c in new_df.columns]].copy()
        combined = pd.concat([existing_clean, new_clean], ignore_index=True)

    combined["Date"] = pd.to_datetime(combined["Date"])
    combined = (
        combined.sort_values("Date")
        .drop_duplicates(subset=["Date"], keep="last")
        .reset_index(drop=True)
    )

    # Colonnes dérivées
    if "Volume_Titres" in combined.columns:
        combined["Volume_FCFA"] = (
            combined["Volume_Titres"]
            * (combined["Plus_Haut"] + combined["Plus_Bas"])
            / 2
        ).round(0)

    combined["Variation_Pct"] = combined["Cloture"].pct_change() * 100
    combined["Variation_Pct"] = combined["Variation_Pct"].round(2)

    return combined


# ---------------------------------------------------------------------------
# Sauvegarde
# ---------------------------------------------------------------------------


def save_history(df: pd.DataFrame, ticker: str, output_dir: Path):
    if df.empty:
        return
    output_dir.mkdir(parents=True, exist_ok=True)
    filepath = output_dir / f"{safe_filename(ticker)}_historique.csv"
    df.to_csv(filepath, index=False, encoding="utf-8-sig", sep=";", decimal=",")
    log.info(f"  -> {filepath} ({len(df)} lignes)")


# ---------------------------------------------------------------------------
# Résumé consolidé
# ---------------------------------------------------------------------------


def build_summary(output_dir: Path):
    """Crée un fichier résumé avec les stats de chaque ticker."""
    summary = []
    for subdir in [ACTIONS_DIR, INDICES_DIR]:
        if not subdir.exists():
            continue
        for csv_file in sorted(subdir.glob("*_historique.csv")):
            try:
                df = pd.read_csv(csv_file, sep=";", decimal=",", parse_dates=["Date"])
                ticker = csv_file.stem.replace("_historique", "").replace("_", ".")
                summary.append(
                    {
                        "Ticker": ticker,
                        "Type": "Action" if subdir == ACTIONS_DIR else "Indice",
                        "Nb_Lignes": len(df),
                        "Date_Min": df["Date"].min().strftime("%Y-%m-%d"),
                        "Date_Max": df["Date"].max().strftime("%Y-%m-%d"),
                        "Dernier_Cours": df.loc[df["Date"].idxmax(), "Cloture"],
                    }
                )
            except Exception:
                continue

    if summary:
        df_summary = pd.DataFrame(summary)
        filepath = output_dir / "resume_scraping.csv"
        df_summary.to_csv(
            filepath, index=False, encoding="utf-8-sig", sep=";", decimal=","
        )
        log.info(f"\nRésumé sauvegardé : {filepath}")
        print(f"\n{'='*70}")
        print(df_summary.to_string(index=False))
        print(f"{'='*70}")


# ---------------------------------------------------------------------------
# Séances recopiées (jours fériés)
# ---------------------------------------------------------------------------

# Part minimale des titres cotés à une date qui reprennent la clôture et le volume de leur séance
# précédente pour que la date soit tenue pour un jour sans séance (le 25/12/2026 : 45 titres sur 45).
PART_TITRES_RECOPIES = 0.8


def _recopie_veille(df: pd.DataFrame) -> pd.Series:
    """Lignes qui reprennent la clôture et le volume (positif) de la ligne précédente."""
    df = df.sort_values("Date")
    vol = pd.to_numeric(df["Volume_Titres"], errors="coerce")
    meme = (df["Cloture"] == df["Cloture"].shift()) & (vol == vol.shift()) & (vol > 0)
    return pd.Series(meme.to_numpy(), index=pd.DatetimeIndex(df["Date"]))


def seances_recopiees(depuis: Optional[pd.Timestamp] = None) -> list[pd.Timestamp]:
    """Dates sans séance que Sikafinance remplit en recopiant la veille : un jour férié de la BRVM
    (25/12/2026, Noël, un vendredi), le scraper passant du lundi au vendredi. Sur ces dates, le BRVM
    Composite reprend la clôture et le volume de la séance précédente (plus haut et plus bas ramenés
    à la clôture), et la plupart des titres leur ligne de la veille, volume compris. Deux séances
    réelles n'ont jamais la même clôture et le même volume du marché entier.

    Seules les dates postérieures à ``depuis`` sont examinées (par défaut : la fenêtre relue à
    chaque passage) ; l'historique plus ancien n'est pas touché ici."""
    composite = load_existing_data("BRVMC", is_index=True)
    if composite.empty:
        return []
    if depuis is None:
        depuis = composite["Date"].max() - timedelta(days=RELECTURE_JOURS)
    copie = _recopie_veille(composite)
    candidats = [d for d in copie.index[copie.to_numpy()] if d >= depuis]
    if not candidats:
        return []
    titres = []
    for f in sorted(ACTIONS_DIR.glob("*_historique.csv")):
        try:
            titres.append(_recopie_veille(pd.read_csv(f, sep=";", decimal=",", parse_dates=["Date"])))
        except Exception:
            continue
    jours = []
    for d in candidats:
        cotes = [t[d] for t in titres if d in t.index]
        if cotes and sum(bool(x) for x in cotes) >= PART_TITRES_RECOPIES * len(cotes):
            jours.append(d)
    return jours


def retirer_seances_recopiees(jours: list[pd.Timestamp]) -> int:
    """Retire ces dates de tous les historiques (actions et indices) ; rend le nombre de lignes
    retirées. La variation de la séance qui suit une date retirée est recalculée sur la séance d'avant
    (elle ne change pas quand la ligne retirée recopiait la clôture de la veille)."""
    if not jours:
        return 0
    retirees = 0
    for dossier in (ACTIONS_DIR, INDICES_DIR):
        for f in sorted(dossier.glob("*_historique.csv")):
            df = pd.read_csv(f, sep=";", decimal=",", parse_dates=["Date"], encoding="utf-8-sig")
            garde = ~df["Date"].isin(jours)
            if garde.all():
                continue
            retirees += int((~garde).sum())
            # Variation de la ligne qui suivait une date retirée : recalculée sur la séance d'avant
            # (inchangée quand la ligne retirée recopiait la clôture de la veille, le cas courant).
            suivante = garde & ~garde.shift(1, fill_value=True)
            df = df[garde].copy()
            precedente = df["Cloture"].shift()
            idx = suivante[garde].to_numpy()
            if "Variation_Pct" in df.columns:
                df.loc[idx, "Variation_Pct"] = ((df["Cloture"] / precedente - 1) * 100).round(2)[idx]
            df.to_csv(f, index=False, encoding="utf-8-sig", sep=";", decimal=",", date_format="%Y-%m-%d")
    log.warning(
        f"Séance(s) recopiée(s) de la veille par Sikafinance retirée(s) (jour sans séance) : "
        f"{', '.join(d.strftime('%d/%m/%Y') for d in jours)} ({retirees} lignes)"
    )
    return retirees


# ---------------------------------------------------------------------------
# Pipeline principal
# ---------------------------------------------------------------------------


def noter_releve(dossier: Optional[Path] = None) -> None:
    """Heure (UTC) du relevé des cours, dans data/maj.json : les lecteurs en déduisent si la dernière
    séance des fichiers est close ou relevée en cours de séance (cours provisoires)."""
    chemin = (dossier or OUTPUT_DIR) / "maj.json"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps({"cours": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}) + "\n",
                      encoding="utf-8")


def traiter_ticker(session: requests.Session, ticker: str, is_index: bool, dossier: Path) -> bool:
    """Met à jour l'historique d'un ticker ; False (et fichier inchangé) en cas d'échec."""
    try:
        existing_df = load_existing_data(ticker, is_index=is_index)
        since = debut_relecture(existing_df)
        if since is not None:
            log.info(f"  Mode incrémental : relecture depuis {since.strftime('%Y-%m-%d')}")
        new_df = scrape_history(session, ticker, is_index=is_index, since=since)
        new_df = ecarter_reajustement(existing_df, new_df, ticker)
        final_df = merge_and_finalize(existing_df, new_df)
        if len(final_df) < len(existing_df):
            raise RuntimeError(f"historique raccourci ({len(existing_df)} -> {len(final_df)} lignes), fichier conservé")
        save_history(final_df, ticker, dossier)
        return True
    except Exception as e:
        log.error(f"  ERREUR {ticker} : {e}")
        return False


def run_full_scrape() -> list[str]:
    """Scrape complet (incrémental si historique existant) de toutes les actions et indices."""
    session = create_session()
    start_time = time.time()

    # ---- Nouvelles introductions en bourse ----
    try:
        nouveaux, absents = decouvrir_actions(session)
        for tk in nouveaux:
            log.info(f"NOUVEAU TITRE COTÉ : {tk} : ajouté au suivi (data/titres_decouverts.json)")
        if absents:
            log.warning(f"Absents de la cote Sikafinance (conservés) : {', '.join(absents)}")
    except Exception as e:
        log.warning(f"Détection des nouveaux titres impossible, liste connue conservée : {e}")

    echecs: list[str] = []

    # ---- Actions ----
    log.info(f"{'='*60}")
    log.info(f"HISTORIQUE : {len(ACTIONS)} ACTIONS")
    log.info(f"{'='*60}")

    for i, ticker in enumerate(ACTIONS, 1):
        log.info(f"\n[{i}/{len(ACTIONS)}] {ticker}")

        if not traiter_ticker(session, ticker, False, ACTIONS_DIR):
            echecs.append(ticker)

    # ---- Indices ----
    log.info(f"\n{'='*60}")
    log.info(f"HISTORIQUE : {len(INDICES)} INDICES")
    log.info(f"{'='*60}")

    for i, ticker in enumerate(INDICES, 1):
        log.info(f"\n[{i}/{len(INDICES)}] {ticker}")

        if not traiter_ticker(session, ticker, True, INDICES_DIR):
            echecs.append(ticker)

    # ---- Jours sans séance recopiés par la source (jours fériés) ----
    try:
        retirer_seances_recopiees(seances_recopiees())
    except Exception as e:
        log.error(f"Contrôle des séances recopiées impossible : {e}")
        echecs.append("seances_recopiees")

    # ---- Résumé ----
    elapsed = time.time() - start_time
    log.info(f"\n{'='*60}")
    log.info(f"SCRAPING TERMINÉ en {elapsed/60:.1f} minutes")
    log.info(f"{'='*60}")

    build_summary(OUTPUT_DIR)
    noter_releve()

    log.info(f"\nFichiers dans :")
    log.info(f"  Actions : {ACTIONS_DIR}")
    log.info(f"  Indices : {INDICES_DIR}")
    log.info(f"\n(Infos société/indice : lancer scraper_info_societes.py)")
    if echecs:
        log.error(f"{len(echecs)} titre(s) ou indice(s) non mis à jour : {', '.join(echecs)}")
    return echecs


# ---------------------------------------------------------------------------
# Mode test rapide
# ---------------------------------------------------------------------------


def run_test(ticker: str = "SGBC.ci"):
    """Test rapide sur un seul ticker."""
    session = create_session()
    log.info(f"=== TEST : {ticker} ===")

    is_index = ticker in INDICES
    df = scrape_history(session, ticker, is_index=is_index)

    if not df.empty:
        save_history(df, ticker, INDICES_DIR if is_index else ACTIONS_DIR)
        print(f"\nAperçu ({len(df)} lignes) :")
        print(df.head(10).to_string(index=False))
        print("...")
        print(df.tail(5).to_string(index=False))


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        if sys.argv[1] == "test":
            ticker = sys.argv[2] if len(sys.argv) > 2 else "SGBC.ci"
            run_test(ticker)
        elif sys.argv[1] == "full":
            sys.exit(1 if run_full_scrape() else 0)
        else:
            print("Usage:")
            print("  python scraper_brvm.py                 # Scraping complet")
            print("  python scraper_brvm.py full            # Scraping complet")
            print("  python scraper_brvm.py test [TICKER]   # Test sur un ticker")
    else:
        sys.exit(1 if run_full_scrape() else 0)
