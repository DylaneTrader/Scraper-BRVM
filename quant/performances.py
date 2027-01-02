"""
quant/performances.py : mesures de la page Performances
=======================================================

Rendements, risque, plus hauts et contributions des actions, des secteurs et
des indices de la BRVM. Fonctions sans Streamlit, mises en cache par version
des données (cours, indices, dividendes, pondérations).

Conventions
-----------
- Calendrier : les séances de la BRVM (dates de l'indice BRVM Composite). Un
  titre qui ne s'échange pas une séance garde son dernier cours connu ; avant
  sa première cotation, il n'a pas de cours.
- Période : du dernier cours connu à la clôture qui précède son début (31
  décembre pour l'année en cours, vendredi pour la semaine en cours, même date
  un mois, un an… plus tôt pour une période glissante) au dernier cours connu à
  sa fin. Au-delà d'un an, le rendement s'exprime aussi en rythme annuel.
- Dividendes réinvestis : chaque dividende net dont la date de détachement est
  connue est réinvesti dans le titre au cours de la veille du détachement (les
  cours antérieurs sont multipliés par 1 - dividende / cours de la veille),
  comme dans le moteur des stratégies et les outils quantitatifs du projet.
  Seuls comptent les dividendes retenus par ``lecture_donnees.dividendes_controles``,
  la règle commune à l'application : un dividende de plus de 15 % du cours de
  la veille n'est compté que si le cours a baissé d'au moins 60 % de ce montant
  le jour du détachement. Sinon son montant n'est pas dans l'unité des cours
  (cours ajustés d'une division du nominal, montant d'avant la division :
  8 150 FCFA pour un cours de 8 825 FCFA par exemple) et il est écarté.
- Marché : chaque séance, les titres pondérés par leur capitalisation de la
  veille (``data/Composition_flottante.xlsx``) ; un titre introduit en bourse
  y entre dès sa cotation. Il suit le BRVM Composite à moins d'un point près
  sur un an. La contribution d'un titre additionne, séance après séance, son
  poids de la veille x son rendement du jour, rapporté au niveau atteint par le
  marché : les contributions s'additionnent exactement en la variation du
  marché. Un secteur se calcule comme le marché, sur ses seuls titres. Les
  pondérations ne sont vérifiées contre la capitalisation publiée (CAPIBRVM)
  qu'à partir de 2020 : marché, secteurs et contributions ne remontent pas
  plus loin.
- Volatilité : rendements hebdomadaires (de vendredi à vendredi) x racine de
  52, plus fiables que les rendements quotidiens sur un marché où beaucoup de
  titres ne s'échangent pas chaque jour. Le rendement d'une fenêtre d'un an ou
  plus est exprimé en rythme annuel : (1 + rendement total) ^ (1 / années) - 1.
- Risque (``mesures_risque``) : sur les mêmes rendements hebdomadaires,
  volatilité baissière (écart des semaines sous le taux sans risque), VaR et
  CVaR à 95 % d'une semaine ; sur les cours de chaque séance, perte maximale,
  perte en cours, indice d'ulcère et plus longue période sous un ancien plus
  haut ; ratios de Sharpe, de Sortino et de Calmar, bêta face au marché. Le
  taux sans risque est un paramètre de l'application (3 % par défaut,
  ``parametres_app``), passé par la page.
- Liquidité : part des séances sans échange ou dans un cours figé (plus de 3
  clôtures égales par défaut, règle de ``quant/data_loader``). Au-delà de 40 %
  (paramètre de l'application), le titre est peu liquide : sa performance peut
  tenir à quelques échanges.
- Variations anormales : plus de 40 % d'une séance d'échange à la suivante sans
  dividende pour l'expliquer (erreur de saisie, opération sur titres). Les
  rendements qui en traversent une sont signalés ou écartés.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

import numpy as np
import pandas as pd

import fiscalite as F
import lecture_donnees as L
from quant.data_loader import DEFAULT_FLAT_STREAK, MAX_ILLIQUID_RATIO, _flat_streak_mask

TAUX_SANS_RISQUE = 0.03          # défaut ; la page passe celui des paramètres de l'application
SEUIL_ILLIQUIDE = MAX_ILLIQUID_RATIO   # défaut ; idem
SEMAINES_PAR_AN = 52
SEUIL_ANOMALIE = 0.40
RETOUR_ALLER_RETOUR = 0.10
POIDS_XLSX = L.DATA / "Composition_flottante.xlsx"          # ancien classeur, lu en repli
POIDS_CSV = L.DATA / "composition" / "ponderations.csv"     # pondérations suivies par Git
VERIF_CSV = L.DATA / "composition" / "verification.csv"     # total calculé contre capitalisation publiée

# code : (libellé, en-tête court, famille)
PERIODES = {
    "SEM": ("Semaine en cours", "Semaine", "calendaire"),
    "MOIS": ("Mois en cours", "Mois", "calendaire"),
    "TRIM": ("Trimestre en cours", "Trimestre", "calendaire"),
    "AN": ("Depuis le 1er janvier", "Année", "calendaire"),
    "1S": ("1 semaine", "1 sem.", "glissante"),
    "1M": ("1 mois", "1 mois", "glissante"),
    "3M": ("3 mois", "3 mois", "glissante"),
    "6M": ("6 mois", "6 mois", "glissante"),
    "1A": ("1 an", "1 an", "glissante"),
    "3A": ("3 ans", "3 ans", "glissante"),
    "5A": ("5 ans", "5 ans", "glissante"),
    "10A": ("10 ans", "10 ans", "glissante"),
}
_DECALAGES = {
    "1S": pd.DateOffset(weeks=1), "1M": pd.DateOffset(months=1), "3M": pd.DateOffset(months=3),
    "6M": pd.DateOffset(months=6), "1A": pd.DateOffset(years=1), "3A": pd.DateOffset(years=3),
    "5A": pd.DateOffset(years=5), "10A": pd.DateOffset(years=10),
}

SECTEURS = {
    "BRVM - TELECOMMUNICATIONS": "Télécommunications",
    "BRVM - SERVICES FINANCIERS": "Services financiers",
    "BRVM - CONSOMMATION DE BASE": "Consommation de base",
    "BRVM - CONSOMMATION DISCRETIONNAIRE": "Consommation discrétionnaire",
    "BRVM - INDUSTRIELS": "Industriels",
    "BRVM - ENERGIE": "Énergie",
    "BRVM - SERVICES PUBLICS": "Services publics",
}

# Indice sectoriel publié par la BRVM pour chaque secteur (aucun pour les services publics)
INDICE_DU_SECTEUR = {
    "Télécommunications": "BRVM_TEL",
    "Services financiers": "BRVM_SF",
    "Consommation de base": "BRVM_CB",
    "Consommation discrétionnaire": "BRVM_CD",
    "Industriels": "BRVM_IN",
    "Énergie": "BRVM_EN",
    "Services publics": None,
}

# Familles d'indices publiés, dans l'ordre d'affichage
FAMILLES_INDICES = {
    "Marché": ["BRVMC", "BRVM30", "BRVMPR", "BRVMPA"],
    "Secteurs": ["BRVM_TEL", "BRVM_SF", "BRVM_CB", "BRVM_CD", "BRVM_IN", "BRVM_EN"],
    "SikaFinance": ["SIKAIDX", "SIKATR"],
}

# Indices de performance (CAPIBRVM, une capitalisation, n'en est pas un)
INDICES = {
    "BRVMC": "BRVM Composite",
    "BRVM30": "BRVM 30",
    "BRVMPR": "BRVM Prestige",
    "BRVMPA": "BRVM Principal",
    "BRVM_TEL": "BRVM Télécommunications",
    "BRVM_SF": "BRVM Services financiers",
    "BRVM_CB": "BRVM Consommation de base",
    "BRVM_CD": "BRVM Consommation discrétionnaire",
    "BRVM_IN": "BRVM Industriels",
    "BRVM_EN": "BRVM Énergie",
    "SIKAIDX": "SikaFinance Index",
    "SIKATR": "SikaFinance rendement total",
}


# ---------------------------------------------------------------------------
# Données
# ---------------------------------------------------------------------------

def _mtime(chemin) -> float:
    try:
        return chemin.stat().st_mtime
    except OSError:
        return 0.0


def cle_donnees() -> float:
    """Change quand les cours, les indices, les dividendes ou les pondérations changent."""
    return max(L._cle(L.ACTIONS), L._cle(L.INDICES), _mtime(L.DIVIDENDES_CSV), _mtime(POIDS_CSV), _mtime(POIDS_XLSX))


def seances() -> pd.DatetimeIndex:
    return L.seances()


def _sur_seances(df: pd.DataFrame, s: pd.DatetimeIndex) -> pd.DataFrame:
    """Dernier cours connu à chaque séance ; rien avant la première cotation."""
    return df.reindex(df.index.union(s)).ffill().reindex(s)


def secteur(ticker: str) -> str:
    brut = L.fiche(ticker).get("Secteur") or ""
    return SECTEURS.get(brut, brut.replace("BRVM - ", "").capitalize() or "Non classé")


def dividendes_sans_date(fin: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """Dividendes déjà versés dont la date de détachement manque : non comptés."""
    d = L.dividendes()
    fin = seances().max() if fin is None else pd.Timestamp(fin)
    return d[d["Date_Detachement"].isna() & d["Date_Paiement"].notna() & (d["Date_Paiement"] <= fin)]


@lru_cache(maxsize=8)
def _cours(avec_dividendes: bool, cle: float, fisc: tuple) -> pd.DataFrame:
    s = seances()
    px = _sur_seances(L.panneau("Cloture"), s)
    if avec_dividendes:
        for t, g in L.dividendes_retenus().groupby("Ticker"):
            if t not in px.columns:
                continue
            col = px[t].to_numpy(dtype=float)
            facteur = np.ones(len(s))
            for jour, montant in zip(g["Date_Detachement"], g["Montant_Net_FCFA"]):
                k = int(s.searchsorted(jour))          # première séance au détachement ou après
                if k == 0 or k >= len(s) or not np.isfinite(col[k - 1]) or col[k - 1] <= 0:
                    continue
                f = 1 - float(montant) / col[k - 1]
                if 0 < f < 1:
                    facteur[:k] *= f
            px[t] = col * facteur
    return px


def cours(avec_dividendes: bool = False) -> pd.DataFrame:
    """Clôtures des actions sur les séances, une colonne par titre ; dividendes réinvestis si
    demandé (le dernier cours reste le cours réel, les cours antérieurs sont ajustés)."""
    return _cours(bool(avec_dividendes), cle_donnees(), F.actif()).copy()   # net du profil fiscal


@lru_cache(maxsize=2)
def _indices(cle: float) -> pd.DataFrame:
    codes = [c for c in INDICES if c in L.codes_indices()]
    return _sur_seances(pd.DataFrame({c: L.indice(c)["Cloture"] for c in codes}), seances())


def indices() -> pd.DataFrame:
    """Clôtures des indices de performance sur les séances, telles que publiées."""
    return _indices(cle_donnees()).copy()


@lru_cache(maxsize=2)
def _poids(cle: float) -> pd.DataFrame:
    try:
        w = pd.read_csv(POIDS_CSV) if POIDS_CSV.exists() else pd.read_excel(POIDS_XLSX, sheet_name="Ponderations_totales")
    except Exception:  # noqa: BLE001 (fichier absent ou illisible : pas de marché reconstitué)
        return pd.DataFrame()
    w["Date"] = pd.to_datetime(w["Date"], errors="coerce")
    w = w.dropna(subset=["Date"]).set_index("Date").sort_index()
    codes = {t.split(".")[0]: t for t in L.tickers()}
    w = w.rename(columns=codes)
    return w[[c for c in w.columns if c in codes.values()]].fillna(0.0)


@lru_cache(maxsize=2)
def _debut_poids(cle: float) -> pd.Timestamp:
    try:
        v = (pd.read_csv(VERIF_CSV, usecols=["Date"]) if VERIF_CSV.exists()
             else pd.read_excel(POIDS_XLSX, sheet_name="Verification", usecols=["Date"]))
        return pd.to_datetime(v["Date"], errors="coerce").min()
    except Exception:  # noqa: BLE001
        return pd.Timestamp("2020-01-02")


def debut_poids() -> pd.Timestamp:
    """Première date où les pondérations sont vérifiées contre la capitalisation publiée."""
    return _debut_poids(cle_donnees())


def poids(date) -> pd.Series:
    """Poids de chaque titre dans la capitalisation du marché à la dernière date connue <= date."""
    w = _poids(cle_donnees())
    if w.empty:
        return pd.Series(dtype=float)
    avant = w.loc[:pd.Timestamp(date)]
    return avant.iloc[-1] if len(avant) else pd.Series(0.0, index=w.columns)


# ---------------------------------------------------------------------------
# Périodes et rendements
# ---------------------------------------------------------------------------

def _debut_calendaire(code: str, fin: pd.Timestamp) -> pd.Timestamp:
    fin = pd.Timestamp(fin).normalize()
    if code == "SEM":
        return fin - pd.Timedelta(days=fin.weekday())
    if code == "MOIS":
        return fin.replace(day=1)
    if code == "TRIM":
        return pd.Timestamp(fin.year, 3 * ((fin.month - 1) // 3) + 1, 1)
    if code == "AN":
        return pd.Timestamp(fin.year, 1, 1)
    raise KeyError(code)


def date_base(code: str, fin=None) -> Optional[pd.Timestamp]:
    """Séance dont la clôture sert de référence à la période ``code`` qui finit à ``fin``."""
    s = seances()
    fin = s.max() if fin is None else pd.Timestamp(fin)
    avant = s[s <= fin - _DECALAGES[code]] if code in _DECALAGES else s[s < _debut_calendaire(code, fin)]
    return avant.max() if len(avant) else None


def rendements(prix: pd.DataFrame, base, fin) -> pd.Series:
    """Rendement de chaque colonne entre deux séances (fraction) ; NaN sans cours à la base."""
    if base is None:
        return pd.Series(np.nan, index=prix.columns)
    a, b = prix.loc[pd.Timestamp(base)], prix.loc[pd.Timestamp(fin)]
    return (b / a - 1).where(a > 0)


def annualiser(r, base, fin):
    """Rendement en rythme annuel ; inchangé sous un an."""
    ans = (pd.Timestamp(fin) - pd.Timestamp(base)).days / 365.25
    return (1 + r) ** (1 / ans) - 1 if ans >= 1 else r


def tableau(prix: pd.DataFrame, codes, fin=None, annuel: bool = False) -> pd.DataFrame:
    """Rendements (fractions) de chaque colonne de ``prix`` sur chaque période ; ``annuel`` :
    en rythme annuel au-delà d'un an."""
    s = seances()
    fin = s.max() if fin is None else pd.Timestamp(fin)
    out = {}
    for c in codes:
        b = date_base(c, fin)
        r = rendements(prix, b, fin)
        out[c] = annualiser(r, b, fin) if (annuel and b is not None) else r
    return pd.DataFrame(out)


