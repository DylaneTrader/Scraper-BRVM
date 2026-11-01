---
name: portfolio-analytics
description: >
  Charger brvm-quant d'abord. Mesurer la performance et le risque d'un
  portefeuille simulé de BRVM app (page Simulation Portefeuille), d'un
  panier d'actions BRVM donné par ses poids ou d'une stratégie testée :
  performance annualisée, volatilité, Sharpe, Sortino, VaR historique, perte
  maximale, Calmar, bêta, écart de suivi face à BRVMC ou un autre indice,
  rendements mensuels, rapport quantstats de comparaison. À UTILISER dès
  qu'on demande comment a fait un portefeuille ou une stratégie, s'il a battu
  sa référence, un Sharpe, une volatilité ou une perte maximale sur une
  période, ou un rapport de performance.
---

# Mesurer la performance d'un portefeuille ou d'une stratégie

> **Un chiffre cité vient de `d.mesures`, aux conventions de BRVM app :
> écart-type sur n-1, 252 séances par an.**

Le Sharpe à taux nul de `d.mesures` est celui qu'affiche la page Simulation
Portefeuille ; les skills citent en plus le Sharpe au taux sans risque de 3 %
(`d.TAUX_SANS_RISQUE`, celui de `quant/portfolio.py`), en disant lequel.

---

## 0. Avant de commencer

Charger **brvm-quant** : données, Python, contraintes de la BRVM
(`donnees.py --verifier` pour l'état des données). Cette skill n'y ajoute que
ce qui touche à la mesure.

| | |
|---|---|
| Scripts | `.claude/skills/portfolio-analytics/scripts/` |
| Portefeuilles simulés | `data/portefeuilles.json` par `d.portefeuilles()`, valeur quotidienne par `d.valeur_portefeuille()` |
| Stratégies enregistrées | `data/strategies.json` par `d.strategies()` (poids) |
| Référence | BRVMC par défaut, comme la page Simulation ; `--reference` pour un autre indice |

## 1. Un portefeuille simulé de l'app

La page Simulation enregistre le montant initial, les frais de courtage, les
achats (`lignes`) et les ventes. `d.valeur_portefeuille(nom)` reconstitue la
valeur de chaque séance : liquidités, plus les titres détenus ce jour-là au
dernier cours connu, frais compris. Une opération datée d'un jour sans séance
compte à la séance suivante.

### Étape 1 : tous les portefeuilles

```bash
.venv/Scripts/python -W ignore .claude/skills/portfolio-analytics/scripts/analyse_simulation.py --tous
```

**Résultat observé (données au 2026-07-14) :**

```
             debut  rendements  perf_%  perf_an_%  vol_%  sharpe  sortino  var95_%  perte_max_%
Dynamite  2026-01-06         135   15,80      32,76  17,48    1,48     1,91    -1,45        10,58
```

### Étape 2 : un portefeuille et sa référence

```bash
.venv/Scripts/python -W ignore .claude/skills/portfolio-analytics/scripts/analyse_simulation.py Dynamite
```

**Ce que ça fait :** mesures du portefeuille, comparaison à BRVMC (bêta,
corrélation, écart de suivi, ratio d'information), rendements mensuels.

```
  Sharpe (taux sans risque 3%)                               1,48
  Sharpe à taux nul (page Simulation)                        1,65
  Perte maximale depuis un sommet                        -10,58 %
Référence BRVMC : 136 séances
  Performance portefeuille / référence                    15,80 % / 40,14 %
  Bêta sur la période                                       0,485
```

Moins de 30 rendements : le script le signale, aucune mesure n'est citable.

## 2. Un panier d'actions ou une stratégie

### Étape 1 : un panier donné par ses poids

```bash
.venv/Scripts/python -W ignore .claude/skills/portfolio-analytics/scripts/analyse_portefeuille.py --poids SNTS=0.4,SGBC=0.3,ORAC=0.2,ETIT=0.1 --debut 2023-01-01
```

**Ce que ça fait :** achète le panier à la clôture de la première séance où
tous les titres cotent, frais d'entrée de 1 % (`d.FRAIS_ALLER`), le conserve,
et le compare à BRVMC.

**Résultat observé (du 2023-01-02 au 2026-07-14) :**

```
                                                          portefeuille         BRVMC (référence)
Performance                                                   146,98 %                  132,36 %
Volatilité annualisée                                          13,08 %                    8,56 %
Sharpe                                                            1,73                      2,40
VaR historique 95 % (une séance)                               -1,28 %                   -0,74 %
Bêta contre la référence                                         1,083
```

Les poids d'une stratégie de la page Stratégie se lisent dans
`d.strategies()[nom]["weights"]`. Rendements bruts par défaut ; `--ajuste`
compte les dividendes, valable sur un mois ou plus seulement (brvm-quant, §3).

### Étape 2 : une ou plusieurs stratégies

```bash
.venv/Scripts/python -W ignore .claude/skills/portfolio-analytics/scripts/analyse_portefeuille.py --courbe strategie_a.csv --courbe strategie_b.csv
```

**Ce que ça fait :** une colonne par courbe (CSV `date,valeur`), plus la
référence. Depuis vectorbt : `pf.value().rename("valeur").to_csv("strategie_a.csv", index_label="date")`.

Le nombre d'opérations vient de vectorbt (`pf.trades.count()`) et se cite
avec le résultat : **sous 30 opérations, ce n'est pas une preuve.**

## 3. quantstats, pour comparer

```bash
.venv/Scripts/python -W ignore .claude/skills/portfolio-analytics/scripts/analyse_portefeuille.py --poids SNTS=1 --quantstats --rapport-html snts.html
```

**Ce que ça fait :** ajoute la volatilité et le Sharpe de quantstats au
tableau, et écrit son rapport HTML (graphiques, pires baisses, rendements
mensuels). quantstats prend aussi l'écart-type sur n-1 ; **sa VaR est
gaussienne** et s'écarte de la VaR historique sur une série courte. Le
rapport sert à regarder, pas à citer.

## 4. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit | Que faire |
|---|---|---|
| mesurer un portefeuille simulé sur ses seules lignes détenues | la vente réalisée et les liquidités oubliées | `d.valeur_portefeuille()`, qui rejoue achats et ventes |
| citer un Sharpe sans dire le taux | deux chiffres pour le même portefeuille (1,48 et 1,65 pour Dynamite) | dire « taux 3 % » ou « taux nul, comme la page Simulation » |
| mesurer sur moins de 30 rendements | chiffres sans valeur | le dire, ne rien citer |
| citer la VaR de quantstats | une VaR gaussienne présentée comme historique | `d.mesures.var_historique` |
| une performance « dividendes compris » sans `--ajuste` | depuis 2023, 2 (ETIT) à 11 (SNTS) points par an manquent | dire brut ou ajusté |
| comparer un portefeuille à BRVMC sans le bêta | une sous-performance lue comme un échec de sélection | bêta et écart de suivi, fournis par le script |

## 5. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/analyse_simulation.py` | un portefeuille simulé ou tous, contre un indice |
| `scripts/analyse_portefeuille.py` | panier par poids, ou courbes de stratégie, contre BRVMC ; quantstats en option |
| `references/mesures.md` | formules de `d.mesures` et de quantstats |

Skills voisines : `risk-management` (limites, VaR d'un portefeuille détenu),
`vectorbt` (produire la courbe d'une stratégie), `trading-visualization`
(graphiques).
