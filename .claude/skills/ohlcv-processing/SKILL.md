---
name: ohlcv-processing
description: >
  Charger brvm-quant d'abord. Contrôler, aligner et rééchantillonner les
  cotations BRVM avant tout calcul : jours sans échange (lignes absentes),
  bougies plates et cours figés, volumes manquants, variations hors limite,
  allers-retours et ruptures (divisions de titres), alignement sur le
  calendrier des séances, barres hebdomadaires et mensuelles qui gardent les
  trous, fraîcheur de la dernière séance. À UTILISER dès qu'il faut
  préparer, vérifier, nettoyer ou agréger des cours d'actions ou d'indices BRVM,
  avant un indicateur, une volatilité, un test de stratégie ou un graphique.
---

# Préparer les cotations BRVM

> **Une séance sans échange n'a pas de ligne et doit rester un trou : on la
> remplit pour afficher un cours, jamais pour calculer un rendement, un
> indicateur ou un volume moyen.**

La skill d'origine fusionnait plusieurs plateformes de cotation continue. Ici,
une seule source, `data/actions`, propre dans sa structure mais
pleine de trous et de cours immobiles : le travail est de les voir, pas de les
boucher.

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, contraintes du marché.
Rien n'en est répété ici.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` |
| Scripts | `.claude/skills/ohlcv-processing/scripts/` |
| Mesures et dates particulières | `references/qualite_et_calendrier.md` |

## 1. Quelle vue des cotations pour quel calcul

| Besoin | Appel | Un jour sans échange y est |
|---|---|---|
| indicateur, chandeliers, comme BRVM app | `d.ohlcv(code, calendrier=False)` | absent |
| graphique de cours, valeur d'un portefeuille | `d.ohlcv(code)`, `d.cours(codes)` | la clôture de la veille, `echange` faux, volume 0 |
| rendement, volatilité, corrélation | `d.rendements(codes)` | NaN ; le rendement suivant couvre l'absence |
| savoir si un ordre était exécutable | `d.echanges(codes)` | faux |
| volume, liquidité | `d.volumes(codes)`, `d.liquidite(codes)` | 0 |

Colonnes en français : `ouverture`, `plus_haut`, `plus_bas`, `cloture`,
`volume_titres`, `volume_fcfa`. Pour une bibliothèque qui attend `open`,
`high`… (pandas-ta, mplfinance), renommer au moment de l'appel.

## 2. Contrôler avant de calculer

### Étape 1 : le tableau de qualité

```bash
.venv/Scripts/python -W ignore .claude/skills/ohlcv-processing/scripts/controler_cotations.py SNTS SGBC ORAC ETIT UNLC --debut 2023-01-01
```

**Ce que ça fait :** pour chaque titre, compte les séances BRVM de sa période,
les jours sans échange, les volumes nuls, les bougies plates et figées, les
bougies incohérentes, les variations hors limite (et celles qu'un détachement
de dividende retenu explique), les anomalies de `d.anomalies()`. Sans titre :
toute la cote.

**Résultat attendu (observé le 2026-09-25) :**

```
       seances  presence  sans_echange  volume_nul  plates  figees  incoherentes  hors_limite ...
SNTS       972     0.999             1           1   0.226   0.148             0            1
ETIT       972     0.999             1           1   0.622   0.661             0            0
UNLC       972     0.606           383           1   0.632   0.338             0            0
Dernière séance lue : 2026-09-25
```

| Colonne | Ce qu'elle mesure | Que faire |
|---|---|---|
| `sans_echange` | séances BRVMC sans ligne pour le titre | rien : `d.rendements()` les gère ; au-delà de 40 % d'illiquidité, `d.univers()` écarte le titre |
| `volume_nul` | ligne présente, volume 0 | voir la date : le 2025-11-07, 47 lignes ont un cours qui bouge et un volume nul, c'est un volume manquant |
| `plates` | ouverture = plus haut = plus bas = clôture | ETIT 62 % : ATR et Bollinger n'y veulent rien dire (skill `pandas-ta`) |
| `figees` | plus de 3 clôtures égales de suite (règle de `data_loader`) | titre à écarter des calculs de rendement |
| `incoherentes` | plus haut sous plus bas, clôture ou ouverture hors bornes | 0 sur toute la table au 2026-09-25 ; si ce chiffre bouge, le chargement a changé |
| `hors_limite`, `dont_detachement` | variation au-delà de 8 % (limite de 7,5 % et arrondi au pas), détachement d'un dividende retenu à ±5 séances | lire le détail (étape 2) avant de conclure ; un détachement dont le montant n'est pas retenu (BOA, SIBC, SLBC de 2020 à 2024) n'explique rien et y figure à part |
| `allers_retours`, `ruptures` | variations de plus de 40 %, qualifiées | section 3 |
| `hors_calendrier` | date présente pour le titre, absente de BRVMC | 2020-08-20 seulement ; `d.cours()` la garde |

### Étape 2 : le détail d'un titre

```bash
.venv/Scripts/python -W ignore .claude/skills/ohlcv-processing/scripts/controler_cotations.py SGBC --detail
```

**Ce que ça fait :** liste chaque variation hors limite avec le détachement
retenu le plus proche (`detachement_proche`) et, à part, un détachement non
retenu (`detachement_non_retenu`), puis les anomalies.

