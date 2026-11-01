#!/usr/bin/env python3
"""Tonalité de la presse financière sur la BRVM et ses sociétés, à partir de data/news (actualites_brvm.csv).

Source unique : articles en français de Sikafinance, depuis le 2025-10-16,
aucun rattaché à un titre. Une société se retrouve par ses noms ; on ne note
que les phrases qui la citent, avec un lexique financier français, sans
modèle ni service extérieur.

    .venv/Scripts/python -W ignore presse.py inventaire
    .venv/Scripts/python -W ignore presse.py societe SNTS
    .venv/Scripts/python -W ignore presse.py marche
    .venv/Scripts/python -W ignore presse.py texte "Le titre recule de 7,5 % sous la pression des vendeurs"
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
import unicodedata

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

# Noms de presse de chaque société : table partagée avec l'application (presse_noms.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from presse_noms import ALIAS  # noqa: E402

# Lexique : racine (texte sans accents, en minuscules) -> poids. Une racine vaut pour
# tout mot qui commence par elle ; MOTS vaut pour le mot exact.
POSITIF = {
    "hausse": 1, "haussi": 1, "progress": 1, "rebond": 1, "bondi": 1, "grimp": 1, "envol": 1, "record": 1,
    "sommet": 1, "embelli": 1, "redress": 1, "amelior": 1, "optimis": 1, "surperform": 1, "croissance": 1,
    "excedent": 1, "beneficiaire": 1, "solide": 1, "dynamis": 1, "reprise": 1, "gain": 1, "gagn": 1,
    "franchi": 1, "acceler": 1, "augment": 1, "favorabl": 1, "succes": 1, "resilien": 1, "soutien": 1,
    "soutenu": 1, "renforc": 1, "rallye": 1, "appreci": 1,
}
NEGATIF = {
    "baiss": 1, "recul": 1, "chut": 1, "repli": 1, "perte": 1, "deficit": 1, "degrad": 1, "contraction": 1,
    "ralenti": 1, "declin": 1, "plong": 2, "degringol": 2, "effondr": 2, "pessimis": 1, "inquiet": 1,
    "tension": 1, "crise": 1, "defaut": 1, "sanction": 1, "suspen": 1, "radiation": 1, "litig": 1,
    "correction": 1, "moros": 1, "difficult": 1, "incertitud": 1, "fragil": 1, "depreci": 1, "greve": 1,
    "defavorabl": 1, "decroch": 1, "abaiss": 1, "retrograd": 1, "fraude": 2, "faillit": 2, "insolvab": 2,
    "vendeu": 1, "stagn": 1, "decev": 1, "deprim": 1,
}
MOTS = {"positif": 1, "positive": 1, "positifs": 1, "positives": 1, "negatif": -1, "negative": -1,
        "negatifs": -1, "negatives": -1, "amende": -1, "amendes": -1}
EXPRESSIONS = {"sous pression": -1, "prises de benefices": -1, "dans le rouge": -1, "en berne": -1,
               "au plus bas": -1, "dans le vert": 1, "au plus haut": 1}
NEGATION_AVANT = {"sans", "aucun", "aucune", "ni", "pas", "jamais", "guere"}
NEGATION_APRES = {"pas", "jamais", "guere"}
# Observé : les comptes rendus du jour paraissent entre 14h30 et 16h UTC. Un article publié
# avant 14h UTC ne peut décrire que la séance de la veille.
HEURE_COMPTE_RENDU_UTC = 14.0


def normaliser(texte: str) -> list[str]:
    t = unicodedata.normalize("NFKD", texte.lower().replace("’", "'"))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", t)


def noter(texte: str) -> tuple[int, int, list[str]]:
    """Points positifs, points négatifs et mots reconnus d'un texte."""
    jetons = normaliser(texte)
    pos = neg = 0
    reconnus = []
    for i, j in enumerate(jetons):
        poids = MOTS.get(j)
        if poids is None:
            racine = next((r for r in POSITIF if j.startswith(r)), None)
            poids = POSITIF[racine] if racine else None
        if poids is None:
            racine = next((r for r in NEGATIF if j.startswith(r)), None)
            poids = -NEGATIF[racine] if racine else None
        if poids is None:
            continue
        if set(jetons[max(0, i - 3):i]) & NEGATION_AVANT or set(jetons[i + 1:i + 3]) & NEGATION_APRES:
            poids, j = -poids, f"non {j}"
        pos, neg = pos + max(poids, 0), neg + max(-poids, 0)
        reconnus.append(j)
    joint = " ".join(jetons)
    for expr, poids in EXPRESSIONS.items():
        n = joint.count(expr)
        if n:
            pos, neg = pos + n * max(poids, 0), neg + n * max(-poids, 0)
            reconnus += [expr] * n
    return pos, neg, reconnus


