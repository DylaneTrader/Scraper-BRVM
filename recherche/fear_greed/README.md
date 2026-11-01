# Fear & Greed BRVM : étude et article

Article « Peur et cupidité sur un marché frontière peu liquide : construction et validation d'un indice de sentiment pour la Bourse Régionale des Valeurs Mobilières », destiné au Prix de la Recherche du 30e anniversaire de la BRVM.

## Reproduire

Toutes les commandes se lancent à la racine du dépôt, avec l'environnement `recherche/.venv` (voir [`../README.md`](../README.md)).

1. **Calculs, tableaux et figures.** Les données sont lues au commit figé de `recherche/sources.json`, sans aucun code de l'application.

   ```bash
   recherche/.venv/Scripts/python.exe recherche/fear_greed/etude.py
   ```

   Le script écrit dans `sortie/` :
   - les tableaux (CSV) ;
   - les figures (PNG) ;
   - `chiffres.json`, d'où viennent tous les nombres du texte.

2. **Document Word.** Les équations sont de vraies équations Word, converties par la feuille `MML2OMML.XSL` d'Office.

   ```bash
   recherche/.venv/Scripts/python.exe recherche/fear_greed/article.py
   ```

3. **Table des matières et PDF** (nécessite Word installé) :

   ```bash
   powershell -ExecutionPolicy Bypass -File recherche/fear_greed/exporter.ps1
   ```

4. **Déclaration sur l'honneur relative à l'usage de l'IA** (modèle à compléter et signer) :

   ```bash
   recherche/.venv/Scripts/python.exe recherche/fear_greed/declaration_ia.py
   ```

## Fichiers

| Fichier | Rôle |
|---|---|
| `indice.py` | Indice Fear & Greed, version initiale (cinq composantes, rang glissant, échelle de CNN) |
| `donnees.py` | Cours, valeurs échangées, BRVM Composite dividendes réinvestis, marché reconstitué, séances illiquides |
| `etude.py` | Diagnostics, hypothèses H1 à H5, robustesse, version révisée |
| `figures.py` | Figures de l'article |
| `article.py` | Document Word (mise en forme : `../commun/mise_en_forme.py`) |
| `exporter.ps1` | Mise à jour de la table des matières et export PDF par Word |
| `declaration_ia.py` | Modèle de déclaration sur l'usage de l'IA |
