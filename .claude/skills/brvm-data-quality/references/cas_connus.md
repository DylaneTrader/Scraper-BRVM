# Cas connus

Anomalies déjà expliquées, avec leurs preuves, relevées du 2026-10-01 au 2026-10-02 (relecture complète
de brvm.org le 2026-10-02, Sikafinance le même jour, bulletins officiels de la cote de 2016 et 2017,
communiqués relayés par la presse). Lire avant d'enquêter ; mettre à jour quand un cas est résolu ou
découvert, avec la date.

Statuts : **corrigé** (à la source, vérifié), **ouvert** (décision ou donnée attendue), **sans effet**
(à connaître, rien à corriger). Une correction vérifiée va dans `scraper/corrections_dividendes.csv`,
avec son motif et sa source ; le scraper l'applique à chaque passage.

## 1. Dividendes

### Montants d'avant une division (corrigé)

La BRVM publie chaque dividende au nominal de l'époque ; l'historique des cours (Sikafinance) est ajusté
des fractionnements et attributions gratuites passés. SITAB, détachement du 07/06/2016 : 8 150 FCFA
publiés pour une clôture de veille de 8 825 FCFA (92 % du cours, aucune baisse). La règle commune en
écartait 45. Corrigé à la source : table `INTEGREES` de `operations_titres.py` (51 opérations de 2016 à
2024, avis BRVM), conversion par `scraper/scraper_dividendes.py` (SITAB : 407,50 FCFA ; montant publié
gardé dans `Montant_Publie_FCFA`).

### Lignes de brvm.org perdues par le scraper (corrigé)

- Certaines pages du tableau ajoutent une colonne « Date ex-coupon » : lues par position, dates et
  montants glissaient d'une colonne. Colonnes repérées par leur titre (`colonnes_brvm`).
- brvm.org double des lignes d'une ligne incomplète ; le scraper gardait la première. Il garde la plus
  complète, complétée par l'autre.
- Montants en texte libre (« 425 F CFA », « XOF 8 », « 79,58 FCA », « 3 839 FCA net par action ») : lus
  par `montant_fcfa`. Les montants en dollars d'ETI sont repris d'une ligne en FCFA en double, ou de la
  table de corrections (exercice 2021 : 0,0016 USD à 1 FCFA = 0,0017 USD, soit 0,9412 FCFA).

### Brut ou net (corrigé)

Depuis l'exercice 2024, brvm.org publie le dividende **brut** des titres ivoiriens : son montant vaut
celui de Sikafinance divisé par 0,88 sur 34 dividendes. Presse : Orange CI, exercice 2024, 750 FCFA bruts,
660 nets pour un particulier (IRVM 12 %), 675 pour une personne morale (10 %) ; SGBCI, 1 863 bruts,
1 638,84 et 1 676,70 nets ; FILTISAC, 1 320 bruts, 1 161,60 et 1 188 nets. Les autres pays publient le
net (Sonatel, exercice 2024 : 1 655 nets, 1 839 bruts). Le scraper garde le brut (`Montant_Brut_FCFA`,
`Nature_Montant`) ; le net suit le profil fiscal du membre (`fiscalite.py`), taux réglés par
l'administrateur. Exceptions corrigées dans la table :

| Titre, exercice | brvm.org | Correction |
|---|---|---|
| BOAC 2024 | 469 FCFA, net à 10 % | 521 bruts (financialafrik.com, 13/05/2025) |
| SDSC 2024 | 92 FCFA, net | publié net (financialafrik.com, 12/08/2025) |
| ABJC 2025 | 124 FCFA (avis n° 193 du 01/07/2026) | 229 bruts, 201,52 nets pour un particulier (lejecos.com, 18/08/2026) |

