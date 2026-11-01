---
name: vectorbt
description: >
  Charger brvm-quant d'abord. Tester une stratégie acheteuse sur des actions
  BRVM avec vectorbt 0.28 : signal à la clôture de J exécuté en J+1, aucun ordre
  un jour sans échange, jamais de vente à découvert, frais de 1 % par ordre
  testés aussi à 0,5 % et 1,5 %, annualisation sur 252 séances, comparaison à
  l'achat-conservation du même titre et à BRVMC. À UTILISER dès qu'il s'agit de
  simuler une stratégie, d'en comparer plusieurs ou d'en balayer les paramètres
  sur un titre ou un panier de titres BRVM, avant toute validation
  walk-forward.
---

# Tester une stratégie avec vectorbt

> **Un test n'est recevable que s'il exécute en J+1, n'achète qu'un jour
> d'échange, ne vend jamais à découvert, et se compare à l'achat-conservation
> du même titre sur les mêmes séances.**

vectorbt simule toutes les variantes d'une stratégie en une passe. Ses réglages
par défaut supposent un autre marché : 365 jours par an, exécution à la clôture
du signal, positions courtes permises. `scripts/regles_brvm.py` les remplace
une fois pour toutes ; les skills strategy-framework, walk-forward-validation
et signal-classification l'importent aussi.

---

## 0. Avant de commencer

**Charger `brvm-quant`** : il dit où sont les données, quel Python, et ce que la
BRVM interdit. Cette skill ne le répète pas.

| | |
|---|---|
| Python | `.venv/Scripts/python` : vectorbt 0.28.5, plotly 6.9, pandas 2.3, pandas_ta 0.4.71b0 |
| Versions | **plotly 7 casse vectorbt** : ne rien mettre à jour dans ce venv |
| Données | `donnees.py` de brvm-quant, que `regles_brvm` importe (`from regles_brvm import d`) |
| Calcul lourd | `.venv/Scripts/python …` |
| Dossier | `.claude/skills/vectorbt/scripts` |

```python
import sys
sys.path.insert(0, ".claude/skills/vectorbt/scripts")
import regles_brvm as rb          # règle vectorbt à 252 séances dès l'import
from regles_brvm import d         # le module de données de brvm-quant
```

## 1. Ce que `regles_brvm` change

| Règle | vectorbt par défaut | Réglage BRVM | Où |
|---|---|---|---|
| annualisation | `year_freq` = 365 jours | 252 jours, `freq="1D"` (une ligne par séance) | à l'import |
| sens | long et court selon l'appel | `direction="longonly"` | `simuler()` |
| exécution | au prix de la ligne du signal | position voulue décalée d'une séance | `ordres()` |
| jour sans échange | ordre exécuté au cours reporté | ordre reporté à la séance d'échange suivante | `ordres()` |
| quantité | fractions de titre | titres entiers (`size_granularity=1`) | `simuler()` |
| frais | 0 | `d.FRAIS_ALLER` (1 %, taux retenu), puis 0,5 % et 1,5 % | `bilan()` |
| référence | aucune | achat-conservation (mêmes règles) et BRVMC | `bilan()` |
| mesures citées | celles de vectorbt | `d.mesures`, le code de BRVM app | `mesures()` |

> On écrit une **position voulue** (vrai quand on veut détenir le titre après
> la clôture de J), pas un croisement. Un croisement est un événement : s'il
> tombe un jour sans échange, le masquer le perd. Une position voulue attend
> simplement la séance suivante.

## 2. Tester une stratégie

### Étape 1 : écrire la position voulue

```python
import vectorbt as vbt
cl  = d.cours("SNTS", "2010-01-01").iloc[:, 0].dropna()      # clôtures, jours sans échange reportés
ech = d.echanges("SNTS", "2010-01-01").iloc[:, 0].reindex(cl.index, fill_value=False)
voulu = vbt.MA.run(cl, 20).ma > vbt.MA.run(cl, 100).ma.to_numpy()
```

**Ce que ça fait :** vrai tant que la moyenne de 20 séances dépasse celle de
100. Les indicateurs ne lisent que le passé : ils se calculent sur toute la
série sans fuite.

### Étape 2 : simuler et comparer

```python
b = rb.bilan("MM20/MM100 sur SNTS", cl, voulu, ech)   # prix=d.cours(..., champ="ouverture") pour l'ouverture de J+1
rb.afficher(b)
pf = rb.simuler(cl, voulu, ech)                        # le portefeuille vectorbt, pour pf.trades, pf.plot()
```

**Ce que ça fait :** simule la stratégie, l'achat-conservation du même titre
avec les mêmes règles et BRVMC sur les mêmes séances, puis refait la
stratégie à 0,5 % et 1,5 % de frais.

### Étape 3 : l'exemple complet

```bash
cd .claude/skills/vectorbt/scripts
.venv/Scripts/python -W ignore exemple_test.py --titre SNTS
```

**Ce que ça fait :** croisement MM20/MM100, RSI(14) 30/70 et cassure 50/20 sur
le titre. Options : `--prix ouverture`, `--dividendes` (valorisation en cours
ajustés des dividendes retenus, `d.cours(ajuste=True)`), `--json fichier`.

