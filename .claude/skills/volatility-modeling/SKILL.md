---
name: volatility-modeling
description: >
  Charger brvm-quant d'abord. Mesurer et prévoir la volatilité d'un titre ou
  d'un indice BRVM : volatilité historique alignée sur BRVM app,
  estimateurs sur cours extrêmes (Parkinson, Garman-Klass, Yang-Zhang) et
  pourquoi ils trompent ici, EWMA, GARCH(1,1), cônes de volatilité sur 252
  séances, écart entre volatilité quotidienne et mensuelle. À UTILISER dès
  qu'il faut une volatilité, un niveau de risque, une prévision de risque, un
  cône, un classement « volatilité haute ou basse », ou une taille de position
  proportionnelle au risque.
---

# Mesurer la volatilité à la BRVM

> **La volatilité se calcule sur les rendements entre séances d'échange,
> écart-type population, annualisé avec 252 : c'est
> `d.mesures.volatilite_annualisee`, le chiffre de BRVM app.**

Les skills d'origine annualisaient avec 365, prenaient l'écart-type sur n-1 et
préféraient les estimateurs sur cours extrêmes. À la BRVM, ces derniers
donnent le tiers du vrai chiffre.

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, contraintes du marché.
Rien n'est répété ici.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Scripts | `.claude/skills/volatility-modeling/scripts/` |
| Formules et mesures | `references/estimateurs.md` |
| `arch` | 8.0 : estime le GARCH, loi normale par défaut ; `--loi student` sur un indice seulement |

## 1. La volatilité d'un titre, en trois lignes

```python
import sys
sys.path.insert(0, ".claude/skills/brvm-quant/scripts")
import donnees as d

r = d.rendements("SNTS", debut="2019-01-01")["SNTS.sn"].dropna()   # jamais fillna(0)
d.mesures.volatilite_annualisee(r.values)                           # 21.3 (en %)
```

Glissante, avec la même convention : `r.rolling(60).std(ddof=0) * 252 ** 0.5`.
Pour un indice : `d.indices("BRVMC")["BRVMC"].pct_change().dropna()`.

## 2. Le tableau complet d'un titre

```bash
.venv/Scripts/python -W ignore .claude/skills/volatility-modeling/scripts/volatilite.py SNTS --debut 2019-01-01
```

**Ce que ça fait :** volatilité simple, part de rendements nuls, rendements
couvrant plus d'une séance, volatilité sur rendements mensuels, fenêtres 20,
60, 120, 252 et EWMA, estimateurs sur cours extrêmes depuis 2019, cône.

**Résultat observé le 2026-09-25 (extrait) :**

```
SNTS : 2003 rendements du 2019-01-03 au 2026-09-25
Volatilité simple (convention BRVM app) : 21.3 %
Volatilité sur rendements mensuels : 23.5 % (rapport mensuelle / quotidienne : 1.10)
Estimateurs sur cours extrêmes, depuis le 2019-01-02 (2004 séances, 22% figées O=H=B=C) :
  Clôture à clôture, même période :  21.3 %
  Parkinson                       :  12.2 %
  Garman-Klass                    :   6.8 %
  Yang-Zhang                      :  17.1 %
Cône de volatilité (annualisée, %) :
  fenêtre    5e   25e   50e   75e   95e  actuelle  rang
       60   9.3  13.5  17.3  23.4  34.8      33.9   94%
```

Un indice n'a que sa clôture : pas d'estimateur sur cours extrêmes.

## 3. Pourquoi pas Parkinson ni Garman-Klass

| Constat mesuré | Effet |
|---|---|
| de 2008 à 2018, ouverture = plus haut = plus bas = clôture sur 100 % des lignes | seule la clôture existe avant 2019 |
| depuis 2023, 29 % des séances figées | un terme nul par séance figée |
| l'écart entre clôture de la veille et ouverture porte l'essentiel de la variance | Parkinson et Garman-Klass l'ignorent |

Sur SNTS, SGBC et ORAC depuis 2023 : Garman-Klass donne 34 à 35 % de la
volatilité clôture à clôture, Parkinson 60 %. Yang-Zhang s'en approche (88 à
94 %) parce qu'il mesure ce saut à part. **Aucun ne remplace la clôture à
clôture pour un chiffre à citer.** Détail : `references/estimateurs.md`, §2.

## 4. Prévoir : EWMA et GARCH(1,1)

```bash
.venv/Scripts/python -W ignore .claude/skills/volatility-modeling/scripts/prevision_volatilite.py BRVMC --debut 2015-01-01
```

**Ce que ça fait :** test ARCH d'Engle (y a-t-il des grappes de volatilité ?),
EWMA lambda 0,94, GARCH(1,1) estimé par `arch` sur rendements en pourcentage,
avec l'écart-type de chaque paramètre, prévision à 1, 5, 20, 60, 120 et 252 séances, et un avertissement
quand l'ajustement ne vaut rien.

