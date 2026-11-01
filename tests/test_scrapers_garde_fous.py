"""Garde-fous des scrapers et des pipelines : une collecte incomplète ou un fichier illisible ne
remplacent jamais les données déjà enregistrées."""

import json
import sys
from pathlib import Path

import pandas as pd
import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "scraper"))
import scraper_dividendes as SD  # noqa: E402
import scraper_info_societes as SI  # noqa: E402
import scraper_news_brvm as SN  # noqa: E402
from quant import signals as QS  # noqa: E402


def test_fiche_societe_garde_ses_champs_si_la_page_echoue(tmp_path, monkeypatch):
    monkeypatch.setattr(SI, "SOCIETE_DIR", tmp_path)
    fiche = tmp_path / f"{SI.safe_filename('SNTS.sn')}_societe.json"
    fiche.write_text(json.dumps({"ticker": "SNTS.sn", "Nom": "SONATEL", "Nombre_Titres": 100_000_000,
                                 "Secteur": "Ancien"}), encoding="utf-8")
    monkeypatch.setattr(SI, "scrape_societe", lambda s, t: {})  # page société en échec
    monkeypatch.setattr(SI, "scrape_secteur", lambda s, t: {"Secteur": "Télécommunications"})
    monkeypatch.setattr(SI, "scrape_conseil", lambda s, t: {})
    assert SI.collecter_societe(None, "SNTS.sn") is False
    d = json.loads(fiche.read_text(encoding="utf-8"))
    assert d["Nombre_Titres"] == 100_000_000 and d["Nom"] == "SONATEL" and d["Secteur"] == "Télécommunications"


def test_dividendes_collecte_incomplete_non_enregistree(tmp_path, monkeypatch):
    monkeypatch.setattr(SD, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(SD, "collect_brvm", lambda: ([], [3]))
    monkeypatch.setattr(SD, "save", lambda df, now: pytest.fail("ne doit rien écrire"))
    assert SD.run() == 1


def test_dividendes_moins_de_lignes_non_enregistrees(tmp_path, monkeypatch):
    monkeypatch.setattr(SD, "OUTPUT_DIR", tmp_path)
    (tmp_path / "dividendes.json").write_text(json.dumps({"nb_records": 500}), encoding="utf-8")
    monkeypatch.setattr(SD, "collect_brvm", lambda: ([], []))
    monkeypatch.setattr(SD, "collect_sika", lambda: ([], []))
    monkeypatch.setattr(SD, "download_avis", lambda merged: {})
    monkeypatch.setattr(SD, "save", lambda df, now: pytest.fail("ne doit rien écrire"))
    assert SD.run() == 1


def test_historique_des_signaux_illisible_conserve(tmp_path):
    chemin = tmp_path / "signals_history.json"
    chemin.write_text('{"tickers": {"SNTS.sn": [', encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        QS.load_signal_history(chemin)
    assert chemin.read_text(encoding="utf-8") == '{"tickers": {"SNTS.sn": ['
    assert (tmp_path / "signals_history.json.corrompu").exists()


def test_presse_erreur_http_arrete_sans_sauter(tmp_path, monkeypatch):
    monkeypatch.setattr(SN, "HISTORY_FILE", tmp_path / "actualites.csv")
    monkeypatch.setattr(SN, "NEWS_DIR", tmp_path)
    monkeypatch.setattr(SN, "REQUEST_DELAY", 0)
    monkeypatch.setattr(SN, "ECHECS", [])
    lus = []

    def article(session, i):
        if i == 102:
            raise SN.ErreurArticle("ID 102 non lu : 429")
        lus.append(i)
        return {"id": i, "titre": f"Article {i}", "date_publication": "2026-10-27", "resume": "", "url": ""}

    monkeypatch.setattr(SN, "scrape_article_by_id", article)
    monkeypatch.setattr(SN, "merge_and_save", lambda df, arts: pd.DataFrame(arts))
    SN.scrape_id_range(None, 100, 105, set(), direction="up")
    assert lus == [100, 101] and SN.ECHECS == [102]  # 103 à 105 attendront le prochain passage


def test_historique_presse_illisible_leve(tmp_path, monkeypatch):
    chemin = tmp_path / "actualites.csv"
    chemin.write_bytes(b'"id;titre\n1;"non ferm\xe9')
    monkeypatch.setattr(SN, "HISTORY_FILE", chemin)
    with pytest.raises(Exception):
        SN.load_history()
