---
name: strategy-framework
description: >
  Charger brvm-quant d'abord. Écrire une stratégie de gestion sur des actions
  BRVM avant de la tester : fiche (type SIGNAL ou ALLOCATION, méthode,
  paramètres, indice de référence), hypothèse, univers, règles d'entrée et de
  sortie acheteuses, exécution en J+1, frais, nombre d'essais prévu et
  critère d'abandon, contrôlés contre les données de BRVM app et les
  stratégies existantes (Prophet, Black-Litterman, page Stratégie) ; puis
  verdict sur les résultats du test (à écarter, non prouvée, à présenter).
  À UTILISER dès qu'on imagine, décrit, compare ou documente une stratégie de
  trading ou d'allocation, avant vectorbt, et pour juger un résultat de test.
  N'écrit jamais dans data/.
---

# Écrire une stratégie avant de la tester

> **Une stratégie s'écrit avant son test, avec son hypothèse, son nombre
> d'essais et ce qui la fera abandonner.**

Écrite après coup, une stratégie se règle sur le résultat qu'on a vu. Écrite
avant, elle se teste une fois, se compare aux stratégies que l'app porte
déjà, et se présente à l'utilisateur dans la forme qu'elle aurait dans l'app.

---

## 0. Avant de commencer

**Charger `brvm-quant`** : les données, le Python, les contraintes du marché.
Cette skill ne les répète pas.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Dossier | `.claude/skills/strategy-framework/scripts` |
| Données | lues par `donnees.py` : titres, indices, liquidité, stratégies enregistrées |
| Écrit | rien dans `data/` ; une fiche JSON et des bilans dans un dossier de travail |

> Une skill n'enregistre jamais une stratégie. Elle propose l'entrée ;
> l'utilisateur décide, puis l'enregistre par la page Stratégie ou le code.

## 1. Les stratégies que l'app porte déjà

| Stratégie | Type | Où | Ce qu'elle produit |
|---|---|---|---|
| Prophet | SIGNAL | `quant/signals.py`, `pipeline/generate_signals.py` | un avis par titre (ACHAT FORT à VENTE) sur 30 jours, `data/signals/` |
| Black-Litterman | ALLOCATION | `quant/portfolio.py` (vues Prophet, covariance Ledoit-Wolf de `quant/covariance.py`), backtest `quant/backtest.py` | des poids plafonnés à 25 %, `data/algo/` |
| 1/N, inverse de la volatilité, Markowitz (Max Sharpe, variance minimale), parité des risques, momentum 12-1, poids manuels | ALLOCATION | `strategies/allocation/` (page Stratégie) | des poids à chaque rééquilibrage, décidés avec les seules données connues |
| croisement de moyennes, RSI retour à la moyenne, filtre de tendance du marché | SIGNAL | `strategies/signaux/` (page Stratégie) | des ordres datés (code entier) traduits par un barème |
| stratégies enregistrées par les membres | les deux | `data/strategies.json` | recette, poids (`name`, `method`, `weights`) |

Un `SIGNAL` produit un avis par titre ; une `ALLOCATION` produit des poids
positifs de somme 1. Une nouvelle stratégie se compare à ces références.
Détail et exemples : `references/gabarit_strategie.md`.

## 2. Écrire la fiche

### Étape 1 : partir du modèle

```bash
.venv/Scripts/python -W ignore .claude/skills/strategy-framework/scripts/definir_strategie.py --modele > ma_strategie.json
```

**Ce que ça fait :** imprime une fiche JSON remplie pour un croisement de
moyennes, à modifier champ par champ.

### Étape 2 : contrôler la fiche

```bash
.venv/Scripts/python -W ignore .claude/skills/strategy-framework/scripts/definir_strategie.py --fiche ma_strategie.json
```

