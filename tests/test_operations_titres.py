"""Division du nominal de Sonatel (une action devient dix le 26/10/2026), simulée sur deux copies des
données arrêtées au 01/10/2026 : l'une telle quelle (avant), l'autre prolongée jusqu'au 06/11/2026
avec la division (après). Cours, volumes, dividendes, nombre de titres, marché reconstitué et
portefeuilles restent cohérents, et rien ne change tant que la division n'est pas dans les cours.
Les tests restent valables une fois la vraie division dans les données."""

import importlib.util
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import lecture_donnees as L
import operations_titres as OT
from quant import performances as P
from quant import simulation as sim

RACINE = Path(__file__).resolve().parents[1]
DATA = RACINE / "data"
DIVISION = pd.Timestamp("2026-10-26")
COUPURE = pd.Timestamp("2026-10-01")
SEANCES = pd.bdate_range("2026-10-02", "2026-11-06")


def variation(i: int) -> float:
    return 0.01 if i % 2 == 0 else -0.008


def ajouter_seances(chemin: Path, lignes: list[tuple]) -> None:
    """Arrête un fichier d'historique au 01/10/2026 et lui ajoute des séances (date, clôture, volume)."""
    df = pd.read_csv(chemin, sep=";", decimal=",", encoding="utf-8-sig")
    df = df[pd.to_datetime(df["Date"]) <= COUPURE]
    nouv = pd.DataFrame([{"Date": f"{d:%Y-%m-%d}", "Ouverture": c, "Plus_Haut": c, "Plus_Bas": c, "Cloture": c,
                          "Volume_Titres": v, "Volume_FCFA": c * v, "Variation_Pct": np.nan} for d, c, v in lignes])
    pd.concat([df, nouv], ignore_index=True).to_csv(chemin, sep=";", decimal=",", index=False,
                                                     encoding="utf-8-sig")


def copier(racine: Path) -> Path:
    for d in ("actions", "indices", "dividendes", "societes"):
        shutil.copytree(DATA / d, racine / d)
    for f in ("actions/SNTS_sn_historique.csv", "indices/BRVMC_historique.csv"):
        ajouter_seances(racine / f, [])
    return racine


@pytest.fixture(scope="module")
def avant(tmp_path_factory) -> Path:
    """data/ (cours, indices, dividendes, fiches), Sonatel et BRVM Composite arrêtés au 01/10/2026."""
    return copier(tmp_path_factory.mktemp("avant") / "data")


@pytest.fixture(scope="module")
def copie(tmp_path_factory) -> Path:
    """La même copie prolongée : Sonatel au nominal divisé par dix à partir du 26/10 (+2 % ce
    jour-là), ±1 % par séance sinon ; BRVM Composite ±0,5 %."""
    racine = copier(tmp_path_factory.mktemp("apres") / "data")
    snts, brvmc = 45000.0, 549.02
    l_snts, l_brvmc = [], []
    for i, jour in enumerate(SEANCES):
        if jour == DIVISION:
            snts = snts * 1.02 / 10
        else:
            snts *= 1 + variation(i)
        brvmc *= 1 + variation(i) / 2
        l_snts.append((jour, snts, 10_000 if jour < DIVISION else 100_000))
        l_brvmc.append((jour, brvmc, 0))
    ajouter_seances(racine / "actions" / "SNTS_sn_historique.csv", l_snts)
    ajouter_seances(racine / "indices" / "BRVMC_historique.csv", l_brvmc)
    return racine


def pointer(monkeypatch, racine: Path) -> Path:
    """Les lecteurs de l'application pointent vers une copie des données."""
    monkeypatch.setattr(L, "DATA", racine)
    monkeypatch.setattr(L, "ACTIONS", racine / "actions")
    monkeypatch.setattr(L, "INDICES", racine / "indices")
    monkeypatch.setattr(OT, "ACTIONS", racine / "actions")
    monkeypatch.setattr(L, "DIVIDENDES_CSV", racine / "dividendes" / "dividendes.csv")
    return racine


