---
name: mean-reversion
description: >
  Charger brvm-quant d'abord. Tester si un cours ou l'écart d'un titre BRVM à
  sa référence (indice ou autre titre) revient à sa moyenne, sans vente à
  découvert : ADF, exposant de Hurst corrigé, ratio de variance de
  Lo-MacKinlay, demi-vie, processus d'Ornstein-Uhlenbeck, cointégration
  d'Engle-Granger et de Johansen en diagnostic, écart normé estimé sans
  regard vers l'avenir, balayage de l'univers. Remplace l'ancienne skill
  cointegration-analysis. À UTILISER dès qu'il s'agit de retour à la
  moyenne, de titre sous-évalué ou cher face à son indice ou son secteur, de
  cointégration, de trading de paires, de z-score, de demi-vie, ou de
  choisir quand acheter ou alléger une ligne.
---

# Tester un retour à la moyenne à la BRVM

> **À la BRVM, le retour à la moyenne s'exploite en acheteur seulement :
> acheter un titre de l'univers dont l'écart à une référence cointégrée est
> anormalement bas, ou alléger une ligne détenue devenue chère ; jamais de
> paire avec une jambe vendue.**

Les skills d'origine vendaient la jambe chère d'une paire, appliquaient le
Hurst aux cours (1,0 sur une marche aléatoire), codaient les seuils de l'ADF
en dur et estimaient la couverture sur tout l'échantillon, avenir compris.
Tout cela est corrigé ici. L'ancienne skill cointegration-analysis est fondue
dans celle-ci.

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, contraintes du marché
(vente à découvert interdite, exécution à J+1, titres figés).

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Scripts | `.claude/skills/mean-reversion/scripts/` |
| Tests | `statsmodels` (`adfuller`, `coint`, `coint_johansen`), installé |
| Formules, simulations, mesures | `references/tests_statistiques.md` |

## 1. Ce qui change par rapport aux skills d'origine

| Skill d'origine | Ici | Pourquoi |
|---|---|---|
| paire : acheter A, vendre B | acheter le titre sous-évalué, alléger s'il est détenu et cher | vente à découvert interdite |
| Hurst R/S sur les cours | différences décalées sur le log du niveau | le R/S sur cours donne 1,0 à une marche aléatoire |
| « H < 0,5 : retour à la moyenne » | seul H < 0,36 sort de la zone du hasard | une marche aléatoire de 1 000 points donne 0,36 à 0,58 |
| ADF à seuils codés en dur | `adfuller`, valeur p de MacKinnon, retards par AIC | valeur p en escalier, fausse |
| ratio de variance, variance de la statistique fausse | Lo-MacKinlay robuste | 3 % de rejets sur marche aléatoire au seuil de 5 % |
| demi-vie lue seule | lue seulement après un ADF significatif | une marche aléatoire donne une demi-vie finie 95 fois sur 100 |
| beta estimé sur tout l'échantillon | alpha et beta estimés sur les 504 séances précédentes | pas de regard vers l'avenir |
| cours bruts | cours corrigés des dividendes par défaut | un détachement de 8 à 12 % imite une sous-évaluation |
| n'importe quel titre | `d.univers()` seulement | un cours figé revient à lui-même |

## 2. Tester une série

```bash
.venv/Scripts/python -W ignore .claude/skills/mean-reversion/scripts/retour_moyenne.py SGBC --reference SIKATR --debut 2019-01-01
```

