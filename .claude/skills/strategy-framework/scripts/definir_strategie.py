"""Contrôler la fiche d'une stratégie BRVM avant de la tester, et proposer son entrée dans l'app.

La fiche est un JSON : identité (code, nom, type, classe, méthode, paramètres,
indice de référence), plus hypothèse, univers, règles, exécution, frais,
essais. Le script vérifie les règles de brvm-quant et les données de BRVM app
(titres, indice, liquidité), les noms déjà pris dans data/strategies.json
(page Stratégie), puis imprime la fiche et, pour une ALLOCATION, l'entrée à
proposer pour data/strategies.json. Il n'écrit JAMAIS dans data/.

Usage :
    .venv/Scripts/python -W ignore definir_strategie.py --modele > /tmp/ma_strategie.json
    .venv/Scripts/python -W ignore definir_strategie.py --fiche /tmp/ma_strategie.json
    .venv/Scripts/python -W ignore definir_strategie.py --demo
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))

import donnees as d  # noqa: E402

MODELE = {
    "code": "ACTION-SIGNAL-MM",
    "nom": "Signaux actions par croisement de moyennes",
    "type_strategie": "SIGNAL",
    "classe_actif": "ACTION",
    "methode": "croisement_mm",
    "parametres": {"rapide": 20, "lente": 100},
    "indice_reference": "BRVMC",
    "source": "à écrire : BRVM app, quant/signals.py ou pipeline/",
    "description": "Détenir le titre tant que sa moyenne de 20 séances dépasse celle de 100.",
    "hypothese": "Les tendances des titres liquides durent plus de 100 séances : une hausse "
                 "installée se prolonge assez pour payer 2 % de frais aller-retour.",
    "univers": ["SNTS", "SGBC", "ORAC", "ETIT"],
    "entree": "MM20 > MM100 à la clôture de J",
    "sortie": "MM20 <= MM100 à la clôture de J",
    "execution": "clôture J+1, première séance d'échange",
    "frequence_calcul": "chaque séance",
    "horizon_jours": 100,
    "frais_aller": d.FRAIS_ALLER,
    "essais_prevus": 28,
    "critere_abandon": "ne bat pas l'achat-conservation hors échantillon à 1 % de frais",
}
INTERDITS = re.compile(r"découvert|short|position courte|vente à nu|levier|marge", re.I)


def controler(f: dict) -> list[tuple[str, str]]:
    """Rend des couples (niveau, message) ; niveau ERREUR bloque le test, ATTENTION se dit."""
    pb = []

    def erreur(m):
        pb.append(("ERREUR", m))

    def attention(m):
        pb.append(("ATTENTION", m))

    for cle in ("code", "nom", "type_strategie", "classe_actif", "methode", "hypothese", "entree",
                "sortie", "execution"):
        if not str(f.get(cle, "")).strip():
            erreur(f"champ vide : {cle}")
    if f.get("type_strategie") not in ("SIGNAL", "ALLOCATION"):
        erreur("type_strategie : SIGNAL ou ALLOCATION")
    if f.get("classe_actif") != "ACTION":
        erreur("classe_actif : ACTION (les données de BRVM app ne couvrent que les actions et les indices)")
    attendu = f"{f.get('classe_actif')}-{f.get('type_strategie')}-"
    if not str(f.get("code", "")).startswith(attendu) or not re.fullmatch(r"[A-Z0-9_-]+", str(f.get("code", ""))):
        attention(f"code : convention {attendu}<METHODE> en majuscules")
    if not re.fullmatch(r"[a-z0-9_]+", str(f.get("methode", ""))):
        attention("methode : minuscules et soulignés, comme prophet ou black_litterman")
    if not isinstance(f.get("parametres"), dict):
        erreur("parametres : un objet JSON")
    elif not f["parametres"]:
        attention("parametres vides : les réglages resteront dans le code, la fiche ne suffira pas à refaire le test")
    texte = " ".join(str(f.get(k, "")) for k in ("entree", "sortie", "description", "hypothese"))
    if INTERDITS.search(texte):
        erreur("vente à découvert, levier ou marge : interdits, stratégie acheteuse seulement")
    if not re.search(r"J\s*\+\s*[1-9]", str(f.get("execution", ""))):
        erreur("execution : au plus tôt en J+1 (la clôture de J n'est connue qu'après la séance)")
    if "stop" in texte.lower():
        attention("stop : la variation est limitée à ±7,5 % par séance et l'ordre part en J+1, il glisse")
    frais = f.get("frais_aller")
    if not isinstance(frais, (int, float)) or frais < 0.005:
        erreur("frais_aller : au moins 0,5 % ; d.FRAIS_ALLER vaut 1 %, taux retenu")
    if not f.get("essais_prevus"):
        attention("essais_prevus : nombre de variantes qui seront essayées, pour le Sharpe dégonflé")
    if not f.get("critere_abandon"):
        attention("critere_abandon : dire avant le test ce qui fera abandonner la stratégie")

    existants = set(d.strategies())  # data/strategies.json, lecture seule
    if f.get("nom") in existants or f.get("code") in existants:
        erreur(f"nom déjà pris dans data/strategies.json ({', '.join(sorted(existants))})")
    ref = f.get("indice_reference")
    if ref == "CAPIBRVM":
        erreur("CAPIBRVM est la capitalisation du marché, pas un indice")
    elif ref:
        if d.indices(ref).empty:
            erreur(f"indice_reference inconnu ou sans valeur : {ref}")
    else:
        attention("indice_reference vide : le test compare quand même à BRVMC")
    univers = f.get("univers")
    if f.get("classe_actif") == "ACTION" and univers:
        try:
            titres = d.tickers(None if univers == "univers" else univers)
        except KeyError as e:
            erreur(str(e))
            return pb
        liq = d.liquidite(titres, "2023-01-01")
        for t in liq.index[liq["ecarte"]]:
            attention(f"{t} écarté par d.univers() depuis 2023 : part illiquide {liq.loc[t, 'part_illiquide']:.0%}")
        for t in liq.index[liq["seances"] < 3 * d.SEANCES_PAR_AN]:
            attention(f"{t} : {liq.loc[t, 'seances']} séances depuis 2023 ou sa cotation, moins de 3 ans")
    return pb


def imprimer(f: dict, pb: list) -> None:
    print(f"# {f.get('nom')} ({f.get('code')})\n")
    print("| Champ | Valeur |\n|---|---|")
    for cle, val in f.items():
        val = json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else val
        print(f"| {cle} | {val} |")
    if f.get("type_strategie") == "ALLOCATION" and isinstance((f.get("parametres") or {}).get("poids"), dict):
        print("\n## Entrée à proposer pour data/strategies.json (jamais écrite par une skill)\n")
        entree = {"name": f.get("nom"), "method": f.get("methode"),
                  "weights": {d.tickers(k)[0]: float(v) for k, v in f["parametres"]["poids"].items()},
                  "metrics": {}, "created_at": "(à l'enregistrement, par la page Stratégie)"}
        print("```json\n" + json.dumps({f.get("nom"): entree}, ensure_ascii=False, indent=1) + "\n```")
    else:
        print("\n## Place dans l'app\n")
        print("Stratégie de SIGNAL : l'app n'a pas de catalogue de signaux ; la fiche reste le document de "
              "référence, le code irait dans quant/signals.py ou pipeline/generate_signals.py.")
    print("\n## Contrôles\n")
    for niveau, message in pb or [("OK", "aucun problème relevé")]:
        print(f"- {niveau} : {message}")
    erreurs = sum(n == "ERREUR" for n, _ in pb)
    print(f"\n{'Fiche prête à tester (skill vectorbt).' if not erreurs else f'{erreurs} erreur(s) : corriger avant tout test.'}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--fiche", help="fichier JSON de la stratégie")
    p.add_argument("--modele", action="store_true", help="imprimer une fiche à remplir")
    p.add_argument("--demo", action="store_true")
    a = p.parse_args()
    if a.modele:
        print(json.dumps(MODELE, ensure_ascii=False, indent=1))
        return
    if a.demo:
        fiche = dict(MODELE)
    elif a.fiche:
        with open(a.fiche, encoding="utf-8") as fh:
            fiche = json.load(fh)
    else:
        p.error("--fiche, --modele ou --demo")
    imprimer(fiche, controler(fiche))


if __name__ == "__main__":
    main()
