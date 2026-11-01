# Les mesures de performance, telles qu'elles sont calculées

> **Trois calculs coexistent pour les mêmes mots : `d.mesures` (conventions
> de BRVM app), la page Simulation Portefeuille de l'app et quantstats. Un
> chiffre cité dit lequel l'a produit.**

## 1. `d.mesures`

Code : `brvm-quant/scripts/mesures.py`, exposé par `donnees.py`. `r` désigne
les rendements simples entre deux observations, `N` le nombre de périodes
par an (252 ; paramètre `periodes` des fonctions pour une autre fréquence).

| Fonction | Formule | À savoir |
|---|---|---|
| `rendements(valeurs)` | `v[t] / v[t-1] - 1` | NaN écartés |
| `volatilite_annualisee(r, periodes=252)` | `std(r, n-1) × √N × 100` | en %, comme `calculate_descriptive_stats` de utils.py ; `None` sous 2 rendements |
| `sharpe(r, tsr, periodes=252)` | `(moyenne(r) × N - tsr) / (std(r, n-1) × √N)` | taux nul : formule de la page Simulation ; les skills citent aussi 3 % (`d.TAUX_SANS_RISQUE`, celui de `quant/portfolio.py`) |
| `sortino(r, tsr, periodes=252)` | `(moyenne(r) × N - tsr) / (std(r < 0, n-1) × √N)` | écart-type des seuls rendements négatifs, comme la page Simulation |
| `var_historique(r, 0.95)` | 5e centile de `r` | **négative** ; `None` sous 20 rendements |
| `drawdown_maximum(valeurs)` | `max((sommet - v) / sommet) × 100` | **positive**, en % |
| `courbe_drawdown([(date, v)])` | `(v / sommet - 1) × 100` à chaque date | ≤ 0 |
| `calmar(perf_pct, jours, dd_pct)` | `((1 + perf)^(365 / jours) - 1) / dd` | sans taux sans risque ; jours **calendaires** |
| `beta_glissant(a, b, fenetre)` | `cov / var` (n-1) sur les dates communes | entrées : dictionnaires date → cours ; `None` sous 20 rendements, comme `calculate_beta` |
| `correlation(ra, rb)` | Pearson, séries alignées par la fin | `None` sous 31 observations |

## 2. Ce que la skill calcule elle-même

Absent de `mesures.py`, donc à présenter comme tel.

| Mesure | Formule |
|---|---|
| performance annualisée | `(1 + perf)^(365 / jours) - 1`, comme le Calmar |
| écart de suivi | `std(r_pf - r_ref, n-1) × √252` |
| ratio d'information | `moyenne(r_pf - r_ref) × 252 / écart de suivi` |
| plus longue période sous le sommet | nombre de séances consécutives sous le plus haut précédent |

## 3. L'annualisation

| Série | `N` | Pourquoi |
|---|---|---|
| actions, indices, portefeuille simulé, courbe de stratégie | 252 (`d.SEANCES_PAR_AN`) | convention de BRVM app ; la BRVM compte 257 à 261 séances par an |
| barres hebdomadaires ou mensuelles | 52 ou 12 | skill `ohlcv-processing`, `reechantillonner.py` |

Jamais 365 ni `√(365 × 24)` : il n'y a pas de cotation le week-end.

## 4. La page Simulation Portefeuille

Elle affiche le TRI annualisé, le Sharpe et le Sortino **à taux nul** sur les
rendements quotidiens de la valeur du portefeuille, et la perte maximale.
`analyse_simulation.py` rend ces mêmes notions (ligne « Sharpe à taux nul
(page Simulation) ») et y ajoute le Sharpe à 3 %, la VaR, le Calmar et la
comparaison à l'indice. Pour Dynamite au 2026-07-14 : Sharpe 1,65 à taux nul,
1,48 à 3 %.

## 5. quantstats

Version 0.0.86 dans le `.venv` de BRVM app. Il prend des **rendements**, pas
des cours ; `rf` est un taux annuel ; `periods_per_year` (rapport) ou
`periods` (statistiques) fixe l'annualisation.

| Mesure | Écart avec `d.mesures` |
|---|---|
| volatilité | aucun sur le principe (écart-type sur n-1 des deux côtés) |
| Sharpe, Sortino | petites différences de convention (taux sans risque, cible du Sortino) |
| VaR (`qs.stats.value_at_risk`) | **différente** : loi normale, pas un centile |

Sans écran : `matplotlib.use("Agg")` avant l'import, et
`logging.getLogger("matplotlib.font_manager").disabled = True` pour taire
les avertissements de polices. Ne jamais combler les dates manquantes par un
rendement nul (`asfreq("D", fill_value=0)`) : c'est fabriquer des séances.

## 6. Ce qu'on ne fait pas

- Lire un Sharpe « bon au-dessus de 1 » : ces grilles viennent d'autres
  marchés. Comparer à la référence et au même portefeuille sur d'autres
  périodes.
- Citer un Sharpe sans dire son taux sans risque.
- Mesurer un portefeuille simulé sur ses seules lignes détenues : les ventes
  et les liquidités comptent (`d.valeur_portefeuille`).