Sikafinance n'est pas homogène : le plus souvent le net d'un particulier, parfois le brut (BOA CI 595,
SICABLE 152, SITAB 1 707 pour l'exercice 2025).

### Dates de détachement fausses sur brvm.org (corrigé)

Corrigées le 02/10/2026, confirmées par l'utilisateur (les quatre premières) ou proposées d'après la
baisse du cours et l'écart habituel de 2 séances avant le paiement, puis validées :

| Titre, exercice | brvm.org | Corrigé |
|---|---|---|
| ONTBF 2017 | ex 04/05/2018, paiement 06/06/2018 | ex 04/06/2018 (baisse de 7,8 %, limite de séance) |
| ORAC 2022 | ex 16/06/2023, paiement 13/06/2023 | dates inversées |
| ECOC 2024 | ex 31/05/2025 (samedi), paiement 30/05/2025 | ex 27/05/2025 |
| SOGC 2025 | ex 05/07/2026 (dimanche), paiement 06/08/2026 | ex 05/08/2026 |
| ONTBF 2023 | ex 01/08/2024, paiement 31/07/2024 | ex 29/07/2024 |
| SGBC 2015 | ex 24/04/2016 (dimanche), paiement 28/06/2016 | ex 24/06/2016 |
| PRSC 2015 | ex 01/05/2016 (dimanche), paiement 05/07/2016 | ex 01/07/2016 |
| BOABF 2016 | ex 30/04/2017 (dimanche), paiement 04/05/2017 | ex 02/05/2017 |

ONATEL BF 2017 (16 % du cours) restait écarté par la règle : la limite de séance arrête la baisse à
7,8 %. Une ligne corrigée et confirmée est retenue.

### Dates de détachement manquantes (corrigé, 3 ouverts)

36 (titre, exercice) de brvm.org sans date ex-dividende, payés de 2017 à 2020. De 2016 à 2025, brvm.org
place le détachement 2 séances avant le paiement 9 fois sur 10 (1 séance en 2026) : date estimée ainsi,
`Detachement_Estime` vrai (39 lignes au 2026-10-02). Ouverts, absents de brvm.org, montants de
Sikafinance seulement : SLBC 2023 (270 FCFA), CBIBF 2022 (525), SMBC 2022 (720). Sans effet : dividendes
annoncés dont les dates ne sont pas publiées (PRSC, SDSC, BBGC 2025), dividendes d'avant la cotation
(BBGC 2022 à 2024, LNBB 2022).

### Exercices mal étiquetés (corrigé en partie, ouvert)

Le nom du PDF de l'avis donne souvent l'exercice. Quand il contredit le tableau et que l'année de paiement
moins un concorde, le scraper le reprend : SGBC « 2022 » payé le 25/06/2024 (avis n° 118, « exercice
2023 »), SOGC « 2018 » payé le 23/07/2018 (2017), BOAB « 2017 » payé le 15/05/2017 (2016), FTSC « 2016 »
payé le 22/12/2016 (2015). Le nom se trompe aussi : SIBC 2019, payé le 19/06/2020, a un avis nommé
« exercice 2020 » ; ETIT 2016 (« exercice 2015 ») reste à lire.

Ouverts : plusieurs paiements pour un même exercice (acompte et solde, ou étiquette fausse) ; le fichier,
une ligne par (titre, exercice), n'en garde qu'un.

| Titre, exercice | Paiements |
|---|---|
| ABJC 2018 | 27/05/2019 et 30/09/2019 |
| BOAB 2019 | 22/05/2019 et 15/05/2020 |
| CIEC 2016 | 12/07/2017 et 20/09/2017 |
| FTSC 2015 | 30/06/2016 et 22/12/2016 |
| FTSC 2016 | 31/07/2017 et 09/01/2018 |

### Écarts avec Sikafinance à lire (ouvert)

- BOA, exercice 2022 (payé en 2023), après conversion : BOAB 313,5 contre 273, BOABF 288,5 contre 224,
  BOAN 383,6 contre 355. L'exercice 2023 concorde.
- FILTISAC 2024 : Sikafinance 1 727 = 1 161,60 (dividende ordinaire net) + 564,95 (dividende
  exceptionnel de 680,67 FCFA bruts, IRVM de 17 % pour un particulier). L'exceptionnel n'est pas dans le
  tableau de brvm.org.
- FTSC 2023 (143,10 contre 130), ABJC et SDSC 2022 (92 contre 83), petits écarts de 2022 (CFAC 27,45
  contre 29, STBC 551 contre 540, SOGC 558 contre 554, TTLS 241,01 contre 234), ONTBF 2024 (189,53 contre
  195).

### Dividende exceptionnel retenu (sans effet)

FILTISAC, 26/09/2025 : dividende ordinaire de 1 320 FCFA bruts (35 % du cours), cours en baisse de
41,9 % : retenu par la règle, `détachement` dans `d.anomalies()`.

## 2. Cotations

| Titre | Constat | Statut |
|---|---|---|
| ONTBF.bf | du 07/08/2014 au 05/02/2018 : 33 allers-retours et 36 ruptures au rapport 2, deux nominaux mêlés | sans effet si on ne traverse pas la période |
| SLBC.ci | du 07/08 au 26/12/2014 : 2 allers-retours, 2 ruptures au rapport 2 ; SOLIBRA ÷ 2 le 30/12/2014, non intégrée | ouvert |
| UNXC.ci | du 07/08/2014 au 08/04/2015 : 4 allers-retours, 4 ruptures au rapport 5 | ouvert |
| PALC.ci | 06/11/2017 : -52,2 % ; PALM CI ÷ 2 le 03/11/2017, non intégrée | ouvert : candidate à `OPERATIONS` |
| SGBC, SIVC, NTLC, PRSC | allers-retours et ruptures de 2009 à 2011 (PRSC : rapport 1/3 le 06/12/2011) | sans effet après 2012 |
| ABJC, SDSC, SOGC | ruptures inexpliquées de 2011-2012 (ABJC +234,5 % le 01/02/2012) | sans effet après 2012 |
| SNTS.sn | 27/10/2026 : 4 700 FCFA, 0 %, bougie plate, 70 269 titres (relevé à 10 h 13 UTC, en séance) ; d'où -10,64 % le 28/10. Comptes rendus de Sikafinance (`data/news`) : -5,85 % à 4 425 le 27/10, -5,08 % à 4 200 le 28/10. La relecture du 28/10 a été écartée en bloc par `ecarter_reajustement` (séances d'avant la division ÷ 10 du 26/10 divisées par Sikafinance) | corrigé dans le scraper : seules les séances réajustées sont écartées ; réécrit au scraping suivant s'il a lieu avant le 06/11/2026. Volume du 28/10 (13,47 Md FCFA contre « près de 10 » selon Sikafinance) à confronter au bulletin de la cote |

