"""Règle commune des dividendes (lecture_donnees.dividendes_controles) et ses lecteurs : scraper des
dividendes, skills quant. Données du dépôt.

SITAB (STBC.ci), détachement du 07/06/2016 : 8 150 FCFA net publiés pour une clôture de veille de
8 825 FCFA, montant d'avant le fractionnement par 20 du 27/07/2018 alors que les cours en sont ajustés.
Le scraper des dividendes le ramène à 407,50 FCFA (operations_titres.INTEGREES) ; la règle reste le
garde-fou, testée sur les montants tels que publiés (fixture ``montants_publies``). Les tests valent
avant comme après la régénération de dividendes.csv par le scraper. FILTISAC (FTSC.ci), 26/09/2025 :
1 320 FCFA, dividende exceptionnel de 35 % du cours, cours en baisse de 42 %.
"""

import sys
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

import lecture_donnees as L
import fiscalite as F
import operations_titres as OT

SITAB = ("STBC.ci", pd.Timestamp("2016-06-07"))
FILTISAC = ("FTSC.ci", pd.Timestamp("2025-09-26"))
# Écartés à raison, au nominal actuel : aucun. ONATEL BF, exercice 2017, que brvm.org datait du
# 04/05/2018 (paiement le 06/06/2018, baisse du cours le 04/06/2018), est corrigé par
# scraper/corrections_dividendes.csv et retenu comme toute ligne corrigée et confirmée à la main.
ECARTES_A_RAISON: set = set()


def _cles(d: pd.DataFrame) -> set:
    return set(zip(d["Ticker"], d["Exercice"].astype(str).str.removesuffix(".0")))


@pytest.fixture
def montants_publies(monkeypatch):
    """lecture_donnees.dividendes() tel que publié, avant la conversion au nominal actuel du scraper :
    ``Montant_Publie_FCFA`` remplace ``Montant_Net_FCFA`` quand le fichier a été régénéré."""
    publie = L.dividendes()
    if "Montant_Publie_FCFA" in publie.columns:
        publie["Montant_Net_FCFA"] = publie["Montant_Publie_FCFA"].fillna(publie["Montant_Net_FCFA"])
    monkeypatch.setattr(L, "dividendes", lambda: publie.copy())
    L._dividendes_controles.cache_clear()
    yield publie
    L._dividendes_controles.cache_clear()


def _ligne(d: pd.DataFrame, cle: tuple) -> pd.Series:
    """Le dividende ordinaire de ce détachement (FILTISAC verse aussi un dividende exceptionnel ce jour-là)."""
    x = d[(d["Ticker"] == cle[0]) & (d["Date_Detachement"] == cle[1])]
    if "Nature_Montant" in x.columns:
        x = x[x["Nature_Montant"].fillna("") != "brut_exceptionnel"]
    assert len(x) == 1, cle
    return x.iloc[0]


def _veille(cle: tuple) -> float:
    return float(L.action(cle[0])["Cloture"].loc[:cle[1] - pd.Timedelta(days=1)].iloc[-1])


def test_regle_commune(montants_publies):
    """Sur les montants publiés : SITAB (8 150 FCFA, 92 % du cours, sans baisse) écarté, FILTISAC retenu."""
    d = L.dividendes_controles()
    sitab, ftsc = _ligne(d, SITAB), _ligne(d, FILTISAC)
    assert _veille(SITAB) == 8825 and sitab["Montant_Net_FCFA"] == 8150
    assert sitab["part_du_cours"] == pytest.approx(8150 / 8825) and sitab["baisse_du_jour"] < 0.05
    assert not sitab["retenu"]
    assert ftsc["part_du_cours"] > L.DIVIDENDE_MAX and ftsc["baisse_du_jour"] > 0.40 and ftsc["retenu"]
    assert not d.loc[d["part_du_cours"].isna(), "retenu"].any()              # invérifiable : jamais crédité
    retenus, ecartes = L.dividendes_retenus(), L.dividendes_ecartes()
    assert len(retenus) + len(ecartes) + int(d["part_du_cours"].isna().sum()) == len(d)
    assert ((ecartes["part_du_cours"] > L.DIVIDENDE_MAX)
            & (ecartes["baisse_du_jour"].fillna(0) < L.CONFIRMATION * ecartes["part_du_cours"])).all()
    publies = L.dividendes()                                                  # tableaux tels que publiés
    incoherents = L.montants_incoherents(publies)
    assert incoherents.sum() == len(ecartes) and bool(incoherents[_ligne(publies, SITAB).name])


















