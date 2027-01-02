"""Exporte les données de marché publiques, traitées, pour le paquet Python ``brvm-py``.

    python pipeline/export_brvm_py.py <dossier de sortie>

Le dossier de sortie devient la branche ``donnees`` du dépôt public DylaneTrader/brvm-py, que le
paquet lit par HTTP. Seules les données de marché sont exportées, par liste blanche : jamais les
comptes, portefeuilles, stratégies, tickets ni réglages des membres.

Données traitées par la règle commune du dépôt (``lecture_donnees``) :

- cours des actions au nominal le plus récent (divisions du nominal, ``operations_titres``) ;
- dividendes par action au nominal des cours, net d'IRVM pour les deux profils fiscaux, contrôlés
  contre les cours (``dividendes_controles`` : colonne ``retenu``) ;
- sociétés : nombre de titres au nominal des cours, nombres lus (flottant, valorisation),
  capitalisation au dernier cours ;
- fondamentaux par exercice, en nombres ; le PER publié est écarté (calculé par la source au cours
  du jour de la collecte, il n'est pas daté) ;
- composition des indices : poids quotidien de chaque action dans la capitalisation de la cote
  (cours de clôture au nominal le plus récent, dernier cours connu reporté, multiplié par le nombre
  de titres), contrôlée contre l'indice CAPIBRVM et contre les rendements des indices publiés ;
- rapports des sociétés (``data/rapports_societes``) : le catalogue des PDF publiés sur brvm.org, avec
  leurs liens, et les chiffres lus dans ces PDF, réduits aux lignes fiables (voir ``table_chiffres``).

Format : CSV UTF-8, séparateur virgule, point décimal, dates ISO ; ``meta.json`` décrit l'export.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
import fiscalite as F  # noqa: E402
import lecture_donnees as L  # noqa: E402
import operations_titres as OT  # noqa: E402
from typographie import sans_cadratin  # noqa: E402

VERSION_FORMAT = 1
PAYS = {"bf": "Burkina Faso", "bj": "Bénin", "ci": "Côte d'Ivoire", "gw": "Guinée-Bissau",
        "ml": "Mali", "ne": "Niger", "sn": "Sénégal", "tg": "Togo"}
COURS = {"Ouverture": "ouverture", "Plus_Haut": "plus_haut", "Plus_Bas": "plus_bas", "Cloture": "cloture",
         "Volume_Titres": "volume_titres", "Volume_FCFA": "volume_fcfa", "Variation_Pct": "variation_pct"}
FONDAMENTAUX = {"Chiffre d'affaires": "chiffre_affaires_mfcfa", "Croissance CA": "croissance_ca_pct",
                "Résultat net": "resultat_net_mfcfa", "Croissance RN": "croissance_rn_pct",
                "BNPA": "bnpa_fcfa", "Dividende": "dividende_fcfa"}
SOURCES = ["https://www.sikafinance.com", "https://www.brvm.org"]
# Indices publiés dont la composition se déduit des fiches : toute la cote, ou un secteur
INDICES_COMPOSITION = {"BRVMC": None, "BRVM_CB": "Consommation De Base", "BRVM_CD": "Consommation Discretionnaire",
                       "BRVM_EN": "Energie", "BRVM_IN": "Industriels", "BRVM_SF": "Services Financiers",
                       "BRVM_TEL": "Telecommunications"}
CONTROLE_DEPUIS = "2024-01-01"
RAPPORTS = BASE_DIR / "data" / "rapports_societes"
UNITES_FIABLES = {"fcfa", "milliers", "millions", "milliards"}   # annoncée par le document ou calée à 2 %
TOLERANCE_DOUBLON = 0.01                                          # écart relatif entre deux lectures
MONTANT_MIN_MFCFA = 1.0     # sous 1 million de FCFA, un poste d'une société cotée trahit une unité mal lue
COLS_RAPPORTS = ["ticker", "exercice", "periode", "type", "statut", "date_publication", "titre", "nature",
                 "pages", "chiffres_lus", "url"]
COLS_CHIFFRES = ["ticker", "exercice", "periode", "indicateur", "valeur_mfcfa", "controle", "ecart_pct",
                 "unite_source", "type", "statut", "date_publication", "page", "libelle", "lectures", "url"]


def nombre(texte) -> float:
    """'31 111 110', '43,35%', '4 200 000 MFCFA' -> float ; NaN si vide ou illisible."""
    if texte is None or (isinstance(texte, float) and np.isnan(texte)):
        return np.nan
    t = re.sub(r"[\s  %]|MFCFA|FCFA", "", str(texte)).replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return np.nan


def texte(valeur) -> str:
    return sans_cadratin(" ".join(str(valeur).split())) if valeur not in (None, "") else ""


def _ecrire(df: pd.DataFrame, chemin: Path, index: bool = False) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(chemin, index=index, encoding="utf-8", date_format="%Y-%m-%d", lineterminator="\n")


def _cours(df: pd.DataFrame) -> pd.DataFrame:
    out = df[[c for c in COURS if c in df.columns]].rename(columns=COURS)
    out.index.name = "date"
    return out


def exporter_cours(sortie: Path) -> tuple[dict, dict]:
    actions, indices = {}, {}
    for t in L.tickers():
        df = _cours(L.action(t))
        _ecrire(df, sortie / "actions" / f"{t}.csv", index=True)
        actions[t] = {"premiere_seance": f"{df.index.min():%Y-%m-%d}", "derniere_seance": f"{df.index.max():%Y-%m-%d}",
                      "seances": int(len(df))}
    for code in L.codes_indices():
        df = _cours(L.indice(code)).drop(columns=["volume_titres", "volume_fcfa"], errors="ignore")
        _ecrire(df, sortie / "indices" / f"{code}.csv", index=True)
        info = L._json(L.INDICES / f"{code}_info.json")
        indices[code] = {"nom": texte(info.get("Name")) or code, "isin": info.get("ISIN") or "",
                         "premiere_seance": f"{df.index.min():%Y-%m-%d}", "derniere_seance": f"{df.index.max():%Y-%m-%d}"}
    return actions, indices


def table_dividendes() -> pd.DataFrame:
    """Tous les dividendes connus, montants par action au nominal des cours, avec le contrôle de ``lecture_donnees``."""
    d = L.dividendes()                                   # net au taux du particulier (profil par défaut)
    a = OT.ajuster_dividendes(d)
    rapport = (d["Montant_Net_FCFA"] / a["Montant_Net_FCFA"]).where(a["Montant_Net_FCFA"] > 0).fillna(1.0)
    brut = pd.to_numeric(a["Montant_Brut_FCFA"], errors="coerce")
    net_publie = pd.to_numeric(a["Montant_Net_FCFA"], errors="coerce")
    # dividende exceptionnel publié brut : 17 % (particulier) et 15 % (personne morale)
    exc = a["Nature_Montant"].fillna("").eq(F.NATURE_EXCEPTIONNEL)
    taux_ligne = {p: pd.Series(F.TAUX_DEFAUT[p], index=a.index).where(~exc, F.TAUX_EXCEPTIONNEL[p])
                  for p in ("particulier", "institutionnel")}
    out = pd.DataFrame({
        "ticker": a["Ticker"],
        "nom": a["Nom_Canonique"].map(texte),
        "exercice": pd.to_numeric(a["Exercice"], errors="coerce").astype("Int64"),
        "date_detachement": a["Date_Detachement"],
        "detachement_estime": a["Detachement_Estime"],
        "date_paiement": a["Date_Paiement"],
        "nature_montant": a["Nature_Montant"],
        "montant_brut_fcfa": brut.round(4),
        "montant_net_particulier_fcfa": net_publie.where(brut.isna(), brut * (1 - taux_ligne["particulier"] / 100)).round(4),
        "montant_net_institutionnel_fcfa": net_publie.where(brut.isna(),
                                                            brut * (1 - taux_ligne["institutionnel"] / 100)).round(4),
        "montant_publie_fcfa": pd.to_numeric(a["Montant_Publie_FCFA"], errors="coerce"),
        "rapport_division": (pd.to_numeric(a["Rapport_Division"], errors="coerce").fillna(1.0) * rapport).round(6),
        "avis_url": a["Avis_URL"].fillna(""),
        "sources": a["Sources"].fillna(""),
    })
    c = L.dividendes_controles()[["Ticker", "Exercice", "Date_Detachement", "Nature_Montant", "part_du_cours",
                                  "baisse_du_jour", "date_baisse", "retenu"]]
    c = c.rename(columns={"Ticker": "ticker", "Exercice": "exercice", "Date_Detachement": "date_detachement",
                          "Nature_Montant": "nature_montant"})
    c["exercice"] = pd.to_numeric(c["exercice"], errors="coerce").astype("Int64")
    out = out.merge(c, on=["ticker", "exercice", "date_detachement", "nature_montant"], how="left")
    out["part_du_cours"] = out["part_du_cours"].round(6)
    out["baisse_du_jour"] = out["baisse_du_jour"].round(6)
    out["retenu"] = out["retenu"].fillna(False).astype(bool)
    return out.sort_values(["date_detachement", "ticker"], na_position="last").reset_index(drop=True)


def table_societes() -> pd.DataFrame:
    lignes = []
    for chemin in sorted((L.DATA / "societes").glob("*_societe.json")):
        f = L._json(chemin)
        t = f.get("ticker") or OT.ticker_du_fichier(chemin)
        titres = nombre(f.get("Nombre_Titres") or f.get("Nombre_Actions"))
        titres = OT.titres(t, titres) if np.isfinite(titres) else titres
        cours = L.action(t)["Cloture"] if t in L.tickers() else pd.Series(dtype=float)
        dernier = float(cours.iloc[-1]) if len(cours) else np.nan
        lignes.append({
            "ticker": t, "code": t.split(".")[0], "pays": PAYS.get(t.split(".")[-1].lower(), ""),
            "nom": texte(f.get("Nom")) or t, "isin": f.get("ISIN") or "",
            "secteur": texte(f.get("Secteur")).replace("BRVM - ", "").title(),
            "nombre_titres": titres, "flottant_pct": nombre(f.get("Flottant_Pct") or f.get("Flottant")),
            "dernier_cours": dernier,
            "date_dernier_cours": f"{cours.index[-1]:%Y-%m-%d}" if len(cours) else "",
            "capitalisation_fcfa": dernier * titres if np.isfinite(dernier) and np.isfinite(titres) else np.nan,
            "cotee": t in L.tickers(),
            "description": texte(f.get("La société")), "adresse": texte(f.get("Adresse")),
            "telephone": texte(f.get("Téléphone")), "dirigeants": texte(f.get("Dirigeants")),
            "source": f"https://www.sikafinance.com/marches/societe/{t}",
        })
    out = pd.DataFrame(lignes)
    out["nombre_titres"] = out["nombre_titres"].round().astype("Int64")
    return out


def table_fondamentaux() -> pd.DataFrame:
    lignes = {}
    for chemin in sorted((L.DATA / "fondamentaux").glob("*_fondamentaux.json")):
        j = L._json(chemin)
        for metrique, valeurs in (j.get("metrics") or {}).items():
            if metrique not in FONDAMENTAUX:
                continue
            for annee, v in valeurs.items():
                cle = (j["ticker"], int(annee))
                lignes.setdefault(cle, {"ticker": j["ticker"], "exercice": int(annee)})[FONDAMENTAUX[metrique]] = nombre(v)
    out = pd.DataFrame(list(lignes.values()))
    return out.reindex(columns=["ticker", "exercice", *FONDAMENTAUX.values()]).sort_values(["ticker", "exercice"])


def table_composition(societes: pd.DataFrame) -> pd.DataFrame:
    """Poids de chaque action dans la capitalisation de la cote, une ligne par séance (somme à 1).

    Capitalisation = dernier cours de clôture connu (au nominal le plus récent) x nombre de titres de
    la fiche (au même nominal). Un titre n'entre qu'à sa première cotation. Le poids dans un indice
    sectoriel s'obtient en renormalisant les titres du secteur."""
    titres = societes.set_index("ticker")["nombre_titres"].astype(float)
    cours = pd.DataFrame({t: L.action(t)["Cloture"] for t in L.tickers() if pd.notna(titres.get(t))}).sort_index()
    cap = cours.ffill() * titres[cours.columns]
    poids = cap.div(cap.sum(axis=1), axis=0).dropna(how="all")
    poids.index.name = "date"
    return poids.round(8)


