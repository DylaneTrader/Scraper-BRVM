# Catalogue des données

Généré par `qualite/catalogue_donnees.py` à partir des fichiers : ne pas modifier à la main.

Format : CSV : séparateur « ; », décimale « , », UTF-8 avec BOM, dates AAAA-MM-JJ, sauf les fichiers de `composition/` et `qualite/` (séparateur « , », point décimal).

| Dossier | Contenu | Fichiers | Taille | Colonnes (fichier type) | Période |
|---|---|---|---|---|---|
| `actions/` | Historique quotidien OHLCV d'une action par fichier (`<CODE>_<pays>_historique.csv`). | 48 (.csv) | 8.0 Mo | `ABJC_ci_historique.csv` : Date, Ouverture, Plus_Haut, Plus_Bas, Cloture, Volume_Titres, Volume_FCFA, Variation_Pct | 2008-01-04 au 2026-12-31 |
| `algo/` | Paramètres et sorties des algorithmes. | 1 (.json) | 5 Ko |  |  |
| `avis_dividendes/` | Avis de paiement de dividendes publiés par la bourse (PDF d'origine, un dossier par titre). | 339 (.pdf) | 134.9 Mo |  |  |
| `composition/` | Pondérations quotidiennes des titres dans la capitalisation (`ponderations.csv`) et contrôle du total contre l'indice de capitalisation (`verification.csv`). | 2 (.csv) | 2.8 Mo | `ponderations.csv` : Date, ABJC, BBGC, BICB, BICC, BNBC, BOAB, BOABF, BOAC, BOAM, BOAN, BOAS … | 2008-01-02 au 2026-12-31 |
| `dividendes/` | Dividendes passés et à venir, bruts et nets, au nominal actuel. | 4 (.csv, .json) | 0.5 Mo | `dividendes.csv` : Date_Scraping, Ticker, Nom_Canonique, Exercice, Statut, Date_Detachement, Detachement_Estime, Date_Paiement, Montant_Net_FCFA, Montant_Brut_FCFA, Nature_Montant, Montant_Publie_FCFA … | 2016-06-07 au 2026-10-26 |
| `fondamentaux/` | Données fondamentales sur cinq ans, un JSON par société. | 49 (.json) | 53 Ko |  |  |
| `indices/` | Historique quotidien des indices (`<INDICE>_historique.csv`) et leur fiche (`<INDICE>_info.json`). | 27 (.csv, .json) | 0.9 Mo | `BRVM30_historique.csv` : Date, Ouverture, Plus_Haut, Plus_Bas, Cloture, Volume_Titres, Volume_FCFA, Variation_Pct | 2023-01-01 au 2026-12-31 |
| `news/` | Actualités financières (une ligne par article). | 1 (.csv) | 36.0 Mo | `actualites_brvm.csv` : id, titre, date_publication, auteur, categorie, contenu, image_url, url, date_scraping |  |
| `qualite/` | Rapport du contrôle qualité (`rapport.md`) et liste des défauts récents (`anomalies.csv`). | 2 (.csv, .md) | 2 Ko | `anomalies.csv` : fichier, date, controle, gravite, detail | 2026-11-11 au 2026-12-24 |
| `rapports_societes/` | Catalogue des rapports publiés par les sociétés cotées et chiffres extraits de leurs tableaux. | 1365 (.csv, .txt) | 11.8 Mo | `chiffres.csv` : ticker, exercice, periode, indicateur, valeur, valeur_source, unite_source, controle, ecart_pct, type, statut, date_publication … | 2010-10-24 au 2026-12-15 |
| `signals/` | Signaux de marché générés (Prophet, Black-Litterman) et leur historique. | 2 (.json) | 1.4 Mo |  |  |
| `societes/` | Fiche de chaque société (capitalisation, flottant, secteur, nombre de titres), un JSON par société. | 49 (.json) | 60 Ko |  |  |

Fichiers à la racine de `data/` : `Composition_flottante.xlsx` (2.6 Mo), `maj.json` (0 Ko), `resume_scraping.csv` (3 Ko), `sources_conformite.json` (4 Ko).
