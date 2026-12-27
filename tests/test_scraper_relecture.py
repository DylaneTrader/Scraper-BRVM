"""Relecture du scraper de cours : une ligne prise en cours de séance est remplacée par la clôture au
passage suivant (cas du 27/04/2026, enregistré à 10 h 24 UTC et jamais relu ensuite)."""

import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))
import scraper_brvm as S  # noqa: E402


def ligne_api(jour: str, cloture: float, volume: int) -> dict:
    d = pd.Timestamp(jour)
    return {"Date": d.strftime("%d/%m/%Y"), "Open": cloture, "High": cloture, "Low": cloture,
            "Close": cloture, "Volume": volume}


@pytest.fixture
def scraper(tmp_path, monkeypatch):
    """Scraper isolé : un titre, un indice, dossiers temporaires, API simulée."""
    monkeypatch.setattr(S, "ACTIONS", ["ORAC.ci"])
    monkeypatch.setattr(S, "INDICES", ["BRVMC"])
    monkeypatch.setattr(S, "ACTIONS_DIR", tmp_path / "actions")
    monkeypatch.setattr(S, "INDICES_DIR", tmp_path / "indices")
    monkeypatch.setattr(S, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(S, "END_DATE", datetime(2026, 4, 28, 17))
    monkeypatch.setattr(S, "REQUEST_DELAY", 0)
    monkeypatch.setattr(S, "create_session", lambda: None)
    monkeypatch.setattr(S, "decouvrir_actions", lambda session: ([], []))
    monkeypatch.setattr(S, "build_summary", lambda dossier: None)
    # Historique déjà enregistré : le 27/04 a été pris en séance (15 000 au lieu de 14 650)
    deja = pd.DataFrame({"Date": pd.to_datetime(["2026-04-23", "2026-04-24", "2026-04-27"]),
                         "Ouverture": [14900, 14900, 15000], "Plus_Haut": [14900, 14900, 15000],
                         "Plus_Bas": [14900, 14900, 15000], "Cloture": [14900, 14900, 15000],
                         "Volume_Titres": [100, 120, 40]})
    for dossier, tk in ((tmp_path / "actions", "ORAC.ci"), (tmp_path / "indices", "BRVMC")):
        S.save_history(S.merge_and_finalize(deja, pd.DataFrame()), tk, dossier)
    # Ce que l'API rend aujourd'hui : clôtures définitives
    api = [ligne_api("2026-04-23", 14900, 100), ligne_api("2026-04-24", 14900, 120),
           ligne_api("2026-04-27", 14650, 310), ligne_api("2026-04-28", 15250, 260)]
    demandes = []

    def fetch_window(session, ticker, debut, fin):
        demandes.append((ticker, pd.Timestamp(debut).normalize(), pd.Timestamp(fin).normalize()))
        return [r for r in api if debut <= pd.to_datetime(r["Date"], dayfirst=True) <= fin]

    monkeypatch.setattr(S, "fetch_window", fetch_window)
    return demandes


def test_ligne_prise_en_seance_remplacee(scraper, monkeypatch):
    monkeypatch.setattr(S, "RELECTURE_JOURS", 10)
    S.run_full_scrape()
    for dossier, tk in ((S.ACTIONS_DIR, "ORAC.ci"), (S.INDICES_DIR, "BRVMC")):
        d = S.load_existing_data(tk, is_index=dossier == S.INDICES_DIR).set_index("Date")
        assert d.loc["2026-04-27", "Cloture"] == 14650                 # clôture définitive
        assert d.loc["2026-04-27", "Volume_Titres"] == 310
        assert d.loc["2026-04-28", "Cloture"] == 15250                 # nouvelle séance ajoutée
        assert d.loc["2026-04-28", "Variation_Pct"] == pytest.approx(round((15250 / 14650 - 1) * 100, 2))
        assert d.index.is_unique and len(d) == 4
    # la relecture part de la dernière date enregistrée moins 10 jours
    assert all(debut == pd.Timestamp("2026-04-17") for _, debut, _ in scraper)


def test_sans_relecture_la_ligne_reste_fausse(scraper, monkeypatch):
    """Comportement d'avant la relecture (départ au lendemain de la dernière date) : la ligne prise en
    séance n'est jamais corrigée."""
    monkeypatch.setattr(S, "RELECTURE_JOURS", -1)
    S.run_full_scrape()
    d = S.load_existing_data("ORAC.ci", is_index=False).set_index("Date")
    assert d.loc["2026-04-27", "Cloture"] == 15000
    assert d.loc["2026-04-28", "Cloture"] == 15250


def test_premier_passage_sans_fichier():
    assert S.debut_relecture(pd.DataFrame()) is None


def historique(lignes: list[tuple[str, float, int]]) -> pd.DataFrame:
    jours, cours, volumes = zip(*lignes)
    return pd.DataFrame({"Date": pd.to_datetime(jours), "Cloture": cours, "Volume_Titres": volumes})


def test_historique_reajuste_non_reecrit():
    """SAFCA (Alios Finance) : après le droit préférentiel d'avril 2026, Sikafinance rend des cours
    × 5/7 et des volumes × 7/5 sur une partie des dates ; les cours bruts enregistrés sont gardés."""
    deja = historique([("2026-04-20", 5830, 9143), ("2026-04-21", 6200, 2954), ("2026-04-22", 5750, 11072)])
    relu = historique([("2026-04-20", 5830, 9143), ("2026-04-21", 6200 * 5 / 7, 4135),
                       ("2026-04-22", 5750 * 5 / 7, 15500), ("2026-04-23", 5505, 4890)])
    garde = S.ecarter_reajustement(deja, relu, "SAFC.ci")
    assert list(garde["Date"]) == [pd.Timestamp("2026-04-23")]          # seule la nouvelle séance


def test_corrections_de_seance_au_meme_rapport_reecrites():
    """TRACTAFRIC MOTORS : deux lignes prises en séance (07/04 et 17/04/2026) corrigées d'un même
    -1,05 % par hasard ; les volumes augmentent, ce n'est pas un réajustement."""
    deja = historique([("2026-04-07", 5050, 5941), ("2026-04-16", 4995, 300), ("2026-04-17", 4950, 122)])
    relu = historique([("2026-04-07", 4995, 6401), ("2026-04-16", 4995, 300), ("2026-04-17", 4900, 858)])
    assert S.ecarter_reajustement(deja, relu, "PRSC.ci").equals(relu)


def test_division_du_nominal_non_reecrite():
    """Une seule séance relue, divisée par 10 (division du nominal) : écart de plus de 16 %."""
    deja = historique([("2026-10-01", 45000, 18000)])
    relu = historique([("2026-10-01", 4500, 180000), ("2026-10-02", 4520, 90000)])
    assert list(S.ecarter_reajustement(deja, relu, "SNTS.sn")["Date"]) == [pd.Timestamp("2026-10-02")]


def test_seance_relevee_en_cours_reecrite_malgre_une_division():
    """Sonatel, octobre 2026 : la séance du 27/10, relevée à 10 h 13 UTC (4 700 FCFA, cours de la
    veille), est corrigée à 4 425 FCFA (-5,85 %) dans la relecture où Sikafinance a divisé par 10
    les séances d'avant le 26/10. Celles-ci restent telles qu'enregistrées."""
    deja = historique([("2026-10-23", 43850, 35656), ("2026-10-26", 4700, 323351),
                       ("2026-10-27", 4700, 70269)])
    relu = historique([("2026-10-23", 4385, 356560), ("2026-10-26", 4700, 323351),
                       ("2026-10-27", 4425, 320904), ("2026-10-28", 4200, 2380952)])
    garde = S.ecarter_reajustement(deja, relu, "SNTS.sn")
    assert list(garde["Date"]) == [pd.Timestamp(j) for j in ("2026-10-26", "2026-10-27", "2026-10-28")]
    assert garde.set_index("Date").loc["2026-10-27", "Cloture"] == 4425


def test_erreur_api_n_est_pas_un_jour_sans_donnees(scraper, monkeypatch):
    """Une panne de l'API fait échouer le titre et laisse son fichier tel quel (avant : « pas de
    nouvelles données », workflow vert)."""
    chemin = S.ACTIONS_DIR / f"{S.safe_filename('ORAC.ci')}_historique.csv"
    avant = chemin.read_bytes()

    def panne(session, ticker, debut, fin):
        raise S.ErreurAPI("API injoignable")

    monkeypatch.setattr(S, "fetch_window", panne)
    assert S.run_full_scrape() == ["ORAC.ci", "BRVMC"]
    assert chemin.read_bytes() == avant


def test_csv_illisible_jamais_reecrit(scraper):
    chemin = S.ACTIONS_DIR / f"{S.safe_filename('ORAC.ci')}_historique.csv"
    chemin.write_bytes(b"\x00\x01 pas un csv")
    assert S.run_full_scrape() == ["ORAC.ci"]
    assert chemin.read_bytes() == b"\x00\x01 pas un csv"


def test_le_scraper_note_l_heure_du_releve(tmp_path, monkeypatch):
    """data/maj.json : heure UTC du relevé des cours, lue par lecture_donnees (séance close ou provisoire)."""
    import pandas as pd

    import lecture_donnees as L

    S.noter_releve(tmp_path)
    monkeypatch.setattr(L, "MAJ", tmp_path / "maj.json")
    assert abs(L.heure_releve() - pd.Timestamp.now(tz="UTC").tz_localize(None)) < pd.Timedelta(minutes=1)


def _historique(dossier, tk, jours, clotures, volumes):
    df = pd.DataFrame({"Date": pd.to_datetime(jours), "Ouverture": clotures, "Plus_Haut": clotures,
                       "Plus_Bas": clotures, "Cloture": clotures, "Volume_Titres": volumes})
    S.save_history(S.merge_and_finalize(df, pd.DataFrame()), tk, dossier)


def test_jour_ferie_recopie_retire(tmp_path, monkeypatch):
    """25/12/2026 : Sikafinance recopie la séance du 24/12 (composite et titres) ; la date est retirée
    de tous les historiques. Un jour férié plus ancien que la fenêtre relue n'est pas touché."""
    monkeypatch.setattr(S, "ACTIONS_DIR", tmp_path / "actions")
    monkeypatch.setattr(S, "INDICES_DIR", tmp_path / "indices")
    monkeypatch.setattr(S, "RELECTURE_JOURS", 10)
    jours = ["2026-11-14", "2026-11-15", "2026-12-23", "2026-12-24", "2026-12-25"]
    _historique(S.INDICES_DIR, "BRVMC", jours, [470.1, 470.1, 479.29, 475.96, 475.96], [9, 9, 25, 12, 12])
    _historique(S.ACTIONS_DIR, "SMBC.ci", jours, [17000, 17000, 17450, 17000, 17000], [5, 5, 128, 709, 709])
    _historique(S.ACTIONS_DIR, "SNTS.sn", jours, [4000, 4000, 3995, 3990, 3990], [7, 7, 50, 60, 60])
    _historique(S.INDICES_DIR, "BRVMC_TR", jours, [190.0, 190.0, 193.15, 191.8, 191.8], [0] * 5)

    assert S.seances_recopiees() == [pd.Timestamp("2026-12-25")]
    assert S.retirer_seances_recopiees(S.seances_recopiees()) == 4
    for dossier, tk in ((S.INDICES_DIR, "BRVMC"), (S.ACTIONS_DIR, "SMBC.ci"), (S.INDICES_DIR, "BRVMC_TR")):
        d = S.load_existing_data(tk, is_index=dossier == S.INDICES_DIR)["Date"]
        assert pd.Timestamp("2026-12-25") not in set(d)
        assert pd.Timestamp("2026-11-15") in set(d)                # hors de la fenêtre relue
    assert S.seances_recopiees() == []


def test_seance_reelle_au_meme_cours_gardee(tmp_path, monkeypatch):
    """Un titre peut finir au même cours avec le même volume ; la date reste une séance tant que le
    marché (composite et majorité des titres) a bougé."""
    monkeypatch.setattr(S, "ACTIONS_DIR", tmp_path / "actions")
    monkeypatch.setattr(S, "INDICES_DIR", tmp_path / "indices")
    jours = ["2026-12-23", "2026-12-24"]
    _historique(S.INDICES_DIR, "BRVMC", jours, [479.29, 475.96], [25, 12])
    _historique(S.ACTIONS_DIR, "SMBC.ci", jours, [17000, 17000], [10, 10])
    assert S.seances_recopiees() == []


def test_variation_recalculee_apres_une_date_retiree(tmp_path, monkeypatch):
    """Un indice dont la ligne du jour retiré ne recopiait pas la veille (CAPIBRVM le 12/02/2020) :
    la variation de la séance suivante est recalculée sur la séance d'avant."""
    monkeypatch.setattr(S, "ACTIONS_DIR", tmp_path / "actions")
    monkeypatch.setattr(S, "INDICES_DIR", tmp_path / "indices")
    jours = ["2020-02-11", "2020-02-12", "2020-02-13"]
    _historique(S.INDICES_DIR, "CAPIBRVM", jours, [4384997, 4338898, 4327903], [0, 0, 0])
    S.retirer_seances_recopiees([pd.Timestamp("2020-02-12")])
    d = pd.read_csv(S.INDICES_DIR / "CAPIBRVM_historique.csv", sep=";", decimal=",").set_index("Date")
    assert list(d.index) == ["2020-02-11", "2020-02-13"]
    assert d.loc["2020-02-13", "Variation_Pct"] == round((4327903 / 4384997 - 1) * 100, 2)
