# Recettes de graphiques à la charte de l'application

Chaque extrait suppose l'en-tête ci-dessous. Tous ont tourné le 2026-09-26 sur
la base d'origine (dernière séance : 2026-09-25).

```python
import sys
sys.path.insert(0, ".claude/skills/brvm-quant/scripts")
sys.path.insert(0, ".claude/skills/trading-visualization/scripts")
import donnees as d
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
from graphiques import (BLEU, BLEU_PALE, GRIS, GRIS_CLAIR, GRIS_PALE, ROUGE, TEXTE, VERT,
                        appliquer_charte, date_fr, fcfa, marquer_sans_echange, pct)
appliquer_charte()
```

## 1. La charte

Source : en-tête de `BRVM app/static/css/action.css`.

| Rôle | Couleur | Règle |
|---|---|---|
| fond | blanc | toujours |
| accent, hausse, série principale | bleu `#004C90` (`BLEU`) | |
| neutre, baisse, référence | gris `#495B5B` (`GRIS`) | |
| aplats, volumes, bandes | `#C9D8EC` (`BLEU_PALE`), `#E2E6E6` (`GRIS_PALE`) | |
| performance en pourcentage | vert `#198754`, rouge `#DC3545` | **en texte seulement** : jamais un fond, une barre, une bande |
| jaune, orange, violet, rose, feu tricolore | interdits | |

| Format | Fonction | Exemple |
|---|---|---|
| montant | `fcfa` | `42 500` |
| pourcentage d'axe | `pct` | `-4 %` |
| date d'axe | `date_fr` | `sept. 2026`, sans dépendre de la langue du système |
| décimale dans un texte | `f"{x:.1f}".replace(".", ",")` | `21,3` |

Police : DejaVu Sans. Inter, la police de l'application, n'existe sur le
serveur qu'en format web (`woff2`), que matplotlib ne lit pas.

## 2. Un cours avec ses jours sans échange

```python
px = d.cours("UNLC", "2025-01-01")["UNLC.ci"]
ech = d.echanges("UNLC", "2025-01-01")["UNLC.ci"]
fig, ax = plt.subplots(figsize=(11, 4.5))
n = marquer_sans_echange(ax, ech)
ax.plot(px.index, px, color=BLEU, lw=1.2)
ax.yaxis.set_major_formatter(FuncFormatter(fcfa))
ax.xaxis.set_major_formatter(FuncFormatter(date_fr))
ax.set_title(f"UNLC : clôtures depuis janvier 2025, {n} séances sans échange en gris", loc="left")
fig.savefig("/tmp/unlc.png", bbox_inches="tight")
```

`d.cours()` reporte la clôture de la veille : sans les bandes grises, un palier
se lit comme un cours stable alors que personne n'a échangé.

## 3. Une matrice de corrélation

Rendements pris sur les dates où les deux titres ont été échangés, puis
`d.mesures.correlation` : les chiffres sont ceux de BRVM app.
`d.mesures.correlation` aligne deux séries **par la fin**, pas par date :
lui passer des séries non alignées donne un chiffre faux. L'analyse elle-même
relève de la skill `correlation-analysis`.

