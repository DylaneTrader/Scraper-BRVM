"""Graphiques BRVM à la charte de l'application : chandeliers, valeur et perte, distribution, opérations.

Fond blanc, bleu et gris de l'application (en-tête de BRVM app/static/css/action.css),
hausse en bleu, baisse en gris, montants en FCFA, dates en français, jours sans
échange marqués. Données par le module `donnees` de brvm-quant, mesures par
`d.mesures` (le code de BRVM app).

    .venv/Scripts/python -W ignore graphiques.py SNTS --dossier /tmp/graphes
    .venv/Scripts/python -W ignore graphiques.py SICC --quoi chandeliers --dossier /tmp/graphes
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import mplfinance as mpf  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402
from scipy import stats  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

# Charte de l'application : fond blanc, aucune couleur vive ; vert et rouge réservés au texte d'une performance.
BLEU, BLEU_FONCE, BLEU_CLAIR, BLEU_PALE = "#004C90", "#003366", "#6795C9", "#C9D8EC"
GRIS, GRIS_MOYEN, GRIS_CLAIR, GRIS_PALE = "#495B5B", "#7E8C8C", "#C7CECE", "#E2E6E6"
TEXTE, VERT, ROUGE = "#2B3636", "#198754", "#DC3545"
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def appliquer_charte() -> None:
    plt.rcParams.update({
        "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
        "axes.edgecolor": GRIS_CLAIR, "axes.labelcolor": TEXTE, "text.color": TEXTE,
        "xtick.color": GRIS, "ytick.color": GRIS, "axes.grid": True, "grid.color": GRIS_PALE,
        "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
        "axes.prop_cycle": plt.cycler(color=[BLEU, GRIS, BLEU_CLAIR, GRIS_MOYEN]),
        "font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 12, "axes.titleweight": "bold",
        "legend.frameon": False, "savefig.dpi": 150,
    })


def fcfa(x, _=None) -> str:
    return f"{x:,.0f}".replace(",", " ")


def pct(x, _=None) -> str:
    return f"{x * 100:.0f} %"


def date_fr(x, _=None) -> str:
    jour = mdates.num2date(x)
    return f"{MOIS[jour.month - 1]} {jour.year}"


def marquer_sans_echange(ax, echange: pd.Series) -> int:
    """Bande grise sur chaque suite de séances sans échange ; rend leur nombre."""
    absents = ~echange.astype(bool)
    groupes = (absents != absents.shift()).cumsum()
    for _, bloc in echange[absents].groupby(groupes[absents]):
        ax.axvspan(bloc.index[0] - pd.Timedelta(hours=12), bloc.index[-1] + pd.Timedelta(hours=12),
                   color=GRIS_PALE, zorder=0, lw=0)
    return int(absents.sum())


def chandeliers(code: str, dossier: Path, mois: int = 6) -> Path:
    """Chandeliers, moyennes 20 et 50 séances d'échange, volume en millions de FCFA."""
    debut = (d.seances().max() - pd.DateOffset(months=mois)).date()
    brut = d.ohlcv(code, calendrier=False)
    mm = pd.DataFrame({f"mm{n}": brut["cloture"].rolling(n).mean() for n in (20, 50)})
    df = d.ohlcv(code, debut)  # calendrier complet : les jours sans échange ont leur place
    # d.ohlcv s'arrête à la dernière séance échangée : on prolonge jusqu'à la dernière séance BRVM,
    # sinon un titre qui ne s'échange plus a l'air à jour.
    df = df.reindex(d.seances(df.index.min()))
    df["volume_fcfa"] = df["volume_fcfa"].fillna(0.0)
    sans = ~df["echange"].eq(True)
    marques = df["cloture"].ffill().where(sans)  # une croix au cours reporté, faute d'échange
    df.loc[sans, ["ouverture", "plus_haut", "plus_bas", "cloture"]] = np.nan  # un trou, pas une bougie plate
    x = df.rename(columns={"ouverture": "Open", "plus_haut": "High", "plus_bas": "Low", "cloture": "Close"})
    x["Volume"] = df["volume_fcfa"] / 1e6
    mm = mm.reindex(df.index, method="ffill")
    ajouts = [mpf.make_addplot(mm["mm20"], color=BLEU_CLAIR, width=1.0),
              mpf.make_addplot(mm["mm50"], color=GRIS_MOYEN, width=1.0)]
    if sans.any():
        ajouts.append(mpf.make_addplot(marques, type="scatter", marker="x", markersize=25, color=GRIS))
    style = mpf.make_mpf_style(
        marketcolors=mpf.make_marketcolors(up=BLEU, down=GRIS, edge="inherit", wick="inherit",
                                           volume={"up": BLEU_PALE, "down": GRIS_CLAIR}),
        facecolor="white", figcolor="white", gridcolor=GRIS_PALE, gridstyle="-",
        rc={"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": GRIS_CLAIR})
    fig, axes = mpf.plot(x, type="candle", style=style, addplot=ajouts, volume=True, returnfig=True,
                         figsize=(11, 6.5), datetime_format="%d/%m", xrotation=0, show_nontrading=False,
                         ylabel="Cours (FCFA)", ylabel_lower="Volume\n(M FCFA)", tight_layout=True)
    axes[0].yaxis.set_major_formatter(FuncFormatter(fcfa))
    titre = f"{code} : {mois} derniers mois, moyennes 20 et 50 séances"
    if sans.any():
        titre += f" ; × : {int(sans.sum())} séances sans échange"
    axes[0].set_title(titre, loc="left", fontsize=11, fontweight="bold", color=TEXTE)
    chemin = dossier / f"chandeliers_{code}.png"
    fig.savefig(chemin, bbox_inches="tight")
    plt.close(fig)
    return chemin


