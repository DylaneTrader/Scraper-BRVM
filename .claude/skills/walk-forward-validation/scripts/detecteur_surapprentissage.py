"""Sur-apprentissage : Sharpe dégonflé, probabilité de sur-apprentissage (PBO), durées minimales.

Formules de Bailey et López de Prado : Sharpe probabiliste et dégonflé (2012,
2014), PBO par validation croisée combinatoire symétrique (CSCV, 2017),
durée minimale d'historique (MinTRL, 2012) et de test (MinBTL, 2014).

    --titre SNTS     les 28 croisements de moyennes de balayage_parametres, frais compris
    --controle       28 stratégies de bruit pur : PBO proche de 0,5, Sharpe dégonflé bas

Usage :
    .venv/Scripts/python -W ignore detecteur_surapprentissage.py --controle
    .venv/Scripts/python -W ignore \\
        detecteur_surapprentissage.py --titre SNTS
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from itertools import combinations

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vectorbt" / "scripts"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy.stats import kurtosis, norm, rankdata, skew  # noqa: E402

EULER = 0.5772156649


def sharpe_seance(rends) -> float:
    """Sharpe par séance, NON annualisé : c'est l'unité des formules ci-dessous."""
    rends = np.asarray(rends, dtype=float)
    return float(rends.mean() / rends.std(ddof=1))


def sharpe_probabiliste(sr, sr_ref, n, asymetrie=0.0, aplatissement=3.0) -> float:
    """PSR : probabilité que le vrai Sharpe dépasse sr_ref. Aplatissement NON excédentaire (normale = 3)."""
    ecart = np.sqrt((1 - asymetrie * sr + (aplatissement - 1) / 4 * sr**2) / (n - 1))
    return float(norm.cdf((sr - sr_ref) / ecart))


def maximum_attendu(n_essais: int) -> float:
    """Espérance du maximum de n_essais variables normales centrées réduites."""
    if n_essais < 2:
        return 0.0
    return (1 - EULER) * norm.ppf(1 - 1 / n_essais) + EULER * norm.ppf(1 - 1 / (n_essais * np.e))


def sharpe_degonfle(rends_retenue, sharpes_essais) -> tuple[float, float]:
    """DSR : PSR de la stratégie retenue face au meilleur Sharpe attendu du seul hasard.

    Seuil SR0 = écart-type des Sharpe des essais x maximum attendu de N normales.
    Tous en Sharpe par séance. N compte TOUS les essais, y compris abandonnés.
    """
    sharpes_essais = np.asarray(sharpes_essais, dtype=float)
    sr0 = float(np.std(sharpes_essais, ddof=1) * maximum_attendu(len(sharpes_essais)))
    r = np.asarray(rends_retenue, dtype=float)
    dsr = sharpe_probabiliste(sharpe_seance(r), sr0, len(r), skew(r), kurtosis(r, fisher=False))
    return dsr, sr0


def duree_minimale(sr, sr_ref=0.0, confiance=0.95, asymetrie=0.0, aplatissement=3.0) -> float:
    """MinTRL : séances nécessaires pour que sr dépasse sr_ref au niveau de confiance (unilatéral)."""
    facteur = 1 - asymetrie * sr + (aplatissement - 1) / 4 * sr**2
    return float(1 + facteur * (norm.ppf(confiance) / (sr - sr_ref)) ** 2)


def annees_minimales_test(n_essais: int, sharpe_annuel: float) -> float:
    """MinBTL : en deçà, N essais sans valeur donnent par hasard ce Sharpe annuel."""
    return (maximum_attendu(n_essais) / sharpe_annuel) ** 2


def pbo(matrice, blocs: int = 16) -> tuple[float, np.ndarray]:
    """Probabilité de sur-apprentissage par CSCV.

    `matrice` : rendements par séance, une colonne par variante essayée. Les
    séances sont coupées en `blocs` blocs contigus (nombre pair) ; chaque moitié
    des blocs sert une fois d'apprentissage, l'autre moitié de test. La
    meilleure variante de l'apprentissage reçoit son rang relatif w dans le
    test ; PBO = part des découpages où w <= 0,5 (logit <= 0).
    """
    m = np.asarray(matrice, dtype=float)
    taille = len(m) // blocs
    m = m[: taille * blocs].reshape(blocs, taille, m.shape[1])
    somme, carres = m.sum(axis=1), (m**2).sum(axis=1)  # par bloc et par variante

    def sharpe(ids):
        s, c, n = somme[ids].sum(0), carres[ids].sum(0), taille * len(ids)
        ecart = np.sqrt(np.maximum(c / n - (s / n) ** 2, 0))
        return np.where(ecart > 0, (s / n) / np.where(ecart > 0, ecart, 1), -np.inf)

    logits = []
    for app in combinations(range(blocs), blocs // 2):
        test = [b for b in range(blocs) if b not in app]
        retenue = int(np.argmax(sharpe(list(app))))
        w = rankdata(sharpe(test))[retenue] / (m.shape[2] + 1)
        logits.append(np.log(w / (1 - w)))
    logits = np.array(logits)
    return float((logits <= 0).mean()), logits


def rapport(matrice: pd.DataFrame, nom: str) -> None:
    n, n_essais = matrice.shape
    sharpes = matrice.apply(sharpe_seance)
    retenue = sharpes.idxmax()
    rends = matrice[retenue].to_numpy()
    dsr, sr0 = sharpe_degonfle(rends, sharpes)
    an = np.sqrt(252)
    print(f"{nom} : {n_essais} variantes, {n} séances")
    print(f"  Retenue : {retenue}, Sharpe {sharpes[retenue] * an:.2f} annualisé "
          f"(asymétrie {skew(rends):.2f}, aplatissement {kurtosis(rends, fisher=False):.1f})")
    print(f"  Sharpe probabiliste (vrai Sharpe > 0) : {sharpe_probabiliste(sharpes[retenue], 0, n, skew(rends), kurtosis(rends, fisher=False)):.3f}")
    print(f"  Seuil du hasard SR0 : {sr0 * an:.2f} annualisé ; Sharpe dégonflé : {dsr:.3f} (recevable au-dessus de 0,95)")
    if sharpes[retenue] > 0:
        print(f"  Durée minimale (MinTRL, 95 %) pour ce Sharpe : "
              f"{duree_minimale(sharpes[retenue], 0, 0.95, skew(rends), kurtosis(rends, fisher=False)):,.0f} séances")
    blocs = 16 if n // 16 >= 100 else 8
    proba, logits = pbo(matrice, blocs)
    print(f"  PBO ({blocs} blocs, {len(logits)} découpages) : {proba:.2f} (au-dessus de 0,5 : le choix sur le passé ne vaut pas mieux que le hasard)")
    print(f"  MinBTL : avec {n_essais} essais, un Sharpe annuel de 0,5 sort du hasard seul en moins de "
          f"{annees_minimales_test(n_essais, 0.5):.1f} ans d'historique ; 1,0 en moins de "
          f"{annees_minimales_test(n_essais, 1.0):.1f} ans")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--titre")
    p.add_argument("--debut", default="2010-01-01")
    p.add_argument("--controle", action="store_true")
    a = p.parse_args()
    if a.controle:
        alea = np.random.default_rng(1)
        bruit = pd.DataFrame(alea.normal(0, 0.015, (4000, 28)))
        rapport(bruit, "Contrôle, bruit pur (aucune variante n'a de valeur)")
        return
    if not a.titre:
        p.error("--titre ou --controle")
    import regles_brvm as rb
    from balayage_parametres import positions_voulues
    from regles_brvm import d

    cl = d.cours(a.titre, a.debut).iloc[:, 0].dropna()
    ech = d.echanges(a.titre, a.debut).iloc[:, 0].reindex(cl.index, fill_value=False)
    rends = rb.simuler(cl, positions_voulues(cl), ech).returns().iloc[200:]  # après la MM200
    rends.columns = [f"MM{r}/MM{l}" for r, l in rends.columns]
    rapport(rends, f"Croisements de moyennes sur {a.titre}, frais {d.FRAIS_ALLER:.0%}, "
                   f"du {rends.index[0].date()} au {rends.index[-1].date()}")


if __name__ == "__main__":
    main()
