---
name: correlation-analysis
description: >
  Charger brvm-quant d'abord. Mesurer les corrélations entre titres BRVM ou
  avec un indice : alignement sur les dates communes d'échange, minimum de
  31 observations, effet de la fréquence (séance, semaine, mois), matrice et
  groupes de titres, corrélation glissante d'une paire, corrélation les jours
  de baisse, diversification d'un portefeuille simulé ou d'une stratégie
  enregistrée de BRVM app. À UTILISER dès qu'il s'agit de corrélation, de
  diversification, de titres qui « bougent ensemble », de concentration d'un
  portefeuille, ou de choisir des titres qui se complètent.
---

# Mesurer des corrélations à la BRVM

> **Une corrélation se calcule sur les dates où les deux séries ont coté,
> avec plus de 30 observations communes, et se vérifie à une fréquence plus
> lente avant d'en conclure quoi que ce soit.**

Les skills d'origine remplissaient les trous par alignement brut, supposaient
une cotation continue et lisaient une corrélation quotidienne comme la vraie.
À la BRVM, la corrélation moyenne entre titres vaut 0,035 par séance et 0,146
par mois.

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, contraintes du marché.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Scripts | `.claude/skills/correlation-analysis/scripts/` |
| Corrélation de référence | `d.mesures.correlation(a, b)` : `None` sous 31 observations, aligne par la fin |
| Formules et mesures | `references/methodes.md` |

## 1. Une corrélation, correctement alignée

```python
import sys
sys.path.insert(0, ".claude/skills/brvm-quant/scripts")
import donnees as d

cl = d.cours(["SNTS", "ORAC"], debut="2023-01-01")
ech = d.echanges(["SNTS", "ORAC"], debut="2023-01-01")
communes = ech["SNTS.sn"] & ech["ORAC.ci"]                 # les deux ont coté
r = cl[communes].pct_change().dropna()                     # rendements d'une date commune à la suivante
d.mesures.correlation(r["SNTS.sn"].values, r["ORAC.ci"].values)   # 0.093 au 2026-09-25
```

Jamais `fillna(0)` : sur SEMC contre BRVMC, 0,129 au lieu de 0,174.
Jamais deux séries de `d.rendements()` alignées telles quelles : un rendement
qui couvre deux séances y fait face à un rendement d'une séance.

## 2. La matrice de l'univers

```bash
.venv/Scripts/python -W ignore .claude/skills/correlation-analysis/scripts/correlation_titres.py
```

**Ce que ça fait :** prend `d.univers()` depuis le 2023-01-01, calcule les
903 paires sur leurs dates communes, donne la corrélation moyenne et son seuil
de significativité, les paires les plus liées, la corrélation de chaque titre
avec BRVMC, la part du premier facteur, le nombre effectif de paris
indépendants, et des groupes de titres comparés aux secteurs.
`--frequence semaine` ou `mois`, `--codes SNTS SGBC ...`, `--debut`.

**Résultat observé le 2026-09-25 (extrait) :**

```
43 titres, 903 paires, fréquence seance, observations communes médianes 953
Corrélation moyenne entre titres : 0.035 ; seuil de significativité à 5 % pour 953 observations : 0.064
Corrélation avec BRVMC : médiane 0.132 ; les plus liés : ORAC.ci 0.62, SNTS.sn 0.54, NSBC.ci 0.27, SIBC.ci 0.26, SGBC.ci 0.25
Premier facteur : 6.0% de la variance ; nombre effectif de paris indépendants 40.3 sur 43
  groupe 1 (3) : SGBC, ORAC, SNTS  | TELECOMMUNICATIONS 2, SERVICES FINANCIERS 1
```

En mensuel, la moyenne monte à 0,131 et la médiane avec BRVMC à 0,313, sur 44
observations seulement (seuil 0,297).

## 3. Une paire en détail

```bash
.venv/Scripts/python -W ignore .claude/skills/correlation-analysis/scripts/correlation_titres.py --paire SNTS ORAC --debut 2019-01-01
```

**Ce que ça fait :** Pearson et Spearman sur les dates communes, intervalle à
95 %, la même corrélation par semaine et par mois, corrélation glissante sur 60
séances communes, corrélation les 10 % de séances où BRVMC baisse le plus, et
part des pires séances vécues ensemble.

