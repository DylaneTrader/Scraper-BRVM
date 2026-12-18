"""
scraper/saisie_manuelle.py : saisie à la main des états financiers que la lecture automatique n'exploite pas
===========================================================================================================

Dossier ``saisie_manuelle/etats_financiers/`` :

- ``documents.csv`` : les rapports à saisir (un par titre et exercice du rapport), avec les exercices à
  remplir (celui du rapport et sa colonne de l'exercice précédent) et le chemin du PDF ;
- ``<TICKER>/<exercice>_<type>.pdf`` : les PDF, téléchargés depuis brvm.org par le workflow
  « Saisie manuelle : PDF à saisir » (``python scraper/saisie_manuelle.py telecharger``) ;
- ``saisie_etats_financiers.xlsx`` : le classeur à remplir (``python scraper/saisie_manuelle.py classeur``
  le crée ; il n'écrase jamais un classeur existant) ;
- ``controle_saisie.csv`` : écrit à chaque relecture, une ligne par montant saisi, retenu ou écarté, avec le motif.

Lecture (``integrer``, appelée par ``extraction_rapports.relire``) : chaque montant saisi devient une ligne
de ``chiffres.csv`` de type « saisie_manuelle », qui l'emporte sur les lectures automatiques du même chiffre
(brvm-app la classe avant les états financiers lus). Mêmes contrôles de vraisemblance que la lecture
automatique, sinon le montant est écarté et le motif écrit dans ``controle_saisie.csv`` :

- unité connue, montant converti en millions de FCFA sous 10 000 milliards ; devise XOF seulement ;
- chiffre d'affaires (PNB) et résultat net à 2 % près de Sikafinance quand Sikafinance les donne ;
- postes de bilan au plus égaux au total du bilan ;
- banque : crédits, dépôts et capitaux propres dans des proportions plausibles du total du bilan.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path
from typing import Optional

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "saisie_manuelle" / "etats_financiers"
MANIFESTE = DOSSIER / "documents.csv"
CLASSEUR = DOSSIER / "saisie_etats_financiers.xlsx"
CONTROLE = DOSSIER / "controle_saisie.csv"

COLS_MANIFESTE = ["ticker", "societe", "categorie", "exercice_rapport", "exercices_a_saisir", "type",
                  "date_publication", "url", "fichier", "remarque"]

UNITES = {"FCFA": 1e-6, "milliers de FCFA": 1e-3, "millions de FCFA": 1.0, "milliards de FCFA": 1e3}

# (indicateur, libellé de la colonne, catégories concernées)
POSTES: list[tuple[str, str, tuple[str, ...]]] = [
    ("chiffre_affaires", "Chiffre d'affaires", ("entreprise",)),
    ("produit_net_bancaire", "Produit net bancaire (PNB)", ("banque",)),
    ("valeur_ajoutee", "Valeur ajoutée", ("entreprise",)),
    ("excedent_brut_exploitation", "Excédent brut d'exploitation (EBE)", ("entreprise",)),
    ("resultat_brut_exploitation", "Résultat brut d'exploitation (RBE)", ("banque",)),
    ("resultat_exploitation", "Résultat d'exploitation", ("entreprise",)),
    ("resultat_net", "Résultat net", ("entreprise", "banque")),
    ("total_bilan", "Total du bilan", ("entreprise", "banque")),
    ("capitaux_propres", "Capitaux propres", ("entreprise", "banque")),
    ("dettes_financieres", "Dettes financières (total)", ("entreprise",)),
    ("dettes_fin_non_courantes", "dont dettes financières à plus d'un an", ("entreprise",)),
    ("tresorerie_actif", "Trésorerie actif", ("entreprise",)),
    ("tresorerie_passif", "Trésorerie passif", ("entreprise",)),
    ("flux_tresorerie_operationnel", "Flux de trésorerie des activités opérationnelles", ("entreprise",)),
    ("credits_clientele", "Créances sur la clientèle (crédits)", ("banque",)),
    ("depots_clientele", "Dettes à l'égard de la clientèle (dépôts)", ("banque",)),
]
POSTES_DE_BILAN = {"capitaux_propres", "dettes_financieres", "dettes_fin_non_courantes", "tresorerie_actif",
                   "tresorerie_passif", "credits_clientele", "depots_clientele"}
SIGNE_LIBRE = {"resultat_net", "excedent_brut_exploitation", "resultat_brut_exploitation", "resultat_exploitation",
               "flux_tresorerie_operationnel", "valeur_ajoutee", "capitaux_propres"}

ENTETE = (["Ticker", "Société", "Catégorie", "Exercice", "Fichier PDF", "Unité des montants", "Devise"]
          + [lib for _, lib, _ in POSTES] + ["Page(s)", "Commentaire", "Date de publication du rapport",
                                             "URL du rapport"])


# ---------------------------------------------------------------------------
# Manifeste et PDF
# ---------------------------------------------------------------------------
def lire_manifeste(chemin: Path = MANIFESTE) -> list[dict]:
    if not chemin.exists():
        return []
    with chemin.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def telecharger(chemin: Path = MANIFESTE) -> int:
    """Télécharge les PDF du manifeste qui manquent (session polie de ``brvm_common``). Renvoie le nombre."""
    sys.path.insert(0, str(Path(__file__).parent))
    from extraction_rapports import _session_et_journal   # noqa: E402 - réseau seulement ici
    session, log = _session_et_journal()
    n = 0
    for d in lire_manifeste(chemin):
        if not d["url"] or not d["fichier"]:
            continue
        cible = DOSSIER / d["fichier"]
        if cible.exists() and cible.stat().st_size > 0:
            continue
        try:
            rep = session.get(d["url"], timeout=180)
            rep.raise_for_status()
        except Exception as e:  # noqa: BLE001 - un PDF indisponible n'arrête pas les autres
            log.warning("PDF indisponible %s : %s", d["url"], e)
            continue
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_bytes(rep.content)
        n += 1
        log.info("PDF enregistré %s (%d ko)", cible.relative_to(RACINE), len(rep.content) // 1024)
    print(f"{n} PDF téléchargé(s)")
    return n


# ---------------------------------------------------------------------------
# Classeur à remplir
# ---------------------------------------------------------------------------
CONSIGNES = [
    "Saisie des états financiers que la lecture automatique n'exploite pas",
    "",
    "1. Ouvrez le PDF indiqué dans la colonne « Fichier PDF » (dossier saisie_manuelle/etats_financiers).",
    "2. Une ligne par titre et par exercice : la ligne de l'exercice précédent se remplit avec la colonne N-1 "
    "du même rapport.",
    "3. Choisissez l'unité dans le menu (celle du tableau du PDF, souvent les millions de FCFA) et la devise.",
    "4. Recopiez les montants tels qu'ils sont écrits, sans convertir : la conversion en millions de FCFA est "
    "automatique. Une perte ou une charge s'écrit avec le signe moins.",
    "5. Les cases grisées ne concernent pas la catégorie (banque ou entreprise) : laissez-les vides.",
    "6. Laissez vide un poste absent du rapport ; ne mettez jamais 0 pour « inconnu ».",
    "7. Notez la ou les pages lues, et tout ce qui mérite d'être su (comptes consolidés, retraitement...).",
    "8. Enregistrez sous le même nom et poussez le fichier dans le dépôt Scraper-BRVM : la relecture tourne "
    "seule, puis brvm-app reçoit les chiffres à la synchronisation suivante.",
    "",
    "Contrôles à la relecture (les montants écartés sont listés avec leur motif dans controle_saisie.csv) :",
    "- chiffre d'affaires (PNB) et résultat net à 2 % près de Sikafinance quand Sikafinance les donne ;",
    "- postes de bilan au plus égaux au total du bilan ;",
    "- banque : crédits 15 à 95 %, dépôts 30 à 95 %, capitaux propres 2 à 35 % du total du bilan ;",
    "- devise XOF seulement, montant sous 10 000 milliards de FCFA.",
    "",
    "Postes utiles au score de Piotroski :",
    "- entreprise : chiffre d'affaires, valeur ajoutée (ou EBE, ou résultat d'exploitation), résultat net, total du "
    "bilan, capitaux propres, dettes financières (et la part à plus d'un an si le bilan la donne), trésorerie actif "
    "et passif, flux de trésorerie des activités opérationnelles ;",
    "- banque : PNB, résultat brut d'exploitation, résultat net, total du bilan, capitaux propres, créances sur la "
    "clientèle, dettes à l'égard de la clientèle.",
]


def classeur(chemin: Path = CLASSEUR, manifeste: Optional[list[dict]] = None, ecraser: bool = False) -> Path:
    """Crée le classeur à remplir (Times New Roman), une ligne par titre et exercice du manifeste."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    if chemin.exists() and not ecraser:
        return chemin
    docs = lire_manifeste() if manifeste is None else manifeste
    police = Font(name="Times New Roman", size=11)
    gras = Font(name="Times New Roman", size=11, bold=True, color="FFFFFF")
    titre = Font(name="Times New Roman", size=14, bold=True)
    fond_entete = PatternFill("solid", fgColor="003250")
    gris = PatternFill("solid", fgColor="D9D9D9")
    trait = Side(style="thin", color="BFBFBF")
    bord = Border(left=trait, right=trait, top=trait, bottom=trait)

    wb = Workbook()
    c = wb.active
    c.title = "Consignes"
    for i, ligne in enumerate(CONSIGNES, 1):
        cell = c.cell(row=i, column=1, value=ligne)
        cell.font = titre if i == 1 else police
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    c.column_dimensions["A"].width = 140

    s = wb.create_sheet("Saisie")
    for j, lib in enumerate(ENTETE, 1):
        cell = s.cell(row=1, column=j, value=lib)
        cell.font, cell.fill, cell.border = gras, fond_entete, bord
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    s.row_dimensions[1].height = 48
    s.freeze_panes = "F2"
    debut_postes = 8
    fin = debut_postes + len(POSTES)        # colonnes : Page(s), Commentaire, Date de publication, URL
    ligne = 2
    for d in docs:
        for ex in [e for e in str(d["exercices_a_saisir"]).split() if e]:
            valeurs = [d["ticker"], d["societe"], d["categorie"], int(ex), d["fichier"] or "aucun PDF : voir commentaire",
                       "millions de FCFA", "XOF"]
            for j, v in enumerate(valeurs, 1):
                s.cell(row=ligne, column=j, value=v)
            for k, (_, _, cats) in enumerate(POSTES):
                if d["categorie"] not in cats:
                    s.cell(row=ligne, column=debut_postes + k).fill = gris
            s.cell(row=ligne, column=fin + 1, value=d.get("remarque") or None)
            s.cell(row=ligne, column=fin + 2, value=d["date_publication"] or None)
            s.cell(row=ligne, column=fin + 3, value=d["url"] or None)
            for j in range(1, len(ENTETE) + 1):
                cell = s.cell(row=ligne, column=j)
                cell.font, cell.border = police, bord
                if debut_postes <= j < fin:
                    cell.number_format = "#,##0.###"
            ligne += 1
    largeurs = {1: 11, 2: 30, 3: 12, 4: 10, 5: 42, 6: 20, 7: 9, fin + 1: 50, fin + 3: 60}
    for j in range(1, len(ENTETE) + 1):
        s.column_dimensions[get_column_letter(j)].width = largeurs.get(j, 18)

    listes = wb.create_sheet("Listes")
    for i, u in enumerate(UNITES, 1):
        listes.cell(row=i, column=1, value=u).font = police
    for i, dv in enumerate(("XOF", "USD", "EUR"), 1):
        listes.cell(row=i, column=2, value=dv).font = police
    listes.sheet_state = "hidden"
    if ligne > 2:
        v_unite = DataValidation(type="list", formula1=f"=Listes!$A$1:$A${len(UNITES)}", allow_blank=False,
                                 showErrorMessage=True, errorTitle="Unité", error="Choisissez une unité de la liste.")
        v_devise = DataValidation(type="list", formula1="=Listes!$B$1:$B$3", allow_blank=False,
                                  showErrorMessage=True, errorTitle="Devise", error="Choisissez une devise de la liste.")
        v_montant = DataValidation(type="decimal", operator="between", formula1="-1E15", formula2="1E15",
                                   allow_blank=True, showErrorMessage=True, errorTitle="Montant",
                                   error="Saisissez un nombre, sans espace ni texte.")
        s.add_data_validation(v_unite)
        s.add_data_validation(v_devise)
        s.add_data_validation(v_montant)
        v_unite.add(f"F2:F{ligne - 1}")
        v_devise.add(f"G2:G{ligne - 1}")
        v_montant.add(f"{get_column_letter(debut_postes)}2:{get_column_letter(fin - 1)}{ligne - 1}")
    s.auto_filter.ref = f"A1:{get_column_letter(len(ENTETE))}{max(ligne - 1, 1)}"
    wb.active = 1
    chemin.parent.mkdir(parents=True, exist_ok=True)
    wb.save(chemin)
    return chemin


