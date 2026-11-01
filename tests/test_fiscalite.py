"""Profil fiscal et IRVM des dividendes (fiscalite.py) : net d'un dividende publié brut selon le profil
du membre, taux réglés par l'administrateur, profil choisi par chaque membre, isolé d'une exécution à
l'autre, et cache du contrôle des dividendes propre à chaque profil."""

import threading

import pandas as pd
import pytest

import fiscalite as F
import lecture_donnees as L

FILTISAC = ("FTSC.ci", pd.Timestamp("2025-09-26"))


@pytest.fixture(autouse=True)
def profil_par_defaut():
    F.regler(F.PROFIL_DEFAUT)
    yield
    F.regler(F.PROFIL_DEFAUT)
    L._dividendes_controles.cache_clear()


def test_net_selon_le_profil():
    """Orange CI, exercice 2024 : 750 FCFA bruts, 660 nets pour un particulier, 675 pour une personne
    morale ; un montant publié net (Sonatel, 1 655) est le même pour tous."""
    df = pd.DataFrame({"Ticker": ["ORAC.ci", "SNTS.sn"], "Montant_Net_FCFA": [660.0, 1655.0],
                       "Montant_Brut_FCFA": [750.0, None]})
    assert F.actif() == ("particulier", 12.0)
    assert F.appliquer(df)["Montant_Net_FCFA"].tolist() == [660, 1655]
    F.regler("institutionnel")
    assert F.appliquer(df)["Montant_Net_FCFA"].tolist() == [675, 1655]
    F.regler("institutionnel", {"institutionnel": 15})
    assert F.appliquer(df)["Montant_Net_FCFA"].tolist() == [637.5, 1655]
    assert F.regler("inconnu", {"particulier": 80}) == ("particulier", 12.0)      # taux hors bornes ignoré


def test_profil_propre_a_chaque_execution():
    """Deux membres en même temps (deux fils d'exécution Streamlit) : chacun garde son profil."""
    vus = {}

    def membre(nom, profil):
        F.regler(profil)
        barriere.wait()
        vus[nom] = F.actif()

    barriere = threading.Barrier(2)
    fils = [threading.Thread(target=membre, args=a) for a in (("awa", "institutionnel"), ("kofi", "particulier"))]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert vus == {"awa": ("institutionnel", 10.0), "kofi": ("particulier", 12.0)}
    assert F.actif() == ("particulier", 12.0)


def test_controle_des_dividendes_par_profil(monkeypatch):
    """Le contrôle commun (lecture_donnees, en cache) crédite le net du profil actif : FILTISAC 2024,
    1 320 FCFA bruts, 1 161,60 nets pour un particulier, 1 188 pour une personne morale."""
    brut = L.dividendes()
    ligne = (brut["Ticker"] == FILTISAC[0]) & (brut["Date_Detachement"] == FILTISAC[1])
    brut = brut.assign(Montant_Brut_FCFA=None, Nature_Montant="net")
    brut.loc[ligne, ["Montant_Brut_FCFA", "Nature_Montant"]] = [1320.0, "brut"]
    monkeypatch.setattr(L, "dividendes", lambda: L.preparer_dividendes(brut.copy()))
    L._dividendes_controles.cache_clear()
    for profil, net in (("particulier", 1161.6), ("institutionnel", 1188.0), ("particulier", 1161.6)):
        F.regler(profil)
        d = L.dividendes_retenus()
        x = d[(d["Ticker"] == FILTISAC[0]) & (d["Date_Detachement"] == FILTISAC[1])]
        assert x["Montant_Net_FCFA"].tolist() == [pytest.approx(net)], profil


