---
name: brvm-data-quality
description: >
  Charger brvm-quant d'abord. Contrôler la qualité des données BRVM de
  l'application (dossier data/) et la confronter aux sources publiques :
  fraîcheur des scrapings, cotations (structure, allers-retours, ruptures au
  rapport d'une division), divisions du nominal (tables OPERATIONS et
  INTEGREES de operations_titres.py), dividendes (règle commune de
  lecture_donnees, montants au nominal actuel, dates de détachement manquantes
  ou fausses, brut ou net, exercices mal étiquetés), fiches société ; puis
  brvm.org, Sikafinance et les bulletins officiels de la cote. À UTILISER après
  un scraping, avant une analyse ou un test de stratégie qui crédite des
  dividendes, quand un chiffre paraît faux, avant de fusionner un changement de
  scraper ou de lecteur de données, et pour dire ce qu'il faut corriger et où.
---

# Contrôler la qualité des données BRVM

> **On ne corrige jamais `data/` à la main. Une donnée fausse se corrige à sa
> source (scraper, table d'opérations, table de corrections vérifiées,
> correspondance des émetteurs), et la correction se vérifie au scraping
> suivant.**

Les données de l'app viennent de deux sites qui se trompent différemment :
brvm.org publie les avis officiels mais saisit son tableau des paiements à la
main (dates inversées, « mai » pour « juin », colonnes en plus, lignes en
double, brut ou net selon les avis) ; Sikafinance publie des cours ajustés et
des dividendes le plus souvent nets, mais seulement les quatre derniers
exercices. Cette skill met les deux face à face,
et face aux cours, qui tranchent : un dividende se voit dans la baisse du cours
le jour du détachement.

---

## 0. Avant de commencer

Charger **brvm-quant** : environnement, `donnees.py`, règle des dividendes.
Le détail des cotations d'un titre (variations hors limite, bougies plates,
volumes) est dans **ohlcv-processing** : cette skill-ci contrôle l'ensemble de
`data/` et sa cohérence avec les sources.

| | |
|---|---|
| Python | `.venv/Scripts/python -W ignore` ; `--pdf` de `confronter_cours.py` : Python du système (pypdf) |
| Scripts | `.claude/skills/brvm-data-quality/scripts/` |
| Cas déjà expliqués | `references/cas_connus.md` : à lire avant d'enquêter, à compléter après |
| Sources et formats | `references/sources_officielles.md` |

## 1. L'audit hors ligne

```bash
.venv/Scripts/python -W ignore .claude/skills/brvm-data-quality/scripts/controler_donnees.py
.venv/Scripts/python -W ignore .claude/skills/brvm-data-quality/scripts/controler_donnees.py --section dividendes --detail
```

**Ce que ça fait :** cinq sections, sans réseau, en dix secondes. Chaque
constat a un niveau : `erreur` (donnée fausse que l'app lit, à corriger à la
source), `alerte` (à vérifier), `info` (connu, ou sans effet sur les calculs).
Code de sortie 1 s'il y a une erreur. `--sortie constats.csv` garde tout (le
script refuse d'écrire dans `data/`) ; `--aujourdhui AAAA-MM-JJ` fixe la date.

