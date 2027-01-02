"""Fear & Greed BRVM : score de sentiment 0 (peur extrême) → 100 (avidité extrême).

Version révisée de l'étude (recherche/fear_greed, section 7) :

- cinq composantes orientées dans le même sens (hausse du marché = avidité) ; le momentum et la
  volatilité baissière sont calculés sur le BRVM Composite dividendes réinvestis ;
- chacune ramenée à son rang percentile sur une fenêtre glissante de 756 séances (environ 3 ans) ;
- trois piliers à poids égaux : tendance (momentum), participation (participation et force), flux et
  stress (demande et volatilité baissière), pour que la tendance ne compte plus trois fois ;
- score lissé par une moyenne des 10 dernières séances. Les composantes restent montrées non lissées.

Isolé de Streamlit pour être testé et réutilisé (page Overview).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

import operations_titres as OT

FENETRE_DEFAUT = 756          # séances de la fenêtre du rang (≈ 3 ans, version révisée)
LISSAGE_SCORE = 10            # séances de la moyenne qui lisse le score (version révisée)
TAUX_IRVM = 12.0              # IRVM du particulier (%) : dividende net quand seul le brut est publié
MIN_OBS_RANG = 250            # séances minimales avant de publier un rang
MM_MOMENTUM = 125             # CNN : S&P 500 vs sa moyenne 125 jours
MM_PARTICIPATION = 50
JOURS_52_SEMAINES = 250
LISSAGE_FORCE = 10
FENETRE_DEMANDE = 20
VOL_COURT, VOL_LONG = 20, 120

# (clé, nom, ce qui est mesuré, lecture)
COMPOSANTES = [
    ("momentum", "Momentum",
     f"Écart du BRVM Composite dividendes réinvestis à sa moyenne mobile {MM_MOMENTUM} séances.",
     "Indice nettement au-dessus de sa moyenne → avidité ; en dessous → peur."),
    ("participation", "Participation",
     f"Part des titres cotés au-dessus de leur moyenne mobile {MM_PARTICIPATION} séances.",
     "Hausse partagée par la plupart des titres → avidité ; hausse portée par quelques grosses "
     "capitalisations → signal de fragilité."),
    ("force", "Force",
     "Titres à leur plus haut sur 52 semaines moins titres à leur plus bas, rapportés au nombre de titres "
     f"(moyenne {LISSAGE_FORCE} séances).",
     "Beaucoup de nouveaux plus hauts → avidité ; beaucoup de nouveaux plus bas → peur."),
    ("demande", "Demande",
     f"Part de la valeur échangée (FCFA) qui va aux titres en hausse, sur {FENETRE_DEMANDE} séances.",
     "Les capitaux vont aux titres qui montent → avidité ; aux titres qui baissent → peur."),
    ("vol_baissiere", "Volatilité baissière",
     f"Volatilité des seules séances de baisse du BRVM Composite dividendes réinvestis, {VOL_COURT} séances "
     f"rapportées à {VOL_LONG} (échelle inversée).",
     "Baisses récentes plus violentes que d'habitude → peur ; calme dans les baisses → avidité."),
]
NOMS = {k: n for k, n, _, _ in COMPOSANTES}

# Piliers de la version révisée : (nom, composantes), poids égaux entre piliers et dans chaque pilier
PILIERS = {
    "tendance": ("Tendance", ["momentum"]),
    "participation": ("Participation", ["participation", "force"]),
    "flux_stress": ("Flux et stress", ["demande", "vol_baissiere"]),
}

# Échelle : (borne haute incluse, libellé, couleur, lecture)
ECHELLE = [
    (25, "Peur extrême", "#EF4444", "les investisseurs vendent de façon excessive"),
    (44, "Peur", "#F97316", "prudence dominante"),
    (55, "Neutre", "#F59E0B", "ni peur ni avidité marquées"),
    (75, "Cupidité", "#6EE7B7", "optimisme dominant"),
    (100, "Cupidité extrême", "#10B981", "excès d'optimisme"),
]
# Zones de couleur des jauges et graphiques (bornes continues entre deux entiers)
ZONES = [(0, 25.5, ECHELLE[0][2]), (25.5, 44.5, ECHELLE[1][2]), (44.5, 55.5, ECHELLE[2][2]),
         (55.5, 75.5, ECHELLE[3][2]), (75.5, 100, ECHELLE[4][2])]


def libelle(score: float) -> tuple[str, str]:
    """(libellé, couleur) du score, classé une fois arrondi à l'entier."""
    s = int(round(score))
    for haut, lbl, couleur, _ in ECHELLE:
        if s <= haut:
            return lbl, couleur
    return ECHELLE[-1][1], ECHELLE[-1][2]


# ---------------------------------------------------------------------------
# Données
# ---------------------------------------------------------------------------

def _lire(fichier: Path) -> pd.DataFrame:
    d = pd.read_csv(fichier, sep=";", decimal=",", encoding="utf-8-sig", parse_dates=["Date"])
    d = d.dropna(subset=["Date"]).set_index("Date").sort_index()
    return d[~d.index.duplicated(keep="last")]