def valeur_et_perte(code: str, dossier: Path, annees: int = 3, indice: str = "BRVMC") -> Path:
    """Base 100 du titre et de l'indice, puis perte depuis le plus haut (d.mesures.courbe_drawdown)."""
    debut = (d.seances().max() - pd.DateOffset(years=annees)).date()
    ticker = d.tickers(code)[0]
    px = d.cours(code, debut)[ticker].dropna()
    ind = d.indices(indice, debut)[indice].reindex(px.index).ffill()
    fig, (h, b) = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True, height_ratios=[2, 1])
    for serie, nom, style in ((px, code, "-"), (ind, indice, "--")):
        h.plot(serie.index, serie / serie.iloc[0] * 100, style, lw=1.4 if style == "-" else 1.1,
               color=BLEU if style == "-" else GRIS, label=nom)
        perte = pd.Series(dict(d.mesures.courbe_drawdown(list(zip(serie.index, serie)))), dtype=float)
        if style == "-":
            b.fill_between(perte.index, perte / 100, 0, color=BLEU_PALE, lw=0)
        b.plot(perte.index, perte / 100, style, lw=0.9, color=BLEU if style == "-" else GRIS)
    perf = px.iloc[-1] / px.iloc[0] - 1
    h.set_title(f"{code} face à {indice}, base 100 au {px.index[0]:%d/%m/%Y}", loc="left")
    h.text(0.01, 0.95, f"{code} : ", transform=h.transAxes, va="top")
    h.text(0.075, 0.95, f"{perf * 100:+.1f} %".replace(".", ","), transform=h.transAxes, va="top",
           color=VERT if perf >= 0 else ROUGE)  # seule exception de la charte : la performance en texte
    h.legend(loc="lower right")
    b.set_ylabel("Perte depuis\nle plus haut")
    b.yaxis.set_major_formatter(FuncFormatter(pct))
    b.set_title(f"Perte maximale {code} : {d.mesures.drawdown_maximum(px.to_numpy()):.1f} %".replace(".", ","),
                loc="left", fontsize=10, fontweight="normal")
    b.xaxis.set_major_formatter(FuncFormatter(date_fr))
    fig.tight_layout()
    chemin = dossier / f"valeur_{code}.png"
    fig.savefig(chemin, bbox_inches="tight")
    plt.close(fig)
    return chemin


