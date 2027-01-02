#!/usr/bin/env python3
"""Veille quotidienne des pannes silencieuses dans les dépôts de DylaneTrader.

Pour chaque dépôt surveillé, le script contrôle :
  1. chaque workflow actif : le dernier passage terminé sur la branche principale
     (passages annulés ou sautés exclus) ne doit pas être en échec ;
  2. chaque workflow planifié : il doit avoir réussi au moins une fois dans un délai
     tiré de son cron (budget Actions épuisé, workflow désactivé, cron qui ne part plus) ;
  3. les données : la dernière séance chargée doit être la séance attendue
     (calendrier BRVM ou américain, jours fériés dans jours_feries.json), ou un
     fichier doit avoir moins de N jours ;
  4. la base Supabase des membres, si SUPABASE_URL et SUPABASE_SERVICE_KEY sont fournis
     (veille de brvm-app) : une lecture d'une ligne, qui suffit aussi à empêcher Supabase
     de mettre en pause un projet gratuit resté 7 jours sans requête ;
  5. l'activité : GitHub désactive les workflows planifiés d'un dépôt sans commit
     depuis 60 jours ; le script prévient à partir de 45 jours.

Les problèmes sont rassemblés dans une seule issue du dépôt qui héberge la veille,
assignée au propriétaire et qui le mentionne : elle est ouverte, mise à jour (un
commentaire seulement quand la liste des problèmes change) puis fermée quand tout
est rentré dans l'ordre. Le passage lui-même ne se met en échec que si la veille ne
peut pas travailler (API injoignable, erreur du script), pour ne pas envoyer un
courriel d'échec chaque jour tant qu'un problème connu dure.

Bibliothèque standard uniquement : le script tourne aussi bien dans un dépôt public
que dans un dépôt privé qui le télécharge, sans rien installer.

Usage :
    python veille_pannes.py --depot DylaneTrader/Scraper-BRVM --depot ... \
        --issue-dans DylaneTrader/Scraper-BRVM [--sec]
    --sec : affiche le rapport sans toucher aux issues.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

API = "https://api.github.com"
PROPRIETAIRE = "DylaneTrader"
ETIQUETTE = "veille-pannes"
TITRE_ISSUE = "Veille des pannes silencieuses"
FICHIER_VEILLE = "veille-pannes.yml"  # le workflow de la veille ne se contrôle pas lui-même
JOURS_INACTIVITE_ALERTE = 45
CONCLUSIONS_ECHEC = {"failure", "timed_out", "startup_failure", "action_required"}
CONCLUSIONS_NEUTRES = {"cancelled", "skipped", "neutral", "stale"}

# Contrôles de fraîcheur des données, par dépôt.
#   seance : la dernière date du fichier doit être la dernière séance attendue.
#   age    : la dernière date du fichier doit dater de moins de jours_max jours.
#   a_venir: le fichier doit contenir au moins une date à venir (aujourd'hui compris).
#   qualite: statut.json écrit par pipeline/controle_qualite.py ne doit pas être « ko »
#            (absent : rien à signaler, le contrôle n'a pas encore tourné).
CONTROLES_DONNEES: dict[str, list[dict]] = {
    "DylaneTrader/Scraper-BRVM": [
        {"type": "seance", "calendrier": "brvm", "fichier": "data/indices/BRVMC_historique.csv",
         "nom": "Cours BRVM relevés (indice BRVM Composite)"},
        {"type": "qualite", "fichier": "data/qualite/statut.json",
         "nom": "Contrôle qualité des cours BRVM"},
    ],
    "DylaneTrader/brvm-app": [
        {"type": "seance", "calendrier": "brvm", "fichier": "data/indices/BRVMC_historique.csv",
         "nom": "Cours BRVM synchronisés dans l'app (Alpha Baobab s'en sert)"},
    ],
    "DylaneTrader/Scraper-UMOA-Titres": [
        {"type": "age", "jours_max": 14, "colonne": "Date",
         "fichier": "data/umoa_titres/courbes_taux/historique/courbes_taux_historique.csv",
         "nom": "Courbes de taux UMOA-Titres (relevé navigateur hebdomadaire)"},
        {"type": "a_venir", "colonne": "Date",
         "fichier": "data/umoa_titres/calendrier_emissions/calendrier_emissions.csv",
         "nom": "Calendrier des émissions UMOA-Titres (relevé navigateur)"},
    ],
    "DylaneTrader/Scraper-FinanceMatrix": [
        {"type": "seance", "calendrier": "us", "fichier": "data/indices/DJI_historique.csv",
         "nom": "Cours américains collectés (Dow Jones)"},
        {"type": "qualite", "fichier": "data/qualite/statut.json",
         "nom": "Contrôle qualité des cours américains"},
    ],
    "DylaneTrader/FinanceMatrix": [
        {"type": "seance", "calendrier": "us", "fichier": "data/indices/DJI_historique.csv",
         "nom": "Cours américains synchronisés (Dow Jones)"},
    ],
}

# Heure (UTC) du lendemain à partir de laquelle la séance de la veille doit être chargée.
# BRVM : clôture 15 h UTC, scraping 15 h 47 (souvent lancé en retard par GitHub), synchro
# de brvm-app jusqu'à 23 h 15. États-Unis : clôture 21 h UTC, collecte vers 2 h UTC.
HEURE_LIMITE = {"brvm": 6, "us": 6}


class ErreurVeille(Exception):
    pass


# ---------------------------------------------------------------- accès à l'API GitHub
class GitHub:
    def __init__(self, jeton: str | None):
        self.jeton = jeton

    def requete(self, methode: str, chemin: str, corps: dict | None = None,
                brut: bool = False, tolerer_404: bool = False):
        url = chemin if chemin.startswith("http") else API + chemin
        entetes = {
            "Accept": "application/vnd.github.raw" if brut else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "veille-pannes",
        }
        if self.jeton:
            entetes["Authorization"] = f"Bearer {self.jeton}"
        donnees = json.dumps(corps).encode() if corps is not None else None
        if donnees is not None:
            entetes["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=donnees, headers=entetes, method=methode)
        try:
            with urllib.request.urlopen(req, timeout=60) as rep:
                contenu = rep.read()
        except urllib.error.HTTPError as e:
            if tolerer_404 and e.code == 404:
                return None
            detail = e.read().decode(errors="replace")[:300]
            raise ErreurVeille(f"{methode} {chemin} : HTTP {e.code} {detail}") from e
        except urllib.error.URLError as e:
            raise ErreurVeille(f"{methode} {chemin} : {e.reason}") from e
        if brut:
            return contenu.decode("utf-8-sig", errors="replace")
        return json.loads(contenu) if contenu else None

    def get(self, chemin: str, **params):
        if params:
            chemin += ("&" if "?" in chemin else "?") + urllib.parse.urlencode(params)
        return self.requete("GET", chemin)


# ---------------------------------------------------------------- dates et calendriers
def lire_jours_feries() -> dict[str, set[date]]:
    fichier = Path(__file__).with_name("jours_feries.json")
    brut = json.loads(fichier.read_text(encoding="utf-8"))
    feries: dict[str, set[date]] = {}
    for calendrier, jours in brut.items():
        if calendrier.startswith("_"):
            continue
        feries[calendrier] = {date.fromisoformat(j) for j in jours}
    return feries


def seance_attendue(calendrier: str, maintenant: datetime, feries: dict[str, set[date]]) -> date:
    """Dernier jour ouvré D dont la séance doit être chargée à l'instant `maintenant`."""
    jour = maintenant.date()
    if maintenant.hour < HEURE_LIMITE[calendrier]:
        jour -= timedelta(days=1)
    jour -= timedelta(days=1)  # la séance de D est attendue le lendemain matin
    fermes = feries.get(calendrier, set())
    while jour.weekday() > 4 or jour in fermes:
        jour -= timedelta(days=1)
    return jour