def controle_composition(poids: pd.DataFrame, societes: pd.DataFrame) -> dict:
    """Ecarts entre la composition et les indices publiés, depuis ``CONTROLE_DEPUIS`` :

    - capitalisation reconstituée contre CAPIBRVM (écart médian en %) ;
    - pour chaque indice, rendement du jour recalculé avec les poids de la veille contre le rendement
      publié (écart médian en points de base et corrélation)."""
    titres = societes.set_index("ticker")["nombre_titres"].astype(float)
    cours = pd.DataFrame({t: L.action(t)["Cloture"] for t in poids.columns}).sort_index().ffill()
    cap = (cours * titres[poids.columns]).sum(axis=1)
    capi = L.indice("CAPIBRVM")["Cloture"] * 1e6
    ecart = ((cap / capi - 1) * 100).dropna().loc[CONTROLE_DEPUIS:]
    rend = cours.pct_change()
    secteur = societes.set_index("ticker")["secteur"]
    indices = {}
    for code, sect in INDICES_COMPOSITION.items():
        membres = [t for t in poids.columns if sect is None or secteur.get(t) == sect]
        w = poids[membres].div(poids[membres].sum(axis=1), axis=0).shift(1)
        calcule = (w * rend[membres]).sum(axis=1)
        publie = L.indice(code)["Cloture"].pct_change().loc[CONTROLE_DEPUIS:]
        x = pd.concat([calcule, publie], axis=1, join="inner").dropna()
        indices[code] = {"titres": len(membres), "seances": int(len(x)),
                         "ecart_median_pb": round(float((x.iloc[:, 0] - x.iloc[:, 1]).abs().median() * 1e4), 2),
                         "correlation": round(float(x.iloc[:, 0].corr(x.iloc[:, 1])), 4)}
    return {"depuis": CONTROLE_DEPUIS, "ecart_capibrvm_median_pct": round(float(ecart.abs().median()), 3),
            "indices": indices}


