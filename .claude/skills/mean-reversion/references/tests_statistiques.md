# Tests de retour à la moyenne et de cointégration

Formules vérifiées par simulation (200 séries de 1 000 points) et mesures sur
la base d'origine le 2026-09-25. Cette page reprend ce qui sert de l'ancienne skill
cointegration-analysis.

## 1. La série à tester

Toujours un **niveau** en logarithme : log du cours, log du rapport titre /
référence, ou écart cointégré. Jamais une série de rendements : elle est
stationnaire par construction et « réussit » tous les tests.

Sur les séances d'échange seulement : un cours reporté les jours sans échange
ajoute des variations nulles qui imitent un retour à la moyenne. Un titre hors
`d.univers()` est écarté (ETIT : 72 % de séances illiquides depuis 2019).

## 2. ADF (Dickey-Fuller augmenté)

```
dx_t = a + b x_{t-1} + somme c_i dx_{t-i} + e_t        H0 : b = 0 (racine unitaire, pas de retour)
```

`statsmodels.tsa.stattools.adfuller(x, regression="c", autolag="AIC")` : valeur
p de MacKinnon, retards choisis par AIC. Les scripts d'origine codaient en dur
les seuils asymptotiques (-3,43, -2,86, -2,57) et en tiraient une valeur p en
escalier. Le test a peu de puissance sous 500 points.

## 3. Exposant de Hurst

Estimateur retenu, sur le niveau : pente de `log écart-type(x[t+k] - x[t])`
contre `log k`, k de 2 à 100.

