---
name: signal-classification
description: >
  Charger brvm-quant d'abord, puis walk-forward-validation : cette skill ne
  s'utilise qu'avec sa validation. Classer des signaux d'achat sur des actions
  BRVM par apprentissage (LightGBM, XGBoost) : étiquette calculée sur le
  rendement à partir de J+1 et nette des frais, variables connues à la clôture
  de J, un modèle commun à tous les titres, walk-forward purgé par dates,
  univers choisi sur l'apprentissage seul, seuil réglé hors du test, SHAP,
  puis test en portefeuille contre les mêmes signaux décalés au hasard. À
  UTILISER dès qu'on parle d'apprentissage automatique, de classifieur, de
  probabilité de hausse, de prédire un titre ou de noter des signaux sur la
  BRVM.
---

# Classer des signaux par apprentissage

> **Un classifieur ne se juge qu'en walk-forward purgé, sur une étiquette qui
> commence en J+1, et contre ses propres signaux décalés au hasard.**

⚠️ **Cette skill ne s'utilise qu'avec `walk-forward-validation`.** 47 titres
cotés et 116 809 exemples depuis 2012 paraissent beaucoup ; avec des étiquettes
à 20 séances qui se chevauchent, 1 590 signaux hors échantillon en valent
environ 79 indépendants. Un modèle d'arbres apprend le bruit de si peu de
données en quelques secondes.

---

## 0. Avant de commencer

**Charger `brvm-quant`** (données, Python, contraintes), **`walk-forward-validation`**
(découpage, purge, Sharpe dégonflé) et **`vectorbt`** (règles de test en
portefeuille, `regles_brvm.py`).

| | |
|---|---|
| Python | `.venv/Scripts/python` : lightgbm 4.7, xgboost 3.4, scikit-learn 1.9, optuna 5.0, shap 0.52 |
| Dossier | `.claude/skills/signal-classification/scripts` |
| Calcul | `…` ; les modèles tournent sur 2 cœurs (`n_jobs=2`), le serveur est aussi la production |
| Résultats | fichier CSV dans le dossier temporaire de la session ; jamais la base |

## 1. L'étiquette et les variables

| Élément | Définition | Pourquoi |
|---|---|---|
| décision | à la clôture de J, une séance où le titre s'est échangé | une ligne par séance d'échange : pas de doublons de cours reportés |
| entrée | clôture de la première séance d'échange après J, 5 séances au plus | exécution en J+1 au plus tôt (brvm-quant §3) |
| sortie | clôture h séances plus loin (h = 20 par défaut) | l'horizon de détention |
| cible | 1 si le rendement dépasse `2 × d.FRAIS_ALLER` (2 %) | un gain qui ne paie pas l'aller-retour ne sert à rien |
| exclusion | 60 séances avant et h + 1 après une variation > 40 % (`d.anomalies()`) | erreurs de saisie et divisions de titres |

| Variable | Contenu |
|---|---|
| `r5`, `r20`, `r60` | rendements passés sur 5, 20, 60 séances |
| `vol20` | écart-type des rendements entre séances d'échange, 20 séances |
| `rsi14` | RSI de Wilder (`pandas_ta.rsi`) |
| `ecart_mm50`, `position20` | écart à la moyenne de 50 séances ; place dans le canal de 20 séances |
| `echanges20`, `volume_rel` | part des séances échangées ; volume de 5 séances contre 60 |
| `marche_r20` | rendement de BRVMC sur 20 séances |

Toutes sont connues à la clôture de J. Les arbres n'ont pas besoin de
normalisation : ne pas en ajouter une calculée sur tout l'historique.

## 2. Entraîner et valider

```bash
cd .claude/skills/signal-classification/scripts
.venv/Scripts/python -W ignore \
    entrainer_classifieur.py --shap --sortie /tmp/claude-1000/predictions.csv
```

**Ce que ça fait :** un modèle pour tous les titres ; fenêtres croissantes par
dates (3 ans puis 1 an de test, `decouper()` de walk-forward-validation) avec
purge de h + 1 séances ; dans chaque fenêtre, titres admis selon leur
liquidité **sur l'apprentissage seul** ; seuil de probabilité choisi sur les
20 % finaux de l'apprentissage ; prédictions de test écrites dans le CSV.
Options : `--titres`, `--horizon`, `--modele xgboost`, `--debut`.

**Résultat observé le 2026-09-25 :**

```
47 titres cotés, 116,809 exemples du 2012-03-27 au 2026-08-27 ; étiquette : hausse > 2% à 20 séances, part des 1 : 40%
Hors échantillon : 66,652 exemples, AUC 0.560 (0,5 = hasard) ; AUC > 0,5 dans 12 fenêtres sur 12
Signaux : 1,590 sur 717 séances ; gain net moyen 0.89% par signal, contre -0.68% sans modèle
Étiquettes à 20 séances qui se chevauchent : environ 79 signaux indépendants.
```