def table_rapports() -> pd.DataFrame:
    """Catalogue des rapports publiés sur brvm.org (un PDF par ligne), avec la nature du PDF (texte ou
    scan), son nombre de pages et le nombre de chiffres retenus dans ``chiffres_rapports.csv``."""
    cat = pd.read_csv(RAPPORTS / "catalogue.csv", dtype=str, keep_default_na=False)
    docs = pd.read_csv(RAPPORTS / "documents.csv", dtype=str, keep_default_na=False)[["url", "nature", "pages"]]
    out = cat.merge(docs.drop_duplicates("url"), on="url", how="left")
    out["titre"] = out["titre"].map(texte)
    out["exercice"] = pd.to_numeric(out["exercice"], errors="coerce").astype("Int64")
    out["pages"] = pd.to_numeric(out["pages"], errors="coerce").astype("Int64")
    lus = table_chiffres()["url"].value_counts()
    out["chiffres_lus"] = out["url"].map(lus).fillna(0).astype(int)
    out = out.drop_duplicates("url").sort_values(["ticker", "exercice", "periode", "date_publication", "url"],
                                                  na_position="first")
    return out.reindex(columns=COLS_RAPPORTS).reset_index(drop=True)


def _une_lecture(g: pd.DataFrame) -> Optional[pd.Series]:
    """La lecture gardée pour un indicateur d'une période : la concordante s'il y en a ; rien si les
    lectures restantes divergent de plus de 1 % ; sinon celle du document audité, puis le plus récent."""
    if (g["controle"] == "concordant").any():
        g = g[g["controle"] == "concordant"]
    v = g["valeur"]
    if v.max() - v.min() > TOLERANCE_DOUBLON * max(v.abs().max(), 1e-9):
        return None
    g = g.assign(_audite=g["statut"] == "audite").sort_values(["_audite", "date_publication", "url"])
    ligne = g.iloc[-1].copy()
    ligne["lectures"] = g["url"].nunique()
    return ligne