**Résultat observé le 2026-09-25 (extrait) :**

```
SNTS.sn / ORAC.ci : 971 séances communes du 2023-01-02 au 2026-09-25
Pearson +0.096 (intervalle à 95 % : +0.033 à +0.158) ; Spearman +0.113
  par semaine : +0.222 (n=195)
  par mois : +0.444 (n=45)
Corrélation glissante sur 60 séances communes : actuelle +0.223, médiane +0.063
```

ORAC n'est cotée que depuis le 2022-12-30 : la paire démarre là, quel que soit
`--debut`.

## 4. Lire la fréquence

| Mesure | Séance | Semaine | Mois |
|---|---|---|---|
| moyenne de l'univers depuis 2023 | 0,035 | 0,059 | 0,146 |
| SNTS / ORAC | 0,096 | 0,222 | 0,444 |
| SNTS / BRVMC depuis 2019 | 0,669 | 0,733 | 0,773 |

Les titres absorbent la même information à des séances différentes. **La
diversification d'un portefeuille se juge sur des rendements hebdomadaires ou
mensuels**, pas sur la matrice quotidienne qui la fait paraître presque
parfaite.

## 5. La diversification d'un portefeuille de l'app

```bash
.venv/Scripts/python -W ignore .claude/skills/correlation-analysis/scripts/diversification_portefeuille.py Dynamite
.venv/Scripts/python -W ignore .claude/skills/correlation-analysis/scripts/diversification_portefeuille.py --strategie "Max sharpe Marowitz"
```

**Ce que ça fait :** prend les poids d'un portefeuille simulé (lignes
détenues au dernier cours, `data/portefeuilles.json`) ou d'une stratégie de
la page Stratégie (`data/strategies.json`) ; donne par ligne la volatilité,
la corrélation avec BRVMC et la part illiquide ; puis les corrélations entre
lignes (dates communes d'échange), le ratio de diversification (volatilité
moyenne pondérée des lignes / volatilité du portefeuille) et la répartition
par secteur. Trois ans par défaut (`--debut`).

**Résultat observé (données au 2026-07-14) :**

```
portefeuille simulé « Dynamite » : 6 lignes ; du 2023-07-14 au 2026-07-14
titre       poids vol. an. corr BRVMC illiquide  secteur
UNXC.ci     19.4%    53.3%      +0.05       10%  CONSOMMATION DISCRETIONNAIRE
BOAC.ci     17.3%    26.0%      +0.17        5%  SERVICES FINANCIERS
Corrélation moyenne entre lignes : 0.06 (pondérée par les poids : 0.06)
Volatilité du portefeuille (poids constants) : 18.6 % ; moyenne pondérée des lignes : 38.8 % ; ratio de diversification : 2.09
Par secteur : SERVICES FINANCIERS 63% ; CONSOMMATION DISCRETIONNAIRE 19% ; INDUSTRIELS 18%
```

Des corrélations quotidiennes faibles ne suffisent pas : quatre banques BOA
sur six lignes font 63 % dans un seul secteur. Vérifier par mois (§4) avant
de conclure qu'un portefeuille est diversifié.

## 6. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| `fillna(0)` ou rendements non réalignés | corrélation fausse d'un quart sur un titre peu échangé |
| corrélation sur des cours au lieu de rendements | corrélation forte entre deux tendances sans lien |
| corrélation quotidienne prise pour la vraie | diversification surestimée : 0,035 contre 0,146 en mensuel |
| moins de 31 observations communes | `None` chez BRVM app ; ne pas le remplacer par un chiffre |
| r = 0,2 sur 44 mois cité comme lien | sous le seuil de 0,297 : indiscernable de zéro |
| regroupement de Ward sur une matrice paire par paire | distances non euclidiennes, groupes arbitraires |
| paire corrélée proposée en « trading de paires » | vente à découvert interdite : voir `mean-reversion` pour l'usage acheteur |

## 7. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/correlation_titres.py` | matrice, groupes, facteur commun, analyse d'une paire |
| `scripts/diversification_portefeuille.py` | lignes d'un portefeuille simulé ou d'une stratégie : corrélations, ratio de diversification, secteurs |
| `references/methodes.md` | alignement, formules, seuils, effet de la fréquence |
