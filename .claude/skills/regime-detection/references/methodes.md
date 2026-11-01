# Méthodes de régime : la règle maison, le HMM, les autres

## 1. La méthode active : `mm_50_200_filtre`

Source : `quant/regime.py` de l'app (page Overview), exposé aux skills par
`brvm-quant/scripts/regime.py` (`classer`, `REGIMES`, `participation`). La méthode
active `METHODE_ACTIVE` est `mm_50_200_filtre`, avec `methode = moyennes_filtrees`
et `parametres = {mm_moyen: 50, mm_long: 200, bande: 0.01, confirmation: 3}`.
Elle remplace le 29/09/2026 l'ancienne règle `mm_20_50_200`, qui classait l'ordre
exact du prix, de la MM20, de la MM50 et de la MM200 en 8 états. Sur BRVMC, cette
ancienne règle changeait 37 fois par an, et la moitié des régimes ne duraient
qu'une ou deux séances.

Trois comparaisons, chacune filtrée (fonction `au_dessus` de `quant/regime.py`) :

| Comparaison | Rôle |
|---|---|
| prix vs MM200 | **camp** : BULL au-dessus, BEAR au-dessous |
| MM50 vs MM200 | structure : moyennes alignées ou non |
| prix vs MM50 | court terme |

| Code | Libellé | Camp | Forme | Couleur (app) |
|---|---|---|---|---|
| `strong_bull` | Strong Bull | bull | P > MM200 ; MM50 > MM200 ; P > MM50 | vert |
| `correction` | Correction | bull | P > MM200 ; MM50 > MM200 ; P < MM50 | ambre |
| `transition_haussiere` | Transition haussière | bull | P > MM200 ; MM50 < MM200 | bleu |
| `transition_baissiere` | Transition baissière | bear | P < MM200 ; MM50 > MM200 | violet |
| `rebond` | Rebond | bear | P < MM200 ; MM50 < MM200 ; P > MM50 | orange |
| `strong_bear` | Strong Bear | bear | P < MM200 ; MM50 < MM200 ; P < MM50 | rouge |
| `indetermine` | Indéterminé | aucun | MM200 incomplète | neutre |

Règles de calcul :

| Point | Règle |
|---|---|
| moyenne | arithmétique simple sur les N dernières séances publiées (`rolling(N).mean()`), NaN tant que la fenêtre n'est pas pleine |
| filtre | un état ne bascule que si l'écart dépasse la bande (1 %) pendant `confirmation` (3) séances consécutives ; sinon l'état précédent est conservé |
| état de départ | position brute à la première séance calculable ; ensuite, seules les bascules confirmées comptent |
| participation MM200 | % des titres cotés depuis au moins 200 séances dont le cours dépasse leur MM200 ; large ≥ 60 %, faible ≤ 40 %, mitigée entre les deux |
| CAPIBRVM | exclu : capitalisation, pas un indice |
| stockage | aucun : recalculé à chaque lancement depuis `data/indices` et `data/actions` |

Mesuré sur BRVMC (2008-10 au 2026-09) : 4,3 changements de régime par an.
Après un Strong Bull, le rendement moyen à 20 séances (exécution J+1) est de
+2,1 %, positif dans 73 % des cas. Après un Strong Bear, il est de −1,0 %,
positif dans 38 % des cas.

Profondeur utile (MM200 disponible à partir du 200e point) :

| Indices | Premier point | Régime connu depuis |
|---|---|---|
| BRVMC | 2008-01-02 | 2008-10-16 |
| SIKAIDX, SIKATR | 2017-01, 2019-03 | 2017-10 et 2020-01 |
| BRVM30, BRVMPR, BRVMPA | 2023-01 | 2023-10 |
| `BRVM-*` sectoriels | 2025-01-02 | 2025-10-13, soit moins d'un an de régime |

**Ajouter ou changer une méthode** : dans l'app (`quant/regime.py`), puis dans
`METHODE_ACTIVE` de `brvm-quant/scripts/regime.py`. C'est une décision de
l'utilisateur, jamais d'une skill (brvm-quant, §5).