**Ce que ça fait :** prend le log du cours de SGBC (ou, avec `--reference`, le
log du rapport SGBC / SIKATR) sur les séances d'échange, corrigé des
dividendes, puis ADF, Hurst, ratio de variance à 2, 5, 10 et 20 séances,
demi-vie et paramètres d'Ornstein-Uhlenbeck, écart normé du jour sur une
fenêtre de deux demi-vies. Refuse un titre hors `d.univers()` (`--forcer`
pour voir l'artefact) ; `--brut` pour les cours non corrigés.

**Résultat observé le 2026-09-25 (extrait) :**

```
log(SGBC / SIKATR) : 1928 points du 2019-04-01 au 2026-09-24, cours corrigés des dividendes
1. ADF (constante, retards par AIC = 1) : statistique -3.35, seuil 5 % -2.86, p = 0.013
2. Hurst (différences décalées sur le niveau) : 0.42  (dans la zone du hasard, 0,36 à 0,58)
3. Ratio de variance (Lo-MacKinlay robuste) :
   q = 20 : 0.58  p = 0.003
4. Demi-vie AR(1) : 43 séances ; OU : theta 0.0159, moyenne 67.13, sigma 0.0166
5. Écart normé sur 87 séances : -0.70 au 2026-09-24
```

Sur le cours seul de SGBC, l'ADF donne p = 0,993 : c'est le **rapport** à la
référence qui revient, pas le cours.

## 3. Lire les tests

| Test | Retour à la moyenne établi si | Piège |
|---|---|---|
| ADF | p < 0,05 | **condition nécessaire** : sans elle, rien d'autre ne se lit |
| Hurst | H < 0,36 | entre 0,36 et 0,58, indiscernable du hasard |
| ratio de variance | VR < 1 et p < 0,05 aux horizons longs | à q = 2, il mesure le rebond d'une séance à l'autre, pas un retour vers un niveau |
| demi-vie | finie **et** ADF significatif | elle fixe la fenêtre (2 demi-vies) et la durée maximale de détention (3 demi-vies) |

SGBC seul : VR(2) = 0,83 avec p < 0,001, mais ADF p = 0,99. Le titre rebondit
d'une séance à l'autre sans revenir vers un niveau ; ce rebond ne couvre pas
les 2 % d'un aller-retour à `d.FRAIS_ALLER` (1 % par ordre).

## 4. L'écart d'un titre à sa référence

```bash
.venv/Scripts/python -W ignore .claude/skills/mean-reversion/scripts/ecart_reference.py SGBC --reference SIKATR
```

**Ce que ça fait :** Engle-Granger dans les deux sens, Johansen, beta et
demi-vie sur la période entière (diagnostic), puis l'écart normé du jour avec
alpha et beta estimés sur les 504 séances précédentes seulement. Ne donne un
signal que si les deux tests concluent à la cointégration.
`--estimation 250` pour une référence courte, `--brut` pour les cours bruts.

**Résultat observé le 2026-09-25 (extrait) :**

```
Engle-Granger : p = 0.018 (titre sur référence), 0.023 (sens inverse)
Johansen, trace pour r = 0 : 28.9 contre 15.5 à 95 % (une relation)
Sur toute la période : beta 1.09, demi-vie de l'écart 34 séances
>>> cointégrés à 5 % : l'écart a tendance à se refermer
Beta estimé sur les 504 séances précédentes : aujourd'hui 1.12, sur un an de 0.92 à 1.25
Écart normé au 2026-09-24 : -1.80
   pas de signal
```

| Écart normé, paire cointégrée | Lecture, en acheteur |
|---|---|
| sous -2 | titre sous-évalué face à sa référence : candidat à l'achat, ordre en J+1 un jour d'échange |
| au-dessus de +2 | titre cher : alléger s'il est détenu ; on ne vend jamais la référence |
| entre les deux | pas de signal |

SNTS contre BRVMC : Engle-Granger p = 0,62, Johansen conclut à une relation.
Le script répond « les deux tests se contredisent : PAS de conclusion », et
l'écart normé de +5,18 n'est pas un signal.

## 5. Balayer l'univers

```bash
.venv/Scripts/python -W ignore .claude/skills/mean-reversion/scripts/ecart_reference.py --scanner --reference SIKATR
```

**Ce que ça fait :** pour chaque titre de `d.univers()` assez long, valeur p
d'Engle-Granger, beta, demi-vie et écart normé du jour ; ne liste que les
p < 0,10. Engle-Granger seul : confirmer chaque candidat par la commande du §4.

**Résultat observé le 2026-10-02, données jusqu'au 2026-10-01 (extrait) :**

```
39 titres de l'univers contre SIKATR, depuis 2019-01-01
Au seuil de 5 %, le hasard seul en déclare environ 2 cointégrés.
titre        p EG   beta  demi-vie  écart normé
TTLC.ci     0.016   0.75        31        +0.14
ABJC.ci     0.017   0.73        44        -1.13
SGBC.ci     0.022   1.09        35        -2.13
SDCC.ci     0.034   0.99        33        +0.61
BOABF.bf    0.041   0.76        48        +0.02
```

Cinq titres sur 39 à 5 %, dont deux sont attendus du seul hasard. **Un titre
sorti d'un balayage n'est qu'un candidat** : le confirmer sur une autre
période avant d'en parler.

## 6. Choisir la référence

| Référence | Usage | Précaution |
|---|---|---|
| SIKATR | rendement total depuis 2019-03 : cohérente avec des cours corrigés des dividendes | une séance de retard au 2026-09-25 |
| BRVMC | seul historique long (2008) | indice de prix : l'écart dérive du rendement en dividende |
| BRVM30, BRVMPR | depuis 2023 | moins de 1 000 points |
| `BRVM-*` sectoriels | écart au secteur | 449 points : `--estimation 250`, test de faible puissance |
| un autre titre | deux titres du même secteur | les deux doivent être dans l'univers |

Une référence qui contient le titre crée une relation en partie mécanique
(SNTS et ORAC dans BRVMC et BRVM-TEL).

## 7. Avant d'en faire une règle

Ni `retour_moyenne.py` ni `ecart_reference.py` ne testent une stratégie. Pour
passer d'un écart normé à une règle :

| Étape | Skill |
|---|---|
| entrée sous -2, exécution à J+1 un jour d'échange, sortie à 0 ou après 3 demi-vies | `strategy-framework` |
| frais à 0,5 %, 1 % et 1,5 % l'aller ; comparaison à l'achat-conservation | `vectorbt` |
| alpha, beta et seuils choisis hors de la période testée | `walk-forward-validation` |
| taille de la ligne face au volume médian | `position-sizing` |

Un écart qui se referme en 30 à 45 séances doit rapporter plus de 2 % pour
couvrir un aller-retour. Moins de 30 opérations : pas une preuve (brvm-quant, §7).

## 8. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| vendre la jambe chère d'une paire | stratégie impossible : vente à découvert interdite |
| Hurst R/S sur les cours | 1,0 sur une marche aléatoire : tout paraît « en tendance » |
| « H < 0,5 donc retour à la moyenne » | une marche aléatoire sur deux passe le seuil |
| demi-vie citée sans ADF significatif | une demi-vie « trouvée » sur 95 % des marches aléatoires |
| beta estimé sur toute la période puis testé dessus | écart qui se referme par construction : performance fictive |
| cours bruts autour d'un détachement | titre faussement sous-évalué de 8 à 12 % |
| titre hors `d.univers()` | cours figé qui « revient » à lui-même |
| test sur les rendements au lieu du niveau | stationnaire par construction : tout réussit |
| candidat d'un balayage présenté comme cointégré | 5 % de faux positifs : 2 sur 39 attendus |
| écart normé lu quand Engle-Granger et Johansen se contredisent | signal sur une relation qui n'est pas établie |

## 9. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/retour_moyenne.py` | ADF, Hurst, ratio de variance, demi-vie, OU, écart normé d'une série |
| `scripts/ecart_reference.py` | cointégration titre / référence, écart normé sans regard vers l'avenir, balayage |
| `references/tests_statistiques.md` | formules, simulations, mesures sur la cote, choix de la référence |