# ---------------------------------------------------------------------------
# Lecture du classeur rempli
# ---------------------------------------------------------------------------
def _nombre(v) -> Optional[float]:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).replace("\u00a0", "").replace("\u202f", "").replace(" ", "").replace(",", ".")
    negatif = t.startswith("(") and t.endswith(")")
    try:
        x = float(t.strip("()"))
    except ValueError:
        return None
    return -x if negatif else x


def lire_classeur(chemin: Path = CLASSEUR) -> list[dict]:
    """Montants saisis : [{ticker, categorie, exercice, indicateur, brut, unite, devise, page, commentaire,
    date_publication, url}] (cases vides ignorées)."""
    if not chemin.exists():
        return []
    from openpyxl import load_workbook
    wb = load_workbook(chemin, data_only=True, read_only=True)
    if "Saisie" not in wb.sheetnames:
        return []
    lignes = list(wb["Saisie"].iter_rows(values_only=True))
    if not lignes:
        return []
    entete = [str(x).strip() if x is not None else "" for x in lignes[0]]
    pos = {lib: i for i, lib in enumerate(entete)}
    out = []
    for r in lignes[1:]:
        def val(lib):
            i = pos.get(lib)
            return r[i] if i is not None and i < len(r) else None
        if not val("Ticker") or val("Exercice") in (None, ""):
            continue
        for indic, lib, _ in POSTES:
            brut = val(lib)
            if brut is None or (isinstance(brut, str) and not brut.strip()):
                continue
            out.append({"ticker": str(val("Ticker")).strip(), "categorie": str(val("Catégorie") or "").strip(),
                        "exercice": int(float(val("Exercice"))), "indicateur": indic, "brut": brut,
                        "unite": str(val("Unité des montants") or "").strip(),
                        "devise": str(val("Devise") or "").strip().upper(),
                        "page": str(val("Page(s)") or "").strip(), "commentaire": str(val("Commentaire") or "").strip(),
                        "date_publication": str(val("Date de publication du rapport") or "").strip()[:10],
                        "url": str(val("URL du rapport") or "").strip()})
    return out


