# Scraper BRVM

Dépôt de données BRVM (Bourse Régionale des Valeurs Mobilières), indépendant de
toute application et de tout rapport : scraping quotidien des cours, sociétés,
fondamentaux, dividendes et news, règles communes de lecture (divisions du
nominal, IRVM, contrôle des dividendes), modules quantitatifs, skills Claude
Code (`.claude/`) et base PostgreSQL
relationnelle pour interroger l'ensemble par requêtes SQL.

Les scrapers, les traitements et les données sont alignés sur
`DylaneTrader/brvm-app` au 29/10/2026.

## Composants

### 1. Scrapers (`scraper/`)

| Script | Source | Fonction | Sortie |
|---|---|---|---|
| `scraper_brvm.py` | sikafinance.com | Historique OHLCV des actions et indices (relecture des 10 derniers jours, nouvelles introductions détectées) | `data/actions/*.csv`, `data/indices/*.csv`, `data/maj.json` |
| `scraper_indice_rt.py` | brvm.org | Clôture quotidienne du BRVM Composite Total Return (dividendes réinvestis), absent de sikafinance ; séance datée par la clôture du Composite, rien n'est écrit sans correspondance | `data/indices/BRVMC_TR_historique.csv` |
| `scraper_info_societes.py` | sikafinance.com | Fiches sociétés (capi, flottant, secteur, etc.) | `data/societes/*.json`, `data/indices/*_info.json` |
| `scraper_fondamentaux.py` | sikafinance.com | Fondamentaux 5 ans (CA, RN, BNPA, PER, dividende) | `data/fondamentaux/*.json` |
| `scraper_dividendes.py` | brvm.org + sikafinance.com | Dividendes (à venir/passés) fusionnés, au nominal actuel, brut et net d'IRVM, corrections de `corrections_dividendes.csv` | `data/dividendes/*.csv`, `*.json`, `data/avis_dividendes/` |
| `scraper_news_brvm.py` | sikafinance.com | News financières BRVM | `data/news/*.csv` |
| `scraper_rapports_societes.py` | brvm.org | Catalogue des rapports publiés par les sociétés cotées (états financiers, rapports d'activité, CAC...), classés par type, période et exercice | `data/rapports_societes/catalogue.csv` |
| `extraction_rapports.py` | PDF de brvm.org | Texte des rapports chiffrés et indicateurs lus dans leurs tableaux (CA ou PNB, résultats, bilan, flux de trésorerie, créances clients, titres de placement, revenus financiers, dettes financières courantes et non courantes...), en millions de FCFA, contrôlés contre `data/fondamentaux` ; un bilan présenté actif et passif côte à côte est lu des deux côtés | `data/rapports_societes/documents.csv`, `chiffres.csv`, `textes/` |

Modules partagés (aussi dans `scraper/`) :

| Module | Rôle |
|---|---|
| `brvm_tickers.py` | Liste centralisée des tickers (49 actions, 13 indices) et découverte des nouvelles cotations |
| `brvm_emetteur_mapping.py` | Mapping émetteur BRVM ↔ ticker ↔ nom canonique |
| `brvm_common.py` | Helpers HTTP/logging/parsing communs aux scrapers |
| `conformite.py` | Session « polie » : robots.txt, Crawl-delay (10 s pour brvm.org), journal `data/sources_conformite.json` |
| `corrections_dividendes.csv` | Corrections de dividendes confirmées à la main |

Règles communes de lecture (racine du dépôt), sans interface :

| Module | Rôle |
|---|---|
| `operations_titres.py` | Divisions du nominal (Sonatel ÷ 10 le 26/10/2026) : cours, volumes, dividendes et nombre de titres au dernier nominal |
| `fiscalite.py` | IRVM sur les dividendes : brut et net selon le profil (particulier 12 %, institutionnel 10 %) |
| `lecture_donnees.py` | Lecture seule de `data/` ; dividendes contrôlés contre les cours (`dividendes_retenus`) |
| `typographie.py` | Aucun tiret cadratin dans ce que le dépôt publie |

### 2. Signaux & composition (`pipeline/`)

| Script | Fonction | Sortie |
|---|---|---|
| `generate_signals.py` | Signaux Prophet + Black-Litterman (+ backtest) | `data/signals/*` |
| `build_signals_history.py` | Historique pluriannuel des signaux | `data/signals/*` |
| `build_composition_flottante.py` | Composition flottante des indices, au dernier nominal | `Composition_flottante.xlsx` |
| `export_brvm_py.py` | Export des données de marché traitées pour le paquet `brvm-py`, dont la composition quotidienne des indices (BRVM Composite et indices sectoriels, contrôlée contre les indices publiés), le catalogue des rapports des sociétés et leurs chiffres fiables (contrôle concordant ou sans référence, unité annoncée ou calée, une lecture par indicateur) | dossier passé en argument |

Le moteur quantitatif est dans `quant/` : backtest, covariance, portfolio,
signals, et les mesures de BRVM app (beta, regime, fear_greed, performances,
simulation). La suite `tests/` couvre scrapers, lecteurs et modules quant.

### 3. Base de données (`database/`)

Les fichiers plats de `data/` sont chargés dans une base relationnelle
PostgreSQL (`brvm`) : 7 tables reliées par clés étrangères, import idempotent
(rejouable sans créer de doublons), et un rapprochement automatique, mais
volontairement prudent, entre les articles de news et les sociétés
concernées.

| Fichier | Rôle |
|---|---|
| `database/schema.sql` | Schéma relationnel : 7 tables, clés étrangères, contraintes de cohérence (`CHECK`) |
| `database/import_data.py` | Import/upsert de `data/` vers PostgreSQL (`ON CONFLICT` → rejouable sans doublons) |
| `database/link_news.py` | Rapprochement news ↔ actions par mots-clés, uniquement quand une seule société correspond au titre |
| `database/test_queries.sql` | 10 requêtes d'exemple (jointures, CTE, window functions) |

**Schéma** : deux tables pivot (`actions`, `indices`) référencées par les
autres :

```
actions ──┬── historique_actions   (cours quotidiens)
          ├── dividendes           (par exercice)
          ├── fondamentaux         (CA, RN, BNPA, PER par année)
          └── news                 (articles liés, si identifiés)

indices ──┴── historique_indices   (cours quotidiens)
```

**Volumétrie actuelle** : 48 actions, 13 indices, 152 000+ lignes de cours
(actions + indices), 326 dividendes, 239 lignes de fondamentaux, 5 600+
articles de news (dont 230 liés automatiquement à une société sans
ambiguïté).

### 4. Consommateurs

Ce dépôt ne contient ni application, ni rapport, ni étude. Ils lisent ses données :

- `DylaneTrader/brvm-app` (application), qui les recopie par son workflow `sync-donnees.yml` ;
- `DylaneTrader/Reporting` (simulateur, tableau de bord, Power BI, dossier `brvm/`) ;
- `DylaneTrader/BRVM-Recherche` (études destinées à publication), à un commit figé. Le paquet public `brvm-py` reçoit un export traité
(`publish-brvm-py.yml`).

## Installation

```bash
pip install -r requirements.txt
```

## Utilisation

### Scrapers (manuels)

```bash
python scraper/scraper_brvm.py             # cours actions + indices
python scraper/scraper_info_societes.py    # fiches sociétés
python scraper/scraper_fondamentaux.py     # fondamentaux 5 ans
python scraper/scraper_dividendes.py       # dividendes (brvm.org + sikafinance.com)
python scraper/scraper_news_brvm.py        # news
python scraper/scraper_rapports_societes.py         # catalogue des rapports (première page ; `complet` : tout)
python scraper/extraction_rapports.py --depuis 2018  # chiffres des PDF ; `relire` sans réseau, `ocr` pour les scans
```

### Signaux et tests

```bash
python pipeline/generate_signals.py         # signaux + portefeuille
python -m pytest tests -q                   # scrapers, lecteurs, modules quant, skills
```

### Skills

- `.claude/` : skills et agent Claude Code (qualité des données, analyses
  quant) ; voir [.claude/README.md](.claude/README.md).

### Base de données

```bash
createdb brvm
psql -d brvm -f database/schema.sql

export PGHOST=localhost PGDATABASE=brvm PGUSER=postgres PGPASSWORD=...
python database/import_data.py     # import complet (rejouable)
python database/link_news.py       # rapprochement news <-> actions
```

### Rapports des sociétés cotées

brvm.org publie pour chaque émetteur ses états financiers, rapports d'activité et rapports des commissaires
aux comptes en PDF (`brvm.org/fr/rapports-societe-cotes/<slug>`, slug rattaché au ticker dans
`brvm_emetteur_mapping.py`). `extraction_rapports.py` garde le texte de chaque PDF (colonnes conservées),
prend la colonne de l'exercice dans l'en-tête du tableau, lit le commentaire quand le tableau est une image,
ramène les montants en millions de FCFA et calibre l'unité contre `data/fondamentaux` (ordre de grandeur pour
les rapports trimestriels). Ecobank Transnational publie en dollars : ses montants ne sont pas convertis.
Les PDF scannés, et les états financiers dont les tableaux sont des images, se lisent avec le mode `ocr`
(Tesseract en français, `apt install tesseract-ocr tesseract-ocr-fra`, quelques secondes par page ; RapidOCR à
défaut). Une erreur d'OCR donne un montant plausible mais faux : un chiffre lu ainsi n'est gardé que s'il
concorde avec Sikafinance, ou si son document a au moins un chiffre concordant, aucun écart, et reste cohérent
avec le total du bilan (contrôle `ocr_coherent`) ; sinon sa valeur est vidée (`ocr_non_confirme`). Le
workflow « OCR des rapports scannés » le fait chaque dimanche pour les nouveaux scans, et à la demande pour le stock. brvm.org demande 10 s entre deux requêtes, que `SessionPolie` respecte ; les PDF restent dans
un cache local ignoré par git (`data/rapports_societes/pdf/`). L'application brvm-app lit `catalogue.csv`,
`documents.csv` et `chiffres.csv`.

