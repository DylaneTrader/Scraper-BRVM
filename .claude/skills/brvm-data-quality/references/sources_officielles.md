# Sources : où lire quoi

Relevé le 2026-10-02. Les adresses de brvm.org changent parfois : vérifier avant de conclure à une absence.

## 1. Ce qui fait foi

1. **Avis de la BRVM** (PDF) : une opération sur titres, un dividende (montant, dates, exercice).
2. **Bulletin officiel de la cote** : le cours d'un titre à une séance.
3. **Les cours eux-mêmes** : un détachement se voit dans la baisse du jour ; une division dans un saut au
   rapport, sauf si l'historique est lissé.
4. **Tableaux de brvm.org** : recopient les avis, à la main.
5. **Sikafinance** : données retraitées (le plus souvent net, nominal actuel, arrondis), quatre derniers
   exercices.
6. **`data/`** : tiré de 4 et 5 par les scrapers de l'app.

## 2. brvm.org

### Paiements de dividendes

- `https://www.brvm.org/fr/esv/paiement-de-dividendes`, pages `?page=N` : 44 pages, 374 lignes au
  2026-10-02. robots.txt : `Crawl-delay: 10`, soit 8 minutes pour tout le tableau.
- Colonnes : Emetteur, Obligation, Action, Exercice comptable, Date de paiement, [Date ex-coupon],
  Date ex-dividende, Montant du dividende net, Avis. La « Date ex-coupon » n'existe que sur certaines
  pages : le scraper repère les colonnes par leur titre (`colonnes_brvm`).
- Pièges relevés :
  - lignes en double, dont une incomplète (date ex-dividende vide, montant « 78 FCFÀ ») ;
  - montants en texte libre : « 425 F CFA », « XOF 8 », « 79,58 FCA », « 3 839 FCA net par action »,
    « 0,16 cents de dollars » (ETI paie en dollars) ;
  - montant au nominal de l'époque (avant fractionnement ou attribution gratuite) ;
  - depuis l'exercice 2024, montant **brut** pour les titres ivoiriens, malgré le titre de la colonne ;
  - dates fausses : inversées, mois erroné, week-end ;
  - exercice mal étiqueté (le nom du PDF de l'avis donne souvent le bon, pas toujours) ;
  - émetteurs nommés librement : correspondance dans `scraper/brvm_emetteur_mapping.py`.
- Avis : lien « Télécharger » vers `/sites/default/files/...pdf`. Ce sont des images scannées : pypdf
  n'en tire aucun texte. Copies locales : `data/avis_dividendes/<TITRE>/`.

### Opérations sur titres

- Fractionnements : `https://www.brvm.org/fr/esv/fractionnement` (5 pages, 2016 à 2019, dates d'effet ;
  la veille, un avis de « valeur théorique »). Incomplet (VIVO ENERGY CI, 04/11/2016, absent), au moins une
  date fausse (CFAO : 13/12/2017, pas le 13/11).
- Attributions gratuites et augmentations de capital : `https://www.brvm.org/fr/esv/augmentation-de-capital`
  (3 pages). Dates de valeur théorique des droits par titre : Richbourse,
  `richbourse.com/common/actualite-categorie/index/augmentations-capital/<TITRE>`.

### Bulletins officiels de la cote

- Quotidiens : `https://www.brvm.org/sites/default/files/boc_eng_AAAAMMJJ.pdf` (2017), plus tard
  `boc_AAAAMMJJ_2.pdf`.
- Mensuels : `https://www.brvm.org/sites/default/files/bulletins-mensuels/boc_mensuel_-_<mois>_<année>.pdf`
  (ex. `juillet_2016`) ; le cours de fin de mois se déduit de la capitalisation et du nombre de titres.
- Contenu utile : cours de clôture ou de référence de chaque titre, « market news » (dates de
  fractionnement).
- Lecture : pypdf (Python du système) ; `confronter_cours.py --pdf` imprime les lignes voulues. L'outil
  WebFetch enregistre un PDF sans le lire.

## 3. Sikafinance

- Dividendes : `https://www.sikafinance.com/marches/dividendes`. « À venir » : dates, montant, rendement ;
  « historique » : quatre derniers exercices, montants sans dates. Montants le plus souvent nets d'un
  particulier (IRVM retenu), parfois bruts (BOA CI, SICABLE, SITAB pour l'exercice 2025), au nominal
  actuel, arrondis au franc ; un dividende exceptionnel peut y être ajouté (FILTISAC 2024 : 1 727).
- Cours : historique ajusté des opérations anciennes (table `INTEGREES`), pas toujours des récentes ;
  le scraper des cours ne réécrit pas un historique réajusté (`ecarter_reajustement`), d'où la table
  `OPERATIONS` appliquée au chargement.
- robots.txt sans Crawl-delay ; délai minimal de l'app : 0,5 s.

## 4. Presse

Utile pour trancher entre brut et net, jamais au-dessus d'un avis :

- Orange CI, exercice 2024 : 750 FCFA brut, 660 net pour un particulier, 675 pour une personne morale
  (dabafinance.com, leral.net, lejecos.com, juin 2025).
- Société Générale Côte d'Ivoire, exercice 2024 : 1 863 FCFA brut, 1 638,84 et 1 676,70 nets
  (financialafrik.com, juillet 2025).
- Sonatel, exercice 2024 : 1 839 FCFA brut, 1 655 net (IRVM de 10 % au Sénégal) : brvm.org publie le net.
- BOA Côte d'Ivoire, exercice 2024 : 521 FCFA brut, 469 net à 10 % publié par brvm.org (financialafrik.com,
  mai 2025). AGL Côte d'Ivoire, exercice 2024 : 92 FCFA net (financialafrik.com, août 2025).
- SERVAIR ABIDJAN, exercice 2025 : 124 FCFA dans l'avis de juillet 2026, corrigé en 229 FCFA brut, 201,52
  net pour un particulier (lejecos.com, août 2026).

## 5. Politesse et traces

- Toute lecture du web passe par la session des scrapers (`scraper/conformite.py`, `SessionPolie`) :
  robots.txt lu, URL interdites refusées, Crawl-delay respecté. Les scripts de la skill envoient son
  journal dans le dossier temporaire ; les scrapers de l'app écrivent `data/sources_conformite.json`,
  affiché par la page Importation.
- Ne pas télécharger les avis en masse : le scraper des dividendes les garde déjà dans
  `data/avis_dividendes/`.
- Le robots.txt n'est pas une licence : les conditions d'utilisation des sites s'appliquent.