def test_skills_quant(montants_publies):
    """Socle des skills quant (.claude/skills/brvm-quant/scripts/donnees.py) : mêmes dividendes retenus,
    cours ajustés sans les 8 150 FCFA publiés de SITAB et avec les 1 320 FCFA de FILTISAC, baisse de
    FILTISAC du 26/09/2025 expliquée par son dividende."""
    sys.path.insert(0, str(L.RACINE / ".claude" / "skills" / "brvm-quant" / "scripts"))
    import donnees as d

    d._dividendes.cache_clear()                      # le module lit les montants publiés de la fixture
    try:
        r = d.dividendes_retenus()
        assert set(zip(r["ticker"], r["date_detachement"], r["montant_net_fcfa"])) == set(
            zip(*(L.dividendes_retenus()[c] for c in ("Ticker", "Date_Detachement", "Montant_Net_FCFA"))))
        sitab = d.dividendes(SITAB[0])
        assert sitab.loc[sitab["date_detachement"] == SITAB[1], "retenu"].tolist() == [False]
        for (ticker, jour), facteur in ((SITAB, 1.0), (FILTISAC, 1 - (1320 + 680.67) / _veille(FILTISAC))):
            ratio = (d.cours(ticker, ajuste=True) / d.cours(ticker))[ticker]     # ajustement à chaque séance
            k = ratio.index.get_loc(jour)
            assert ratio.iloc[k - 1] == pytest.approx(facteur * ratio.iloc[k])   # veille du détachement
        an = d.anomalies(FILTISAC[0])
        assert an.loc[an["date"] == FILTISAC[1], "type"].tolist() == ["détachement"]
    finally:
        d._dividendes.cache_clear()


def test_scraper_ramene_au_nominal_actuel():
    """scraper_dividendes, sans réseau : un montant publié par la BRVM avant une opération intégrée aux
    cours est divisé par son rapport (SITAB, 8 150 FCFA : 407,50 FCFA ; BOA CI 2023, 684 FCFA avant
    l'attribution d'une action pour une de 2024 : les 342 FCFA de Sikafinance) ; un montant de
    Sikafinance, déjà au nominal actuel, ne l'est pas, ni celui de Sonatel (division à venir). Un
    dividende ivoirien de l'exercice 2024 est publié brut : FILTISAC, 1 320 FCFA bruts, 1 161,60 nets
    pour un particulier (IRVM 12 %) ; Sonatel est publié net."""
    sys.path.insert(0, str(L.RACINE / "scraper"))
    import scraper_dividendes as SD

    brvm = [{"Ticker": t, "Exercice": e, "Date_Detachement": j, "Date_Paiement": "", "Montant_Net_FCFA": m}
            for t, e, j, m in (("STBC.ci", "2015", "2016-06-07", 8150.0), ("BOAC.ci", "2023", "2024-04-25", 684.0),
                               ("FTSC.ci", "2024", "2025-09-26", 1320.0), ("SNTS.sn", "2025", "2026-05-22", 1740.0))]
    sika = [{"Ticker": "BOAC.ci", "Div_2023": 342.0, "Rend_2023_Pct": 9.4}, {"Ticker": "STBC.ci", "Div_2016": 206.2}]
    df = SD.to_dataframe(SD.merge(SD.normalize_brvm(brvm) + SD.normalize_sika([], sika)), datetime(2026, 10, 2))
    lignes = df.set_index(["Ticker", "Exercice"])[["Montant_Publie_FCFA", "Rapport_Division", "Montant_Net_FCFA"]]
    assert lignes.loc[("STBC.ci", "2015")].tolist() == [8150, 20, 407.5]
    assert lignes.loc[("BOAC.ci", "2023")].tolist() == [684, 2, 342]
    assert lignes.loc[("FTSC.ci", "2024")].tolist() == [1320, 1, 1161.6]
    assert lignes.loc[("SNTS.sn", "2025")].tolist() == [1740, 1, 1740]
    assert lignes.loc[("STBC.ci", "2016")].tolist() == [206.2, 1, 206.2]             # Sikafinance seul
    nature = df.set_index(["Ticker", "Exercice"])[["Nature_Montant", "Montant_Brut_FCFA"]]
    assert nature.loc[("FTSC.ci", "2024")].tolist() == ["brut", 1320]
    assert nature.loc[("SNTS.sn", "2025"), "Nature_Montant"] == "net"
    assert pd.isna(nature.loc[("SNTS.sn", "2025"), "Montant_Brut_FCFA"])
    assert nature.loc[("BOAC.ci", "2023"), "Nature_Montant"] == "net"              # exercice 2023 : publié net


