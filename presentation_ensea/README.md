# La data science au service de la finance

Supports de la séance du club Data Science de l'ENSEA d'Abidjan, le samedi 5 décembre 2026.

## Le notebook

[Ouvrir le notebook dans Google Colab](https://colab.research.google.com/github/DylaneTrader/Scraper-BRVM/blob/main/presentation_ensea/seance_ensea_2026.ipynb)

Rien à installer sur sa machine : la première cellule installe [brvm-py](https://github.com/DylaneTrader/brvm-py),
qui lit les cotations de la BRVM publiées par ce dépôt. Les données sont arrêtées au 30 novembre 2026
(`FIN = "2026-11-30"`), pour que les chiffres collent à ceux des slides. Changer `FIN` pour refaire les calculs à une autre date.

| Partie | Ce que fait le notebook |
|---|---|
| 4. Les données de la BRVM | Cours de Sonatel et sa division, panneau des clôtures, taux de cotation, dividendes d'Orange CI, puis un premier modèle qui prédit la hausse à partir de la bougie du jour (AUC d'environ 0,89) |
| 5. Valider honnêtement | Le même modèle avec la bougie de la veille (AUC de 0,56), un modèle sur les rendements passés comparé à la règle bête, et le rendement des 10 % de signaux les plus confiants |
| 6. Respecter le marché | Stratégie naïve contre stratégie réaliste (exécution à J+1, participation plafonnée, frais, règlement à J+2), comparées à l'indice BRVMC ; simulateur de carnet d'ordres et courbe d'impact ; Palm CI et Sonatel alloués selon le risque (poids fixés sur les deux années précédentes) |
| 7. Trading algorithmique | Croisement de moyennes mobiles sur l'or en H1, spread déduit, à partir des bougies exportées de MetaTrader 5 |

## Les données de l'or (partie 7)

Le notebook lit `xauusd_h1.csv` dans ce dossier. Pour le produire, sous Windows, terminal MetaTrader 5 ouvert sur un compte **démo** :

```bash
pip install MetaTrader5 pandas
```

```bash
python export_mt5.py
```

Le script trouve l'or chez le courtier (`XAUUSDm` chez Exness), écrit 5 000 bougies H1 avec la taille du point,
et affiche le spread et le lot minimum. La fonction `envoyer_ordre` reprend le code de la slide « Du signal à l'ordre » :
elle n'est appelée que si `ENVOYER_ORDRE = True`, et refuse tout compte réel. Le script ne contient aucun identifiant :
il utilise le compte déjà connecté dans le terminal.

Si le fichier n'est pas encore dans le dépôt, le notebook propose de téléverser un CSV au même format.

## Avertissement

Rien ici n'est un conseil d'investissement. Les résultats passés, même calculés honnêtement, ne disent pas ce que fera le marché.
Les CFD sont des produits à effet de levier : la plupart des comptes de particuliers y perdent de l'argent, et on peut perdre très vite la totalité de sa mise.
