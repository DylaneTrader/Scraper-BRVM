"""
quant/beta.py : bêta des actions face à un indice (page Performances & Risques)
===============================================================================

Le bêta mesure de combien un titre varie, en moyenne, quand l'indice de
référence varie de 1 % : la pente de la régression des rendements du titre sur
ceux de l'indice (moindres carrés ordinaires, sur leurs dates communes).

Conventions
-----------
- Cours : ``quant.performances.cours`` (séances de la BRVM, dernier cours connu
  les jours sans échange, cours seul pour se comparer aux indices de cours).
- Fréquence : hebdomadaire par défaut (de vendredi à vendredi). Sur la BRVM,
  un titre qui ne s'échange pas une séance garde son cours : son rendement
  quotidien vaut 0 ce jour-là, et le bêta quotidien est tiré vers 0
  (Scholes et Williams, 1977 ; Dimson, 1979). La semaine laisse le temps aux
  cours de s'ajuster ; la fréquence quotidienne reste proposée.
- Période : en dates du calendrier (« 1 an » = du même jour l'an dernier à la
  dernière séance), pas en nombre de lignes.
- Alpha de Jensen : rendement en excès du taux sans risque non expliqué par le
  bêta, annualisé ; taux sans risque = paramètre de l'application.
- R² : part des variations du titre expliquée par celles de l'indice ; le
  reste (1 - R²) est le risque propre à la société.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

FREQUENCES = {"S": "Hebdomadaire", "J": "Quotidienne"}
PAR_AN = {"S": 52, "J": 252}
MIN_OBS = {"S": 26, "J": 60}          # observations communes minimales pour publier un bêta
ZONES = ((0.5, "Très défensif"), (0.9, "Défensif"), (1.1, "Proche du marché"), (1.5, "Offensif"),
         (np.inf, "Très offensif"))


def rendements(prix, frequence: str = "S"):
    """Rendements simples d'une Series ou d'un DataFrame de cours : de vendredi à vendredi (dernier
    cours connu de la semaine) ou d'une séance à la suivante."""
    p = prix.resample("W-FRI").last() if frequence == "S" else prix
    return p.pct_change(fill_method=None).iloc[1:]


def lecture(beta: float) -> str:
    """Libellé du bêta : très défensif (< 0,5) … très offensif (> 1,5) ; « inverse » s'il est négatif."""
    if beta is None or not np.isfinite(beta):
        return ""
    if beta < 0:
        return "Inverse du marché"
    return next(lib for borne, lib in ZONES if beta < borne)


def estimer(r_titre: pd.Series, r_ref: pd.Series, frequence: str = "S", taux: float = 0.03) -> dict:
    """Régression du titre sur la référence, sur leurs dates communes.

    Rend : ``beta``, son ``erreur_type`` et son intervalle à 95 % (``ic_bas``, ``ic_haut``), ``r2``,
    ``correlation``, ``alpha`` (de Jensen, annualisé), volatilités annualisées du titre, de la
    référence et propre au titre (``vol_specifique``, écart-type des résidus), ``n`` observations,
    ``debut`` et ``fin``. Valeurs manquantes (NaN) sous ``MIN_OBS`` observations communes."""
    d = pd.concat([r_titre, r_ref], axis=1, keys=["y", "x"]).dropna()
    n = len(d)
    vide = {"beta": np.nan, "erreur_type": np.nan, "ic_bas": np.nan, "ic_haut": np.nan, "r2": np.nan,
            "correlation": np.nan, "alpha": np.nan, "vol_titre": np.nan, "vol_ref": np.nan,
            "vol_specifique": np.nan, "n": n, "debut": d.index.min() if n else pd.NaT,
            "fin": d.index.max() if n else pd.NaT}
    k = PAR_AN[frequence]
    if n < MIN_OBS[frequence] or not d["x"].var() > 0 or not d["y"].var() > 0:
        return vide
    rf = (1 + taux) ** (1 / k) - 1
    y, x = d["y"] - rf, d["x"] - rf                       # rendements en excès du taux sans risque
    beta = float(np.cov(x, y, ddof=1)[0, 1] / x.var(ddof=1))
    alpha = float(y.mean() - beta * x.mean())
    resid = y - alpha - beta * x
    sxx = float(((x - x.mean()) ** 2).sum())
    se = float(np.sqrt((resid ** 2).sum() / (n - 2) / sxx)) if sxx > 0 else np.nan
    corr = float(np.corrcoef(x, y)[0, 1])
    return {**vide, "beta": beta, "erreur_type": se, "ic_bas": beta - 1.96 * se, "ic_haut": beta + 1.96 * se,
            "r2": corr ** 2, "correlation": corr, "alpha": alpha * k,
            "vol_titre": float(d["y"].std(ddof=1) * np.sqrt(k)), "vol_ref": float(d["x"].std(ddof=1) * np.sqrt(k)),
            "vol_specifique": float(resid.std(ddof=1) * np.sqrt(k))}


def glissant(r_titre: pd.Series, r_ref: pd.Series, jours: int, frequence: str = "S") -> pd.Series:
    """Bêta sur les ``jours`` calendaires précédant chaque date (fenêtre glissante dans le temps) ;
    publié dès que la fenêtre compte 60 % des observations attendues."""
    d = pd.concat([r_titre, r_ref], axis=1, keys=["y", "x"]).dropna()
    if d.empty:
        return pd.Series(dtype=float)
    attendu = jours / 7 if frequence == "S" else jours * 252 / 365
    mini = max(int(0.6 * attendu), 8)
    fen = d.rolling(f"{int(jours)}D", min_periods=mini)
    cov = fen["y"].cov(d["x"])
    var = fen["x"].var()
    nb = d["x"].rolling(f"{int(jours)}D").count()
    b = (cov / var.replace(0, np.nan)).where(nb >= mini)
    debut = d.index[0] + pd.Timedelta(days=int(jours) - 1)        # fenêtre complète seulement
    return b.loc[b.index >= debut].dropna()


def tous(prix: pd.DataFrame, references: dict[str, pd.Series], debut, fin, frequence: str = "S",
         taux: float = 0.03) -> pd.DataFrame:
    """Bêta de chaque titre de ``prix`` face à sa référence (``references`` : {titre: série de la
    référence} ; une même série pour tous, ou l'indice du secteur de chacun). Une ligne par titre."""
    debut, fin = pd.Timestamp(debut), pd.Timestamp(fin)
    r = rendements(prix.loc[debut:fin], frequence)
    lignes, cache = {}, {}
    for t in prix.columns:
        ref = references.get(t)
        if ref is None or ref.dropna().empty:
            continue
        cle = id(ref)
        if cle not in cache:
            cache[cle] = rendements(ref.loc[debut:fin], frequence)
        lignes[t] = estimer(r[t], cache[cle], frequence, taux)
    return pd.DataFrame.from_dict(lignes, orient="index")


def periode(code: str, fin: pd.Timestamp, premiere: Optional[pd.Timestamp] = None) -> pd.Timestamp:
    """Début d'une période d'analyse en dates du calendrier : ``6M``, ``1A``, ``2A``, ``3A``, ``5A``,
    ``MAX`` (``premiere`` : première date disponible)."""
    fin = pd.Timestamp(fin)
    decalages = {"6M": pd.DateOffset(months=6), "1A": pd.DateOffset(years=1), "2A": pd.DateOffset(years=2),
                 "3A": pd.DateOffset(years=3), "5A": pd.DateOffset(years=5)}
    if code in decalages:
        return fin - decalages[code]
    return pd.Timestamp(premiere) if premiere is not None else pd.Timestamp("2000-01-01")