def test_scraper_complete_les_doublons_brvm():
    """brvm.org publie parfois deux lignes pour un même dividende, l'une incomplète : date ex-dividende
    vide, montant illisible (« 78 FCFÀ », « 72 CFA »). La fusion garde la plus complète et la complète
    par l'autre (TOTAL CI, SAPH, SUCRIVOIRE, exercice 2017)."""
    sys.path.insert(0, str(L.RACINE / "scraper"))
    import scraper_dividendes as SD

    brvm = [{"Ticker": t, "Exercice": "2017", "Date_Detachement": j, "Date_Paiement": p, "Montant_Net_FCFA": m}
            for t, j, p, m in (("TTLC.ci", "", "2018-09-28", 103.45), ("TTLC.ci", "2018-09-26", "2018-09-28", 103.45),
                               ("SPHC.ci", "", "2018-09-27", None), ("SPHC.ci", "2018-09-25", "2018-09-27", 78.0),
                               ("SCRC.ci", "", "2018-09-28", 72.0), ("SCRC.ci", "2018-09-26", "2018-09-28", None))]
    df = SD.to_dataframe(SD.merge(SD.normalize_brvm(brvm)), datetime(2026, 10, 2)).set_index("Ticker")
    assert df.loc["TTLC.ci", ["Date_Detachement", "Montant_Net_FCFA"]].tolist() == ["2018-09-26", 103.45]
    assert df.loc["SPHC.ci", ["Date_Detachement", "Montant_Net_FCFA"]].tolist() == ["2018-09-25", 78.0]
    assert df.loc["SCRC.ci", ["Date_Detachement", "Montant_Net_FCFA"]].tolist() == ["2018-09-26", 72.0]
    assert (df["Statut"] == "Passé").all()


def test_scraper_lit_les_colonnes_par_leur_titre():
    """Certaines pages de brvm.org insèrent « Date ex-coupon » avant « Date ex-dividende » (paiements de
    2022) : lues par position, la date passait pour le montant et le montant était perdu (Sonatel 2021,
    1 400 FCFA détachés le 16/05/2022)."""
    from bs4 import BeautifulSoup

    sys.path.insert(0, str(L.RACINE / "scraper"))
    import scraper_dividendes as SD

    def tableau(titres, ligne):
        th = "".join(f"<th>{t}</th>" for t in titres)
        td = "".join(f"<td>{c}</td>" for c in ligne)
        return BeautifulSoup(f"<table><tr>{th}</tr><tr>{td}</tr></table>", "lxml").find("table")

    titres = ["Emetteur", "Obligation", "Action", "Exercice comptable", "Date de paiement", "Date ex-dividende",
              "Montant du dividende net", "Avis", ""]
    avec_coupon = titres[:5] + ["Date ex-coupon"] + titres[5:]
    for t, ligne in ((avec_coupon, ["SONATEL", "", "", "2021", "18 mai 2022", "", "16 mai 2022", "1 400 FCFA", "", ""]),
                     (titres, ["SONATEL", "", "", "2021", "18 mai 2022", "16 mai 2022", "1 400 FCFA", "", ""])):
        r = SD.parse_brvm_table(tableau(t, ligne))[0]
        assert (r["Ticker"], r["Exercice"], r["Date_Paiement"], r["Date_Detachement"], r["Montant_Net_FCFA"]) == \
            ("SNTS.sn", "2021", "2022-05-18", "2022-05-16", 1400.0)


