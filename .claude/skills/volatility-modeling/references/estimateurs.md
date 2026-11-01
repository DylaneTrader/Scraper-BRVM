# Estimateurs de volatilité : formules et mesures BRVM

Mesures faites le 2026-09-25 sur la base d'origine (chiffres indicatifs, brvm-quant §8). Notation : O, H, B, C = ouverture,
plus haut, plus bas, clôture d'une séance ; A = 252 (`d.SEANCES_PAR_AN`).

## 1. Clôture à clôture, la référence

```
r_i   = C_i / C_{i-1} - 1              rendement simple entre deux séances d'échange
sigma = sqrt( (1/n) * somme (r_i - moyenne)^2 ) * sqrt(A)
```

C'est `risque.volatilite_annualisee` : écart-type **population** (ddof=0) sur
rendements **simples**. Le `rolling().std()` de pandas prend ddof=1 par défaut :
passer `ddof=0` pour retomber sur le chiffre de l'application.

Exemple : clôtures 100, 103, 101, 105, 102 ; rendements 3,00 %, -1,94 %,
3,96 %, -2,86 % ; écart-type 2,977 % ; annualisé 47,3 %. La version d'origine
(ddof=1, racine de 365) donnait 65,7 % sur les mêmes cours.

Après un jour sans échange, le rendement couvre deux séances ou plus. C'est la
convention de `risque.beta_glissant`. Diviser ce rendement par la racine du
nombre de séances couvertes le ramène à une séance : l'écart est nul sur les
titres de l'univers (0,1 % des rendements de SNTS couvrent plus d'une séance
depuis 2019, 2 % pour ETIT), à regarder sur un titre comme SEMC.

## 2. Estimateurs sur cours extrêmes

```
Parkinson    : s2 = (1 / (4 ln2)) * moyenne( ln(H/B)^2 )
Garman-Klass : s2 = moyenne( 0,5 ln(H/B)^2 - (2 ln2 - 1) ln(C/O)^2 )
Rogers-Satchell : s2 = moyenne( ln(H/C) ln(H/O) + ln(B/C) ln(B/O) )
Yang-Zhang   : s2 = var(ln(O_i / C_{i-1})) + k var(ln(C/O)) + (1 - k) RS,
               k = 0,34 / (1,34 + (n+1)/(n-1))
```

Tous supposent une cotation continue, sans saut entre la clôture et
l'ouverture suivante (sauf Yang-Zhang, qui mesure ce saut à part). À la BRVM :

| Constat mesuré | Conséquence |
|---|---|
| 2008 à 2018 : O = H = B = C sur **100 %** des lignes | seule la clôture existe : aucun estimateur sur cours extrêmes avant 2019 |
| depuis 2023 : 29 % des lignes figées (O = H = B = C) | un terme nul par séance figée : Parkinson et Garman-Klass tirés vers 0 |
| l'ouverture égale la clôture de la veille 40 % du temps (70 % pour ETIT) | le reste du temps, l'écart d'ouverture porte l'essentiel de la variance |
| ETIT cote autour de 18 FCFA | un pas de cotation vaut plus de 5 % : l'écart H/B est fait de pas entiers |

Depuis le 2023-01-01, en % annualisé :

| Titre | Clôture à clôture | Parkinson | Garman-Klass | Yang-Zhang | Saut d'ouverture seul | Séances figées |
|---|---|---|---|---|---|---|
| SNTS | 18,5 | 11,0 | 6,2 | 16,5 | 15,0 | 23 % |
| SGBC | 24,0 | 15,0 | 8,4 | 22,6 | 20,5 | 21 % |
| ORAC | 26,5 | 16,3 | 9,1 | 23,2 | 20,9 | 19 % |
| ETIT | 47,5 | 33,2 | 18,7 | 51,7 | 47,4 | 62 % |

**Garman-Klass donne le tiers du chiffre de référence.** Parkinson en donne
60 %. Seul Yang-Zhang s'en approche, parce qu'il mesure le saut d'ouverture.
Aucun des trois n'est retenu pour un chiffre à citer.

## 3. EWMA

```
s2_t = lambda * s2_{t-1} + (1 - lambda) * r_{t-1}^2        demi-vie = ln(0,5) / ln(lambda)
```

lambda = 0,94 : demi-vie de 11,2 séances ; 0,97 : 22,8 séances. Initialisation
sur la variance des 20 premiers rendements. La prévision est plate : la même
variance pour tous les horizons.

## 4. GARCH(1,1)

```
s2_t      = omega + alpha * r_{t-1}^2 + beta * s2_{t-1}      omega > 0, alpha + beta < 1
V_L       = omega / (1 - alpha - beta)                        variance de long terme
s2_{t+h}  = V_L + (alpha + beta)^(h-1) * (s2_{t+1} - V_L)     s2_{t+1} : prévision de la séance suivante
demi-vie  = ln(0,5) / ln(alpha + beta)
```