def score(pos: int, neg: int) -> float | None:
    return (pos - neg) / (pos + neg) if pos + neg else None


def motif_societe(code: str) -> re.Pattern:
    ticker = d.tickers(code)[0]
    noms = ALIAS.get(ticker.split(".")[0], []) + [d.actions().loc[ticker, "nom"]]
    parties = []
    for nom in dict.fromkeys(noms):
        sensible = nom.isupper() and len(nom) <= 4
        parties.append(("" if sensible else "(?i:") + re.escape(nom) + ("" if sensible else ")"))
    # Le trait d'union borne aussi : « total ci-dessous » ne cite pas Total CI.
    return re.compile(r"(?<![\w-])(?:" + "|".join(parties) + r")(?![\w-])")


def corps(contenu: str) -> str:
    """Le texte propre de l'article.

    `contenu` embarque ce que la page affichait autour : la liste « ANALYSES
    PREMIUM » après la coupure d'un article réservé aux abonnés (485 articles),
    un encadré « Lire aussi » suivi du titre d'un autre article (1 067), la
    signature « Publié le ». Sans ce nettoyage, 270 des 298 mentions de
    « BOA Mali » viennent de la liste premium.
    """
    t = contenu.split("Cet article est réservé à nos abonnés")[0]
    t = re.split(r"\nPublié le \d{2}/\d{2}/\d{2}", t)[0]
    return re.sub(r"Lire aussi\s*:?\s*\n[^\n]*", "", t)


def phrases(texte: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.!?;])\s+|\n+", texte) if p.strip()]


def seance_de_reference(publication: pd.Series) -> pd.Series:
    """La séance que l'article peut décrire : celle du jour après 14h UTC, sinon la précédente."""
    cal = d.seances()
    locale = publication.dt.tz_convert("UTC")
    heure = locale.dt.hour + locale.dt.minute / 60
    jour = locale.dt.tz_localize(None).dt.normalize()
    borne = jour.where(heure >= HEURE_COMPTE_RENDU_UTC, jour - pd.Timedelta(days=1))
    pos = cal.searchsorted(borne, side="right") - 1
    rendu = pd.Series(cal[np.clip(pos, 0, None)], index=publication.index)
    return rendu.where(pos >= 0)


def est_compte_rendu(titres: pd.Series) -> pd.Series:
    return titres.str.contains(r"^BRVM\b", regex=True)


def inventaire(a) -> None:
    n = d.nouvelles(None, a.debut, a.fin)
    tous = d.nouvelles()
    sites = tous["url"].str.split("/").str[2]
    texte = n["titre"] + " " + n["contenu"].map(corps)
    print(f"{len(n)} articles du {n['date_publication'].min().date()} au {n['date_publication'].max().date()}")
    print(f"Rattachés à un titre : aucun (data/news n'a pas de colonne titre) ; "
          f"avec catégorie : {int((tous['categorie'].str.strip() != '').sum())} ; "
          f"sites sources : {sites.nunique()} ({sites.mode()[0]})")
    print(f"Citent « BRVM » : {texte.str.contains(r'\bBRVM\b').sum()} ; comptes rendus (titre en « BRVM ») : "
          f"{est_compte_rendu(n['titre']).sum()}")
    mois = n.groupby(n["date_publication"].dt.strftime("%Y-%m")).size()
    print("Par mois : " + " ; ".join(f"{k} {v}" for k, v in mois.items()))
    lignes = []
    cr = est_compte_rendu(n["titre"])
    for ticker in d.actions().index:
        m = motif_societe(ticker)
        dans_titre, dans_texte = n["titre"].str.contains(m), texte.str.contains(m)
        lignes.append({"titre": ticker, "dans_le_titre": int(dans_titre.sum()), "dans_l_article": int(dans_texte.sum()),
                       "dont_comptes_rendus": int((dans_texte & cr).sum())})
    t = pd.DataFrame(lignes).sort_values("dans_le_titre", ascending=False)
    print("\nArticles qui citent chaque société (bornes de mot, noms de ALIAS) :")
    print(t.to_string(index=False))