@pytest.fixture()
def divisee(copie, monkeypatch):
    return pointer(monkeypatch, copie)


def brut(copie: Path) -> pd.DataFrame:
    df = pd.read_csv(copie / "actions" / "SNTS_sn_historique.csv", sep=";", decimal=",", encoding="utf-8-sig")
    df["Date"] = pd.to_datetime(df["Date"])
    return df.set_index("Date")


# ---------------------------------------------------------------------------

def test_premiere_seance_detectee_dans_les_cours():
    op = OT.operations("SNTS.sn")[0]
    jours = pd.bdate_range("2026-10-15", "2026-11-10")
    avant = pd.Series(45000.0, index=jours)
    assert OT.premiere_seance(op, avant) is None                                   # pas encore divisé
    for effet in ("2026-10-26", "2026-10-29"):                                     # à la date, ou reportée
        s = avant.where(jours < effet, 4560.0)
        assert OT.premiere_seance(op, s) == pd.Timestamp(effet)
    assert OT.premiere_seance(op, avant / 10) is None                              # déjà ajusté à la source
    assert OT.premiere_seance(op, avant.where(jours < "2027-03-01", 4500.0)) is None   # hors fenêtre


def test_rien_ne_change_avant_la_division(avant, monkeypatch):
    pointer(monkeypatch, avant)
    assert [op for op, _ in OT.actives() if op.ticker == "SNTS.sn"] == []      # ONATEL BF 2018 reste active
    assert L.action("SNTS.sn")["Cloture"].iloc[-1] == 45000
    assert OT.titres("SNTS.sn", 100_000_000) == 100_000_000
    assert OT.titres("SNTS.sn", 1_000_000_000) == 100_000_000      # fiche mise à jour avant la division
    pf = {"lignes": [{"ticker": "SNTS.sn", "date_achat": "2026-09-01", "quantite": 10, "prix_achat": 39000.0}]}
    OT.ajuster_portefeuille(pf)
    assert pf["lignes"][0]["quantite"] == 10 and "SNTS.sn:2026-10-26:10" not in pf.get("operations_titres", [])


def test_cours_et_volumes_continus(divisee):
    b = brut(divisee)
    a = L.action("SNTS.sn")
    veille = pd.Timestamp("2026-10-23")
    assert a.loc[veille, "Cloture"] == pytest.approx(b.loc[veille, "Cloture"] / 10)
    assert a.loc[veille, "Volume_Titres"] == b.loc[veille, "Volume_Titres"] * 10
    assert a.loc["2025-12-31", "Cloture"] == pytest.approx(26120 / 10)
    assert a.loc[DIVISION, "Cloture"] == b.loc[DIVISION, "Cloture"]                # au nouveau nominal
    assert a.loc[DIVISION, "Variation_Pct"] == pytest.approx(2.0)
    assert a["Cloture"].pct_change().loc["2026-10-02":].abs().max() < 0.03
    # mêmes cours par le chargeur de quant/ (liquidité, simulation, signaux)
    from quant.data_loader import _read_brvm_csv
    d = _read_brvm_csv(divisee / "actions" / "SNTS_sn_historique.csv").set_index("Date")
    assert d.loc[veille, "Cloture"] == pytest.approx(a.loc[veille, "Cloture"])


def test_marche_et_anomalies(divisee):
    prix = P.cours(False)
    fin = pd.Timestamp("2026-11-06")
    attendu = np.prod([1.02 if j == DIVISION else 1 + variation(i) for i, j in enumerate(SEANCES)]) - 1
    assert P.rendements(prix, pd.Timestamp("2026-10-01"), fin)["SNTS.sn"] == pytest.approx(attendu)
    assert P.anomalies(pd.Timestamp("2026-10-01"), fin).query("ticker == 'SNTS.sn'").empty
    jour = P.niveau(prix, pd.Timestamp("2026-10-01"), fin).pct_change().dropna()
    assert jour.abs().max() < 0.04     # pas de -18 % de Sonatel le 26/10 (les autres titres gardent leurs vraies séances)


