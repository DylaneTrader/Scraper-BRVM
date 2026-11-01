---
name: brvm-quant
description: >
  Socle de toutes les skills quant de BRVM app : environnement Python du
  projet, module `donnees.py` qui lit le dossier `data/` de l'application
  (cours, indices, fiches société, fondamentaux, dividendes, actualités,
  portefeuilles simulés et stratégies enregistrées), module `mesures.py` aux
  conventions de l'app, règle de régime, et contraintes du marché BRVM
  (séances, exécution en J+1, limite de ±7,5 %, titres figés, frais).
  À CHARGER EN PREMIER dès qu'une analyse quantitative porte sur des actions,
  des indices ou des portefeuilles BRVM, avant toute autre skill quant.
---

# Socle quant de BRVM app

> **Une seule source : le dossier `data/` de BRVM app, lu par `donnees.py`.
> Aucune base, aucun serveur, aucune écriture dans `data/`.**

## 1. Environnement

| | |
|---|---|
| Dossier de travail | la racine de BRVM app |
| Python | `.venv/Scripts/python -W ignore` (Python 3.14 du projet) |
| Scripts des skills | `.claude/skills/<skill>/scripts/` |
| Socle | `.claude/skills/brvm-quant/scripts/` : `donnees.py`, `mesures.py`, `regime.py` |
| Autre emplacement des données | variable d'environnement `BRVM_APP_DIR` |

Paquets ajoutés au `.venv` pour les skills : pandas-ta 0.4 (installé
`--no-deps`, il épingle un numba sans Python 3.14 ; numba 0.65 convient),
quantstats, lightgbm, xgboost, shap, mplfinance. vectorbt 0.28, statsmodels,
arch, TA-Lib, scikit-learn et matplotlib étaient déjà là. hmmlearn ne
s'installe pas sous Python 3.14 : le HMM de `regime-detection` passe par
statsmodels.

Depuis un script ou un bloc Python lancé à la racine de l'app :

```python
import sys
sys.path.insert(0, ".claude/skills/brvm-quant/scripts")
import donnees as d
```

Un script de skill fait de même par un chemin relatif à son fichier
(`Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"`).

## 2. `donnees.py`

Titres au format de l'app : `SNTS.sn`, `SGBC.ci` ; `d.tickers("SNTS")`
complète le code. Indices : `BRVMC`, `BRVM30`, `BRVM-TEL`…

| Fonction | Rend | Source |
|---|---|---|
| `tickers(codes=None)` | codes complets ; tous si vide ; KeyError si inconnu | `data/actions/` |
| `codes_indices()` | codes des indices | `data/indices/` |
| `seances(debut, fin)` | calendrier des séances : les dates de BRVMC | `data/indices/BRVMC_historique.csv` |
| `cours(codes, debut, fin, champ="cloture", ajuste=False)` | une colonne par titre sur les séances ; clôture reportée les jours sans échange ; `ajuste` : dividendes retenus réinvestis | CSV + `dividendes_retenus()` |
| `echanges(codes, debut, fin)` | booléens : le titre s'est-il échangé | CSV |
| `rendements(codes, debut, fin)` | rendement d'une séance d'échange à la précédente, NaN sinon | CSV |
| `volumes(codes, debut, fin)` | FCFA par séance, 0 sans échange | CSV |
| `ohlcv(code, debut, fin, calendrier=True)` | OHLCV ; `calendrier=False` : lignes présentes seulement | CSV |
| `indices(codes, debut, fin)` | clôtures d'indices sur leurs dates ; code inconnu : colonne vide | `data/indices/` |
| `liquidite(codes, debut, fin)` | `seances`, `echanges`, `part_illiquide`, `volume_median_fcfa`, `ecarte` | CSV + `quant/data_loader.py` |
| `univers(debut, fin)` | titres dont la part illiquide ne dépasse pas 40 % | idem |
| `anomalies(codes, debut, fin)` | variations de plus de 40 % : `aller-retour`, `détachement` (un dividende retenu explique la baisse, FTSC le 2025-09-26) ou `rupture` | CSV + `dividendes_retenus()` |
| `actions()` | nom, secteur, pays, ISIN, nombre d'actions, flottant | `data/societes/` |
| `fondamentaux(codes)` | par exercice : CA, RN (M FCFA), BNPA, croissances, dividende, `per_publie` | `data/fondamentaux/` |
| `dividendes(codes)` | exercice, détachement, paiement, montant net au nominal des cours (`montant_publie_fcfa`, `rapport_division` : montant publié et rapport appliqué par le scraper) ; contrôle de l'app : `part_du_cours`, `baisse_du_jour`, `date_baisse`, `retenu`, `connu_le` (section 3) | `data/dividendes/dividendes.csv` + `lecture_donnees.py` |
| `dividendes_retenus(codes)` | les lignes `retenu` : seuls dividendes à créditer (cours ajustés, rendement, baisse expliquée) | idem |
| `nouvelles(motifs, debut, fin)` | articles Sikafinance (titre, contenu, date UTC, url) | `data/news/actualites_brvm.csv` |
| `plafond_emetteur(ticker)` | 15 %, ou 20 % au-delà de 10 % de la capitalisation | fiches + cours |
| `strategies()` | stratégies de la page Stratégie | `data/strategies.json` |
| `portefeuilles()`, `positions(nom)`, `valeur_portefeuille(nom, dividendes=True)` | portefeuilles de la page Simulation, quantités détenues, valeur quotidienne : calcul de `quant/simulation.py` (celui de la page), ventes et dividendes retenus compris | `data/portefeuilles.json` + `data/dividendes/` |

