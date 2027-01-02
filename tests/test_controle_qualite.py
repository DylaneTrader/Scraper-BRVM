"""Contrôle qualité des données : chaque défaut connu est détecté, un fichier propre n'en donne aucun."""

import importlib.util
import sys
from pathlib import Path

import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("controle_qualite", RACINE / "qualite" / "controle_qualite.py")
CQ = importlib.util.module_from_spec(spec)
sys.modules["controle_qualite"] = CQ
spec.loader.exec_module(CQ)

ENTETE = "Date;Ouverture;Plus_Haut;Plus_Bas;Cloture;Volume_Titres\n"


def ecrire(chemin: Path, lignes: list[str]) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(ENTETE + "\n".join(lignes) + "\n", encoding="utf-8")


def test_defauts_detectes(tmp_path):
    jours = pd.bdate_range("2019-03-04", periods=8)   # semaine sans jour férié connu
    ref = [f"{j:%Y-%m-%d};100;100;100;100;0" for j in jours]
    ecrire(tmp_path / "indices" / "BRVMC_historique.csv", ref)
    d = [f"{j:%Y-%m-%d}" for j in jours]
    ecrire(tmp_path / "actions" / "AAAA_ci_historique.csv", [
        f"{d[0]};100;101;99;100;10",
        f"{d[1]};100;101;99;100;10",
        f"{d[1]};100;101;99;100;10",                      # doublon
        f"{d[2]};100;101;99;150;10",                      # saut de +50 % et OHLC incohérent
        f"{d[3]};150;151;149;0;10",                       # clôture nulle
        f"{d[5]};150;151;149;150;-5",                     # volume négatif (d[4] manquante)
        "2026-13-45;1;1;1;1;1",                           # date illisible
    ])
    ecrire(tmp_path / "actions" / "BBBB_ci_historique.csv", ref)
    assert CQ.main(["--marche", "brvm", "--data", str(tmp_path), "--jours", "100000", "--strict"]) == 1
    t = pd.read_csv(tmp_path / "qualite" / "anomalies.csv")
    vus = set(t["controle"])
    assert {"doublon", "saut", "ohlc", "cloture", "volume", "date_invalide", "seance_manquante"} <= vus
    assert not (t["fichier"] == "actions/BBBB_ci_historique.csv").any()
    assert (tmp_path / "qualite" / "rapport.md").read_text(encoding="utf-8").startswith("# Contrôle qualité")
