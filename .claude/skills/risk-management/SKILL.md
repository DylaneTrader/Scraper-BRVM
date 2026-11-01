---
name: risk-management
description: >
  Charger brvm-quant d'abord. Mesurer et suivre le risque d'un portefeuille
  d'actions BRVM (portefeuille simulé de BRVM app ou lignes saisies) : VaR
  historique des lignes détenues, pertes depuis un sommet et temps de
  reprise, scénarios à la limite de variation de ±7,5 %, liquidité (séances
  pour sortir, séances sans échange consécutives), concentration par titre,
  secteur et pays, emprise, plafond par émetteur, et seuils d'alerte de
  gestion. À UTILISER dès qu'on demande combien un portefeuille peut perdre,
  s'il est trop concentré, s'il pourrait vendre ses lignes, ou quels seuils
  d'alerte poser.
---

# Suivre le risque d'un portefeuille d'actions

> **On mesure ce qu'on peut perdre et combien de séances il faut pour
> sortir : à la BRVM, la seconde question est souvent la plus grave.**

Un portefeuille acheteur n'a ni marge, ni liquidation forcée, ni position
courte. Son risque propre est de détenir des lignes qu'il ne peut pas vendre
pendant que la limite de ±7,5 % étale une baisse sur plusieurs séances.

---

## 0. Avant de commencer

Charger **brvm-quant** : données, Python, limite de variation, jours sans
échange, exécution à J+1. Cette skill n'y ajoute que le risque.

| Donnée | Source |
|---|---|
| lignes d'un portefeuille simulé | `d.positions(nom)`, `data/portefeuilles.json` (page Simulation) |
| actif net | `d.valeur_portefeuille(nom)`, liquidités comprises ; ou `--actif-net` |
| cours, échanges, volume médian | `d.cours()`, `d.echanges()`, `d.liquidite()` |
| secteur, pays, nombre d'actions | `d.actions()`, `data/societes` |
| VaR, volatilité, perte maximale, bêta | `d.mesures` |

## 1. Le tableau de risque

### Étape 1 : un portefeuille simulé de l'app

```bash
.venv/Scripts/python -W ignore .claude/skills/risk-management/scripts/tableau_risque.py --portefeuille Dynamite
```

**Ce que ça fait :** prend les lignes détenues et la valeur du portefeuille,
puis donne sa concentration (titre, secteur, pays, nombre effectif de
lignes), sa VaR historique sur un an avec les quantités d'aujourd'hui, les
scénarios à -7,5 %, la liquidité ligne par ligne, l'emprise, le niveau
d'alerte et les ratios par émetteur (art. 41).

**Résultat observé (données au 2026-07-14) :**

```
Valorisation au 2026-07-14 : 18 214 450 FCFA, 6 lignes, 78,78 % de l'actif net
Nombre effectif de lignes (1 / somme des poids au carré) : 5,9
Par pays : Côte d'Ivoire 54,5 % ; Bénin 15,8 % ; Mali 15,0 % ; Burkina Faso 14,7 %
  VaR historique 95 %, une séance                        -2,26 % soit 412 322 FCFA
  Pire séance                                            -15,11 % le 2025-09-26
  UNXC.ci   15,3 % pour un plafond de 15 % : ⚠️ au-delà du plafond
```

La pire séance est le détachement du dividende exceptionnel de FTSC du
2025-09-26 (-41,9 % en cours bruts, 1 320 FCFA versés : type `détachement` de
`d.anomalies()`) : la vérifier avant de s'en servir comme scénario.

### Étape 2 : des lignes saisies

```bash
.venv/Scripts/python -W ignore .claude/skills/risk-management/scripts/tableau_risque.py --lignes SNTS=6e8,SGBC=2e8,ORAC=1.1e8,ETIT=5e7 --actif-net 5e9
```

**Ce que ça fait :** le même tableau pour des montants en FCFA ; les
quantités se déduisent du dernier cours.

Réglages : `--debut`, `--participation` (20 %), `--seances-alerte` (20).

## 2. Les pertes depuis un sommet

```bash
.venv/Scripts/python -W ignore .claude/skills/risk-management/scripts/pertes_maximales.py --indice BRVMC --seuil 0.15
```

