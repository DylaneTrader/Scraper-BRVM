"""Export public pour le paquet brvm-py (pipeline/export_brvm_py.py)."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from pipeline import export_brvm_py as E
from typographie import CADRATIN


@pytest.fixture(scope="module")
def export(tmp_path_factory):
    sortie = tmp_path_factory.mktemp("brvm_py")
    meta = E.exporter(sortie)
    return sortie, meta


def test_liste_blanche_sans_donnees_des_membres(export):
    sortie, _ = export
    fichiers = {p.relative_to(sortie).as_posix() for p in sortie.rglob("*") if p.is_file()}
    hors_cours = {f for f in fichiers if not f.startswith(("actions/", "indices/"))}
    assert hors_cours == {"meta.json", "dividendes.csv", "societes.csv", "fondamentaux.csv", "rapports.csv",
                          "chiffres_rapports.csv", "composition.csv"}
    assert all(f.endswith(".csv") for f in fichiers - {"meta.json"})


def test_cours_au_nominal_le_plus_recent(export):
    sortie, meta = export
    snts = pd.read_csv(sortie / "actions" / "SNTS.sn.csv", index_col="date", parse_dates=True)
    attendu = E.L.action("SNTS.sn")
    pd.testing.assert_series_equal(snts["cloture"], attendu["Cloture"].rename("cloture"),
                                   check_names=False, check_freq=False, check_index_type=False)
    assert set(meta["actions"]) == set(E.L.tickers())
    assert "BRVMC" in meta["indices"]


def test_dividendes_traites(export):
    sortie, meta = export
    d = pd.read_csv(sortie / "dividendes.csv", parse_dates=["date_detachement"])
    assert len(d) == meta["dividendes"]["lignes"] == len(E.L.dividendes())
    # SITAB 2016 : 8 150 FCFA publiés avant le fractionnement par 20, ramenés à 407,50
    stbc = d[(d["ticker"] == "STBC.ci") & (d["date_detachement"] == "2016-06-07")].iloc[0]
    assert stbc["montant_net_particulier_fcfa"] == pytest.approx(407.5)
    assert stbc["montant_publie_fcfa"] == pytest.approx(8150)
    assert stbc["rapport_division"] == pytest.approx(20)
    # retenu identique au contrôle de l'app
    assert d["retenu"].sum() == len(E.L.dividendes_retenus())
    # brut connu : net particulier à 12 %, institutionnel à 10 %
    b = d.dropna(subset=["montant_brut_fcfa"])
    exc = b["nature_montant"] == "brut_exceptionnel"         # dividende exceptionnel : 17 % et 15 %
    assert (b["montant_net_particulier_fcfa"] - b["montant_brut_fcfa"] * exc.map({True: 0.83, False: 0.88})
            ).abs().max() < 1e-3
    assert (b["montant_net_institutionnel_fcfa"] - b["montant_brut_fcfa"] * exc.map({True: 0.85, False: 0.90})
            ).abs().max() < 1e-3


def test_societes_et_fondamentaux(export):
    sortie, _ = export
    s = pd.read_csv(sortie / "societes.csv")
    snts = s[s["ticker"] == "SNTS.sn"].iloc[0]
    assert snts["nombre_titres"] == E.OT.titres("SNTS.sn", 1_000_000_000)
    assert snts["capitalisation_fcfa"] == pytest.approx(snts["dernier_cours"] * snts["nombre_titres"])
    f = pd.read_csv(sortie / "fondamentaux.csv")
    assert "per_publie" not in f.columns and f["ticker"].nunique() > 40


def test_composition_des_indices(export):
    sortie, meta = export
    p = pd.read_csv(sortie / "composition.csv", index_col="date", parse_dates=True)
    assert set(p.columns) == set(E.L.tickers())
    assert ((p.sum(axis=1) - 1).abs() < 1e-6).all()
    assert p.index.max() == E.L.seances().max()
    # Sonatel : capitalisation au dernier cours / capitalisation de la cote
    s = pd.read_csv(sortie / "societes.csv").set_index("ticker")
    derniere = p.iloc[-1]
    assert derniere["SNTS.sn"] == pytest.approx(
        s.loc["SNTS.sn", "capitalisation_fcfa"] / s.loc[p.columns, "capitalisation_fcfa"].sum(), rel=1e-4)
    # poids recalculés contre les indices publiés : moins d'un point de base d'écart médian par séance
    c = meta["composition"]["controle"]
    assert c["ecart_capibrvm_median_pct"] < 1
    for code, r in c["indices"].items():
        assert r["ecart_median_pb"] < 1 and r["correlation"] > 0.95, code


def test_catalogue_des_rapports(export):
    sortie, meta = export
    r = pd.read_csv(sortie / "rapports.csv")
    catalogue = pd.read_csv(E.RAPPORTS / "catalogue.csv")
    assert len(r) == meta["rapports"]["documents"] == catalogue["url"].nunique()
    assert r["url"].is_unique and r["url"].str.startswith("https://www.brvm.org/").all()
    assert list(r.columns) == E.COLS_RAPPORTS
    c = pd.read_csv(sortie / "chiffres_rapports.csv")
    assert r["chiffres_lus"].sum() == len(c)                  # chaque chiffre renvoie à un rapport du catalogue


def test_chiffres_des_rapports_fiables(export):
    sortie, meta = export
    c = pd.read_csv(sortie / "chiffres_rapports.csv")
    assert len(c) == meta["rapports"]["chiffres"] > 1000
    assert list(c.columns) == E.COLS_CHIFFRES
    assert set(c["controle"]) <= {"concordant", "non_controle"}
    assert not c["unite_source"].str.contains("ordre|inconnue|USD").any()
    assert (c["valeur_mfcfa"].abs() >= E.MONTANT_MIN_MFCFA).all()
    assert not c.duplicated(["ticker", "exercice", "periode", "indicateur"]).any()
    # aucun chiffre d'un document en écart avec Sikafinance
    brut = pd.read_csv(E.RAPPORTS / "chiffres.csv")
    assert not set(c["url"]) & set(brut.loc[brut["controle"] == "ecart", "url"])
    # Sonatel 2023 : résultat net contrôlé contre Sikafinance (331 748 MFCFA)
    rn = c[(c["ticker"] == "SNTS.sn") & (c["exercice"] == 2023) & (c["periode"] == "A")
           & (c["indicateur"] == "resultat_net")].iloc[0]
    assert rn["controle"] == "concordant" and rn["valeur_mfcfa"] == pytest.approx(331748, rel=1e-3)


def test_lecture_unique_par_indicateur():
    base = {"ticker": "X.ci", "exercice": 2024, "periode": "A", "indicateur": "resultat_net", "page": 1}
    g = pd.DataFrame([
        {**base, "valeur": 100.0, "controle": "non_controle", "statut": "", "date_publication": "2025-03-01", "url": "a"},
        {**base, "valeur": 100.4, "controle": "non_controle", "statut": "audite", "date_publication": "2025-02-01", "url": "b"},
    ])
    ligne = E._une_lecture(g)
    assert ligne["url"] == "b" and ligne["lectures"] == 2      # l'audité l'emporte sur le plus récent
    g.loc[1, "valeur"] = 120.0
    assert E._une_lecture(g) is None                          # lectures divergentes : écarté
    g.loc[0, "controle"] = "concordant"
    assert E._une_lecture(g)["url"] == "a"                    # la concordante l'emporte


def test_ni_cadratin_ni_fichier_illisible(export):
    sortie, _ = export
    for p in sortie.rglob("*"):
        if p.is_file():
            assert CADRATIN not in p.read_text(encoding="utf-8"), p
    json.loads((sortie / "meta.json").read_text(encoding="utf-8"))