## Automatisation (GitHub Actions)

| Workflow | Rôle |
|---|---|
| `scrape-daily.yml` | Scraping quotidien (cours, fiches, fondamentaux, dividendes, news, rapports des sociétés) à 17h00 UTC, puis commit de `data/` ; échec d'un scraper signalé en fin de workflow |
| `ocr-rapports.yml` | OCR (Tesseract) des rapports publiés en images sur brvm.org, chaque dimanche à 6h00 UTC pour les nouveaux scans, à la demande pour le stock ; même file que le scraping quotidien |
| `generate-signals.yml` | Génération des signaux Prophet + Black-Litterman (tests en gate) |
| `daily_update.yml` | Régénération de la composition flottante après scraping |
| `tests.yml` | Suite pytest sur chaque pull request et chaque push de code sur `main` |
| `publish-brvm-py.yml` | Après le scraping, export des données traitées vers la branche `donnees` de `DylaneTrader/brvm-py` (secret `BRVM_PY_TOKEN`) |

Déclenchement manuel via *Actions → (workflow) → Run workflow*.

## Structure

```
.
├── data/               # données scrapées + générées (déjà organisées)
│   ├── actions/        # CSV historiques OHLCV
│   ├── indices/        # CSV + JSON des indices
│   ├── societes/       # JSON fiches sociétés
│   ├── fondamentaux/   # JSON fondamentaux 5 ans
│   ├── dividendes/     # CSV + JSON dividendes
│   ├── avis_dividendes/ # avis PDF de brvm.org, par titre
│   ├── news/           # CSV news
│   ├── signals/        # signaux générés
│   └── algo/           # portefeuille généré
├── scraper/            # 5 scrapers + modules partagés (brvm_common, brvm_tickers, brvm_emetteur_mapping, conformite)
├── operations_titres.py, fiscalite.py, lecture_donnees.py, typographie.py  # règles communes de lecture
├── pipeline/           # generate_signals, build_signals_history, build_composition_flottante, export_brvm_py
├── quant/              # moteur quantitatif et mesures (backtest, covariance, portfolio, signals, beta, regime…)
├── .claude/            # skills et agent Claude Code
├── database/           # schéma PostgreSQL + import + liaison news (schema.sql, import_data.py, link_news.py)
├── tests/              # tests des scrapers, lecteurs et modules quant
└── .github/workflows/  # scrape-daily, generate-signals, daily_update, publish-brvm-py, tests
```