La première fenêtre admet 8 titres, la dernière 35. Avec l'univers choisi sur
toute la période (`d.univers("2012-01-01")`, liquidité future comprise), le
même calcul donnait 2,46 % par signal : **l'univers aussi se choisit dans
l'apprentissage**. SHAP place `marche_r20` loin devant : le modèle suit surtout
le marché.

## 3. Tester en portefeuille

```bash
.venv/Scripts/python -W ignore tester_signaux.py --predictions /tmp/claude-1000/predictions.csv
```

**Ce que ça fait :** chaque signal achète en J+1 et garde le titre h séances ;
un sous-compte égal par titre ; frais à 0,5, 1 et 1,5 % ; achat-conservation
des mêmes titres et BRVMC sur les mêmes séances ; puis 20 tirages des mêmes
signaux décalés au hasard dans le temps (même rotation, même exposition).

**Résultat observé le 2026-09-25 :**

```
Classifieur, un sous-compte par titre | 2015-01-14 au 2026-08-27 | 3013 séances
  Stratégie                 0.69%      2.26%   -1.02      7.57%
  Achat-conservation        8.12%     13.28%    0.41     64.73%
  BRVMC (sans frais)        6.71%     10.67%    0.36     61.85%
  Capital investi en moyenne : 9% (le reste en liquidités non rémunérées)
Mêmes signaux décalés au hasard, 20 tirages : rendement annuel médian -0.51 %, de -1.64 à 1.42 % ;
5% font au moins aussi bien que le classifieur (0.69 %)
```

Une AUC de 0,56 et un gain par signal positif ne font pas une stratégie : 9 %
du capital investi, 0,69 % l'an contre 8,12 % pour l'achat-conservation, et
un tirage au hasard sur vingt fait aussi bien. Sur SNTS, SGBC, ORAC et ETIT
seuls : AUC 0,528, et 20 % des tirages font aussi bien. Le Sharpe négatif
vient du capital resté en liquidités (taux sans risque de 3 % retiré) : lire
le rendement et la comparaison au témoin.

## 4. Régler le modèle

| Réglage | Valeur | Pourquoi |
|---|---|---|
| modèle | LightGBM par défaut, XGBoost en contrôle | comparables ; `references/modeles_et_validation.md` |
| complexité | `num_leaves=15`, `min_child_samples=100` (XGBoost : `max_depth=3`, `min_child_weight=20`) | des feuilles de 100 exemples au moins |
| apprentissage | 200 arbres, taux 0,03, sous-échantillons de 80 % | lent et bruité exprès |
| seuil | 0,50 à 0,70, choisi sur la fin de l'apprentissage, 30 signaux au moins | jamais sur le test |
| hyperparamètres | optuna **dans** l'apprentissage, validation croisée purgée avec embargo | chaque essai compte dans le N du Sharpe dégonflé |
| déséquilibre | 40 % de 1 : rien à corriger | SMOTE mélange des exemples de dates différentes : interdit |

## 5. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| `np.roll(prix, -h)` pour l'étiquette (version d'origine) | la fin de la série prend le rendement du début : étiquettes fausses |
| étiquette de la clôture de J à J+h | un rendement qu'on ne peut pas capter : exécution en J+1 au plus tôt |
| validation croisée mélangée (`KFold(shuffle=True)`, `cross_val_score` par défaut) | le modèle voit l'avenir ; AUC gonflée |
| pas de purge avec une étiquette à h séances | h séances de test dans l'apprentissage |
| seuil choisi sur les prédictions de test (version d'origine) | gain par signal réglé sur le test |
| univers choisi sur toute la période | gain par signal de 2,46 % au lieu de 0,89 % |
| cours reportés des jours sans échange gardés comme exemples | le même exemple compté plusieurs fois |
| rendement avant frais | 2 % d'aller-retour : la plupart des signaux perdent |
| un modèle par titre | 2 000 à 3 000 exemples chevauchants : du bruit appris par cœur |
| conclure sur l'AUC seule | AUC 0,56, et un tirage au hasard sur vingt fait aussi bien en portefeuille |
| `CalibratedClassifierCV(cv=5)` sur l'apprentissage | plis non purgés, dont certains apprennent sur l'avenir |

## 6. Fichiers

| Fichier | Rôle |
|---|---|
| `scripts/entrainer_classifieur.py` | panneau de variables, étiquette, walk-forward purgé, seuil, SHAP, CSV des prédictions |
| `scripts/tester_signaux.py` | prédictions en portefeuille vectorbt, références, témoin décalé |
| `references/modeles_et_validation.md` | réglages, validation croisée purgée, optuna, calibration, mesures |
