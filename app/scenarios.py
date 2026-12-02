#!/usr/bin/env python3
"""Le banc des scénarios de mémoire — sur une mémoire fabriquée, hors ligne.

    python3 app/scenarios.py             # tout, sans réseau
    python3 app/scenarios.py --garder    # garde le bac à sable et donne son chemin
    python3 app/scenarios.py --reseau    # ajoute 3 vérifications avec le vrai modèle (6 appels au plus)

Le banc construit un répertoire temporaire complet (fiches, faits datés, souvenirs,
une ligne barrée, une conversation close, des notes), y copie app/ pour que le
serveur et l'index travaillent sur CE répertoire, puis rejoue des scénarios sur les
vraies briques : recherche.index, serveur.Mnemoptra._preparer, serveur.Mnemoptra._demander
et le serveur HTTP sur un port libre.

Rien n'est lu ni écrit dans la mémoire réelle : les variables MNEMOPTRA_* pointent vers
le bac, et le banc compare l'état des dossiers privés avant et après (scénario S19).

Sort en 0 si tout passe, en 1 au moindre échec.
"""
import argparse
import datetime
import email.message
import importlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

APP = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(APP)

# La mémoire réelle : on n'en lit que la taille et la date des fichiers, jamais le
# contenu, et seulement pour prouver que le banc n'y a pas touché.
DOSSIERS_PRIVES = ("memoire", "memoire-etendue", "memoire-episodique", "memoire-vivante",
                   "memoire-notation", "memoire-historique", "memoire-conversations")
COMPTEURS_PRIVES = (
    os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra", "conversations", "fil.jsonl"),
    os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra", "conversations", "etat.json"),
    os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra", "notation-usage.json"),
)

PERSONNAGE = """# Le miroir

Tu es le miroir, un ami de longue date. Tu tutoies. Tu parles simplement, en phrases courtes.
Tu ne récites pas de dates si on ne te les demande pas.
"""

# Toute la matière est inventée : aucune phrase, aucun nom ne vient de la mémoire réelle.
CORPUS = {
    "memoire/00-qui-je-suis.md": """# Qui je suis

## Le quotidien

l'utilisateur a quarante-sept ans et vit à Vire, dans le Calvados. Il se lève tôt, marche jusqu'à la rivière, puis ouvre son atelier de menuiserie rue des Tanneurs.

## Le caractère

Il parle peu de lui et préfère poser des questions. Il n'aime pas qu'on décide à sa place, et il déteste répéter deux fois la même chose le lendemain.
""",
    "memoire/01-famille.md": """# La famille

## Son fils Gaspard

Gaspard a douze ans et joue du hautbois au conservatoire. Il passe un week-end sur deux chez l'utilisateur, et ils vont ensemble au marché le samedi matin.

## Sa sœur Camille

Camille est restauratrice à Bayeux. Elle a repris la vieille auberge du pont et y sert des plats à base de pommes.

## La foire de Sainte-Croix

Chaque automne, la famille se retrouve à la foire de Sainte-Croix. Gaspard y tient un stand de pain d'épices avec sa tante, et l'utilisateur y vend des bancs en chêne.
""",
    "memoire/02-camille.md": """# Camille, sa sœur

## Le portrait

Camille a cinquante-deux ans. Elle est restauratrice à Bayeux depuis dix ans, et c'est elle qui a appris à l'utilisateur à cuisiner les pommes au beurre.

## Leurs habitudes

Ils se téléphonent le dimanche soir. Camille déteste les mails et préfère les cartes postales. Ils se retrouvent à la foire de Sainte-Croix, où elle tient le stand de pain d'épices.
""",
    "memoire/03-atelier.md": """# L'atelier

## La scie à ruban

La scie à ruban de l'atelier date de 1987 et s'appelle « la vieille ». l'utilisateur l'a achetée à un ébéniste de Vire qui fermait boutique, et elle coupe encore le chêne sans broncher.

## L'établi

Il monte un établi en chêne massif pour la foire de Sainte-Croix. Le plateau vient d'une planche de récupération, et il compte le finir avant la fin du mois.

## Le poêle

Un poêle à bois chauffe l'atelier depuis l'hiver dernier. l'utilisateur y brûle les chutes de chêne, et il dit que l'odeur vaut tous les cafés du quartier.
""",
    "memoire-vivante/faits.md": """# Ce qu'il a noté de lui-même

Chaque ligne est datée et vient d'un moment de conversation.
Une ligne fausse est barrée, jamais effacée.

- **26/10/2026** · Il veut apprendre à jouer de la cornemuse écossaise avant l'hiver. · *conversation du 26/10*
- **20/10/2026** · Il a commandé un établi en chêne massif pour la foire de Sainte-Croix. · *conversation du 20/10*
- **12/10/2026** · ~~Il déteste le poisson et refuse d'en manger.~~ · barré le 13/10/2026
""",
    "memoire-episodique/2026-10-20-la-cuisine-repeinte.md": """---
date: 2026-10-20
intensite: 3
---

# La cuisine repeinte

## Le dimanche après-midi

Ils ont repeint la cuisine en jaune pâle, Gaspard tenant l'échelle pendant que l'utilisateur passait la sous-couche. La peinture a séché en trois heures et ils ont mangé des tartines sur le pouce, assis par terre.
""",
    # Deux souvenirs au texte identique, écrits à un jour d'écart : seul leur
    # ÉVÉNEMENT diffère (1985 contre octobre 2026). C'est ce qui permet de prouver
    # que la fraîcheur regarde la date de l'événement, pas celle du fichier.
    "memoire-episodique/2026-10-24-le-carnet-de-la-cabane.md": """---
date: 2026-10-24
intensite: 3
---

# Le carnet de la cabane

## Le carnet retrouvé

Il a retrouvé le carnet de la cabane et en a relu trois pages à voix haute, avec la voix de l'époque.
""",
    "memoire-etendue/2025-04-12-la-foire-de-sainte-croix.md": """---
type: conversation
verifie: oui
date: 2025-04-12
---

# La foire de Sainte-Croix

### Question

Est-ce que la foire de Sainte-Croix a lieu tous les ans au même endroit, et est-ce qu'on y trouve encore des bancs en chêne ?

### Réponse

Oui, elle se tient sur la place du marché de Vire, le premier week-end d'octobre.
""",
}

# Le décor vit au calendrier du banc, pas à celui du jour où il a été écrit.
# Une conversation close est nommée par sa date de fin (fil.py) : écrite en dur au
# 2026-10-26, elle a cessé d'être « celle d'hier » dès le 28/10, et S07 est tombé pour
# une raison qui n'a rien à voir avec le code qu'il éprouve. Un souvenir « d'hier »
# écrit en dur aurait vieilli de la même façon.
HIER = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
RECENT = (datetime.date.today() - datetime.timedelta(days=3)).isoformat()

CORPUS["memoire-conversations/%s-21h40-06-echanges.md" % HIER] = """---
type: conversation
date: %s
tours: 6
verifie: non
---

# Ce qu'on s'est dit le %s (conversation de 6 échanges)

## Les lignes de force

Il veut repartir de la foire de Sainte-Croix avec Gaspard, et retrouver le goût des dimanches tranquilles. Il a reparlé du stand de sa sœur sans y croire vraiment.

## Les derniers échanges

- **l'utilisateur** : Je crois que je vais reprendre le stand à la foire cette année.
- **Mnemoptra** : Tu en parles comme d'une envie ancienne.
- **l'utilisateur** : Oui, et Gaspard aimerait venir avec moi.
- **Mnemoptra** : Alors propose-le-lui sans en faire une obligation.
""" % (HIER, HIER)

CORPUS["memoire-episodique/%s-le-carnet-de-la-grange.md" % RECENT] = """---
date: %s
intensite: 3
---

# Le carnet de la grange

## Le carnet retrouvé

Il a retrouvé le carnet de la grange et en a relu trois pages à voix haute, avec la voix de l'époque.
""" % RECENT