def table_chiffres() -> pd.DataFrame:
    """Chiffres lus dans les rapports des sociétés, en millions de FCFA, réduits aux lignes fiables :

    - contrôle « concordant » (comptes annuels égaux à 2 % près à ceux de Sikafinance) ou
      « non_controle » (indicateur sans référence) ; sont écartés les écarts, les colonnes supposées,
      les unités inconnues et les montants en devise étrangère (Ecobank Transnational, en dollars) ;
    - unité annoncée par le document ou calée sur Sikafinance ; l'unité estimée par ordre de
      grandeur est écartée ;
    - aucun chiffre d'un document dont un autre chiffre est en écart avec Sikafinance ;
    - aucun montant de moins de 1 million de FCFA en valeur absolue (zéro compris) : sur une société
      cotée, c'est le signe d'une unité mal lue (milliards pris pour des FCFA) ;
    - une valeur par société, exercice, période et indicateur : quand plusieurs documents la donnent,
      la lecture concordante l'emporte, puis celle du document audité, puis la plus récente ; si les
      lectures divergent de plus de 1 %, l'indicateur est écarté.
    """
    c = pd.read_csv(RAPPORTS / "chiffres.csv", dtype={"statut": str, "date_publication": str})
    c["statut"] = c["statut"].fillna("")
    c["date_publication"] = c["date_publication"].fillna("")
    unite = c["unite_source"].fillna("").str.replace(r"\s*\(deduite\)$", "", regex=True)
    douteux = set(c.loc[c["controle"] == "ecart", "url"])
    f = c[c["controle"].isin(["concordant", "non_controle"]) & unite.isin(UNITES_FIABLES)
          & ~c["url"].isin(douteux) & (c["valeur"].abs() >= MONTANT_MIN_MFCFA)]
    lignes = [l for _, g in f.groupby(["ticker", "exercice", "periode", "indicateur"], sort=False)
              if (l := _une_lecture(g)) is not None]
    out = pd.DataFrame(lignes, columns=[*c.columns, "lectures"]) if lignes else pd.DataFrame(columns=COLS_CHIFFRES)
    out = out.rename(columns={"valeur": "valeur_mfcfa"})
    out["libelle"] = out["libelle"].map(texte)
    out["exercice"] = out["exercice"].astype(int)
    out["page"] = pd.to_numeric(out["page"], errors="coerce").astype("Int64")
    out["lectures"] = out["lectures"].astype(int)
    return out.reindex(columns=COLS_CHIFFRES).sort_values(
        ["ticker", "exercice", "periode", "indicateur"]).reset_index(drop=True)