def test_scraper_montants_saisis_a_la_main():
    """Le tableau de brvm.org est saisi à la main : toutes les écritures du franc CFA sont lues, un
    montant en dollars (ETI) ne l'est pas (converti par corrections_dividendes.csv)."""
    sys.path.insert(0, str(L.RACINE / "scraper"))
    import scraper_dividendes as SD

    lus = {"1 740 FCFA": 1740, "425 F CFA": 425, "XOF 8": 8, "160 XOF": 160, "79,58 FCA": 79.58,
           "113,5125 FCF A": 113.5125, "13 500F CFA": 13500, "3 839 FCA net par action": 3839,
           "270 FCFA net par action": 270, "78 FCFÀ": 78, "72 CFA": 72, "2 771,41 CFA": 2771.41,
           "727,91 25 FCFA": 727.9125, "1,208": 1.208}
    for texte, montant in lus.items():
        assert SD.montant_fcfa(texte) == pytest.approx(montant), texte
    for texte in ("0,16 cents de dollars", "0,11 $", "A préciser", "", None):
        assert SD.montant_fcfa(texte) is None, texte


def test_scraper_exercice_de_l_avis():
    """Exercice du tableau contredit par le nom de l'avis et par l'année de paiement moins un : celui de
    l'avis (SGBCI, payé le 25/06/2024, « exercice_2023 », étiqueté 2022). Le nom seul ne suffit pas
    (SIB CI, payé le 19/06/2020 pour l'exercice 2019, avis nommé « exercice_2020 »)."""
    sys.path.insert(0, str(L.RACINE / "scraper"))
    import scraper_dividendes as SD

    def ligne(t, e, paiement, avis):
        return {"Ticker": t, "Exercice": e, "Date_Detachement": "", "Date_Paiement": paiement, "Montant_Net_FCFA": 100.0,
                "Avis_URL": f"https://www.brvm.org/sites/default/files/avis_paiement_de_dividendes_{avis}.pdf"}

    lignes = SD.normalize_brvm([ligne("SGBC.ci", "2022", "2024-06-25", "exercice_2023"),
                                ligne("SGBC.ci", "2022", "2023-05-31", "exercice_2022"),
                                ligne("SIBC.ci", "2019", "2020-06-19", "exercice_2020")])
    assert [(r["Ticker"], r["Exercice"]) for r in lignes] == [("SGBC.ci", "2023"), ("SGBC.ci", "2022"), ("SIBC.ci", "2019")]


def test_scraper_corrections_et_dates_estimees():
    """Après la fusion : une correction vérifiée remplace dates, montant publié et nature (BOA CI 2024 :
    469 FCFA nets à 10 % sur brvm.org, 521 bruts) ; un dividende payé sans date de détachement reçoit
    une date estimée 2 jours ouvrés avant le paiement (1 à partir de 2026) ; un montant de Sikafinance,
    déjà au nominal actuel, n'est pas reconverti."""
    sys.path.insert(0, str(L.RACINE / "scraper"))
    import scraper_dividendes as SD

    brvm = [{"Ticker": t, "Exercice": e, "Date_Detachement": j, "Date_Paiement": p, "Montant_Net_FCFA": m}
            for t, e, j, p, m in (("BOAC.ci", "2024", "2025-05-16", "2025-05-20", 469.0),
                                  ("TTLC.ci", "2019", "", "2020-09-25", 113.5125),
                                  ("SOGC.ci", "2025", "2026-07-05", "2026-08-06", 570.0),
                                  ("NTLC.ci", "2025", "", "2026-09-07", 420.0))]
    sika = [{"Ticker": "BOAB.bj", "Div_2023": 353.0}]
    lignes = SD.merge(SD.normalize_brvm(brvm) + SD.normalize_sika([], sika))
    corrections = [
        {"Ticker": "BOAC.ci", "Exercice": "2024", "Date_Detachement": "", "Date_Paiement": "",
         "Montant_Publie_FCFA": "521", "Nature_Montant": "brut", "Motif": "brut de l'avis"},
        {"Ticker": "SOGC.ci", "Exercice": "2025", "Date_Detachement": "2026-08-05", "Date_Paiement": "",
         "Montant_Publie_FCFA": "", "Nature_Montant": "", "Motif": "« juillet » pour « août »"},
        {"Ticker": "BOAB.bj", "Exercice": "2023", "Date_Detachement": "2024-05-23", "Date_Paiement": "2024-05-27",
         "Montant_Publie_FCFA": "", "Nature_Montant": "", "Motif": "dates de l'avis"}]
    assert SD.appliquer_corrections(lignes, corrections) == 3
    assert SD.estimer_detachements(lignes) == 2
    df = SD.to_dataframe(lignes, datetime(2026, 10, 2)).set_index(["Ticker", "Exercice"])
    assert df.loc[("BOAC.ci", "2024"), ["Montant_Brut_FCFA", "Montant_Net_FCFA", "Nature_Montant"]].tolist() ==         [521, pytest.approx(458.48), "brut"]
    assert df.loc[("SOGC.ci", "2025"), ["Date_Detachement", "Correction"]].tolist() == ["2026-08-05", "« juillet » pour « août »"]
    assert df.loc[("BOAB.bj", "2023"), ["Date_Detachement", "Montant_Net_FCFA"]].tolist() == ["2024-05-23", 353]
    assert df.loc[("TTLC.ci", "2019"), ["Date_Detachement", "Detachement_Estime"]].tolist() == ["2020-09-23", True]
    assert df.loc[("NTLC.ci", "2025"), ["Date_Detachement", "Detachement_Estime"]].tolist() == ["2026-09-04", True]
    assert not df.loc[("BOAC.ci", "2024"), "Detachement_Estime"]


