# Les bornes de taille, formule par formule

> **Chaque borne répond à une question différente ; la taille retenue est la
> plus petite, et le rapport dit laquelle lie.**

Notations : `A` actif net du portefeuille, `P` cours, `w` poids de la ligne dans
l'actif net, `L` limite de variation (`d.LIMITE_VARIATION` = 7,5 %), `F` frais
d'un aller (`d.FRAIS_ALLER` = 1 %, taux retenu).

## 1. Perte acceptée, avec un stop qui glisse

Question : combien perd le portefeuille si la ligne touche son seuil de sortie ?

```
perte au pire cas = 1 - (1 - stop) × (1 - L)² + 2F
w = perte acceptée / perte au pire cas
```

Le stop se juge sur la clôture de J (connue vers 15h15 UTC) et s'exécute en
J+1 au plus tôt (brvm-quant, §3). Entre la veille et J, le cours peut perdre
jusqu'à 7,5 % ; entre J et J+1, encore 7,5 %.

| Stop | Perte au seuil | Pire cas, sortie en J+1, frais compris |
|---|---|---|
| 10 % | 10 % | 25,0 % |
| 15 % | 15 % | 29,3 % |
| 20 % | 20 % | 33,6 % |

Si la sortie demande plusieurs séances (§3), chaque séance de plus peut
coûter 7,5 %. Un détachement de dividende échappe à la limite : SNTS a perdu
9,06 % en une séance depuis 2023.

## 2. Volatilité

Question : combien la ligne ajoute-t-elle à la volatilité annuelle du portefeuille ?

```
w = volatilité apportée / volatilité du titre
```

La volatilité du titre vient de `d.mesures.volatilite_annualisee` sur un an
de rendements, jours sans échange en NaN. Poser `w × σ` revient à supposer la
ligne parfaitement corrélée au reste du portefeuille : c'est une borne haute de sa
contribution, donc une taille prudente. Pour la contribution réelle, voir
`risk-management`.

## 3. Liquidité

Question : en combien de séances entre-t-on, et surtout sort-on ?

```
par séance = participation × volume médian (FCFA)
séances    = montant / par séance
w          = par séance × séances acceptées / A
```

| Choix | Pourquoi |
|---|---|
| volume **médian** de `d.liquidite()`, pas moyen | une transaction de bloc gonfle la moyenne sans rien dire du marché courant |
| sur un an | les volumes changent d'une année à l'autre |
| participation 20 % par défaut | **hypothèse de travail**, pas une règle de marché : à régler avec la table de négociation |
| jours sans échange | le volume médian ne les voit pas ; `part_illiquide` le dit à côté |

Observé le 2026-09-25, sur un an : SNTS 168,6 millions de FCFA par séance,
SGBC 78,8 millions, ORAC 23,8 millions, ETIT 27,7 millions avec 35 % de
séances illiquides.

## 4. Kelly, borne théorique

Pour une opération qui gagne `b × perte` avec la probabilité `p` et perd
`perte` sinon, la fraction du capital à risquer qui maximise la croissance
est :

```
f* = p - (1 - p) / b
w  = fraction × f* / perte au pire cas
```

| Fraction de Kelly | Part de la croissance maximale gardée, `g(2 - g)` |
|---|---|
| 1 | 100 %, avec des pertes intermédiaires très fortes |
| 0,5 | 75 % |
| 0,25 | 44 % |

**Pourquoi seulement une borne :** `p` et `b` s'estiment sur des opérations
passées. Un test sur la BRVM en compte rarement 30 (brvm-quant, §7), et une
erreur de quelques points sur `p` renverse le signe de `f*`. Un `f*` négatif
dit qu'aucun avantage n'est mesuré : pas de ligne.

## 5. Ratios réglementaires

`data/` ne porte aucun règlement de fonds : seuls les ratios de
l'Instruction n° 66/CREPMF/2021 se calculent avec les données de l'app.

| Borne | Source | Calcul |
|---|---|---|
| plafond par émetteur | Instruction n° 66/CREPMF/2021, art. 41 | 15 % des actifs, 20 % pour un titre de plus de 10 % de l'indice ; 50 % pour la somme des lignes au-delà de 15 % ; `d.plafond_emetteur()`, poids dans l'indice approché par la capitalisation (`nombre_actions` × dernier cours) |
| emprise (part du capital de l'émetteur) | art. 44.1 | aucune action donnant une influence notable, pour l'ensemble des FCP d'une société de gestion ; seuil non chiffré ; calculée avec `nombre_actions` et `flottant_pct` de `d.actions()` |
| poche actions, planchers, allocation cible | règlement de chaque fonds | absents de `data/` : à fournir par l'utilisateur |

## 6. Ce que cette skill ne fait pas

- **Aucun levier, aucune position courte** : un FCP ne s'endette pas pour
  acheter, et la BRVM n'offre pas de vente à découvert.
- La somme des lignes : dix lignes de 2 % de perte acceptée ne font pas
  20 % de risque si elles baissent ensemble. C'est l'objet de
  `risk-management`.
