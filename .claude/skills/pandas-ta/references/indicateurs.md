# pandas-ta 0.4.71b0 sur la BRVM : appels, colonnes, amorçage

Mesures faites sur la base d'origine (chiffres indicatifs, brvm-quant §8)
sur SNTS, SGBC, ORAC et ETIT (520 séances d'échange). Depuis l'adaptation,
`scripts/comparer_application.py` compare aux `calculate_*` de utils.py de
BRVM app (TA-Lib) : tout concorde, RSI de Wilder compris depuis octobre 2026.

## 1. Appel, colonnes et défauts

Le défaut de pandas-ta n'est pas toujours le réglage par défaut des
fonctions de utils.py : toujours passer la longueur.

| Indicateur | Appel à utiliser | Colonnes rendues | Défaut pandas-ta | Réglage BRVM app |
|---|---|---|---|---|
| SMA | `sma(length=20)` | `SMA_20` | 10 | 20, 50, 200 |
| EMA | `ema(length=12)` | `EMA_12` | 10 | 12, 26 |
| RSI | `rsi(length=14)` | `RSI_14` | 14 | 14 |
| MACD | `macd(fast=12, slow=26, signal=9)` | `MACD_12_26_9`, `MACDh_…`, `MACDs_…` | 12, 26, 9 | 12, 26, 9 |
| stochastique | `stochastique(df)` du script | `STOCHk_14_3_3`, `STOCHd_14_3_3` | 14, 3, 3 (et `STOCHh`) | 14, 3, 3 |
| Williams %R | `willr(length=14)` + correction | `WILLR_14` | 14 | 14 |
| ROC | `roc(length=10)` | `ROC_10` | 10 | 10 |
| ADX | `adx(length=14)` | `ADX_14`, `ADXR_14_2`, `DMP_14`, `DMN_14` | 14 | 14 |
| Bollinger | `bbands(length=20, lower_std=2.0, upper_std=2.0, ddof=0)` | `BBL_20_2.0_2.0`, `BBM_…`, `BBU_…`, `BBB_…` (largeur en %), `BBP_…` (%B) | 5, et `ddof=1` | 20, 2, écart-type population |
| ATR | `atr(length=14)` | `ATRr_14` | 14, Wilder | 14, Wilder |
| NATR | `natr(length=14, mamode="rma")` | `NATR_14` | 14, **exponentiel** | 14, Wilder |
| CCI | `cci(df)` du script | `CCI_20` | 14, **formule fausse** | 20 |
| MFI | `mfi(df)` du script | `MFI_14` | 14, séance inchangée comptée en baisse | 14 |
| OBV | `obv()` | `OBV` | | cumul depuis la première séance |
| SuperTrend | `supertrend(length=10, multiplier=3.0)` | `SUPERT_…`, `SUPERTd_…` (+1, -1) | 7, 3.0 | absent de l'application |
| Keltner, Donchian | `kc(length=20)`, `donchian()` | `KCLe_20_2`…, `DCL_20_20`… | 20 | absents |

Changements depuis la version 0.3 que citent encore beaucoup d'exemples :
`ta.Strategy` devient `ta.Study`, `df.ta.strategy()` devient `df.ta.study()`,
et les colonnes de Bollinger portent deux écarts-types (`BBU_20_2.0_2.0` et non
`BBU_20_2.0`).

## 2. Amorçage : séances vides au début du calcul

| Indicateur | pandas-ta | Application | Identiques à partir de |
|---|---|---|---|
| SMA 20, Bollinger 20 | 19 | 19 | la première valeur |
| EMA 12 | 11 | 11 | la première valeur (amorce sur une moyenne simple des deux côtés) |
| MACD 12, 26, 9 | 33 | 33 | la première valeur |
| RSI 14 | 1 | 14 | 156 à 181 séances |
| ADX 14 | 13 | 27 | 191 à 231 séances |
| ATR 14, Williams %R 14 | 13 | 13 | la première valeur |
| stochastique 14, 3, 3 | 15 | 15 | la première valeur, avec la correction |
| MFI 14 | 14 | 14 | la première valeur, avec la correction |

Règle pratique : 520 séances, jamais moins de 250 pour un RSI ou un ADX
cité. Un titre plus jeune (SEMC, coté depuis le 2025-11-07) a un RSI encore
dans son amorçage.

## 3. Les corrections, en clair

Ce que fait pandas-ta 0.4.71b0 **sans TA-Lib** (`talib=False` ou autre
environnement). Avec TA-Lib, comme dans le `.venv` de l'app, CCI, MFI et
Bollinger sont ceux de TA-Lib, donc ceux de utils.py.

| Indicateur | Formule juste (celle du script) | Ce que fait pandas-ta 0.4.71b0 sans TA-Lib |
|---|---|---|
| CCI | `(tp - moyenne(tp)) / (0,015 × écart moyen absolu)`, 0 si l'écart est nul | `tp - moyenne(tp) / (0,015 × écart)` : division prioritaire, le résultat vaut à peu près le cours |
| MFI | flux positif si le prix typique monte, négatif s'il baisse, rien s'il est inchangé | inchangé compté en baisse : sur ETIT (179 séances inchangées sur 520), 6,7 contre 17,0 |
| stochastique | %K brut à 50 quand plus haut = plus bas sur 14 séances | %K brut à 0 (TA-Lib aussi) |
| Williams %R | -50 dans le même cas | NaN (TA-Lib aussi) |
| Bollinger | écart-type population (TA-Lib) | `ddof=1` par défaut |
| NATR | `100 × ATR / clôture`, ATR de Wilder | ATR recalculé en lissage exponentiel |
| RSI (stratégie RSI de l'app) | `strategies/signaux/rsi_retour_moyenne.rsi` : moyennes **simples** des hausses et des baisses (Cutler) ; `utils.calculate_rsi` suit Wilder | `ta.rsi` : lissage de Wilder ; SNTS 77,9 contre 82,6 en moyennes simples |

`tp` : prix typique, `(plus haut + plus bas + clôture) / 3`.

## 4. Seuils de lecture

Ce sont des conventions, pas des mesures sur la BRVM : un seuil qui porte une
décision se teste (skill `vectorbt`), puis se valide hors échantillon.

| Indicateur | Lecture usuelle |
|---|---|
| RSI | > 70 suracheté, < 30 survendu |
| stochastique %K | > 80, < 20 |
| Williams %R | > -20, < -80 |
| CCI | > 100, < -100 |
| ADX | > 25 tendance, < 20 pas de tendance |
| Bollinger %B | > 1 au-dessus de la bande haute, < 0 sous la bande basse |
| position face aux moyennes 50 et 200 (régime de marché) | méthode `mm_50_200_filtre` de l'app (`quant/regime.py`, exposée par `brvm-quant/scripts/regime.py`) : skill `regime-detection` |

## 5. Pièges qui ne dépendent pas du marché

| Piège | Contrôle |
|---|---|
| balayer RSI 2 à 50 et garder le meilleur | se limiter aux réglages de l'application et à deux ou trois voisins ; un résultat qui change d'un cran à l'autre est du bruit |
| trois oscillateurs de momentum ensemble (RSI, stochastique, Williams %R) | ils mesurent la même chose : une tendance, un momentum, une volatilité au plus |
| indicateur qui se réécrit (pivots, zigzag) | calculer sur les données jusqu'à J, puis jusqu'à J+100, et comparer les valeurs communes |
| nom de colonne supposé | `print([c for c in df.columns if c.startswith("BB")])` après le calcul |
| `df.ta.study()` sans `cores=0` | lance des processus parallèles sur un serveur qui est aussi la production |