def test_corrections_du_depot():
    """scraper/corrections_dividendes.csv : colonnes, dates AAAA-MM-JJ, titres connus, un motif par ligne,
    un seul passage par (titre, exercice, dividende exceptionnel ou non)."""
    sys.path.insert(0, str(L.RACINE / "scraper"))
    import scraper_dividendes as SD

    corrections = SD.lire_corrections()
    assert corrections and all(c["Motif"] for c in corrections)
    cles = [(c["Ticker"], c["Exercice"], c["Nature_Montant"] == "brut_exceptionnel") for c in corrections]
    assert len(cles) == len(set(cles))
    assert {t for t, _, _ in cles} <= set(L.tickers())
    for c in corrections:
        for champ in ("Date_Detachement", "Date_Paiement"):
            assert not c[champ] or pd.Timestamp(c[champ]).strftime("%Y-%m-%d") == c[champ]
        assert c["Nature_Montant"] in ("", "brut", "net", "brut_exceptionnel")


def test_dividende_exceptionnel_a_cote_de_l_ordinaire():
    """FILTISAC, exercice 2024 : 1 320 FCFA brut ordinaires (IRVM 12 %) et 680,67 FCFA brut
    exceptionnels (IRVM 17 %), détachés le même jour (calendrier de paiement de la BRVM) : deux lignes."""
    sys.path.insert(0, str(L.RACINE / "scraper"))
    import scraper_dividendes as SD

    ligne = {"Ticker": "FTSC.ci", "Exercice": "2024", "Date_Detachement": "2025-09-26",
             "Date_Paiement": "2025-09-30", "Montant_Publie_FCFA": 1320.0, "Nature_Montant": "brut",
             "Origine_Montant": "brvm.org", "_src": {"brvm.org"}}
    recs = [SD._ramener(dict(ligne))]
    SD.appliquer_corrections(recs, [c for c in SD.lire_corrections() if c["Ticker"] == "FTSC.ci"])
    nets = sorted((r["Nature_Montant"], r["Montant_Net_FCFA"]) for r in recs)
    assert nets == [("brut", 1161.6), ("brut_exceptionnel", 564.9561)]


def test_dividende_corrige_retenu(monkeypatch):
    """Un dividende corrigé et confirmé à la main (colonne Correction) est retenu même si la baisse du
    cours ne le confirme pas (ONATEL BF, 04/06/2018 : 16 % du cours, baisse arrêtée à 7,8 % par la limite
    de séance) ; sans correction, la règle s'applique."""
    publie = L.dividendes()
    ligne = (publie["Ticker"] == SITAB[0]) & (publie["Date_Detachement"] == SITAB[1])
    publie.loc[ligne, "Montant_Net_FCFA"] = 8150.0
    for motif, attendu in (("", False), ("confirmé par l'avis", True)):
        d = publie.assign(Correction=np.where(ligne, motif, ""))
        monkeypatch.setattr(L, "dividendes", lambda: d.copy())
        L._dividendes_controles.cache_clear()
        assert bool(_ligne(L.dividendes_controles(), SITAB)["retenu"]) is attendu
    L._dividendes_controles.cache_clear()


