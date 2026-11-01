# vectorbt 0.28 : les appels vérifiés

Appels exécutés le 2026-09-25 dans le `.venv` de BRVM app (vectorbt 0.28.5,
plotly 6.9, pandas 2.3.3, numpy 2.2.6). Pour les règles BRVM, passer par
`regles_brvm.py` plutôt que d'appeler vectorbt directement.

## 1. `Portfolio.from_signals`

| Paramètre | Valeur BRVM | Remarque |
|---|---|---|
| `close` | `d.cours(code).iloc[:, 0]` | une Series par titre ; un DataFrame d'une colonne se diffuse mal contre une grille |
| `entries`, `exits` | sortie de `rb.ordres(voulu, echanges)` | déjà décalés d'une séance et masqués |
| `price` | `None` (clôture de J+1) ou `d.cours(code, champ="ouverture")` | prix d'exécution ; `close` reste le prix de valorisation |
| `direction` | `"longonly"` | jamais `"both"`, jamais `short_entries` |
| `fees` | `d.FRAIS_ALLER` | fraction par ordre, à l'achat et à la vente |
| `slippage` | 0 par défaut | à ajouter pour un titre peu liquide, en plus des frais |
| `size`, `size_type` | défaut : tout le capital disponible | `size_type="value"` pour un montant en FCFA |
| `size_granularity` | `1` | nombre entier de titres |
| `init_cash` | `rb.CAPITAL` (10 millions de FCFA) | sans effet sur les ratios |
| `freq` | `"1D"` | avec `year_freq` à 252 jours : facteur d'annualisation 252, vérifié |
| `group_by`, `cash_sharing` | `True`, `False` | un sous-compte par titre, valeurs additionnées (`rb.simuler(..., grouper=True)`) |
| `sl_stop`, `sl_trail`, `tp_stop` | à éviter | sortie le jour même, au prix du stop ou à la clôture si l'écart le dépasse : ignore J+1 |
| `accumulate` | `False` | une entrée pendant une position est ignorée : c'est ce qui rend la position voulue utilisable |

```python
import vectorbt as vbt
vbt.settings.returns["year_freq"] = "252 days"      # fait par regles_brvm à l'import
```

## 2. Lire le résultat

| Appel | Rend | Remarque |
|---|---|---|
| `pf.value()` | valeur du portefeuille par séance | entrée de `rb.mesures()` |
| `pf.returns()` | rendement par séance | une colonne par variante |
| `pf.asset_value()` | valeur des titres détenus | `> 0` donne l'exposition |
| `pf.trades.count()` | opérations, ouvertes comprises | `pf.trades.closed`, `pf.trades.open` pour séparer |
| `pf.trades.win_rate()`, `.profit_factor()`, `.expectancy()` | sur les opérations | calculés sur les rendements nets de frais |
| `pf.trades.records_readable` | une ligne par opération | colonnes `Entry Timestamp`, `Avg Entry Price`, `Exit Timestamp`, `Return` |
| `pf.stats()` | tableau complet | durées en séances affichées « days » ; Sharpe sur n-1, taux sans risque nul |
| `pf.sharpe_ratio()`, `.sortino_ratio()`, `.max_drawdown()` | par colonne | pour classer, pas pour citer : `rb.mesures()` |
| `pf.plot()` | `FigureWidget` plotly | `fig.write_html(chemin)` ; vérifié avec plotly 6.9 |

## 3. Indicateurs intégrés

| Appel | Méthode par défaut | Remarque |
|---|---|---|
| `vbt.MA.run(cl, 20)` | moyenne simple | `ewm=True` pour exponentielle |
| `vbt.MA.run_combs(cl, window=[...], r=2, short_names=["rapide", "lente"])` | tous les couples rapide < lente | `rapide.ma_above(lente)` : position voulue, une colonne par couple |
| `vbt.RSI.run(cl, 14)` | moyennes **simples** des hausses et baisses | diffère du RSI de Wilder ; `pandas_ta.rsi(cl, length=14)` pour Wilder |
| `vbt.BBANDS.run(cl, 20, alpha=2)` | bandes de Bollinger | `.upper`, `.middle`, `.lower` |
| `vbt.ATR.run(haut, bas, cl, 14)` | moyenne exponentielle | plus haut et plus bas souvent égaux à la clôture à la BRVM (brvm-quant §3) |

## 4. Grille de paramètres et carte de chaleur

```python
rapide, lente = vbt.MA.run_combs(cl, window=[5, 10, 20, 50, 100, 200], r=2, short_names=["rapide", "lente"])
voulu = rapide.ma_above(lente)                 # colonnes (rapide_window, lente_window)
pf = rb.simuler(cl, voulu, ech)                # toutes les variantes en une passe
sh = pf.sharpe_ratio()
fig = sh.vbt.heatmap(x_level="rapide_window", y_level="lente_window")
fig.write_html("/tmp/.../carte.html")
```

Une grille de 28 couples sur 4 277 séances tourne en une quinzaine de secondes,
compilation numba comprise. Au-delà de quelques centaines de variantes, passer
par un lancement séparé.

## 5. Ce que les exemples d'origine faisaient de travers

| Exemple d'origine | Pourquoi c'est faux ici | Correction |
|---|---|---|
| `freq="1h"`, marché 24 h sur 24 | une ligne est une séance | `freq="1D"`, `year_freq` à 252 jours |
| `from_signals(close, entries, exits)` sans décalage | exécution au cours qui fait le signal | `rb.ordres()` |
| `fees=0.003, slippage=0.005` | grille crypto | `d.FRAIS_ALLER` et sa sensibilité |
| données synthétiques, `YFData.download` | appel réseau, données étrangères | `d.cours()`, `d.echanges()` |
| « au moins 100 opérations » | un titre BRVM en donne 20 à 40 en seize ans | le dire ; agréger plusieurs titres ; ne pas conclure sous 30 |
| Sharpe dégonflé `sharpe - sqrt(2 ln N)/sqrt(T)` | formule approchée sans nom | la vraie dans `walk-forward-validation` |
