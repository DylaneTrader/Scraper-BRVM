# Corrélations : conventions, formules et mesures BRVM

Mesures faites le 2026-09-25 sur la base d'origine (chiffres indicatifs, brvm-quant §8).

## 1. L'alignement : dates communes d'échange

Convention de `risque.beta_glissant` : on garde les dates où **les deux**
séries ont une clôture, puis on prend les rendements d'une date commune à la
suivante. Les deux rendements couvrent alors la même période, même quand l'un
des titres n'a pas coté la veille.

`risque.correlation(rends_a, rends_b, minimum=30)` aligne **par la fin** et
rend `None` si la longueur n'excède pas 30. Elle ne sait rien des dates : lui
passer deux tableaux déjà alignés.

Trois façons de faire, sur les rendements depuis 2023, contre BRVMC :

| Titre | Présence | Dates communes (référence) | NaN écartés sans réalignement | `fillna(0)` |
|---|---|---|---|---|
| SEMC | 82 % | 0,174 (183 obs.) | 0,138 | 0,129 |
| UNLC | 60 % | 0,102 (588 obs.) | 0,134 | 0,116 |
| SLBC | 79 % | 0,150 (768 obs.) | 0,163 | 0,147 |
| SNTS | 100 % | 0,539 | 0,539 | 0,539 |

Sur un titre échangé à presque toutes les séances (SNTS, SGBC), l'écart est
nul ; sur un titre peu présent, il atteint un quart de la valeur, et SEMC fait
pourtant partie de `d.univers()` depuis 2023.

## 2. Formules

```
Pearson        r = cov(x, y) / (sx * sy)
Spearman       Pearson sur les rangs ; moins sensible aux séances extrêmes
Intervalle     z = artanh(r), erreur type 1 / sqrt(n - 3), bornes tanh(z -/+ 1,96 / sqrt(n - 3))
Seuil à 5 %    r_min = t / sqrt(n - 2 + t^2), t quantile 97,5 % de Student à n - 2 degrés
```

| Observations | 31 | 44 (mois depuis 2023) | 60 | 100 | 194 (semaines) | 252 | 970 (séances) |
|---|---|---|---|---|---|---|---|
| r_min | 0,355 | 0,297 | 0,254 | 0,197 | 0,141 | 0,124 | 0,063 |

## 3. La fréquence change tout (effet d'Epps)

| Mesure | Séance | Semaine | Mois |
|---|---|---|---|
| moyenne des 903 paires de l'univers (43 titres), depuis 2023 | 0,035 | 0,059 | 0,146 |
| SNTS / ORAC, depuis 2023 | 0,096 | 0,222 | 0,444 |
| SNTS / BRVMC, depuis 2019 | 0,669 | 0,733 | 0,773 |
| SGBC / BRVMC, depuis 2019 | 0,247 | 0,299 | 0,310 |

Les titres réagissent à la même information à des séances différentes (cotation
discontinue, séances figées). **Une corrélation quotidienne proche de zéro ne
prouve pas l'indépendance** : la vérifier en hebdomadaire et en mensuel. En
mensuel, il ne reste que 44 observations depuis 2023 : seuil de 0,30.

## 4. Une matrice faite paire par paire

Chaque paire a ses propres dates communes : la matrice obtenue n'est pas
toujours semi-définie positive. Le script regarde la plus petite valeur propre
et, si elle est négative, ramène les valeurs propres négatives à zéro puis
remet la diagonale à 1 avant toute décomposition (constaté le 2026-09-25 :
0,317 en quotidien, aucune correction nécessaire).

```
part du premier facteur    = lambda_1 / somme des lambda
nombre effectif de paris   = exp( - somme p_i ln p_i ),  p_i = lambda_i / somme des lambda
distance entre deux titres = sqrt( 2 (1 - r) )
```

Regroupement hiérarchique : **lien moyen**, pas Ward. Ward suppose des distances
euclidiennes, que la matrice paire par paire ne garantit pas.

Mesuré sur l'univers depuis 2023, en quotidien : premier facteur 6 % de la
variance, 40,3 paris indépendants sur 43 titres. Un groupe réunit SNTS, ORAC
et SGBC (corrélés à BRVMC à 0,54, 0,62 et 0,25) ; un autre, 12 valeurs des
services financiers sur 19 titres ; un autre, SOGC, SPHC et PALC (consommation
de base).

## 5. Diversification d'un portefeuille

```
variance du portefeuille       s2_p = w' S w                 S : covariance, w : poids
rapport de diversification     RD = (somme w_i s_i) / s_p     1 = aucune diversification
contribution au risque de i    CR_i = w_i (S w)_i / s_p       somme des CR_i = s_p
```

Un titre qui porte plus de la moitié de s_p concentre le portefeuille, quel que
soit le nombre de lignes. S s'estime à la même fréquence que la corrélation
retenue ; une covariance quotidienne sous-estime le risque commun (§3).