# Une note par document là où la nuance compte : c'est elle qui porte les personnes
# nommées, la délicatesse et la fiabilité servielles au modèle.
NOTES = [
    ("memoire/00-qui-je-suis.md", "", {"intensite": 2, "delicatesse": 1, "statut": "schema",
                                       "fiabilite": "relu"}),
    ("memoire/01-famille.md", "", {"intensite": 3, "delicatesse": 1, "statut": "schema",
                                   "fiabilite": "relu", "personnes": ["Gaspard", "Camille"]}),
    ("memoire/01-famille.md", "Son fils Gaspard", {"intensite": 3, "delicatesse": 1,
                                                   "statut": "schema", "fiabilite": "relu",
                                                   "personnes": ["Gaspard"]}),
    ("memoire/02-camille.md", "", {"intensite": 2, "delicatesse": 1, "statut": "schema",
                                   "fiabilite": "relu", "personnes": ["Camille"]}),
    ("memoire/03-atelier.md", "", {"intensite": 2, "delicatesse": 1, "statut": "schema",
                                   "fiabilite": "relu"}),
    ("memoire-episodique/2026-10-20-la-cuisine-repeinte.md", "",
     {"intensite": 3, "delicatesse": 2, "statut": "episode", "fiabilite": "non relu",
      "personnes": ["Gaspard"], "quand": "2026-10"}),
    # Même chose écrite à un jour d'écart : l'un parle de 1985, l'autre d'hier.
    ("memoire-episodique/2026-10-24-le-carnet-de-la-cabane.md", "",
     {"intensite": 3, "delicatesse": 2, "statut": "episode", "fiabilite": "non relu",
      "quand": "1985"}),
    ("memoire-episodique/%s-le-carnet-de-la-grange.md" % RECENT, "",
     {"intensite": 3, "delicatesse": 2, "statut": "episode", "fiabilite": "non relu",
      "quand": RECENT[:7]}),
]

# La photo du dernier passage de relecture : deux numéros vrais (dont un barré) et
# un numéro qui n'existe pas. Les numéros sont ceux de faits.lire().
PHOTO_A_VERIFIER = [
    {"fait": "Il veut apprendre à jouer de la cornemuse écossaise avant l'hiver.", "numero": 5},
    {"fait": "Il déteste le poisson et refuse d'en manger.", "numero": 7},
    {"fait": "Un fait qui n'a jamais existé dans cette mémoire.", "numero": 999999},
]

reussis = 0
echoues = 0

recherche = notation = fil = faits = serveur = redaction = contradictions = None


def scenario(code, intention, controles):
    """Une ligne par scénario ; le détail des contrôles n'apparaît qu'en cas d'échec."""
    global reussis, echoues
    mauvais = []
    for controle in controles:
        nom, ok = controle[0], controle[1]
        detail = controle[2] if len(controle) > 2 else ""
        if not ok:
            mauvais.append((nom, detail))
    if not mauvais:
        reussis += 1
        print("PASS  %s  %s" % (code, intention))
        return
    echoues += 1
    print("ÉCHEC %s  %s" % (code, intention))
    for nom, detail in mauvais:
        print("        - %s%s" % (nom, (": " + str(detail)) if detail else ""))


def bref(extraits, combien=6):
    return ", ".join("%s [%s] %.2f" % (e.get("chemin"), e.get("genre"), e.get("score") or 0)
                     for e in (extraits or [])[:combien]) or "aucun extrait"


def ecrire(bac, rel, texte):
    chemin = os.path.join(bac, rel)
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8") as fichier:
        fichier.write(texte)


def construire_bac():
    """Un répertoire temporaire complet, avec sa copie de app/ et ses variables MNEMOPTRA_*."""
    bac = tempfile.mkdtemp(prefix="miroir-banc-")
    shutil.copytree(APP, os.path.join(bac, "app"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "banc-*"))
    ecrire(bac, "personnage.md", PERSONNAGE)
    for rel, texte in CORPUS.items():
        ecrire(bac, rel, texte)
    for dossier in ("donnees", "donnees/conversations", "donnees/relire",
                    "memoire-notation", "memoire-historique/notation",
                    "memoire-vivante", "memoire-conversations"):
        os.makedirs(os.path.join(bac, dossier), exist_ok=True)
    ecrire(bac, "donnees/relire/a-verifier.json",
           json.dumps(PHOTO_A_VERIFIER, ensure_ascii=False, indent=1) + "\n")
    ecrire(bac, "donnees/relire/dernier-passage.json",
           json.dumps({"date": "2026-10-27", "passages": 1}, ensure_ascii=False) + "\n")

    environ = {
        "MNEMOPTRA_DONNEES": os.path.join(bac, "donnees"),
        "MNEMOPTRA_SOUVENIRS": os.path.join(bac, "memoire-episodique"),
        "MNEMOPTRA_FAITS": os.path.join(bac, "memoire-vivante", "faits.md"),
        "MNEMOPTRA_NOTATION": os.path.join(bac, "memoire-notation"),
        "MNEMOPTRA_HISTORIQUE": os.path.join(bac, "memoire-historique", "notation"),
        "MNEMOPTRA_CONVERSATIONS": os.path.join(bac, "memoire-conversations"),
        "MNEMOPTRA_VEILLE_SECONDES": "3600",
        "MNEMOPTRA_SANS_RESEAU": "1",
        # Sans atelier de voix : le bac ne charge aucun modèle et ne laisse aucun processus.
        "MNEMOPTRA_PYTHON_VOIX": os.path.join(bac, "pas-de-voix-ici"),
    }
    os.environ.update(environ)
    return bac


def charger(bac):
    """Importe les briques du projet depuis la copie du bac, jamais depuis le dépôt."""
    global recherche, notation, fil, faits, serveur, redaction, contradictions
    sys.dont_write_bytecode = True
    sys.path = [p for p in sys.path if os.path.abspath(p or ".") != APP]
    sys.path.insert(0, os.path.join(bac, "app"))
    for nom in ("recherche", "notation", "fil", "faits", "redaction", "serveur",
                "contradictions"):
        globals()[nom] = importlib.import_module(nom)


def ecrire_notes(bac):
    """Les notes passent par la vraie grille, avec l'empreinte du texte : rien n'est inventé."""
    for rel, section, champs in NOTES:
        with open(os.path.join(bac, rel), encoding="utf-8") as fichier:
            texte = fichier.read()
        note, defauts = notation.noter(rel, champs, section=section, texte=texte, par="banc")
        if defauts:
            print("        (note refusée pour %s : %s)" % (rel, defauts))


def vider_fil(tours=()):
    """Remet le fil à zéro : le bac ne garde pas les questions du scénario d'avant."""
    os.makedirs(fil.DOSSIER, exist_ok=True)
    with open(fil.CHEMIN_FIL, "w", encoding="utf-8") as fichier:
        for tour in tours:
            fichier.write(json.dumps(tour, ensure_ascii=False) + "\n")
    with open(fil.CHEMIN_ETAT, "w", encoding="utf-8") as fichier:
        json.dump({"resume": "", "resume_jusqu_a": 0, "souvenirs_jusqu_a": 0,
                   "cree_le": "2026-10-27T09:00:00"}, fichier)


def quatre_tours():
    return [{"role": "moi" if i % 2 == 0 else "miroir",
             "texte": "Un tour ancien numéro %d, assez long pour tenir sa place." % i,
             "quand": "2026-10-27T09:0%d:00" % i} for i in range(4)]


def preparer(question):
    vider_fil()
    return serveur.Mnemoptra._preparer(serveur.Mnemoptra.__new__(serveur.Mnemoptra), question)


def _faux_serveur(route, corps=None):
    h = serveur.Mnemoptra.__new__(serveur.Mnemoptra)
    h.wfile = io.BytesIO()
    h.rfile = io.BytesIO(corps or b"")
    h.headers = email.message.Message()
    if corps:
        h.headers["Content-Length"] = str(len(corps))
    h.request_version = "HTTP/1.1"
    h.protocol_version = "HTTP/1.1"
    h.command = "POST"
    h.path = route
    h.requestline = "POST " + route + " HTTP/1.1"
    h.close_connection = True
    h.client_address = ("127.0.0.1", 0)
    h.server = type("Serveur", (), {"server_port": 0})()
    h._headers_buffer = []
    h.log_request = lambda *a, **k: None
    return h


def _corps(h):
    brut = h.wfile.getvalue()
    return json.loads(brut.split(b"\r\n\r\n", 1)[1].decode("utf-8"))


def demander(question, rediger=False):
    h = _faux_serveur("/api/demander", json.dumps({"question": question}).encode("utf-8"))
    h._demander(question, rediger)
    return _corps(h)


def demander_flux(question):
    h = _faux_serveur("/api/demander/flux", json.dumps({"question": question}).encode("utf-8"))
    h._demander_flux()
    brut = h.wfile.getvalue()
    # Les en-têtes précèdent le corps « chunked » : on repart après la ligne vide.
    morceaux, position = [], brut.find(b"\r\n\r\n") + 4
    while True:
        fin = brut.find(b"\r\n", position)
        taille = int(brut[position:fin], 16)
        if not taille:
            break
        debut = fin + 2
        morceaux.append(json.loads(brut[debut:debut + taille].decode("utf-8")))
        position = debut + taille + 2
    return morceaux


def espionner(nom, capture, resultat):
    """Remplace UNE fonction de réseau, le temps d'un scénario, et rend l'originale."""
    vrai = getattr(redaction, nom)

    def faux(*args, **kwargs):
        capture.append((args, kwargs))
        return resultat

    setattr(redaction, nom, faux)
    return vrai


