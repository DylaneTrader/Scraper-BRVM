# La presse en base, le lexique et ce qu'on peut en conclure

> **Le lexique lit bien la séance que l'article décrit ; rien, sur un an,
> ne montre qu'il annonce la suivante.**

## 1. La table `data/news`

Mesures du 2026-09-25.

| Point | Constat |
|---|---|
| volume | 7 319 articles, du 2025-10-16 au 2026-09-24, de 409 à 697 par mois |
| source | un seul site, Sikafinance ; rubriques `marches` (6 834) et `premium` (485) |
| `categorie`, `action_id`, `indice_id` | **toujours vides** : aucun article n'est rattaché à un titre |
| `source_id` | un identifiant par article, pas une source |
| périmètre | presse économique panafricaine : 800 articles citent « BRVM » |
| comptes rendus de séance | 299 titres commencent par « BRVM », dont 248 quotidiens (hors bilans de semaine) |
| `date_publication` | en UTC, juste ; la signature du texte affiche l'heure de Paris |
| `contenu` | embarque la liste « ANALYSES PREMIUM » après la coupure des 485 articles réservés, 1 067 encadrés « Lire aussi » suivis du titre d'un autre article, et la signature « Publié le » |

`presse.py` retire ces trois ajouts (fonction `corps`). Sans ce nettoyage,
270 des 298 mentions de « BOA Mali » viennent de la liste premium.

## 2. Retrouver une société

`d.nouvelles(mots)` cherche par `ILIKE '%mot%'` : « ETI » y trouve des
milliers d'articles. `presse.py` refiltre avec des bornes de mot, le trait
d'union compris, et le dictionnaire `ALIAS`.

| Piège | Exemple | Règle retenue |
|---|---|---|
| nom en base différent du nom de presse | `BANK OF AFRICA MALI` contre « BOA Mali » | alias |
| sigle court | « ETI », « CIE », « SIB », « LNB » | casse respectée pour un sigle de 4 capitales au plus |
| trait d'union | « total ci-dessous » pris pour Total CI | `(?<![\w-])` et `(?![\w-])` |
| homonyme hors BRVM | « CFAO » (groupe), « Air Liquide » (groupe français) | alias restreints à la filiale cotée ; des mentions sont perdues |
| compte rendu de séance | SNTS : 142 de ses 162 articles | le titre est cité dans une liste, l'article ne parle pas de lui |

Mentions observées, dans le titre / dans l'article / dont comptes rendus :
SNTS 27 / 162 / 142, ORAC 27 / 114 / 71, SGBC 8 / 47 / 22, ETIT 8 / 60 / 46.
Quatre sociétés sont citées dans moins de 10 articles en un an (BOAS, CFAC, SEMC, SVOC).

## 3. Le lexique

Texte mis en minuscules et sans accents, découpé en mots.

| Élément | Contenu | Exemple |
|---|---|---|
| `POSITIF`, `NEGATIF` | racines pondérées : tout mot qui commence par la racine | `recul` vaut pour recule, reculé, recul |
| `MOTS` | mots exacts, là où une racine attraperait trop | `positif` (la racine `positi` attraperait « position ») |
| `EXPRESSIONS` | suites de mots | « sous pression », « prises de bénéfices », « dans le vert » |
| négation | « sans », « aucun », « ni », « pas », « jamais » dans les 3 mots avant, ou « pas », « jamais » dans les 2 après | « ne progresse pas » compte en négatif |
| poids 2 | chutes fortes et fraude | `effondr`, `plong`, `degringol`, `fraude`, `faillit` |

```
note = (points positifs - points négatifs) / (points positifs + points négatifs)
```

Entre -1 et +1 ; « neutre » sans aucun mot reconnu. Pour une société, on ne
note que le titre (compté deux fois) et les phrases qui la citent. Pour le
marché, l'article entier.

Pour étendre le lexique : ajouter la racine, puis vérifier avec
`presse.py texte "<phrase>"` qu'elle ne capte pas d'autres mots.

| Limite connue | Effet |
|---|---|
| « hausse des taux », « hausse des prix » | compté positif alors que la nouvelle est mauvaise |
| « reprise » d'une société (rachat) | compté positif |
| « ne progresse que de 1 % » | la négation retourne un mot qui ne devrait pas l'être |
| les chiffres ne sont pas lus | « Sonatel (+3,5 %) » reste neutre : 93 des 162 articles sur SNTS n'ont aucun mot du lexique dans les phrases qui le citent |

## 4. La date d'un article

Observé : les comptes rendus du jour paraissent entre 14h30 et 16h UTC.
`presse.py` rattache un article publié après 14h UTC à la séance du jour,
avant 14h à la précédente.

| Règle | Corrélation avec la séance décrite | Avec la séance suivante |
|---|---|---|
| seuil 15h15 UTC (clôture connue) | 0,396 | 0,456 |
| **seuil 14h UTC** | **0,698** | 0,158 |

Le mauvais seuil décale un compte rendu sur deux d'une séance et fait croire
que la presse annonce le lendemain.

## 5. Ce qu'un an de presse permet de conclure

Comptes rendus quotidiens contre BRVMC, 212 séances du 2025-10-17 au
2026-09-24 :

| Comparaison | Corrélation | Même signe |
|---|---|---|
| séance décrite | 0,698 | 85 % |
| séance suivante | 0,158 | 57 % |
| de J+1 à J+2, la première exploitable | 0,115 | 54 % |
| BRVMC contre elle-même, séance suivante | 0,059 | |

- Un article publié après la clôture ne s'exploite qu'en J+1 (brvm-quant,
  §3) : seule la troisième ligne compte pour une décision.
- Sur 212 séances, l'erreur type d'une corrélation vaut environ
  `1 / √212` = 0,07 : 0,115 n'en fait pas deux.
- Une seule année, un seul régime de marché (BRVMC en hausse), des seuils
  et un lexique réglés sur ces mêmes données, aucun échantillon hors
  réglage : **aucun signal de sentiment n'est validable.** Le dire à chaque
  résultat.
- Rien ne dit combien d'années suffiraient. Au minimum, un lexique figé
  avant la période de test et un marché baissier dans l'échantillon.

## 6. Ce qui a été retiré, et pourquoi

Réseaux sociaux, indice de peur et d'avidité, taux de financement,
flux de blockchain, suivi d'influenceurs, API de presse extérieures : aucune
de ces données n'existe pour la BRVM en base (brvm-quant, §4), et la skill
n'appelle aucun service extérieur.
