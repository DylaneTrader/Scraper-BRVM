---
name: position-sizing
description: >
  Charger brvm-quant d'abord. Dimensionner une ligne d'actions BRVM dans un
  portefeuille (portefeuille simulé de BRVM app ou actif net saisi) : perte
  acceptée avec un stop qui glisse sous la limite de ±7,5 %, volatilité
  apportée au portefeuille, liquidité (volume médian en FCFA, séances pour
  entrer et sortir), plafond par émetteur, emprise sur le capital de
  l'émetteur, et le critère de Kelly comme borne théorique. À UTILISER dès
  qu'il faut dire combien acheter d'un titre, quel poids donner à une ligne,
  si on peut entrer ou sortir d'un titre sans peser sur le cours, ou quelle
  taille une stratégie peut réellement porter.
---

# Dimensionner une ligne d'actions

> **La taille d'une ligne est la plus petite de ses bornes : perte acceptée,
> volatilité, liquidité, plafond par émetteur. Kelly n'en est qu'une borne
> théorique.**

À la BRVM, une ligne trop grosse ne se vend pas : un titre qui ne traite que
quelques millions de FCFA par séance demande des semaines pour sortir d'une
position de quelques centaines de millions, pendant que le cours peut perdre
7,5 % par séance.

---

## 0. Avant de commencer

Charger **brvm-quant** : données, Python, limite de variation, exécution à J+1,
jours sans échange. Cette skill n'y ajoute que la taille.

| Donnée | Source |
|---|---|
| actif net | valeur d'un portefeuille simulé (`--portefeuille`, `d.valeur_portefeuille`, liquidités comprises) ou montant saisi (`--actif-net`) |
| cours, volume médian, part illiquide | `d.cours()`, `d.liquidite()`, sur un an |
| volatilité du titre | `d.mesures.volatilite_annualisee` |
| nombre d'actions, flottant | `data/societes` par `d.actions()` |

## 1. Les bornes

| Borne | Formule | Défaut | Nature du défaut |
|---|---|---|---|
| perte | perte acceptée / perte au pire cas du stop | 0,5 % de l'actif net, stop à 15 % | choix de gestion, à régler |
| volatilité | volatilité apportée / volatilité du titre | 1 point de volatilité annuelle | choix de gestion, à régler |
| liquidité | participation × volume médian × séances / actif net | 20 %, 10 séances | **hypothèse**, pas une règle de marché |
| Kelly | fraction × f* / perte au pire cas | 0,25, seulement si `--kelly` | borne théorique |
| émetteur | plafond par émetteur | 15 % des actifs, 20 % pour un titre de plus de 10 % de la capitalisation (Instruction n° 66/CREPMF/2021, art. 41, règle des FCP) | `d.plafond_emetteur()`, `--plafond-emetteur` pour le remplacer |

Formules et justification : `references/methodes.md`.

## 2. Procédure

### Étape 1 : une ligne dans un portefeuille

```bash
.venv/Scripts/python -W ignore .claude/skills/position-sizing/scripts/taille_ligne.py SNTS --portefeuille Dynamite
.venv/Scripts/python -W ignore .claude/skills/position-sizing/scripts/taille_ligne.py SNTS --actif-net 5e9
```

**Ce que ça fait :** prend la valeur du portefeuille simulé (ou l'actif net
saisi), calcule chaque borne sur un an de données, donne pour chacune le
poids, le montant, le nombre de titres et les séances pour entrer ou sortir,
puis l'emprise sur le capital et le flottant.

**Résultat observé (données au 2026-07-14, `--actif-net 5e9`, colonne `détail` omise) :**

```
SNTS.sn : cours 31 505 FCFA au 2026-07-14 ; actif net saisi : 5 000 000 000 FCFA
     borne   poids  montant_fcfa titres  seances
     perte  1,71 %    85 406 213  2 710        4
volatilité  5,18 %   258 799 172  8 214       10
 liquidité  5,64 %   282 030 000  8 951       10
  émetteur 20,00 % 1 000 000 000 31 740       36
Borne qui lie : perte, soit 1,71 % de l'actif net.
```

