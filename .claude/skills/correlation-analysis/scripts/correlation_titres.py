#!/usr/bin/env python3
"""Corrélations entre titres BRVM : matrice, groupes, et analyse d'une paire.

    .venv/Scripts/python -W ignore correlation_titres.py                       # univers depuis 2023, par séance
    .venv/Scripts/python -W ignore correlation_titres.py --frequence mois
    .venv/Scripts/python -W ignore correlation_titres.py --paire SNTS ORAC --debut 2019-01-01

Par séance, chaque paire est calculée sur les dates où les DEUX titres ont été
échangés, rendements pris d'une date commune à la suivante : c'est la
convention de `risque.beta_glissant`. La corrélation elle-même est
`d.mesures.correlation`, qui rend None sous 31 observations communes.
"""

import argparse
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform
from scipy.stats import spearmanr, t as loi_t

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))
import donnees as d  # noqa: E402

REGLES = {"semaine": "W-FRI", "mois": "ME"}


def series(codes, debut, fin):
    """Clôtures alignées sur les séances et masque des jours d'échange ; l'indice BRVMC en plus."""
    cl = d.cours(codes, debut, fin)
    ech = d.echanges(codes, debut, fin).reindex(cl.index, fill_value=False)
    cl["BRVMC"] = d.indices("BRVMC", debut, fin)["BRVMC"].reindex(cl.index)
    ech["BRVMC"] = cl["BRVMC"].notna()
    return cl, ech


def rendements_paire(cl, ech, a, b, frequence="seance"):
    if frequence == "seance":
        m = ech[a] & ech[b]
        paire = cl.loc[m, [a, b]]
    else:
        paire = cl[[a, b]].resample(REGLES[frequence]).last()
    r = paire.pct_change().dropna()
    return r[a], r[b]


def correlation(cl, ech, a, b, frequence="seance"):
    ra, rb = rendements_paire(cl, ech, a, b, frequence)
    return d.mesures.correlation(ra.values, rb.values), len(ra)


def seuil_significatif(n: int, alpha: float = 0.05) -> float:
    """Plus petite corrélation distinguable de zéro avec n observations."""
    t = loi_t.ppf(1 - alpha / 2, n - 2)
    return t / np.sqrt(n - 2 + t**2)


def matrice(cl, ech, codes, frequence):
    c = pd.DataFrame(np.eye(len(codes)), index=codes, columns=codes)
    n = pd.DataFrame(0, index=codes, columns=codes)
    for a, b in itertools.combinations(codes, 2):
        v, k = correlation(cl, ech, a, b, frequence)
        c.loc[a, b] = c.loc[b, a] = np.nan if v is None else v
        n.loc[a, b] = n.loc[b, a] = k
    return c, n


