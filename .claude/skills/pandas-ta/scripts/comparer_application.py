"""Compare, indicateur par indicateur, pandas-ta et le calcul de BRVM app (utils.py).

Les fonctions `calculate_*` de utils.py (TA-Lib quand il est installé, repli
pandas sinon) sont appelées telles quelles, en lecture. Les deux calculs
portent sur les mêmes séances d'échange (les 520 dernières par défaut).

    .venv/Scripts/python -W ignore comparer_application.py SNTS
    .venv/Scripts/python -W ignore comparer_application.py SNTS SGBC ORAC ETIT --seances 520

La page Analyse technique de l'app calcule, elle aussi, sur les seules séances
où le titre a coté (``quant/technique.bougies``) : ce script compare les
formules sur la même entrée.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pandas-ta" / "scripts"))
from calculer_indicateurs import cci, cotations, d, fenetre_sans_ecart, mfi, stochastique  # noqa: E402

sys.path.insert(0, str(d.RACINE))
try:
    import utils as app  # noqa: E402  (BRVM app, lu tel quel)
except ModuleNotFoundError:
    # Dépôt de données (Scraper-BRVM) : utils.py n'existe que dans BRVM app, à désigner.
    _app = os.environ.get("BRVM_APP_SOURCE")
    if not _app or not (Path(_app) / "utils.py").exists():
        raise SystemExit("utils.py de BRVM app introuvable : régler BRVM_APP_SOURCE vers un clone de brvm-app")
    sys.path.append(_app)
    import utils as app  # noqa: E402

SEUIL = 1e-6  # écart jugé nul, en unité de l'indicateur


def paires(df: pd.DataFrame) -> dict[str, tuple[pd.Series, pd.Series]]:
    """Pour chaque indicateur : (série de l'application, série pandas-ta)."""
    h, b, c, v = (df[k].astype(float) for k in ("high", "low", "close", "volume"))
    ta = df.ta
    return {
        "SMA 20": (app.calculate_sma(c, 20), ta.sma(length=20)),
        "EMA 12": (app.calculate_ema(c, 12), ta.ema(length=12)),
        # Les deux : lissage de Wilder (l'app depuis octobre 2026).
        "RSI 14, pandas-ta (Wilder)": (app.calculate_rsi(c, 14), ta.rsi(length=14)),
        "MACD histogramme": (app.calculate_macd(c)["histogram"], ta.macd()["MACDh_12_26_9"]),
        "Stochastique %K, pandas-ta": (app.calculate_stoch(h, b, c)["k"], ta.stoch()["STOCHk_14_3_3"]),
        "Stochastique %K, corrigé": (app.calculate_stoch(h, b, c)["k"], stochastique(df)["STOCHk_14_3_3"]),
        "Williams %R, pandas-ta": (app.calculate_williams_r(h, b, c), ta.willr(length=14)),
        "Williams %R, corrigé": (app.calculate_williams_r(h, b, c),
                                 ta.willr(length=14).mask(fenetre_sans_ecart(df), -50.0)),
        "ROC 10": (app.calculate_roc(c, 10), ta.roc(length=10)),
        "ADX 14": (app.calculate_adx(h, b, c)["adx"], ta.adx()["ADX_14"]),
        "ATR 14": (app.calculate_atr(h, b, c, 14), ta.atr(length=14)),
        "OBV": (app.calculate_obv(c, v), ta.obv()),
        "Bollinger haute, ddof=1 (défaut)": (app.calculate_bbands(c, 20, 2.0)["upper"],
                                             ta.bbands(length=20)["BBU_20_2.0_2.0"]),
        "Bollinger haute, ddof=0": (app.calculate_bbands(c, 20, 2.0)["upper"],
                                    ta.bbands(length=20, ddof=0)["BBU_20_2.0_2.0"]),
        "CCI 20, pandas-ta": (app.calculate_cci(h, b, c, 20), ta.cci(length=20)),
        "CCI 20, corrigé": (app.calculate_cci(h, b, c, 20), cci(df)),
        "MFI 14, pandas-ta": (app.calculate_mfi(h, b, c, v, 14), ta.mfi(length=14)),
        "MFI 14, corrigé": (app.calculate_mfi(h, b, c, v, 14), mfi(df)),
    }


def verdict(a: pd.Series, p: pd.Series) -> dict:
    a = pd.Series(np.asarray(a, dtype=float), index=p.index)
    p = p.astype(float)
    ecart = (a - p).abs()
    communs = ecart.dropna()
    if communs.empty:
        return {"verdict": "non comparable"}
    derniers = communs.tail(250)
    if communs.max() < SEUIL:
        texte = "identique"
    elif derniers.max() < SEUIL * 100:
        # première séance (comptée depuis le début du calcul) après laquelle l'écart reste négligeable
        au_dela = communs[::-1].gt(SEUIL * 100).cumsum()[::-1].eq(0)
        texte = f"identique après {p.index.get_loc(au_dela.idxmax())} séances"
    else:
        texte = "diffère"
    # Une valeur d'un seul côté, une fois les deux calculs amorcés, est aussi un écart.
    depart = max(a.first_valid_index(), p.first_valid_index())
    seul = int((a.loc[depart:].notna() != p.loc[depart:].notna()).sum())
    if seul:
        texte += f", {seul} NaN d'un seul côté"
    return {
        "application": round(float(a.iloc[-1]), 4),
        "pandas_ta": round(float(p.iloc[-1]), 4),
        "ecart_max_250": float(f"{derniers.max():.3g}"),
        "nan_pandas_ta": int(p.isna().sum()),
        "nan_application": int(a.isna().sum()),
        "verdict": texte,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("titres", nargs="+")
    parser.add_argument("--seances", type=int, default=520)
    args = parser.parse_args()
    print(f"BRVM app : TA-Lib {'actif' if app.TALIB_AVAILABLE else 'absent (repli pandas)'}\n")
    for code in args.titres:
        df = cotations(code, args.seances)
        table = pd.DataFrame({nom: verdict(a, p) for nom, (a, p) in paires(df).items()}).T
        print(f"== {code} : {len(df)} séances d'échange, du {df.index[0].date()} au {df.index[-1].date()}")
        with pd.option_context("display.width", 200):
            print(table.to_string())
        print()


if __name__ == "__main__":
    main()
