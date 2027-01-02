"""Contrôle qualité du contenu des données de marché (data/actions et data/indices).

Lancé par le workflow controle-qualite.yml après chaque collecte, et à la main :

    python qualite/controle_qualite.py [--marche brvm|us] [--jours 60] [--strict] [--data DOSSIER]

Pour chaque fichier ``*_historique.csv`` (séparateur « ; », décimale « , ») :

  erreurs (données fausses, à corriger à la source)
    date_invalide      date illisible
    doublon            même date deux fois
    ordre              dates non croissantes
    week_end           séance un samedi ou un dimanche (sauf actif coté tous les jours)
    ferie              séance un jour sans bourse connu (veille/jours_feries.json)
    cloture            clôture absente, nulle ou négative
    ohlc               plus bas au-dessus de la clôture, ou plus haut en dessous (tolérance 0,5 %)
    volume             volume négatif
  avertissements (à vérifier)
    saut               variation de clôture d'une séance au-delà du seuil du marché,
                       sans opération sur titres connue à cette date (operations_titres.py)
    seance_manquante   séance de l'indice de référence absente du fichier, sur la période récente

Le détail ne porte que sur les ``--jours`` derniers jours (60 par défaut) : les défauts plus anciens
sont comptés dans le résumé sans être listés. Sorties : ``data/qualite/rapport.md`` (lisible),
``data/qualite/anomalies.csv`` (une ligne par défaut récent) et ``data/qualite/statut.json`` (ok ou ko). ``--strict`` rend un code 1 s'il y a une
erreur récente ; sans lui, le script ne fait jamais échouer un workflow.

La fraîcheur des données (dernière séance chargée) et l'état des workflows sont suivis par
veille/veille_pannes.py : ce script ne les refait pas.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
DATA = RACINE / "data"
SORTIE = DATA / "qualite"

# Seuils de variation d'une séance au-delà desquels une clôture est « à vérifier ».
# BRVM : la variation est bornée à 7,5 % par séance (seuil de réservation), plus en cas de levée ;
# indices : un indice large bouge rarement de plus de 5 %. États-Unis : pas de borne, 25 %.
SEUILS = {
    "brvm": {"actions": 0.16, "indices": 0.06},
    "us": {"actions": 0.25, "indices": 0.08},
}
SEUIL_CONTINU = 0.30   # actifs cotés tous les jours (cryptomonnaies), très volatils
INDICE_REFERENCE = {"brvm": "BRVMC", "us": "CAPIUS"}
TOLERANCE_OHLC = 0.005
ERREURS = ("date_invalide", "doublon", "ordre", "week_end", "ferie", "cloture", "ohlc", "volume")


@dataclass
class Defaut:
    fichier: str
    date: str
    controle: str
    detail: str

    @property
    def gravite(self) -> str:
        return "erreur" if self.controle in ERREURS else "avertissement"


def lire(chemin: Path) -> pd.DataFrame:
    df = pd.read_csv(chemin, sep=";", decimal=",", encoding="utf-8-sig", dtype={"Date": str})
    df.columns = [c.strip() for c in df.columns]
    return df


def jours_feries(marche: str) -> set[date]:
    f = RACINE / "veille" / "jours_feries.json"
    if not f.exists():
        return set()
    brut = json.loads(f.read_text(encoding="utf-8")).get(marche, [])
    return {date.fromisoformat(str(j)[:10]) for j in brut}


def operations_connues(ticker: str) -> list[pd.Timestamp]:
    """Dates annoncées des divisions et regroupements du titre (vide si le module est absent)."""
    try:
        sys.path.insert(0, str(RACINE))
        import operations_titres as OT  # noqa: PLC0415
        return [pd.Timestamp(op.date) for op in OT.operations(ticker)]
    except Exception:  # noqa: BLE001
        return []


def controler_fichier(chemin: Path, famille: str, marche: str, feries: set[date],
                      seances_ref: pd.DatetimeIndex | None, debut_recent: pd.Timestamp) -> tuple[list[Defaut], dict]:
    nom = f"{famille}/{chemin.name}"
    defauts: list[Defaut] = []
    comptes: dict[str, int] = {}

    def ajouter(jour, controle: str, detail: str) -> None:
        comptes[controle] = comptes.get(controle, 0) + 1
        try:
            recent = pd.Timestamp(jour) >= debut_recent
        except Exception:  # noqa: BLE001
            recent = True
        if recent:
            defauts.append(Defaut(nom, str(jour)[:10], controle, detail))

    try:
        df = lire(chemin)
    except Exception as exc:  # noqa: BLE001
        defauts.append(Defaut(nom, "", "date_invalide", f"fichier illisible : {exc}"))
        return defauts, {"date_invalide": 1}
    if "Date" not in df.columns or "Cloture" not in df.columns:
        defauts.append(Defaut(nom, "", "date_invalide", "colonnes Date ou Cloture absentes"))
        return defauts, {"date_invalide": 1}

    dates = pd.to_datetime(df["Date"], errors="coerce", format="%Y-%m-%d")
    for brut in df.loc[dates.isna(), "Date"]:
        ajouter(debut_recent, "date_invalide", f"date illisible : {brut!r}")
    df = df.assign(_d=dates).dropna(subset=["_d"])

    for jour in df.loc[df["_d"].duplicated(), "_d"]:
        ajouter(jour, "doublon", "date présente plusieurs fois")
    recul = df["_d"].diff() < pd.Timedelta(0)
    for jour in df.loc[recul, "_d"]:
        ajouter(jour, "ordre", "date antérieure à la ligne précédente")
    # Actif coté tous les jours (cryptomonnaies de référence) : ni week-end ni férié à contrôler.
    continu = len(df) > 0 and (df["_d"].dt.day_of_week >= 5).mean() > 0.2
    if not continu:
        for jour in df.loc[df["_d"].dt.day_of_week >= 5, "_d"]:
            ajouter(jour, "week_end", jour.strftime("%A"))
    if feries and not continu:
        for jour in df.loc[df["_d"].dt.date.isin(feries), "_d"]:
            ajouter(jour, "ferie", "jour sans bourse connu")

    num = {c: pd.to_numeric(df[c], errors="coerce") for c in ("Ouverture", "Plus_Haut", "Plus_Bas", "Cloture") if c in df}
    cl = num["Cloture"]
    for jour, v in zip(df.loc[~(cl > 0), "_d"], cl[~(cl > 0)]):
        ajouter(jour, "cloture", f"clôture {v}")
    if "Plus_Haut" in num and "Plus_Bas" in num:
        haut, bas = num["Plus_Haut"], num["Plus_Bas"]
        ko = ((bas > cl * (1 + TOLERANCE_OHLC)) | (haut < cl * (1 - TOLERANCE_OHLC))) & (haut > 0) & (bas > 0)
        for jour, h, b, c in zip(df.loc[ko, "_d"], haut[ko], bas[ko], cl[ko]):
            ajouter(jour, "ohlc", f"plus bas {b:g}, plus haut {h:g}, clôture {c:g}")
    for col in ("Volume_Titres", "Volume_FCFA", "Volume_USD"):
        if col in df:
            v = pd.to_numeric(df[col], errors="coerce")
            for jour, x in zip(df.loc[v < 0, "_d"], v[v < 0]):
                ajouter(jour, "volume", f"{col} = {x:g}")

    propre = df.loc[(cl > 0) & ~df["_d"].duplicated(keep="last")].sort_values("_d")
    var = pd.to_numeric(propre["Cloture"], errors="coerce").pct_change()
    seuil = SEUIL_CONTINU if continu else SEUILS[marche][famille]
    ticker = chemin.name.replace("_historique.csv", "").replace("_", ".")
    ops = operations_connues(ticker) if famille == "actions" else []
    for jour, r in zip(propre.loc[var.abs() > seuil, "_d"], var[var.abs() > seuil]):
        if any(abs((jour - o).days) <= 60 for o in ops):
            continue                                   # division ou regroupement connu : attendu
        ajouter(jour, "saut", f"variation de {r:+.1%} en une séance (seuil {seuil:.0%})")

    if seances_ref is not None and len(propre):
        premiere = propre["_d"].iloc[0]
        attendues = seances_ref[(seances_ref >= max(premiere, debut_recent)) & (seances_ref <= propre["_d"].iloc[-1])]
        manquantes = attendues.difference(pd.DatetimeIndex(propre["_d"]))
        for jour in manquantes:
            ajouter(jour, "seance_manquante", f"séance de {INDICE_REFERENCE[marche]} absente")
    return defauts, comptes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--marche", choices=sorted(SEUILS), default=None,
                    help="brvm ou us (déduit de la présence de data/indices/CAPIUS_historique.csv)")
    ap.add_argument("--jours", type=int, default=60, help="période détaillée, en jours (défaut 60)")
    ap.add_argument("--strict", action="store_true", help="code de retour 1 s'il y a une erreur récente")
    ap.add_argument("--data", type=Path, default=None, help="dossier des données (défaut : data/ du dépôt)")
    args = ap.parse_args(argv)
    global DATA, SORTIE
    if args.data is not None:
        DATA, SORTIE = args.data, args.data / "qualite"

    marche = args.marche or ("us" if (DATA / "indices" / "CAPIUS_historique.csv").exists() else "brvm")
    maintenant = datetime.now(timezone.utc)
    debut_recent = pd.Timestamp((maintenant - timedelta(days=args.jours)).date())
    feries = jours_feries(marche)

    ref = DATA / "indices" / f"{INDICE_REFERENCE[marche]}_historique.csv"
    seances_ref = None
    if ref.exists():
        d = pd.to_datetime(lire(ref)["Date"], errors="coerce", format="%Y-%m-%d").dropna()
        seances_ref = pd.DatetimeIndex(d.drop_duplicates().sort_values())

    defauts: list[Defaut] = []
    resume: list[tuple[str, int, dict]] = []
    for famille in ("actions", "indices"):
        fichiers = sorted((DATA / famille).glob("*_historique.csv"))
        total: dict[str, int] = {}
        for chemin in fichiers:
            ref_titre = seances_ref if famille == "actions" else None
            d, c = controler_fichier(chemin, famille, marche, feries, ref_titre, debut_recent)
            defauts += d
            for k, v in c.items():
                total[k] = total.get(k, 0) + v
        resume.append((famille, len(fichiers), total))

    SORTIE.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame([{**vars(x), "gravite": x.gravite} for x in defauts],
                         columns=["fichier", "date", "controle", "gravite", "detail"])
    table = table.sort_values(["gravite", "date", "fichier"], ascending=[True, False, True])
    table.to_csv(SORTIE / "anomalies.csv", index=False, lineterminator="\n")

    n_err = int((table["gravite"] == "erreur").sum())
    n_av = int((table["gravite"] == "avertissement").sum())
    lignes = [
        f"# Contrôle qualité des données ({marche.upper()})",
        "",
        f"Contrôle du {maintenant:%Y-%m-%d}. Détail sur les {args.jours} derniers jours "
        f"(depuis le {debut_recent:%Y-%m-%d}) : **{n_err} erreur(s)**, **{n_av} avertissement(s)**.",
        "",
        "## Résumé sur tout l'historique",
        "",
        "| Famille | Fichiers | Défauts par contrôle |",
        "|---|---|---|",
    ]
    for famille, n, total in resume:
        txt = ", ".join(f"{k} : {v}" for k, v in sorted(total.items())) or "aucun"
        lignes.append(f"| {famille} | {n} | {txt} |")
    lignes += ["", "## Défauts récents", ""]
    if table.empty:
        lignes.append("Aucun défaut sur la période.")
    else:
        lignes += ["| Gravité | Date | Fichier | Contrôle | Détail |", "|---|---|---|---|---|"]
        for r in table.head(200).itertuples():
            lignes.append(f"| {r.gravite} | {r.date} | {r.fichier} | {r.controle} | {r.detail} |")
        if len(table) > 200:
            lignes.append(f"\n{len(table) - 200} autres lignes dans anomalies.csv.")
    lignes += ["", "Contrôles et seuils : voir l'en-tête de qualite/controle_qualite.py."]
    texte = "\n".join(lignes) + "\n"
    (SORTIE / "rapport.md").write_text(texte, encoding="utf-8")
    # Statut lisible par la veille des pannes (veille/veille_pannes.py) : ko s'il y a une erreur récente.
    statut = {"marche": marche, "date": f"{maintenant:%Y-%m-%d}", "jours": args.jours,
              "statut": "ko" if n_err else "ok", "erreurs": n_err, "avertissements": n_av,
              "controles_en_erreur": sorted(set(table.loc[table["gravite"] == "erreur", "controle"]))}
    (SORTIE / "statut.json").write_text(json.dumps(statut, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(texte)
    return 1 if (args.strict and n_err) else 0


if __name__ == "__main__":
    raise SystemExit(main())