def test_dividendes_et_nombre_de_titres(divisee):
    brut_dv = pd.read_csv(divisee / "dividendes" / "dividendes.csv", sep=";", decimal=",", encoding="utf-8-sig")
    brut_dv = brut_dv[(brut_dv["Ticker"] == "SNTS.sn") & (pd.to_datetime(brut_dv["Date_Detachement"]) < DIVISION)]
    publies = L.dividendes()                                       # affichés tels que publiés
    publies = publies[(publies["Ticker"] == "SNTS.sn") & (publies["Date_Detachement"] < DIVISION)]
    assert sorted(publies["Montant_Net_FCFA"]) == pytest.approx(sorted(brut_dv["Montant_Net_FCFA"]))
    controles = L.dividendes_controles()                           # crédités : au nouveau nominal
    controles = controles[(controles["Ticker"] == "SNTS.sn") & (controles["Date_Detachement"] < DIVISION)]
    assert sorted(controles["Montant_Net_FCFA"]) == pytest.approx(sorted(brut_dv.dropna(subset=["Montant_Net_FCFA"])
                                                                         .drop_duplicates(["Exercice", "Date_Detachement"])
                                                                         ["Montant_Net_FCFA"] / 10))
    verifiables = controles[controles["part_du_cours"].notna()]
    assert verifiables["retenu"].all() and verifiables["part_du_cours"].max() < 0.15
    assert not L.montants_incoherents(publies).any()
    s = sim.charger_dividendes(divisee / "dividendes")
    s = s[(s["ticker"] == "SNTS.sn") & (s["date_detachement"] < DIVISION)]
    assert s["montant"].max() == pytest.approx(brut_dv["Montant_Net_FCFA"].max() / 10)
    assert OT.titres("SNTS.sn", 100_000_000) == 1_000_000_000                        # fiche pas encore à jour
    assert OT.titres("SNTS.sn", 1_000_000_000) == 1_000_000_000
    assert OT.titres("ORAC.ci", 150_495_120) == 150_495_120


def test_portefeuille_ajuste_une_seule_fois(divisee):
    pf = {"frais_courtage_pct": 1.0, "montant_initial": 1_000_000.0, "liquidite": 0.0,
          "lignes": [{"id": "a", "ticker": "SNTS.sn", "date_achat": "2026-06-01", "quantite": 10,
                      "prix_achat": 29000.0, "frais_achat": 2900.0},
                     {"id": "b", "ticker": "ORAC.ci", "date_achat": "2026-06-01", "quantite": 5,
                      "prix_achat": 16000.0, "frais_achat": 800.0}],
          "ventes": [{"ticker": "SNTS.sn", "date_achat": "2026-06-01", "prix_achat": 29000.0,
                      "date_vente": "2026-07-01", "prix_vente": 31000.0, "quantite": 2, "frais_vente": 620.0,
                      "montant_net": 61380.0, "pnl_realise": 3380.0}],
          "ordres": [{"id": "o1", "ticker": "SNTS.sn", "sens": "vente", "reste": 3, "bloc": 0.0, "cree_le": "2026-10-20"},
                     {"id": "o2", "ticker": "SNTS.sn", "sens": "achat", "reste": 10 ** 12, "bloc": 50000.0,
                      "cree_le": "2026-10-20"}]}
    assert OT.ajuster_portefeuille(pf)
    l, v = pf["lignes"][0], pf["ventes"][0]
    assert (l["quantite"], l["prix_achat"], l["frais_achat"]) == (100, 2900.0, 2900.0)
    assert (v["quantite"], v["prix_achat"], v["prix_vente"], v["montant_net"]) == (20, 2900.0, 3100.0, 61380.0)
    assert pf["lignes"][1]["quantite"] == 5                                         # autre titre : inchangé
    assert pf["ordres"][0]["reste"] == 30 and pf["ordres"][1]["reste"] == 10 ** 12
    assert "SNTS.sn:2026-10-26:10" in pf["operations_titres"]
    assert not OT.ajuster_portefeuille(pf) and pf["lignes"][0]["quantite"] == 100   # une seule fois
    # valeur quotidienne continue à travers la division
    cours = pd.DataFrame({t: L.action(t)["Cloture"] for t in ("SNTS.sn", "ORAC.ci")})
    valeur = sim.valeur_quotidienne(pf, cours, L.seances())
    assert valeur.loc["2026-10-02":].pct_change().abs().max() < 0.03