**Ce que ça fait :** vérifie les champs (type, classe `ACTION`, code et nom
libres dans `data/strategies.json`), les règles de brvm-quant (acheteur
seulement, J+1, frais d'au moins 0,5 %), l'indice (existe, n'est pas
`CAPIBRVM`) et les titres (connus, liquides depuis 2023) ; imprime la fiche
en tableau et, pour une ALLOCATION qui donne `parametres.poids`, l'entrée à
proposer pour `data/strategies.json`.

**Résultat observé (`--demo`, données au 2026-07-14) :**

```
## Contrôles
- ATTENTION : ETIT.tg écarté par d.univers() depuis 2023 : part illiquide 70%
Fiche prête à tester (skill vectorbt).
```

Une fiche volontairement fausse (vente à découvert, exécution à la clôture de
J, frais de 0,1 %, nom déjà pris, `CAPIBRVM`, titre inconnu) sort en erreur.

| Champ | Ce qu'on y écrit | Ce qu'on n'y écrit pas |
|---|---|---|
| `hypothese` | pourquoi le gain existe et pourquoi il dure | « le titre va monter » |
| `entree`, `sortie` | une condition à la clôture de J, calculable | « quand le marché est favorable » |
| `execution` | `clôture J+1` ou `ouverture J+1` | la clôture du signal |
| `essais_prevus` | toutes les variantes qu'on essaiera | le seul réglage retenu |
| `critere_abandon` | un seuil écrit avant le test | un seuil ajusté après |

## 3. Tester, puis juger

Le test se fait avec la skill `vectorbt` (règles `regles_brvm.py`), la
validation avec `walk-forward-validation`. Le jugement lit leurs bilans :

```bash
.venv/Scripts/python -W ignore .claude/skills/vectorbt/scripts/exemple_test.py --titre SNTS --json bilans.json
.venv/Scripts/python -W ignore .claude/skills/strategy-framework/scripts/evaluer_strategie.py --bilans bilans.json
```

**Ce que ça fait :** pour chaque bilan, rend un verdict et ses motifs.

| Verdict | Condition |
|---|---|
| À ÉCARTER | rendement annuel négatif à 1 % de frais, ou moins bien que l'achat-conservation en rendement **et** en Sharpe |
| NON PROUVÉE | moins de 30 opérations, pas de résultat hors échantillon, ou Sharpe dégonflé absent ou sous 0,95 |
| À PRÉSENTER À L'UTILISATEUR | aucun des deux cas précédents |

Ces seuils sont des points de départ à discuter, pas des règles de gestion. Un
bilan porte `hors_echantillon`, `essais` et `dsr` quand on les ajoute après
walk-forward-validation.

**Résultat observé (`--demo`, MM20/MM100, cours bruts depuis 2010, données au 2026-07-14) :**

```
MM20/MM100 sur SNTS (2010-01-04 au 2026-07-14, 27 opérations) : À ÉCARTER
  - moins bien que l'achat-conservation en rendement (0.11 % contre 5.69 %) et en Sharpe (-0.1056 contre 0.2219)
MM20/MM100 sur SGBC (2010-01-04 au 2026-07-14, 22 opérations) : À ÉCARTER
MM20/MM100 sur ORAC (2022-12-30 au 2026-07-14, 6 opérations) : NON PROUVÉE
```

Aucun verdict ne dit « mettre en production » : le plus favorable dit
« présenter à l'utilisateur ».

### Une stratégie au format de l'app : le moteur de la page Stratégie

Une stratégie écrite comme celles de `strategies/` (modèles dans
`strategies/modeles/`, guide `strategies/CONTRIBUER.md`) se teste avec le
moteur de la page, sans Streamlit : exécution à la clôture de la séance
suivante les jours d'échange, 20 % du volume au plus, provision bloquée,
règlement-livraison J+2, frais, dividendes.

```python
from strategies import charger, tester, verifier_strategie
strat = charger("ma_strategie.py")            # ou un code du catalogue : "momentum_12_1"
bilan = tester(strat, debut="2021-01-01")     # réglages contrôlés : un nom inconnu lève ParametreInvalide
print(bilan); bilan.tableau()                 # mesures face à l'achat-conservation 1/N des mêmes titres
verifier_strategie(strat)                     # [] : contrat, anticipation, déterminisme, code source, robustesse
```

Son `Bilan` n'a pas le format de `regles_brvm.bilan()` : `evaluer_strategie.py`
ne le lit pas. Des cours construits à la main (`Marche.synthetique`, bloc
`with utiliser_marche(...)`) permettent de vérifier ce que la stratégie
décide là où le bon résultat est connu d'avance
(`strategies/modeles/modele_test_strategie.py`).

## 4. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| écrire la fiche après avoir vu le test | une stratégie réglée sur son propre résultat |
| « vendre » au sens d'ouvrir une position courte | stratégie impossible : à la BRVM, VENTE veut dire ne pas détenir |
| exécution à la clôture du signal | performance impossible à reproduire |
| `parametres` vides pour une nouvelle stratégie | réglages perdus dans le code |
| oublier les essais abandonnés dans `essais_prevus` | Sharpe dégonflé trop favorable |
| pas de critère d'abandon écrit | une stratégie qu'on garde parce qu'on y a passé du temps |
| stop « à -5 % » supposé exécuté à -5 % | limite de ±7,5 % par séance et ordre en J+1 : le stop glisse |
| univers qui inclut des titres écartés par `d.univers()` | cours figés pris pour de la stabilité |
| ne pas se comparer à Prophet et Black-Litterman | une stratégie de plus qui ne fait pas mieux que l'existant |
| écrire dans `data/strategies.json` depuis un script | interdit : brvm-quant §5 ; l'utilisateur enregistre par la page Stratégie |

## 5. Fichiers

| Fichier | Rôle |
|---|---|
| `scripts/definir_strategie.py` | `--modele`, `--fiche`, `--demo` : contrôle de la fiche, entrée proposée pour l'app |
| `scripts/evaluer_strategie.py` | `--bilans`, `--demo` : verdict sur les bilans de `regles_brvm` |
| `references/gabarit_strategie.md` | champs de la fiche, sorties, stratégies existantes, familles utiles à la BRVM, cycle de vie |