| Section | Contrôles |
|---|---|
| `fraicheur` | dernière séance BRVMC et jours ouvrés manqués ; titre sans cotation depuis 30 jours ; indice en retard ; `resume_scraping.csv` contre les fichiers ; `dividendes.json` (lu par l'accueil) contre `dividendes.csv` (lu par les portefeuilles) ; journal `sources_conformite.json` (robots.txt, URL refusées) ; actualités |
| `cotations` | dates en double ou de week-end, bougies incohérentes, clôtures nulles ; volume nul sur toute la cote ; séances sans ligne ; allers-retours, ruptures au rapport d'une division, ruptures inexpliquées (`d.anomalies()`) |
| `divisions` | `OPERATIONS` et `INTEGREES` disjointes ; chaque opération `INTEGREES` lissée dans les cours (sinon elle va dans `OPERATIONS`) ; chaque division `OPERATIONS` à venir, appliquée, ou jamais vue |
| `dividendes` | fichier régénéré, montants = publié / rapport de `INTEGREES` (net d'IRVM si brut) ; montants bruts, dates estimées, corrections appliquées ; écartés par la règle, avec une piste ; montant sans date de détachement (dividende annoncé ou d'avant la cotation à part) ; date sans montant ; détachement après le paiement, plus de 15 jours avant, ou un jour sans séance (avec la séance de plus forte baisse avant le paiement) ; deux dividendes le même jour ; exercices manquants ; dividende ivoirien récent traité comme net ; avis non téléchargés |
| `fiches` | fiche société ou fondamentaux absents, nombre d'actions manquant, fiche sans fichier de cours |

**Résultat attendu (observé le 2026-10-02) :** sur le fichier de main, pas
encore régénéré par le scraper corrigé, 3 erreurs, 146 alertes, 41 infos
(45 dividendes écartés, 3 dates inversées, bruts ivoiriens crédités bruts).
Sur le fichier que produit le scraper corrigé (simulé à partir d'une relecture
complète de brvm.org), 0 erreur, 21 alertes (toutes sur les cotations, sauf
3), 45 infos :

```
== divisions
  [info] opérations INTEGREES lissées dans l'historique des cours : 1
      INTEGREES  48 contrôlées ; 1 de rapport trop faible pour se voir
  [info] division à venir : 1
      SNTS.sn:2026-10-26:10  annoncée pour le 2026-10-26 : rien d'ajusté d'ici là
== dividendes
  [alerte] montant sans date de détachement (ignoré des portefeuilles) : 3
      SLBC.ci 2023  270 FCFA, paiement inconnu
      CBIBF.bf 2022  525 FCFA, paiement inconnu
      SMBC.ci 2022  720 FCFA, paiement inconnu
  [info] montants publiés bruts, crédités nets d'IRVM : 1
      44 lignes  net au taux du profil fiscal (particulier, 12 % ici ; taux réglés par l'administrateur, ...)
  [info] dates de détachement estimées (2 séances avant le paiement) : 1
      39 lignes  ONTBF.bf 2016, SIBC.ci 2016, SGBC.ci 2016, ...
  [info] corrections vérifiées appliquées (scraper/corrections_dividendes.csv) : 1
      12 lignes  SGBC.ci 2015, PRSC.ci 2015, BOABF.bf 2016, ONTBF.bf 2017, ...
  [info] règle commune (lecture_donnees) : 1
      retenus  320 retenus, 0 écartés
```

| Constat | Ce qu'il veut dire | Que faire |
|---|---|---|
| fichier pas encore régénéré | montants d'avant les divisions non convertis, bruts crédités bruts, dates manquantes | relancer « Scraping BRVM quotidien » en mode `dividendes_only` |
| montant pas au nominal actuel de `INTEGREES` | la table a changé depuis le dernier scraping | relancer le scraping |
| écarté par la règle | montant incohérent avec la baisse du cours : jamais crédité | lire la piste : date douteuse (la séance de plus forte baisse est donnée), montant d'avant une division (table `INTEGREES`), sinon source à lire ; une fois vérifié, `corrections_dividendes.csv` |
| montant sans date de détachement | ignoré des portefeuilles, tests et rendements totaux | absent de brvm.org : date à demander à l'utilisateur, puis `corrections_dividendes.csv` |
| détachement après le paiement, un week-end, ou loin du paiement | erreur de saisie de brvm.org | proposer la date de la plus forte baisse ; confirmée, elle va dans `corrections_dividendes.csv` |
| dividende ivoirien récent traité comme net | exception à la règle du brut | normal s'il est corrigé (AGL CI 2024) ; sinon lire l'avis |
| ruptures au rapport d'une division | opération absente des tables, ou historique qui mêle deux nominaux | avis BRVM ; section 3 |
| opération `INTEGREES` visible dans les cours | Sikafinance ne l'a pas lissée | la déplacer dans `OPERATIONS` |
| `dividendes.json` et `dividendes.csv` différents | l'accueil et les portefeuilles ne lisent pas la même chose | relancer le scraping des dividendes |

`scraper/corrections_dividendes.csv` (Ticker ; Exercice ; Date_Detachement ;
Date_Paiement ; Montant_Publie_FCFA au nominal de l'époque ; Nature_Montant
brut ou net ; Motif) n'accueille que des valeurs vérifiées : avis, communiqué,
ou confirmation de l'utilisateur, citée dans le motif. Une ligne corrigée est
retenue par la règle commune même si la baisse du cours ne la confirme pas.

## 2. Confronter aux sources

```bash
.venv/Scripts/python -W ignore .claude/skills/brvm-data-quality/scripts/comparer_sources.py
.venv/Scripts/python -W ignore .claude/skills/brvm-data-quality/scripts/comparer_sources.py --brvm --garder brvm.json
.venv/Scripts/python -W ignore .claude/skills/brvm-data-quality/scripts/comparer_sources.py --relire brvm.json --sans-sika
```

**Ce que ça fait :** lit Sikafinance (une page) et, avec `--brvm`, tout le
tableau des paiements de brvm.org (une quarantaine de pages, 10 s entre deux
d'après son robots.txt : 8 minutes, à lancer en arrière-plan). Les lignes sont
lues par les fonctions du scraper de l'app (`scraper/scraper_dividendes.py`),
jamais par un second parseur. Session polie, journal de conformité dans le
dossier temporaire : rien n'est écrit dans `data/`. `--garder` puis `--relire`
évitent de relire brvm.org.

Classement d'un écart de montant entre le fichier et Sikafinance :

| Classe | Lecture |
|---|---|
| égal | à l'arrondi au franc de Sikafinance près |
| brut / net d'un particulier (IRVM 12 %) | le fichier crédite le brut de brvm.org, Sikafinance le net (brut × 0,88) : fichier pas régénéré, ou nature du montant à corriger |
| brut / net d'une personne morale (IRVM 10 %) | idem à 10 % |
| rapport d'une opération intégrée | montant au nominal d'avant une opération : fichier pas régénéré, ou opération absente de `INTEGREES` |
| autre | à lire dans l'avis ; Sikafinance donne parfois le brut (BOA CI, SICABLE, SITAB 2025) ou ajoute un dividende exceptionnel (FILTISAC 2024) : `references/cas_connus.md` |

Les lignes brvm.org passent par la même chaîne que le scraper (montants relus,
exercice de l'avis, corrections) : un écart restant avec le fichier veut dire
que le fichier est plus ancien que la source.

**Résultat attendu (observé le 2026-10-02) :** sur le fichier de main, pas
encore régénéré, égal 82 sur 141, brut / net à 12 % 34, rapport d'une
opération intégrée 10. Sur le fichier régénéré simulé :

```
== brvm.org
  [alerte] exercice du tableau différent de celui du nom de l'avis : 2      (SIBC 2019, ETIT 2016)
  [alerte] deux paiements éloignés pour un même exercice (exercice mal étiqueté ?) : 5
  [info] montant en dollars (repris d'une ligne en FCFA en double, ou corrections_dividendes.csv) : 3
  [info] exercice repris du nom de l'avis par le scraper : 4               (SGBC, SOGC, BOAB, FTSC)
  [info] lignes de brvm.org sans date ex-dividende : 39 (titre, exercice)   (dates estimées dans le fichier)
== sikafinance
  [info] montants comparés : 141 sur 141 dividendes de la source  égal : 125 ; autre : 14 ;
         brut / net d'une personne morale (IRVM 10 %) : 2
```

## 3. Confronter aux cours officiels

```bash
.venv/Scripts/python -W ignore .claude/skills/brvm-data-quality/scripts/confronter_cours.py 2017-06-01 BOAC=173000 BOAN=89500 SGBC=150000 PALC=12000
python .claude/skills/brvm-data-quality/scripts/confronter_cours.py --pdf <chemin ou URL du bulletin> BOA SGBCI
```

**Ce que ça fait :** pour chaque titre, cours officiel du jour (bulletin
officiel de la cote) / cours du fichier doit égaler le produit des opérations
`INTEGREES` postérieures. Le fichier est lu tel qu'écrit par le scraper : une
division de `OPERATIONS` n'y est pas appliquée. `--pdf` imprime les lignes du
bulletin qui contiennent les motifs (pypdf du Python du système ; une URL de
brvm.org est téléchargée par la session polie).

**Résultat attendu (observé) :** bulletin du 2017-06-01, 16 titres conformes
sur 16, dont BOAN (rapport 20,8 = 1,3 × 10 × 1,6) et CFAC (100).

| Verdict | Que faire |
|---|---|
| conforme | rien |
| facteur k manquant dans `INTEGREES` | chercher l'avis de l'opération ; si les cours sont lissés à sa date, l'ajouter à `INTEGREES` (et le scraper convertira les dividendes d'avant) |
| facteur en trop | opération de la table à revoir (date ou rapport) |
| écart non entier | cours faux d'un côté ou de l'autre : lire le bulletin du jour d'avant et d'après |

`INTEGREES` ou `OPERATIONS` ? Une opération dont l'historique des cours est
lissé (aucun saut à sa date) va dans `INTEGREES` ; une opération dont le saut
est dans les cours va dans `OPERATIONS`, qui l'applique au chargement. Des
sauts qui alternent sur des années (ONATEL BF de 2014 à 2018) mêlent deux
nominaux : aucune table ne les corrige, on ne traverse pas la période.

## 4. Ce qui reste ouvert au 2026-10-02

Détail et preuves dans `references/cas_connus.md`. Réglé le 2026-10-02 : brut
et net (profil fiscal), dates fausses et montants illisibles (table de
corrections, lecture du franc CFA), dates manquantes (estimées), exercices
contredits par l'avis (SGBCI, SOGB, BOA Bénin, FILTISAC 2015).

- **Plusieurs paiements pour un même exercice** : ABJC 2018, BOAB 2019,
  CIEC 2016, FTSC 2015 et 2016. Le fichier, une ligne par (titre, exercice),
  n'en garde qu'un ; acompte et solde, ou exercice mal étiqueté, à lire dans
  les avis.
- **Trois dividendes sans date**, absents de brvm.org : SLBC 2023, CBIBF 2022,
  SMBC 2022 (montants de Sikafinance). Dates à demander à l'utilisateur.
- **Dividende exceptionnel de FILTISAC 2024** (680,67 FCFA bruts, IRVM de 17 %
  pour un particulier) : absent du tableau de brvm.org, et le fichier n'a
  qu'une ligne par exercice.
- **Écarts avec Sikafinance à lire** : BOA 2022 (BOAB, BOABF, BOAN), FTSC 2023,
  ABJC et SDSC 2022 (92 contre 83), petits écarts de 2022 (CFAC, STBC, SOGC, TTLS).
- **Divisions absentes des tables** : PALM CI (÷ 2 le 03/11/2017, rupture du
  06/11), candidate à `OPERATIONS` ; nominaux mêlés à partir du 07/08/2014 :
  ONATEL BF (jusqu'en 2018), SOLIBRA (2014), UNIWAX (2014-2015).

## 5. Règles de conduite

- **Lecture seule** : aucun script n'écrit dans `data/` ; les lectures du web
  passent par la session polie des scrapers (robots.txt, Crawl-delay).
- **Une définition par règle** : la règle des dividendes est celle de
  `lecture_donnees`, les opérations celles de `operations_titres`, le parseur
  de brvm.org celui du scraper. La skill les appelle, ne les recopie pas, et
  ne change jamais un seuil pour faire passer un dividende.
- **Les cours tranchent** : une date de détachement se vérifie par la baisse
  du cours, une opération par un bulletin de la cote ; un avis BRVM l'emporte
  sur le tableau de brvm.org, qui l'emporte sur Sikafinance pour les dates.
- **Citer la date** des données et du contrôle avec chaque chiffre.
- **Décisions à l'utilisateur** : taux de l'IRVM (réglés dans l'app par
  l'administrateur), corrections de `scraper/corrections_dividendes.csv`,
  ajout d'une opération dans une table. La skill propose, avec les preuves.
- **Brut ou net** : citer un dividende avec sa nature et le profil fiscal du
  calcul (particulier à 12 % par défaut hors de l'app).
- Mettre à jour `references/cas_connus.md` quand un cas est résolu ou découvert.

## 6. Fichiers

| Fichier | Contenu |
|---|---|
| `scripts/controler_donnees.py` | audit hors ligne de `data/`, cinq sections ; `controler()` importable |
| `scripts/comparer_sources.py` | dividendes du fichier contre Sikafinance et brvm.org ; `classer()` importable |
| `scripts/confronter_cours.py` | cours du fichier contre un bulletin officiel de la cote ; `--pdf` |
| `references/cas_connus.md` | anomalies déjà expliquées, preuves, statut |
| `references/sources_officielles.md` | où lire quoi : avis, bulletins, tableaux de brvm.org, Sikafinance ; formats et pièges |
