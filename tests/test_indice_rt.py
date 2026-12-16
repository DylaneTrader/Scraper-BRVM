"""Relevé du BRVM Composite Total Return sur brvm.org : lecture de la page, datation par la clôture du
Composite, et aucune écriture quand la séance ne peut pas être datée."""

import sys
from pathlib import Path

import pandas as pd

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "scraper"))
import scraper_indice_rt as RT  # noqa: E402

PAGE = """
<h2>Indices</h2>
<table><thead><tr><th>Nom</th><th>Fermeture précédente</th><th>Fermeture</th><th>Variation (%)</th>
<th>Variation 31 décembre (%)</th></tr></thead><tbody>
<tr><td>BRVM-30</td><td>234,31</td><td>235,11</td><td>0,34</td><td>1,97</td></tr>
<tr><td>BRVM - COMPOSITE</td><td>483,90</td><td>485,24</td><td>0,28</td><td>1,70</td></tr>
</tbody></table>
<h2>Indice Total Return</h2>
<table><tr><td>Nom</td><td>Fermeture précédente</td><td>Fermeture</td><td>Variation (%)</td>
<td>Variation 31 décembre (%)</td></tr>
<tr><td>BRVM – COMPOSITE TOTAL RETURN</td><td>195,00</td><td>1 195,54</td><td>0,28</td><td>1,70</td></tr></table>
"""

COMPOSITE = pd.DataFrame({"Date": pd.to_datetime(["2026-12-11", "2026-12-14", "2026-12-15"]),
                          "Cloture": [483.06, 483.90, 485.24]})


def test_lecture_de_la_page():
    c = RT.lire_page(PAGE)
    assert c["BRVM COMPOSITE"] == 485.24
    assert c["BRVM COMPOSITE TOTAL RETURN"] == 1195.54


def test_releve_date_par_la_cloture_du_composite(tmp_path):
    f = tmp_path / "BRVMC_TR_historique.csv"
    assert RT.releve(PAGE, COMPOSITE, f) == pd.Timestamp("2026-12-15")
    assert RT.releve(PAGE.replace("1 195,54", "1 200,00"), COMPOSITE, f) == pd.Timestamp("2026-12-15")
    df = pd.read_csv(f, sep=";", decimal=",", encoding="utf-8-sig")
    assert list(df.columns) == RT.COLONNES
    assert df["Date"].tolist() == ["2026-12-15"] and df["Cloture"].tolist() == [1200.0]   # remplacée
    RT.enregistrer(pd.Timestamp("2026-12-14"), 1190.0, f)
    df = pd.read_csv(f, sep=";", decimal=",", encoding="utf-8-sig")
    assert df["Date"].tolist() == ["2026-12-14", "2026-12-15"]
    assert df["Variation_Pct"].iloc[-1] == round((1200 / 1190 - 1) * 100, 2)


def test_rien_n_est_ecrit_si_la_seance_est_introuvable(tmp_path):
    f = tmp_path / "BRVMC_TR_historique.csv"
    assert RT.releve(PAGE.replace("485,24", "490,00"), COMPOSITE, f) is None
    assert RT.releve("<html></html>", COMPOSITE, f) is None
    assert not f.exists()
