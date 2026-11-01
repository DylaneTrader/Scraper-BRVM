---
name: feature-engineering
description: >
  Charger brvm-quant d'abord. Construire des variables explicatives pour un
  modèle sur des actions BRVM, à partir des seules données en base : cours,
  volumes, liquidité, indicateurs techniques réglés comme BRVM app,
  BRVMC, bêta, fondamentaux par exercice et dividendes. Chaque variable n'utilise
  que ce qui est connu à la clôture de J ; la cible part de J+1 ; les
  fondamentaux attendent leur date de publication supposée ; les colonnes
  `per` et `rendement_pct` de la base sont écartées. À UTILISER dès qu'il faut
  préparer des variables ou une cible pour un classement, une régression, un
  score de titres, ou vérifier qu'une variable ne triche pas avec l'avenir.
---

# Construire des variables explicatives sur la BRVM

> **Une variable de la date J ne lit rien d'après la clôture de J ; la cible
> commence en J+1 ; un fondamental attend sa publication. Le reste est du
> réglage.**

La skill d'origine empilait des variables de microstructure et de registre
de transactions sur des barres horaires. Ici : 47 titres, des séances sans échange, des
fondamentaux depuis l'exercice 2021, et aucune date de publication en base. Le
risque principal n'est pas de manquer une variable, c'est d'en utiliser une qui
connaît l'avenir.

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, contraintes du marché.
Les variables techniques viennent de la skill **pandas-ta** (réglages et
corrections de l'application), le contrôle des cotations de
**ohlcv-processing**.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Scripts | `.claude/skills/feature-engineering/scripts/` |
| Catalogue, fuites, mesures | `references/variables_et_fuites.md` |
| Suite | `walk-forward-validation`, puis `signal-classification` |

## 1. Construire le panneau

```bash
.venv/Scripts/python -W ignore .claude/skills/feature-engineering/scripts/construire_variables.py --debut 2019-01-01 --csv /tmp/panneau.csv
```

**Ce que ça fait :** pour chaque titre coté sur la période, calcule 26
variables par séance (prix, volatilité, liquidité, technique, marché,
fondamentaux), la cible sur 20 séances, puis la corrélation de rang moyenne de
chaque variable avec la cible, date par date. `--csv` écrit le panneau.

**Résultat attendu (observé le 2026-10-02, données jusqu'au 2026-10-01, 50 secondes) :**

```
Panneau : 48 titres, 2010 séances du 2019-01-02 au 2026-10-01, 88415 lignes, 26 variables
Cible : rendement de J+1 à J+1+20, renseignée sur 91% des lignes
                       vide  corr_rang_moy  dates_positives  dates suspect
per                   0.481        -0.0688            0.375   1084
macd_h_rel            0.003        -0.0640            0.364   1986
rsi_14                0.001        -0.0568            0.389   1986
rendement_div         0.536         0.0500            0.563   1986
mom_indice_20         0.000            NaN              NaN      0
```

Ces corrélations décrivent l'échantillon entier : elles ne prouvent rien.
Le panneau garde tous les titres cotés ; on retient une ligne sur un critère
connu à la date (`part_echange_60 >= 0.6` dans `importance_variables.py`),
jamais sur `d.univers()` calculé sur toute la période.
`mom_indice_20` est commune à tous les titres d'une date : sans rang, elle ne
sert qu'à un modèle de moment de marché.

En Python : `from construire_variables import panneau` (dossier des scripts
dans `sys.path`), puis `panneau(["SNTS", "SGBC"], "2019-01-01", horizon=20)`.

## 2. Les familles de variables

| Famille | Variables | Source | Précaution |
|---|---|---|---|
| prix | `mom_5` à `mom_120`, `mom_252_21`, `perte_252` | `d.cours()`, dernier cours connu | aucune : le cours reporté est connu |
| volatilité | `vol_20`, `vol_60` | `d.rendements()`, écart-type population × √252 | NaN les jours sans échange, jamais 0 |
| liquidité | `part_echange_60`, `seances_sans_echange`, `log_volume_60`, `volume_20_120`, `amihud_60` | `d.echanges()`, `d.volumes()` | le 2025-11-07 n'a aucun volume (ohlcv-processing) |
| technique | `rsi_14`, `adx_14`, `natr_14`, `macd_h_rel`, `ecart_mm50`, `ecart_mm200`, `plates_20` | `indicateurs()` de la skill pandas-ta, séances d'échange puis reportées | amorçage : 250 séances avant de s'y fier |
| marché | `mom_indice_20`, `force_rel_60`, `beta_120` | BRVMC, `d.mesures.beta_glissant` | bêta sur les dates communes, comme l'application |
| fondamentaux | `per`, `croissance_rn` | `d.fondamentaux()`, décalés (section 3) | PER **recalculé** au cours du jour |
| dividendes | `rendement_div` | `d.dividendes_retenus()`, dernier dividende de moins de 400 jours | compté à partir de `connu_le` : le détachement, ou au-delà de 15 % du cours la clôture qui confirme la baisse |

Détail des formules : référence, section 1.

## 3. Quand un fondamental devient-il connu ?

Aucune date de publication en base. Hypothèse prudente retenue, **à confirmer**
avec les dates réelles de publication des états financiers :

| L'exercice N est utilisable à partir de | Si |
|---|---|
| la plus tardive de deux dates : 1er juillet N+1, détachement du dividende N | un dividende N est daté |
| 1er octobre N+1 | aucun dividende N daté |

Mesuré sur 241 détachements : de 4 à 18 mois après la clôture, médiane 7
(juillet N+1). Le délai légal de tenue de l'assemblée annuelle n'a pas été
vérifié : il est **à confirmer**.

| Colonne de la base | Pourquoi l'écarter |
|---|---|
| `data/fondamentaux.per` | calculé au cours du relevé de 2026 : SNTS 2023 vaut 12,63 en base, 5,42 au cours de fin d'exercice |
| `data/dividendes.rendement_pct` | base de calcul inconnue : SNTS 2025 vaut 7,25, contre 6,02 au cours de la veille du détachement |
| montant d'un dividende non `retenu` | incohérent avec les cours, souvent exprimé avant une division du nominal : SITAB 2016-06-07, 8 150 FCFA pour un cours de 8 825 FCFA |
| `date_scraping` | deux relevés (2026-08-14 et 2026-09-24) : les chiffres d'un exercice ancien ont pu être révisés depuis |

Couverture : 47 titres ont des fondamentaux pour 2021 à 2025, 10 pour 2020,
1 à 3 avant. Un PER n'existe donc qu'à partir de juillet 2022.

## 4. La cible

| Choix | Réglage | Pourquoi |
|---|---|---|
| départ | clôture de J+1 | un signal de la clôture de J s'exécute au plus tôt en J+1 (brvm-quant) |
| horizon | 20 séances par défaut (`--horizon`) | assez long pour couvrir des frais aller-retour de 2 % |
| exécutabilité | cible vide si le titre n'est pas échangé en J+1 | l'ordre n'aurait pas été exécuté |
| étiquette de classement | hausse au-delà de `2 × d.FRAIS_ALLER` | seuil sensible aux frais : tester aussi 1 % et 3 % |
| recouvrement | deux cibles voisines partagent 19 séances | embargo de h + 1 séances entre apprentissage et test |

## 5. Juger les variables sur une période non vue

```bash
.venv/Scripts/python -W ignore .claude/skills/feature-engineering/scripts/importance_variables.py --csv /tmp/panneau.csv
```

**Ce que ça fait :** garde les lignes dont `part_echange_60` atteint 0,6,
apprend sur les 70 % premières dates, teste sur les
dernières après un embargo de 21 séances, puis mesure la baisse d'AUC quand on
mélange chaque variable, et liste les paires redondantes.

**Résultat attendu (observé le 2026-10-02, données jusqu'au 2026-10-01) :**

```
Apprentissage : 50706 lignes jusqu'au 2024-04-16 ; test : 26392 lignes à partir du 2024-05-15 (embargo de 21 séances)
AUC apprentissage 0.731, test 0.492 (0,5 = hasard)
Paires redondantes (corrélation de rang > 0,9 en apprentissage) :
  mom_120 ecart_mm200 0.907
```

Lecture : le modèle apprend l'échantillon et ne prédit rien après. Avec une
AUC de test proche de 0,5, le classement des importances ne veut rien dire.
C'est le résultat normal d'un premier essai, pas une panne.

## 6. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| utiliser `per` ou `rendement_pct` de la base | le cours de 2026 dans une variable de 2023 |
| lire `d.dividendes()` sans `retenu`, ou dater un dividende retenu de son détachement | un rendement de 92 % (SITAB 2016) ; au-delà de 15 % du cours, une clôture postérieure dans la variable du jour |
| fondamental de l'exercice N daté du 31 décembre N | six mois d'avance sur le marché |
| cible partant de J | performance impossible à reproduire |
| normaliser avec la moyenne de tout l'échantillon | l'avenir dans chaque variable ; rangs par date ou fenêtres glissantes seulement |
| `fillna(0)` sur les rendements ou les variables vides | un titre peu échangé paraît calme et neutre |
| découpage au hasard, ou sans embargo | cibles partagées entre apprentissage et test |
| choisir l'univers avec `d.univers()` sur toute la période | des titres retenus parce qu'ils sont restés liquides ensuite ; filtrer ligne par ligne sur `part_echange_60` |
| indicateur technique sur moins de 250 séances | RSI et ADX encore dans leur amorçage |
| conclure sur la corrélation de la section 1 | description de l'échantillon, pas preuve |

## 7. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/construire_variables.py` | panneau (date, titre), cible, corrélation de rang, `--csv` |
| `scripts/importance_variables.py` | découpage daté avec embargo, AUC, importance par permutation, redondances |
| `references/variables_et_fuites.md` | formules, fuites vérifiées, taille d'échantillon |
