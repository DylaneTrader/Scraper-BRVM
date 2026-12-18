# Saisie manuelle des états financiers

Rapports annuels que la lecture automatique (texte et OCR) n'exploite pas assez pour le score de
Piotroski de brvm-app : bilans scannés illisibles, tableaux coupés, rapports absents du site.

- `documents.csv` : un rapport par ligne (titre, exercices à saisir, adresse sur brvm.org, fichier).
- `<TICKER>/<exercice>_<type>.pdf` : les PDF, téléchargés par le workflow « Saisie manuelle des états
  financiers » (lancement manuel).
- `saisie_etats_financiers.xlsx` : le classeur à remplir. L'onglet « Consignes » dit comment.
- `controle_saisie.csv` : écrit à chaque relecture ; chaque montant saisi y est « retenu » ou
  « écarté » avec le motif (écart avec Sikafinance, poste supérieur au total du bilan, unité...).

Une fois le classeur rempli et poussé sur `main`, le workflow relit les rapports : les montants retenus
entrent dans `data/rapports_societes/chiffres.csv` (type `saisie_manuelle`, prioritaires sur la lecture
automatique), puis brvm-app les reçoit à sa synchronisation suivante.

Code : `scraper/saisie_manuelle.py`.
