"""Règles communes pour tester une stratégie sur la BRVM avec vectorbt.

Importé par les scripts de vectorbt, strategy-framework, walk-forward-validation
et signal-classification, pour que tous appliquent les mêmes règles :

    acheteur seulement               direction="longonly"
    signal à la clôture de J         ordres() : la position voulue est décalée d'une séance
    pas d'ordre sans échange         ordres() : masque d.echanges()
    frais                            d.FRAIS_ALLER, puis 0,5 % et 1,5 % (FRAIS_TESTES)
    252 séances par an               year_freq réglé à l'import, freq="1D"
    références                       achat-conservation du même titre et BRVMC
    mesures citées                   celles de BRVM app (d.mesures)

    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "vectorbt" / "scripts"))
    import regles_brvm as rb
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "brvm-quant" / "scripts"))

import donnees as d  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import vectorbt as vbt  # noqa: E402

# vectorbt annualise sur 365 jours par défaut : ses Sharpe seraient faux de sqrt(365/252).
vbt.settings.returns["year_freq"] = f"{d.SEANCES_PAR_AN} days"
FREQ = "1D"  # une ligne par séance
CAPITAL = 10_000_000  # FCFA par titre ; sans effet sur les ratios
FRAIS_TESTES = (0.005, d.FRAIS_ALLER, 0.015)
OPERATIONS_MIN = 30  # en dessous, un test n'est pas une preuve (brvm-quant §7)


def _serie(x):
    """Un DataFrame d'une seule colonne devient une Series (diffusion vectorbt plus sûre)."""
    return x.iloc[:, 0] if isinstance(x, pd.DataFrame) and x.shape[1] == 1 else x


def ordres(voulu, echanges):
    """Position voulue à la clôture de J, ordres exécutables à partir de J+1.

    `voulu` : booléen, vrai quand la stratégie veut détenir le titre après la
    clôture de J. Il est décalé d'une séance, puis masqué par les jours
    d'échange : un ordre tombé un jour sans échange attend la séance suivante
    où le titre s'échange. Une position voulue (un état) plutôt qu'un
    croisement (un événement) : masquer un événement le perdrait.
    """
    voulu = _serie(voulu).astype(bool)
    ech = _serie(echanges).reindex(voulu.index).fillna(False).astype(bool)
    veille = voulu.shift(1, fill_value=False).astype(bool)
    if isinstance(veille, pd.DataFrame) and isinstance(ech, pd.Series):
        ech = pd.DataFrame(
            np.repeat(ech.to_numpy()[:, None], veille.shape[1], axis=1),
            index=veille.index,
            columns=veille.columns,
        )
    elif isinstance(veille, pd.DataFrame):
        ech = ech.reindex(columns=veille.columns).fillna(False).astype(bool)
    return veille & ech, ~veille & ech


def simuler(cloture, voulu, echanges, frais=d.FRAIS_ALLER, prix=None, grouper=False):
    """Portefeuille vectorbt acheteur seulement, exécuté en J+1.

    `prix` : prix d'exécution (défaut : clôture de J+1 ; `d.cours(..., champ="ouverture")`
    pour l'ouverture de J+1). `grouper=True` : un sous-compte de CAPITAL par
    titre, valeurs additionnées (portefeuille équipondéré au départ).
    """
    entrees, sorties = ordres(voulu, echanges)
    cloture = _serie(cloture)
    options = dict(group_by=True, cash_sharing=False) if grouper else {}
    return vbt.Portfolio.from_signals(
        cloture,
        entrees,
        sorties,
        price=_serie(prix) if prix is not None else None,
        direction="longonly",
        fees=frais,
        init_cash=CAPITAL,
        size_granularity=1,  # nombre entier de titres
        freq=FREQ,
        **options,
    )