def port_libre():
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def attendre(url, essais=80):
    for _ in range(essais):
        try:
            with urllib.request.urlopen(url, timeout=1) as reponse:
                return reponse.status
        except (urllib.error.URLError, ConnectionError, OSError):
            time.sleep(0.2)
    return None


def get_json(url):
    with urllib.request.urlopen(url, timeout=10) as reponse:
        return json.load(reponse)


def poster(url, charge):
    requete = urllib.request.Request(url, data=json.dumps(charge).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(requete, timeout=20) as reponse:
        return json.load(reponse)


def etat_reel():
    """Empreinte des dossiers privés : noms, tailles, dates. Aucun contenu lu."""
    etat = []
    for dossier in DOSSIERS_PRIVES:
        base = os.path.join(RACINE, dossier)
        for racine, _, noms in os.walk(base):
            for nom in sorted(noms):
                chemin = os.path.join(racine, nom)
                try:
                    infos = os.stat(chemin)
                except OSError:
                    continue
                etat.append((os.path.relpath(chemin, RACINE), infos.st_size, infos.st_mtime_ns))
    for chemin in COMPTEURS_PRIVES:
        try:
            infos = os.stat(chemin)
        except OSError:
            continue
        etat.append((chemin, infos.st_size, infos.st_mtime_ns))
    return tuple(sorted(etat))


def supprimer(bac):
    racine_temp = os.path.realpath(tempfile.gettempdir())
    reel = os.path.realpath(bac)
    if reel.startswith(racine_temp + os.sep) and os.path.basename(reel).startswith("miroir-banc-"):
        shutil.rmtree(reel, ignore_errors=True)
        return True
    return False


# -- les scénarios ---------------------------------------------------------

def groupe(code, intention, fonction, *args):
    """Un groupe de scénarios ne doit pas emporter le total avec lui s'il casse."""
    try:
        fonction(*args)
    except Exception as erreur:
        scenario(code, intention, [
            ("aucune panne du banc", False, "%s: %s" % (type(erreur).__name__, str(erreur)[:300]))])


def scenarios_hors_ligne(bac):
    ix = recherche.index()
    ix.rafraichir()

    chemins = {document["chemin"] for document in ix._documents}
    ecart = chemins.symmetric_difference(set(CORPUS))
    modules = [recherche, notation, fil, faits, serveur, redaction]
    scenario("S01", "le bac est étanche : tout est lu dans la mémoire fabriquée", [
        ("les briques viennent du bac",
         all(getattr(m, "__file__", "").startswith(bac) for m in modules),
         str([getattr(m, "__file__", "") for m in modules])),
        ("l'index travaille sur le bac", recherche.RACINE == bac, recherche.RACINE),
        ("l'index ne voit que les fichiers fabriqués", not ecart, str(sorted(ecart))),
        ("chaque extrait existe dans le bac",
         all(os.path.isfile(os.path.join(bac, chemin)) for chemin in chemins)),
    ])

    question = "La scie à ruban de l'atelier"
    trouve = ix.chercher(question)
    prep = preparer(question)
    scenario("S02", "un fait précis est retrouvé et servi", [
        ("la question est reconnue", trouve["connu"], "couverture " + str(trouve["couverture"])),
        ("la fiche de l'atelier arrive en tête",
         trouve["extraits"] and trouve["extraits"][0]["chemin"] == "memoire/03-atelier.md",
         bref(trouve["extraits"])),
        ("le fait daté est dans le texte servi",
         trouve["extraits"] and "1987" in trouve["extraits"][0]["texte"],
         (trouve["extraits"][0]["texte"][:80] if trouve["extraits"] else "rien")),
        ("le même fait arrive jusqu'au prompt",
         any("1987" in e["texte"] for e in prep["extraits"]), bref(prep["extraits"])),
    ])

    question = "Tu te souviens du déménagement et de la cornemuse ?"
    trouve = ix.chercher(question,profond=True)
    scenario("S03", "« tu te souviens de… » avec un mot absent reçoit quand même un moment", [
        ("la question n'est pas reconnue", not trouve["connu"], "couverture " + str(trouve["couverture"])),
        ("un moment est quand même servi", len(trouve["extraits"]) >= 1, bref(trouve["extraits"])),
        ("c'est celui qui la concerne",
         any(e["chemin"] == "memoire-vivante/faits.md" for e in trouve["extraits"]),
         bref(trouve["extraits"])),
    ])

    question = "Que sais-tu de son atelier et de ses outils ?"
    capture = []
    vrai = espionner("rediger_flux", capture, {"ok": False, "erreur": "réseau coupé par le banc"})
    try:
        vider_fil()
        demander_flux(question)
    finally:
        redaction.rediger_flux = vrai
    servis = capture[0][0][1] if capture else []
    scenario("S04", "une question dont les mots manquent reçoit ses plus proches", [
        ("la question n'est pas reconnue", ix.chercher(question)["connu"] is False,
         "couverture " + str(ix.chercher(question)["couverture"])),
        ("aucun n'est présenté comme sûr", bool(servis) and all(e.get("proche") for e in servis),
         bref(servis)),
        ("le plafond de huit n'est pas dépassé", len(servis) <= serveur.HUIT, str(len(servis))),
        ("le sujet de la question est parmi eux",
         any(e["chemin"] == "memoire/03-atelier.md" for e in servis), bref(servis)),
    ])

    vivants = faits.lire(avec_annules=False)
    tous = faits.lire()
    scenario("S05", "un fait barré n'est plus lu comme un fait", [
        ("la ligne barrée sort de la lecture courante",
         all("poisson" not in fait["texte"] for fait in vivants), str(len(vivants))),
        ("les deux vrais faits restent", len(vivants) == 2, str([f["texte"][:30] for f in vivants])),
        ("le barré n'est pas effacé, il est marqué",
         any(fait["annule"] for fait in tous) and len(tous) == 3, str(len(tous))),
    ])

    trouve = ix.chercher("Qui est Camille ?")
    scenario("S06", "« qui est <personne> ? » fait ouvrir la fiche", [
        ("la question est reconnue", trouve["connu"], "couverture " + str(trouve["couverture"])),
        ("la fiche passe devant les moments",
         trouve["extraits"] and trouve["extraits"][0]["chemin"] == "memoire/02-camille.md",
         bref(trouve["extraits"])),
        ("c'est bien une fiche", trouve["extraits"] and trouve["extraits"][0]["genre"] == "primordiale"),
    ])

    prep = preparer("Résume-moi ce qu'on s'est dit hier")
    premier = prep["extraits"][0] if prep["extraits"] else {}
    scenario("S07", "le résumé d'une conversation close est injecté en tête", [
        ("le résumé de la conversation close est le premier",
         premier.get("chemin", "").startswith("memoire-conversations/"), bref(prep["extraits"])),
        ("il porte bien ce qu'on s'est dit",
         "Sainte-Croix" in premier.get("texte", ""), premier.get("texte", "")[:80]),
        ("le modèle le reçoit", any(e.get("chemin", "").startswith("memoire-conversations/")
                                    for e in prep["extraits"])),
    ])

    # Un jour nommé sans conversation close : on ne sert pas celle d'un autre jour
    # en silence (correctif de la revue du 27/10, que le banc n'éprouvait pas).
    veille = preparer("Résume-moi ce qu'on s'est dit avant-hier")
    scenario("S29", "un jour nommé sans conversation close ne sert rien d'autre", [
        ("aucune conversation close n'est servie",
         not any(e.get("chemin", "").startswith("memoire-conversations/")
                 for e in veille["extraits"]), bref(veille["extraits"])),
        ("le décor en a bien une, mais d'hier",
         any(e.get("chemin", "").startswith("memoire-conversations/")
             for e in preparer("Résume-moi ce qu'on s'est dit hier")["extraits"]),
         "sinon le contrôle ne prouverait rien"),
    ])

    reponse = demander("Dans quelle conversation ai-je parlé de la cornemuse ?")
    passages = reponse.get("passages") or []
    scenario("S08", "une demande de provenance ouvre les passages", [
        ("la provenance est reconnue", reponse.get("provenance") is True, str(reponse.get("provenance"))),
        ("des passages sont servis", len(passages) >= 1, str(len(passages))),
        ("un passage dit d'où il vient", bool(passages) and bool(passages[0].get("titre") or passages[0].get("date")),
         str(passages[:1])),
        ("un passage dit sa fiabilité",
         bool(passages) and "fiabilite" in passages[0] and "delicatesse" in passages[0]),
    ])

    prepare = preparer("Quelle est la capitale du Japon ?")
    reponse = demander("Quelle est la capitale du Japon ?")
    scenario("S09", "une question sans aucun rapport n'invente rien", [
        ("rien n'est reconnu", prepare["trouve"]["connu"] is False,
         str(prepare["trouve"]["couverture"])),
        ("aucun extrait n'est servi au modèle", prepare["extraits"] == [], bref(prepare["extraits"])),
        ("le chemin sans rédaction avoue", reponse.get("mode") == "rien", str(reponse.get("mode"))),
        ("l'aveu est une phrase, pas un fichier",
         "Je ne crois pas" in (reponse.get("reponse") or ""), (reponse.get("reponse") or "")[:80]),
    ])

    trouve = ix.chercher("Tu te souviens de la cornemuse ?")
    scenario("S10", "la mémoire vivante répond sur le fait qu'elle porte", [
        ("le fait vivant est servi",
         trouve["extraits"] and trouve["extraits"][0]["chemin"] == "memoire-vivante/faits.md",
         bref(trouve["extraits"])),
        ("c'est bien le bon fait", trouve["extraits"] and "cornemuse" in trouve["extraits"][0]["texte"]),
    ])

    trouve = ix.chercher("atelier scie ruban établi chêne poêle")
    par_fichier = {}
    for extrait in trouve["extraits"]:
        par_fichier[extrait["chemin"]] = par_fichier.get(extrait["chemin"], 0) + 1
    atelier = par_fichier.get("memoire/03-atelier.md", 0)
    blocs = sum(1 for document in ix._documents if document["chemin"] == "memoire/03-atelier.md")
    scenario("S11", "trois extraits au maximum d'un même fichier", [
        ("le fichier a de quoi servir trois passages", blocs >= 3, str(blocs)),
        ("le même fichier ne dépasse pas trois extraits", atelier <= 3, str(par_fichier)),
        ("il en sert bien trois", atelier == 3, str(par_fichier)),
    ])

    question = "Qu'est-ce qui s'est passé à la foire de Sainte-Croix ?"
    vider_fil()
    court = serveur.Mnemoptra._preparer(serveur.Mnemoptra.__new__(serveur.Mnemoptra), question)
    vider_fil(quatre_tours())
    long = serveur.Mnemoptra._preparer(serveur.Mnemoptra.__new__(serveur.Mnemoptra), question)
    scenario("S12", "le plafond de 8 extraits tient avec un historique long", [
        ("un fil court reçoit au plus huit extraits", len(court["extraits"]) <= serveur.HUIT,
         bref(court["extraits"])),
        ("un fil long n'en reçoit pas plus", len(long["extraits"]) <= serveur.HUIT,
         bref(long["extraits"])),
        ("un historique long ne change pas la mémoire servie",
         [e["chemin"] for e in long["extraits"]] == [e["chemin"] for e in court["extraits"]],
         bref(long["extraits"])),
    ])

    vider_fil()
    fil.ecrire_resume("Il veut repartir de la foire de Sainte-Croix avec Gaspard.", 0)
    capture = []
    vrai = espionner("rediger", capture, {"ok": False, "erreur": "réseau coupé par le banc"})
    try:
        reponse = demander("La scie à ruban de l'atelier", rediger=True)
    finally:
        redaction.rediger = vrai
    args = capture[0][0] if capture else ()
    resume = args[6] if len(args) > 6 else None
    messages = redaction._preparer(*args, **capture[0][1]) if capture else []
    consignes = messages[0]["content"] if messages else ""
    scenario("S13", "le résumé roulant est transmis au modèle", [
        ("le pipeline passe le résumé roulant", resume == fil.resume() and "Sainte-Croix" in (resume or ""),
         str(resume)[:80]),
        ("le résumé est dans les consignes", "CE QUE VOUS VOUS ÊTES DÉJÀ DIT" in consignes),
        ("le texte du résumé y est", "repartir de la foire" in consignes),
        ("l'échec de rédaction ne casse pas la réponse", reponse.get("mode") == "extraits",
         str(reponse.get("mode"))),
    ])

    photo = json.load(open(os.path.join(bac, "donnees/relire/a-verifier.json"), encoding="utf-8"))
    restants = faits.delicats_restants(photo)
    scenario("S14", "la liste à vérifier n'affiche pas un fait barré", [
        ("un seul fait reste à vérifier", len(restants) == 1, str([r.get("numero") for r in restants])),
        ("c'est le fait encore vivant", restants and restants[0].get("numero") == 5),
        ("le barré n'y est pas", all(r.get("numero") != 7 for r in restants)),
    ])

    scenario("S15", "un numéro inconnu est écarté de la liste à vérifier", [
        ("le numéro absent n'est pas retenu", all(r.get("numero") != 999999 for r in restants),
         str([r.get("numero") for r in restants])),
        ("un numéro non entier ne casse rien", faits.delicats_restants([{"numero": "x"}]) == []),
    ])

    # Les deux carnets ont exactement le même texte et la même note (intensité 3) :
    # seul l'ÉVÉNEMENT diffère, 1985 contre ces jours-ci. Le poids d'un souvenir
    # porte le bonus de fraîcheur de la date de l'événement ; celui de 1985 ne doit
    # donc pas en porter, sinon il remonte comme s'il datait d'hier.
    poids = {d["chemin"]: d["poids"] for d in ix._documents if "carnet" in d["chemin"]}
    poids_cabane = poids.get("memoire-episodique/2026-10-24-le-carnet-de-la-cabane.md", 0)
    poids_grange = poids.get("memoire-episodique/%s-le-carnet-de-la-grange.md" % RECENT, 0)
    scenario("S22", "un souvenir ancien ne rajeunit pas par sa date d'écriture", [
        ("les deux carnets sont dans l'index", len(poids) == 2, str(poids)),
        ("celui de 1985 garde le poids de son intensité (1,56)", abs(poids_cabane - 1.56) < 0.01,
         str(poids_cabane)),
        ("celui d'hier, lui, porte le bonus de fraîcheur", poids_grange > 1.9, str(poids_grange)),
    ])


def _fait(numero, texte, jour="27/10/2026"):
    return {"numero": numero, "date": jour, "texte": texte}


def scenarios_contradictions():
    """Le contrôle des contradictions : ce qu'il doit signaler, et ce qu'il ne doit pas."""
    noms = ("Camille", "Gaspard", "l'utilisateur")
    # Deux versions de la même information, et trois pièges autour.
    corpus = [
        _fait(0, "Camille a 12 ans."),
        _fait(1, "Camille a 15 ans."),
        _fait(2, "Gaspard habite à Vire."),
        _fait(3, "Gaspard habite à Bonny."),
        _fait(4, "Aucun âge n'est donné dans le corpus."),
        _fait(5, "Il a un frère qui vit à Paris."),
        _fait(6, "Gaspard habite à Vire."),
        _fait(7, "Les enfants de 10 ans aiment ce jeu."),
        # Il a lui aussi une ville : sans ça, une valeur du frère mal attribuée ne
        # formerait aucun groupe, et le contrôle ne prouverait rien.
        _fait(8, "l'utilisateur habite à Lisieux."),
    ]
    resultat = contradictions.analyser(corpus, noms=noms)
    ecarts = {(e["sujet"], e["attribut"]): e for e in resultat["ecarts"]}

    age = ecarts.get(("Camille", "age"), {})
    scenario("S26", "deux valeurs pour la même personne sont signalées, et elles seules", [
        ("l'âge de Camille est signalé avec ses deux valeurs",
         sorted(v["valeur"] for v in age.get("valeurs", [])) == ["12", "15"], str(age)),
        ("l'âge n'est pas appelé contradiction (deux âges peuvent être vrais)",
         age.get("genre") == "mouvant", str(age.get("genre"))),
        ("deux villes différentes sont une contradiction",
         ecarts.get(("Gaspard", "ville"), {}).get("type") == "contradiction",
         str(ecarts.get(("Gaspard", "ville")))),
        ("le groupe porte la ville vraiment différente et ses variantes",
         "vire" in str(ecarts.get(("Gaspard", "ville"), {}))
         and "bogny" in str(ecarts.get(("Gaspard", "ville"), {})),
         str(ecarts.get(("Gaspard", "ville")))),
        ("rien n'est signalé sur un fait sans personne nommée",
         not any(e["sujet"] in ("", None) for e in resultat["ecarts"]), str(sorted(ecarts))),
        ("la valeur du frère n'est pas portée au compte du sujet",
         not any("paris" in str(e) for e in resultat["ecarts"]), str(resultat["ecarts"])),
        ("une seule ville pour lui ne forme aucun écart",
         not any(e["sujet"] == "l'utilisateur" for e in resultat["ecarts"]),
         str([(e["sujet"], e["attribut"]) for e in resultat["ecarts"]])),
        ("le fait qui parle du corpus est rangé à part",
         [m["numero"] for m in resultat["metas"]] == [4], str(resultat["metas"])),
    ])

    # La même ville écrite de trois façons : une orthographe à unifier, pas un fait faux.
    resultat = contradictions.analyser([_fait(10, "Gaspard habite à Bonny."),
                                        _fait(11, "Gaspard habite à Vire.")],
                                       noms=noms)
    scenario("S27", "une orthographe différente n'est pas une contradiction", [
        ("un seul écart est rendu", len(resultat["ecarts"]) == 1, str(resultat["ecarts"])),
        ("il est classé comme variante",
         resultat["ecarts"] and resultat["ecarts"][0]["type"] == "variante",
         str(resultat["ecarts"])),
    ])

    # Deux faits d'accord entre eux peuvent être faux tous les deux : l'âge se juge
    # aussi contre la date de naissance, à la date de l'ÉVÉNEMENT.
    resultat = contradictions.analyser([
        _fait(30, "Il est né le 10 juin 1972.", "28/10/2026"),
        {"numero": 31, "date": "27/10/2026", "evenement": "2024-05-29", "texte": "l'utilisateur a 50 ans."},
        {"numero": 32, "date": "28/10/2026", "evenement": "2026-10-20", "texte": "Il a 54 ans."},
    ], noms=("l'utilisateur",))
    scenario("S30", "un âge faux est vu même sans deuxième fait qui le contredise", [
        ("la date de naissance est lue avec son jour",
         resultat["naissance"] == [1972, [6, 10]], str(resultat["naissance"])),
        ("l'âge impossible à la date de l'événement est signalé",
         [e["numero"] for e in resultat["ages_incoherents"]] == [31],
         str(resultat["ages_incoherents"])),
        ("l'âge juste à sa propre date n'est pas signalé",
         all(e["numero"] != 32 for e in resultat["ages_incoherents"]),
         str(resultat["ages_incoherents"])),
    ])

    # Un âge annoncé sans le verbe avoir n'est pas un âge : « des enfants de 10 ans ».
    resultat = contradictions.analyser([_fait(20, "Il cherche des activités pour des enfants de 10 ans."),
                                        _fait(21, "Il a 54 ans.")], noms=noms)
    fiche = contradictions.fiche(_fait(20, "Il cherche des activités pour des enfants de 10 ans."),
                                 noms=noms)
    scenario("S28", "« des enfants de 10 ans » n'est pas l'âge de quelqu'un", [
        ("aucun âge n'est attribué au fait de catégorie",
         not any(a["attribut"] == "age" for a in fiche["affirmations"]), str(fiche["affirmations"])),
        ("l'âge annoncé ailleurs reste vu", any(
            a["attribut"] == "age" and a["valeur"] == "54"
            for a in contradictions.fiche(_fait(21, "Il a 54 ans."), noms=noms)["affirmations"])),
        ("aucun écart n'est signalé", resultat["ecarts"] == [], str(resultat["ecarts"])),
        ("un fait sans personne nommée est compté comme non attribué",
         resultat["sans_sujet"] >= 1, str(resultat["sans_sujet"])),
    ])


def scenarios_serveur(bac):
    port = port_libre()
    base = "http://127.0.0.1:%d" % port
    journal = open(os.path.join(bac, "serveur.log"), "w+", encoding="utf-8")
    # Les sauvegardes du bac, jamais celles du vrai disque G.
    externe = os.path.join(bac, "sauvegardes-externes")
    # MNEMOPTRA_ETAT : l'état du serveur de test va dans le bac. Sans lui, la
    # sauvegarde demandée par le scénario zippait la vraie mémoire (868 Mo, dont
    # 818 Mo de modèles) et dépassait son délai (revue du 02/12/2026).
    etat_bac = os.path.join(bac, "etat")
    processus = subprocess.Popen(
        [sys.executable, "-u", os.path.join(bac, "app", "serveur.py"), "--port", str(port)],
        stdout=journal, stderr=subprocess.STDOUT,
        env=dict(os.environ, MNEMOPTRA_SAUVEGARDE=externe, MNEMOPTRA_SENS="non",
                 MNEMOPTRA_ETAT=etat_bac))
    try:
        joignable = attendre(base + "/api/etat") == 200
        etat = get_json(base + "/api/etat") if joignable else {}
        fiche = get_json(base + "/api/fiche?chemin=memoire/02-camille.md") if joignable else {}
        index_local = recherche.index().etat()
        page, entree = "", ""
        if joignable:
            # Le fil écrit vit sous /fil depuis le 02/11 ; "/" ouvre le miroir.
            with urllib.request.urlopen(base + "/fil", timeout=10) as reponse:
                page = reponse.read().decode("utf-8", "replace")
            with urllib.request.urlopen(base + "/", timeout=10) as reponse:
                entree = reponse.read().decode("utf-8", "replace")
        scenario("S16", "le serveur sert le bac à sable, pas la mémoire réelle", [
            ("le serveur répond", joignable, str(etat)[:120]),
            ("il compte les mêmes extraits que le bac",
             etat.get("extraits") == index_local["extraits"], "%s / %s" % (etat.get("extraits"),
                                                                          index_local["extraits"])),
            ("il sert une fiche fabriquée",
             "restauratrice à Bayeux" in (fiche.get("texte") or ""), (fiche.get("texte") or "")[:60]),
            ("la page du fil est servie", "le miroir" in page and "api/demander" in page),
            ("l'adresse racine ouvre le miroir",
             'id="reponse"' in entree and '<div id="fil">' not in entree,
             str([m for m in ('id="reponse"', '<div id="fil">') if m in entree])),
        ])

        vider_fil()
        reponse = poster(base + "/api/demander", {"question": "La scie à ruban de l'atelier",
                                                  "rediger": False})
        extraits = reponse.get("extraits") or []
        scenario("S17", "une question posée au serveur reçoit le fait précis", [
            ("la question est reconnue", reponse.get("connu") is True, str(reponse.get("couverture"))),
            ("la fiche de l'atelier ouvre", extraits and extraits[0]["chemin"] == "memoire/03-atelier.md",
             bref(extraits)),
            ("le fait daté est dans la réponse",
             any("1987" in e["texte"] for e in extraits), bref(extraits)),
            ("le mode est extractif", reponse.get("mode") == "extraits", str(reponse.get("mode"))),
        ])

        vider_fil()
        reponse = poster(base + "/api/demander", {"question": "Quelle est la capitale du Japon ?",
                                                  "rediger": False})
        scenario("S18", "le serveur avoue une question hors mémoire", [
            ("rien n'est reconnu", reponse.get("connu") is False, str(reponse.get("couverture"))),
            ("le mode est l'aveu", reponse.get("mode") == "rien", str(reponse.get("mode"))),
            ("l'aveu ne cite aucun passage", reponse.get("passages") == [], str(reponse.get("passages"))),
        ])

        liste = get_json(base + "/api/a-verifier") if joignable else {}
        faits_liste = liste.get("faits") or []
        scenario("S19", "la route « à vérifier » écarte le barré et l'inconnu", [
            ("un seul fait reste", len(faits_liste) == 1, str(faits_liste)),
            ("le barré n'est pas affiché", all(f.get("numero") != 7 for f in faits_liste)),
            ("le numéro inconnu n'est pas affiché",
             all(f.get("numero") != 999999 for f in faits_liste)),
        ])

        # Un fichier qu'on ne peut pas lire ne doit pas fermer toute la page.
        illisible = os.path.join(bac, "memoire-etendue", "2025-05-01-illisible.md")
        with open(illisible, "w", encoding="utf-8") as flux:
            flux.write("# Un fichier illisible\n\nPersonne ne peut le lire.\n")
        os.chmod(illisible, 0)
        try:
            try:
                with urllib.request.urlopen(base + "/api/memoire", timeout=20) as reponse:
                    code_memoire = reponse.status
                    memoire = json.load(reponse)
            except urllib.error.HTTPError as erreur:
                code_memoire, memoire = erreur.code, {}
            fiches_memoire = [f for s in (memoire.get("sections") or [])
                              for f in (s.get("fichiers") or [])]
            scenario("S24", "un fichier illisible ne ferme pas la page de mémoire", [
                ("la route répond quand même", code_memoire == 200, str(code_memoire)),
                ("les autres fiches sont servies", len(fiches_memoire) >= 5, str(len(fiches_memoire))),
                ("le fichier illisible n'est pas annoncé",
                 all("illisible" not in (f.get("chemin") or "") for f in fiches_memoire),
                 str([f.get("chemin") for f in fiches_memoire if "illisible" in (f.get("chemin") or "")])),
            ])
        finally:
            os.chmod(illisible, 0o644)
            os.unlink(illisible)

        # Les marques [FIN] et [PAUSE] servent au serveur, jamais à l'affichage :
        # elles ne doivent pas partir au fil, même coupées en morceaux.
        vrai_flux = redaction.rediger_flux

        def faux_flux(question, extraits, aujourdhui, emettre, provenance=False, deuil=False,
                      historique=None, resume=None, fin=False, rappel=False):
            for morceau in ("[FIN]", " Bonne nuit ", "l'utilisateur, à demain."):
                emettre(morceau)
            return {"ok": True, "texte": "[FIN] Bonne nuit l'utilisateur, à demain.", "modele": "essai"}

        redaction.rediger_flux = faux_flux
        try:
            morceaux = demander_flux("Tu te souviens de la cornemuse ?")
        finally:
            redaction.rediger_flux = vrai_flux
        suite = "".join(m.get("t") or "" for m in morceaux if "t" in m)
        finales = [m for m in morceaux if m.get("fin_flux")]
        scenario("S23", "les marques [FIN] et [PAUSE] ne s'affichent jamais", [
            ("aucune marque dans le flux",
             "[FIN]" not in suite and "[PAUSE]" not in suite, suite[:80]),
            ("le texte arrive complet", suite.strip() == "Bonne nuit l'utilisateur, à demain.", suite[:80]),
            ("la réponse finale est propre",
             bool(finales) and finales[-1].get("reponse") == "Bonne nuit l'utilisateur, à demain.",
             str(finales[-1])[:120] if finales else "aucune fin de flux"),
        ])

        # Un modèle qui casse en plein flux : la réponse doit se terminer proprement,
        # sinon le navigateur attend indéfiniment la fin d'un flux ouvert (revue du 27/10).
        def flux_qui_casse(question, extraits, aujourdhui, emettre, provenance=False, deuil=False,
                           historique=None, resume=None, fin=False, rappel=False):
            raise RuntimeError("panne simulée du modèle")

        vrai_flux = redaction.rediger_flux
        redaction.rediger_flux = flux_qui_casse
        try:
            morceaux = demander_flux("Tu te souviens de la cornemuse ?")
        finally:
            redaction.rediger_flux = vrai_flux
        scenario("S25", "un flux qui casse se termine proprement", [
            ("le dernier morceau dit la panne",
             bool(morceaux) and morceaux[-1].get("erreur") == "erreur interne",
             str(morceaux[-1:])[:120]),
            ("le flux a bien été fermé", bool(morceaux)),
        ])

        # Le contrôle des contradictions tourne DANS la page (route /api/a-verifier),
        # pas dans une commande : c'est ce qui fait qu'il n'y a rien à lancer.
        controle = get_json(base + "/api/a-verifier").get("controle") or {}
        scenario("S31", "la page reçoit le contrôle des contradictions", [
            ("la route porte le contrôle", "mesures" in controle, str(sorted(controle))),
            ("il regarde la mémoire du bac, pas la vraie",
             controle.get("mesures") == len(faits.lire(avec_annules=False)),
             "%s faits contre %s lus" % (controle.get("mesures"),
                                         len(faits.lire(avec_annules=False)))),
        ])

        # Une contradiction qui arrive dans la mémoire doit remonter d'elle-même.
        vivants_avant = len(faits.lire(avec_annules=False))
        taille = os.path.getsize(faits.FICHIER)
        with open(faits.FICHIER, "a", encoding="utf-8") as flux:
            flux.write("- **28/10/2026** · Gaspard habite à Vire.\n")
            flux.write("- **28/10/2026** · Gaspard habite à Lisieux.\n")
        try:
            avant_tableau = get_json(base + "/api/tableau")
            apres = get_json(base + "/api/a-verifier").get("controle") or {}
            ecarts = apres.get("ecarts") or []
            scenario("S32", "une contradiction neuve remonte dans la page sans rien lancer", [
                ("elle est signalée",
                 any(e["sujet"] == "Gaspard" and e["attribut"] == "ville" for e in ecarts),
                 str(ecarts)),
                ("elle porte les deux valeurs et leurs numéros",
                 any(len([v for v in e["valeurs"]]) >= 2 and
                     all((v["faits"] or [{}])[0].get("numero") is not None for v in e["valeurs"])
                     for e in ecarts if e["sujet"] == "Gaspard"), str(ecarts)),
            ])
            tableau_apres = get_json(base + "/api/tableau")
            scenario("S33", "le tableau de bord compte la mémoire du bac", [
                ("les faits vivants sont comptés, les deux neufs compris",
                 avant_tableau.get("faits", {}).get("vivants") == vivants_avant + 2,
                 "%s contre %s + 2" % (avant_tableau.get("faits"), vivants_avant)),
                ("les fiches du bac sont comptées",
                 avant_tableau.get("fichiers", {}).get("memoire") ==
                 len([n for n in os.listdir(os.path.join(bac, "memoire")) if n.endswith(".md")]),
                 str(avant_tableau.get("fichiers"))),
                ("la phrase du bandeau est lisible",
                 bool(avant_tableau.get("lisible")) and "faits" in avant_tableau.get("lisible", ""),
                 str(avant_tableau.get("lisible"))),
                ("ce qui attend compte la contradiction neuve",
                 (tableau_apres.get("a_relire") or {}).get("contradictions", 0) >= 1,
                 str(tableau_apres.get("a_relire"))),
            ])
        finally:
            with open(faits.FICHIER, "r+", encoding="utf-8") as flux:
                flux.truncate(taille)

        # Corriger un fait depuis la page : l'ancien est barré, le neuf entre.
        cible = faits.lire(avec_annules=False)[-1]
        reponse = poster(base + "/api/faits/corriger",
                         {"numero": cible["numero"], "texte": cible["texte"],
                          "nouveau": "Le fait corrigé depuis la page, plus juste que l'ancien."})
        apres = faits.lire()
        scenario("S34", "corriger un fait depuis la page", [
            ("la réponse dit que c'est fait", reponse.get("ok") is True, str(reponse)[:120]),
            ("l'ancienne ligne est barrée, pas effacée",
             any(f["numero"] == cible["numero"] and f["annule"] for f in apres)),
            ("la correction est vivante",
             any("plus juste que l'ancien" in f["texte"] and not f["annule"] for f in apres)),
        ])

        # Un texte attendu qui ne correspond pas : refus, et rien ne bouge.
        try:
            poster(base + "/api/faits/corriger",
                   {"numero": cible["numero"], "texte": "un texte qui n'est pas là",
                    "nouveau": "Une correction qui ne doit pas passer."})
            refuse = False
        except urllib.error.HTTPError as erreur:
            refuse = erreur.code == 400
        scenario("S35", "corriger refuse une ligne qui a changé", [
            ("le serveur refuse", refuse, "400 attendu"),
            ("aucune ligne n'a été ajoutée par le refus",
             not any("ne doit pas passer" in f["texte"] for f in faits.lire())),
        ])

        # Rétablir défait un barre : un clic malheureux n'est pas définitif.
        poster(base + "/api/faits/retablir", {"numero": cible["numero"], "texte": cible["texte"]})
        scenario("S36", "rétablir défait un barre", [
            ("la ligne redevient vivante",
             any(f["numero"] == cible["numero"] and not f["annule"] for f in faits.lire())),
            ("le geste est daté",
             any("rétabli le" in f["ligne"] for f in faits.lire()
                 if f["numero"] == cible["numero"])),
        ])

        # Une correction de près n'est pas un doublon : c'est le refus que l'utilisateur a
        # vécu le 28/10 (la phrase corrigée ressemblait à celle qu'elle remplaçait).
        cible = faits.lire(avec_annules=False)[-1]
        proche = cible["texte"].replace("plus juste", "mieux dit")
        assert proche != cible["texte"], "la phrase d'essai doit changer"
        try:
            reponse = poster(base + "/api/faits/corriger",
                             {"numero": cible["numero"], "texte": cible["texte"],
                              "nouveau": proche})
            code = 200
        except urllib.error.HTTPError as erreur:
            reponse, code = json.load(erreur), erreur.code
        scenario("S37", "une correction de près n'est pas refusée comme doublon", [
            ("le serveur l'accepte", code == 200 and reponse.get("ok") is True,
             "%s %s" % (code, str(reponse)[:120])),
            ("la phrase corrigée est vivante",
             any(f["texte"] == proche and not f["annule"] for f in faits.lire())),
            ("l'ancienne est barrée", any(f["texte"] == cible["texte"] and f["annule"]
                                          for f in faits.lire())),
            ("une ligne barrée ne montre ni ~~ ni la raison du barre",
             all("~~" not in f["texte"] and "barré le" not in f["texte"]
                 for f in faits.lire() if f["annule"]),
             str([f["texte"][:40] for f in faits.lire() if f["annule"]][:2])),
        ])

        # La copie sur l'autre disque : elle se fait dans le bac, jamais sur le vrai G.
        sauvegarde = poster(base + "/api/sauvegarde", {})
        archives = sorted(os.listdir(externe)) if os.path.isdir(externe) else []
        nom = next((n for n in archives if "a-la-demande" in n), "")
        contenu, abime = [], "aucune archive"
        if nom:
            with zipfile.ZipFile(os.path.join(externe, nom)) as archive:
                abime = archive.testzip()
                contenu = [n for n in archive.namelist() if not n.endswith("/")]
        scenario("S38", "la sauvegarde à la demande laisse une archive relue", [
            ("le serveur l'accepte", sauvegarde.get("ok") is True, str(sauvegarde)[:120]),
            ("l'archive existe", bool(nom), str(archives[:4])),
            ("elle se relit en entier", abime is None, str(abime)),
            ("elle porte les conversations", any(n.startswith("conversations/") for n in contenu),
             str(contenu[:3])),
            ("elle ne recopie pas les archives locales",
             not any(n.startswith("sauvegardes/") for n in contenu), str(len(contenu))),
        ])

        essai = subprocess.run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, 'app'); import serveur\n"
             "with serveur.travail('test'):\n"
             "    pendant = serveur.travaux_en_cours()\n"
             "try:\n"
             "    with serveur.travail('test'):\n"
             "        raise ValueError('casse')\n"
             "except ValueError:\n"
             "    pass\n"
             "print(pendant, serveur.travaux_en_cours())"],
            cwd=bac, capture_output=True, text=True)
        scenario("S40", "un travail de fond se compte, puis se relâche même s'il échoue", [
            ("il est annoncé pendant", "['test'] []" in essai.stdout,
             (essai.stdout + essai.stderr)[-160:]),
            ("l'état du serveur ne cache aucun travail", etat.get("travaux") == [],
             str(etat.get("travaux"))),
        ])

        journal.flush()
        with open(journal.name, encoding="utf-8", errors="replace") as flux:
            trace = flux.read()
        scenario("S20", "le journal du serveur ne recopie aucune question", [
            ("aucune question dans le journal", "cornemuse" not in trace and "Japon" not in trace,
             trace[-200:]),
            ("le serveur a bien reçu des requêtes", "POST /api/demander" in trace, trace[:120]),
        ])
        # Les traits de la voix se retirent depuis la page « sa mémoire », d'un
        # clic : ce qui est retiré ne doit plus être lu par Mnemoptra.
        serveur.traits.ajouter([
            "Il coupe ses phrases et reprend ; ne pas finir à sa place. | d'après la conversation du 2 novembre",
            "Il n'aime pas qu'on lui demande deux fois la même chose. | d'après la conversation du 3 novembre",
        ])
        lus = get_json(base + "/api/traits")
        retire = poster(base + "/api/traits/retirer", {"numero": 1})
        restants = [texte for _, texte in serveur.traits.lignes()]
        scenario("S43", "un trait de la voix se retire d'un clic, et quitte le fichier", [
            ("la page les liste tous les deux", len(lus.get("traits") or []) == 2,
             str(lus)[:160]),
            ("la page donne le fichier qu'elle montre",
             str(lus.get("chemin") or "").endswith("personnage-traits.md"),
             str(lus.get("chemin"))),
            ("le retrait est accepté", retire.get("ok") is True, str(retire)[:120]),
            ("le fichier n'en garde qu'un", len(restants) == 1, str(restants)[:160]),
            ("c'est bien le second qui reste",
             bool(restants) and restants[0].startswith("Il n'aime pas"),
             str(restants)[:160]),
        ])
        # Ce qui est daté se voit et se corrige depuis la page « sa mémoire » : ce
        # qu'il retire ne doit plus être lu par Mnemoptra (03/11/2026).
        serveur.catalogue.ajouter("2026-11-04", "ramener la voiture du pere", "8 h", "Olivier")
        serveur.catalogue.ajouter("2026-11-06", "reunion des parents", "18 h", "ecole")
        vus = get_json(base + "/api/catalogue")
        ajout = poster(base + "/api/catalogue/ajouter",
                       {"date": "2026-11-05", "heure": "9 h", "sujet": "mere",
                        "fait": "telephoner a ma mere"})
        try:
            doublon = poster(base + "/api/catalogue/ajouter",
                             {"date": "2026-11-05", "fait": "telephoner a ma mere"})
        except urllib.error.HTTPError as erreur:
            doublon = {"erreur": "refuse (%s)" % erreur.code}
        try:
            sans_date = poster(base + "/api/catalogue/ajouter",
                               {"date": "demain", "fait": "un truc"})
        except urllib.error.HTTPError as erreur:
            sans_date = {"erreur": "refuse (%s)" % erreur.code}
        retire = poster(base + "/api/catalogue/retirer", {"numero": 1})
        restants = [ligne["fait"] for ligne in serveur.catalogue.lignes()]
        scenario("S46", "ce qui est daté se voit, s'ajoute et se retire depuis la page", [
            ("la page le liste", len(vus.get("faits") or []) == 2, str(vus)[:160]),
            ("et donne le fichier qu'elle montre",
             str(vus.get("chemin") or "").endswith("catalogue.md"), str(vus.get("chemin"))),
            ("un fait s'ajoute", ajout.get("ok") is True, str(ajout)[:120]),
            ("le même fait redit ne s'ajoute pas deux fois",
             (doublon.get("erreur") or "") != "", str(doublon)[:120]),
            ("sans date, il refuse", (sans_date.get("erreur") or "") != "", str(sans_date)[:120]),
            ("le retrait est accepté", retire.get("ok") is True, str(retire)[:120]),
            ("et le fait retire quitte le fichier, les autres restent",
             "ramener la voiture du pere" not in restants and len(restants) == 2,
             str(restants)),
        ])

        # La reponse au fil de l'eau : la page lit des lignes JSON et joue chaque
        # phrase des qu'elle est finie. Le contrat, c'est le dernier objet.
        with urllib.request.urlopen(
                urllib.request.Request(base + "/api/demander/flux",
                                       data=json.dumps({"question": "Raconte-moi la cornemuse."}).encode(),
                                       headers={"Content-Type": "application/json"}),
                timeout=30) as reponse:
            lignes = [ligne for ligne in reponse.read().decode("utf-8").splitlines() if ligne.strip()]
        objets = []
        for ligne in lignes:
            try:
                objets.append(json.loads(ligne))
            except ValueError:
                pass
        dernier = objets[-1] if objets else {}
        scenario("S45", "la reponse arrive au fil de l'eau, et la fin le dit", [
            ("le flux rend des lignes JSON", len(objets) >= 1, str(lignes)[:160]),
            ("la derniere ligne annonce la fin du flux", dernier.get("fin_flux") is True,
             str(dernier)[:160]),
            ("et elle porte la reponse entiere", bool((dernier.get("reponse") or "").strip()),
             str(dernier.get("reponse"))[:120]),
        ])
        # Le « hmm » de retour doit vraiment se telecharger par la page : le
        # serveur ne sert que les fichiers a la racine de app/static/, un
        # sous-dossier ne serait jamais atteint.
        try:
            with urllib.request.urlopen(base + "/hum-1.wav", timeout=10) as reponse:
                hum = reponse.read(4)
                code_hum = reponse.status
        except urllib.error.HTTPError as erreur:
            hum, code_hum = b"", erreur.code
        scenario("S44", "le « hmm » de retour est servi a la page", [
            ("il se telecharge", code_hum == 200, str(code_hum)),
            ("c'est bien un fichier son", hum == b"RIFF", repr(hum)),
        ])
        # Le bouton d'arrêt du lanceur doit RANGER la conversation, pas seulement
        # éteindre : c'est exactement ce qu'il perdait (constaté le 03/11 — le
        # serveur laissait finir le travail en cours, puis s'éteignait sans rien
        # ranger, et une séance fermée par là perdait son résumé et ses règles).
        vider_fil(quatre_tours())
        # Rien à consolider : le rangement ne doit donc appeler aucun modèle ici.
        fil.ecrire_souvenirs_jusqu_a(len(fil.tours()))
        dossier_conversations = (os.environ.get("MNEMOPTRA_CONVERSATIONS")
                                 or os.path.join(bac, "memoire-conversations"))
        avant_conversations = (set(os.listdir(dossier_conversations))
                              if os.path.isdir(dossier_conversations) else set())
        avant_archives = set(os.listdir(fil.DOSSIER))
        traits_avant_passage = len(serveur.traits.lignes())
        quitter = poster(base + "/api/quitter", {})
        eteint = False
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            except OSError:
                eteint = True
                break
            time.sleep(0.2)
        # L'archive d'arrêt s'écrit juste après l'extinction : on lui laisse le temps.
        arret = ""
        for _ in range(60):
            arret = next((n for n in os.listdir(externe) if n.endswith("-arret.zip")), "")
            if arret:
                break
            time.sleep(0.25)
        scenario("S39", "la fermeture s'annonce, sauvegarde et éteint le serveur", [
            ("le serveur l'accepte", quitter.get("ok") is True, str(quitter)[:120]),
            ("il se dit occupé, donc le lanceur ne le coupe pas",
             quitter.get("occupe") is True, str(quitter.get("occupe"))),
            ("il nomme le travail en cours",
             quitter.get("travaux") == ["fin de conversation"], str(quitter.get("travaux"))),
            ("il s'éteint de lui-même", eteint, "port %d encore ouvert" % port),
            ("une archive d'arrêt est laissée", bool(arret), str(os.listdir(externe)[-3:])),
        ])
        apres_conversations = (set(os.listdir(dossier_conversations))
                               if os.path.isdir(dossier_conversations) else set())
        apres_archives = set(os.listdir(fil.DOSSIER))
        scenario("S41", "l'arrêt demandé par le lanceur range la conversation", [
            ("la conversation close est écrite",
             len(apres_conversations - avant_conversations) == 1,
             str(sorted(apres_conversations - avant_conversations))[:120]),
            ("le fil en cours est archivé",
             len(apres_archives - avant_archives) >= 1,
             str(sorted(apres_archives - avant_archives))[:120]),
            ("le fil repart à vide", fil.tours() == [], str(len(fil.tours()))),
        ])
        # L'atelier de la voix se compte au matériau : la conversation fermée
        # vient d'être comptée, et ses tours avec elle.
        racine_bac = os.path.dirname(dossier_conversations)
        chemin_atelier = os.path.join(racine_bac, "memoire-vivante", "atelier-voix.json")
        try:
            with open(chemin_atelier, encoding="utf-8") as fichier:
                compte_atelier = json.load(fichier)
        except (OSError, ValueError):
            compte_atelier = {}
        traits_apres = len(serveur.traits.lignes())
        scenario("S42", "la conversation fermée compte pour l'atelier de la voix", [
            ("la conversation est comptée",
             int(compte_atelier.get("conversations") or 0) >= 1, str(compte_atelier)[:120]),
            ("les tours sont comptés",
             int(compte_atelier.get("tours") or 0) >= 1, str(compte_atelier)[:120]),
            ("sans modèle, aucun trait n'est inventé", traits_apres == traits_avant_passage,
             "%d trait(s) avant, %d après" % (traits_avant_passage, traits_apres)),
        ])
        # Fermer le terminal envoie SIGTERM : la séance doit être rangée comme par le
        # bouton « arrêter ». C'était la seule porte qui ne rangeait pas (sys.exit(0)
        # sur le signal) : une séance fermée par le terminal perdait son résumé, ses
        # règles et ses souvenirs (constaté le 07/11/2026). On relance donc un serveur
        # sur le même bac, on lui donne une conversation ouverte, et on l'éteint par
        # le signal — pas par la route.
        vider_fil(quatre_tours())
        fil.ecrire_souvenirs_jusqu_a(len(fil.tours()))
        avant_conversations = (set(os.listdir(dossier_conversations))
                               if os.path.isdir(dossier_conversations) else set())
        avant_archives = set(os.listdir(fil.DOSSIER))
        port_signal = port_libre()
        # La sauvegarde d'arrêt s'écrit sous un nom à la minute près : deux serveurs
        # éteints dans la même minute écrasent le même fichier (vu ici). Ce qui le
        # prouve est donc la trace du second serveur, pas le nom du fichier.
        trace_signal_chemin = os.path.join(bac, "serveur-sigterm.log")
        journal_signal = open(trace_signal_chemin, "w+", encoding="utf-8")
        second = subprocess.Popen(
            [sys.executable, "-u", os.path.join(bac, "app", "serveur.py"),
             "--port", str(port_signal)],
            stdout=journal_signal, stderr=subprocess.STDOUT,
            env=dict(os.environ, MNEMOPTRA_SAUVEGARDE=externe, MNEMOPTRA_SENS="non",
                     MNEMOPTRA_ETAT=etat_bac))
        vivant = attendre("http://127.0.0.1:%d/api/etat" % port_signal) == 200
        second.terminate()
        sorti, code_sortie = False, None
        try:
            code_sortie = second.wait(timeout=45)
            sorti = True
        except subprocess.TimeoutExpired:
            second.kill()
        journal_signal.close()
        with open(trace_signal_chemin, encoding="utf-8", errors="replace") as fichier:
            trace_signal = fichier.read()
        apres_conversations = (set(os.listdir(dossier_conversations))
                               if os.path.isdir(dossier_conversations) else set())
        apres_archives = set(os.listdir(fil.DOSSIER))
        scenario("S47", "fermer par le terminal range la conversation avant de mourir", [
            ("le serveur répond avant le signal", vivant, "port %d" % port_signal),
            ("il s'éteint de lui-même sur SIGTERM", sorti, "code %s" % (code_sortie,)),
            ("la conversation close est écrite",
             len(apres_conversations - avant_conversations) == 1,
             str(sorted(apres_conversations - avant_conversations))[:120]),
            ("le fil en cours est archivé", len(apres_archives - avant_archives) >= 1,
             str(sorted(apres_archives - avant_archives))[:120]),
            ("l'archive d'arrêt est laissée", "-arret.zip" in trace_signal,
             trace_signal[-160:]),
            ("le fil repart à vide, comme après le bouton arrêter",
             fil.tours() == [], str(len(fil.tours()))),
        ])
    finally:
        processus.terminate()
        try:
            processus.wait(timeout=5)
        except subprocess.TimeoutExpired:
            processus.kill()
        journal.close()