def societe(a) -> None:
    motif = motif_societe(a.code)
    ticker = d.tickers(a.code)[0]
    n = d.nouvelles(None, a.debut, a.fin)
    n["contenu"] = n["contenu"].map(corps)
    n = n[(n["titre"] + " " + n["contenu"]).str.contains(motif)].copy()
    if n.empty:
        raise SystemExit(f"aucun article ne cite {ticker}")
    notes = []
    for _, art in n.iterrows():
        pos = neg = nb = 0
        if motif.search(art["titre"]):
            p, q, _ = noter(art["titre"])
            pos, neg, nb = pos + 2 * p, neg + 2 * q, nb + 1
        for ph in phrases(art["contenu"]):
            if motif.search(ph):
                p, q, _ = noter(ph)
                pos, neg, nb = pos + p, neg + q, nb + 1
        notes.append((score(pos, neg), nb))
    n["score"] = [s for s, _ in notes]
    n["phrases"] = [k for _, k in notes]
    n["compte_rendu"] = est_compte_rendu(n["titre"])
    n["seance"] = seance_de_reference(n["date_publication"])

    print(f"{ticker} : {len(n)} articles le citent du {n['date_publication'].min().date()} au "
          f"{n['date_publication'].max().date()} ; {int(n['compte_rendu'].sum())} comptes rendus de séance ; "
          f"{int(n['score'].isna().sum())} sans mot du lexique dans les phrases qui le citent")
    mois = n.groupby(n["date_publication"].dt.strftime("%Y-%m")).agg(
        articles=("score", "size"), notes=("score", "count"), score_moyen=("score", "mean"),
        positifs=("score", lambda s: int((s > 0).sum())), negatifs=("score", lambda s: int((s < 0).sum())))
    print("\nPar mois :")
    print(mois.to_string(float_format=lambda x: f"{x:.2f}".replace(".", ",")))
    print(f"\nLes {a.nombre} derniers articles :")
    for _, art in n.tail(a.nombre).iterrows():
        s = "neutre" if pd.isna(art["score"]) else f"{art['score']:+.2f}".replace(".", ",")
        print(f"  {art['date_publication'].date()}  {s:>7}  {'CR ' if art['compte_rendu'] else '   '}{art['titre'][:90]}")

    # Ce qui a suivi : achat à la clôture de la séance suivant la séance de référence (J+1).
    px = d.cours(ticker, n["seance"].min() - pd.Timedelta(days=10))[ticker]
    idx = px.index
    avant, apres = [], []
    for s in n["seance"]:
        i = idx.searchsorted(s)
        ok = 0 < i and i + 1 + a.horizon < len(idx)
        avant.append(px.iloc[i] / px.iloc[i - 1] - 1 if 0 < i < len(idx) else np.nan)
        apres.append(px.iloc[i + 1 + a.horizon] / px.iloc[i + 1] - 1 if ok else np.nan)
    n["rendement_decrit"], n["rendement_suivant"] = avant, apres
    n["signe"] = np.sign(n["score"]).map({1.0: "positif", -1.0: "négatif", 0.0: "équilibré"})
    g = n.dropna(subset=["signe"]).groupby("signe").agg(
        articles=("score", "size"), seances=("seance", "nunique"),
        seance_decrite_pct=("rendement_decrit", lambda s: s.mean() * 100),
        suivant_pct=("rendement_suivant", lambda s: s.mean() * 100), suivant_n=("rendement_suivant", "count"))
    print(f"\nRendement de {ticker} : séance décrite, puis de J+1 à J+1+{a.horizon} séances (cours bruts) :")
    print(g.to_string(float_format=lambda x: f"{x:.2f}".replace(".", ",")))
    print("⚠️ Un an d'articles, quelques dizaines par signe, souvent le même jour : descriptif, "
          "ce n'est pas un signal validé.")


