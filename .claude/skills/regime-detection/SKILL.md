---
name: regime-detection
description: >
  Charger brvm-quant d'abord. Dire dans quel régime se trouve un indice ou un
  titre BRVM avec la méthode de l'app `mm_50_200_filtre` (moyennes 50 et 200
  filtrées par une bande de 1 % et 3 séances de confirmation, six régimes :
  Strong Bull, Correction, Transition haussière, Transition baissière, Rebond,
  Strong Bear ; définie dans quant/regime.py et exposée par
  brvm-quant/scripts/regime.py), avec la participation MM200 ; en lire
  l'historique, la durée des épisodes et le rendement qui a suivi ; et étudier
  les régimes de volatilité par modèle de Markov caché (statsmodels). À
  UTILISER dès qu'on parle de régime, de tendance de fond, de marché haussier
  ou baissier, de filtre de marché pour une stratégie, ou d'une nouvelle
  méthode de régime à proposer.
---

# Lire le régime de marché

> **Le régime se lit avec la méthode active, `mm_50_200_filtre`, celle de la
> page Overview de l'app. Elle est définie une seule fois dans `quant/regime.py`
> et exposée aux skills par `brvm-quant/scripts/regime.py`. Toute autre méthode
> reste une étude tant que l'utilisateur ne l'a pas adoptée dans l'app.**

Les skills d'origine proposaient ATR, ADX et régimes de jetons. Une méthode
active existe déjà : une skill ne lui crée pas de concurrent (brvm-quant, §5).

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, contraintes du marché.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Scripts | `.claude/skills/regime-detection/scripts/` |
| Règle de classement et méthode active | `brvm-quant/scripts/regime.py` (`classer`, `REGIMES`, `METHODE_ACTIVE`, `participation`), qui importe `quant/regime.py` de l'app ; importée, jamais recopiée |
| Détail des méthodes et références | `references/methodes.md` ; références complètes : `docs/regime_references.md` |

## 1. La méthode de l'app : `mm_50_200_filtre`

Trois comparaisons, chacune **filtrée** : l'état ne bascule que si l'écart
dépasse 1 % pendant 3 séances consécutives ; sinon, l'état précédent est
conservé (bande de 1 % de Brock, Lakonishok et LeBaron, 1992).

| Camp (prix vs MM200) | MM50 vs MM200 | Prix vs MM50 | Régime |
|---|---|---|---|
| BULL | au-dessus | au-dessus | Strong Bull |
| BULL | au-dessus | en dessous | Correction |
| BULL | en dessous | indifférent | Transition haussière |
| BEAR | au-dessus | indifférent | Transition baissière |
| BEAR | en dessous | au-dessus | Rebond |
| BEAR | en dessous | en dessous | Strong Bear |

« Indéterminé » tant que la MM200 manque : jamais de classement sur une
moyenne incomplète. **Participation MM200** : part des titres cotés depuis au
moins 200 séances au-dessus de leur propre MM200. Elle est **large** à partir
de 60 % et **faible** à 40 % ou moins. Elle dit si la tendance de l'indice
(pondéré par les capitalisations) est partagée par les titres.

### Étape 1 : le régime de tous les indices

```bash
.venv/Scripts/python -W ignore .claude/skills/regime-detection/scripts/regime_moyennes.py
```

**Ce que ça fait :** lit la méthode active, classe chaque indice de
`data/indices` (CAPIBRVM exclu : c'est une capitalisation) à sa dernière date,
puis donne la participation MM200 du jour.

**Résultat observé (données au 2026-09-28, extrait) :**

```
Méthode active (brvm-quant/scripts/regime.py -> quant/regime.py) : mm_50_200_filtre, MM50/MM200, bande 1%, confirmation 3 séances
indice    points       date    dernier       MM50      MM200  régime
BRVM-CB      450 2026-09-28     268.66     282.20     267.79  Correction
BRVM-TEL     450 2026-09-28     149.05     129.16     108.81  Strong Bull
BRVMC       4781 2026-09-28     545.41     517.53     432.95  Strong Bull
SIKAIDX     2466 2026-09-28     147.14     147.81     126.16  Correction
Participation MM200 au 2026-09-28 : 70 % des titres (large ; large ≥ 60 %, faible ≤ 40 %)
```

### Étape 2 : l'historique d'un indice ou d'un titre

```bash
.venv/Scripts/python -W ignore .claude/skills/regime-detection/scripts/regime_moyennes.py BRVMC
```

**Ce que ça fait :** classe chaque séance, puis donne par régime la part du
temps, le nombre d'épisodes, leur durée médiane, et le rendement des 20
séances suivantes **mesuré à partir de la clôture de J+1**.

**Résultat observé (données au 2026-09-28) :**

```
Aujourd'hui : Strong Bull (P > MM200 ; MM50 > MM200 ; P > MM50), depuis le 2026-05-19 (95 séances)
régime                 temps  épisodes durée méd.   rdt 20 séances  positif
Strong Bull              42%        16         86            2.07%      73%
Correction               13%        16         43            0.38%      58%
Transition haussière      3%         7         26           -0.43%      46%
Transition baissière      4%         7         18           -0.91%      48%
Rebond                    9%        17         22           -0.63%      41%
Strong Bear              29%        16         74           -0.95%      38%
ensemble                100%        79                       0.53%      56%
4.3 changements de régime par an.
```

Pour un titre (`SNTS`), les moyennes portent sur ses séances d'échange. Un
titre hors `d.univers()` a des moyennes faites de cours figés : son régime ne
dit rien.

> Les régimes durent maintenant des semaines (médiane de 18 à 86 séances sur
> BRVMC), contre 2 à 7 séances avec l'ancienne règle `mm_20_50_200` (8 états,
> sans filtre), qui changeait 37 fois par an. Les transitions restent rares et
> sans direction nette.

