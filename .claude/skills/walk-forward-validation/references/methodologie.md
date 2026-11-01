# Validation hors échantillon : formules et sources

Notations : n séances, A séances d'apprentissage, T de test, P de pas, h
horizon d'une étiquette. Un Sharpe « par séance » n'est pas annualisé ; il
s'annualise en multipliant par racine de 252.

## 1. Découpages

| Découpage | Apprentissage de la fenêtre k | Test | Nombre de fenêtres |
|---|---|---|---|
| glissant | séances kP à kP + A − 1 | A + kP à A + kP + T − 1 | ⌊(n − A − T) / P⌋ + 1 |
| croissant | séances 0 à A + kP − 1 | idem | idem |
| avec purge | on retire les h + 1 dernières séances de l'apprentissage | idem | idem |

Validation croisée combinatoire purgée (CPCV, López de Prado 2018) : n coupé
en N blocs, k blocs de test, C(N, k) découpages, purge avant chaque bloc de
test et embargo après. Elle sert au réglage d'un modèle
(`signal-classification`) ; pour juger une stratégie, le walk-forward suffit,
et le PBO (§4) utilise sa variante symétrique.

## 2. Sharpe probabiliste et Sharpe dégonflé

Bailey et López de Prado, « The Sharpe Ratio Efficient Frontier » (2012) et
« The Deflated Sharpe Ratio » (2014).

```
SR̂  : Sharpe par séance de la stratégie retenue, sur n séances
γ3  : asymétrie des rendements ; γ4 : aplatissement NON excédentaire (loi normale : 3)

PSR(SR*) = Φ( (SR̂ − SR*) · √(n − 1) / √(1 − γ3·SR̂ + (γ4 − 1)/4 · SR̂²) )

SR0 = √V[SR̂ₙ] · ( (1 − γ) · Φ⁻¹(1 − 1/N) + γ · Φ⁻¹(1 − 1/(N·e)) )     γ = 0,5772 (Euler)
DSR = PSR(SR0)
```

V[SR̂ₙ] est la variance des Sharpe (par séance) des N essais. Des essais très
corrélés (une grille de moyennes) comptent pour moins de N essais
indépendants ; López de Prado propose de les regrouper par classes avant de
compter. À défaut, déclarer N tel quel et le dire.

## 3. Durées minimales

```
MinTRL = 1 + (1 − γ3·SR̂ + (γ4 − 1)/4 · SR̂²) · ( Φ⁻¹(1 − α) / (SR̂ − SR*) )²       séances

MinBTL ≈ ( (1 − γ)·Φ⁻¹(1 − 1/N) + γ·Φ⁻¹(1 − 1/(N·e)) )² / SR_annuel²  <  2·ln(N) / SR_annuel²   années
```

MinTRL (Bailey et López de Prado 2012) : historique pour que le vrai Sharpe
dépasse SR* avec la confiance 1 − α, test **unilatéral** (95 % : 1,645, pas
1,96). MinBTL (Bailey, Borwein, López de Prado, Zhu 2014) : en deçà, N essais
sans valeur produisent ce Sharpe par hasard.

| N essais | MinBTL, Sharpe annuel 0,5 | Sharpe annuel 1,0 |
|---|---|---|
| 28 | 16,7 ans | 4,2 ans |

BRVMC a 18,7 ans d'historique ; ORAC, moins de 4.

## 4. Probabilité de sur-apprentissage (PBO)

Bailey, Borwein, López de Prado, Zhu, « The Probability of Backtest
Overfitting » (2017), méthode CSCV :

1. matrice des rendements par séance, une colonne par variante (N variantes) ;
2. coupée en S blocs contigus, S pair (16 si chaque bloc garde 100 séances, sinon 8) ;
3. pour chacune des C(S, S/2) moitiés : apprentissage = la moitié, test = l'autre ;
4. n* = meilleure variante en apprentissage (Sharpe) ; w = rang de n* dans le
   test / (N + 1), le rang 1 étant la pire ;
5. λ = ln(w / (1 − w)) ; PBO = part des découpages où λ ≤ 0.

Sur du bruit, le PBO vaut 0,5 en espérance, mais une seule mesure varie
beaucoup (0,24 à 0,91 sur 20 tirages de 4 000 séances et 28 variantes).

## 5. Corrections de tests multiples

| Méthode | Règle (p-valeurs triées p(1) ≤ … ≤ p(m)) | Usage |
|---|---|---|
| Bonferroni | rejeter si p < α / m | choisir une seule stratégie à présenter |
| Holm | rejeter p(i) tant que p(i) ≤ α / (m − i + 1) | même garantie, plus de puissance |
| Benjamini-Hochberg | plus grand k tel que p(k) ≤ k·α / m | trier une liste d'idées à creuser |

## 6. Ce que la version crypto avait de faux

| Version d'origine | Correction |
|---|---|
| SR0 = maximum attendu de N normales, sans le facteur √V[SR̂ₙ], comparé à un Sharpe par séance | DSR toujours proche de 0 ; SR0 est multiplié par l'écart-type des Sharpe des essais |
| « aplatissement excédentaire » avec une valeur par défaut de 3 | aplatissement non excédentaire, normale = 3 |
| « MinBTL » avec 1,96 pour 95 % | c'est la MinTRL, test unilatéral : 1,645 ; la MinBTL est la formule du §3 |
| PBO sur 2 blocs de test parmi 6, rendement moyen | CSCV : moitié des blocs en test, Sharpe, rang relatif et logit |
| embargo placé entre apprentissage et test | c'est la purge ; l'embargo suit un bloc de test en validation croisée |
| annualisation 365 ou 8 760 | 252 séances |
| fenêtres de 90 jours, embargo de quelques heures | fenêtres en séances : 3 ans / 1 an par défaut |
| régime « volatil » au-delà de 80 % de volatilité annuelle | seuil crypto ; régimes BRVM : skill `regime-detection` (`mm_50_200_filtre`) |
| « au moins 8 à 10 fenêtres » comme règle | un titre coté depuis 2019 en permet 4 : le dire plutôt que forcer |
| biais de survie par jetons retirés | titres radiés absents de `data/societes` : à confirmer ; le signaler |

## 7. Liste de contrôle avant de citer un résultat

| Contrôle | Attendu |
|---|---|
| ordre du temps respecté | aucune séance de test dans un réglage |
| purge | h + 1 séances si étiquette à h séances |
| variables normalisées sur l'apprentissage seul | oui |
| frais | `d.FRAIS_ALLER`, puis 0,5 % et 1,5 % |
| nombre de fenêtres et d'opérations | dits ; moins de 30 opérations : pas de conclusion |
| nombre d'essais N | tous les essais, abandonnés compris |
| DSR | au-dessus de 0,95 |
| PBO | lu avec le DSR, pas seul |
| référence | achat-conservation et BRVMC sur les mêmes séances |
| dernière date lue | citée avec le résultat |