Constantes : `SEANCES_PAR_AN` 252, `FRAIS_ALLER` 1 % par ordre (frais par
défaut des portefeuilles simulés), `TAUX_SANS_RISQUE` 3 % (celui de
`quant/portfolio.py`), `LIMITE_VARIATION` 7,5 %, `SEUIL_ANOMALIE` 40 %,
`COURS_FIGE_SEANCES` 3 et `PART_ILLIQUIDE_MAX` 40 % (repris de
`quant/data_loader.py`, importé tel quel), `DIVIDENDE_MAX` 15 % et
`CONFIRMATION` 60 % (repris de `lecture_donnees.py`), `PLAFOND_EMETTEUR` 15 %.

## 3. Contraintes du marché

- **Séances** : un jour sans échange est une ligne absente du CSV du titre.
  Jamais de `fillna(0)` sur des rendements : `rendements()` pose un NaN, et
  le rendement suivant couvre toute l'absence.
- **Exécution** : un signal calculé sur la clôture de J s'exécute au plus
  tôt en J+1, et seulement un jour où le titre s'échange.
- **Limite de variation** : ±7,5 % par séance. Un stop glisse : il se
  déclenche sur la clôture et part en J+1, parfois plusieurs séances plus tard.
- **Titres figés** : plus de 3 clôtures égales = cours figé (règle de
  `quant/data_loader.py`). Au-delà de 40 % de séances illiquides, le titre
  sort de `univers()` : ses indicateurs et sa volatilité ne disent rien.
- **Plus haut = plus bas = clôture** souvent (surtout avant 2019) : ATR, ADX,
  stochastique et estimateurs sur cours extrêmes sont à lire avec prudence.
- **Dividendes** : détachements importants (SNTS : 5 à 7 % par an) ; dire si
  une performance est brute ou `ajuste=True`, et ne l'ajuster que sur un mois
  ou plus. Seuls les dividendes `retenu` se créditent (règle de l'app,
  `lecture_donnees.dividendes_controles`) : au-delà de 15 % du cours de la
  veille, un montant n'est retenu que si le cours a baissé d'au moins 60 % de
  ce montant. Au 2026-10-01, elle en écartait 45 : des montants de 2016 à
  2024 publiés avant un fractionnement ou une attribution gratuite que les
  cours intègrent (SITAB le 2016-06-07 : 8 150 FCFA pour un cours de
  8 825 FCFA, fractionnement par 20 en 2018). Le scraper les ramène désormais
  au nominal actuel (`operations_titres.INTEGREES`, 407,50 FCFA pour SITAB ;
  `montant_publie_fcfa` garde le montant publié) : une fois `dividendes.csv`
  régénéré, la règle n'en écarte plus. Le dividende exceptionnel de FTSC
  (1 320 FCFA le 2025-09-26, cours en baisse de 42 %) est retenu. Une variable
  datée part de `connu_le`, pas du détachement : au-delà de 15 % du cours, le
  verdict attend la clôture qui confirme la baisse.
- **Brut ou net** : depuis l'exercice 2024, un dividende ivoirien est publié
  brut (`montant_brut_fcfa`, `nature_montant`) ; `montant_net_fcfa` en est le
  net au taux du profil fiscal (`fiscalite.py` : particulier 12 % par défaut
  dans les skills, personne morale ou institutionnel 10 % ; dans l'app, le
  profil du membre et les taux de l'administrateur). FTSC 2025-09-26 :
  1 320 FCFA bruts, 1 161,60 nets pour un particulier. Le dire avec chaque
  rendement de dividende. Une date de détachement manquante est estimée
  2 séances avant le paiement (`detachement_estime`) ; `correction` porte le
  motif d'une correction vérifiée (`scraper/corrections_dividendes.csv`).
- **Ruptures** : `anomalies()` ; ne jamais calculer un rendement à travers une
  rupture (PALC le 2017-11-06 : −52,2 %). Le −41,9 % de FTSC le 2025-09-26 est
  un `détachement` : `ajuste=True` le corrige.
- **Divisions du nominal** : appliquées au chargement par `operations_titres.py`
  de l'app (cours ÷ rapport, volumes et quantités des portefeuilles × rapport,
  dividendes de `dividendes()` ÷ rapport, avant la première séance au nouveau
  nominal) ; SNTS : une action devient dix le 2026-10-26. Une nouvelle division
  s'inscrit dans cette table, jamais en modifiant `data/`.