# ---------------------------------------------------------------------------
# Marché, secteurs et contributions
# ---------------------------------------------------------------------------

def _rendements_ponderes(prix: pd.DataFrame, base, fin, colonnes=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rendements des séances de ]base, fin] et poids de la veille, renormalisés chaque séance sur
    les titres cotés (``colonnes`` : sous-ensemble, un secteur par exemple)."""
    w = _poids(cle_donnees())
    sub = prix.loc[pd.Timestamp(base):pd.Timestamp(fin)]
    if colonnes is not None:
        sub = sub[[c for c in colonnes if c in sub.columns]]
    if w.empty or sub.empty:
        return pd.DataFrame(), pd.DataFrame()
    w = w.reindex(sub.index, method="ffill").reindex(columns=sub.columns).fillna(0.0).shift(1).iloc[1:]
    r = sub.pct_change(fill_method=None).iloc[1:]
    w = w.where(r.notna() & (w > 0), 0.0)
    den = w.sum(axis=1)
    return r.fillna(0.0), w.div(den.where(den > 0), axis=0).fillna(0.0)


def _valide(base) -> bool:
    return base is not None and pd.Timestamp(base) >= debut_poids()


def niveau(prix: pd.DataFrame, base, fin, colonnes=None) -> pd.Series:
    """Indice pondéré par les capitalisations de la veille (base 100 à ``base``) : le marché, ou
    un secteur si ``colonnes`` est donné. Vide avant que les pondérations soient vérifiées."""
    if not _valide(base):
        return pd.Series(dtype=float)
    r, w = _rendements_ponderes(prix, base, fin, colonnes)
    if r.empty:
        return pd.Series(dtype=float)
    jour = (w * r).sum(axis=1)
    serie = 100 * (1 + jour).cumprod()
    return pd.concat([pd.Series([100.0], index=[pd.Timestamp(base)]), serie])


def marche(prix: pd.DataFrame, base, fin) -> float:
    """Variation du marché (fraction) entre deux séances."""
    n = niveau(prix, base, fin)
    return float(n.iloc[-1] / 100 - 1) if len(n) else np.nan


def serie_marche(prix: pd.DataFrame) -> pd.Series:
    """Marché reconstitué depuis la première date où les pondérations sont vérifiées."""
    s = prix.index[prix.index >= debut_poids()]
    return niveau(prix, s[0], s[-1]) if len(s) else pd.Series(dtype=float)


def contributions(prix: pd.DataFrame, base, fin) -> pd.DataFrame:
    """Poids au début et à la fin, rendement et contribution de chaque titre (fractions). Chaque
    séance, un titre apporte son poids de la veille x son rendement du jour, rapporté au niveau
    atteint par le marché : les contributions s'additionnent exactement en la variation du
    marché, et un titre introduit en cours de période y entre dès sa cotation."""
    colonnes = ["poids", "poids_fin", "rendement", "contribution"]
    if not _valide(base):
        return pd.DataFrame(columns=colonnes)
    r, w = _rendements_ponderes(prix, base, fin)
    if r.empty:
        return pd.DataFrame(columns=colonnes)
    jour = (w * r).sum(axis=1)
    deja = (1 + jour).cumprod().shift(1).fillna(1.0)          # niveau du marché la veille / départ
    contrib = (w * r).mul(deja, axis=0).sum()
    df = pd.DataFrame({
        "poids": w.iloc[0],
        "poids_fin": poids(fin).reindex(w.columns).fillna(0.0),
        "rendement": rendements(prix, base, fin).reindex(w.columns),
        "contribution": contrib,
    })
    return df[(w > 0).any() | (df["poids_fin"] > 0)]


def par_secteur(prix: pd.DataFrame, base, fin) -> pd.DataFrame:
    """Par secteur : poids au début, rendement (indice pondéré), contribution, nombre de titres."""
    c = contributions(prix, base, fin)
    if c.empty:
        return pd.DataFrame(columns=["poids", "rendement", "contribution", "titres"])
    c["secteur"] = [secteur(t) for t in c.index]
    g = c.groupby("secteur").agg(poids=("poids", "sum"), contribution=("contribution", "sum"),
                                 titres=("poids", "size"))
    g["rendement"] = [float(niveau(prix, base, fin, list(c.index[c["secteur"] == sec])).iloc[-1] / 100 - 1)
                      for sec in g.index]
    return g[["poids", "rendement", "contribution", "titres"]]


def titres_par_secteur(colonnes) -> dict[str, list[str]]:
    """{secteur: [titres]} pour les secteurs de la classification BRVM."""
    out: dict[str, list[str]] = {}
    for t in colonnes:
        s = secteur(t)
        if s in INDICE_DU_SECTEUR:
            out.setdefault(s, []).append(t)
    return out


def indices_construits(prix: pd.DataFrame, debut=None) -> pd.DataFrame:
    """Marché BRVM et indices sectoriels reconstitués par l'application, base 100 à ``debut`` (par défaut
    la première séance où les pondérations sont vérifiées) : chaque séance, les titres pondérés par leur
    capitalisation de la veille, comme le marché (``niveau``). Une colonne par indice ; ``prix`` avec ou
    sans dividendes réinvestis."""
    depart = max(debut_poids(), pd.Timestamp(debut)) if debut is not None else debut_poids()
    s = prix.index[prix.index >= depart]
    if len(s) < 2:
        return pd.DataFrame()
    base, fin = s[0], s[-1]
    out = {"Marché BRVM": niveau(prix, base, fin)}
    for sec, titres in sorted(titres_par_secteur(prix.columns).items()):
        out[sec] = niveau(prix, base, fin, titres)
    return pd.DataFrame(out)


def composition(date, colonnes=None) -> pd.DataFrame:
    """Poids de chaque titre dans le marché et dans son secteur à la dernière date connue <= date."""
    w = poids(date)
    if colonnes is not None:
        w = w.reindex(colonnes).fillna(0.0)
    w = w[w > 0]
    df = pd.DataFrame({"poids_marche": w, "secteur": [secteur(t) for t in w.index]})
    df["poids_secteur"] = df["poids_marche"] / df.groupby("secteur")["poids_marche"].transform("sum")
    return df.sort_values(["secteur", "poids_marche"], ascending=[True, False])


# ---------------------------------------------------------------------------
# Risque, liquidité, plus hauts
# ---------------------------------------------------------------------------

def hebdomadaires(prix: pd.DataFrame, base, fin) -> pd.DataFrame:
    """Rendements hebdomadaires de chaque colonne entre deux séances : dernier cours connu de chaque
    semaine (vendredi, ou la dernière séance avant), rapporté à celui de la semaine précédente."""
    sub = prix.loc[pd.Timestamp(base):pd.Timestamp(fin)]
    return sub.resample("W-FRI").last().pct_change(fill_method=None).iloc[1:]


def risque(prix: pd.DataFrame, base, fin, taux: float = TAUX_SANS_RISQUE) -> pd.DataFrame:
    """Rendement annuel, volatilité (hebdomadaire x racine de 52), perte maximale et ratio de
    Sharpe (taux sans risque ``taux``, paramètre de l'application) de chaque colonne entre deux séances."""
    base, fin = pd.Timestamp(base), pd.Timestamp(fin)
    sub = prix.loc[base:fin]
    a, b = sub.iloc[0], sub.iloc[-1]
    total = (b / a - 1).where(a > 0)
    r_h = sub.resample("W-FRI").last().pct_change(fill_method=None)
    out = pd.DataFrame(index=prix.columns)
    out["rendement_annuel"] = annualiser(total, base, fin)
    out["volatilite"] = r_h.std(ddof=1) * np.sqrt(SEMAINES_PAR_AN)
    out["perte_max"] = (sub / sub.cummax() - 1).min()
    out["sharpe"] = (out["rendement_annuel"] - taux) / out["volatilite"].replace(0, np.nan)
    out.loc[~(a > 0)] = np.nan
    return out


def sous_l_eau(serie: pd.Series) -> pd.Series:
    """Recul depuis le plus haut atteint jusque-là (fraction, 0 au plus haut), séance par séance."""
    s = serie.dropna()
    return s / s.cummax() - 1


def _plus_longue_baisse(dd: pd.Series) -> float:
    """Plus longue période passée sous un ancien plus haut, en jours calendaires : du plus haut au retour
    à ce niveau (ou à la fin de la fenêtre s'il n'est pas rattrapé)."""
    s = dd.dropna()
    if s.empty:
        return np.nan
    sous = (s < -1e-9).to_numpy()
    if not sous.any():
        return 0.0
    dates, plus_long, i, n = s.index, 0, 0, len(s)
    while i < n:
        if not sous[i]:
            i += 1
            continue
        j = i
        while j < n and sous[j]:
            j += 1
        debut, fin = dates[max(i - 1, 0)], dates[min(j, n - 1)]
        plus_long = max(plus_long, (fin - debut).days)
        i = j
    return float(plus_long)


def mesures_risque(prix: pd.DataFrame, base, fin, taux: float = TAUX_SANS_RISQUE,
                   marche: Optional[pd.Series] = None) -> pd.DataFrame:
    """Rendement et risque de chaque colonne de ``prix`` entre deux séances.

    Rendements hebdomadaires (``hebdomadaires``) : volatilité et volatilité baissière (racine de 52),
    VaR et CVaR à 95 % d'une semaine, part des semaines en hausse, bêta et corrélation face à ``marche``.
    Cours de chaque séance : perte maximale, perte en cours, indice d'ulcère (racine de la moyenne des
    reculs au carré), plus longue période sous un ancien plus haut. Ratios : Sharpe et Sortino
    ((rendement annuel - taux) / volatilité, ou / volatilité baissière), Calmar (rendement annuel /
    perte maximale). La volatilité baissière ne compte que les semaines sous le taux sans risque
    (écart quadratique moyen, Sortino et Price, 1994)."""
    base, fin = pd.Timestamp(base), pd.Timestamp(fin)
    sub = prix.loc[base:fin]
    a, b = sub.iloc[0], sub.iloc[-1]
    ok = a > 0
    r = hebdomadaires(prix, base, fin)
    rf = (1 + taux) ** (1 / SEMAINES_PAR_AN) - 1
    dd = sub / sub.cummax() - 1
    out = pd.DataFrame(index=prix.columns)
    out["rendement_annuel"] = annualiser((b / a - 1).where(ok), base, fin)
    out["volatilite"] = r.std(ddof=1) * np.sqrt(SEMAINES_PAR_AN)
    ecart = (r - rf).clip(upper=0).where(r.notna())
    out["volatilite_baissiere"] = np.sqrt((ecart ** 2).mean()) * np.sqrt(SEMAINES_PAR_AN)
    out["perte_max"] = dd.min()
    out["perte_courante"] = dd.iloc[-1]
    out["ulcere"] = np.sqrt((dd ** 2).mean())
    out["jours_sous_plus_haut"] = [_plus_longue_baisse(dd[c]) for c in dd.columns]
    out["var95"] = r.quantile(0.05)
    out["cvar95"] = r.where(r.le(out["var95"], axis=1)).mean()
    excedent = out["rendement_annuel"] - taux
    out["sharpe"] = excedent / out["volatilite"].replace(0, np.nan)
    out["sortino"] = excedent / out["volatilite_baissiere"].replace(0, np.nan)
    out["calmar"] = out["rendement_annuel"] / (-out["perte_max"]).replace(0, np.nan)
    n = r.notna().sum()
    out["semaines_hausse"] = ((r > 0).sum() / n.replace(0, np.nan))
    out["semaines"] = n
    if marche is not None and len(marche.dropna()):
        rm = hebdomadaires(marche.to_frame("m"), base, fin)["m"]
        beta, corr = {}, {}
        for c in r.columns:
            d = pd.concat([r[c], rm], axis=1, keys=["x", "m"]).dropna()
            v = d["m"].var()
            beta[c] = d["x"].cov(d["m"]) / v if len(d) > 10 and v > 0 else np.nan
            corr[c] = d["x"].corr(d["m"]) if len(d) > 10 else np.nan
        out["beta"], out["correlation"] = pd.Series(beta), pd.Series(corr)
    out.loc[~ok] = np.nan
    return out


# Mesures qui composent le score de risque : (colonne, sens) ; sens -1 quand une valeur plus basse
# (une perte plus profonde) est plus risquée.
MESURES_SCORE = (("volatilite", 1), ("volatilite_baissiere", 1), ("perte_max", -1), ("cvar95", -1),
                 ("ulcere", 1))
NIVEAUX_RISQUE = ((100 / 3, "Faible"), (200 / 3, "Modéré"), (100.0, "Élevé"))


def centile(s: pd.Series) -> pd.Series:
    """Rang de chaque valeur dans la série, de 0 (la plus faible) à 100 (la plus forte)."""
    n = s.notna().sum()
    if n <= 1:
        return pd.Series(np.where(s.notna(), 50.0, np.nan), index=s.index)
    return (s.rank(method="average") - 1) / (n - 1) * 100


def score_risque(m: pd.DataFrame) -> pd.Series:
    """Score de risque de 0 (le moins risqué du groupe) à 100 (le plus risqué) : moyenne des rangs de
    la volatilité, de la volatilité baissière, de la perte maximale, de la CVaR et de l'indice
    d'ulcère. Un score relatif : il classe les titres comparés entre eux, sur la même fenêtre."""
    rangs = pd.DataFrame({c: centile(m[c] * sens) for c, sens in MESURES_SCORE})
    return rangs.mean(axis=1, skipna=True).where(rangs.notna().sum(axis=1) >= 3)


def niveau_risque(score: float) -> str:
    """« Faible », « Modéré » ou « Élevé » selon le tiers où tombe le score."""
    if score is None or not np.isfinite(score):
        return ""
    return next(lib for borne, lib in NIVEAUX_RISQUE if score <= borne + 1e-9)


def volatilite_glissante(serie: pd.Series, semaines: int = 26) -> pd.Series:
    """Volatilité annualisée des ``semaines`` dernières semaines, semaine après semaine."""
    r = serie.dropna().resample("W-FRI").last().pct_change(fill_method=None)
    return r.rolling(semaines, min_periods=int(semaines * 0.8)).std() * np.sqrt(SEMAINES_PAR_AN)


@lru_cache(maxsize=4)
def _illiquide(cle: float, fige: int = DEFAULT_FLAT_STREAK) -> pd.DataFrame:
    """1 les séances sans échange, à volume nul ou dans un cours figé (plus de ``fige`` clôtures
    égales) ; 0 sinon ; NaN avant la première cotation."""
    s = seances()
    cols = {}
    for t in L.tickers():
        a = L.action(t)
        if a.empty:
            continue
        actif = (a["Volume_Titres"].fillna(0) > 0) & ~_flat_streak_mask(a["Cloture"], int(fige))
        actif = actif[~actif.index.duplicated()].reindex(s, fill_value=False)
        col = np.where(actif.to_numpy(dtype=bool), 0.0, 1.0)
        col[s < a.index.min()] = np.nan
        cols[t] = col
    return pd.DataFrame(cols, index=s)


def liquidite(base, fin, fige: int = DEFAULT_FLAT_STREAK) -> pd.Series:
    """Part des séances illiquides de chaque titre dans ]base, fin] (depuis sa première cotation) ;
    ``fige`` : nombre de clôtures égales au-delà duquel le cours est figé (paramètre de l'application)."""
    m = _illiquide(cle_donnees(), int(fige))
    return m.loc[(m.index > pd.Timestamp(base)) & (m.index <= pd.Timestamp(fin))].mean()


def plus_hauts(prix: pd.DataFrame, fin=None, ans: int = 5) -> pd.DataFrame:
    """Dernier cours, fourchette des 52 dernières semaines, plus haut sur ``ans`` années et repli
    depuis ce plus haut."""
    s = seances()
    fin = s.max() if fin is None else pd.Timestamp(fin)
    p = prix.loc[:fin]
    dernier = p.iloc[-1]
    an = p.loc[fin - pd.DateOffset(weeks=52):]
    h52, b52 = an.max(), an.min()
    long = p.loc[fin - pd.DateOffset(years=ans):]
    haut = long.max()
    date_haut = long.apply(lambda c: c.idxmax() if c.notna().any() else pd.NaT)
    return pd.DataFrame({
        "dernier": dernier,
        "haut_52s": h52,
        "bas_52s": b52,
        "position_52s": ((dernier - b52) / (h52 - b52)).where(h52 > b52),
        "ecart_haut_52s": dernier / h52 - 1,
        "ecart_bas_52s": dernier / b52 - 1,
        "plus_haut": haut,
        "date_plus_haut": date_haut,
        "repli": dernier / haut - 1,
    })


# ---------------------------------------------------------------------------
# Variations anormales
# ---------------------------------------------------------------------------

@lru_cache(maxsize=4)
def _anomalies(cle: float, fisc: tuple) -> pd.DataFrame:
    dv = L.dividendes_retenus()
    lignes = []
    for t in L.tickers():
        cl = L.action(t)["Cloture"]
        var = cl.pct_change()
        for i in np.flatnonzero(var.abs().to_numpy() > SEUIL_ANOMALIE):
            jour = cl.index[i]
            avant, apres = float(cl.iloc[i - 1]), float(cl.iloc[i])
            d = dv[(dv["Ticker"] == t) & (dv["Date_Detachement"] == jour)]
            detache = len(d) and avant > apres and float(d["Montant_Net_FCFA"].iloc[0]) >= 0.5 * (avant - apres)
            lignes.append({"ticker": t, "date": jour, "variation": float(var.iloc[i]),
                           "type": "détachement" if detache else "anomalie"})
    return pd.DataFrame(lignes, columns=["ticker", "date", "variation", "type"])


def anomalies(debut=None, fin=None) -> pd.DataFrame:
    """Variations de plus de 40 % non expliquées par un dividende, dans ]debut, fin]."""
    a = _anomalies(cle_donnees(), F.actif())
    a = a[a["type"] == "anomalie"]
    if debut is not None:
        a = a[a["date"] > pd.Timestamp(debut)]
    if fin is not None:
        a = a[a["date"] <= pd.Timestamp(fin)]
    return a.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Années et mois
# ---------------------------------------------------------------------------

def rendements_annuels(prix: pd.DataFrame, depuis: int, fin=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rendement de chaque colonne par année civile (une colonne par année), et masque des années
    partielles (première année de cotation)."""
    s = seances()
    fin = s.max() if fin is None else pd.Timestamp(fin)
    res, partiel = {}, {}
    for annee in range(int(depuis), fin.year + 1):
        debut = pd.Timestamp(annee, 1, 1)
        dans = s[(s >= debut) & (s <= min(fin, pd.Timestamp(annee, 12, 31)))]
        if not len(dans):
            continue
        avant = s[s < debut]
        a0 = prix.loc[avant.max()] if len(avant) else pd.Series(np.nan, index=prix.columns)
        premier = prix.loc[dans].bfill().iloc[0]
        base = a0.where(a0 > 0, premier)
        res[annee] = (prix.loc[dans.max()] / base - 1).where(base > 0)
        partiel[annee] = ~(a0 > 0) & (premier > 0)
    return pd.DataFrame(res), pd.DataFrame(partiel)


def secteurs_annuels(prix: pd.DataFrame, depuis: int, fin=None) -> pd.DataFrame:
    """Rendement de chaque secteur et du marché par année civile (indices pondérés par les
    capitalisations de la veille), à partir de la première année où les pondérations sont
    vérifiées."""
    s = seances()
    fin = s.max() if fin is None else pd.Timestamp(fin)
    res, ensemble = {}, {}
    for annee in range(max(int(depuis), debut_poids().year + 1), fin.year + 1):
        avant = s[s < pd.Timestamp(annee, 1, 1)]
        dans = s[(s >= pd.Timestamp(annee, 1, 1)) & (s <= min(fin, pd.Timestamp(annee, 12, 31)))]
        if len(avant) and len(dans):
            res[annee] = par_secteur(prix, avant.max(), dans.max())["rendement"]
            ensemble[annee] = marche(prix, avant.max(), dans.max())
    df = pd.DataFrame(res)
    if ensemble:
        df.loc["Marché BRVM"] = pd.Series(ensemble)
    return df


def rendements_mensuels(serie: pd.Series) -> pd.DataFrame:
    """Années en lignes, mois (1 à 12) en colonnes : dernière clôture du mois / dernière clôture
    du mois précédent - 1."""
    m = serie.dropna().resample("ME").last()
    r = m.pct_change(fill_method=None).dropna()
    if r.empty:
        return pd.DataFrame(columns=range(1, 13))
    df = pd.DataFrame({"annee": r.index.year, "mois": r.index.month, "r": r.to_numpy()})
    return df.pivot(index="annee", columns="mois", values="r").reindex(columns=range(1, 13))


def saisonnalite(mensuels: pd.DataFrame) -> pd.DataFrame:
    """Par mois : rendement moyen, médian, part des années en hausse, nombre d'années."""
    return pd.DataFrame({
        "moyenne": mensuels.mean(),
        "mediane": mensuels.median(),
        "hausse": (mensuels > 0).sum() / mensuels.notna().sum().replace(0, np.nan),
        "annees": mensuels.notna().sum(),
    })
