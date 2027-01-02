---
name: trading-visualization
description: >
  Charger brvm-quant d'abord. Tracer des graphiques de marché BRVM à la charte
  de l'application (fond blanc, bleu et gris, hausse en bleu, baisse en gris, vert et
  rouge réservés au texte d'une performance) : chandeliers avec volume en FCFA
  et jours sans échange marqués, valeur en base 100 face à BRVMC avec la perte
  depuis le plus haut, distribution des rendements avec la VaR de
  BRVM app, opérations exécutées en J+1, matrice de corrélation, tableau
  des rendements mensuels, graphique interactif plotly. À UTILISER dès qu'il
  faut un graphique de cours, d'indicateur, de performance, de risque ou de
  stratégie sur des actions, des indices BRVM ou un portefeuille simulé, pour un
  rapport, une présentation ou une vérification.
---

# Tracer des graphiques de marché à la charte de l'application

> **Un graphique de l'application est blanc, bleu et gris ; il montre les jours sans
> échange au lieu de les lisser, et ses chiffres viennent de `d.mesures`.**

La skill d'origine traçait sur fond sombre, en couleurs vives, des positions
courtes et des durées en heures. Ici, un graphique finit dans un rapport ou une
présentation : il suit la charte de l'application, parle en FCFA
et en français, et ne montre que des opérations possibles à la BRVM.

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, contraintes du marché.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Bibliothèques | matplotlib 3.11, mplfinance 0.12, plotly 6 ; **kaleido absent** : plotly exporte en HTML seulement |
| Charte | en-tête de `BRVM app/static/css/action.css` ; résumé en référence, section 1 |
| Scripts | `.claude/skills/trading-visualization/scripts/` |
| Exemples | `exemples/`, produits par le script le 2026-09-26 |
| Recettes | `references/recettes.md` |

## 1. Les quatre graphiques d'un titre

```bash
.venv/Scripts/python -W ignore .claude/skills/trading-visualization/scripts/graphiques.py SNTS --dossier /tmp/graphes
```

**Ce que ça fait :** écrit quatre PNG dans le dossier : chandeliers des six
derniers mois, valeur face à BRVMC sur trois ans avec la perte depuis le plus
haut, distribution des rendements depuis 2019, opérations d'une règle simple
exécutées en J+1. `--quoi chandeliers valeur` pour n'en tracer qu'une partie.

**Résultat attendu (observé) :** les quatre chemins, puis
`Dernière séance lue : 2026-09-25`, en 3 secondes.

| Fichier | Ce qu'il montre | Chiffre tiré de |
|---|---|---|
| `chandeliers_<TITRE>.png` | bougies (hausse bleue, baisse grise), moyennes 20 et 50 séances d'échange, volume en millions de FCFA, une croix par séance sans échange | `d.ohlcv()`, calendrier prolongé jusqu'à la dernière séance BRVM |
| `valeur_<TITRE>.png` | base 100 face à BRVMC, performance en texte vert ou rouge, perte depuis le plus haut | `d.mesures.courbe_drawdown`, `d.mesures.drawdown_maximum` |
| `distribution_<TITRE>.png` | histogramme des rendements, loi normale de même écart-type, VaR 95 %, limite de ±7,5 %, part de rendements nuls | `d.mesures.var_historique`, `d.mesures.volatilite_annualisee` |
| `operations_<TITRE>.png` | achats et sorties d'un croisement de moyennes, placés à la séance d'exécution | premier échange après la séance du signal |

