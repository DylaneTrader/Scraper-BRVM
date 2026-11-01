# Pertes, liquidité, concentration : les mesures et les seuils

> **Un seuil d'alerte déclenche une revue par la gestion, jamais une vente
> automatique : un portefeuille acheteur (FCP ou simulé) n'a ni marge, ni liquidation forcée, ni coupe-circuit.**

## 1. Ce qu'une perte coûte à rattraper

```
gain nécessaire = perte / (1 - perte)
```

| Perte depuis le sommet | Gain nécessaire |
|---|---|
| 5 % | 5,3 % |
| 10 % | 11,1 % |
| 20 % | 25,0 % |
| 30 % | 42,9 % |
| 50 % | 100,0 % |
| 60 % | 150,0 % |

Observé : BRVMC a perdu 61,85 % du 2016-04-22 au 2020-10-26 et n'a retrouvé
son sommet que le 2025-08-26, 1 256 séances après le creux. SNTS, cours
bruts, a mis près de onze ans à revenir à son sommet de 2015 (60 % de perte avec les
dividendes réinvestis).

## 2. VaR historique d'une poche détenue

| Point | Règle |
|---|---|
| mesure | `d.mesures.var_historique(r, 0.95)` : 5e centile, négative |
| minimum | 30 rendements, sinon `None` |
| portefeuille | simulation historique : **les quantités d'aujourd'hui**, valorisées à chaque séance de la fenêtre |
| jours sans échange | le titre garde son dernier cours ; le rendement suivant porte tout l'écart |
| perte au-delà de la VaR | moyenne des rendements sous la VaR, calcul de la skill (absent de `mesures.py`) |

Une année compte environ 250 rendements, donc une douzaine dans la queue à
5 %. Elle ne contient ni 2008-2009 ni 2016-2020 : compléter par les
scénarios du §3 et par `pertes_maximales.py` sur l'historique long.

## 3. La limite de variation de ±7,5 %

Une séance ne peut pas perdre plus de 7,5 %, hors détachement de dividende
(SNTS : -9,06 % en une séance depuis 2023). Une baisse profonde prend donc
plusieurs séances, et une sortie aussi.

```
séances minimales = arrondi supérieur de ln(1 - baisse) / ln(1 - 7,5 %)
```

| Baisse | Séances minimales |
|---|---|
| 10 % | 2 |
| 20 % | 3 |
| 30 % | 5 |
| 50 % | 9 |
| 60 % | 12 |

| Scénario de choc | Calcul |
|---|---|
| toutes les lignes à -7,5 % une séance | 7,5 % de la poche |
| trois séances de suite à la limite | `1 - 0,925³` = 20,9 % |
| stop jugé à la clôture, exécuté en J+1 | voir `position-sizing`, §3 : un stop à 15 % perd jusqu'à 29,3 % |

## 4. Liquidité

| Mesure | Calcul | Seuil proposé |
|---|---|---|
| séances pour sortir d'une ligne | montant / (participation × volume médian d'un an) | signalée au-delà de 20 séances |
| plus longue suite de séances sans échange | sur `d.echanges()`, un an | à lire à côté de la précédente |
| suite en cours | séances sans échange jusqu'à la dernière | une ligne invendable aujourd'hui |
| part de la poche vendable en 5 séances | somme des `min(montant, 5 × participation × volume médian)` / poche | aucun, à fixer |

La participation (20 % du volume médian par défaut) est une **hypothèse de
travail**, à régler avec la table de négociation.

## 5. Concentration

| Mesure | Calcul | À savoir |
|---|---|---|
| poids par ligne | montant / poche, et / actif net | |
| nombre effectif de lignes | `1 / somme des poids²` | les 6 lignes du portefeuille simulé Dynamite valent 5,9 lignes égales |
| par secteur | `d.actions().secteur` | 8 libellés, dont 16 titres en services financiers |
| par pays | `d.actions().pays_code` | 35 des 48 titres sont ivoiriens : la concentration par pays est la règle |
| emprise | quantité / `data/societes.nombre_actions` | aucune action donnant une influence notable, pour l'ensemble des FCP d'une société de gestion (Instruction n° 66, art. 44.1, seuil non chiffré) : additionner les portefeuilles |
| plafond par émetteur | poids dans les actifs du fonds | 15 %, 20 % pour un titre de plus de 10 % de l'indice, 50 % pour la somme des lignes au-delà de 15 % (art. 41) : `d.plafond_emetteur()` |

## 6. Seuils d'alerte de gestion

Proposés par la skill, **à valider par la gestion** ; aucun n'est
réglementaire. Ils remplacent les coupe-circuits des skills d'origine,
pensés pour un compte de négociation. L'Instruction n° 66/CREPMF/2021 exige
des limites de risque par fonds, approuvées par la direction et revues au
moins une fois par an (art. 11.7) : ces seuils en sont une proposition.

| Perte depuis le plus haut | Niveau | Action proposée |
|---|---|---|
| moins de 5 % | normal | suivi habituel |
| 5 % | vigilance | lire les lignes en perte |
| 10 % | alerte | revoir les lignes en perte et leur liquidité |
| 15 % | revue par la gestion | décision écrite : conserver, alléger, sortir |
| 20 % | comité des risques | présentation au comité |

Autres alertes utiles : une ligne à plus de 20 séances de sortie, une suite
en cours de séances sans échange.

## 7. Ce que les données de l'app portent, et ce qui manque

| Élément | Où |
|---|---|
| lignes détenues, achats, ventes, frais | `data/portefeuilles.json` (page Simulation), par `d.positions()` et `d.valeur_portefeuille()` |
| nombre d'actions, flottant, secteur | `data/societes`, par `d.actions()` |
| plafonds par émetteur, emprise | Instruction n° 66/CREPMF/2021 : constantes de `donnees.py` |
| bornes par poche et conformité d'un fonds | absentes : propres au règlement de chaque fonds, à fournir par l'utilisateur |