Estimation par `arch` 8.0 (`arch_model(..., mean="Zero", vol="GARCH")`),
**sur des rendements en pourcentage** : en décimal, omega vaut 1e-6 et
l'optimiseur s'arrête sur son point de départ en se déclarant convergé (défaut
constaté sur BRVMC dans le script d'origine). Loi normale par défaut : l'ancien
calcul fait main avec scipy rend les mêmes paramètres sur BRVMC à 0,001 près.

La loi de Student (`--loi student`) améliore la vraisemblance de BRVMC
(4,7 degrés de liberté, persistance 0,915). Sur un titre, sa pertinence
dépend de la liquidité, de la fréquence des rendements et du traitement des
rendements nuls. Les séances sans échange sont déjà retirées : les zéros
restants sont des séances échangées à cours inchangé (filtrer sur un volume
positif n'en retire aucun).

Mesures du 2026-09-26 depuis 2019, loi de Student (persistance ; degrés de
liberté) :

| Titre (part de zéros) | quotidien brut | quotidien sans zéros | hebdomadaire |
|---|---|---|---|
| SNTS (29 %) | 1,000 ; 2,3 | 1,000 ; 2,7 | 1,000 ; 2,3 |
| SGBC (27 %) | 1,000 ; 2,3 | 1,000 ; 3,0 | 0,597 ; 2,9 |
| ORAC (24 %, depuis 2023) | 1,000 ; 2,6 | 0,903 ; 3,8 | 0,788 ; 3,9 |
| ETIT (74 %) | 1,000 ; 2,3 | 0,929 ; 500 (loi normale) | 1,000 ; 2,5 |

Retirer les zéros n'est pas neutre : le modèle décrit alors la seule
volatilité des séances où le cours bouge. SNTS reste dégénéré en rendements
ajustés des dividendes : la cause n'est pas établie. Le script déclare
« mal ajusté » toute estimation à persistance supérieure à 0,995 ou à moins
de 3 degrés de liberté.

Mesures du 2026-09-26, loi normale, depuis 2019 (BRVMC depuis 2015, ORAC
depuis sa première cotation en 2023) :

| Série | alpha | beta | persistance | demi-vie | long terme | historique |
|---|---|---|---|---|---|---|
| BRVMC | 0,134 (± 0,030) | 0,729 (± 0,067) | 0,863 | 5 séances | 10,8 % | 10,8 % |
| SGBC | 0,114 (± 0,069) | 0,797 (± 0,200) | 0,911 | 7 séances | 27,9 % | 27,4 % |
| ORAC | 0,293 (± 0,064) | 0,479 (± 0,100) | 0,772 | 3 séances | 27,7 % | 26,8 % |
| SNTS | 0,525 (± 0,140) | 0,417 (± 0,054) | 0,942 | | 43,1 % | 21,4 % |
| ETIT | 0,069 | 0,931 | 1,000 | | indéfini | 45,1 % |

SNTS : ses pires séances sont des détachements de dividende (mai 2019 à 2023,
-8 à -12 %), hors limite de ±7,5 %, que le GARCH lit comme des chocs. ETIT :
74 % de rendements nuls. **Un GARCH dont le long terme s'écarte de plus de 30 %
de l'historique ne sert pas.** Le script le signale.

## 5. Cône de volatilité

Pour chaque fenêtre de 20, 60, 120 et 252 rendements : volatilité glissante
(ddof=0, racine de 252), puis ses centiles 5, 25, 50, 75, 95 sur tout
l'historique, et le rang de la valeur actuelle. Une fenêtre n'est montrée que
si l'historique compte au moins deux fois sa longueur.

| Lecture | Sens |
|---|---|
| rang > 75 % sur les fenêtres courtes | volatilité récente haute pour ce titre |
| rang élevé à 20 et bas à 252 | choc récent, pas encore un régime |
| centile 5 à 0 % sur 20 séances | titre figé des semaines entières : le cône ne dit rien |

## 6. La racine du temps

Annualiser par la racine de 252 suppose des rendements indépendants. Mesuré :

| Série | Autocorrélation | Vol. quotidienne annualisée | Vol. sur rendements mensuels |
|---|---|---|---|
| BRVMC (depuis 2015) | +0,02 à +0,12 aux retards 2 à 5 | 10,8 % | 14,7 % |
| BRVMC (depuis 2023) | | 9,1 % | 11,8 % |
| SNTS (depuis 2019) | -0,04 au retard 1 | 21,3 % | 23,5 % |
| SGBC | -0,15 | 27,4 % | 23,2 % |
| ORAC | -0,19 | 26,7 % | 22,3 % |
| ETIT | -0,22 | 45,0 % | 37,3 % |

L'indice suit ses composants avec retard : sa volatilité mensuelle dépasse d'un
tiers ce qu'annonce la quotidienne. Les titres rebondissent d'une séance à
l'autre : la quotidienne surestime. **Pour un risque à un mois ou plus, citer
aussi la volatilité mesurée sur des rendements de cet horizon.**
