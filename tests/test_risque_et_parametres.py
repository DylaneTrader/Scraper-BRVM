"""Paramètres de calcul de l'application (taux sans risque, seuil d'illiquidité, cours figé), mesures de
risque de la page Performances et indices construits par l'application (marché et secteurs)."""

import numpy as np
import pandas as pd
import pytest

from quant import performances as P

S = P.seances()
FIN = S.max()


@pytest.fixture(scope="module")
def prix_tr():
    return P.cours(True)




def test_mesures_de_risque(prix_tr):
    """Formules de l'onglet Rendement et risque, recalculées à la main pour Sonatel sur trois ans."""
    b = P.date_base("3A")
    taux = 0.035
    m = P.mesures_risque(prix_tr, b, FIN, taux, marche=P.niveau(prix_tr, b, FIN)).loc["SNTS.sn"]
    s = prix_tr["SNTS.sn"].loc[b:FIN]
    r = s.resample("W-FRI").last().pct_change().dropna()
    assert m["semaines"] == len(r)
    assert m["volatilite"] == pytest.approx(r.std() * np.sqrt(52))
    rf = (1 + taux) ** (1 / 52) - 1
    assert m["volatilite_baissiere"] == pytest.approx(np.sqrt(((r - rf).clip(upper=0) ** 2).mean()) * np.sqrt(52))
    annuel = (s.iloc[-1] / s.iloc[0]) ** (365.25 / (FIN - b).days) - 1
    assert m["rendement_annuel"] == pytest.approx(annuel)
    assert m["sharpe"] == pytest.approx((annuel - taux) / m["volatilite"])
    assert m["sortino"] == pytest.approx((annuel - taux) / m["volatilite_baissiere"])
    recul = s / s.cummax() - 1
    assert m["perte_max"] == pytest.approx(recul.min()) and m["calmar"] == pytest.approx(annuel / -recul.min())
    assert m["ulcere"] == pytest.approx(np.sqrt((recul ** 2).mean()))
    assert m["var95"] == pytest.approx(r.quantile(0.05)) and m["cvar95"] <= m["var95"] < 0
    assert 0 < m["jours_sous_plus_haut"] <= (FIN - b).days and 0.5 < m["beta"] < 1.6


def test_score_de_risque():
    """0 pour le titre le moins risqué sur toutes les mesures, 100 pour le plus risqué ; trois niveaux."""
    m = pd.DataFrame({"volatilite": [0.1, 0.2, 0.3], "volatilite_baissiere": [0.05, 0.1, 0.2],
                      "perte_max": [-0.1, -0.2, -0.5], "cvar95": [-0.02, -0.04, -0.08], "ulcere": [0.02, 0.05, 0.2]},
                     index=["calme", "moyen", "agite"])
    sc = P.score_risque(m)
    assert sc.tolist() == [0.0, 50.0, 100.0]
    assert [P.niveau_risque(x) for x in sc] == ["Faible", "Modéré", "Élevé"]
    assert P.niveau_risque(np.nan) == ""


def test_seuil_et_cours_fige():
    """Plus le nombre de clôtures égales tolérées est grand, moins il y a de séances « figées »."""
    b = P.date_base("1A")
    strict, souple = P.liquidite(b, FIN, 2), P.liquidite(b, FIN, 8)
    assert (strict >= souple - 1e-12).all() and (strict > souple).any()
    assert P.liquidite(b, FIN).equals(P.liquidite(b, FIN, 3))          # 3 clôtures par défaut


def test_indices_construits(prix_tr):
    """Marché et sept secteurs (services publics compris), base 100 au début des pondérations vérifiées ;
    le marché construit est celui de la page Performances."""
    ic = P.indices_construits(P.cours(False))
    assert list(ic.columns)[0] == "Marché BRVM" and set(P.INDICE_DU_SECTEUR) <= set(ic.columns)
    assert ic.iloc[0].eq(100).all() and ic.index[0] >= P.debut_poids()
    assert ic["Marché BRVM"].equals(P.serie_marche(P.cours(False)).reindex(ic.index))
    comp = P.composition(FIN)
    assert comp["poids_marche"].sum() == pytest.approx(1)
    assert comp.groupby("secteur")["poids_secteur"].sum().apply(lambda x: x == pytest.approx(1)).all()
    tr = P.indices_construits(prix_tr)
    assert tr["Marché BRVM"].iloc[-1] > ic["Marché BRVM"].iloc[-1]             # les dividendes s'ajoutent


def test_lecture_combinee_couvre_toutes_les_combinaisons():
    from quant import fear_greed as FG
    from quant import regime as RG
    assert RG.ZONES_FG == [e[1] for e in FG.ECHELLE]
    assert set(RG.LECTURES_COMBINEES) == {(r, z) for r in RG.ORDRE for z in RG.ZONES_FG}
    titres = [t for t, _ in RG.LECTURES_COMBINEES.values()]
    assert len(set(titres)) == len(titres) == 30          # une lecture propre à chaque combinaison
    for r in RG.ORDRE:
        for z in RG.ZONES_FG:
            texte = RG.lecture_combinee(r, 50.0, 50.0, z)
            assert texte.startswith(f"**{RG.LECTURES_COMBINEES[(r, z)][0]}**") and "\u2014" not in texte


def test_fear_greed_version_revisee():
    import numpy as np
    import pandas as pd
    from quant import fear_greed as FG
    assert FG.FENETRE_DEFAUT == 756 and FG.LISSAGE_SCORE == 10
    idx = pd.RangeIndex(30)
    rangs = pd.DataFrame({"momentum": 90.0, "participation": 30.0, "force": 50.0, "demande": 20.0,
                          "vol_baissiere": 40.0}, index=idx)
    # trois piliers à poids égaux : (90 + (30 + 50) / 2 + (20 + 40) / 2) / 3
    assert np.allclose(FG.score_revise(rangs, lissage=1), (90 + 40 + 30) / 3)
    rangs.loc[20:, "momentum"] = 0.0
    s = FG.score_revise(rangs)
    assert np.isclose(s.iloc[24], ((160 / 3) * 5 + (70 / 3) * 5) / 10)   # moyenne des 10 dernières séances