def rendre_semi_definie(c: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """Une matrice faite paire par paire n'est pas toujours une matrice de corrélation :
    valeurs propres négatives ramenées à zéro, diagonale remise à 1."""
    vp, vec = np.linalg.eigh(c.values)
    mini = vp.min()
    if mini >= 0:
        return c, mini
    m = vec @ np.diag(np.clip(vp, 1e-8, None)) @ vec.T
    s = np.sqrt(np.diag(m))
    return pd.DataFrame(m / np.outer(s, s), index=c.index, columns=c.columns), mini


def resume_matrice(cl, ech, codes, frequence, groupes):
    c, n = matrice(cl, ech, codes, frequence)
    manquants = c.isna().sum().sum() // 2
    hors = ~np.eye(len(codes), dtype=bool)
    print(f"{len(codes)} titres, {len(codes) * (len(codes) - 1) // 2} paires, fréquence {frequence}, "
          f"observations communes médianes {int(np.median(n.values[hors]))}")
    if manquants:
        print(f"{manquants} paires sous 31 observations communes : exclues (None)")
    c = c.fillna(0.0)
    moy = c.values[hors].mean()
    nmed = int(np.median(n.values[hors]))
    print(f"Corrélation moyenne entre titres : {moy:.3f} ; seuil de significativité à 5 % "
          f"pour {nmed} observations : {seuil_significatif(nmed):.3f}")

    paires = [(a, b, c.loc[a, b]) for a, b in itertools.combinations(codes, 2)]
    paires.sort(key=lambda x: x[2], reverse=True)
    print("\nPaires les plus corrélées :")
    for a, b, v in paires[:8]:
        print(f"  {a:<9} {b:<9} {v:+.3f}  (n={n.loc[a, b]})")

    beta = pd.Series({t: correlation(cl, ech, t, "BRVMC", frequence)[0] for t in codes}).dropna()
    print(f"\nCorrélation avec BRVMC : médiane {beta.median():.3f} ; les plus liés : "
          + ", ".join(f"{t} {v:.2f}" for t, v in beta.nlargest(5).items()))

    cp, mini = rendre_semi_definie(c)
    vp = np.sort(np.linalg.eigvalsh(cp.values))[::-1]
    p = vp[vp > 1e-10] / vp[vp > 1e-10].sum()
    print(f"\nPlus petite valeur propre avant correction : {mini:.3f}"
          + ("  (matrice corrigée avant la suite)" if mini < 0 else ""))
    print(f"Premier facteur : {vp[0] / vp.sum():.1%} de la variance ; nombre effectif de paris indépendants "
          f"{np.exp(-(p * np.log(p)).sum()):.1f} sur {len(codes)}")

    dist = np.sqrt(np.clip(2 * (1 - cp.values), 0, None))
    np.fill_diagonal(dist, 0)
    lien = linkage(squareform(dist, checks=False), method="average")
    etiquettes = fcluster(lien, t=groupes, criterion="maxclust")
    secteurs = d.actions()["secteur"].str.replace("BRVM - ", "", regex=False)
    print(f"\nGroupes (lien moyen, {groupes} groupes au plus) comparés aux secteurs :")
    for g in sorted(set(etiquettes)):
        membres = [t for t, e in zip(codes, etiquettes) if e == g]
        sect = secteurs.reindex(membres).value_counts()
        print(f"  groupe {g} ({len(membres)}) : {', '.join(m.split('.')[0] for m in membres[:12])}"
              f"{' ...' if len(membres) > 12 else ''}  | {', '.join(f'{s} {k}' for s, k in sect.items())}")


def paire(cl, ech, a, b, fenetre):
    ra, rb = rendements_paire(cl, ech, a, b)
    v, n = d.mesures.correlation(ra.values, rb.values), len(ra)
    print(f"{a} / {b} : {n} séances communes du {ra.index.min().date()} au {ra.index.max().date()}")
    if v is None:
        sys.exit("moins de 31 observations communes : pas de corrélation")
    z, se = np.arctanh(v), 1 / np.sqrt(n - 3)
    print(f"Pearson {v:+.3f} (intervalle à 95 % : {np.tanh(z - 1.96 * se):+.3f} à {np.tanh(z + 1.96 * se):+.3f}) ; "
          f"Spearman {spearmanr(ra, rb)[0]:+.3f}")
    for f in ("semaine", "mois"):
        vf, nf = correlation(cl, ech, a, b, f)
        print(f"  par {f} : {'-' if vf is None else f'{vf:+.3f}'} (n={nf})")

    g = ra.rolling(fenetre).corr(rb).dropna()
    if len(g):
        print(f"\nCorrélation glissante sur {fenetre} séances communes : actuelle {g.iloc[-1]:+.3f}, "
              f"médiane {g.median():+.3f}, 5e centile {g.quantile(0.05):+.3f}, 95e {g.quantile(0.95):+.3f}")
    ix = cl["BRVMC"].reindex(ra.index).pct_change()
    baisse = ix <= ix.quantile(0.10)
    vb = d.mesures.correlation(ra[baisse].values, rb[baisse].values)
    print(f"Les 10 % de séances où BRVMC baisse le plus ({int(baisse.sum())}) : corrélation "
          f"{'-' if vb is None else f'{vb:+.3f}'}")
    ca = (ra <= ra.quantile(0.10)) & (rb <= rb.quantile(0.10))
    print(f"Baisse commune dans le pire décile des deux : {ca.sum() / (ra <= ra.quantile(0.10)).sum():.0%} "
          f"des pires séances de {a} (10 % si indépendants)")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--codes", nargs="*", default=None, help="titres ; défaut : d.univers() sur la période")
    p.add_argument("--paire", nargs=2, default=None)
    p.add_argument("--debut", default="2023-01-01")
    p.add_argument("--fin", default=None)
    p.add_argument("--frequence", choices=("seance", "semaine", "mois"), default="seance")
    p.add_argument("--fenetre", type=int, default=60)
    p.add_argument("--groupes", type=int, default=6)
    a = p.parse_args()

    if a.paire:
        codes = d.tickers(a.paire)
        cl, ech = series(codes, a.debut, a.fin)
        paire(cl, ech, codes[0], codes[1], a.fenetre)
        return
    codes = d.tickers(a.codes) if a.codes else d.univers(a.debut, a.fin)
    cl, ech = series(codes, a.debut, a.fin)
    print(f"Du {cl.index.min().date()} au {cl.index.max().date()}")
    resume_matrice(cl, ech, codes, a.frequence, a.groupes)


if __name__ == "__main__":
    main()