def mesures(valeur: pd.Series) -> dict:
    """Mesures d'une courbe de valeur, calculées par le code de BRVM app.

    Rendement annuel sur la durée calendaire ; volatilité et Sharpe sur
    252 séances, taux sans risque d.TAUX_SANS_RISQUE (convention risque.py).
    """
    valeur = valeur.dropna()
    rends = valeur.pct_change().dropna().to_numpy()
    total = valeur.iloc[-1] / valeur.iloc[0] - 1
    jours = max((valeur.index[-1] - valeur.index[0]).days, 1)
    return {
        "rendement_total_pct": round(total * 100, 2),
        "rendement_annuel_pct": round(((1 + total) ** (365 / jours) - 1) * 100, 2),
        "volatilite_pct": d.mesures.volatilite_annualisee(rends),
        "sharpe": d.mesures.sharpe(rends, d.TAUX_SANS_RISQUE),
        "perte_max_pct": d.mesures.drawdown_maximum(valeur.to_numpy()),
    }


def _valeur(pf) -> pd.Series:
    return _serie(pf.value())


def bilan(nom, cloture, voulu, echanges, prix=None, grouper=False) -> dict:
    """Stratégie, achat-conservation et BRVMC sur les mêmes séances, plus la sensibilité aux frais."""
    pf = simuler(cloture, voulu, echanges, d.FRAIS_ALLER, prix, grouper)
    valeur = _valeur(pf)
    c = _serie(cloture)
    tous = (pd.DataFrame(True, index=c.index, columns=c.columns) if isinstance(c, pd.DataFrame)
            else pd.Series(True, index=c.index))
    conserve = _valeur(simuler(cloture, tous, echanges, d.FRAIS_ALLER, prix, grouper))
    ref = d.indices("BRVMC", valeur.index[0], valeur.index[-1])["BRVMC"]
    ref = ref.reindex(valeur.index).ffill().dropna()
    fermees = pf.trades.closed
    sensibilite = {}
    for frais in FRAIS_TESTES:
        m = mesures(_valeur(simuler(cloture, voulu, echanges, frais, prix, grouper)))
        sensibilite[f"{frais:.3f}"] = {k: m[k] for k in ("rendement_annuel_pct", "sharpe")}
    return {
        "strategie": nom,
        "debut": str(valeur.index[0].date()),
        "fin": str(valeur.index[-1].date()),
        "seances": int(len(valeur)),
        "frais_aller": d.FRAIS_ALLER,
        "operations": int(np.sum(pf.trades.count())),
        "reussite_pct": round(float(np.nanmean(fermees.win_rate())) * 100, 1)
        if int(np.sum(fermees.count())) else None,
        "exposition_pct": round(float((_serie(pf.asset_value()) > 0).mean()) * 100, 1),
        "mesures": mesures(valeur),
        "achat_conservation": mesures(conserve),
        "brvmc": mesures(ref),
        "sensibilite_frais": sensibilite,
    }


def afficher(b: dict) -> None:
    """Imprime un bilan : trois lignes comparables, puis ce qui le rend fragile."""
    print(f"\n{b['strategie']} | {b['debut']} au {b['fin']} | {b['seances']} séances "
          f"| exécution J+1, frais {b['frais_aller']:.1%} par ordre")
    print(f"  {'':<20}{'Rdt annuel':>11}{'Volatilité':>11}{'Sharpe':>8}{'Perte max':>11}")
    for etiquette, cle in (("Stratégie", "mesures"), ("Achat-conservation", "achat_conservation"),
                           ("BRVMC (sans frais)", "brvmc")):
        m = b[cle]
        sharpe = "n.d." if m["sharpe"] is None else f"{m['sharpe']:.2f}"
        print(f"  {etiquette:<20}{m['rendement_annuel_pct']:>10.2f}%{m['volatilite_pct']:>10.2f}%"
              f"{sharpe:>8}{m['perte_max_pct']:>10.2f}%")
    print(f"  Opérations : {b['operations']} ; réussite : {b['reussite_pct']} % ; "
          f"exposition : {b['exposition_pct']} % des séances")
    frais = " ; ".join(f"{float(k):.1%} : {v['rendement_annuel_pct']:.2f} % l'an, Sharpe {v['sharpe']}"
                       for k, v in b["sensibilite_frais"].items())
    print(f"  Frais par ordre : {frais}")
    if b["operations"] < OPERATIONS_MIN:
        print(f"  ⚠️ {b['operations']} opérations : moins de {OPERATIONS_MIN}, ce test ne prouve rien.")
