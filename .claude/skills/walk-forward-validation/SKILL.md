---
name: walk-forward-validation
description: >
  Charger brvm-quant d'abord. Valider hors échantillon une stratégie ou un
  modèle sur la BRVM : fenêtres glissantes ou croissantes comptées en séances
  (252 par an), nombre de fenêtres que permet l'historique de chaque titre,
  purge et embargo, Sharpe dégonflé, probabilité de sur-apprentissage (PBO),
  durées minimales d'historique. À UTILISER dès qu'un test de stratégie ou un
  modèle d'apprentissage doit être jugé sur des séances qu'il n'a pas vues,
  dès qu'on a essayé plusieurs paramètres ou plusieurs idées, et avant de dire
  qu'un Sharpe n'est pas dû au hasard.
---

# Valider une stratégie hors échantillon

> **Un résultat ne compte que sur des séances que le réglage n'a pas vues, et
> le meilleur Sharpe de N essais se dégonfle avant d'être cité.**

La BRVM donne peu de données : 4 780 séances de BRVMC depuis 2008, moins pour
la plupart des titres, et 20 à 40 opérations par titre pour une stratégie de
tendance. Chaque fenêtre de test compte, et chaque essai en trop se paie.

---

## 0. Avant de commencer

**Charger `brvm-quant`** (données, Python, contraintes du marché), puis
`vectorbt` : les scripts d'ici importent ses règles de test
(`regles_brvm.py` : acheteur seulement, exécution en J+1, pas d'ordre sans
échange, frais, 252 séances, comparaison à l'achat-conservation et à BRVMC).

| | |
|---|---|
| Python | `.venv/Scripts/python` |
| Dossier | `.claude/skills/walk-forward-validation/scripts` |
| Calcul lourd | `.venv/Scripts/python …` |

## 1. Combien de fenêtres l'historique permet

```bash
cd .claude/skills/walk-forward-validation/scripts
.venv/Scripts/python -W ignore validation_glissante.py --compter --debut 2008-01-01
```

**Ce que ça fait :** pour chaque titre, compte les séances depuis sa première
cotation et le nombre de fenêtres de quatre découpages.
Nombre de fenêtres = partie entière de (séances − apprentissage − test) / pas, plus 1.

**Résultat observé le 2026-09-25** (extrait, pas = test) :

| Titre | Première cotation | Séances | 3 ans / 1 an | 3 ans / 6 mois | 2 ans / 6 mois | 5 ans / 1 an |
|---|---|---|---|---|---|---|
| BRVMC, et 27 titres dont SNTS et SGBC | 2008 | 4 672 à 4 781 | 15 | 31 | 33 | 13 |
| ETIT (écarté par `univers()`) | 2014-07-11 | 3 163 | 9 | 19 | 21 | 7 |
| SAFC | 2018-07-19 | 2 124 | 5 | 10 | 12 | 3 |
| ORAC | 2022-12-30 | 973 | 0 | 1 | 3 | 0 |
| LNBB, BICB, SEMC | 2024-12 à 2025-11 | 231 à 464 | 0 | 0 | 0 | 0 |

Sur 47 titres avec historique (SVOC n'en a aucun) : médiane de 15 fenêtres
« 3 ans / 1 an », 35 titres en permettent au moins 8, 4 aucune.

| Choix | Valeur de départ | Pourquoi |
|---|---|---|
| apprentissage | 3 ans (756 séances) | assez d'opérations pour régler ; 2 ans pour un titre récent |
| test | 1 an (252) ; 6 mois (126) si l'historique est court | une fenêtre plus courte ne compte presque aucune opération |
| pas | égal au test | fenêtres de test disjointes, mises bout à bout |
| glissante ou croissante | croissante dès que l'historique est court | chaque séance compte |
| purge | h + 1 séances pour une étiquette à h séances | voir §3 |
| dernière fenêtre | incomplète, non testée | le script s'arrête à la dernière fenêtre pleine : dire sa date de fin |

> Un Sharpe mesuré sur 252 séances a un écart-type d'environ 1
> (racine de (1 + SR²/2) / 1 an). Une fenêtre seule ne dit rien ; la suite
> des fenêtres et le résultat mis bout à bout, oui.

## 2. Walk-forward d'une stratégie

```bash
.venv/Scripts/python -W ignore \
    validation_glissante.py --titre SNTS --apprentissage 756 --test 252
```

**Ce que ça fait :** dans chaque fenêtre d'apprentissage, choisit le meilleur
des 28 croisements de moyennes (Sharpe, frais compris) ; l'applique à la
fenêtre de test suivante ; met les périodes de test bout à bout et les
compare à l'achat-conservation et à BRVMC.

**Résultat observé le 2026-09-25 :**

```
SNTS : 4277 séances du 2010-01-04 au 2026-09-25 ; apprentissage 756, test 252 séances, glissante : 13 fenêtres
Sharpe moyen : apprentissage 0.23, test -0.19 ; 6 couples différents retenus en 13 fenêtres
Walk-forward MM sur SNTS, périodes de test bout à bout | 2013-01-31 au 2025-10-17 | 3276 séances
  Stratégie                 1.97%     16.37%    0.02     48.30%
  Achat-conservation        3.81%     21.27%    0.14     63.51%
  BRVMC (sans frais)        5.27%     10.98%    0.24     61.85%
  ⚠️ 22 opérations : moins de 30, ce test ne prouve rien.
```

Six couples différents en treize fenêtres : le réglage ne tient pas d'une
année sur l'autre. ORAC, en « 2 ans / 6 mois », ne donne que 3 fenêtres et
8 opérations : aucune conclusion possible.

## 3. Purge et embargo

Une étiquette « rendement de J+1 à J+1+h » lit h + 1 séances après J. Un
exemple d'apprentissage placé juste avant le test lit donc des cours du test.

```
apprentissage ........................|purge (h+1)|  test ..........
validation croisée : test ....|embargo|  apprentissage ...
```

| Mécanisme | Où | Taille |
|---|---|---|
| purge | fin de l'apprentissage, avant le test | h + 1 séances |
| embargo | début de l'apprentissage qui **suit** un test (validation croisée seulement) | quelques séances, au moins h |

En walk-forward pur, l'apprentissage précède toujours le test : seule la purge
sert. L'embargo n'a de sens qu'en validation croisée (`signal-classification`).
Une stratégie à indicateurs sans étiquette n'a besoin ni de l'un ni de
l'autre : ses indicateurs ne lisent que le passé.

## 4. Le sur-apprentissage en chiffres

```bash
.venv/Scripts/python -W ignore detecteur_surapprentissage.py --controle
.venv/Scripts/python -W ignore \
    detecteur_surapprentissage.py --titre SNTS
```

**Ce que ça fait :** `--controle` passe 28 stratégies de bruit pur pour
vérifier les formules ; `--titre` passe les 28 croisements de moyennes du
titre, frais compris.

**Résultat observé le 2026-09-25 (SNTS, 2010-10-19 au 2026-09-25) :**

```
Retenue : MM100/MM200, Sharpe 0.63 annualisé (asymétrie 0.53, aplatissement 22.1)
Seuil du hasard SR0 : 0.73 annualisé ; Sharpe dégonflé : 0.348 (recevable au-dessus de 0,95)
PBO (16 blocs, 12870 découpages) : 0.05
MinBTL : avec 28 essais, un Sharpe annuel de 0,5 sort du hasard seul en moins de 16.7 ans d'historique
```

| Mesure | Question | Lecture |
|---|---|---|
| Sharpe dégonflé (DSR) | le meilleur de N essais bat-il le meilleur que le hasard donnerait ? | recevable au-dessus de 0,95 |
| PBO | choisir sur le passé donne-t-il mieux que la médiane ensuite ? | au-dessus de 0,5 : non |
| MinTRL | combien de séances pour que ce Sharpe soit sûrement positif ? | à comparer à l'historique |
| MinBTL | en deçà de combien d'années N essais donnent ce Sharpe par hasard ? | 28 essais, Sharpe 0,5 : 16,7 ans, presque tout BRVMC |

Contrôles faits sur 20 tirages de bruit : PBO moyen 0,54, mais de 0,24 à 0,91
d'un tirage à l'autre ; aucun DSR au-dessus de 0,95. Une vraie stratégie
(Sharpe 1,5) cachée parmi 27 bruits : PBO de 0 à 0,06, DSR de 0,90 à 1,00.

> Un PBO isolé proche de 0,5 ne dit rien. Un PBO bas sur une grille de
> moyennes ne prouve pas un avantage : les variantes lentes battent
> régulièrement les rapides parce qu'elles paient moins de frais. **Lire PBO
> et DSR ensemble** ; SNTS : PBO 0,05, mais DSR 0,35.

## 5. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| fenêtres en jours calendaires ou « 90 jours » d'une skill crypto | fenêtres de 64 séances : aucune opération dedans |
| déclarer 28 essais quand on a aussi essayé RSI, cassures, trois titres | DSR trop favorable : N compte **tous** les essais, abandonnés compris |
| citer le Sharpe de la fenêtre d'apprentissage | chiffre réglé sur les données qui le mesurent |
| régler les paramètres sur la période de test | le test devient un apprentissage |
| normaliser les variables sur tout l'historique avant de découper | la moyenne du test fuit dans l'apprentissage |
| oublier la purge avec une étiquette à h séances | h séances de futur dans l'apprentissage |
| conclure sur 3 fenêtres (ORAC) | trois tirages d'une variable d'écart-type 1 |
| comparer les périodes de test à l'achat-conservation d'une autre période | comparaison sans objet : `bilan()` prend les mêmes séances |

## 6. Fichiers

| Fichier | Rôle |
|---|---|
| `scripts/validation_glissante.py` | `decouper()`, `nombre_fenetres()`, `--compter`, walk-forward d'un croisement de moyennes |
| `scripts/detecteur_surapprentissage.py` | PSR, DSR, PBO (CSCV), MinTRL, MinBTL ; `--controle` sur bruit |
| `references/methodologie.md` | formules, sources, et ce que la version crypto avait de faux |
