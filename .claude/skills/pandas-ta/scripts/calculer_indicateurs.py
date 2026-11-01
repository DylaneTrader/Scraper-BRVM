"""Indicateurs techniques d'un titre BRVM par pandas-ta, aux réglages par défaut de BRVM app.

Calcule sur les seules séances d'échange (`calendrier=False`), sur les 520
dernières. Avec TA-Lib installé (le cas du .venv de l'app), pandas-ta lui
délègue le calcul, comme utils.py : les valeurs sont celles des
`calculate_*` de l'app, RSI de Wilder compris.
Quatre indicateurs sont recalculés : le CCI et le MFI (faux dans pandas-ta
0.4.71b0 sans TA-Lib), le stochastique et le Williams %R (0 et NaN sur une
fenêtre sans aucun écart de cours, mis à 50 et -50).

    .venv/Scripts/python -W ignore calculer_indicateurs.py SNTS
    .venv/Scripts/python -W ignore calculer_indicateurs.py ETIT
    .venv/Scripts/python -W ignore calculer_indicateurs.py --univers        # une ligne par titre
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_ta as ta

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

SEANCES_CALCUL = 520  # au-delà, plus d'effet du point de départ (RSI, ADX, EMA)
FENETRE_FIGEE = 20  # séances regardées pour dire si les indicateurs de volatilité sont lisibles

# Les réglages par défaut des fonctions calculate_* de utils.py (BRVM app).
ETUDE = ta.Study(
    name="BRVM app",
    ta=[
        {"kind": "sma", "length": 20}, {"kind": "sma", "length": 50}, {"kind": "sma", "length": 200},
        {"kind": "ema", "length": 12}, {"kind": "ema", "length": 26},
        {"kind": "rsi", "length": 14},
        {"kind": "macd", "fast": 12, "slow": 26, "signal": 9},
        {"kind": "stoch", "k": 14, "d": 3, "smooth_k": 3},
        {"kind": "willr", "length": 14},
        {"kind": "roc", "length": 10},
        {"kind": "adx", "length": 14},
        {"kind": "bbands", "length": 20, "lower_std": 2.0, "upper_std": 2.0, "ddof": 0},
        {"kind": "atr", "length": 14},
        {"kind": "natr", "length": 14, "mamode": "rma"},  # défaut "ema" : autre chiffre que l'ATR
        {"kind": "obv"},
    ],
)


def cotations(code: str, seances: int = SEANCES_CALCUL) -> pd.DataFrame:
    """Les dernières séances d'échange, colonnes aux noms qu'attend pandas-ta."""
    brut = d.ohlcv(code, calendrier=False).tail(seances)
    return brut.rename(columns={"ouverture": "open", "plus_haut": "high", "plus_bas": "low",
                                "cloture": "close", "volume_titres": "volume"})


def cci(df: pd.DataFrame, longueur: int = 20) -> pd.Series:
    """CCI juste, et 0 quand le prix typique n'a pas bougé de la fenêtre (règle de l'application)."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    moyenne = tp.rolling(longueur).mean()
    ecart = tp.rolling(longueur).apply(lambda f: np.abs(f - f.mean()).mean(), raw=True)
    rendu = (tp - moyenne) / (0.015 * ecart.where(ecart > 0))
    return rendu.where(ecart != 0, 0.0).rename(f"CCI_{longueur}")


def mfi(df: pd.DataFrame, longueur: int = 14) -> pd.Series:
    """MFI de l'application : une séance à prix typique inchangé ne compte ni en hausse ni en baisse."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    flux = tp * df["volume"]
    hausse = flux.where(tp.diff() > 0, 0.0).rolling(longueur).sum()
    baisse = flux.where(tp.diff() < 0, 0.0).rolling(longueur).sum()
    rendu = 100 - 100 / (1 + hausse / baisse.replace(0, np.nan))
    rendu[baisse == 0] = 100.0
    rendu.iloc[:longueur] = np.nan
    return rendu.rename(f"MFI_{longueur}")


def fenetre_sans_ecart(df: pd.DataFrame, longueur: int = 14) -> pd.Series:
    """Vrai quand plus haut et plus bas n'ont pas bougé de toute la fenêtre."""
    return (df["high"].rolling(longueur).max() - df["low"].rolling(longueur).min()) == 0


def stochastique(df: pd.DataFrame, k: int = 14, lissage_k: int = 3, lissage_d: int = 3) -> pd.DataFrame:
    """Stochastique de l'application : %K brut à 50 sur une fenêtre sans écart (pandas-ta y met 0)."""
    haut, bas = df["high"].rolling(k).max(), df["low"].rolling(k).min()
    brut = (100 * (df["close"] - bas) / (haut - bas)).where(~fenetre_sans_ecart(df, k), 50.0)
    lisse = brut.rolling(lissage_k).mean()
    return pd.DataFrame({f"STOCHk_{k}_{lissage_k}_{lissage_d}": lisse,
                         f"STOCHd_{k}_{lissage_k}_{lissage_d}": lisse.rolling(lissage_d).mean()})


COLONNES = ["SMA_20", "SMA_50", "SMA_200", "EMA_12", "EMA_26", "RSI_14", "MACD_12_26_9", "MACDh_12_26_9",
            "MACDs_12_26_9", "STOCHk_14_3_3", "STOCHd_14_3_3", "WILLR_14", "ROC_10", "ADX_14", "DMP_14", "DMN_14",
            "BBL_20_2.0_2.0", "BBM_20_2.0_2.0", "BBU_20_2.0_2.0", "BBB_20_2.0_2.0", "BBP_20_2.0_2.0",
            "ATRr_14", "NATR_14", "OBV"]