def charger(data_dir: Path, indice: str = "BRVMC") -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """(cours, valeurs échangées en FCFA, indice), alignés sur les séances publiées de l'indice.

    Un titre non échangé n'a pas de ligne : son cours reste manquant ce jour-là
    (pas de cours inventé) et sa valeur échangée vaut 0.
    """
    data_dir = Path(data_dir)
    ind = _lire(data_dir / "indices" / f"{indice}_historique.csv")["Cloture"].astype(float)
    cours, valeurs = {}, {}
    for f in sorted((data_dir / "actions").glob("*_historique.csv")):
        d = OT.ajuster_cours(_lire(f), OT.ticker_du_fichier(f))
        if d.empty or "Cloture" not in d:
            continue
        t = f.name.replace("_historique.csv", "")
        cours[t] = d["Cloture"].astype(float)
        valeurs[t] = pd.to_numeric(d.get("Volume_FCFA"), errors="coerce") if "Volume_FCFA" in d else None
    seances = ind.index
    c = pd.DataFrame(cours).reindex(seances)
    v = pd.DataFrame({k: s for k, s in valeurs.items() if s is not None}).reindex(seances).fillna(0.0)
    return c, v, ind


def poids_capitalisation(data_dir: Path, colonnes) -> pd.DataFrame:
    """Poids de chaque titre dans la capitalisation, par date (colonnes au format des fichiers : SNTS_sn)."""
    csv = Path(data_dir) / "composition" / "ponderations.csv"   # suivi par Git ; le classeur reste un repli
    w = pd.read_csv(csv) if csv.exists() else pd.read_excel(Path(data_dir) / "Composition_flottante.xlsx", sheet_name="Ponderations_totales")
    w["Date"] = pd.to_datetime(w["Date"], errors="coerce")
    w = w.dropna(subset=["Date"]).set_index("Date").sort_index()
    codes = {c.split("_")[0]: c for c in colonnes}
    w = w.rename(columns=codes)
    return w[[c for c in w.columns if c in codes.values()]].fillna(0.0)


def dividendes_nets(dividendes: pd.DataFrame) -> pd.DataFrame:
    """Dividendes retenus, montant net d'IRVM au taux du particulier quand le brut est publié : le score ne
    dépend pas du profil fiscal du membre."""
    d = dividendes.copy()
    d["Date_Detachement"] = pd.to_datetime(d["Date_Detachement"], errors="coerce")
    brut = pd.to_numeric(d.get("Montant_Brut_FCFA"), errors="coerce")
    net = pd.to_numeric(d["Montant_Net_FCFA"], errors="coerce")
    d["Montant_Net_FCFA"] = net.where(brut.isna(), (brut * (1 - TAUX_IRVM / 100)).round(4))
    return d.dropna(subset=["Date_Detachement"])


def indice_dividendes_reinvestis(cours: pd.DataFrame, indice: pd.Series, poids: pd.DataFrame,
                                 dividendes: pd.DataFrame) -> pd.Series:
    """BRVM Composite dividendes réinvestis : chaque séance ajoute au rendement de l'indice le rendement en
    dividendes du marché (poids de la veille × dividende net détaché / cours de la veille)."""
    px = cours.ffill()
    s = px.index
    w = poids.reindex(s, method="ffill").reindex(columns=px.columns).fillna(0.0).shift(1)
    rd = pd.DataFrame(0.0, index=s, columns=px.columns)
    for t, g in dividendes.groupby("Ticker"):
        code = str(t).replace(".", "_")
        if code not in px.columns:
            continue
        for jour, montant in zip(g["Date_Detachement"], g["Montant_Net_FCFA"]):
            k = int(s.searchsorted(jour))
            veille = px[code].iloc[k - 1] if 0 < k < len(s) else np.nan
            if np.isfinite(veille) and veille > 0 and np.isfinite(montant):
                rd.iloc[k, rd.columns.get_loc(code)] += float(montant) / veille
    rend_div = (w.fillna(0.0) * rd).sum(axis=1)
    return indice.iloc[0] * ((1 + indice.pct_change().fillna(0.0)) * (1 + rend_div)).cumprod()