def test_statut_du_jour():
    """Statut recalculé à la lecture : « A venir » jusqu'au jour du détachement, « Passé » ensuite."""
    jours = pd.Series(pd.to_datetime(["2026-09-30", "2026-10-02", "2026-10-05", None]))
    assert L.statut(jours, "2026-10-02").tolist() == ["Passé", "A venir", "A venir", "A préciser"]




def _au_nominal_actuel(d: pd.DataFrame) -> pd.DataFrame:
    """La conversion du scraper appliquée à des montants publiés : montants de la BRVM ou corrigés
    seulement, rapport des opérations intégrées qui suivent le détachement (à défaut, le paiement),
    puis net d'IRVM au taux du particulier si le montant publié est brut."""
    if "Origine_Montant" in d.columns:
        brvm = d["Origine_Montant"].fillna("").isin(("brvm.org", "correction"))
    else:
        brvm = d["Sources"].fillna("").str.contains("brvm.org")
    jour = d["Date_Detachement"].fillna(d["Date_Paiement"])
    rapport = pd.Series([OT.rapport_integre(t, j) if b else 1.0 for t, j, b in zip(d["Ticker"], jour, brvm)],
                        index=d.index)
    net = d["Montant_Net_FCFA"].where(rapport == 1, (d["Montant_Net_FCFA"] / rapport).round(4))
    if "Nature_Montant" in d.columns:
        net = net.where(d["Nature_Montant"] != "brut", (net * (1 - F.TAUX_DEFAUT["particulier"] / 100)).round(4))
        net = net.where(d["Nature_Montant"] != "brut_exceptionnel",
                        (net * (1 - F.TAUX_EXCEPTIONNEL["particulier"] / 100)).round(4))
    return d.assign(Montant_Net_FCFA=net)


def test_conversion_a_la_source(montants_publies, monkeypatch):
    """Ramenés au nominal actuel comme le fait le scraper, les montants publiés sont cohérents avec les
    cours : la règle n'écarte plus que ``ECARTES_A_RAISON``, SITAB devient 407,50 FCFA, FILTISAC reste
    1 320 FCFA (1 161,60 nets pour un particulier une fois le fichier régénéré : montant publié brut)."""
    convertis = _au_nominal_actuel(montants_publies)
    monkeypatch.setattr(L, "dividendes", lambda: convertis.copy())
    L._dividendes_controles.cache_clear()
    d = L.dividendes_controles()
    assert _cles(L.dividendes_ecartes()) <= ECARTES_A_RAISON
    sitab, ftsc = _ligne(d, SITAB), _ligne(d, FILTISAC)
    assert sitab["Montant_Net_FCFA"] == pytest.approx(407.5) and sitab["retenu"]
    brut = "Nature_Montant" in montants_publies.columns
    assert ftsc["Montant_Net_FCFA"] == pytest.approx(1161.6 if brut else 1320) and ftsc["retenu"]


def test_fichier_regenere_au_nominal_actuel():
    """Une fois dividendes.csv régénéré par le scraper : montant = montant publié / rapport, rapport
    tiré de operations_titres.INTEGREES pour les montants BRVM, et rien d'écarté par la règle hors
    ``ECARTES_A_RAISON``."""
    d = L.dividendes()
    if "Rapport_Division" not in d.columns:
        pytest.skip("dividendes.csv pas encore régénéré par le scraper")
    attendu = _au_nominal_actuel(d.assign(Montant_Net_FCFA=d["Montant_Publie_FCFA"]))
    assert d["Montant_Net_FCFA"].fillna(-1).to_numpy() == pytest.approx(
        attendu["Montant_Net_FCFA"].fillna(-1).to_numpy(), abs=1e-3)
    assert _cles(L.dividendes_ecartes()) <= ECARTES_A_RAISON
