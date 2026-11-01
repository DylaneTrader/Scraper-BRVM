"""Classer des signaux d'achat BRVM par apprentissage, validé en walk-forward purgé.

Étiquette : acheté à la clôture de la première séance d'échange après J
(J+1 au plus tôt), le titre gagne-t-il plus que les frais aller-retour après
h séances ? Variables : cours connus à la clôture de J. Validation : fenêtres
croissantes par dates, purge de h + 1 séances, seuil de probabilité choisi sur
la fin de l'apprentissage, jamais sur le test. Un modèle pour tous les titres :
48 titres ne suffisent pas à un modèle par titre.

Usage :
    .venv/Scripts/python -W ignore \\
        entrainer_classifieur.py --sortie /tmp/predictions.csv          # tout d.univers()
    ... entrainer_classifieur.py --titres SNTS SGBC ORAC ETIT --shap
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vectorbt" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "walk-forward-validation" / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pandas_ta as ta  # noqa: E402
from regles_brvm import d  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402
from validation_glissante import decouper  # noqa: E402

FRAIS_AR = 2 * d.FRAIS_ALLER  # un achat et une vente
SEUILS = (0.50, 0.55, 0.60, 0.65, 0.70)
VARIABLES = ["r5", "r20", "r60", "vol20", "rsi14", "ecart_mm50", "position20",
             "echanges20", "volume_rel", "marche_r20"]


def panneau_titre(code, debut, h, marche: pd.Series) -> pd.DataFrame:
    o = d.ohlcv(code, debut)  # calendrier BRVM, jours sans échange reportés
    cl, ech = o["cloture"], o["echange"]
    rj = cl.where(ech).dropna().pct_change().reindex(o.index)  # NaN sans échange
    v = pd.DataFrame(index=o.index)
    for k in (5, 20, 60):
        v[f"r{k}"] = cl.pct_change(k)
    v["vol20"] = rj.rolling(20, min_periods=10).std()
    v["rsi14"] = ta.rsi(cl, length=14)
    v["ecart_mm50"] = cl / cl.rolling(50).mean() - 1
    bas, haut = cl.rolling(20).min(), cl.rolling(20).max()
    v["position20"] = (cl - bas) / (haut - bas).replace(0, np.nan)
    v["echanges20"] = ech.astype(float).rolling(20).mean()
    vol = o["volume_fcfa"]
    v["volume_rel"] = np.log1p(vol.rolling(5).mean()) - np.log1p(vol.rolling(60).mean())
    v["marche_r20"] = marche.pct_change(20).reindex(o.index)
    # Étiquette : entrée à la première clôture échangée après J (5 séances au plus), sortie h séances plus loin.
    echangee = cl.where(ech)
    entree = echangee.shift(-1).bfill(limit=5)
    sortie = echangee.shift(-(1 + h)).bfill(limit=5)
    v["rendement"] = sortie / entree - 1
    v["cible"] = (v["rendement"] > FRAIS_AR).astype(float)
    # Écarter les séances proches d'une variation > 40 % (erreur ou division de titre).
    marque = pd.Series(o.index.isin(d.anomalies(code, debut)["date"]), index=o.index).astype(float)
    pollue = (marque.rolling(61, min_periods=1).max() > 0) | (marque[::-1].rolling(h + 2, min_periods=1).max()[::-1] > 0)
    v["titre"] = code
    return v[ech & ~pollue].dropna()  # une ligne par séance d'échange : pas de doublons reportés


def modele(nom: str):
    if nom == "xgboost":
        from xgboost import XGBClassifier
        return XGBClassifier(n_estimators=200, max_depth=3, learning_rate=0.03, subsample=0.8,
                             colsample_bytree=0.8, min_child_weight=20, n_jobs=2, random_state=0)
    from lightgbm import LGBMClassifier
    return LGBMClassifier(n_estimators=200, learning_rate=0.03, num_leaves=15, min_child_samples=100,
                          subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                          n_jobs=2, random_state=0, verbose=-1)


def choisir_seuil(p: pd.DataFrame, jours, h, nom) -> float:
    """Seuil qui maximise le gain net moyen par signal, sur les 20 % finaux de l'apprentissage."""
    coupe = int(len(jours) * 0.8)
    ajust = p[p.index <= jours[coupe - h - 2]]
    valid = p[p.index >= jours[coupe]]
    if len(ajust) < 500 or len(valid) < 100:
        return 0.5
    proba = modele(nom).fit(ajust[VARIABLES], ajust["cible"]).predict_proba(valid[VARIABLES])[:, 1]
    gains = {s: (valid["rendement"][proba >= s] - FRAIS_AR).mean() for s in SEUILS if (proba >= s).sum() >= 30}
    return max(gains, key=gains.get) if gains else 0.5


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--titres", nargs="*", help="défaut : d.univers() depuis --debut")
    p.add_argument("--debut", default="2012-01-01")
    p.add_argument("--horizon", type=int, default=20, help="séances")
    p.add_argument("--apprentissage", type=int, default=3 * d.SEANCES_PAR_AN)
    p.add_argument("--test", type=int, default=d.SEANCES_PAR_AN)
    p.add_argument("--modele", choices=["lightgbm", "xgboost"], default="lightgbm")
    p.add_argument("--shap", action="store_true")
    p.add_argument("--sortie", help="fichier CSV des prédictions hors échantillon")
    a = p.parse_args()
    h = a.horizon

    titres = d.tickers(a.titres)  # défaut : tous ; l'univers se choisit fenêtre par fenêtre
    marche = d.indices("BRVMC", a.debut)["BRVMC"]
    panneau = pd.concat([panneau_titre(t, a.debut, h, marche) for t in titres]).sort_index()
    titres = sorted(panneau["titre"].unique())
    jours = d.seances(a.debut)
    print(f"{len(titres)} titres cotés, {len(panneau):,} exemples du {panneau.index.min().date()} au "
          f"{panneau.index.max().date()} ; étiquette : hausse > {FRAIS_AR:.0%} à {h} séances, "
          f"part des 1 : {panneau['cible'].mean():.0%}")

    lignes, sorties, dernier = [], [], None
    for i_app, i_test in decouper(len(jours), a.apprentissage, a.test, croissante=True, purge=h + 1):
        # Titres admis : liquides sur l'apprentissage seul (la liquidité future serait une fuite).
        liq = d.liquidite(titres, jours[i_app[0]], jours[i_app[-1]])
        admis = panneau["titre"].isin(liq.index[~liq["ecarte"]])
        app = panneau[admis & (panneau.index <= jours[i_app[-1]])]
        test = panneau[admis & (panneau.index >= jours[i_test[0]]) & (panneau.index <= jours[i_test[-1]])]
        if len(test) < 100 or test["cible"].nunique() < 2:
            continue
        seuil = choisir_seuil(app, jours[i_app], h, a.modele)
        dernier = modele(a.modele).fit(app[VARIABLES], app["cible"])
        proba = dernier.predict_proba(test[VARIABLES])[:, 1]
        sig = proba >= seuil
        lignes.append({
            "test_du": jours[i_test[0]].date(), "titres": test["titre"].nunique(), "exemples": len(test),
            "part_1": round(test["cible"].mean(), 2), "auc": round(roc_auc_score(test["cible"], proba), 3),
            "seuil": seuil, "signaux": int(sig.sum()),
            "precision": round(test["cible"][sig].mean(), 2) if sig.any() else None,
            "net_signaux_pct": round((test["rendement"][sig] - FRAIS_AR).mean() * 100, 2) if sig.any() else None,
            "net_tous_pct": round((test["rendement"] - FRAIS_AR).mean() * 100, 2),
        })
        sorties.append(test[["titre", "cible", "rendement"]].assign(proba=proba, seuil=seuil, horizon=h))

    if not lignes:
        print("Aucune fenêtre de test : historique trop court pour ce découpage.")
        return
    tab = pd.DataFrame(lignes)
    print(tab.to_string(index=False))
    tout = pd.concat(sorties)
    sig = tout["proba"] >= tout["seuil"]
    print(f"\nHors échantillon : {len(tout):,} exemples, AUC {roc_auc_score(tout['cible'], tout['proba']):.3f} "
          f"(0,5 = hasard) ; AUC > 0,5 dans {int((tab['auc'] > 0.5).sum())} fenêtres sur {len(tab)}")
    print(f"Signaux : {int(sig.sum()):,} sur {tout.index[sig].nunique()} séances ; gain net moyen "
          f"{(tout['rendement'][sig] - FRAIS_AR).mean():.2%} par signal, contre "
          f"{(tout['rendement'] - FRAIS_AR).mean():.2%} sans modèle")
    print(f"Étiquettes à {h} séances qui se chevauchent : environ {int(sig.sum()) // h:,} signaux indépendants.")
    if a.shap and dernier is not None:
        import shap
        x = test[VARIABLES].iloc[:2000]
        valeurs = np.abs(shap.TreeExplainer(dernier).shap_values(x)).mean(axis=0)
        print("\nSHAP, dernière fenêtre (|valeur| moyenne) :")
        print(pd.Series(valeurs, index=VARIABLES).sort_values(ascending=False).round(4).to_string())
    if a.sortie:
        tout.rename_axis("date").to_csv(a.sortie)
        print(f"\nPrédictions hors échantillon écrites dans {a.sortie}")


if __name__ == "__main__":
    main()