def scenarios_reseau():
    """Facultatif : trois vérifications de bout en bout avec le vrai modèle, 6 appels au plus."""
    if not redaction.disponible():
        print("IGNORÉ  R1-R3  pas de clé DeepSeek : le chemin réseau n'est pas éprouvé")
        return
    os.environ.pop("MNEMOPTRA_SANS_RESEAU", None)
    appels = [0]
    vrai = redaction.rediger

    def compte(*args, **kwargs):
        appels[0] += 1
        if appels[0] > 6:
            raise RuntimeError("le banc refuse plus de six appels réseau")
        return vrai(*args, **kwargs)

    redaction.rediger = compte
    try:
        essais = [
            ("R1", "le fait précis revient dans une vraie réponse", "La scie à ruban de l'atelier, elle date de quand ?", "1987"),
            ("R2", "il se souvient de la cornemuse", "Tu te souviens de la cornemuse ?", "cornemuse"),
            ("R3", "un récapitulatif reprend la conversation close", "Résume-moi ce qu'on s'est dit hier", "sainte-croix"),
        ]
        for code, intention, question, attendu in essais:
            vider_fil()
            reponse = demander(question, rediger=True)
            texte = (reponse.get("reponse") or "")
            scenario(code + " (réseau)", intention, [
                ("le modèle répond", reponse.get("mode") == "redige", str(reponse)[:160]),
                ("la réponse s'appuie sur la mémoire", attendu in texte.lower(), texte[:200]),
            ])
    except Exception as erreur:
        scenario("R1 (réseau)", "les vérifications réseau vont jusqu'au bout", [
            ("aucune panne", False, "%s: %s" % (type(erreur).__name__, str(erreur)[:200]))])
    finally:
        redaction.rediger = vrai
        os.environ["MNEMOPTRA_SANS_RESEAU"] = "1"
    print("        appels réseau utilisés : %d / 6" % appels[0])