def charger_revise(data_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """(cours, valeurs, BRVM Composite, BRVM Composite dividendes réinvestis). Sans pondérations ou sans
    dividendes lisibles, le dernier vaut l'indice de cours (repli signalé par ``attrs["repli"]``)."""
    cours, valeurs, ind = charger(data_dir)
    try:
        import lecture_donnees as L
        rt = indice_dividendes_reinvestis(cours, ind, poids_capitalisation(data_dir, cours.columns),
                                          dividendes_nets(L.dividendes_retenus()))
    except Exception:  # noqa: BLE001 (données de pondération ou de dividendes illisibles)
        rt = ind.copy()
        rt.attrs["repli"] = True
    return cours, valeurs, ind, rt


# ---------------------------------------------------------------------------
# Calcul
# ---------------------------------------------------------------------------

def rang_glissant(s: pd.Series, fenetre: int = FENETRE_DEFAUT, min_obs: int = MIN_OBS_RANG) -> pd.Series:
    """Rang percentile (0-100) de chaque valeur parmi les `fenetre` dernières (elle comprise)."""
    return s.rolling(fenetre, min_periods=min_obs).apply(lambda x: (x <= x[-1]).mean() * 100, raw=True)


def valeurs_brutes(cours: pd.DataFrame, valeurs: pd.DataFrame, indice: pd.Series,
                   indice_tendance: pd.Series | None = None) -> pd.DataFrame:
    """Les cinq mesures avant classement, orientées (plus haut = plus avide). ``indice_tendance`` (BRVM
    Composite dividendes réinvestis dans la version révisée) remplace l'indice pour le momentum et la
    volatilité baissière."""
    if indice_tendance is not None:
        indice_t = indice_tendance.reindex(indice.index)
    else:
        indice_t = indice
    cf = cours.ffill()                        # dernier cours connu pour les moyennes et plus hauts/bas
    echange = cours.notna()
    rend = cf.pct_change(fill_method=None)
    # Titre suivi : coté (cours connu) sur les 60 dernières séances au moins
    actifs = cf.notna() & (cf.notna().rolling(60).sum() >= 60)
    n_actifs = actifs.sum(axis=1).replace(0, np.nan)

    out = pd.DataFrame(index=indice.index)
    out["momentum"] = indice_t / indice_t.rolling(MM_MOMENTUM).mean() - 1

    mm = cf.rolling(MM_PARTICIPATION, min_periods=int(MM_PARTICIPATION * 0.8)).mean()
    out["participation"] = ((cf > mm) & actifs).sum(axis=1) / n_actifs

    hauts = cf >= cf.rolling(JOURS_52_SEMAINES, min_periods=200).max()
    bas = cf <= cf.rolling(JOURS_52_SEMAINES, min_periods=200).min()
    net = ((hauts.astype(int) - bas.astype(int)) * actifs).sum(axis=1) / n_actifs
    out["force"] = net.rolling(LISSAGE_FORCE).mean()

    v = valeurs.reindex(columns=cours.columns).fillna(0.0)
    hausse = (v * ((rend > 0) & echange)).sum(axis=1).rolling(FENETRE_DEMANDE).sum()
    baisse = (v * ((rend < 0) & echange)).sum(axis=1).rolling(FENETRE_DEMANDE).sum()
    out["demande"] = hausse / (hausse + baisse).replace(0, np.nan)

    neg = indice_t.pct_change().clip(upper=0)
    semi_court = np.sqrt((neg ** 2).rolling(VOL_COURT).mean())
    semi_long = np.sqrt((neg ** 2).rolling(VOL_LONG).mean())
    out["vol_baissiere"] = -(semi_court / semi_long.replace(0, np.nan))   # inversée : calme = avide
    return out


def calculer(cours: pd.DataFrame, valeurs: pd.DataFrame, indice: pd.Series,
             fenetre: int = FENETRE_DEFAUT, indice_tendance: pd.Series | None = None) -> pd.DataFrame:
    """Rangs 0-100 des cinq composantes, séance par séance."""
    brut = valeurs_brutes(cours, valeurs, indice, indice_tendance)
    return pd.DataFrame({k: rang_glissant(brut[k], fenetre) for k in brut})


def score(rangs: pd.DataFrame, poids: dict[str, float] | None = None) -> pd.Series:
    """Moyenne pondérée des rangs disponibles (poids renormalisés si une composante manque)."""
    poids = {k: float(w) for k, w in (poids or {k: 1.0 for k in rangs}).items() if k in rangs and w > 0}
    if not poids:
        return pd.Series(np.nan, index=rangs.index)
    r = rangs[list(poids)]
    w = pd.Series(poids)
    masque = r.notna()
    return (r.fillna(0) * w).sum(axis=1) / (masque * w).sum(axis=1).replace(0, np.nan)


def piliers(rangs: pd.DataFrame) -> pd.DataFrame:
    """Rang moyen de chaque pilier (moyenne des composantes disponibles du pilier)."""
    return pd.DataFrame({k: rangs[[c for c in comp if c in rangs]].mean(axis=1)
                         for k, (_, comp) in PILIERS.items()})


def lisser(s: pd.Series, n: int = LISSAGE_SCORE) -> pd.Series:
    """Moyenne des ``n`` dernières séances, publiée seulement les séances où le score brut existe."""
    return s if n <= 1 else s.rolling(n, min_periods=1).mean().where(s.notna())


def score_revise(rangs: pd.DataFrame, poids_piliers: dict[str, float] | None = None,
                 lissage: int = LISSAGE_SCORE) -> pd.Series:
    """Score de la version révisée : moyenne (pondérée, égale par défaut) des trois piliers, lissée."""
    return lisser(score(piliers(rangs), poids_piliers), lissage)