**Ce que ça fait :** découpe la courbe de `d.mesures.courbe_drawdown` en
épisodes (sommet, creux, retour au sommet), liste les plus profonds avec
leur durée et les séances minimales qu'imposait la limite de ±7,5 %, puis
les pires baisses sur 1, 5 et 20 séances et le niveau d'alerte présent.
`--titre SNTS`, `--portefeuille Dynamite` ; `--ajuste` compte les dividendes
d'un titre.

**Résultat observé (données au 2026-07-14) :**

```
Perte maximale depuis un sommet : 61,85 %
    sommet      creux  perte_%  séances_de_baisse    reprise  séances_de_reprise  minimum_a_7,5%
2016-04-22 2020-10-26   -61,85               1163 2025-08-26                1256              13
2008-08-05 2009-06-08   -48,99                208 2014-01-28                1146               9
```

## 3. Les seuils d'alerte

Proposés, **à valider par la gestion ; aucun n'est réglementaire.** Ils
déclenchent une revue, pas une vente. Pour un FCP, l'Instruction
n° 66/CREPMF/2021 impose seulement d'en avoir : des limites de risque par
fonds, approuvées par la direction et revues au moins une fois par an
(art. 11.7).

| Perte depuis le plus haut | Niveau |
|---|---|
| 5 % | vigilance |
| 10 % | alerte : revoir les lignes en perte et leur liquidité |
| 15 % | revue par la gestion, décision écrite |
| 20 % | comité des risques |

S'y ajoutent : une ligne à plus de 20 séances de sortie, une suite en cours
de séances sans échange. Détail : `references/limites_et_alertes.md`.

## 4. Les ratios réglementaires (FCP)

| Ratio | Que faire |
|---|---|
| **plafond par émetteur** : 15 % des actifs, 20 % pour un titre de plus de 10 % de l'indice, 50 % pour la somme des lignes au-delà de 15 % (Instruction n° 66, art. 41) | `tableau_risque.py` le contrôle sur les actions (`d.plafond_emetteur`, poids approché par la capitalisation) ; obligations et dépôts du même émetteur à ajouter |
| **emprise** : aucune action donnant une influence notable, pour l'ensemble des FCP d'une société de gestion (art. 44.1, seuil non chiffré) | l'emprise est calculée ; additionner les portefeuilles |
| dépassement subi (art. 45.2) | régulariser en priorité, plan de remédiation |
| bornes par poche d'un fonds | propres à son règlement, absentes de `data/` : à fournir par l'utilisateur |

## 5. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit | Que faire |
|---|---|---|
| raisonner en marge, levier, liquidation | un risque qui n'existe pas ici, et l'oubli de celui qui existe | pertes, liquidité, concentration |
| supposer qu'une baisse de 20 % se coupe en une séance | sortie à -29 % au lieu de -15 % | limite de ±7,5 %, §2 et `position-sizing` |
| VaR sur un an prise pour la perte possible | ni 2008 ni 2016-2020 dans la fenêtre | lire aussi `pertes_maximales.py` sur l'historique long |
| `fillna(0)` sur les rendements d'un titre peu échangé | VaR et volatilité trop basses | laisser NaN, valoriser au dernier cours |
| volume moyen au lieu du volume médian | sortie jugée facile sur un titre à blocs | `d.liquidite()` |
| perte maximale d'un titre à gros dividende sur cours bruts, sans le dire | SNTS : 63,55 % au lieu de 60,13 % | `--ajuste`, et dire lequel |
| plafond par émetteur calculé sur les seules actions | une conformité fausse | l'art. 41 porte sur les actifs : `--actif-net` ou `--portefeuille` |
| une rupture de cours prise pour un scénario | pire séance fictive | `d.anomalies()` avant de citer une pire séance |
| présenter un seuil d'alerte comme réglementaire | une obligation qui n'existe pas | « proposé, à valider par la gestion » |

## 6. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/tableau_risque.py` | concentration, VaR historique, scénarios, liquidité, emprise, alerte, ratios par émetteur (art. 41) |
| `scripts/pertes_maximales.py` | épisodes de perte d'un titre, d'un indice ou d'un portefeuille simulé, pires baisses, niveau présent |
| `references/limites_et_alertes.md` | gain nécessaire, VaR, limite de ±7,5 %, liquidité, concentration, seuils |

Skills voisines : `position-sizing` (taille d'une ligne avant l'achat),
`portfolio-analytics` (performance), `correlation-analysis` (diversification
réelle entre lignes).
