---
name: sentiment-analysis
description: >
  Charger brvm-quant d'abord. Mesurer la tonalité de la presse financière sur
  la BRVM et ses sociétés à partir de la seule source en base, `data/news`
  (articles en français de Sikafinance depuis le 2025-10-16, aucun rattaché à
  un titre) : inventaire de la table, recherche d'une société par ses noms,
  lexique financier français sans service extérieur, tonalité par mois,
  comptes rendus de séance confrontés à BRVMC, et ce qu'un an de presse
  permet ou non de conclure. À UTILISER dès qu'on parle de sentiment, de
  tonalité, de presse, d'actualité d'une société cotée, d'humeur du marché,
  ou d'un signal tiré des nouvelles.
---

# Mesurer la tonalité de la presse sur la BRVM

> **La presse de `data/news` décrit la séance écoulée ; un an d'articles
> ne permet pas de valider un signal de sentiment.**

Le lexique retrouve le sens de la séance décrite 85 fois sur 100. Mais un
compte rendu paraît après la clôture et ne s'exploite qu'en J+1 : là, sa
corrélation avec BRVMC tombe à 0,115 sur 212 séances, soit moins de deux
erreurs types.

---

## 0. Avant de commencer

Charger **brvm-quant** : données, Python, exécution à J+1. Cette skill n'y
ajoute que la presse.

| | |
|---|---|
| Source | `data/news` par `d.nouvelles()`, **la seule** : ni réseaux sociaux, ni API extérieure |
| Profondeur | depuis le 2025-10-16, 7 319 articles, un seul site (Sikafinance) |
| Rattachement à un titre | **aucun** (`action_id` vide) : recherche par nom, dictionnaire `ALIAS` du script |
| Méthode | lexique financier français, négation, note entre -1 et +1 |
| Détail | `references/lexique_et_methode.md` |

```bash
cd .claude/skills/sentiment-analysis/scripts
```

## 1. Procédure

### Étape 1 : explorer la table avant toute méthode

```bash
.venv/Scripts/python -W ignore presse.py inventaire
```

**Ce que ça fait :** volume par mois, rattachements vides, source, articles
qui citent « BRVM », comptes rendus de séance, puis le nombre d'articles
qui citent chacune des 48 sociétés. Une trentaine de secondes.

**Résultat attendu (observé le 2026-09-25) :**

```
7319 articles du 2025-10-16 au 2026-09-24
Rattachés à un titre : 0 ; à un indice : 0 ; avec catégorie : 0 ; sites sources : 1 (www.sikafinance.com)
Citent « BRVM » : 800 ; comptes rendus (titre en « BRVM ») : 299
   titre  dans_le_titre  dans_l_article  dont_comptes_rendus
 SNTS.sn             27             162                  142
 ORAC.ci             27             114                   71
```

### Étape 2 : la tonalité d'une société

```bash
.venv/Scripts/python -W ignore presse.py societe SNTS
```

**Ce que ça fait :** retrouve les articles qui citent la société, note le
titre (compté deux fois) et les seules phrases qui la citent, agrège par
mois, liste les derniers articles (`CR` : compte rendu de séance), puis
donne le rendement du titre sur la séance décrite et de J+1 à J+6.

**Résultat attendu (observé) :**

```
SNTS.sn : 162 articles le citent du 2025-10-16 au 2026-09-24 ; 142 comptes rendus de séance ; 93 sans mot du lexique dans les phrases qui le citent
           articles  seances  seance_decrite_pct  suivant_pct  suivant_n
négatif          31       31               -1,60         0,70         30
positif          37       37                1,63         1,56         37
⚠️ Un an d'articles, quelques dizaines par signe, souvent le même jour : descriptif, ce n'est pas un signal validé.
```

Après un article négatif comme après un positif, SNTS a monté : l'année
est haussière, trente articles ne départagent rien.

### Étape 3 : l'humeur du marché

```bash
.venv/Scripts/python -W ignore presse.py marche
```

**Ce que ça fait :** note les comptes rendus quotidiens, les rattache à la
séance qu'ils décrivent (publiés après 14h UTC : celle du jour), et les
confronte à BRVMC sur la séance décrite, la suivante et la première
exploitable (J+1 à J+2), à côté de l'autocorrélation de BRVMC.

**Résultat attendu (observé) :**

```
  Score contre BRVMC, séance décrite   : corrélation 0,698 ; même signe 85% (212 séances)
  Score contre BRVMC, séance suivante  : corrélation 0,158 ; même signe 57% (212 séances)
  Score contre BRVMC, J+1 à J+2        : corrélation 0,115 ; même signe 54% (212 séances)
  BRVMC contre elle-même, séance suivante : corrélation 0,059 (mêmes séances)
```

### Étape 4 : vérifier le lexique sur une phrase

```bash
.venv/Scripts/python -W ignore presse.py texte "Sonatel ne progresse pas, malgré un résultat bénéficiaire en hausse"
```

**Résultat attendu (observé) :** `positif 2 ; négatif 1 ; score +0,33`,
mots reconnus `non progresse, beneficiaire, hausse`. À faire après tout
ajout au lexique.

## 2. Ce que la presse en base ne permet pas

| Demande | Pourquoi non | À la place |
|---|---|---|
| un signal de sentiment validé | un an, un régime haussier, lexique réglé sur les mêmes données | un indicateur descriptif, présenté comme tel |
| un test de stratégie sur le sentiment | quelques dizaines d'articles par société | `walk-forward-validation` le refuserait ; attendre plusieurs années |
| réseaux sociaux, indice de peur et d'avidité, flux | aucune donnée en base | rien |
| la tonalité d'une petite capitalisation | BOAS, CFAC, SEMC, SVOC : moins de 10 articles en un an | le dire |
| une note par modèle de langue ou API extérieure | aucun service extérieur dans ces skills | le lexique, extensible (référence, §3) |

## 3. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit | Que faire |
|---|---|---|
| chercher une société avec `d.nouvelles(["ETI"])` seul | des milliers d'articles sans rapport | `presse.py`, bornes de mot et `ALIAS` |
| noter le `contenu` brut | 270 mentions de « BOA Mali » sur 298 viennent d'une liste d'autres articles | fonction `corps` |
| noter l'article entier pour une société | la tonalité du marché prêtée au titre cité dans une liste | seulement les phrases qui la citent |
| rattacher l'article à la séance avec le seuil de 15h15 UTC | un compte rendu sur deux décalé ; la presse semble annoncer le lendemain (0,456) | seuil de 14h UTC, observé |
| mesurer l'effet sur la séance suivante | un rendement qu'on ne peut pas acheter, le texte paraît après la clôture | de J+1 à J+2 |
| annoncer un signal sur 30 articles ou 212 séances | un hasard présenté comme une découverte | « descriptif, non validé » |
| prendre « hausse des taux » pour une bonne nouvelle | tonalité inversée sur la presse macroéconomique | lire les articles qui pèsent dans une note |

## 4. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/presse.py` | `inventaire`, `societe`, `marche`, `texte` ; lexique et alias en tête du fichier |
| `references/lexique_et_methode.md` | la table en chiffres, la recherche d'une société, le lexique et ses limites, la datation, ce qu'un an permet |

Skills voisines : `feature-engineering` (la note comme variable, avec ses
limites), `walk-forward-validation` (avant toute conclusion).