Les exemples de `exemples/` ont été produits ainsi (SICC pour les chandeliers,
parce qu'il compte 8 séances sans échange depuis le 2026-09-15) :

| Exemple | Ce qu'on y lit |
|---|---|
| `chandeliers_SICC.png` | la fin de période sans bougie ni volume, moyennes figées |
| `valeur_SNTS.png` | SNTS +157,6 % en trois ans, perte maximale 9,4 % |
| `distribution_SNTS.png` | 2 003 rendements depuis 2019, 30 % exactement nuls, VaR 95 % de -1,70 %, volatilité 21,3 % |
| `operations_SNTS.png` | 7 achats et 7 sorties en deux ans, exemple de tracé et non stratégie testée |

## 2. Les règles de la charte

| Règle | Pourquoi |
|---|---|
| fond blanc, bleu `#004C90` pour la série principale, gris `#495B5B` pour la référence | règle 1 de la charte de l'application |
| hausse en bleu, baisse en gris | pas de feu tricolore (règle 2) |
| vert et rouge seulement pour écrire une performance en pourcentage | exception unique (règle 3) : jamais un fond, une barre, une bande |
| montants en FCFA, espace entre les milliers, virgule décimale | `fcfa()`, `pct()`, `.replace(".", ",")` |
| dates en français sans dépendre de la langue du système | `date_fr()` |
| aucun emoji, aucun titre en anglais | document de travail |

`appliquer_charte()` règle matplotlib une fois pour toutes ; les couleurs sont
des constantes du script (`BLEU`, `GRIS`, `BLEU_PALE`…), importables.

## 3. Montrer les trous de la BRVM

| Situation | Tracé | Pourquoi |
|---|---|---|
| séance sans échange, en chandeliers | ni bougie ni volume, une croix au cours reporté | une bougie plate inventée ressemble à une séance calme |
| séance sans échange, en courbe | bande grise (`marquer_sans_echange`) | un palier se lit comme un cours stable |
| titre qui ne s'échange plus | calendrier prolongé jusqu'à `d.seances().max()` | `d.ohlcv()` s'arrête à la dernière séance échangée du titre : SICC y paraît à jour au 2026-09-15 |
| distribution des rendements | NaN écartés, jamais remplacés par 0 | le pic à 0 (30 % pour SNTS) est réel ; `fillna(0)` le gonflerait |
| opération | marquée à la séance d'exécution (J+1 ou le premier échange suivant) | le point de signal n'est pas un prix obtenu |
| corrélation | rendements sur les dates communes | `d.mesures.correlation` aligne par la fin, pas par date |

## 4. Quel graphique pour quelle question

| Question | Graphique | Où |
|---|---|---|
| comment a évolué le titre, avec quel volume | chandeliers | script, `chandeliers` |
| a-t-il fait mieux que le marché, combien a-t-il perdu | base 100 et perte | script, `valeur` |
| quel risque au jour le jour | distribution et VaR | script, `distribution` |
| où une règle aurait-elle acheté et vendu | opérations | script, `operations` ; le test lui-même : skill `vectorbt` |
| quels titres bougent ensemble | matrice de corrélation | recettes, section 3 ; analyse : `correlation-analysis` |
| quels mois ont été bons | tableau des rendements mensuels | recettes, section 4 |
| explorer à l'écran | chandeliers interactifs | recettes, section 5 |
| performance et risque d'un portefeuille simulé | | skill `portfolio-analytics` |
| diapositive | PNG à 200 dpi | présentation PowerPoint |

## 5. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| thème sombre ou couleurs vives d'un exemple ancien | un graphique hors charte, à refaire |
| vert et rouge sur des barres ou des bougies | feu tricolore interdit par la charte |
| chandeliers sur `d.ohlcv()` sans vider les séances sans échange | des bougies plates prises pour des séances calmes |
| graphique arrêté à la dernière séance du titre | un titre sans échange depuis dix jours a l'air à jour |
| Sharpe ou volatilité recalculés dans le script du graphique | un chiffre différent de l'application ; passer par `d.mesures` |
| marqueur d'achat au jour du signal | un prix que personne n'aurait obtenu |
| position courte dans une légende | opération impossible à la BRVM |
| `plt.close(fig)` oublié dans une boucle | mémoire qui monte sur le serveur de production |
| `fig.write_image()` de plotly | échec : kaleido n'est pas installé ; `write_html` |

## 6. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/graphiques.py` | charte, formats, `marquer_sans_echange`, les quatre graphiques |
| `references/recettes.md` | charte détaillée, courbe avec jours sans échange, corrélations, rendements mensuels, plotly, enregistrement |
| `exemples/*.png` | les quatre graphiques produits sur données réelles |