def test_ponderations_du_marche(divisee, monkeypatch):
    spec = importlib.util.spec_from_file_location("composition", RACINE / "pipeline" / "build_composition_flottante.py")
    C = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(C)
    monkeypatch.setattr(C, "ACTIONS_DIR", divisee / "actions")
    monkeypatch.setattr(C, "SOCIETES_DIR", divisee / "societes")
    titres = C.load_shares()["SNTS"]
    cours = C.load_prices()["SNTS"]
    assert titres == 1_000_000_000
    capi = cours * titres
    assert capi.loc["2026-10-02":].pct_change().abs().max() < 0.03                # capitalisation continue
    assert capi.loc["2026-10-01"] == pytest.approx(45000 * 100_000_000)


# Cours réels des bulletins officiels de la cote de la BRVM (mensuels de mai et juillet 2016, quotidiens du
# 01/06/2017 et du 07/07/2017), en FCFA du jour. Rapportés au cours de data/actions du même jour, ils
# donnent le produit des opérations que Sikafinance a intégrées depuis à l'historique des cours.
COURS_DE_LA_COTE = {
    "2016-05-31": {"BOAC.ci": 212_000, "BOAN.ne": 109_000, "SHEC.ci": 119_900},
    "2016-07-29": {"ABJC.ci": 150_000, "SHEC.ci": 160_000, "STBC.ci": 161_250},
    "2017-06-01": {"BOAB.bj": 217_490, "BOABF.bf": 200_000, "BOAC.ci": 173_000, "BOAN.ne": 89_500,
                   "BOAS.sn": 74_700, "BOAM.ml": 43_000, "CBIBF.bf": 48_845, "SGBC.ci": 150_000,
                   "STBC.ci": 77_000, "SLBC.ci": 162_000, "CFAC.ci": 59_480, "PRSC.ci": 230_000,
                   "SDSC.ci": 208_000, "PALC.ci": 12_000, "ONTBF.bf": 9_445},
    "2017-07-07": {"SIBC.ci": 19_500, "TTLC.ci": 13_500, "FTSC.ci": 17_000},
}


def test_operations_integrees_contre_les_bulletins_de_la_cote():
    """INTEGREES (fractionnements et attributions gratuites des avis de la BRVM, 2016 à 2024) : leur
    produit est exactement l'écart entre cours réels et cours de data/actions. PALM CI (÷ 2 en 2017),
    ONATEL BF (÷ 2 en 2018) et les attributions BOA de juin 2016 n'y sont pas : cours d'avant bruts."""
    actives = OT.actives()
    for jour, cours in COURS_DE_LA_COTE.items():
        for ticker, reel in cours.items():
            ajuste = L.action(ticker)["Cloture"].loc[:jour].iloc[-1]
            charge = np.prod([op.rapport for op, debut in actives if op.ticker == ticker and pd.Timestamp(jour) < debut])
            assert reel / ajuste == pytest.approx(OT.rapport_integre(ticker, jour) * charge, rel=2e-3), (ticker, jour)
    assert OT.rapport_integre("STBC.ci", "2016-06-07") == 20 and OT.rapport_integre("STBC.ci", "2018-07-27") == 1
    assert OT.rapport_integre("SNTS.sn", "2026-10-01") == 1 and OT.rapport_integre("BOAC.ci", None) == 1
    assert {op.cle for op in OT.OPERATIONS}.isdisjoint({op.cle for op in OT.INTEGREES})   # jamais deux fois