| Estimateur, sur 1 000 points simulés | Marche aléatoire (vrai H = 0,5) | OU, b = -0,05 |
|---|---|---|
| différences décalées sur le niveau (retenu) | médiane 0,47 ; 5e à 95e centile 0,36 à 0,58 | 0,23 |
| R/S sur les **cours** (scripts d'origine) | **1,01** | |
| R/S sur les rendements | 0,57 ; 0,50 à 0,62 (biais de petit échantillon) | |

**Un H entre 0,36 et 0,58 ne distingue rien du hasard.** Avec le seuil
« H < 0,5, retour à la moyenne » des skills d'origine, une marche aléatoire
passe pour un retour à la moyenne plus d'une fois sur deux.

## 4. Ratio de variance (Lo-MacKinlay)

```
VR(q) = Var(x_{t+q} - x_t) / (q Var(x_{t+1} - x_t))            < 1 : les écarts se résorbent
d(j)  = n somme (e_t^2 e_{t-j}^2) / (somme e_t^2)^2             e_t : rendement centré
theta = somme_{j=1}^{q-1} (2 (q - j) / q)^2 d(j)
z*    = sqrt(n) (VR(q) - 1) / sqrt(theta)                       robuste aux grappes de volatilité
```

L'ancienne statistique divisait par `sqrt(2 (q - 1) / (3 n))` : ni la variance
homoscédastique (`2 (2q - 1)(q - 1) / (3 q n)`) ni la robuste. Vérifié : sur
marche aléatoire, 3 % de rejets au seuil de 5 %.

SGBC depuis 2019 : VR(2) = 0,83, p < 0,001, mais ADF p = 0,99. Le titre
rebondit d'une séance à l'autre (autocorrélation -0,15) sans revenir vers un
niveau. Ce rebond d'une séance ne couvre pas un aller-retour à 2 % de frais
(`d.FRAIS_ALLER` = 1 % par ordre).

## 5. Demi-vie et processus d'Ornstein-Uhlenbeck

```
dx_t = a + b x_{t-1} + e_t
demi-vie = -ln 2 / ln(1 + b)        (-ln 2 / b si b est petit), en séances
theta    = -ln(1 + b)               vitesse de rappel
mu       = -a / b                   niveau d'équilibre
sigma    = sd(e) sqrt(2 theta / (1 - exp(-2 theta)))
```

Formules justes dans les scripts d'origine. Leur usage ne l'était pas : sur
une marche aléatoire de 1 000 points, b sort négatif et la demi-vie finie 95
fois sur 100 (médiane 160 séances, de 54 à 752). **Une demi-vie ne se lit
qu'après un ADF significatif.** Sur un OU de demi-vie vraie 13,5 séances,
l'estimation donne 12,5 (médiane).

## 6. Cointégration

**Engle-Granger** : régression `y = alpha + beta x + u` par moindres carrés,
puis ADF sur u. Les seuils ne sont pas ceux de l'ADF (u est estimé) :
`statsmodels.tsa.stattools.coint` donne la valeur p de MacKinnon. Ce test est
l'Engle-Granger augmenté, pas Phillips-Ouliaris comme l'écrivait l'ancienne
skill. Asymétrique : tester les deux sens.

**Johansen** : forme à correction d'erreur `dY_t = Pi Y_{t-1} + somme G_i dY_{t-i} + e_t`,
rang de Pi = nombre de relations. Trace pour r = 0 comparée au seuil à 95 %
(`coint_johansen(Y, det_order=0, k_ar_diff=1)`, `lr1[0]` contre `cvt[0, 1]`).
Plus prompt à conclure sur des séries en tendance : en cas de désaccord avec
Engle-Granger, pas de conclusion.

**Alpha et beta sans regard vers l'avenir** : estimés chaque jour sur les W
séances précédentes seulement.

```
beta_t   = cov_W(x, y) / var_W(x)          fenêtre [t - W, t - 1], écart-type population
alpha_t  = moy_W(y) - beta_t moy_W(x)
disp_t   = sqrt( var_W(y) - cov_W(x, y)^2 / var_W(x) )
z_t      = (y_t - alpha_t - beta_t x_t) / disp_t
```

## 7. Mesures sur la cote

Depuis 2019, log du titre contre log de la référence, valeur p d'Engle-Granger
(meilleur des deux sens) :

| Titre | BRVMC brut | BRVMC corrigé | SIKATR corrigé | BRVM30 corrigé |
|---|---|---|---|---|
| SNTS | 0,59 | 0,62 | 0,14 | 0,56 |
| SGBC | 0,18 | 0,13 | **0,018** | 0,30 |
| ORAC (depuis 2023) | 0,75 | 0,77 | 0,74 | 0,75 |

Balayage de `d.univers()` depuis 2019 (2026-10-01, cours corrigés des
dividendes retenus) : contre SIKATR, 5 titres sur 39 à 5 % (TTLC, ABJC, SGBC,
SDCC, BOABF) quand le hasard en donne 2 ; contre BRVMC, 3 (ABJC, BOABF, NSBC).
La cointégration est l'exception. Les titres BOA y sont fragiles : leurs
montants de 2020 à 2024 sont en partie écartés, et BOAB, à p = 0,039 contre
SIKATR avec ces montants, passe à 0,090 sans eux.

## 8. Choisir la référence

| Référence | Nature | Précaution |
|---|---|---|
| SIKATR | rendement total, depuis 2019-03 | cohérente avec des cours corrigés des dividendes ; publiée avec une séance de retard au 2026-09-25 |
| BRVMC | indice de prix, depuis 2008 | titre corrigé contre indice non corrigé : dérive de l'écart égale à l'écart de rendement en dividende |
| BRVM30, BRVMPR | prix, depuis 2023 | moins de 1 000 points |
| `BRVM-*` sectoriels | prix, 449 points depuis 2025-01-02 | réduire `--estimation` à 250 ; test de faible puissance |
| un autre titre | | la liquidité des deux compte |

Une référence qui contient le titre crée une relation en partie mécanique :
BRVMC est l'indice composite de la cote, et BRVM-TEL couvre les
télécommunications, secteur où `data/societes` classe trois titres (SNTS,
ORAC, ONTBF). Composition exacte et poids des indices : à confirmer.

Cours corrigés des dividendes par défaut : un détachement de 8 à 12 % (SNTS,
mai) ferait sinon passer le titre pour sous-évalué d'un coup. La date de
détachement en base est décalée de 1 à 3 séances une fois sur deux
(brvm-quant, §3) : l'écart normé peut sauter quelques séances autour d'un
détachement.
