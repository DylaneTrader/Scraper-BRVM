"""Régime de marché BRVM : tendance de fond d'un indice en six états, et participation MM200.

Trois comparaisons, chacune filtrée contre les faux signaux (bande de ±1 % et
3 séances consécutives de confirmation, cf. Brock, Lakonishok et LeBaron) :
- direction : prix vs MM200 (tendance de fond) ;
- structure : MM50 vs MM200 (moyennes alignées ou non) ;
- court terme : prix vs MM50.

| Direction | MM50 vs MM200 | Prix vs MM50 | Régime               |
|-----------|---------------|--------------|----------------------|
| haussière | au-dessus     | au-dessus    | Strong Bull          |
| haussière | au-dessus     | en dessous   | Correction           |
| haussière | en dessous    | indifférent | Transition haussière |
| baissière | au-dessus     | indifférent | Transition baissière |
| baissière | en dessous    | au-dessus    | Rebond               |
| baissière | en dessous    | en dessous   | Strong Bear          |

La participation MM200 (part des titres au-dessus de leur propre MM200) dit si
le régime de l'indice est partagé par la majorité des titres.
Isolé de Streamlit (page Overview, page À propos).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

MM_MOYEN, MM_LONG = 50, 200
BANDE_DEFAUT = 0.01
CONFIRMATION_DEFAUT = 3
PART_BAS, PART_HAUT = 40, 60          # participation MM200 : faible ≤ 40 %, large ≥ 60 %
DEBUT_STATS = "2012-01-01"

# (nom, emoji, couleur, haussier ?, lecture)
REGIMES = [
    ("Strong Bull", "🟢", "#10B981", True,
     "Tendance haussière installée : prix au-dessus de la MM50, elle-même au-dessus de la MM200."),
    ("Correction", "🟡", "#F59E0B", True,
     "Repli dans une tendance haussière : le prix passe sous la MM50 mais reste au-dessus de la MM200."),
    ("Transition haussière", "🔵", "#3B82F6", True,
     "Le prix a repassé la MM200 mais les moyennes ne se sont pas encore croisées : retournement possible, "
     "pas encore confirmé."),
    ("Transition baissière", "🟣", "#8B5CF6", False,
     "Le prix est passé sous la MM200 mais les moyennes restent orientées à la hausse : dégradation possible, "
     "pas encore confirmée."),
    ("Rebond", "🟠", "#FB923C", False,
     "Remontée dans une tendance baissière : le prix repasse la MM50 mais reste sous la MM200."),
    ("Strong Bear", "🔴", "#EF4444", False,
     "Tendance baissière installée : prix sous la MM50, elle-même sous la MM200."),
]
ORDRE = [r[0] for r in REGIMES]
EMOJI = {r[0]: r[1] for r in REGIMES}
COULEUR = {r[0]: r[2] for r in REGIMES}
HAUSSIER = {r[0]: r[3] for r in REGIMES}
LECTURE = {r[0]: r[4] for r in REGIMES}

REFERENCES = [
    "Brock, W., Lakonishok, J. et LeBaron, B. (1992). « Simple Technical Trading Rules and the Stochastic "
    "Properties of Stock Returns ». Journal of Finance, 47(5), 1731–1764 (moyennes 50 et 200 jours, bande de 1 %).",
    "Siegel, J. (1994). Stocks for the Long Run. McGraw-Hill (règle de la moyenne 200 jours).",
    "Faber, M. (2007). « A Quantitative Approach to Tactical Asset Allocation ». Journal of Wealth Management, "
    "9(4), 69–79.",
    "Zakamulin, V. (2017). Market Timing with Moving Averages: The Anatomy and Performance of Trading Rules. "
    "Palgrave Macmillan.",
    "Moskowitz, T., Ooi, Y. H. et Pedersen, L. H. (2012). « Time Series Momentum ». Journal of Financial "
    "Economics, 104(2), 228–250.",
    "Weinstein, S. (1988). Secrets for Profiting in Bull and Bear Markets. McGraw-Hill (analyse par étapes).",
    "Minervini, M. (2013). Trade Like a Stock Market Wizard. McGraw-Hill (« trend template » : moyennes empilées).",
    "Zweig, M. (1986). Winning on Wall Street. Warner Books (participation des titres).",
    "Hamilton, J. (1989). « A New Approach to the Economic Analysis of Nonstationary Time Series and the "
    "Business Cycle ». Econometrica, 57(2), 357–384.",
    "Maheu, J. et McCurdy, T. (2000). « Identifying Bull and Bear Markets in Stock Returns ». Journal of "
    "Business & Economic Statistics, 18(1), 100–112.",
    "Pagan, A. et Sossounov, K. (2003). « A Simple Framework for Analysing Bull and Bear Markets ». Journal of "
    "Applied Econometrics, 18(1), 23–46.",
    "Lunde, A. et Timmermann, A. (2004). « Duration Dependence in Stock Prices: An Analysis of Bull and Bear "
    "Markets ». Journal of Business & Economic Statistics, 22(3), 253–273.",
]

FICHE = {
    "Description": (
        "Classe chaque séance d'un indice BRVM en six régimes de tendance, à partir de la position du prix et "
        "des moyennes mobiles 50 et 200 séances. Chaque changement doit être confirmé (écart de plus de 1 % "
        "pendant 3 séances). La participation MM200 indique si le régime est partagé par la majorité des titres."),
    "Avantage(s)": (
        "Règles simples et lisibles ; filtres qui évitent les changements au jour le jour (4 à 5 changements "
        "par an sur le BRVM Composite contre 37 avec l'ancienne version à 9 états) ; régimes extrêmes nettement "
        "différenciés sur 2012-2026 (hausse à 20 séances dans environ trois cas sur quatre après un Strong Bull, "
        "un peu plus d'un cas sur trois après un Strong Bear)."),
    "Hypothèse(s)": (
        "Les tendances de fond persistent (momentum de série temporelle) ; la MM200 sépare tendance haussière et "
        "baissière ; une tendance partagée par la plupart des titres est plus solide qu'une tendance portée par "
        "quelques grosses capitalisations."),
    "Limite(s)": (
        "Indicateur en retard par construction (moyennes mobiles et confirmation) : il signale un retournement "
        "après coup ; les transitions sont rares et sans direction nette ; statistiques établies sur le seul "
        "BRVM Composite, marché peu liquide ; le découpage en six états relève du jugement de praticien "
        "(Weinstein, Minervini) plus que d'une validation académique ; décrit la tendance, ne la prédit pas."),
    "Auteur(s)": "BRVM Analytics (Dylane)",
}

NOTE_METHODE = (
    "L'ancienne version classait l'ordre exact du prix, de la MM20, de la MM50 et de la MM200 en 9 états. Le "
    "croisement quasi quotidien du prix et de la MM20 la faisait changer d'avis 37 fois par an, et la moitié des "
    "régimes ne duraient qu'une ou deux séances. La MM20 est retirée et chaque comparaison est filtrée (bande "
    "et confirmation), comme dans les règles testées par Brock, Lakonishok et LeBaron.")


# ---------------------------------------------------------------------------
# Données
# ---------------------------------------------------------------------------

def charger_indices(data_dir: Path) -> dict[str, pd.Series]:
    """Clôtures des indices, sur leurs seules séances publiées."""
    out = {}
    for f in sorted((Path(data_dir) / "indices").glob("*_historique.csv")):
        d = pd.read_csv(f, sep=";", decimal=",", encoding="utf-8-sig", parse_dates=["Date"])
        s = d.dropna(subset=["Date"]).set_index("Date").sort_index()["Cloture"].astype(float)
        s = s[~s.index.duplicated(keep="last")].dropna()
        if len(s):
            # même convention que utils._ticker_from_filename : BRVM_CB -> BRVM-CB
            out[f.name.replace("_historique.csv", "").replace("_", "-")] = s
    return out


def _fr(x: float, signe: bool = False) -> str:
    return (f"{x:+.1f}" if signe else f"{x:.0f}").replace(".", ",")


# ---------------------------------------------------------------------------
# Régime
# ---------------------------------------------------------------------------

def au_dessus(x: pd.Series, y: pd.Series, bande: float = BANDE_DEFAUT,
              confirmation: int = CONFIRMATION_DEFAUT) -> pd.Series:
    """État « x au-dessus de y » (1/0) avec filtre : il ne bascule que si x dépasse y de plus de `bande`
    (dans un sens ou dans l'autre) pendant `confirmation` séances consécutives ; sinon l'état précédent est
    conservé. Manquant tant que y n'est pas calculable."""
    haut = (x > y * (1 + bande)).astype(int).rolling(confirmation).min() == 1
    bas = (x < y * (1 - bande)).astype(int).rolling(confirmation).min() == 1
    etat = pd.Series(np.nan, index=x.index)
    etat[haut] = 1.0
    etat[bas] = 0.0
    valide = x.notna() & y.notna()
    etat = etat.where(valide)
    # Point de départ : la position brute à la première séance calculable ; ensuite, seules les
    # bascules confirmées changent l'état.
    if valide.any():
        debut = valide.idxmax()
        if pd.isna(etat[debut]):
            etat[debut] = float(x[debut] > y[debut])
    return etat.ffill().where(valide)


def classer(indice: pd.Series, mm_moyen: int = MM_MOYEN, mm_long: int = MM_LONG,
            bande: float = BANDE_DEFAUT, confirmation: int = CONFIRMATION_DEFAUT) -> pd.DataFrame:
    """Colonnes : prix, mm_moyen, mm_long, regime (manquant avant `mm_long` séances)."""
    p = indice.dropna().sort_index().astype(float)
    mm, ml = p.rolling(mm_moyen).mean(), p.rolling(mm_long).mean()
    d = au_dessus(p, ml, bande, confirmation)       # direction
    s = au_dessus(mm, ml, bande, confirmation)      # structure
    c = au_dessus(p, mm, bande, confirmation)       # court terme
    r = pd.Series(np.nan, index=p.index, dtype=object)
    r[(d == 1) & (s == 1) & (c == 1)] = "Strong Bull"
    r[(d == 1) & (s == 1) & (c == 0)] = "Correction"
    r[(d == 1) & (s == 0)] = "Transition haussière"
    r[(d == 0) & (s == 1)] = "Transition baissière"
    r[(d == 0) & (s == 0) & (c == 1)] = "Rebond"
    r[(d == 0) & (s == 0) & (c == 0)] = "Strong Bear"
    return pd.DataFrame({"prix": p, "mm_moyen": mm, "mm_long": ml, "regime": r})


def depuis(regimes: pd.Series) -> tuple[pd.Timestamp | None, int]:
    """(date d'entrée dans le régime actuel, nombre de séances depuis)."""
    r = regimes.dropna()
    if r.empty:
        return None, 0
    seg = (r != r.shift()).cumsum()
    courant = r[seg == seg.iloc[-1]]
    return courant.index[0], len(courant)


def suivi(regimes: pd.Series, indice: pd.Series, debut: str = DEBUT_STATS) -> pd.DataFrame:
    """Ce qui a suivi chaque régime : part du temps, durée médiane, rendements à 20 et 60 séances."""
    r = regimes.loc[debut:].dropna()
    ip = indice.dropna()
    f20 = (ip.shift(-20) / ip - 1).reindex(r.index) * 100
    f60 = (ip.shift(-60) / ip - 1).reindex(r.index) * 100
    seg = (r != r.shift()).cumsum()
    tailles = r.groupby(seg).agg(["first", "size"])
    t = pd.DataFrame({
        "% du temps": r.value_counts(normalize=True) * 100,
        "Durée médiane (séances)": tailles.groupby("first")["size"].median(),
        "Rendement moyen à 20 séances (%)": f20.groupby(r).mean(),
        "% de hausses à 20 séances": (f20.dropna() > 0).groupby(r.reindex(f20.dropna().index)).mean() * 100,
        "Rendement moyen à 60 séances (%)": f60.groupby(r).mean(),
    }).reindex([o for o in ORDRE if o in set(r)])
    t.attrs["changements_par_an"] = float((r != r.shift()).sum() / max(len(r) / 252, 1e-9))
    t.attrs["periode"] = (r.index[0], r.index[-1]) if len(r) else (None, None)
    return t


# ---------------------------------------------------------------------------
# Participation MM200
# ---------------------------------------------------------------------------

def participation(cours: pd.DataFrame, n: int = MM_LONG) -> pd.Series:
    """% des titres cotés depuis au moins `n` séances dont le dernier cours dépasse leur MM `n`."""
    cf = cours.ffill()
    cote = cf.notna().rolling(n).sum() >= n
    mm = cf.rolling(n, min_periods=int(n * 0.9)).mean()
    return ((cf > mm) & cote).sum(axis=1) / cote.sum(axis=1).replace(0, np.nan) * 100


def zone_participation(pct: float) -> str:
    if pd.isna(pct):
        return "n.d."
    if pct >= PART_HAUT:
        return "Large"
    if pct <= PART_BAS:
        return "Faible"
    return "Mitigée"


def lecture_participation(regime: str, pct: float) -> str:
    """Le régime de l'indice est-il partagé par les titres ?"""
    z = zone_participation(pct)
    if z == "n.d." or regime not in HAUSSIER:
        return ""
    if z == "Mitigée":
        return "participation mitigée : une partie seulement des titres suit la tendance de l'indice"
    if HAUSSIER[regime]:
        return ("tendance **partagée** par la majorité des titres" if z == "Large" else
                "tendance **étroite** : la plupart des titres sont sous leur MM200, l'indice est porté par "
                "quelques grosses capitalisations")
    return ("baisse **généralisée** à la majorité des titres" if z == "Faible" else
            "baisse **étroite** : la plupart des titres restent au-dessus de leur MM200")


# ---------------------------------------------------------------------------
# Lecture combinée : régime (tendance de fond) × zone du Fear & Greed (humeur)
# ---------------------------------------------------------------------------
# Les 30 combinaisons des six régimes et des cinq zones du Fear & Greed. Elles suivent le résultat de l'étude
# Fear & Greed BRVM (recherche/fear_greed, H2) : sur la BRVM, le sentiment accompagne la poursuite des
# tendances et non leur retournement ; la peur n'y annonce pas un rebond, la cupidité pas une chute. Une humeur
# alignée sur la tendance la conforte ; une humeur contraire est un désaccord à surveiller, pas un signal de
# retournement.
ZONES_FG = ["Peur extrême", "Peur", "Neutre", "Cupidité", "Cupidité extrême"]

LECTURES_COMBINEES: dict[tuple[str, str], tuple[str, str]] = {
    # -- Strong Bull : tendance haussière installée -------------------------------------------------------
    ("Strong Bull", "Peur extrême"): (
        "Tendance haussière installée, humeur en panique",
        "Désaccord marqué : les cours restent au-dessus de leurs deux moyennes alors que l'humeur est au plus bas. "
        "Sur la BRVM, la peur n'a pas annoncé de rebond : si elle persiste, le passage du prix sous la MM50 "
        "(Correction) est le premier signe à surveiller."),
    ("Strong Bull", "Peur"): (
        "Tendance haussière installée, humeur prudente",
        "La tendance de fond reste intacte mais l'humeur se replie. Tant que le prix tient au-dessus de la MM50, "
        "le repli de l'humeur ne remet pas la tendance en cause."),
    ("Strong Bull", "Neutre"): (
        "Tendance haussière installée, humeur neutre",
        "La hausse se poursuit sans emballement de l'humeur : la tendance avance sans le soutien d'un optimisme "
        "marqué."),
    ("Strong Bull", "Cupidité"): (
        "Tendance haussière confirmée par l'humeur",
        "Tendance et humeur sont alignées. Sur la BRVM, cet alignement a plutôt accompagné la poursuite de la "
        "hausse."),
    ("Strong Bull", "Cupidité extrême"): (
        "Tendance haussière et optimisme extrême",
        "Alignement complet de la tendance et de l'humeur. Sur la BRVM, la cupidité extrême a été suivie en "
        "moyenne de hausses, pas de chutes ; un optimisme aussi élevé rend toutefois le marché sensible à une "
        "mauvaise nouvelle."),
    # -- Correction : repli dans une tendance haussière -------------------------------------------------------
    ("Correction", "Peur extrême"): (
        "Correction vécue dans la panique",
        "Le prix est passé sous la MM50 et l'humeur est au plus bas, alors que la tendance de fond reste haussière. "
        "Sur la BRVM, la peur extrême a plutôt accompagné la poursuite des baisses : la MM200 est le seuil "
        "décisif."),
    ("Correction", "Peur"): (
        "Correction accompagnée de prudence",
        "Le repli des cours se reflète dans l'humeur. La tendance de fond n'est pas remise en cause tant que le "
        "prix reste au-dessus de la MM200."),
    ("Correction", "Neutre"): (
        "Correction sans inquiétude",
        "Le prix recule sous la MM50 sans que l'humeur se dégrade : le marché digère ses gains."),
    ("Correction", "Cupidité"): (
        "Correction, humeur encore optimiste",
        "Les cours se replient mais l'humeur reste haute : le repli est vu comme passager. Le score étant lissé "
        "sur quelques séances, il peut aussi réagir avec retard ; un retour du prix au-dessus de la MM50 "
        "trancherait en faveur de la tendance."),
    ("Correction", "Cupidité extrême"): (
        "Correction, humeur encore euphorique",
        "Désaccord entre des cours qui fléchissent et une humeur au plus haut. L'humeur reste alignée sur la "
        "tendance de fond haussière ; si le repli se prolonge, elle devrait suivre les cours à la baisse."),
    # -- Transition haussière : retournement à la hausse non confirmé -----------------------------------------
    ("Transition haussière", "Peur extrême"): (
        "Retournement haussier sans conviction",
        "Le prix a repassé la MM200 mais l'humeur reste au plus bas : la reprise n'est portée par aucune confiance "
        "et reste fragile tant que la MM50 n'a pas croisé la MM200."),
    ("Transition haussière", "Peur"): (
        "Retournement haussier accueilli avec méfiance",
        "Le prix a repassé la MM200, l'humeur reste prudente. La confirmation viendrait du croisement de la MM50 "
        "au-dessus de la MM200, et d'un retour de l'humeur en zone neutre."),
    ("Transition haussière", "Neutre"): (
        "Retournement haussier en attente de confirmation",
        "Le prix a repassé la MM200, l'humeur ne s'est pas encore prononcée. Le croisement de la MM50 au-dessus "
        "de la MM200 confirmerait la reprise."),
    ("Transition haussière", "Cupidité"): (
        "Retournement haussier soutenu par l'humeur",
        "Le prix a repassé la MM200 et l'humeur est optimiste : les deux vont dans le sens d'une reprise, qui "
        "attend encore la confirmation des moyennes."),
    ("Transition haussière", "Cupidité extrême"): (
        "Retournement haussier porté par un optimisme extrême",
        "L'humeur est déjà au plus haut alors que les moyennes ne se sont pas encore croisées. Sur la BRVM, une "
        "humeur aussi élevée a plutôt accompagné la poursuite de la hausse ; la confirmation technique reste à "
        "venir."),
    # -- Transition baissière : dégradation non confirmée -----------------------------------------------------
    ("Transition baissière", "Peur extrême"): (
        "Dégradation accompagnée de panique",
        "Le prix est passé sous la MM200 et l'humeur est au plus bas. Sur la BRVM, la peur extrême n'a pas "
        "annoncé de rebond : si la MM50 croise la MM200 à la baisse, la tendance baissière sera installée."),
    ("Transition baissière", "Peur"): (
        "Dégradation confirmée par l'humeur",
        "Le prix est passé sous la MM200 et la prudence s'installe : tendance et humeur se dégradent ensemble."),
    ("Transition baissière", "Neutre"): (
        "Dégradation, humeur neutre",
        "Le prix est passé sous la MM200 sans que l'humeur réagisse : la dégradation n'est encore confirmée ni par "
        "les moyennes ni par le sentiment."),
    ("Transition baissière", "Cupidité"): (
        "Dégradation ignorée par l'humeur",
        "L'humeur reste optimiste alors que le prix est passé sous la MM200. Un retour rapide du prix au-dessus "
        "de la MM200 donnerait raison à l'humeur ; sinon, elle devrait suivre les cours."),
    ("Transition baissière", "Cupidité extrême"): (
        "Optimisme extrême face à une tendance qui se dégrade",
        "Désaccord marqué : l'humeur est au plus haut alors que le prix a cassé la MM200. Le score lissé réagit "
        "avec quelques séances de retard ; la position du prix face à la MM200 dans les séances suivantes "
        "tranchera."),
    # -- Rebond : remontée dans une tendance baissière --------------------------------------------------------
    ("Rebond", "Peur extrême"): (
        "Rebond sans regain de confiance",
        "Les cours remontent au-dessus de la MM50 mais l'humeur reste au plus bas : la remontée n'est pas suivie "
        "et la tendance de fond reste baissière."),
    ("Rebond", "Peur"): (
        "Rebond accueilli avec prudence",
        "La remontée des cours n'a pas encore rassuré. Tant que le prix reste sous la MM200, la tendance de fond "
        "reste baissière."),
    ("Rebond", "Neutre"): (
        "Rebond, humeur neutre",
        "La remontée a apaisé l'humeur sans la rendre optimiste ; la MM200 reste l'obstacle à franchir."),
    ("Rebond", "Cupidité"): (
        "Rebond soutenu par l'humeur",
        "Le rebond redonne confiance. Il ne deviendra une reprise que si le prix repasse la MM200 (Transition "
        "haussière)."),
    ("Rebond", "Cupidité extrême"): (
        "Rebond porté par un optimisme extrême",
        "L'humeur est au plus haut alors que la tendance de fond reste baissière. Sur la BRVM, une humeur forte a "
        "plutôt accompagné la poursuite du mouvement en cours, ici la remontée ; le franchissement de la MM200 "
        "reste le test décisif."),
    # -- Strong Bear : tendance baissière installée -----------------------------------------------------------
    ("Strong Bear", "Peur extrême"): (
        "Tendance baissière installée et panique",
        "Tendance et humeur sont alignées à la baisse. Sur la BRVM, la peur extrême a été suivie en moyenne de "
        "nouvelles baisses plutôt que d'un rebond : aucun signe de retournement à ce stade."),
    ("Strong Bear", "Peur"): (
        "Tendance baissière confirmée par l'humeur",
        "La baisse est installée et la prudence domine : tendance et humeur vont dans le même sens."),
    ("Strong Bear", "Neutre"): (
        "Tendance baissière, humeur neutre",
        "La baisse se poursuit sans panique : lassitude plutôt que peur. Un retour du prix au-dessus de la MM50 "
        "serait le premier signe d'amélioration."),
    ("Strong Bear", "Cupidité"): (
        "Optimisme à contre-tendance",
        "L'humeur remonte alors que la baisse reste installée : regain de confiance précoce, que les cours n'ont "
        "pas encore suivi. Le passage du prix au-dessus de la MM50 (Rebond) le confirmerait."),
    ("Strong Bear", "Cupidité extrême"): (
        "Optimisme extrême dans une tendance baissière",
        "Configuration rare : désaccord complet entre une humeur au plus haut et une tendance baissière installée. "
        "Le score lissé peut refléter une remontée récente et brutale des cours ; la tendance ne change qu'avec "
        "les moyennes."),
}


def lecture_combinee(regime: str, pct: float, fg_score: float, fg_libelle: str,
                     stats: pd.DataFrame | None = None) -> str:
    """Synthèse : tendance de fond (régime) × humeur (zone du Fear & Greed), participation et historique."""
    cle = (regime, fg_libelle)
    if cle not in LECTURES_COMBINEES:
        return ""
    titre, texte = LECTURES_COMBINEES[cle]
    s = int(round(fg_score))
    morceaux = [f"**{titre}** (régime {regime}, Fear & Greed {s}/100, {fg_libelle.lower()}). {texte}"]
    lp = lecture_participation(regime, pct)
    if lp:
        morceaux.append(f"Participation MM200 : {_fr(pct)} %, {lp}.")
    if stats is not None and regime in stats.index:
        x = stats.loc[regime]
        debut, fin = stats.attrs.get("periode", (None, None))
        per = f" ({debut:%Y}-{fin:%Y})" if debut is not None else ""
        morceaux.append(
            f"Historiquement{per}, après un régime « {regime} », le BRVM Composite a fait en moyenne "
            f"{_fr(x['Rendement moyen à 60 séances (%)'], True)} % à 60 séances et a monté à 20 séances dans "
            f"{_fr(x['% de hausses à 20 séances'])} % des cas. Ce n'est pas une prévision.")
    return " ".join(morceaux)
