# Qualité des cotations et calendrier : les mesures

Toutes les mesures de ce fichier ont été faites le 2026-09-25 sur la base d'origine (chiffres indicatifs, brvm-quant §8)
(dernière séance lue : 2026-09-25). Elles bornent ce qu'on peut affirmer : à
refaire avant de les citer à une autre date.

## 1. Les fichiers `data/actions`

| Contrôle | Résultat |
|---|---|
| lignes, période | 139 248, du 2008-01-02 au 2026-09-25 |
| doublons titre et date | 0 |
| ouverture, plus haut ou plus bas manquant | 0 |
| clôture manquante ou nulle | 0 |
| plus haut sous plus bas, clôture ou ouverture hors bornes | 0 |
| date un samedi ou un dimanche | 0 |
| volume nul (ligne présente) | 256, dont 47 le 2025-11-07 |
| cours moyen `volume_fcfa / volume_titres` entre plus bas et plus haut | 100 % des 81 016 lignes échangées depuis 2019 |

La structure est propre : les défauts sont des trous, des cours immobiles et
quelques séries fausses, pas des bougies impossibles. La skill d'origine
passait son temps sur les seconds ; ici ce sont les premiers qui faussent les
calculs.

## 2. Dates particulières

| Date | Constat | Conséquence |
|---|---|---|
| 2020-08-20 | lignes d'actions, pas de valeur BRVMC | absente de `d.seances()`, gardée par `d.cours()` |
| 2025-02-27 | BRVMC et les indices ont une valeur, aucune action n'a de ligne | jour sans échange pour tous les titres ; cause à confirmer |
| 2025-11-07 | 47 lignes, cours qui bougent, volume 0 partout | volume manquant, pas une séance sans échange |
| 2025-11-07 | première cotation de SEMC | historique de moins d'un an |
| jamais | SVOC n'a aucune ligne | à exclure des listes de titres |

## 3. Variations au-delà de la limite de séance

Variation clôture à clôture entre deux séances d'échange, anomalies de plus de
40 % exclues, sur des années choisies. La limite de 7,5 % vient de brvm-quant ;
son application et son historique sont **à confirmer** : les données la
dépassent souvent avant 2019.

| Année | Variations | > 7,51 % | > 10 % | Plus forte hausse | Plus forte baisse |
|---|---|---|---|---|---|
| 2008 | 3 039 | 94 | 49 | +24,3 % | -33,2 % |
| 2011 | 2 886 | 82 | 38 | +33,5 % | -24,2 % |
| 2014 | 5 271 | 52 | 5 | +30,0 % | -28,0 % |
| 2017 | 8 392 | 34 | 9 | +30,0 % | -24,7 % |
| 2019 | 9 074 | 12 | 4 | +10,5 % | -13,0 % |
| 2021 | 10 188 | 10 | 2 | +7,7 % | -10,6 % |
| 2022 | 10 729 | 24 | 10 | +19,2 % | -16,5 % |
| 2023 | 10 920 | 7 | 1 | +8,0 % | -13,7 % |
| 2024 | 10 865 | 3 | 3 | +14,7 % | -11,8 % |
| 2025 | 11 618 | 9 | 2 | +13,0 % | -13,2 % |
| 2026 | 8 997 | 6 | 2 | +8,4 % | -24,2 % |

Une hausse de +7,51 % ou +7,69 % est une hausse plafonnée arrondie au pas de
cotation : `controler_cotations.py` ne signale qu'au-delà de 8 %. Sur un titre
à 12 FCFA, un pas de 1 FCFA vaut déjà 8 % : lire le cours avant de conclure.

## 4. Anomalies de plus de 40 %

`d.anomalies()` en trouve 94 : 44 allers-retours, 49 ruptures et un
détachement (FTSC le 2025-09-26, -41,9 % : dividende exceptionnel de
1 320 FCFA, retenu par le contrôle des dividendes). ONTBF en porte 69, de 2014
à 2018 (série fausse : ne pas utiliser cette période). Les ruptures hors ONTBF :

| Titre | Dates | Variation |
|---|---|---|
| SIVC | 2009-07-23 | +108,9 % |
| SGBC | 2009-10-12 | +110,5 % (après un aller-retour le 2009-10-08) |
| SOGC, PRSC, SDSC, ABJC | 2011-06 à 2012-02 | +43 % à +234 % |
| SLBC | 2014-08-08, 2014-12-26 | -49,6 %, -50,0 % |
| UNXC | 2014-08-08 puis trois fois en 2015 | -79 % à -81 % |
| PALC | 2017-11-06 | -52,2 % |

Une baisse de 50 % ou 80 % d'un jour, sans retour, a la forme d'une division de
titre. Aucune table ne recense les divisions : la cause de chaque rupture est
**à confirmer** avant de corriger un historique.

## 5. Calendrier

| Élément | Valeur |
|---|---|
| source | dates de l'indice BRVMC (`d.seances()`) |
| séances par an depuis 2019 | 257 à 261 (2026 : 192 au 2026-09-25) |
| annualisation retenue | 252, comme `BRVM app` (brvm-quant) |
| jour sans échange pour un titre | séance BRVMC sans ligne pour ce titre |

## 6. Rééchantillonnage avec pandas 2.3

| Alias | Période | Libellé |
|---|---|---|
| `W-FRI` | semaine du samedi au vendredi | le vendredi, même férié |
| `ME` | mois civil | le dernier jour du mois (`M` est déprécié) |
| `QE`, `YE` | trimestre, année | le dernier jour |

Règles d'agrégation des cinq champs :

```python
REGLES = {"ouverture": "first", "plus_haut": "max", "plus_bas": "min",
          "cloture": "last", "volume_titres": "sum", "volume_fcfa": "sum"}
```

`first`, `last`, `max` et `min` sautent les NaN : une période sans aucune ligne
rend NaN, une période avec une seule séance rend cette séance. C'est pourquoi on
part des lignes présentes et non de `d.ohlcv(code)` avec calendrier.

## 7. Utiliser une valeur hebdomadaire au jour le jour

Une barre hebdomadaire n'est connue qu'à la clôture de sa dernière séance : on
la rattache à cette date, puis on ne l'utilise que le lendemain.

```python
import sys
sys.path.insert(0, ".claude/skills/ohlcv-processing/scripts")
from reechantillonner import barres

hebdo = barres("SNTS", "W-FRI").dropna(subset=["cloture"])
mm10 = hebdo["cloture"].rolling(10).mean()
mm10.index = hebdo["derniere_seance"]
jours = d.cours("SNTS").index
mm10_jour = mm10.reindex(jours, method="ffill").shift(1)   # connue le lendemain seulement
```

## 8. Cours moyen de séance

Le VWAP des plateformes continues n'a pas de sens sur des barres
quotidiennes. Nos données donnent directement le cours moyen pondéré de chaque
séance :

```python
b = d.ohlcv("SNTS", calendrier=False)
cours_moyen = (b["volume_fcfa"] / b["volume_titres"]).where(b["volume_titres"] > 0)
```

Sur plusieurs séances : `volume_fcfa.sum() / volume_titres.sum()` de la fenêtre.
