"""La fiche de notation des souvenirs — huit champs, une grille fermée.

Un souvenir ne se range pas seulement par mots : il a une couleur (valence), un
poids (intensité), une délicatesse (ce qu'on peut en dire et quand), des
personnes, un thème, une date d'événement (distincte de la date d'écriture), un
statut (un moment vécu, un fait, un schéma) et une fiabilité (non relu, relu,
corrigé).

Rien n'est jamais effacé : une note se corrige et la correction porte sa date et
son auteur. Le magasin des notes vit dans memoire-notation/notes.json
(versionné, il ne change que quand on note ou corrige) ; les compteurs d'usage
(nombre de rappels, date du dernier rappel) vivent hors Git, avec le fil, parce
qu'ils changent à chaque réponse.

Les conversations triées ne sont pas notées par le modèle (919 extraits, ce
serait du bruit) : elles reçoivent des marques calculées — personnes, thème,
date — que l'on dit telles quelles.
"""
import hashlib
import json
import os
import re
import threading
from datetime import date, datetime

RACINE = (os.environ.get("MNEMOPTRA_RACINE")
          or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VERSION_GRILLE = 1

DOSSIER_NOTES = (os.environ.get("MNEMOPTRA_NOTATION")
                 or os.path.join(RACINE, "memoire-notation"))
FICHIER_NOTES = os.path.join(DOSSIER_NOTES, "notes.json")

DONNEES = (os.environ.get("MNEMOPTRA_DONNEES")
           or os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra"))
FICHIER_USAGE = os.path.join(DONNEES, "notation-usage.json")

# -- la grille, fermée : les repères sont écrits, pas devinés ----------------
VALENCES = ("positive", "negative", "ambivalente")

INTENSITES = {
    1: "un détail de la vie, ni chaud ni froid",
    2: "ça compte un peu : une journée racontée, un petit agacement",
    3: "ça compte : un moment partagé, une décision, une contrariété réelle",
    4: "ça pèse : une inquiétude pour un enfant, une dispute, une peur",
    5: "ça engage : un deuil, une séparation, une blessure de fond",
}

DELICATESSES = {
    1: "on peut en parler librement, même sans précaution",
    2: "à aborder avec ménagement, et seulement si le sujet vient",
    3: "ne pas évoquer sans qu'il ouvre lui-même la porte",
}

THEMES = ("identite", "famille", "enfants", "deuil", "couple", "sante",
          "travail", "ecriture", "emotions", "amis", "lieux", "quotidien")

STATUTS = ("episode", "fait", "schema")
FIABILITES = ("non relu", "relu", "corrige")

# Les champs qu'une note porte ; les trois derniers sont des marques de
# méthode, pas des jugements.
CHAMPS = ("valence", "intensite", "delicatesse", "personnes", "theme", "quand",
          "statut", "fiabilite")

AFFICHAGE = {
    "valence": {"positive": "positive", "negative": "négative", "ambivalente": "ambivalente"},
    "statut": {"episode": "un moment vécu", "fait": "un fait", "schema": "un trait de caractère"},
    "fiabilite": {"non relu": "non relu", "relu": "relu", "corrige": "corrigé"},
    "delicatesse": {1: "libre", 2: "avec ménagement", 3: "portes fermées"},
}

# Dossiers dont les documents se notent. donnees/ reste dehors : les
# conversations triées ne sont pas notées par le modèle.
DOSSIERS = ("memoire", "memoire-etendue", "memoire-episodique", "memoire-vivante")

# Les personnes de la vie de l'utilisateur : on ne les devine pas. Elles se
# déclarent une par ligne dans memoire/personnes.md (la première ligne est
# l'utilisateur lui-même). Au départ le fichier n'existe pas : le programme ne
# marque alors aucune personne — une marque calculée qui invente une personne est
# pire qu'une marque absente.
MOI = "l'utilisateur"


def _personnes_declarees():
    """Les noms déclarés dans memoire/personnes.md.

    Une ligne par personne, ou un lien (« ma fille : Camille ») dont on retient le
    nom. Les commentaires et les lignes vides sont ignorés.
    """
    chemin = os.path.join(RACINE, "memoire", "personnes.md")
    try:
        with open(chemin, encoding="utf-8") as flux:
            lignes = list(flux)
    except OSError:
        return ()
    noms = []
    for ligne in lignes:
        ligne = ligne.strip(" -\t\r\n")
        if not ligne or ligne.startswith("#"):
            continue
        if ":" in ligne:
            _, _, noms_du_lien = ligne.partition(":")
            noms.extend(n.strip() for n in noms_du_lien.split(",") if n.strip())
        else:
            noms.append(ligne)
    return tuple(noms)


PERSONNES = _personnes_declarees() or (MOI,)

THEMES_PAR_MOT = (
    ("deuil", ("père", "papa", "mère", "maman", "obsèques", "enterrement", "hommage",
               "deuil", "mort", "décès")),
    ("enfants", ("fils", "fille", "enfant", "enfants", "collège", "lycée", "école")),
    ("couple", ("séparation", "couple", "divorce", "mariage", "amour", "rupture")),
    ("sante", ("médecin", "santé", "douleur", "sommeil", "fatigue", "arrêt", "corps",
               "maladie", "hôpital")),
    ("travail", ("travail", "métier", "bureau", "collègue", "patron", "classe",
                 "élève", "inspection", "entretien")),
    ("ecriture", ("roman", "poème", "écriture", "écrire", "chapitre", "nouvelle")),
    ("emotions", ("tristesse", "colère", "peur", "joie", "émotion", "image", "honte", "fierté")),
    ("amis", ("ami", "amie", "copain", "copine", "invité", "voisin", "collègue")),
    ("lieux", ("maison", "appartement", "voyage", "ville", "jardin", "plage", "montagne")),
    ("quotidien", ("voiture", "argent", "facture", "courses", "cuisine", "travaux", "ordinateur")),
    ("famille", ("frère", "sœur", "mère", "famille", "parents", "cousin", "tante")),
)

VOIX = threading.Lock()
_CACHE = {"signature": None, "notes": {}}


# -- petites plomberies ------------------------------------------------------
def _ecrire_atomique(chemin, texte):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    temporaire = chemin + ".part"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        fichier.write(texte)
    os.replace(temporaire, chemin)


def _texte_section(texte, section):
    """Le texte d une section (« ## Titre »), ou None si elle a disparu."""
    if not section:
        return None
    lignes = str(texte).split(chr(10))
    debut = None
    for i, ligne in enumerate(lignes):
        if ligne.startswith("## ") and ligne[3:].strip() == str(section).strip():
            debut = i
            break
    if debut is None:
        return None
    fin = len(lignes)
    for j in range(debut + 1, len(lignes)):
        if lignes[j].startswith("## "):
            fin = j
            break
    return chr(10).join(lignes[debut:fin])


def _empreinte_section(texte, section):
    """L empreinte du seul passage note : changer le reste du fichier ne la perime pas."""
    corps = _texte_section(texte, section)
    return empreinte(corps) if corps else ""


def empreinte(texte):
    """L'empreinte du document au moment où on l'a noté : si le texte change,
    la note est périmée et le dit."""
    return hashlib.sha1(texte.encode("utf-8", "replace")).hexdigest()


def cle(rel, section=""):
    rel = (rel or "").replace(os.sep, "/").strip("/")
    section = " ".join(str(section or "").split())
    return rel + ("#" + section if section else "")


def _charger():
    try:
        infos = os.stat(FICHIER_NOTES)
    except OSError:
        _CACHE["signature"] = None
        _CACHE["notes"] = {}
        return {"version": VERSION_GRILLE, "documents": {}}
    signature = (infos.st_mtime_ns, infos.st_size)
    if signature == _CACHE["signature"]:
        return {"version": VERSION_GRILLE, "documents": dict(_CACHE["notes"])}
    try:
        with open(FICHIER_NOTES, encoding="utf-8") as fichier:
            donnees = json.load(fichier)
    except (OSError, ValueError):
        donnees = {}
    documents = donnees.get("documents")
    if not isinstance(documents, dict):
        documents = {}
    # Une seule note mal formee (valeur qui n est pas un objet) faisait tomber
    # l index entier en 500 : on ignore les entrees illisibles, une par une.
    documents = {cle_note: valeur for cle_note, valeur in documents.items()
                 if isinstance(valeur, dict)}
    _CACHE["signature"] = signature
    _CACHE["notes"] = dict(documents)
    return {"version": donnees.get("version", VERSION_GRILLE),
            "documents": dict(documents)}


def _enregistrer(documents):
    donnees = {"version": VERSION_GRILLE,
               "grille": {"valences": list(VALENCES), "intensites": INTENSITES,
                          "delicatesses": DELICATESSES, "themes": list(THEMES),
                          "statuts": list(STATUTS), "fiabilites": list(FIABILITES)},
               "documents": documents}
    _ecrire_atomique(FICHIER_NOTES, json.dumps(donnees, ensure_ascii=False, indent=2,
                                               sort_keys=True) + "\n")
    _CACHE["signature"] = None


# -- lecture et validation ---------------------------------------------------
def valider(champs):
    """Rend la liste des défauts ; vide si la note est dans la grille."""
    defauts = []
    valence = champs.get("valence", "")
    if valence and valence not in VALENCES:
        defauts.append("valence inconnue : %r" % (valence,))
    for nom, bornes in (("intensite", (1, 5)), ("delicatesse", (1, 3))):
        valeur = champs.get(nom)
        if valeur in (None, ""):
            continue
        try:
            entier = int(valeur)
        except (TypeError, ValueError):
            defauts.append("%s n'est pas un entier : %r" % (nom, valeur))
            continue
        if not bornes[0] <= entier <= bornes[1]:
            defauts.append("%s hors de %d-%d : %d" % (nom, bornes[0], bornes[1], entier))
    personnes = champs.get("personnes", [])
    if personnes and not isinstance(personnes, list):
        defauts.append("personnes doit être une liste")
    elif isinstance(personnes, list):
        if len(personnes) > 6:
            defauts.append("trop de personnes (6 au plus)")
        for personne in personnes:
            if not isinstance(personne, str) or not 2 <= len(personne.strip()) <= 40:
                defauts.append("personne invalide : %r" % (personne,))
    theme = champs.get("theme", "")
    if theme and theme not in THEMES:
        defauts.append("thème hors liste : %r" % (theme,))
    quand = str(champs.get("quand", "") or "")
    if quand and not re.match(r"^\d{4}(-\d{2}(-\d{2})?)?$", quand):
        defauts.append("quand doit être AAAA, AAAA-MM ou AAAA-MM-JJ : %r" % (quand,))
    statut = champs.get("statut", "")
    if statut and statut not in STATUTS:
        defauts.append("statut inconnu : %r" % (statut,))
    fiabilite = champs.get("fiabilite", "")
    if fiabilite and fiabilite not in FIABILITES:
        defauts.append("fiabilité inconnue : %r" % (fiabilite,))
    return defauts


def noter(rel, champs, section="", par="modele", texte=None, fusion=False):
    """Écrit une note validée. Rend (note, []) ou (None, défauts).

    fusion=True : ne change que les champs fournis (corriger un seul champ
    depuis la page ne doit pas effacer les autres).
    """
    if fusion:
        ancienne = note(rel, section) or {}
        base = {nom: ancienne[nom] for nom in CHAMPS if nom in ancienne}
        base.update({nom: valeur for nom, valeur in champs.items() if valeur is not None})
        champs = base
    defauts = valider(champs)
    if defauts:
        return None, defauts
    if texte is None:
        chemin = os.path.join(RACINE, rel)
        with open(chemin, encoding="utf-8", errors="replace") as fichier:
            texte = fichier.read()
    ecrite = {
        "valence": champs.get("valence", ""),
        "intensite": int(champs["intensite"]) if champs.get("intensite") not in (None, "") else 0,
        "delicatesse": int(champs["delicatesse"]) if champs.get("delicatesse") not in (None, "") else 0,
        "personnes": [p.strip() for p in (champs.get("personnes") or []) if str(p).strip()],
        "theme": champs.get("theme", ""),
        "quand": str(champs.get("quand", "") or ""),
        "statut": champs.get("statut", ""),
        "fiabilite": champs.get("fiabilite", "non relu"),
        "note_version": VERSION_GRILLE,
        "note_le": date.today().isoformat(),
        "par": par,
        "empreinte": empreinte(texte),
        "empreinte_section": _empreinte_section(texte, section),
    }
    with VOIX:
        donnees = _charger()
        documents = donnees["documents"]
        k = cle(rel, section)
        ancien = documents.get(k)
        if ancien:
            # On ne perd pas la note d'avant : elle reste dans l'historique,
            # comme une correction de fiche.
            _garder_historique(rel, section, ancien)
        documents[k] = ecrite
        _enregistrer(documents)
    return ecrite, []


HISTORIQUE = (os.environ.get("MNEMOPTRA_HISTORIQUE")
              or os.path.join(RACINE, "memoire-historique", "notation"))


def _garder_historique(rel, section, ancien):
    dossier = HISTORIQUE
    nom = date.today().isoformat() + "-" + (rel + ("--" + section if section else "")
                                           ).replace("/", "-") + ".json"
    chemin = os.path.join(dossier, nom)
    compteur = 2
    while os.path.exists(chemin):
        chemin = os.path.join(dossier, nom[:-5] + "-" + str(compteur) + ".json")
        compteur += 1
    _ecrire_atomique(chemin, json.dumps(ancien, ensure_ascii=False, indent=2) + "\n")


def note(rel, section=""):
    """La note de la section, ou à défaut celle du document ; None si non noté."""
    documents = _charger()["documents"]
    if section:
        trouvee = documents.get(cle(rel, section))
        if trouvee:
            trouvee = dict(trouvee)
            trouvee["portee"] = "section"
            return trouvee
    trouvee = documents.get(cle(rel))
    if trouvee:
        trouvee = dict(trouvee)
        trouvee["portee"] = "document"
        return trouvee
    return None


def toutes():
    return _charger()["documents"]


def perimee(rel, texte, section=""):
    """La note existe-t-elle, et porte-t-elle encore sur ce texte ?

    Pour une section, on ne retombe PAS sur la note du document : une section
    jamais notée n'a pas de note, même quand son document en a une. Sans cette
    distinction, une section ajoutée après coup ne recevait jamais la sienne
    (le document, frais, la faisait passer pour notée) — trouvé le 27/10 en
    écrivant le test de la protection des notes corrigées.
    """
    if section:
        trouvee = _charger()["documents"].get(cle(rel, section))
    else:
        trouvee = note(rel, "")
    if not trouvee:
        return True
    connue = trouvee.get("empreinte_section") or ""
    if connue:
        corps = _texte_section(texte, section)
        if corps:
            return connue != empreinte(corps)
    # Ancienne note, sans empreinte de passage : on retombe sur le fichier.
    return trouvee.get("empreinte") != empreinte(texte)


def documents():
    """Les documents qui se notent, avec leur texte."""
    trouves = []
    for dossier in DOSSIERS:
        base = os.path.join(RACINE, dossier)
        if not os.path.isdir(base):
            continue
        for racine, _, noms in os.walk(base):
            for nom in sorted(noms):
                if not nom.endswith(".md"):
                    continue
                chemin = os.path.join(racine, nom)
                rel = os.path.relpath(chemin, RACINE).replace(os.sep, "/")
                try:
                    with open(chemin, encoding="utf-8", errors="replace") as fichier:
                        texte = fichier.read()
                except OSError:
                    continue
                trouves.append({"chemin": rel, "texte": texte})
    return trouves


def entete_du(texte):
    """Les champs de l'en-tête Markdown, sans dépendre de l'index."""
    champs = {}
    if not texte.startswith("---"):
        return champs
    fin = texte.find("\n---", 3)
    if fin < 0:
        return champs
    for ligne in texte[3:fin].splitlines():
        if ":" in ligne:
            c, v = ligne.split(":", 1)
            champs[c.strip().lower()] = v.strip().strip('"').strip("'")
    return champs


def est_notable(rel, texte):
    """Quels documents passent par le modèle : fiches et souvenirs, pas les
    conversations triées (marques calculées) ni les fichiers de service."""
    dossier = rel.split("/")[0]
    nom = os.path.basename(rel)
    entete = entete_du(texte)
    if entete.get("type") == "conversation":
        return False
    if dossier == "memoire":
        return nom not in ("README.md", "PLAN-ENTRETIEN.md", "99-sommaire.md")
    if dossier == "memoire-episodique":
        return True
    if dossier == "memoire-etendue":
        return entete.get("type") == "fiche"
    return False


def a_noter():
    """Ce qui manque : documents neufs, notes périmées."""
    manquants = []
    for document in documents():
        if not est_notable(document["chemin"], document["texte"]):
            continue
        texte = document["texte"]
        if not note(document["chemin"]):
            manquants.append({"chemin": document["chemin"], "section": "",
                              "motif": "jamais noté"})
            continue
        if perimee(document["chemin"], texte):
            manquants.append({"chemin": document["chemin"], "section": "",
                              "motif": "texte modifié depuis la note"})
    return manquants


# -- marques calculées : pour les conversations, pas de modèle ---------------
def marques(rel, texte):
    """Ce qu'on peut dire d'une conversation sans la faire lire par le modèle."""
    bas = texte.lower()
    personnes = [p for p in PERSONNES if p.lower() in bas]
    theme = ""
    for nom, mots in THEMES_PAR_MOT:
        if any(mot in bas for mot in mots):
            theme = nom
            break
    m = re.search(r"(\d{4})-(\d{2})-\d{2}", os.path.basename(rel))
    quand = (m.group(1) + "-" + m.group(2)) if m else ""
    return {"personnes": personnes, "theme": theme, "quand": quand,
            "calculee": True}


def note_ou_marques(rel, section=""):
    trouvee = note(rel, section)
    if trouvee:
        return trouvee
    if rel.startswith("memoire-etendue/") or rel.startswith("donnees/"):
        chemin = os.path.join(RACINE, rel)
        try:
            with open(chemin, encoding="utf-8", errors="replace") as fichier:
                texte = fichier.read()
        except OSError:
            return None
        return marques(rel, texte)
    return None


# -- les compteurs d'usage, hors Git ----------------------------------------
def usage():
    try:
        with open(FICHIER_USAGE, encoding="utf-8") as fichier:
            donnees = json.load(fichier)
    except (OSError, ValueError):
        donnees = {}
    return donnees if isinstance(donnees, dict) else {}


def pointer(extraits):
    """Un rappel de plus pour chaque document effectivement servi.

    Écrit une fois par réponse, jamais dans le magasin versionné : ce compteur
    change à chaque conversation, il n'a rien à faire dans un commit.
    """
    compte = {}
    for extrait in extraits or []:
        chemin = (extrait.get("chemin") or "").strip()
        if chemin:
            compte[chemin] = compte.get(chemin, 0) + 1
    if not compte:
        return {}
    with VOIX:
        donnees = usage()
        maintenant = datetime.now().isoformat(timespec="seconds")
        for chemin, nombre in compte.items():
            entree = donnees.get(chemin)
            if not isinstance(entree, dict):
                entree = {"rappels": 0, "dernier_rappel": ""}
            entree["rappels"] = int(entree.get("rappels", 0)) + nombre
            entree["dernier_rappel"] = maintenant
            donnees[chemin] = entree
        _ecrire_atomique(FICHIER_USAGE, json.dumps(donnees, ensure_ascii=False,
                                                   indent=2, sort_keys=True) + "\n")
    return compte


def grille():
    """La grille telle que la page la montre : rien n'est écrit deux fois."""
    return {"version": VERSION_GRILLE, "valences": list(VALENCES),
            "intensites": {str(n): texte for n, texte in INTENSITES.items()},
            "delicatesses": {str(n): texte for n, texte in DELICATESSES.items()},
            "themes": list(THEMES), "statuts": list(STATUTS),
            "fiabilites": list(FIABILITES),
            "affichage": {"statut": AFFICHAGE["statut"],
                          "fiabilite": AFFICHAGE["fiabilite"],
                          "delicatesse": {str(n): texte for n, texte in AFFICHAGE["delicatesse"].items()}}}


def usage_de(rel):
    entree = usage().get(rel)
    if not isinstance(entree, dict):
        entree = {}
    try:
        rappels = int(entree.get("rappels", 0))
    except (TypeError, ValueError):
        rappels = 0
    return {"rappels": rappels,
            "dernier_rappel": entree.get("dernier_rappel", "")}


def etat():
    """Ce que la page et /api/etat peuvent dire de la notation."""
    notables = [d for d in documents() if est_notable(d["chemin"], d["texte"])]
    faites = sum(1 for d in notables if note(d["chemin"]))
    return {"version": VERSION_GRILLE, "documents": len(notables),
            "notes": len(toutes()), "documents_notes": faites,
            "a_noter": len(a_noter()), "themes": list(THEMES)}
