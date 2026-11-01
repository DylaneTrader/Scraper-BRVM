# Variables, fuites et taille d'échantillon

Mesures faites le 2026-09-25 sur la base d'origine (chiffres indicatifs, brvm-quant §8). `p` : dernier cours connu
(`d.cours()`), `r` : rendement entre séances d'échange (`d.rendements()`, NaN
sans échange), `e` : échange du jour (`d.echanges()`), `v` : volume en FCFA
(`d.volumes()`), `I` : BRVMC. Toutes les fenêtres sont en séances.

## 1. Formules

| Variable | Formule | Remarque |
|---|---|---|
| `mom_n` | `p / p.shift(n) - 1`, n = 5, 20, 60, 120 | |
| `mom_252_21` | `p.shift(21) / p.shift(252) - 1` | un an sans le dernier mois |
| `perte_252` | `p / max(p, 252) - 1` | distance au plus haut d'un an |
| `vol_n` | `r.rolling(n).std(ddof=0) × √252` | convention de `d.mesures`, n = 20, 60 |
| `part_echange_60` | moyenne de `e` sur 60 | sert aussi de filtre d'univers à la date |
| `seances_sans_echange` | séances depuis le dernier échange | |
| `log_volume_60` | `log10(médiane(v, 60) + 1)` | taille de marché du titre |
| `volume_20_120` | `log((moyenne(v, 20) + 1) / (moyenne(v, 120) + 1))` | regain ou tarissement |
| `amihud_60` | moyenne sur 60 de `|r| / v` × 10⁹ | variation par milliard de FCFA échangé |
| `rsi_14`, `adx_14`, `natr_14` | skill pandas-ta, réglages de l'application | calculés sur les séances d'échange, puis reportés |
| `macd_h_rel` | histogramme MACD / clôture | comparable d'un titre à l'autre |
| `ecart_mm50`, `ecart_mm200` | clôture / SMA - 1 | |
| `plates_20` | part de bougies plates sur 20 | fiabilité des variables de volatilité |
| `mom_indice_20` | `I / I.shift(20) - 1` | commune à tous les titres |
| `force_rel_60` | `mom_60 - (I / I.shift(60) - 1)` | |
| `beta_120` | `d.mesures.beta_glissant(p, I, 120)` | dates communes, comme BRVM app |
| `per` | `p / BNPA` du dernier exercice disponible | BNPA ≤ 0 : vide |
| `croissance_rn` | `croissance_rn_pct / 100` du dernier exercice disponible | |
| `rendement_div` | dernier dividende net retenu (moins de 400 jours) / `p` | `d.dividendes_retenus()`, daté de `connu_le` |

Toutes sont des rapports ou des écarts : elles ne dérivent pas avec le niveau
des cours. Un test ADF (`statsmodels`, installé) reste utile sur une variable
nouvelle ; un niveau brut (cours, volume, OBV) ne s'utilise pas tel quel.

## 2. Fuites vérifiées dans nos données

| Source | Ce qui fuit | Mesure |
|---|---|---|
| `data/fondamentaux.per` | cours du jour du relevé | SNTS : 12,63 (2023), 10,64 (2024), 10,13 (2025) en base ; cours actuel / BNPA : 12,81, 10,80, 10,28 |
| `data/dividendes.rendement_pct` | base inconnue | SNTS 2025 : 7,25 en base ; 6,02 au cours de la veille du détachement ; 4,09 au cours actuel |
| `retenu` d'un dividende de plus de 15 % du cours | première clôture à partir du détachement, jusqu'à 10 jours après | dater de `connu_le` ; les trois retenus au-delà de 15 % (BOAB et BOAN en 2020, FTSC en 2025) sont confirmés le jour même |
| `data/fondamentaux`, tout exercice | chiffres relevés en 2026 (deux dates de relevé) | révisions possibles : à confirmer |
| date de l'exercice | fin décembre N | détachement de 4 à 18 mois après, médiane 7 mois (241 détachements) |
| `d.univers(debut, fin)` | liquidité future | 47 titres cotés depuis 2019, 42 retenus par `d.univers()` sur toute la période |
| `data/societes` | titres radiés absents | 48 lignes : 47 titres cotés en septembre 2026 et SVOC, jamais coté ; aucun titre radié : biais du survivant, ampleur à confirmer |
| cible | recouvrement de 19 séances entre deux dates voisines | embargo de h + 1 séances |

## 3. Couverture des fondamentaux et dividendes

| Exercice | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| lignes de fondamentaux | 1 | 1 | 1 | 1 | 3 | 10 | 47 | 47 | 47 | 46 | 44 |
| dont BNPA renseigné | 0 | 0 | 0 | 1 | 1 | 10 | 44 | 41 | 42 | 40 | 41 |
| dividendes | 16 | 30 | 30 | 30 | 23 | 30 | 31 | 34 | 34 | 34 | 35 |

Une variable fondamentale n'a donc de sens qu'à partir de juillet 2022 ; un
modèle qui l'utilise avant apprend sur des vides.

Au 2026-10-01, sur les montants publiés, `d.dividendes_retenus()` garde 2
dividendes de l'exercice 2015, 1 de 2016, puis 10, 8, 7, 22, 18, 26, 28, 34 et
33 de 2017 à 2025 : avant 2020, les montants sont souvent sans date ou exprimés
avant une division du nominal (14 des 16 de l'exercice 2015 sont écartés). Une
fois `dividendes.csv` régénéré par le scraper, qui ramène ces montants au
nominal actuel, tous les dividendes datés le sont : 16, 10, 12, 9, 9, 28, 20,
31, 32, 34 et 33 de 2015 à 2025. Dans le panneau depuis 2019, `rendement_div`
est vide sur 77 % des lignes en 2019, 54 % en 2022 et 30 % en 2025 (montants
publiés).

## 4. Normaliser sans regarder l'avenir

| Méthode | Quand | Code |
|---|---|---|
| rang par date | comparer les titres entre eux (47 au plus) | `pan.groupby(level="date").rank(pct=True)` |
| écart normé glissant | une série seule | `(x - x.rolling(252).mean()) / x.rolling(252).std()` |
| rien | modèle d'arbres | les arbres ne dépendent pas de l'échelle |

Jamais `(x - x.mean()) / x.std()` sur tout l'échantillon.

## 5. Ce que 47 titres permettent

| Grandeur | Valeur |
|---|---|
| lignes du panneau depuis 2019 | 88 263 |
| périodes de 20 séances sans recouvrement | environ 100 |
| titres par date | 47 au plus, dont une part peu échangée |
| part de cibles positives (hausse > 2 %) | 38 % avant mai 2024, 48 % après : le marché a changé de régime |

Les 88 263 lignes ne sont pas 88 263 observations indépendantes : les titres
bougent ensemble et les cibles se recouvrent. Dix variables sur cent
périodes, c'est déjà beaucoup. Chaque variable ou réglage essayé compte
comme un essai : les noter tous pour la correction de la skill
`walk-forward-validation`.

## 6. Contrôle avant d'entraîner

| Contrôle | Attendu |
|---|---|
| chaque variable de la date J ne lit que des données jusqu'à J | oui, par construction ou par `shift` |
| corrélation de rang moyenne avec la cible | sous 0,30 ; au-delà, sur au moins 250 dates, `construire_variables.py` écrit « FUITE ? » |
| découpage | par dates, avec embargo |
| univers | filtre ligne par ligne sur une variable connue à la date |
| fondamentaux | décalés selon `disponibilite()` |
| valeurs vides | laissées vides ; modèle qui les accepte, ou lignes écartées |