**Résultat observé le 2026-09-26 (extrait) :**

```
GARCH(1,1), loi normale, convergé : alpha 0.134 (± 0.030), beta 0.729 (± 0.067), persistance 0.863, demi-vie d'un choc 5 séances
Volatilité de long terme : 10.8 % ; historique sur la période : 10.8 %
  horizon   EWMA   GARCH   GARCH cumulée
        1   22.6    26.2          26.2
       20   22.6    12.3          17.7
      252   22.6    10.8          11.5
```

| Série | Verdict du script |
|---|---|
| BRVMC, SGBC, ORAC | GARCH exploitable, long terme proche de l'historique |
| SNTS | alpha 0,525, long terme 43,1 % contre 21,4 % : **mal ajusté** (détachements de dividende de -8 à -12 % lus comme des chocs) |
| ETIT | persistance 1, 74 % de rendements nuls : **mal ajusté** |
| `--loi student`, rendements quotidiens bruts d'un titre | persistance 1 pour SNTS, SGBC, ORAC, ETIT : **mal ajusté**. Le résultat dépend de la liquidité, de la fréquence et des rendements nuls : sans eux (ORAC) ou en hebdomadaire (SGBC, ORAC), la loi redevient exploitable ; pas pour SNTS. BRVMC : 4,7 degrés, long terme 11,4 % |

> Le GARCH est un appoint. Quand le script affiche « mal ajusté », on cite la
> volatilité historique et l'EWMA, et on dit pourquoi.

## 5. Lire un cône

Les fenêtres comptent des rendements, donc des séances d'échange. Une fenêtre
n'apparaît que si l'historique fait deux fois sa longueur.

| Lecture | Sens |
|---|---|
| rang > 75 % à 20 et 60 séances | volatilité récente haute pour ce titre |
| rang haut à 20, moyen à 252 | choc récent, pas encore un régime (voir `regime-detection`) |
| centile 5 à 0,0 % | titre figé des semaines entières : le titre sort de `d.univers()` |

Au 2026-09-25, BRVMC est au rang 99 % sur 20 séances (21,7 %) : la séance
récente est parmi les plus agitées depuis 2015.

## 6. Ce que la racine du temps cache

| Série | Vol. quotidienne annualisée | Vol. sur rendements mensuels |
|---|---|---|
| BRVMC depuis 2015 | 10,8 % | 14,7 % |
| SGBC depuis 2019 | 27,4 % | 23,2 % |
| ORAC depuis 2019 | 26,7 % | 22,3 % |

L'indice suit ses composants avec retard (autocorrélation positive) : sa
volatilité à un mois dépasse d'un tiers ce qu'annonce la quotidienne. Les
titres rebondissent d'une séance à l'autre : la quotidienne surestime. Pour un
risque à un mois ou plus, citer les deux.

## 7. Où sert la volatilité

| Besoin | Skill |
|---|---|
| taille de position inverse à la volatilité | `position-sizing` |
| régime de volatilité d'un indice | `regime-detection` |
| VaR, perte maximale, Sharpe | `d.mesures`, via `risk-management` et `portfolio-analytics` |
| volatilité d'un portefeuille simulé | `d.valeur_portefeuille()` puis `d.mesures.volatilite_annualisee` : skill `portfolio-analytics` |

Pas de stop à 2 ATR dans une stratégie : avec la limite de ±7,5 % par séance,
un stop glisse (brvm-quant, §3).

## 8. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| `rolling().std()` sans `ddof=0` | chiffre légèrement différent de BRVM app |
| racine de 365 | volatilité surestimée de 20 % |
| `fillna(0)` sur les rendements | volatilité trop basse sur les titres peu échangés |
| Garman-Klass ou Parkinson cité comme volatilité | le tiers ou 60 % du vrai chiffre |
| estimateur sur cours extrêmes avant 2019 | O = H = B = C : estimateur nul |
| GARCH sur rendements décimaux | optimiseur bloqué sur son point de départ, « convergé » quand même |
| GARCH cité quand le script dit « mal ajusté » | prévision fantaisiste (SNTS : 43 % à long terme contre 21 % observés) |
| volatilité d'un titre hors `d.univers()` | rendements nuls en masse (74 % pour ETIT) : calme apparent |
| volatilité annuelle de l'indice tirée de la quotidienne | risque sous-estimé d'un quart |

## 9. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/volatilite.py` | estimateurs, fenêtres, EWMA, cône, contrôle mensuel |
| `scripts/prevision_volatilite.py` | test ARCH, EWMA, GARCH(1,1), prévision par horizon |
| `references/estimateurs.md` | formules, tableaux mesurés, racine du temps |