**Références** (détail dans `docs/regime_references.md` de l'app) :
- Brock, Lakonishok et LeBaron (1992), *Journal of Finance* 47(5) : moyennes 50 et 200 jours, bande de 1 %.
- Siegel (1994) ; Faber (2007), *Journal of Wealth Management* 9(4) : filtre de la moyenne 200 jours ou 10 mois.
- Zakamulin (2017), *Market Timing with Moving Averages* : synthèse des règles de moyennes mobiles.
- Moskowitz, Ooi et Pedersen (2012), *Journal of Financial Economics* 104(2) : persistance des tendances.
- Weinstein (1988) et Minervini (2013) : découpage en phases, chez les praticiens.
- Zweig (1986) : participation des titres.
- Hamilton (1989), *Econometrica* 57(2) ; Maheu et McCurdy (2000) ; Pagan et Sossounov (2003) ; Lunde et Timmermann (2004) : datation statistique des marchés haussiers et baissiers.

## 2. Le modèle de Markov caché (étude)

Les rendements quotidiens sont tirés d'une loi normale dont la moyenne et la
variance dépendent d'un état caché ; l'état suit une chaîne de Markov de
matrice de transition A. Estimation par maximum de vraisemblance
(`statsmodels` `MarkovRegression`, `switching_variance=True` ; hmmlearn ne
s'installe pas sous Python 3.14).

| Point | Traitement dans `scripts/regime_hmm.py` |
|---|---|
| échelle | rendements en pourcentage |
| initialisation | 10 départs aléatoires (`search_reps`), la meilleure vraisemblance |
| étiquettes | arbitraires : états rangés par volatilité croissante, puis nommés |
| durée attendue d'un état | 1 / (1 - a_ii) séances |
| état du jour | **filtré** : `filtered_marginal_probabilities`, récurrence avant, alpha_t = (alpha_{t-1} A) * f(r_t), normalisé |
| `smoothed_marginal_probabilities` | **lissées** : utilisent toute la série, avenir compris |
| minimum | 500 rendements : BRVMC, SIKAIDX, SIKATR ; pas les sectoriels |

Mesuré sur BRVMC du 2010-01-05 au 2026-09-25 (4 276 rendements) :

| Modèle | États (vol. annuelle, temps) | Filtré et lissé divergent |
|---|---|---|
| 2 états | calme 7,5 %, 88 % ; agité 21,1 %, 12 % | 5,6 % des jours |
| 3 états | calme 5,2 %, 31 % ; intermédiaire 10,3 %, 64 % ; agité 26,4 %, 5 % | 16,7 % des jours |

Le HMM sépare des niveaux de **volatilité**, pas une tendance : l'état agité
tombe à peu près autant en camp BULL qu'en camp BEAR de la méthode de l'app (54 %
et 41 % des jours à deux états, au 2026-09-28). Les deux méthodes se complètent : tendance par
les moyennes, agitation par le HMM ou par le cône de `volatility-modeling`.

Limites : paramètres estimés sur toute la période (fuite), loi normale alors
que la limite de ±7,5 % tronque les chocs, instabilité des étiquettes d'une
estimation à l'autre, plus de trois états non identifiables sur ces données.

## 3. Les autres approches des skills d'origine

| Approche | Verdict ici |
|---|---|
| percentile d'ATR, ADX | reposent sur plus haut et plus bas : inexistants avant 2019, nuls sur 29 % des séances depuis 2023 ; les indices n'en ont pas |
| largeur des bandes de Bollinger | clôture seule : acceptable, mais revient au rang de volatilité du cône (`volatility-modeling`) |
| exposant de Hurst glissant sur 100 points | trop bruité ; le calcul correct est dans `mean-reversion` |
| CUSUM sur les rendements | détection de rupture possible en étude ; seuils à calibrer, rien de mesuré ici |
| régimes de « micro-structure » d'un lancement de jeton | sans objet |

## 4. Du régime à la décision, en acheteur seulement

Aucune de ces lectures n'a été testée comme règle d'investissement. Avant d'en
faire une, la passer par `vectorbt` puis `walk-forward-validation`, exécution
à J+1.

| Lecture | Usage possible, à tester |
|---|---|
| camp BEAR sur BRVMC | ne pas renforcer les positions ; les allègements se décident titre par titre |
| Strong Bull, participation large | laisser courir les positions détenues |
| Correction | repli dans une tendance haussière, historiquement suivi d'une hausse à 60 séances en moyenne |
| Rebond | remontée dans une tendance baissière, historiquement suivie d'une baisse à 60 séances en moyenne |
| Transition haussière ou baissière | retournement non confirmé : attendre la confirmation |
| état agité (HMM) ou rang de volatilité > 75 % | réduire la taille des nouvelles positions (`position-sizing`) |