```python
import numpy as np, pandas as pd
from matplotlib.colors import LinearSegmentedColormap

titres = d.tickers(["SNTS", "SGBC", "ORAC", "ETIT", "SIBC"])
px, ech = d.cours(titres, "2023-01-01"), d.echanges(titres, "2023-01-01")

def paire(a, b):
    communs = ech[a] & ech[b]
    ra, rb = px.loc[communs, a].pct_change().dropna(), px.loc[communs, b].pct_change().dropna()
    return d.mesures.correlation(ra.to_numpy(), rb.to_numpy())

m = pd.DataFrame([[1.0 if a == b else paire(a, b) for b in titres] for a in titres],
                 index=[t.split(".")[0] for t in titres], columns=[t.split(".")[0] for t in titres])
carte = LinearSegmentedColormap.from_list("bleu_gris", [GRIS, "white", BLEU])
fig, ax = plt.subplots(figsize=(6.5, 5.5))
im = ax.imshow(m.astype(float), cmap=carte, vmin=-1, vmax=1)
ax.set_xticks(range(len(m)), m.columns); ax.set_yticks(range(len(m)), m.index); ax.grid(False)
for i in range(len(m)):
    for j in range(len(m)):
        v = m.iloc[i, j]
        ax.text(j, i, "" if v is None else f"{v:.2f}".replace(".", ","), ha="center", va="center",
                color="white" if v is not None and abs(v) > 0.6 else TEXTE)
fig.colorbar(im, ax=ax, shrink=0.8)
ax.set_title("Corrélations des rendements quotidiens depuis 2023", loc="left")
```

## 4. Un tableau des rendements mensuels

Performance en texte vert ou rouge sur fond blanc : c'est l'exception de la
charte. Les rendements par mois viennent de la skill `ohlcv-processing` (NaN
pour un mois sans échange).

```python
sys.path.insert(0, ".claude/skills/ohlcv-processing/scripts")
from reechantillonner import rendements_periodes

r = rendements_periodes("SNTS", "ME", "2022-01-01")["SNTS.sn"]
t = pd.DataFrame({"annee": r.index.year, "mois": r.index.month, "r": r.values}).pivot(index="annee", columns="mois", values="r")
fig, ax = plt.subplots(figsize=(11, 0.5 + 0.35 * len(t)))
ax.axis("off")
mois = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
for j, nom in enumerate(mois):
    ax.text(j + 1, 0, nom, ha="center", fontweight="bold")
for i, (annee, ligne) in enumerate(t.iterrows(), start=1):
    ax.text(0, i, str(annee), ha="center", fontweight="bold")
    for j in range(1, 13):
        v = ligne.get(j)
        if pd.notna(v):
            ax.text(j, i, f"{v * 100:+.1f} %".replace(".", ","), ha="center", color=VERT if v >= 0 else ROUGE)
ax.set_xlim(-0.5, 12.5); ax.set_ylim(len(t) + 0.5, -0.5)
```

## 5. Un graphique interactif (plotly)

plotly 6 est installé (la version 7 est exclue de `le `.venv` de BRVM app`) ; `kaleido`
est **absent** : pas d'export en PNG, seulement en HTML. `include_plotlyjs=True`
rend le fichier lisible sans accès à Internet.

```python
import plotly.graph_objects as go

b = d.ohlcv("SNTS", "2026-01-01", calendrier=False)
fig = go.Figure(go.Candlestick(
    x=b.index, open=b["ouverture"], high=b["plus_haut"], low=b["plus_bas"], close=b["cloture"],
    increasing_line_color=BLEU, increasing_fillcolor=BLEU, decreasing_line_color=GRIS, decreasing_fillcolor=GRIS))
feries = pd.bdate_range(b.index.min(), b.index.max()).difference(d.seances())   # jours ouvrés sans séance
fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"]), dict(values=feries)])
fig.update_layout(template="plotly_white", separators=", ", font_family="DejaVu Sans, sans-serif",
                  xaxis_rangeslider_visible=False, yaxis_tickformat=",.0f", title="SNTS depuis janvier 2026")
fig.write_html("/tmp/snts.html", include_plotlyjs=True)
```

`separators=", "` : virgule décimale, espace entre les milliers.

## 6. Enregistrer

| Usage | Réglage |
|---|---|
| écran, courriel | `fig.savefig(chemin, dpi=150, bbox_inches="tight")` |
| PowerPoint (présentation PowerPoint) | `dpi=200`, largeur 11 pouces |
| impression | `dpi=300` ou `.pdf` |
| page web | plotly, `write_html` |

Toujours `plt.close(fig)` dans une boucle : sinon la mémoire monte sur un
serveur qui est aussi la production.