def distribution(code: str, dossier: Path, debut: str = "2019-01-01") -> Path:
    """Rendements quotidiens entre séances d'échange, loi normale de même écart-type, VaR historique."""
    ticker = d.tickers(code)[0]
    r = d.rendements(code, debut)[ticker].dropna()
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.hist(r, bins=np.arange(-0.12, 0.1201, 0.0025), density=True, color=BLEU_PALE, edgecolor=BLEU, lw=0.4)
    grille = np.linspace(-0.12, 0.12, 400)
    ax.plot(grille, stats.norm.pdf(grille, r.mean(), r.std(ddof=1)), "--", color=GRIS, lw=1.2,
            label="loi normale de même écart-type")
    var = d.mesures.var_historique(r.to_numpy())
    ax.axvline(var, color=BLEU_FONCE, lw=1.3, label=f"VaR historique 95 % : {var * 100:.2f} %".replace(".", ","))
    for signe in (-1, 1):
        ax.axvline(signe * d.LIMITE_VARIATION, color=GRIS_MOYEN, lw=0.8, ls=":")
    ax.text(d.LIMITE_VARIATION, ax.get_ylim()[1] * 0.5, " limite ±7,5 %", color=GRIS_MOYEN)
    nuls = (r == 0).mean()
    ax.set_title(f"{code} : {len(r)} rendements quotidiens depuis {pd.Timestamp(debut):%Y} ; "
                 f"{nuls * 100:.0f} % valent exactement 0", loc="left")
    ax.text(0.01, 0.95, f"Volatilité annualisée : {d.mesures.volatilite_annualisee(r.to_numpy())} %".replace(".", ","),
            transform=ax.transAxes, va="top")
    ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x * 100:.0f} %"))
    ax.set_xlim(-0.12, 0.12)
    ax.set_yticks([])
    ax.legend(loc="upper right")
    fig.tight_layout()
    chemin = dossier / f"distribution_{code}.png"
    fig.savefig(chemin, bbox_inches="tight")
    plt.close(fig)
    return chemin


def operations(code: str, dossier: Path, annees: int = 2) -> Path:
    """Exemple de tracé : croisement des moyennes 20 et 50, exécution au premier échange après J."""
    ticker = d.tickers(code)[0]
    brut = d.ohlcv(code, calendrier=False)["cloture"]
    au_dessus = brut.rolling(20).mean() > brut.rolling(50).mean()
    debut = d.seances().max() - pd.DateOffset(years=annees)
    entrees = au_dessus & ~au_dessus.shift(1, fill_value=True)
    sorties = ~au_dessus & au_dessus.shift(1, fill_value=False)
    px = d.cours(code, debut.date())[ticker]
    dates_echange = brut.index

    def execution(signaux: pd.Series) -> pd.DatetimeIndex:
        jours = signaux[signaux & (signaux.index >= debut)].index
        positions = dates_echange.searchsorted(jours, side="right")  # premier échange APRÈS le signal
        return dates_echange[positions[positions < len(dates_echange)]]

    achats, ventes = execution(entrees), execution(sorties)
    fig, ax = plt.subplots(figsize=(11, 5.5))
    ax.plot(px.index, px, color=GRIS_MOYEN, lw=1)
    ax.scatter(achats, brut.reindex(achats), marker="^", s=70, color=BLEU, zorder=3, label="achat, exécuté en J+1")
    ax.scatter(ventes, brut.reindex(ventes), marker="v", s=70, color=GRIS, zorder=3, label="sortie, exécutée en J+1")
    ax.set_title(f"{code} : croisements des moyennes 20 et 50 séances, {len(achats)} achats, {len(ventes)} sorties",
                 loc="left")
    ax.text(0.01, 0.95, "Exemple de tracé, pas une stratégie testée (skill vectorbt)", transform=ax.transAxes,
            va="top", color=GRIS)
    ax.yaxis.set_major_formatter(FuncFormatter(fcfa))
    ax.set_ylabel("Cours (FCFA)")
    ax.xaxis.set_major_formatter(FuncFormatter(date_fr))
    ax.legend(loc="lower right")
    fig.tight_layout()
    chemin = dossier / f"operations_{code}.png"
    fig.savefig(chemin, bbox_inches="tight")
    plt.close(fig)
    return chemin


GRAPHIQUES = {"chandeliers": chandeliers, "valeur": valeur_et_perte, "distribution": distribution,
              "operations": operations}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("titre")
    parser.add_argument("--dossier", required=True)
    parser.add_argument("--quoi", nargs="*", choices=sorted(GRAPHIQUES), default=sorted(GRAPHIQUES))
    args = parser.parse_args()
    dossier = Path(args.dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    appliquer_charte()
    for quoi in args.quoi:
        print(GRAPHIQUES[quoi](args.titre.upper(), dossier))
    print(f"Dernière séance lue : {d.seances().max().date()}")


if __name__ == "__main__":
    main()