Le 07/08/2014 ouvre à la fois les allers-retours d'ONATEL BF, SOLIBRA et UNIWAX : changement de source
probable dans l'historique de Sikafinance.

| Date | Constat | Statut |
|---|---|---|
| 2025-11-07 | 41 titres au volume nul, cours qui bougent : volume non publié | sans effet hors moyennes de volume |
| 2025-02-27, 2022-04-18 | séance BRVMC, aucune ligne d'action | laisser le trou |
| 2020-08-20 | une ligne d'action, pas de BRVMC | absente de `d.seances()` |
| 2019-06-04 | Korité : pas de séance ; un détachement estimé passe au 03/06 | sans effet |
| SVOC.ci | fiche et fondamentaux, aucun fichier de cours | à exclure des listes |

## 3. Divisions du nominal

- `INTEGREES` : 51 opérations ; 48 lissées dans les cours (contrôle de `controler_donnees.py`), CBIBF
  128 pour 125 (2017) trop faible pour se voir, SAFC 2017 et SEMC 2018 invérifiables (cours depuis 2018
  et 2025). Vérifiée contre les bulletins de la cote du 31/05/2016, du 29/07/2016, du 01/06/2017 et du
  07/07/2017 (`tests/test_operations_titres.py`).
- `OPERATIONS` : Sonatel ÷ 10 le 26/10/2026, appliquée au chargement dès que la baisse est dans les cours.
- Non intégrées, absentes des deux tables : SOLIBRA ÷ 2 (30/12/2014), PALM CI ÷ 2 (03/11/2017), ONATEL BF
  ÷ 2 (2018), attributions BOA NIGER (1 pour 19, 07/06/2016) et BOA CI (9 pour 41, 10/06/2016),
  augmentations de capital en numéraire (BOA MALI 2021, SAFCA 2026).
- La liste des fractionnements de brvm.org est incomplète (VIVO ENERGY CI, 04/11/2016, absent) et donne au
  moins une date fausse (CFAO : 13/12/2017, pas le 13/11 ; bulletin du 20/11/2017 à 35 500 FCFA, non
  fractionné).
