---
name: pandas-ta
description: >
  Charger brvm-quant d'abord. Calculer des indicateurs techniques (moyennes
  mobiles, RSI, MACD, stochastique, ADX, Bollinger, ATR, CCI, MFI, OBV…) sur
  des actions ou des indices BRVM avec pandas-ta 0.4, comparés aux fonctions
  `calculate_*` de utils.py de BRVM app (page Analyse technique) :
  lesquels concordent (TA-Lib des deux côtés, RSI de Wilder compris), pourquoi
  le RSI de la stratégie « RSI : retour à la moyenne » diffère (moyennes simples),
  quelles corrections garder sur un cours immobile
  (stochastique, Williams %R, CCI, MFI), et ce que deviennent ATR et
  Bollinger sur un titre figé. À UTILISER dès qu'il faut un indicateur
  technique, un balayage de la cote par indicateur, une variable technique
  pour un modèle, ou expliquer un écart avec la page de l'app.
---

# Calculer des indicateurs techniques avec pandas-ta

> **On calcule sur les seules séances d'échange, sur 520 séances. pandas-ta,
> adossé à TA-Lib, rend alors le chiffre des fonctions de BRVM app, RSI de
> Wilder compris (depuis octobre 2026 ; avant, l'app le calculait par moyennes
> simples, ce que garde la stratégie « RSI : retour à la moyenne »).**

La skill d'origine visait des cotations continues et des réglages courts.
BRVM app calcule déjà ses indicateurs (`utils.py`, `calculate_*`, TA-Lib
quand il est installé) : un chiffre de cette skill qui s'en écarte sans
raison est un chiffre faux.

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, contraintes du marché.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Version | pandas-ta **0.4.71b0** (installé `--no-deps`) : `ta.Study` (plus de `ta.Strategy`), noms de colonnes à double écart-type (`BBU_20_2.0_2.0`) |
| TA-Lib | installé dans le `.venv` de l'app : pandas-ta le **délègue** par défaut (`talib=True`), comme `utils.py` |
| Scripts | `.claude/skills/pandas-ta/scripts/` |
| Détail par indicateur | `references/indicateurs.md` |

## 1. Un indicateur en quatre lignes

```python
b = d.ohlcv("SNTS", calendrier=False).tail(520)          # séances d'échange seulement
x = b.rename(columns={"ouverture": "open", "plus_haut": "high", "plus_bas": "low",
                      "cloture": "close", "volume_titres": "volume"})
x.ta.rsi(length=14).iloc[-1]                             # 77,9 (Wilder) ; la page de l'app affiche 82,6
```

| Choix | Pourquoi |
|---|---|
| `calendrier=False` | une séance sans échange reportée est une bougie plate inventée |
| `.tail(520)` | profondeur suffisante pour que le point de départ ne pèse plus (RSI, ADX, EMA) |
| `volume_titres` | volume en titres, comme l'app ; `volume_fcfa` pour une liquidité |

La page Analyse technique calcule, elle aussi, sur les seules séances où le
titre a coté (`quant/technique.bougies`, puis semaine ou mois par
regroupement) : mêmes entrées, mêmes chiffres. Jusqu'en octobre 2026, elle
partait des jours ouvrés de `utils.load_data()`, cours reportés jusqu'à 5 jours
sans échange : sur UNLC (41 % de séances sans échange depuis 2023), son RSI
valait alors 40,5 contre 38,4 sur les seules séances d'échange.

## 2. Le tableau d'un titre

```bash
.venv/Scripts/python -W ignore .claude/skills/pandas-ta/scripts/calculer_indicateurs.py SNTS
```

**Ce que ça fait :** calcule SMA 20, 50, 200 ; EMA 12, 26 ; RSI 14 ; MACD 12,
26, 9 ; stochastique 14, 3, 3 ; ADX 14 ; Bollinger 20, 2 ; ATR et NATR 14 ;
CCI 20 ; MFI 14 ; OBV, et donne la lecture usuelle de chacun. Avertit si plus
de la moitié des 20 dernières bougies sont plates.

**Résultat observé (données au 2026-07-14) :**

```
SNTS : 520 séances d'échange, du 2024-07-12 au 2026-07-14, clôture 31,505 FCFA
  SMA 200                    27,428   cours +14.9%
  RSI 14                       77.9   suracheté (> 70)
  ADX 14                       36.5   tendance marquée (> 25)
  ATR 14                 311.9 FCFA   NATR 0.99 %
```

Toute la cote, une ligne par titre, triée par RSI :

```bash
.venv/Scripts/python -W ignore .claude/skills/pandas-ta/scripts/calculer_indicateurs.py --univers
```

## 3. Même chiffre que l'application, ou pas

```bash
.venv/Scripts/python -W ignore .claude/skills/pandas-ta/scripts/comparer_application.py SNTS SGBC ORAC ETIT
```

**Ce que ça fait :** appelle les fonctions `calculate_*` de `utils.py` de
BRVM app et pandas-ta sur les mêmes 520 séances, et rend, par indicateur,
les deux dernières valeurs, l'écart maximal sur 250 séances et un verdict.
L'écart dû à l'entrée (jours reportés de la page, §1) est ainsi mis à part.

**Résultat observé (données au 2026-07-14, SNTS et ETIT) :**