def controler(saisies: list[dict], reference_sika=None) -> list[dict]:
    """Ajoute à chaque saisie ``valeur`` (millions de FCFA ou None) et ``motif`` (vide si retenue)."""
    sys.path.insert(0, str(Path(__file__).parent))
    import extraction_rapports as E   # noqa: E402
    ref_sika = reference_sika or E.reference_sika
    refs: dict = {}
    for s in saisies:
        x = _nombre(s["brut"])
        s["valeur"], s["motif"] = None, ""
        if x is None:
            s["motif"] = "montant illisible"
        elif s["unite"] not in UNITES:
            s["motif"] = f"unité inconnue « {s['unite']} »"
        elif s["devise"] not in ("XOF", "FCFA", "XOF (FCFA)"):
            s["motif"] = f"devise {s['devise']} non convertie"
        else:
            v = x * UNITES[s["unite"]]
            if abs(v) > E.VALEUR_MAX:
                s["motif"] = "plus de 10 000 milliards de FCFA : unité à vérifier"
            elif v < 0 and s["indicateur"] not in SIGNE_LIBRE:
                v = abs(v)          # charges, dettes, trésorerie : la valeur absolue est retenue
                s["valeur"] = round(v, 3)
            else:
                s["valeur"] = round(v, 3)
    # Contrôles par titre et exercice
    groupes: dict = {}
    for s in saisies:
        groupes.setdefault((s["ticker"], s["exercice"]), []).append(s)
    for (ticker, ex), g in groupes.items():
        v = {s["indicateur"]: s["valeur"] for s in g if s["valeur"] is not None}
        if ticker not in refs:
            refs[ticker] = ref_sika(ticker)
        ref = refs[ticker]
        for s in g:
            if s["valeur"] is None:
                continue
            cle = "rn" if s["indicateur"] == "resultat_net" else (
                "ca" if s["indicateur"] in ("chiffre_affaires", "produit_net_bancaire") else None)
            r = ref.get(cle, {}).get(ex) if cle else None
            if r:
                ecart = (s["valeur"] - r) / abs(r) * 100
                s["ecart_pct"] = f"{ecart:.2f}"
                if abs(ecart) > E.TOLERANCE:
                    s["motif"] = f"écart de {ecart:+.1f} % avec Sikafinance ({r:,.0f} MFCFA)".replace(",", " ")
            tb = v.get("total_bilan")
            if not s["motif"] and s["indicateur"] in POSTES_DE_BILAN and tb and abs(s["valeur"]) > abs(tb) * 1.01:
                s["motif"] = "supérieur au total du bilan"
        if all(s.get("categorie") == "banque" for s in g) and v.get("total_bilan"):
            postes = {k: abs(x) for k, x in v.items() if k in ("credits_clientele", "depots_clientele", "capitaux_propres")}
            for poste, (bas, haut) in (("credits_clientele", E.BANQUE_CREDITS), ("depots_clientele", E.BANQUE_DEPOTS),
                                       ("capitaux_propres", E.BANQUE_FONDS_PROPRES)):
                if poste in postes and not bas <= postes[poste] / abs(v["total_bilan"]) <= haut:
                    for s in g:
                        if s["indicateur"] in (poste, "total_bilan") and not s["motif"]:
                            s["motif"] = f"{poste} hors de {bas:.0%} à {haut:.0%} du total du bilan"
    for s in saisies:
        if s["motif"]:
            s["valeur"] = None
    return saisies