- **Pas de vente à découvert, pas de levier** : stratégies acheteuses seulement.
- **Frais** : 1 % par ordre, testés aussi à 0,5 % et 1,5 %.
- **Corrélations et covariances** : sur des dates où les deux titres ont
  coté ; des titres peu échangés sous-estiment les corrélations.

## 4. Données disponibles et absentes

Présentes dans `data/` : OHLCV quotidien de 47 actions et 13 indices depuis
2008, fiches société, fondamentaux 2021-2025 (Sikafinance), dividendes,
actualités Sikafinance (depuis le 2025-10-16, rattachées à aucun titre),
portefeuilles simulés et stratégies de l'app.

Absentes : VL de fonds, positions et ratios réglementaires de FCP, carnet
d'ordres, cotation en cours de séance, dates de publication des comptes,
réseaux sociaux. Une skill ne les invente pas : elle le dit.

Fraîcheur : la dernière séance lue est celle du dernier scraping de l'app
(`d.seances().max()`) ; la citer avec chaque chiffre.

Qualité : la skill **brvm-data-quality** contrôle tout `data/` (fraîcheur,
cotations, divisions du nominal, dividendes, fiches) et le confronte à
brvm.org, à Sikafinance et aux bulletins officiels de la cote ; ses cas déjà
expliqués sont dans `brvm-data-quality/references/cas_connus.md`.

## 5. Règles de conduite

- **Lecture seule** : aucune skill n'écrit dans `data/`. Une stratégie ou un
  portefeuille se propose (JSON à coller), l'utilisateur l'enregistre par la
  page de l'app.
- **Une définition par notion** : la règle de régime est celle de l'app,
  `quant/regime.py` (méthode `mm_50_200_filtre`, page Overview), exposée par
  `brvm-quant/scripts/regime.py` ; les cours figés `quant/data_loader.py`, les
  mesures `mesures.py` ; les dividendes à créditer
  `lecture_donnees.dividendes_controles` (colonne `retenu` de
  `d.dividendes()`). Une skill ne crée pas de méthode concurrente ; une
  nouvelle méthode reste une étude tant que l'utilisateur ne l'a pas adoptée.
- Les décisions (inscrire une stratégie, changer une méthode) appartiennent à
  l'utilisateur.

## 6. `mesures.py`

Conventions de l'app (`utils.py`, pages Performances & Risques et Simulation
Portefeuille) : écart-type sur n-1, 252 séances par an.

| Fonction | Unité |
|---|---|
| `rendements(valeurs)` | fractions |
| `volatilite_annualisee(r)` | % |
| `sharpe(r, taux)`, `sortino(r, taux)` | ratio ; taux 0 = chiffre de la page Simulation |
| `var_historique(r, 0.95)` | fraction négative ; None sous 20 observations |
| `drawdown_maximum(valeurs)` | % positif |
| `courbe_drawdown([(date, valeur)])` | % ≤ 0 |
| `calmar(perf_pct, jours, dd_pct)` | ratio |
| `correlation(a, b)` | alignées par la fin ; None sous 31 observations |
| `beta_glissant(prix, prix_ref, fenetre)` | [(date, bêta)] ; None sous 20 observations |

Les ratios de vectorbt et de quantstats servent à classer ou comparer, jamais
à citer.

## 7. Ce qui fait une preuve

- Moins de 30 opérations : un test ne prouve rien.
- Plusieurs variantes essayées : Sharpe dégonflé et validation glissante
  (`walk-forward-validation`) avant de conclure.
- Fenêtres qui se chevauchent : dire l'effectif réel d'observations
  indépendantes.
- Toujours comparer à l'achat-conservation du même titre et à BRVMC.

## 8. Chiffres cités dans les skills

Les résultats « observés » des skills ont été relevés sur une base plus
récente (jusqu'au 2026-09-25) que le `data/` de l'app (dernier scraping) :
les chiffres diffèrent un peu, les ordres de grandeur et les conclusions
tiennent. Ceux que le contrôle des dividendes a changés (feature-engineering,
balayage de mean-reversion) ont été refaits sur les données du 2026-10-01.
Refaire le calcul avant de citer un chiffre.
