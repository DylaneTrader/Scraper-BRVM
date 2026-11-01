# Modèles et validation : réglages vérifiés

Code exécuté le 2026-09-25 dans le `.venv` de BRVM app (lightgbm 4.7, xgboost 3.4,
scikit-learn 1.9.1, optuna 5.0, shap 0.52), sur le panneau de
`entrainer_classifieur.py`.

## 1. LightGBM et XGBoost

| Paramètre LightGBM | Valeur | Équivalent XGBoost | Valeur |
|---|---|---|---|
| `num_leaves` | 15 (4 à 31 en recherche) | `max_depth` | 3 |
| `min_child_samples` | 100 (50 à 400) | `min_child_weight` | 20 |
| `n_estimators` | 200 | `n_estimators` | 200 |
| `learning_rate` | 0,03 | `learning_rate` | 0,03 |
| `subsample`, `subsample_freq` | 0,8 et 1 | `subsample` | 0,8 |
| `colsample_bytree` | 0,8 | `colsample_bytree` | 0,8 |
| `reg_lambda` | 1,0 | `reg_lambda` | 1,0 (défaut) |
| `n_jobs` | 2 | `n_jobs` | 2 |
| `verbose` | -1 | | |

`use_label_encoder` n'existe plus dans xgboost 3 : ne pas le passer. Sur
SNTS et SGBC à 10 séances, XGBoost donne une AUC de 0,546 et 100 signaux,
soit une dizaine d'indépendants : rien à conclure.

## 2. Validation croisée purgée, pour régler dans l'apprentissage

Le walk-forward juge le modèle ; pour choisir ses hyperparamètres, il faut une
validation **à l'intérieur** de chaque apprentissage. Blocs de dates
contigus, purge avant chaque bloc de test, embargo après (l'apprentissage peut
ici venir après le test) :

```python
def plis_purges(dates: pd.Series, k=5, purge=21, embargo=21):
    """Blocs de dates : purge avant chaque bloc de test, embargo après. dates = pd.Series(app.index)."""
    jours = np.array(sorted(dates.unique()))
    for bloc in np.array_split(np.arange(len(jours)), k):
        debut, fin = jours[bloc[0]], jours[bloc[-1]]
        avant = jours[max(bloc[0] - purge, 0)]
        apres = jours[min(bloc[-1] + embargo, len(jours) - 1)]
        yield (np.where((dates < avant) | (dates > apres))[0],
               np.where((dates >= debut) & (dates <= fin))[0])
```

Purge et embargo valent au moins h + 1 séances. Plusieurs titres partagent une
date : on découpe les **dates**, jamais les lignes.

## 3. Optuna

```python
def objectif(essai):
    m = LGBMClassifier(n_estimators=essai.suggest_int("n_estimators", 100, 400),
                       num_leaves=essai.suggest_int("num_leaves", 4, 31),
                       min_child_samples=essai.suggest_int("min_child_samples", 50, 400),
                       learning_rate=essai.suggest_float("learning_rate", 0.01, 0.1, log=True),
                       subsample=0.8, subsample_freq=1, colsample_bytree=0.8,
                       n_jobs=2, verbose=-1, random_state=0)
    return np.mean([roc_auc_score(app["cible"].iloc[t],
                    m.fit(app[VARIABLES].iloc[a], app["cible"].iloc[a]).predict_proba(app[VARIABLES].iloc[t])[:, 1])
                    for a, t in plis_purges(pd.Series(app.index), 5, h + 1, h + 1)])

etude = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=0))
etude.optimize(objectif, n_trials=10)
```

Observé sur six titres, apprentissage 2012-2019 : meilleure AUC purgée 0,556
en 10 essais, 14 secondes. Chaque essai d'optuna est un essai au sens du
Sharpe dégonflé : 50 essais d'optuna sur 3 horizons font N = 150.

## 4. Calibration

Les probabilités d'un modèle d'arbres ne sont pas des fréquences. Pour les
calibrer sans fuite, on ajuste le modèle sur le début de l'apprentissage et le
calibrateur sur sa fin (après purge) :

```python
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
cal = CalibratedClassifierCV(FrozenEstimator(modele), method="isotonic").fit(X_fin, y_fin)
```

`cv="prefit"` est retiré des versions récentes de scikit-learn ; `cv=5` fait
des plis non purgés. Un seuil fixé sur des rangs (les 10 % les plus probables)
dispense souvent de calibrer.

## 5. Mesures

| Mesure | Lecture BRVM |
|---|---|
| AUC | 0,5 = hasard ; 0,53 à 0,56 observé sur l'univers ; comparer fenêtre par fenêtre |
| précision au seuil | à comparer à la part de 1 de la même fenêtre (22 % à 57 % selon l'année) |
| gain net par signal | `rendement − 2 × FRAIS_ALLER`, contre le même calcul sur tous les exemples |
| signaux indépendants | environ signaux / h : c'est lui qui borne la confiance |
| portefeuille | `tester_signaux.py` : rendement annuel contre achat-conservation, BRVMC et témoin décalé |
| Sharpe | peu parlant si le capital investi est faible ; `rb.mesures()` pour le citer |

## 6. SHAP

`shap.TreeExplainer(modele).shap_values(X)` rend un tableau (exemples ×
variables) pour LightGBM comme pour XGBoost binaires. La moyenne des valeurs
absolues classe les variables. Une importance qui change de tête d'une fenêtre
à l'autre signale un modèle qui suit le régime de marché plus qu'un signal
propre au titre.

## 7. Ce que la version crypto avait de faux

| Version d'origine | Correction |
|---|---|
| fenêtres de 720 barres horaires, pas de 24 | fenêtres en séances : 3 ans puis 1 an |
| étiquette `np.roll(prix, -h) / prix − 1` depuis la clôture de J | entrée à la première séance d'échange après J, fin de série laissée vide |
| seuil de probabilité optimisé sur toutes les prédictions hors échantillon | seuil choisi sur la fin de l'apprentissage |
| Sharpe annualisé par `sqrt(252 × 24 / h)` | `rb.mesures()`, 252 séances |
| variables on-chain, carnet d'ordres | absentes à la BRVM (brvm-quant §4) |
| « 2 à 3 signaux par jour », « 100 opérations au moins » | la BRVM en donne quelques centaines en dix ans, sur tout l'univers |
| frais de 0,5 % aller-retour | 2 % aller-retour à `d.FRAIS_ALLER`, seuil à tester aussi à 1 et 3 % |
| entraînement final sur tout l'historique pour SHAP | SHAP sur le modèle de la dernière fenêtre |