def integrer(chiffres: list[dict], chemin: Path = CLASSEUR, controle: Optional[Path] = CONTROLE,
             reference_sika=None) -> list[dict]:
    """Ajoute à ``chiffres`` les montants saisis et retenus (type « saisie_manuelle ») ; une lecture
    automatique du même chiffre dans le même rapport est remplacée. Écrit ``controle_saisie.csv``."""
    saisies = controler(lire_classeur(chemin), reference_sika)
    if controle is not None and (saisies or controle.exists()):
        controle.parent.mkdir(parents=True, exist_ok=True)
        with controle.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ticker", "exercice", "indicateur", "montant_saisi", "unite", "valeur_mfcfa", "statut", "motif"])
            for s in saisies:
                w.writerow([s["ticker"], s["exercice"], s["indicateur"], s["brut"], s["unite"],
                            "" if s["valeur"] is None else s["valeur"], "retenu" if s["valeur"] is not None else "écarté",
                            s["motif"]])
    retenues = [s for s in saisies if s["valeur"] is not None]
    if not retenues:
        return chiffres
    cles = {(s["url"], str(s["exercice"]), s["indicateur"]) for s in retenues if s["url"]}
    garde = [c for c in chiffres if (c["url"], str(c["exercice"]), c["indicateur"]) not in cles]
    for s in retenues:
        if not s["url"]:      # rapport trouvé hors de brvm.org sans adresse : la saisie est sa propre source
            s["url"] = f"saisie_manuelle/etats_financiers/{s['ticker']}/{s['exercice']}"
        libelle = "Saisie manuelle" + (f" : {s['commentaire']}" if s["commentaire"] else "")
        garde.append({"ticker": s["ticker"], "exercice": s["exercice"], "periode": "A", "indicateur": s["indicateur"],
                      "valeur": s["valeur"], "valeur_source": _nombre(s["brut"]),
                      "unite_source": s["unite"].replace(" de FCFA", "").lower() if s["unite"] != "FCFA" else "fcfa",
                      "controle": "saisie_manuelle", "ecart_pct": s.get("ecart_pct", ""), "type": "saisie_manuelle",
                      "statut": "", "date_publication": s["date_publication"], "page": s["page"],
                      "libelle": libelle[:160], "url": s["url"]})
    return garde


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "telecharger":
        telecharger()
    elif action == "classeur":
        print(classeur(ecraser="--ecraser" in sys.argv))
    else:
        print("usage : python scraper/saisie_manuelle.py telecharger | classeur [--ecraser]")
