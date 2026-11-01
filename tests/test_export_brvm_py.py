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
    assert hors_cours == {"meta.json", "dividendes.csv", "societes.csv", "fondamentaux.csv"}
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
    assert (b["montant_net_particulier_fcfa"] - b["montant_brut_fcfa"] * 0.88).abs().max() < 1e-3
    assert (b["montant_net_institutionnel_fcfa"] - b["montant_brut_fcfa"] * 0.90).abs().max() < 1e-3


def test_societes_et_fondamentaux(export):
    sortie, _ = export
    s = pd.read_csv(sortie / "societes.csv")
    snts = s[s["ticker"] == "SNTS.sn"].iloc[0]
    assert snts["nombre_titres"] == E.OT.titres("SNTS.sn", 1_000_000_000)
    assert snts["capitalisation_fcfa"] == pytest.approx(snts["dernier_cours"] * snts["nombre_titres"])
    f = pd.read_csv(sortie / "fondamentaux.csv")
    assert "per_publie" not in f.columns and f["ticker"].nunique() > 40


def test_ni_cadratin_ni_fichier_illisible(export):
    sortie, _ = export
    for p in sortie.rglob("*"):
        if p.is_file():
            assert CADRATIN not in p.read_text(encoding="utf-8"), p
    json.loads((sortie / "meta.json").read_text(encoding="utf-8"))
