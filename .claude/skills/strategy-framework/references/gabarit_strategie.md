# Gabarit de stratégie et familles utiles à la BRVM

## 1. La fiche, champ par champ

`definir_strategie.py --modele` imprime ce gabarit rempli pour un croisement
de moyennes. Les neuf premiers champs identifient la stratégie ; les suivants
disent comment la tester.

| Champ | Règle |
|---|---|
| `code` | `<CLASSE>-<TYPE>-<METHODE>`, comme `ACTION-SIGNAL-PROPHET` |
| `nom` | en français, ce que fait la stratégie ; clé dans `data/strategies.json` si elle y entre |
| `type_strategie` | `SIGNAL` (un avis par titre) ou `ALLOCATION` (des poids) |
| `classe_actif` | `ACTION` : les données de l'app ne couvrent que les actions et les indices |
| `methode` | minuscules et soulignés : `prophet`, `black_litterman`, `markowitz` |
| `parametres` | les réglages, à remplir ; pour une ALLOCATION, `poids` : {titre: poids} |
| `indice_reference` | code de `data/indices`, jamais `CAPIBRVM` ; BRVMC par défaut |
| `source` | où vivra le calcul : `quant/…`, `pipeline/…` ou page Stratégie |
| `description` | une ou deux phrases |
| `hypothese` | pourquoi le marché laisserait ce gain, et pourquoi il durerait |
| `univers` | liste de titres ou `"univers"` (`d.univers()`) |
| `entree`, `sortie` | conditions à la clôture de J, testables telles quelles |
| `execution` | `clôture J+1` ou `ouverture J+1`, première séance d'échange |
| `frequence_calcul` | chaque séance, chaque mois (Black-Litterman : chaque début de mois) |
| `horizon_jours` | durée visée d'une position (Prophet : 30 jours) |
| `frais_aller` | `d.FRAIS_ALLER` (1 %, frais par défaut des portefeuilles simulés) ; testée aussi à 0,5 et 1,5 % |
| `essais_prevus` | variantes qui seront essayées : le N du Sharpe dégonflé |
| `critere_abandon` | écrit avant le test : ce qui fera renoncer |

Ce que produit une stratégie dans l'app :

| Type | Sortie | Contenu par titre |
|---|---|---|
| `SIGNAL` | `data/signals/signals_latest.json` (pipeline Prophet) | `signal` (ACHAT FORT, ACHAT, NEUTRE, VENTE), confiance, cible à 30 jours, intervalle |
| `ALLOCATION` | `data/algo/portfolio_latest.json` (Black-Litterman) ou `data/strategies.json` (page Stratégie) | `weights`, positifs (pas de vente à découvert), de somme 1 |

À la BRVM, « VENTE » veut dire ne pas détenir ou alléger, jamais vendre à
découvert.

## 2. Les deux stratégies existantes, comme exemples

| | `ACTION-SIGNAL-PROPHET` | `ACTION-ALLOCATION-BL` |
|---|---|---|
| Code | `BRVM app/quant/signals.py`, `pipeline/generate_signals.py` | `BRVM app/quant/portfolio.py`, `covariance.py` |
| Méthode | prévision Prophet sur 3 ans glissants, horizon 30 jours calendaires | Black-Litterman, covariance Ledoit-Wolf, vues tirées des prévisions Prophet |
| Sortie | écart prévision / dernier cours : ≥ 10 % ACHAT FORT, ≥ 3 % ACHAT, ≥ -3 % NEUTRE, ≥ -10 % VENTE, sinon VENTE FORTE | poids par titre |
| Référence | aucune | BRVMC |
| Validation | non relue pour cette skill | walk-forward mensuel dans `quant/backtest.py`, face à une version qui voit l'avenir |

Une nouvelle stratégie s'y compare : si elle ne fait pas mieux que ces deux-là
hors échantillon, elle n'a pas de raison d'entrer dans l'app.

## 3. Familles de stratégies et ce que la BRVM leur fait

| Famille | Idée | Ce que la BRVM change | Premier test |
|---|---|---|---|
| tendance | une hausse installée dure | 20 à 40 opérations en seize ans par titre ; le croisement MM20/MM100 perd face à l'achat-conservation sur SNTS et SGBC | `exemple_test.py` (vectorbt) |
| retour à la moyenne | un écart excessif se referme | cours figés 29 % des séances : un « excès » est souvent un cours absent ; RSI 30/70 négatif sur SNTS | skill `mean-reversion` |
| cassure | un nouveau plus haut appelle la suite | limite de ±7,5 % : une cassure se répartit sur plusieurs séances, l'entrée en J+1 arrive tard | `exemple_test.py` |
| prévision | un modèle prévoit le cours | Prophet existe déjà : se comparer à lui | `quant/signals.py` |
| allocation | répartir selon rendement et risque | covariance sur titres peu échangés : corrélations sous-estimées (brvm-quant §3) | `quant/portfolio.py`, skill `portfolio-analytics` |
| rendement du dividende | acheter les forts rendements | médianes de 6,7 % à 10,7 % sur ORAC, SNTS, SGBC ; dates de détachement décalées de 1 à 3 séances ; montants publiés avant une division du nominal, ramenés au nominal actuel par le scraper (SITAB 2016 : 8 150 FCFA publiés, 92 % du cours ; 407,50 FCFA) | `d.dividendes_retenus()` (colonne `retenu` de `d.dividendes()`), `exemple_test.py --dividendes` |
| apprentissage | classer les signaux | AUC 0,56 sur l'univers, pas mieux que le hasard en portefeuille | skill `signal-classification` |

Absents parce que la BRVM ne les permet pas : vente à découvert, arbitrage
entre places, tenue de marché, suivi de portefeuilles de tiers, données
intrajournalières.

## 4. Cycle de vie

| Étape | Qui | Outil |
|---|---|---|
| 1. hypothèse et fiche | l'analyste | `definir_strategie.py` |
| 2. test sur tout l'historique | l'analyste | skill `vectorbt` |
| 3. validation hors échantillon, Sharpe dégonflé | l'analyste | skill `walk-forward-validation` |
| 4. verdict | l'analyste | `evaluer_strategie.py` |
| 5. décision de l'adopter | **l'utilisateur** | |
| 6. enregistrement | l'utilisateur | page Stratégie (`data/strategies.json`), ou code dans `quant/` et `pipeline/` |
| 7. suivi | l'application | page Simulation Portefeuille, pipeline des signaux |

Les étapes 5 à 7 ne relèvent d'aucune skill : aucune n'écrit dans `data/`.