SNTS a droit à 20 % : il pèse plus de 10 % de la capitalisation (art. 41.3).
Régler les défauts : `--risque`, `--stop`, `--vol-ligne`, `--participation`,
`--seances`.

### Étape 2 : ce que le marché absorbe, titre par titre

```bash
.venv/Scripts/python -W ignore .claude/skills/position-sizing/scripts/taille_ligne.py --univers --actif-net 5e9
```

**Ce que ça fait :** pour les titres retenus par `d.univers()`, le montant
qu'on construit en 10 séances à 20 % du volume médian, et sa part de
l'actif net.

**Résultat observé :** 46 titres ; en tête SNTS (282 millions en 10 séances,
5,6 % de 5 milliards), SGBC (89 millions), BOAC (88 millions) ; ORAC tient à
41 millions, soit 0,8 %.

### Étape 3 : Kelly, en borne

```bash
.venv/Scripts/python -W ignore .claude/skills/position-sizing/scripts/taille_ligne.py ETIT --actif-net 5e9 --kelly 0.55,1.8
```

**Ce que ça fait :** ajoute la borne de Kelly pour un taux de réussite de
55 % et un gain moyen de 1,8 fois la perte moyenne.

**Résultat observé :** Kelly propose 25,6 % de l'actif net ; la liquidité lie
à 0,53 % (27 millions de FCFA, 10 séances). L'écart dit tout : Kelly ignore
le marché.

## 3. Le stop qui glisse

Un stop à 15 % ne perd pas 15 %. Jugé sur la clôture de J, il peut être
franchi de 7,5 % dans la séance, puis exécuté en J+1 après une nouvelle
baisse de 7,5 % : **29,3 % au pire, frais d'aller et retour compris.** Chaque
séance de sortie en plus peut coûter encore 7,5 %. La colonne `seances` le dit.

## 4. Les ratios réglementaires (FCP)

Les portefeuilles simulés de l'app n'ont pas de règlement ; ces ratios
servent de garde-fou quand la taille prépare une décision pour un FCP.

| Ratio | Que faire |
|---|---|
| **plafond par émetteur** : 15 %, 20 % pour un titre de plus de 10 % de l'indice ; 50 % pour la somme des lignes au-delà de 15 % (Instruction n° 66, art. 41) | borne `émetteur` du script ; poids dans l'indice approché par la capitalisation (nombre d'actions × cours) |
| **emprise** : aucune action donnant une influence notable, pour l'ensemble des FCP d'une société de gestion (art. 44.1, seuil non chiffré) | l'emprise est affichée : additionner les portefeuilles |
| poche actions, planchers par émetteur, conformité | propres au règlement de chaque fonds : absents de `data/`, à fournir par l'utilisateur |

## 5. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit | Que faire |
|---|---|---|
| tailler sur le stop sans la limite de ±7,5 % | perte réelle double de la perte prévue | perte au pire cas (§3) |
| tailler sur le volume moyen | une transaction de bloc fait croire à un marché profond | volume médian de `d.liquidite()` |
| ignorer les séances sans échange ou figées | sortie impossible le jour prévu (ETIT : 70 % de séances illiquides depuis 2023) | lire `part_illiquide` à côté de la taille |
| prendre Kelly pour une taille | 25 % de l'actif net sur un titre qui en absorbe 0,5 % | Kelly reste une borne, jamais une consigne |
| oublier les liquidités d'un portefeuille simulé | poids surestimés | `--portefeuille` prend la valeur liquidités comprises |
| raisonner avec un levier ou une vente à découvert | stratégie impossible | acheteur seulement |

## 6. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/taille_ligne.py` | bornes d'une ligne ; `--univers` pour la capacité de chaque titre |
| `references/methodes.md` | formules, table du stop qui glisse, Kelly, ratios réglementaires |

Skills voisines : `risk-management` (somme des lignes, concentration,
liquidité du portefeuille détenu), `volatility-modeling` (volatilité
prévue plutôt que passée).