| Indicateur | Appel pandas-ta | Verdict |
|---|---|---|
| SMA, ROC, ATR, ADX, OBV, Bollinger, CCI, MFI | `sma`, `roc`, `atr`, `adx`, `obv`, `bbands`, `cci`, `mfi` | identique (TA-Lib des deux côtés) |
| EMA 12, MACD | `ema`, `macd` | identique après l'amorçage (47 à 203 séances) : l'app part de la première valeur, TA-Lib d'une moyenne simple |
| stochastique 14, 3, 3, Williams %R 14 | `stoch`, `willr` | identique ; les versions corrigées du script diffèrent sur un titre figé (ETIT), à dessein (§4) |
| RSI 14 | `rsi(length=14)` | identique depuis octobre 2026 : `calculate_rsi` suit Wilder (TA-Lib, ou le même lissage en pandas). La stratégie « RSI : retour à la moyenne » garde des moyennes simples (Cutler) : SNTS 82,6 contre 77,9 au 14/07/2026 |

Le RSI qu'affiche l'app (`utils.calculate_rsi`) est le RSI standard de Wilder,
comme `ta.rsi` ; celui de la stratégie RSI est sa variante à moyennes simples.
Dire lequel. `mamode="sma"` n'a pas d'effet
sur `ta.rsi` en 0.4.71b0.

Sans TA-Lib (`talib=False`, ou un autre environnement), pandas-ta revient à
ses propres formules : `ta.cci` y est faux (parenthèses oubliées : SNTS
40 482 contre 128) et `ta.mfi` compte une séance sans variation comme une
baisse. Les fonctions `cci()` et `mfi()` du script restent justes dans les
deux cas.

## 4. Titres figés et jours sans échange

| Situation | Effet mesuré | Que faire |
|---|---|---|
| calcul sur `d.ohlcv(code)` avec calendrier | UNLC depuis 2023 : NATR médian 0,91 % au lieu de 2,45 %, bandes de largeur nulle 16 % du temps au lieu de 2 % | toujours `calendrier=False` |
| titre figé (ETIT : 63 % de bougies plates depuis 2023) | fenêtres de 20 clôtures identiques : les bandes se confondent avec le cours et %B ne mesure que du bruit d'arrondi ; l'ATR tombe à 0 | ignorer ATR, Bollinger, stochastique et Williams %R quand `plates_20` dépasse 0,5 |
| fenêtre de 14 séances sans écart de cours | TA-Lib et pandas-ta : 0 (stochastique, lu « survendu »), NaN (Williams %R) | les fonctions corrigées du script (50 et -50) ; ne jamais remplir ces NaN par 0 |
| pas de cotation continue | `ta.vwap` n'a pas de sens sur des barres quotidiennes | cours moyen de séance : skill `ohlcv-processing`, référence, section 8 |
| titre de moins de 200 séances (SEMC) | pandas-ta n'écrit pas la colonne `SMA_200` | le script l'ajoute vide |

## 5. Plusieurs indicateurs d'un coup

```python
etude = ta.Study(name="fiche", ta=[
    {"kind": "rsi", "length": 14},
    {"kind": "bbands", "length": 20, "lower_std": 2.0, "upper_std": 2.0, "ddof": 0},
    {"kind": "natr", "length": 14, "mamode": "rma"},
])
x.ta.study(etude, cores=0)        # cores=0 : pas de processus parallèles
```

L'étude complète est `ETUDE` dans `scripts/calculer_indicateurs.py`,
importable avec `indicateurs(code)`.

## 6. D'une lecture à un signal

Un RSI sous 30 est une lecture, pas un ordre. Pour en faire une stratégie :

```python
rsi = x.ta.rsi(length=14)
entree = (rsi < 30) & (rsi.shift(1) >= 30)                  # constaté à la clôture de J
entree = entree.reindex(d.seances(x.index[0]), fill_value=False)
execution = entree.shift(1, fill_value=False) & d.echanges("SNTS").iloc[:, 0].reindex(entree.index, fill_value=False)
```

Acheteur seulement, exécution en J+1 un jour d'échange, puis test dans
`vectorbt` et validation dans `walk-forward-validation`. Les seuils usuels
(70, 30, 25, 80, 20) ne sont pas calibrés pour la BRVM : les tester, ne pas les
affirmer.

## 7. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| comparer le RSI de pandas-ta à celui de la page sans le dire | deux RSI pour le même jour (SNTS : 77,9 et 82,6) |
| `ta.cci()` ou `ta.mfi()` sans TA-Lib | un CCI qui vaut à peu près le cours ; un MFI tiré vers le bas |
| `ta.stoch()` sur un titre figé | %K à 0, lu « survendu », sur des semaines sans un échange de prix |
| calcul sur 60 séances | RSI et ADX encore dans leur amorçage |
| calcul sur le calendrier complet | volatilité écrasée par des bougies plates inventées |
| %B ou ATR lu sur un titre figé | un signal tiré du bruit d'arrondi |
| `ta.Strategy` d'un exemple ancien | `AttributeError` : c'est `ta.Study` depuis 0.4 |
| exécuter au cours du signal | performance impossible à reproduire (brvm-quant §3) |

## 8. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/calculer_indicateurs.py` | étude complète ; CCI, MFI, stochastique et Williams %R corrigés ; `--univers` |
| `scripts/comparer_application.py` | pandas-ta face aux `calculate_*` de utils.py, indicateur par indicateur |
| `references/indicateurs.md` | réglages, colonnes, écarts par indicateur |