**Résultat observé le 2026-09-26** (extrait, données jusqu'au 2026-09-25) :

```
Croisement MM20/MM100 sur SNTS, exécution cloture J+1, cours bruts | 2010-01-04 au 2026-09-25 | 4264 séances | exécution J+1, frais 1.0% par ordre
                       Rdt annuel Volatilité  Sharpe  Perte max
  Stratégie                 2.04%     16.04%    0.02     61.73%
  Achat-conservation        7.52%     22.20%    0.30     63.55%
  BRVMC (sans frais)        8.68%     11.53%    0.51     61.85%
  Opérations : 27 ; réussite : 26.9 % ; exposition : 53.8 % des séances
  ⚠️ 27 opérations : moins de 30, ce test ne prouve rien.
```

Seize ans de SNTS donnent 27 opérations : c'est l'ordre de grandeur normal
d'une stratégie de tendance sur un titre BRVM.

## 3. Balayer des paramètres

```bash
.venv/Scripts/python -W ignore \
    balayage_parametres.py --titre SNTS
```

**Ce que ça fait :** 28 couples de moyennes (fenêtres 5 à 200), choisis sur
70 % des séances et jugés sur les 30 % suivants. Affiche le rang, sur la
période de test, de la combinaison retenue.

**Résultat observé le 2026-09-25 :** MM100/MM200 retenue avec un Sharpe
d'apprentissage de 0,13, puis 1,07 en test (2021-2026, marché haussier) pour
3 opérations. Le test dit surtout que la période de test était bonne.

Le nombre de combinaisons essayées est le **nombre d'essais** à déclarer au
Sharpe dégonflé : suite dans `walk-forward-validation`.

## 4. Ce que le test ne voit pas

| Limite | Effet | Que faire |
|---|---|---|
| liquidité | vectorbt achète tout au cours, quel que soit le volume | comparer la taille visée à `volume_median_fcfa` de `d.liquidite()` |
| dividendes | le cours brut ignore des rendements médians de 6,7 % (ORAC) à 10,7 % (SGBC) dans `data/dividendes` | `--dividendes` ; sans lui, une stratégie peu investie paraît meilleure qu'elle n'est face à l'achat-conservation. Seuls les dividendes retenus comptent : un montant d'avant une division du nominal multiplierait l'historique par 0,08 (SITAB avant le 2016-06-07) |
| prix d'exécution | SNTS, MM20/MM100, 2015-2026 : -0,1 % à la clôture de J+1, -7,1 % à l'ouverture | tester les deux (`--prix ouverture`) |
| stops | `sl_stop` sort le jour même du franchissement, sans le délai J+1 ; la variation est limitée à ±7,5 % par séance | écrire le stop dans la position voulue (`cl < prix_entree * 0.9`) |
| liquidités | la trésorerie ne rapporte rien ; `d.mesures.sharpe` retire pourtant 3 % l'an | pénalise un peu les stratégies peu investies ; le dire |
| `pf.stats()` | durées comptées en séances mais affichées en « days » | lire « 2895 days » comme 2895 séances |
| calendrier | 13 séances BRVMC un 25 décembre ou un 1er janvier, cours recopiés de la veille (SNTS 2015-12-25) | sans effet sur les ratios ; ne pas lire une opération datée de Noël comme réelle |

## 5. Quelle mesure citer

| Mesure | Pour | Pas pour |
|---|---|---|
| `pf.sharpe_ratio()`, `pf.stats()` | classer des variantes entre elles | un chiffre montré à l'utilisateur (écart-type sur n-1, taux sans risque nul) |
| `rb.mesures(valeur)` | tout chiffre cité : il appelle `d.mesures`, comme BRVM app | |
| rendement annuel | durée calendaire, comme `risque.calmar` | |

## 6. Les erreurs qui coûtent le plus

| Erreur | Ce qu'elle produit |
|---|---|
| `from_signals(cl, entrees, sorties)` sans décalage | exécution au cours qui a produit le signal : performance impossible |
| `year_freq` laissé à 365 jours | Sharpe et volatilité gonflés de 20 % |
| masquer un croisement par `echanges` | ordres perdus les jours sans échange |
| `direction="both"` ou `short_entries` | vente à découvert, interdite |
| frais à 0,1 % copiés d'un exemple crypto | stratégies actives rentables sur le papier |
| choisir la meilleure de 28 combinaisons et citer son Sharpe | chiffre gonflé par le choix : le dégonfler |
| conclure sur moins de 30 opérations | un tirage au sort |
| titre écarté par `d.univers()` (ETIT : 61 % illiquide) | cours figés pris pour de la stabilité |

## 7. Fichiers

| Fichier | Rôle |
|---|---|
| `scripts/regles_brvm.py` | les règles : `ordres`, `simuler`, `mesures`, `bilan`, `afficher` |
| `scripts/exemple_test.py` | trois stratégies classiques sur un titre |
| `scripts/balayage_parametres.py` | grille de moyennes, apprentissage puis test |
| `references/api_vectorbt.md` | les appels vectorbt 0.28 vérifiés, et ce qu'ils supposent |