def exporter(sortie: Path) -> dict:
    sortie = Path(sortie)
    for sous in ("actions", "indices"):                  # un titre radié ne laisse pas de fichier périmé
        shutil.rmtree(sortie / sous, ignore_errors=True)
    actions, indices = exporter_cours(sortie)
    dividendes = table_dividendes()
    _ecrire(dividendes, sortie / "dividendes.csv")
    societes = table_societes()
    _ecrire(societes, sortie / "societes.csv")
    composition = table_composition(societes)
    _ecrire(composition, sortie / "composition.csv", index=True)
    _ecrire(table_fondamentaux(), sortie / "fondamentaux.csv")
    rapports, chiffres = table_rapports(), table_chiffres()
    _ecrire(rapports, sortie / "rapports.csv")
    _ecrire(chiffres, sortie / "chiffres_rapports.csv")
    en_cours = L.seance_en_cours()
    releve = L.heure_releve()
    meta = {
        "version_format": VERSION_FORMAT,
        "exporte_le": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
        "releve_cours": f"{releve:%Y-%m-%dT%H:%M:%SZ}" if releve is not None else None,
        "derniere_seance": f"{L.seances().max():%Y-%m-%d}",
        "derniere_seance_close": en_cours is None,
        "taux_irvm_pct": F.TAUX_DEFAUT,
        "operations_titres": [{"ticker": op.ticker, "date": f"{op.date:%Y-%m-%d}", "rapport": op.rapport,
                               "premiere_seance": f"{debut:%Y-%m-%d}", "source": op.source} for op, debut in OT.actives()],
        "actions": actions,
        "indices": indices,
        "dividendes": {"lignes": int(len(dividendes)), "retenus": int(dividendes["retenu"].sum())},
        "composition": {"premiere_seance": f"{composition.index.min():%Y-%m-%d}",
                        "derniere_seance": f"{composition.index.max():%Y-%m-%d}", "titres": int(composition.shape[1]),
                        "secteurs_indices": {k: v for k, v in INDICES_COMPOSITION.items() if v},
                        "controle": controle_composition(composition, societes)},
        "rapports": {"documents": int(len(rapports)), "societes": int(rapports["ticker"].nunique()),
                     "chiffres": int(len(chiffres)), "societes_chiffrees": int(chiffres["ticker"].nunique()),
                     "unite_chiffres": "millions de FCFA"},
        "sources": SOURCES,
    }
    (sortie / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta


if __name__ == "__main__":
    # « --help » ou « -h » pris pour un dossier de sortie avait créé un dossier --help/ à la racine du dépôt.
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    m = exporter(Path(sys.argv[1]))
    print(f"{len(m['actions'])} actions, {len(m['indices'])} indices, {m['dividendes']['lignes']} dividendes "
          f"(retenus : {m['dividendes']['retenus']}), {m['rapports']['documents']} rapports, "
          f"{m['rapports']['chiffres']} chiffres, dernière séance {m['derniere_seance']}")