MOTIF_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def derniere_date(texte: str, colonne: str | None) -> date | None:
    lignes = texte.splitlines()
    if not lignes:
        return None
    entete = lignes[0]
    sep = ";" if entete.count(";") > entete.count(",") else ","
    index = 0
    if colonne:
        noms = [n.strip().strip('"') for n in entete.split(sep)]
        if colonne in noms:
            index = noms.index(colonne)
    plus_recente = None
    for ligne in lignes[1:]:
        champs = ligne.split(sep)
        if len(champs) <= index:
            continue
        m = MOTIF_DATE.search(champs[index])
        if not m:
            continue
        try:
            d = date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            continue
        if plus_recente is None or d > plus_recente:
            plus_recente = d
    return plus_recente


def fr(d: date | datetime) -> str:
    return d.strftime("%d/%m/%Y")


def parse_iso(texte: str) -> datetime:
    return datetime.strptime(texte[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- lecture des crons
MOTIF_CRON = re.compile(r"""^\s*-\s*cron:\s*["']?([^"'#]+?)["']?\s*(?:#.*)?$""", re.M)


def jours_entre_passages(contenu_workflow: str) -> int | None:
    """Délai (jours) au-delà duquel un workflow planifié sans réussite est suspect."""
    crons = MOTIF_CRON.findall(contenu_workflow)
    if not crons:
        return None
    delais = []
    for cron in crons:
        champs = cron.split()
        if len(champs) != 5:
            continue
        _, _, jour_mois, _, jour_semaine = champs
        if jour_mois != "*":
            delais.append(35)
        elif jour_semaine == "*":
            delais.append(2)
        else:
            delais.append(4 if nb_jours_semaine(jour_semaine) >= 4 else 9)
    return (min(delais) + 1) if delais else None


def nb_jours_semaine(champ: str) -> int:
    jours = set()
    for morceau in champ.split(","):
        if "-" in morceau:
            a, b = morceau.split("-", 1)
            if a.isdigit() and b.isdigit():
                jours.update(range(int(a), int(b) + 1))
        elif morceau.isdigit():
            jours.add(int(morceau))
        else:
            return 7
    return len(jours)


# ---------------------------------------------------------------- contrôles
class Probleme:
    def __init__(self, depot: str, sujet: str, cle: str, texte: str, conseil: str = ""):
        self.depot, self.sujet, self.cle, self.texte, self.conseil = depot, sujet, cle, texte, conseil

    @property
    def signature(self) -> str:
        return f"{self.depot}|{self.cle}"

    def en_markdown(self) -> str:
        nom = self.depot.split("/", 1)[1]
        ligne = f"- **{nom}, {self.sujet}** : {self.texte}"
        if self.conseil:
            ligne += f" {self.conseil}"
        return ligne


def controler_workflows(gh: GitHub, depot: str, info: dict, maintenant: datetime) -> list[Probleme]:
    problemes: list[Probleme] = []
    branche = info["default_branch"]
    workflows = gh.get(f"/repos/{depot}/actions/workflows", per_page=100)["workflows"]
    for wf in workflows:
        chemin = wf["path"]
        if not chemin.startswith(".github/workflows/") or chemin.endswith(FICHIER_VEILLE):
            continue
        nom = wf["name"]
        if wf["state"] == "disabled_inactivity":
            problemes.append(Probleme(depot, nom, f"{chemin}|inactif",
                "GitHub a désactivé ce workflow faute d'activité dans le dépôt.",
                "Il se réactive dans l'onglet Actions (Enable workflow)."))
            continue
        if wf["state"] != "active":
            continue  # désactivé à la main : choix assumé

        passages = gh.get(f"/repos/{depot}/actions/workflows/{wf['id']}/runs",
                          branch=branche, status="completed", per_page=15)["workflow_runs"]
        passages = [p for p in passages if p["event"] not in ("pull_request", "pull_request_target")]
        dernier = next((p for p in passages if p["conclusion"] not in CONCLUSIONS_NEUTRES), None)
        if dernier and dernier["conclusion"] in CONCLUSIONS_ECHEC:
            quand = parse_iso(dernier["created_at"])
            depuis = sum(1 for p in passages if p["conclusion"] in CONCLUSIONS_ECHEC
                         and parse_iso(p["created_at"]) >= quand - timedelta(days=60))
            texte = (f"le dernier passage sur {branche} a échoué le {fr(quand)} "
                     f"([voir le passage]({dernier['html_url']})).")
            if depuis > 1:
                texte = texte[:-1] + f", {depuis} échecs parmi les derniers passages."
            problemes.append(Probleme(depot, nom, f"{chemin}|echec", texte))
            continue

        contenu = gh.requete("GET", f"/repos/{depot}/contents/{urllib.parse.quote(chemin)}"
                             f"?ref={branche}", brut=True, tolerer_404=True) or ""
        delai = jours_entre_passages(contenu)
        if delai is None:
            continue
        cree = parse_iso(wf["created_at"])
        reussis = gh.get(f"/repos/{depot}/actions/workflows/{wf['id']}/runs",
                         branch=branche, status="success", per_page=1)["workflow_runs"]
        reference = parse_iso(reussis[0]["created_at"]) if reussis else cree
        if maintenant - reference > timedelta(days=delai):
            if reussis:
                texte = (f"aucun passage réussi depuis le {fr(reference)} alors qu'il est planifié "
                         f"(délai normal : {delai} jours au plus).")
            else:
                texte = (f"aucun passage réussi depuis sa création le {fr(cree)} alors qu'il est "
                         f"planifié (délai normal : {delai} jours au plus).")
            problemes.append(Probleme(depot, nom, f"{chemin}|silence", texte,
                "Causes habituelles : budget Actions épuisé, cron non déclenché par GitHub, "
                "ou passages annulés."))
    return problemes


def controler_donnees(gh: GitHub, depot: str, info: dict, maintenant: datetime,
                      feries: dict[str, set[date]]) -> list[Probleme]:
    problemes: list[Probleme] = []
    for ctl in CONTROLES_DONNEES.get(depot, []):
        texte = gh.requete("GET", f"/repos/{depot}/contents/{urllib.parse.quote(ctl['fichier'])}"
                           f"?ref={info['default_branch']}", brut=True, tolerer_404=True)
        cle = f"donnees|{ctl['fichier']}"
        if ctl["type"] == "qualite":
            if texte is None:
                continue
            try:
                statut = json.loads(texte)
            except ValueError:
                problemes.append(Probleme(depot, ctl["nom"], cle,
                                          f"{ctl['fichier']} est illisible."))
                continue
            if statut.get("statut") == "ko":
                controles = ", ".join(statut.get("controles_en_erreur") or []) or "non précisés"
                problemes.append(Probleme(depot, ctl["nom"], cle,
                    f"{statut.get('erreurs', '?')} erreur(s) de contenu sur les "
                    f"{statut.get('jours', '?')} derniers jours (contrôle du "
                    f"{statut.get('date', '?')} ; contrôles en erreur : {controles}).",
                    "Le détail est dans data/qualite/rapport.md et anomalies.csv."))
            continue
        if texte is None:
            problemes.append(Probleme(depot, ctl["nom"], cle,
                                      f"le fichier {ctl['fichier']} est introuvable."))
            continue
        derniere = derniere_date(texte, ctl.get("colonne"))
        if derniere is None:
            problemes.append(Probleme(depot, ctl["nom"], cle,
                                      f"aucune date lisible dans {ctl['fichier']}."))
            continue
        if ctl["type"] == "seance":
            attendue = seance_attendue(ctl["calendrier"], maintenant, feries)
            if derniere < attendue:
                marche = "la BRVM" if ctl["calendrier"] == "brvm" else "la Bourse de New York"
                problemes.append(Probleme(depot, ctl["nom"], cle,
                    f"dernière séance chargée le {fr(derniere)}, alors que celle du "
                    f"{fr(attendue)} était attendue.",
                    f"Si {marche} était fermée ce jour-là, il suffit d'ajouter la date dans "
                    f"veille/jours_feries.json de Scraper-BRVM."))
        elif ctl["type"] == "a_venir":
            if derniere < maintenant.date():
                problemes.append(Probleme(depot, ctl["nom"], cle,
                    f"aucune date à venir, la plus récente est le {fr(derniere)}.",
                    "Un relevé navigateur de la page du calendrier d'umoatitres.org le remet "
                    "à jour ; sans lui, l'agenda de Cauris reste vide et ses tests échouent."))
        else:
            age = (maintenant.date() - derniere).days
            if age > ctl["jours_max"]:
                problemes.append(Probleme(depot, ctl["nom"], cle,
                    f"dernière date le {fr(derniere)}, soit {age} jours "
                    f"(au-delà de {ctl['jours_max']} jours)."))
    return problemes


def controler_activite(gh: GitHub, depot: str, info: dict, maintenant: datetime) -> list[Probleme]:
    commits = gh.get(f"/repos/{depot}/commits", sha=info["default_branch"], per_page=1)
    if not commits:
        return []
    dernier = parse_iso(commits[0]["commit"]["committer"]["date"])
    jours = (maintenant - dernier).days
    if jours < JOURS_INACTIVITE_ALERTE:
        return []
    return [Probleme(depot, "activité du dépôt", "inactivite",
        f"aucun commit sur {info['default_branch']} depuis le {fr(dernier)} ({jours} jours).",
        f"GitHub désactive les workflows planifiés au bout de 60 jours sans activité, "
        f"vers le {fr(dernier + timedelta(days=60))} : un commit suffit à repartir pour 60 jours.")]


def controler_supabase(depot: str) -> list[Probleme]:
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    cle = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
    if not url or not cle:
        return []
    table = os.environ.get("SUPABASE_TABLE_TEST", "discussions")
    req = urllib.request.Request(f"{url}/rest/v1/{table}?select=*&limit=1", headers={
        "apikey": cle, "Authorization": f"Bearer {cle}", "User-Agent": "veille-pannes"})
    try:
        with urllib.request.urlopen(req, timeout=60) as rep:
            rep.read()
        return []
    except urllib.error.HTTPError as e:
        cause = f"HTTP {e.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        cause = str(getattr(e, "reason", e))
    return [Probleme(depot, "base Supabase des membres", "supabase",
        f"la base ne répond pas ({cause}) : comptes, blog et portefeuilles de l'app sont "
        "indisponibles et les billets d'Alpha Baobab ne peuvent pas être publiés.",
        "Un projet gratuit mis en pause se relance depuis le tableau de bord Supabase "
        "(Restore project).")]


# ---------------------------------------------------------------- issue d'alerte
def corps_issue(problemes: list[Probleme], depots: list[str], maintenant: datetime) -> str:
    signature = ";".join(sorted(p.signature for p in problemes))
    noms = ", ".join(d.split("/", 1)[1] for d in depots)
    lignes = [
        f"@{PROPRIETAIRE}, la veille quotidienne a trouvé "
        f"{len(problemes)} problème{'s' if len(problemes) > 1 else ''} "
        f"(contrôle du {fr(maintenant)} à {maintenant:%H:%M} UTC).",
        "",
        *[p.en_markdown() for p in problemes],
        "",
        f"Dépôts surveillés ici : {noms}. Cette issue se met à jour chaque jour et se ferme "
        "toute seule quand tout est rentré dans l'ordre.",
        "",
        f"<!-- signature: {signature} -->",
    ]
    return "\n".join(lignes)


def publier(gh: GitHub, depot_issue: str, problemes: list[Probleme], depots: list[str],
            maintenant: datetime) -> str:
    ouvertes = gh.get(f"/repos/{depot_issue}/issues", state="open", labels=ETIQUETTE, per_page=10)
    ouvertes = [i for i in ouvertes if "pull_request" not in i]
    issue = ouvertes[0] if ouvertes else None

    if not problemes:
        if issue:
            gh.requete("POST", f"/repos/{depot_issue}/issues/{issue['number']}/comments",
                       {"body": f"Tout est rentré dans l'ordre au contrôle du {fr(maintenant)}. "
                                "Je ferme l'issue."})
            gh.requete("PATCH", f"/repos/{depot_issue}/issues/{issue['number']}",
                       {"state": "closed", "state_reason": "completed"})
            return f"issue #{issue['number']} fermée"
        return "rien à signaler"

    corps = corps_issue(problemes, depots, maintenant)
    if not issue:
        if gh.requete("GET", f"/repos/{depot_issue}/labels/{ETIQUETTE}", tolerer_404=True) is None:
            gh.requete("POST", f"/repos/{depot_issue}/labels", {
                "name": ETIQUETTE, "color": "d93f0b",
                "description": "Alerte ouverte par la veille quotidienne des pannes"})
        cree = gh.requete("POST", f"/repos/{depot_issue}/issues", {
            "title": TITRE_ISSUE, "body": corps, "labels": [ETIQUETTE],
            "assignees": [PROPRIETAIRE]})
        return f"issue #{cree['number']} ouverte"

    ancienne = re.search(r"<!-- signature: (.*?) -->", issue.get("body") or "")
    anciennes = set(filter(None, (ancienne[1] if ancienne else "").split(";")))
    nouvelles = {p.signature for p in problemes}
    gh.requete("PATCH", f"/repos/{depot_issue}/issues/{issue['number']}", {"body": corps})
    if nouvelles == anciennes:
        return f"issue #{issue['number']} mise à jour (mêmes problèmes)"

    apparus = [p for p in problemes if p.signature not in anciennes]
    regles = len(anciennes - nouvelles)
    message = [f"@{PROPRIETAIRE}, la liste a changé au contrôle du {fr(maintenant)}."]
    if apparus:
        message += ["", "Nouveaux problèmes :", *[p.en_markdown() for p in apparus]]
    if regles:
        message += ["", f"{regles} problème{'s' if regles > 1 else ''} réglé"
                        f"{'s' if regles > 1 else ''} depuis le dernier contrôle."]
    gh.requete("POST", f"/repos/{depot_issue}/issues/{issue['number']}/comments",
               {"body": "\n".join(message)})
    return f"issue #{issue['number']} mise à jour et commentée"


# ---------------------------------------------------------------- programme principal
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--depot", action="append", required=True)
    parser.add_argument("--issue-dans", required=True)
    parser.add_argument("--sec", action="store_true", help="rapport seul, sans issue")
    parser.add_argument("--maintenant", help="date ISO pour tester (UTC)")
    args = parser.parse_args()

    gh = GitHub(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))
    maintenant = (parse_iso(args.maintenant) if args.maintenant
                  else datetime.now(timezone.utc).replace(microsecond=0))
    feries = lire_jours_feries()

    problemes: list[Probleme] = []
    erreurs: list[str] = []
    for depot in args.depot:
        try:
            info = gh.get(f"/repos/{depot}")
            problemes += controler_workflows(gh, depot, info, maintenant)
            problemes += controler_donnees(gh, depot, info, maintenant, feries)
            problemes += controler_activite(gh, depot, info, maintenant)
        except ErreurVeille as e:
            erreurs.append(f"{depot} : {e}")
    problemes += controler_supabase(args.issue_dans)

    print(f"Contrôle du {maintenant:%Y-%m-%d %H:%M} UTC, {len(problemes)} problème(s).")
    for p in problemes:
        print(p.en_markdown())
    for e in erreurs:
        print(f"ERREUR {e}", file=sys.stderr)

    if not args.sec and not erreurs:
        print(publier(gh, args.issue_dans, problemes, args.depot, maintenant))
    # Un dépôt illisible rend la veille aveugle : le passage échoue pour que cela se voie.
    return 1 if erreurs else 0


if __name__ == "__main__":
    sys.exit(main())
