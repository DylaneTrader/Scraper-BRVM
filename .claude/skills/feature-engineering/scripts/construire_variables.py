"""Panneau de variables explicatives (une ligne par séance et par titre) et sa cible.

Chaque variable n'utilise que ce qui est connu à la clôture de J. La cible est
le rendement de la clôture de J+1 à celle de J+1+h, vide si le titre n'est pas
échangé en J+1 (ordre inexécutable). Les fondamentaux d'un exercice ne servent
qu'à partir de leur date de disponibilité supposée (voir `disponibilite`).

    .venv/Scripts/python -W ignore construire_variables.py --debut 2019-01-01
    .venv/Scripts/python -W ignore construire_variables.py SNTS SGBC ORAC ETIT --debut 2019-01-01 --horizon 20
    .venv/Scripts/python -W ignore construire_variables.py --debut 2019-01-01 --csv /chemin/panneau.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pandas-ta" / "scripts"))
import donnees as d  # noqa: E402
from calculer_indicateurs import indicateurs  # noqa: E402  (réglages et corrections de la skill pandas-ta)

AMORCE_JOURS = 420  # calendaires chargés avant `debut` pour les fenêtres de 252 séances
HORIZON = 20  # séances
SEUIL_SUSPECT = 0.30  # corrélation de rang moyenne avec la cible au-delà : fuite probable


def disponibilite(fond: pd.DataFrame, divs: pd.DataFrame) -> pd.Series:
    """Date à partir de laquelle l'exercice N d'un titre est supposé connu.

    Aucune date de publication en base : hypothèse prudente, la plus tardive de
    deux dates, le 1er juillet N+1 et le détachement du dividende N ; sans
    dividende daté, le 1er octobre N+1. La date d'un détachement vaut même
    quand son montant n'est pas retenu.
    """
    det = divs.dropna(subset=["date_detachement"]).set_index(["ticker", "exercice"])["date_detachement"]
    rendu = []
    for _, ligne in fond.iterrows():
        juillet = pd.Timestamp(int(ligne["exercice"]) + 1, 7, 1)
        cle = (ligne["ticker"], ligne["exercice"])
        if cle in det.index:
            rendu.append(max(juillet, pd.Timestamp(det.loc[cle])))
        else:
            rendu.append(pd.Timestamp(int(ligne["exercice"]) + 1, 10, 1))
    return pd.Series(rendu, index=fond.index)


def _fondamental_connu(fond: pd.DataFrame, ticker: str, colonne: str, jours: pd.DatetimeIndex) -> pd.Series:
    """Dernière valeur publiée à chaque date, selon `disponible`."""
    f = fond[(fond["ticker"] == ticker) & fond[colonne].notna()].sort_values("disponible")
    if f.empty:
        return pd.Series(np.nan, index=jours)
    serie = f.groupby("disponible")[colonne].last().astype(float)
    return serie.reindex(jours.union(serie.index)).ffill().reindex(jours)


def variables_titre(ticker, px, ech, rj, vol, indice, fond, divs) -> pd.DataFrame:
    jours = px.index
    p, e, r, v = px[ticker], ech[ticker], rj[ticker], vol[ticker]
    x = pd.DataFrame(index=jours)
    # Prix : sur le dernier cours connu (reporté les jours sans échange).
    for n in (5, 20, 60, 120):
        x[f"mom_{n}"] = p / p.shift(n) - 1
    x["mom_252_21"] = p.shift(21) / p.shift(252) - 1
    x["perte_252"] = p / p.rolling(252, min_periods=120).max() - 1
    # Volatilité : écart-type (n-1) des rendements entre séances d'échange, 252 (convention d.mesures et BRVM app).
    x["vol_20"] = r.rolling(20, min_periods=12).std(ddof=1) * np.sqrt(d.SEANCES_PAR_AN)
    x["vol_60"] = r.rolling(60, min_periods=40).std(ddof=1) * np.sqrt(d.SEANCES_PAR_AN)
    # Liquidité.
    x["part_echange_60"] = e.astype(float).rolling(60).mean()
    groupes = e.cumsum()
    x["seances_sans_echange"] = (~e).astype(int).groupby(groupes).cumsum()
    x["log_volume_60"] = np.log10(v.rolling(60).median() + 1)
    x["volume_20_120"] = np.log((v.rolling(20).mean() + 1) / (v.rolling(120).mean() + 1))
    x["amihud_60"] = (r.abs() / v.where(v > 0)).rolling(60, min_periods=20).mean() * 1e9
    # Technique : séances d'échange seulement, réglages de l'application, puis reporté.
    t = indicateurs(ticker, seances=100_000)
    tech = pd.DataFrame({
        "rsi_14": t["RSI_14"], "adx_14": t["ADX_14"], "natr_14": t["NATR_14"],
        "macd_h_rel": t["MACDh_12_26_9"] / t["close"], "ecart_mm50": t["close"] / t["SMA_50"] - 1,
        "ecart_mm200": t["close"] / t["SMA_200"] - 1, "plates_20": t["plates_20"],
    })
    x = x.join(tech.reindex(jours, method="ffill"))
    # Marché.
    x["mom_indice_20"] = indice / indice.shift(20) - 1
    x["force_rel_60"] = x["mom_60"] - (indice / indice.shift(60) - 1)
    betas = d.mesures.beta_glissant(p[e].to_dict(), indice.dropna().to_dict(), 120)
    x["beta_120"] = pd.Series(dict(betas), dtype=float).reindex(jours, method="ffill") if betas else np.nan
    # Fondamentaux, décalés à leur disponibilité ; jamais la colonne `per` de la base.
    x["per"] = p / _fondamental_connu(fond, ticker, "bnpa_fcfa", jours).where(lambda s: s > 0)
    x["croissance_rn"] = _fondamental_connu(fond, ticker, "croissance_rn_pct", jours) / 100
    # Dividendes retenus seulement (montant cohérent avec les cours, règle de l'application), comptés à
    # partir de `connu_le` : au-delà de 15 % du cours, la clôture qui confirme la baisse.
    dv = divs[(divs["ticker"] == ticker) & divs["retenu"]]
    montant = dv.groupby("connu_le")["montant_net_fcfa"].sum().astype(float)
    dernier = montant.reindex(jours, method="ffill")  # dernier dividende retenu connu à la date
    depuis = jours - pd.Series(montant.index, index=montant.index).reindex(jours, method="ffill")
    x["rendement_div"] = dernier.where(depuis <= pd.Timedelta(days=400)) / p
    return x


def panneau(codes=None, debut="2019-01-01", fin=None, horizon: int = HORIZON) -> pd.DataFrame:
    """Variables et cible, indexées par (date, ticker), à partir de `debut`."""
    # Tous les titres cotés sur la période : `d.univers(debut, fin)` choisirait avec l'avenir.
    # On filtre ensuite ligne par ligne sur `part_echange_60`, connue à la date.
    titres = d.tickers(codes) if codes else list(d.liquidite(None, debut, fin).index)
    charge = (pd.Timestamp(debut) - pd.Timedelta(days=AMORCE_JOURS)).date()
    px = d.cours(titres, charge, fin)
    ech = d.echanges(titres, charge, fin).reindex_like(px).fillna(False).astype(bool)
    rj = d.rendements(titres, charge, fin).reindex_like(px)
    vol = d.volumes(titres, charge, fin).reindex_like(px)
    indice = d.indices("BRVMC", charge, fin)["BRVMC"].reindex(px.index).ffill()
    fond = d.fondamentaux(titres)
    divs = d.dividendes(titres)
    divs["date_detachement"] = pd.to_datetime(divs["date_detachement"])
    fond["disponible"] = disponibilite(fond, divs)

    morceaux = []
    for ticker in titres:
        x = variables_titre(ticker, px, ech, rj, vol, indice, fond, divs)
        p = px[ticker]
        x["cible"] = (p.shift(-(1 + horizon)) / p.shift(-1) - 1).where(ech[ticker].shift(-1, fill_value=False))
        x["ticker"] = ticker
        morceaux.append(x[(x.index >= pd.Timestamp(debut)) & p.notna()])
    return pd.concat(morceaux).rename_axis("date").set_index("ticker", append=True).sort_index()


def correlation_rang(pan: pd.DataFrame, variables: list[str]) -> pd.DataFrame:
    """Corrélation de rang, date par date, entre chaque variable et la cible (coefficient d'information)."""
    rangs = pan[variables + ["cible"]].groupby(level="date").rank(pct=True)
    rangs = rangs[pan["cible"].notna()]
    lignes = []
    for v in variables:
        # Une variable commune à tous les titres (indice) n'a pas de rang : pas de corrélation.
        par_date = rangs.groupby(level="date").apply(
            lambda g: g[v].corr(g["cible"]) if g[v].notna().sum() >= 4 and g[v].nunique() > 1 else np.nan
        ).dropna()
        lignes.append({"variable": v, "vide": round(float(pan[v].isna().mean()), 3),
                       "corr_rang_moy": round(float(par_date.mean()), 4) if len(par_date) else np.nan,
                       "dates_positives": round(float((par_date > 0).mean()), 3) if len(par_date) else np.nan,
                       "dates": len(par_date)})
    return pd.DataFrame(lignes).set_index("variable")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("titres", nargs="*")
    parser.add_argument("--debut", default="2019-01-01")
    parser.add_argument("--fin")
    parser.add_argument("--horizon", type=int, default=HORIZON)
    parser.add_argument("--csv", help="écrire le panneau dans ce fichier")
    args = parser.parse_args()

    pan = panneau(args.titres or None, args.debut, args.fin, args.horizon)
    variables = [c for c in pan.columns if c != "cible"]
    dates = pan.index.get_level_values("date")
    print(f"Panneau : {pan.index.get_level_values('ticker').nunique()} titres, {dates.nunique()} séances "
          f"du {dates.min().date()} au {dates.max().date()}, {len(pan)} lignes, {len(variables)} variables")
    print(f"Cible : rendement de J+1 à J+1+{args.horizon}, renseignée sur {pan['cible'].notna().mean():.0%} des lignes")
    table = correlation_rang(pan, variables)
    # Au-delà du seuil et sur assez de dates pour que ce ne soit pas du bruit.
    alerte = (table["corr_rang_moy"].abs() > SEUIL_SUSPECT) & (table["dates"] >= 250)
    table["suspect"] = np.where(alerte, "FUITE ?", "")
    with pd.option_context("display.width", 160):
        print(table.sort_values("corr_rang_moy", key=abs, ascending=False).to_string())
    print("\nCorrélations mesurées sur tout l'échantillon : une description, pas une preuve (skill walk-forward-validation).")
    if args.csv:
        pan.to_csv(args.csv)
        print(f"Panneau écrit : {args.csv}")


if __name__ == "__main__":
    main()