**Résultat attendu (observé) :** pour SGBC, entre autres, l'aller-retour du
2009-10-08 (-52,5 %) et la rupture du 2009-10-12 (+110,5 %).

## 3. Traiter une anomalie

On ne corrige jamais un cours à la main : on choisit la période, ou on écarte
le titre.

| Cas | Observé | Traitement |
|---|---|---|
| aller-retour | 44 depuis 2008, dont ONTBF de 2014 à 2018 | commencer après : `debut=` ; ne pas traverser la période |
| rupture | 49, dont UNXC 2014-2015, SLBC 2014, PALC 2017 | vérifier la cause (division, détachement exceptionnel) ; à défaut, couper l'historique à la rupture |
| détachement | 1 : FTSC 2025-09-26 (-41,9 %), dividende exceptionnel de 1 320 FCFA retenu | rien en cours ajustés (`d.cours(ajuste=True)`) ; en cours bruts, ne pas traverser la date |
| hors limite sans détachement | fréquent avant 2019 (jusqu'à +30 %), 3 à 24 par an depuis | le signaler ; la règle de limite et son historique sont **à confirmer** |
| volume manquant | 2025-11-07, toute la cote | exclure la date des moyennes de volume |
| séance sans aucune ligne | 2025-02-27 : indices publiés, aucune action | laisser le trou ; cause à confirmer |

```python
an = d.anomalies("UNXC")
coupure = an.loc[an["type"] == "rupture", "date"].max()
px = d.cours("UNXC", debut=coupure)          # historique pris après la dernière rupture
```

## 4. Aligner plusieurs titres

`d.cours()`, `d.rendements()`, `d.echanges()` et `d.volumes()` sont déjà
alignés sur `d.seances()` (dates de BRVMC, plus toute date portée par un
titre). Ne pas réaligner par jointure.

| Geste | Effet mesuré (43 titres de l'univers, depuis 2023) |
|---|---|
| `r.dropna()` sur tout le tableau | garde 183 séances sur 972 |
| calcul par paire, sur les dates communes | ce que font `d.mesures.beta_glissant` et `r.corr(min_periods=…)` |
| `r.fillna(0)` | faux : voir brvm-quant, section 8 |

## 5. Rééchantillonner en semaines ou en mois

```bash
.venv/Scripts/python -W ignore .claude/skills/ohlcv-processing/scripts/reechantillonner.py UNLC --frequence W-FRI --debut 2023-01-01
```

**Ce que ça fait :** barres hebdomadaires tirées des seules séances d'échange,
avec le nombre de séances échangées, la date réelle de la dernière clôture et
une marque « en cours » ; puis la volatilité hebdomadaire annualisée avec 52.

**Résultat attendu (observé le 2026-09-25) :**

```
UNLC en W-FRI : 195 périodes, 20 sans aucun échange, 139 incomplètes, 0 en cours
Volatilité annualisée (52 périodes par an) : 75.65 % avec les NaN, 71.56 % si on les remplace par 0 (faux)
Pour comparaison, quotidien par d.mesures : 60.02 %
```

| Règle | Pourquoi |
|---|---|
| partir de `d.ohlcv(code, calendrier=False)` | une barre reportée n'a pas d'ouverture réelle |
| une période sans échange garde des cours NaN | une barre plate inventée tire la volatilité vers le bas |
| `derniere_seance` plutôt que le libellé | `W-FRI` libelle au vendredi même férié |
| écarter une période `en_cours` d'un calcul | la semaine ou le mois n'est pas fini |
| annualiser avec 52 ou 12 | `d.mesures` annualise avec 252 : ne lui passer que du quotidien |

En Python : `barres(code, frequence)` et `rendements_periodes(codes, frequence)`
du script, importables.

## 6. La séance du jour

Les CSV de `data/actions` sont complétés par le scraping quotidien de l'app
(`scraper_brvm.py`, page Importation). Une ligne datée du jour, récupérée
avant la clôture diffusée vers 15 h 15 UTC, peut être provisoire : la
vérifier avant de s'en servir. L'app ne garde pas de relevé en cours de
séance. `donnees.py --verifier` (brvm-quant) donne la dernière séance lue et
les titres en retard sur BRVMC.

## 7. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| indicateur calculé sur `d.ohlcv(code)` avec calendrier | ATR et Bollinger écrasés : NATR médian d'UNLC 0,91 % au lieu de 2,45 % |
| `fillna(0)` ou `ffill()` puis `pct_change()` | volatilité et corrélations trop basses ; UNLC hebdomadaire 71,6 % au lieu de 75,7 % |
| `resample("W").last()` sur `d.cours()` | une semaine sans échange rend 0 au lieu de NaN |
| supprimer une ligne aberrante | décale toutes les fenêtres glissantes qui la traversent |
| interpoler un cours | un prix auquel personne n'a échangé |
| rendement à travers une rupture | chute ou bond fictif de 40 à 80 % |
| le volume nul du 2025-11-07 pris pour un jour sans échange | liquidité de toute la cote sous-estimée ce jour-là |
| ligne du jour scrapée avant la clôture | un cours provisoire figé dans un test |

## 8. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/controler_cotations.py` | tableau de qualité, `--detail` |
| `scripts/reechantillonner.py` | barres par semaine ou par mois, rendements par période |
| `references/qualite_et_calendrier.md` | mesures sur toute la table, dates particulières, alias de fréquence |
