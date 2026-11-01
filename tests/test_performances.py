"""Mesures de la page Performances (quant/performances.py), sur les données du dépôt."""

import numpy as np
import pandas as pd
import pytest

import lecture_donnees as L
from quant import performances as P

S = P.seances()
FIN = S.max()


@pytest.fixture(scope="module")
def prix():
    return P.cours(False)


@pytest.fixture(scope="module")
def prix_tr():
    return P.cours(True)


def test_bases_des_periodes():
    an = P.date_base("AN")
    assert an < pd.Timestamp(FIN.year, 1, 1) and S[S.searchsorted(an) + 1] >= pd.Timestamp(FIN.year, 1, 1)
    lundi = FIN.normalize() - pd.Timedelta(days=FIN.weekday())
    assert P.date_base("SEM") < lundi <= S[S.searchsorted(P.date_base("SEM")) + 1]
    un_an = P.date_base("1A")
    assert un_an <= FIN - pd.DateOffset(years=1) < S[S.searchsorted(un_an) + 1]
    assert P.date_base("10A", pd.Timestamp("2009-06-30")) is None        # avant le début des données


def test_rendement_cours_seul(prix):
    b = P.date_base("1A")
    cl = L.action("SNTS.sn")["Cloture"]
    attendu = cl.loc[:FIN].iloc[-1] / cl.loc[:b].iloc[-1] - 1
    assert P.rendements(prix, b, FIN)["SNTS.sn"] == pytest.approx(attendu)
    an = P.tableau(prix, ["3A"], annuel=True).loc["SNTS.sn", "3A"]
    total = P.rendements(prix, P.date_base("3A"), FIN)["SNTS.sn"]
    ans = (FIN - P.date_base("3A")).days / 365.25
    assert (1 + an) ** ans == pytest.approx(1 + total)


def test_dividende_reinvesti(prix, prix_tr):
    """Un seul détachement dans la période : rendement total = (1 + rendement du cours) / (1 - D / veille) - 1."""
    dv = L.dividendes_controles()
    b = P.date_base("1A")
    snts = dv[(dv["Ticker"] == "SNTS.sn") & (dv["Date_Detachement"] > b) & (dv["Date_Detachement"] <= FIN)]
    assert len(snts) == 1
    jour, montant = snts["Date_Detachement"].iloc[0], snts["Montant_Net_FCFA"].iloc[0]
    veille = prix["SNTS.sn"].loc[:jour - pd.Timedelta(days=1)].iloc[-1]
    r_cours = P.rendements(prix, b, FIN)["SNTS.sn"]
    r_total = P.rendements(prix_tr, b, FIN)["SNTS.sn"]
    assert r_total == pytest.approx((1 + r_cours) / (1 - montant / veille) - 1)
    assert prix_tr["SNTS.sn"].iloc[-1] == prix["SNTS.sn"].iloc[-1]       # dernier cours inchangé


def test_marche_et_contributions(prix, prix_tr):
    ix = P.indices()
    for code in ("AN", "1A", "3A"):
        b = P.date_base(code)
        c = P.contributions(prix, b, FIN)
        assert c["contribution"].sum() == pytest.approx(P.marche(prix, b, FIN), abs=1e-9)
        assert abs(P.marche(prix, b, FIN) - P.rendements(ix, b, FIN)["BRVMC"]) < 0.02
        assert P.marche(prix_tr, b, FIN) > P.marche(prix, b, FIN)            # les dividendes s'ajoutent
    secteurs = P.par_secteur(prix, P.date_base("AN"), FIN)
    assert secteurs["poids"].sum() == pytest.approx(1)
    assert secteurs["contribution"].sum() == pytest.approx(P.marche(prix, P.date_base("AN"), FIN))
    assert P.contributions(prix, P.debut_poids() - pd.Timedelta(days=30), FIN).empty   # pondérations non vérifiées


def test_introduction_en_cours_de_periode(prix):
    b = P.date_base("5A")
    c = P.contributions(prix, b, FIN)
    premiere = L.action("ORAC.ci").index.min()
    assert premiere > b and c.loc["ORAC.ci", "poids"] == 0 and c.loc["ORAC.ci", "contribution"] != 0


def test_annees_et_mois(prix):
    annuels, partiel = P.rendements_annuels(prix, 2016)
    complets = annuels[FIN.year][~partiel[FIN.year]].dropna()          # une introduction de l'année : depuis sa cotation
    assert complets.equals(P.tableau(prix, ["AN"])["AN"].dropna().rename(FIN.year))
    premiere = L.action("BICB.bj").index.min()
    assert bool(partiel.loc["BICB.bj", premiere.year]) and not bool(partiel.loc["SNTS.sn", premiere.year])
    mensuels = P.rendements_mensuels(P.indices()["BRVMC"])
    annee = FIN.year - 1
    composes = (1 + mensuels.loc[annee]).prod() - 1
    assert composes == pytest.approx(P.rendements_annuels(P.indices(), annee)[0].loc["BRVMC", annee])
    saison = P.saisonnalite(mensuels)
    assert list(saison.index) == list(range(1, 13)) and saison["hausse"].between(0, 1).all()


def test_risque_liquidite_anomalies(prix_tr):
    b = P.date_base("3A")
    rq = P.risque(prix_tr, b, FIN)
    snts = rq.loc["SNTS.sn"]
    assert snts["volatilite"] > 0 and snts["perte_max"] <= 0
    assert snts["sharpe"] == pytest.approx((snts["rendement_annuel"] - P.TAUX_SANS_RISQUE) / snts["volatilite"])
    liq = P.liquidite(P.date_base("1A"), FIN)
    assert liq.between(0, 1).all()
    a = P.anomalies()
    assert not ((a["ticker"] == "FTSC.ci") & (a["date"] == pd.Timestamp("2025-09-26"))).any()  # dividende
    assert (a["ticker"] == "ONTBF.bf").sum() > 10                                                 # cours erronés
    hauts = P.plus_hauts(P.cours(False))
    assert ((hauts["position_52s"].dropna() >= 0) & (hauts["position_52s"].dropna() <= 1)).all()
    assert (hauts["repli"].dropna() <= 1e-12).all()


def test_dividendes_incoherents_ecartes(prix, prix_tr):
    """SITAB 2016 : jamais les 8 150 FCFA publiés (92 % du cours, montant d'avant le fractionnement par 20) ;
    au plus les 407,50 FCFA que le scraper en tire (4,6 %). Le dividende exceptionnel de FILTISAC (35 %,
    cours en baisse de 42 %) est réinvesti. La règle elle-même est testée dans test_dividendes.py."""
    annuels, _ = P.rendements_annuels(prix_tr, 2016)
    annuels_cours, _ = P.rendements_annuels(prix, 2016)
    assert annuels_cours.loc["STBC.ci", 2016] <= annuels.loc["STBC.ci", 2016] < annuels_cours.loc["STBC.ci", 2016] + 0.1
    assert annuels.loc["FTSC.ci", 2025] > annuels_cours.loc["FTSC.ci", 2025] + 0.3