def indicateurs(code: str, seances: int = SEANCES_CALCUL) -> pd.DataFrame:
    """Cotations et indicateurs, une ligne par séance d'échange.

    Un indicateur plus long que l'historique (SMA 200 d'un titre récent) est
    omis par pandas-ta : sa colonne est ajoutée ici, vide.
    """
    df = cotations(code, seances)
    df.ta.study(ETUDE, cores=0, verbose=False)
    for colonne in COLONNES:
        if colonne not in df:
            df[colonne] = np.nan
    df["CCI_20"] = cci(df)
    df["MFI_14"] = mfi(df)
    stoch = stochastique(df)
    df[stoch.columns] = stoch
    df["WILLR_14"] = df["WILLR_14"].mask(fenetre_sans_ecart(df, 14), -50.0)
    plates = (df["open"] == df["high"]) & (df["high"] == df["low"]) & (df["low"] == df["close"])
    df["plates_20"] = plates.rolling(FENETRE_FIGEE).mean()
    return df


def lecture(df: pd.DataFrame) -> list[tuple[str, str, str]]:
    """Dernières valeurs et leur lecture usuelle. Une lecture n'est pas un signal."""
    der = df.iloc[-1]
    c = der["close"]
    lignes = []
    for n in (20, 50, 200):
        mm = der[f"SMA_{n}"]
        lignes.append((f"SMA {n}", f"{mm:,.0f}", f"cours {c / mm - 1:+.1%}" if pd.notna(mm) else "non calculable"))
    rsi = der["RSI_14"]
    lignes.append(("RSI 14", f"{rsi:.1f}", "suracheté (> 70)" if rsi > 70 else "survendu (< 30)" if rsi < 30 else "zone neutre"))
    h, h_prec = der["MACDh_12_26_9"], df["MACDh_12_26_9"].iloc[-2]
    lignes.append(("MACD histogramme", f"{h:+,.1f}", ("positif" if h > 0 else "négatif") + (", en hausse" if h > h_prec else ", en baisse")))
    lignes.append(("Stochastique %K", f"{der['STOCHk_14_3_3']:.1f}", "> 80 haut de fourchette" if der["STOCHk_14_3_3"] > 80 else "< 20 bas de fourchette" if der["STOCHk_14_3_3"] < 20 else ""))
    lignes.append(("ADX 14", f"{der['ADX_14']:.1f}", "tendance marquée (> 25)" if der["ADX_14"] > 25 else "pas de tendance nette"))
    lignes.append(("CCI 20", f"{der['CCI_20']:.1f}", ""))
    lignes.append(("MFI 14", f"{der['MFI_14']:.1f}", ""))
    lignes.append(("Bollinger %B", f"{der['BBP_20_2.0_2.0']:.2f}", f"largeur {der['BBB_20_2.0_2.0']:.1f} %"))
    lignes.append(("ATR 14", f"{der['ATRr_14']:,.1f} FCFA", f"NATR {der['NATR_14']:.2f} %"))
    return lignes


def ligne_univers(code: str) -> dict | None:
    df = indicateurs(code)
    if len(df) < 40:  # technique.SEANCES_INDISPENSABLES : en dessous, l'application ne trace rien
        return None
    der = df.iloc[-1]
    return {
        "titre": code.split(".")[0],
        "seances": len(df),
        "derniere": df.index[-1].date(),
        "rsi": round(der["RSI_14"], 1),
        "macd_h": "+" if der["MACDh_12_26_9"] > 0 else "-",
        "cours_mm200": round(der["close"] / der["SMA_200"] - 1, 3) if pd.notna(der["SMA_200"]) else None,
        "adx": round(der["ADX_14"], 1),
        "natr_pct": round(der["NATR_14"], 2),
        "plates_20": round(der["plates_20"], 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("titre", nargs="?")
    parser.add_argument("--univers", action="store_true", help="tous les titres retenus par d.univers() sur un an")
    parser.add_argument("--seances", type=int, default=SEANCES_CALCUL)
    args = parser.parse_args()

    if args.univers:
        debut = (d.seances().max() - pd.DateOffset(years=1)).date()
        lignes = [ligne_univers(t) for t in d.univers(debut)]
        table = pd.DataFrame([l for l in lignes if l]).set_index("titre")
        with pd.option_context("display.width", 160, "display.max_rows", 100):
            print(table.sort_values("rsi", ascending=False).to_string())
        print(f"\n{len(table)} titres de d.univers({debut}) ; signal sur la clôture de J, exécution au plus tôt en J+1")
        return
    if not args.titre:
        parser.error("donner un titre, ou --univers")

    df = indicateurs(args.titre, args.seances)
    print(f"{args.titre} : {len(df)} séances d'échange, du {df.index[0].date()} au {df.index[-1].date()}, "
          f"clôture {df['close'].iloc[-1]:,.0f} FCFA")
    for nom, valeur, texte in lecture(df):
        print(f"  {nom:<18} {valeur:>14}   {texte}")
    part = df["plates_20"].iloc[-1]
    if part >= 0.5 or df["BBB_20_2.0_2.0"].iloc[-1] < 1e-9:
        print(f"\n⚠️ {part:.0%} de bougies plates sur les {FENETRE_FIGEE} dernières séances : ATR, Bollinger, "
              "stochastique et Williams %R y mesurent l'immobilité du cours autant que le marché.")
    print("\nLecture, pas signal : un signal pris sur la clôture de J s'exécute au plus tôt en J+1.")


if __name__ == "__main__":
    main()