## 2. Ce que les indices permettent

| Indices | Régime connu depuis | Usage |
|---|---|---|
| BRVMC | 2008-10-16 | référence, seul historique long |
| SIKAIDX, SIKATR | 2017-10, 2020-01 | contrôle |
| BRVM30, BRVMPR, BRVMPA | 2023-10 | moins de trois ans de régime |
| `BRVM-*` sectoriels | 2025-10 | **moins d'un an** : régime du jour lisible, historique sans valeur statistique |

## 3. Méthode d'étude : le modèle de Markov caché

```bash
.venv/Scripts/python -W ignore .claude/skills/regime-detection/scripts/regime_hmm.py BRVMC --debut 2010-01-01
```

**Ce que ça fait :** ajuste un modèle de Markov gaussien à 2 états
(`--etats 3` possible) sur les rendements en pourcentage, avec une moyenne et une
variance propres à chaque état (`MarkovRegression` de statsmodels, 10 départs ;
hmmlearn ne s'installe pas sous le Python 3.14 de l'app). Range les états par
volatilité, donne l'état du jour **filtré** (sans avenir) et **lissé** (avec),
puis le croise avec le camp de la méthode de l'app. Refuse une série de moins de
500 rendements. Compter environ une minute.

**Résultat observé (données au 2026-09-28, extrait) :**

```
État du 2026-09-28 : filtré « agité » (probabilité 79%), lissé « agité »
Jours où filtré et lissé divergent : 5.6% (ce que la lecture lissée doit à l'avenir)
camp MM200  BEAR  BULL  indéterminé
agité       0.41  0.54         0.06
calme       0.36  0.60         0.04
```

| Ce que le HMM apporte | Ce qu'il ne fait pas |
|---|---|
| un régime de **volatilité** (calme ou agité), complémentaire du camp | une tendance : l'état agité tombe 54 % du temps en camp BULL, 41 % en BEAR |
| une durée attendue par état | un résultat stable : les étiquettes et paramètres bougent d'une estimation à l'autre |

> Le HMM **ne devient pas** la méthode active sans décision de
> l'utilisateur. Si elle est prise, elle s'ajoute dans l'app (`quant/regime.py`)
> puis dans `brvm-quant/scripts/regime.py`. La skill propose, elle n'écrit pas.

## 4. Du régime à la décision

En acheteur seulement : « sortir » veut dire alléger une position détenue.
Aucune de ces lectures n'est une règle éprouvée ; chacune se teste avec
`vectorbt` puis `walk-forward-validation` avant d'être proposée.

| Lecture | Usage à tester |
|---|---|
| camp BEAR sur BRVMC (Transition baissière, Rebond, Strong Bear) | ne pas renforcer ; alléger se décide titre par titre |
| Strong Bull, participation large | laisser courir les positions |
| Correction | repli dans une tendance haussière : historiquement suivi d'une hausse à 60 séances en moyenne |
| Rebond | remontée dans une tendance baissière : historiquement suivi d'une baisse à 60 séances en moyenne |
| Transition haussière ou baissière | retournement non confirmé : attendre la confirmation |
| régime haussier, participation faible | hausse étroite, portée par quelques grosses capitalisations |
| état agité ou rang de volatilité > 75 % | réduire la taille des nouvelles positions |

## 5. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| recoder la règle des MM au lieu d'importer `regime.py` | deux régimes qui divergent de la page Overview |
| classer séance par séance sans le filtre (bande, confirmation) | l'ancien comportement : un régime qui change presque chaque jour |
| inventer une méthode et la présenter comme « le régime » | deux vérités pour la même question |
| probabilités lissées (`smoothed_marginal_probabilities`) dans un test | l'état du jour connaît l'avenir (5 à 17 % des jours changent) |
| HMM sur un indice sectoriel | moins de 450 rendements : refusé par le script, et à raison |
| historique de régime sur BRVM30 cité comme preuve | ~37 fenêtres indépendantes de 20 séances |
| ATR ou ADX sur des séances figées ou avant 2019 | plus haut = plus bas : indicateur nul ou faux |
| rendement suivant mesuré dès la clôture du signal | performance gonflée : l'exécution se fait en J+1 |
| résultat écrit dans `data/` | interdit : les skills lisent, l'utilisateur décide |

## 6. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/regime_moyennes.py` | méthode de l'app : tableau des indices et participation, historique d'une série |
| `scripts/regime_hmm.py` | étude HMM : états, transitions, filtré contre lissé, croisement |
| `references/methodes.md` | règle exacte, profondeur des indices, HMM, autres approches, références |