def marche(a) -> None:
    n = d.nouvelles(None, a.debut, a.fin)
    n = n[est_compte_rendu(n["titre"]) & ~n["titre"].str.contains("semaine", case=False)].copy()
    notes = []
    for _, art in n.iterrows():
        p, q, _ = noter(art["titre"])
        p2, q2, _ = noter(corps(art["contenu"]))
        notes.append(score(2 * p + p2, 2 * q + q2))
    n["score"] = notes
    n["seance"] = seance_de_reference(n["date_publication"])
    par_seance = n.dropna(subset=["score"]).groupby("seance")["score"].mean()
    brvmc = d.indices("BRVMC", par_seance.index.min() - pd.Timedelta(days=10))["BRVMC"]
    r = brvmc.pct_change()
    t = pd.DataFrame({"score": par_seance, "meme_seance": r.reindex(par_seance.index),
                      "seance_suivante": r.shift(-1).reindex(par_seance.index),
                      "achetable": r.shift(-2).reindex(par_seance.index)}).dropna()
    print(f"{len(n)} comptes rendus quotidiens (titre en « BRVM », hors bilans de semaine), "
          f"{len(par_seance)} séances notées, du {par_seance.index.min().date()} au {par_seance.index.max().date()}")
    for col, libelle in (("meme_seance", "séance décrite"), ("seance_suivante", "séance suivante"),
                         ("achetable", "J+1 à J+2")):
        c = d.mesures.correlation(t["score"].to_numpy(), t[col].to_numpy())
        accord = (np.sign(t["score"]) == np.sign(t[col])).mean()
        print(f"  Score contre BRVMC, {libelle:<16} : corrélation {str(c).replace('.', ',')} ; "
              f"même signe {accord:.0%} ({len(t)} séances)")
    auto = d.mesures.correlation(t["meme_seance"].to_numpy(), t["seance_suivante"].to_numpy())
    print(f"  BRVMC contre elle-même, séance suivante : corrélation {str(auto).replace('.', ',')} (mêmes séances)")
    print("Le compte rendu décrit la séance écoulée : la corrélation avec la séance décrite mesure le lexique, "
          "pas une prévision. Celle avec la séance suivante se compare à l'autocorrélation de BRVMC ; "
          "publié après la clôture, l'article ne s'exploite qu'à partir de J+1 (ligne « J+1 à J+2 »).")


def texte(a) -> None:
    p, q, mots = noter(a.phrase)
    s = score(p, q)
    print(f"positif {p} ; négatif {q} ; score {'neutre' if s is None else f'{s:+.2f}'.replace('.', ',')}")
    print("mots reconnus : " + (", ".join(mots) or "aucun"))


def main() -> None:
    p = argparse.ArgumentParser(description="Tonalité de la presse financière (data/news).")
    sous = p.add_subparsers(dest="commande", required=True)
    for nom in ("inventaire", "societe", "marche"):
        s = sous.add_parser(nom)
        s.add_argument("--debut")
        s.add_argument("--fin")
        if nom == "societe":
            s.add_argument("code", help="SNTS ou SNTS.sn")
            s.add_argument("--horizon", type=int, default=5, help="séances après l'achat en J+1")
            s.add_argument("--nombre", type=int, default=10, help="articles listés")
    t = sous.add_parser("texte")
    t.add_argument("phrase")
    a = p.parse_args()
    {"inventaire": inventaire, "societe": societe, "marche": marche, "texte": texte}[a.commande](a)


if __name__ == "__main__":
    main()
