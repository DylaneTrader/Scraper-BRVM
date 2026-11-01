# Skills et agents Claude Code

Copie des skills et de l'agent de `DylaneTrader/brvm-app` (`.claude/skills/`, `.claude/agents/`), pour que ce dépôt de données se suffise à lui-même : contrôle de qualité, analyses quant et travaux de `recherche/` se lancent ici, sans l'application.

- **Données** : `brvm-quant/scripts/donnees.py` lit le dossier `data/` de ce dépôt et les modules partagés de la racine (`lecture_donnees.py`, `operations_titres.py`, `fiscalite.py`, `quant/`). La variable `BRVM_APP_DIR` peut désigner un autre dépôt.
- **Ce qui reste propre à l'application** : les portefeuilles simulés et les stratégies enregistrées (`data/portefeuilles.json`, `data/strategies.json`) n'existent pas ici ; les skills qui les lisent (portfolio-analytics, risk-management, position-sizing, correlation-analysis) travaillent alors sur des lignes ou des poids saisis. `pandas-ta/scripts/comparer_application.py` compare aux fonctions de `utils.py` de BRVM app : régler `BRVM_APP_SOURCE` vers un clone de brvm-app.
- **Mise à jour** : une skill modifiée dans un dépôt doit être recopiée dans l'autre. La skill `recherche-brvm` ne vit plus que dans ce dépôt, avec le dossier `recherche/`.