def principal(argv=None):
    analyseur = argparse.ArgumentParser(description="Banc des scénarios de mémoire de Mnemoptra")
    analyseur.add_argument("--garder", action="store_true", help="garde le bac à sable sur disque")
    analyseur.add_argument("--reseau", action="store_true",
                           help="ajoute trois vérifications avec le vrai modèle (6 appels au plus)")
    arguments = analyseur.parse_args(argv)

    avant = etat_reel()
    bac = construire_bac()
    print("Banc de scénarios — mémoire fabriquée, hors ligne")
    print("bac à sable : %s" % bac)
    try:
        charger(bac)
        ecrire_notes(bac)
        groupe("S00", "les scénarios hors ligne vont au bout", scenarios_hors_ligne, bac)
        groupe("S00", "les scénarios de contradictions vont au bout", scenarios_contradictions)
        groupe("S00", "les scénarios serveur vont au bout", scenarios_serveur, bac)
        if arguments.reseau:
            groupe("R0", "les vérifications réseau vont au bout", scenarios_reseau)
        apres = etat_reel()
        scenario("S21", "la mémoire réelle n'a pas bougé", [
            ("aucun fichier privé n'a changé", avant == apres,
             str([(nom, taille) for nom, taille, _ in set(avant).symmetric_difference(apres)][:5])),
            ("aucun compteur privé n'a changé",
             [c for c in apres if c[0] in COMPTEURS_PRIVES]
             == [c for c in avant if c[0] in COMPTEURS_PRIVES]),
        ])
    finally:
        if arguments.garder:
            print("bac conservé : %s" % bac)
        elif not supprimer(bac):
            print("bac non supprimé (chemin inattendu) : %s" % bac)

    print("")
    print("PASS = %d   ÉCHEC = %d" % (reussis, echoues))
    return 1 if echoues else 0


if __name__ == "__main__":
    sys.exit(principal())
