"""Les profils du Mnemoptra — plusieurs personnes, plusieurs mémoires.

Un profil n'est pas un compte : c'est un prénom, un genre, une voix, un prompt et,
surtout, **la mémoire qu'il désigne**. Deux profils peuvent désigner la même mémoire —
c'est ainsi qu'on change de rôle et de voix en gardant les faits, sans rien recopier.

Le registre vit hors de toute mémoire (~/.local/share/mnemoptra/profils.json), parce
que le superadmin doit voir tout le monde, y compris les profils dont il ne connaît
pas le mot de passe. Ce qu'il garde d'un profil : son prénom, son genre, le moteur et
la voix (réglages propres au profil), le prompt, les deux chemins (mémoire et données),
le drapeau superadmin et l'empreinte du mot de passe — jamais le mot de passe.

Un mot de passe tient lieu de verrou, pas de serrure : les dossiers d'une mémoire
restent lisibles sur le disque. Il est là pour dissuader, et la sortie de secours est
assumée (app/motdepasse.py, et le superadmin qui ouvre n'importe quel profil).

    profils.amorcer()                     le profil de départ, s'il n'y en a aucun
    profils.lister()                      tous les profils, sans les empreintes
    profils.publics()                     ce que la page de connexion a le droit de savoir
    profils.creer(...)                   un nouveau profil, avec son dossier
    profils.modifier(slug, ...)          changer un champ
    profils.supprimer(slug)              retirer le profil (la mémoire reste)
    profils.connexion(slug, mot_de_passe)  (ok, message)
    profils.environnement(slug)          les variables à poser avant de servir
    profils.courant()                    le profil de ce processus, ou ""
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import unicodedata

_DOSSIER_DONNEES = os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra")

CHEMIN = (os.environ.get("MNEMOPTRA_PROFILS")
          or os.path.join(_DOSSIER_DONNEES, "profils.json"))
DOSSIER_PROFILS = (os.environ.get("MNEMOPTRA_DOSSIER_PROFILS")
                   or os.path.join(_DOSSIER_DONNEES, "profils"))
DOSSIER_PROMPTS = (os.environ.get("MNEMOPTRA_PROMPTS")
                   or os.path.join(_DOSSIER_DONNEES, "prompts"))

GENRES = {"m": "un homme", "f": "une femme", "n": ""}
MOTEURS = ("kyutai", "zonos", "studio")
MOTEUR_DEFAUT = "kyutai"
SOCLE = "socle"          # le prompt écrit dans le code, jamais dans la banque
PLANCHER = 4             # un mot de passe plus court ne dissuade personne
SCHEMA = 1

# Le verrou de connexion n'est pas une serrure : cinq essais manqués, une pause.
# Il vit en mémoire du processus — un redémarrage remet le compteur à zéro, ce qui
# est le comportement voulu d'un verrou dissuasif, pas d'un pare-feu.
ESSAIS_MAX = 5
PAUSE = 30.0
_ESSAIS = {}
_VERROU = threading.Lock()


def _vide():
    return {"schema": SCHEMA, "profils": {}}


def _lire():
    """Le registre ; un fichier absent, muet ou abîmé rend un registre vide."""
    try:
        with open(CHEMIN, encoding="utf-8") as flux:
            donnees = json.load(flux)
    except (OSError, ValueError):
        return _vide()
    if not isinstance(donnees, dict) or not isinstance(donnees.get("profils"), dict):
        return _vide()
    donnees.setdefault("schema", SCHEMA)
    return donnees


def _ecrire(donnees):
    """Écrit le registre d'un coup (temporaire puis rename), lisible du seul propriétaire.

    Il porte des empreintes : 0600, même si le poste est monoposte.
    """
    dossier = os.path.dirname(CHEMIN)
    os.makedirs(dossier, exist_ok=True)
    temporaire = CHEMIN + ".part"
    with open(temporaire, "w", encoding="utf-8") as flux:
        json.dump(donnees, flux, ensure_ascii=False, indent=2)
    try:
        os.chmod(temporaire, 0o600)
    except OSError:
        pass
    os.replace(temporaire, CHEMIN)
    return donnees


# -- noms ------------------------------------------------------------------
def sans_accent(texte):
    decompose = unicodedata.normalize("NFKD", texte or "")
    return "".join(c for c in decompose if not unicodedata.combining(c))


def slugifier(nom):
    """« Stéphanie » → « stephanie » ; vide plutôt qu'un slug laid."""
    base = re.sub(r"[^a-z0-9]+", "-", sans_accent(nom).lower()).strip("-")
    return base[:40]


def _slug_libre(registre, nom):
    base = slugifier(nom) or "profil"
    slug, numero = base, 2
    while slug in registre["profils"]:
        slug, numero = "%s-%d" % (base, numero), numero + 1
    return slug


# -- empreintes ------------------------------------------------------------
def empreinte(mot_de_passe):
    """L'empreinte d'un mot de passe : scrypt, sel tiré au hasard, jamais en clair."""
    sel = secrets.token_bytes(16)
    derive = hashlib.scrypt((mot_de_passe or "").encode("utf-8"), salt=sel,
                            n=2 ** 14, r=8, p=1, dklen=32, maxmem=64 * 1024 * 1024)
    return "scrypt$16384$8$1$%s$%s" % (
        base64.urlsafe_b64encode(sel).decode().rstrip("="),
        base64.urlsafe_b64encode(derive).decode().rstrip("="))


def verifier_empreinte(mot_de_passe, rangee):
    """Le mot de passe correspond-il à l'empreinte ? Une empreinte illisible refuse."""
    try:
        methode, n, r, p, sel, attendu = (rangee or "").split("$")
        if methode != "scrypt":
            return False
        sel = base64.urlsafe_b64decode(sel + "=" * (-len(sel) % 4))
        attendu = base64.urlsafe_b64decode(attendu + "=" * (-len(attendu) % 4))
        derive = hashlib.scrypt((mot_de_passe or "").encode("utf-8"), salt=sel,
                                n=int(n), r=int(r), p=int(p), dklen=len(attendu),
                                maxmem=64 * 1024 * 1024)
    except (ValueError, TypeError, MemoryError):
        return False
    return hmac.compare_digest(derive, attendu)


# -- ce que les pages ont le droit de savoir -------------------------------
def _nu(profil):
    """Le profil sans l'empreinte : c'est ce qu'on envoie à une page.

    « verrou » dit seulement qu'il y a un mot de passe — la page de connexion en a
    besoin, et personne n'a besoin de l'empreinte elle-même.
    """
    copie = dict(profil)
    copie["verrou"] = bool(copie.pop("empreinte", ""))
    return copie


def lister():
    registre = _lire()
    return sorted(
        [dict(slug=slug, **_nu(profil)) for slug, profil in registre["profils"].items()],
        key=lambda p: (not p.get("superadmin"), p["nom"].lower()))


def publics():
    """Ce que la page de connexion affiche : les prénoms, et s'ils ont un verrou."""
    return [{"slug": slug, "nom": p.get("nom") or slug,
             "genre": p.get("genre") or "n", "verrou": bool(p.get("empreinte"))}
            for slug, p in _lire()["profils"].items()]


def lire(slug):
    profil = _lire()["profils"].get(slug or "")
    return _nu(profil) if profil else {}


def existe(slug):
    return (slug or "") in _lire()["profils"]


def personnage(slug):
    """La ligne que le modèle reçoit pour savoir qui il est.

    Vide pour le profil de départ : le socle dit déjà « tu es le miroir », et lui
    ajouter « tu t'appelles Miroir » ne dit rien de plus.
    """
    profil = _lire()["profils"].get(slug or "")
    if not profil:
        return ""
    nom = (profil.get("nom") or "").strip()
    if not nom or sans_accent(nom).lower() in ("miroir", "moi"):
        return ""
    genre = GENRES.get(profil.get("genre") or "n", "")
    if genre:
        return "Tu t'appelles %s. Tu es %s : quand tu parles de toi, tu parles au %s." % (
            nom, genre, "masculin" if profil.get("genre") == "m" else "féminin")
    return "Tu t'appelles %s." % nom


# -- écriture --------------------------------------------------------------
RACINE_CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def dans_le_code(chemin):
    """Vrai si ce chemin est dans l'arbre du programme — le dépôt public, ou son clone.

    Un profil désigne une mémoire ; cette mémoire est à la personne, donc hors du
    dossier du programme : ce qui est dans le dépôt part chez tout le monde au
    prochain envoi. Le 03/12, la tuile du lanceur lançait le serveur depuis le
    dépôt, et le profil de départ aurait pris la racine du dépôt pour mémoire.
    """
    if not chemin:
        return False
    chemin = os.path.abspath(os.path.expanduser(str(chemin)))
    return chemin == RACINE_CODE or chemin.startswith(RACINE_CODE + os.sep)


def _verifier_champs(nom=None, genre=None, moteur=None, prompt=None):
    if nom is not None and not (nom or "").strip():
        return "il faut un prénom"
    if genre is not None and genre not in GENRES:
        return "genre inconnu"
    if moteur is not None and moteur not in MOTEURS:
        return "moteur de voix inconnu"
    if prompt is not None:
        if prompt != SOCLE and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", prompt or ""):
            return "nom de prompt invalide"
    return ""


def creer(nom, genre="n", superadmin=False, mot_de_passe="", prompt=SOCLE,
          moteur=MOTEUR_DEFAUT, memoire=None, donnees=None):
    """Crée un profil et ses deux dossiers. Rend (ok, message, slug)."""
    faute = _verifier_champs(nom=nom, genre=genre, moteur=moteur, prompt=prompt)
    if faute:
        return False, faute, ""
    if mot_de_passe and len(mot_de_passe) < PLANCHER:
        return False, "mot de passe trop court (%d caractères au moins)" % PLANCHER, ""
    registre = _lire()
    slug = _slug_libre(registre, nom)
    base = os.path.join(DOSSIER_PROFILS, slug)
    memoire = os.path.abspath(memoire or os.path.join(base, "memoire"))
    donnees = os.path.abspath(donnees or os.path.join(base, "donnees"))
    if dans_le_code(memoire):
        return False, ("la mémoire d'un profil ne vit pas dans le dossier du programme : "
                       "donne-lui un dossier à part, il ne partira pas avec le code"), ""
    for dossier in (memoire, donnees):
        try:
            os.makedirs(dossier, exist_ok=True)
        except OSError:
            return False, "dossier impossible à créer : %s" % dossier, ""
    registre["profils"][slug] = {
        "nom": nom.strip(),
        "genre": genre,
        "moteur": moteur,
        "prompt": prompt,
        "memoire": memoire,
        "donnees": donnees,
        "superadmin": bool(superadmin),
        "empreinte": empreinte(mot_de_passe) if mot_de_passe else "",
        "cree_le": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    _ecrire(registre)
    return True, "profil créé", slug


def modifier(slug, **champs):
    """Change un ou plusieurs champs. Rend (ok, message)."""
    registre = _lire()
    profil = registre["profils"].get(slug or "")
    if not profil:
        return False, "profil inconnu"
    connus = ("nom", "genre", "moteur", "prompt", "memoire", "donnees", "superadmin")
    inconnus = [c for c in champs if c not in connus]
    if inconnus:
        return False, "champ inconnu : %s" % ", ".join(inconnus)
    faute = _verifier_champs(nom=champs.get("nom"), genre=champs.get("genre"),
                             moteur=champs.get("moteur"), prompt=champs.get("prompt"))
    if faute:
        return False, faute
    nouveau_slug = slug
    if "nom" in champs:
        nom = champs["nom"].strip()
        if slugifier(nom) != slug and slugifier(nom) and slugifier(nom) not in registre["profils"]:
            # Renommer « stephanie » en « Stephanie » ne change pas le dossier ; un
            # prénom vraiment différent change le slug, donc l'identité de connexion.
            nouveau_slug = slugifier(nom)
    for champ, valeur in champs.items():
        if champ == "nom":
            valeur = valeur.strip()
        elif champ == "superadmin":
            valeur = bool(valeur)
        elif champ in ("memoire", "donnees"):
            valeur = os.path.abspath(valeur)
            if champ == "memoire" and dans_le_code(valeur):
                return False, ("la mémoire d'un profil ne vit pas dans le dossier du "
                               "programme : donne-lui un dossier à part")
        profil[champ] = valeur
    if nouveau_slug != slug:
        registre["profils"][nouveau_slug] = profil
        del registre["profils"][slug]
    _ecrire(registre)
    return True, "enregistré"


def supprimer(slug):
    """Retire le profil du registre ; la mémoire sur le disque reste.

    Rend (ok, message, memoire). On ne supprime jamais le dernier superadmin :
    ce serait fermer la porte de la seule personne qui peut rouvrir les autres.
    """
    registre = _lire()
    profil = registre["profils"].get(slug or "")
    if not profil:
        return False, "profil inconnu", ""
    autres = [p for s, p in registre["profils"].items() if s != slug and p.get("superadmin")]
    if profil.get("superadmin") and not autres:
        return False, "c'est le dernier superadmin : créez-en un autre d'abord", ""
    del registre["profils"][slug]
    _ecrire(registre)
    return True, "profil supprimé (la mémoire reste sur le disque)", profil.get("memoire") or ""


def definir_mot_de_passe(slug, mot_de_passe):
    """Pose un verrou sur un profil. Rend (ok, message)."""
    if len(mot_de_passe or "") < PLANCHER:
        return False, "mot de passe trop court (%d caractères au moins)" % PLANCHER
    registre = _lire()
    if not registre["profils"].get(slug or ""):
        return False, "profil inconnu"
    registre["profils"][slug]["empreinte"] = empreinte(mot_de_passe)
    _ecrire(registre)
    return True, "mot de passe enregistré"


def oter_mot_de_passe(slug):
    """Retire le verrou : le profil s'ouvre d'un clic. Rend (ok, message)."""
    registre = _lire()
    if not registre["profils"].get(slug or ""):
        return False, "profil inconnu"
    registre["profils"][slug]["empreinte"] = ""
    _ecrire(registre)
    return True, "verrou retiré"


def connexion(slug, mot_de_passe=""):
    """Ouvre un profil. Rend (ok, message).

    Le message ne dit jamais si le prénom existe pour un profil verrouillé : il dit
    « mot de passe incorrect », ce qui est vrai dans les deux cas utiles.
    """
    now = time.time()
    with _VERROU:
        essais = _ESSAIS.get(slug) or {"n": 0, "jusqu_a": 0.0}
        if now < essais["jusqu_a"]:
            return False, "trop d'essais : attendez %d secondes" % int(essais["jusqu_a"] - now + 1)
    profil = _lire()["profils"].get(slug or "")
    if not profil:
        return False, "mot de passe incorrect"
    if not profil.get("empreinte"):
        return True, "ouvert"
    if not verifier_empreinte(mot_de_passe, profil.get("empreinte")):
        with _VERROU:
            essais["n"] = (essais["n"] or 0) + 1
            if essais["n"] >= ESSAIS_MAX:
                essais["n"] = 0
                essais["jusqu_a"] = time.time() + PAUSE
            _ESSAIS[slug] = essais
        return False, "mot de passe incorrect"
    with _VERROU:
        _ESSAIS.pop(slug, None)
    return True, "ouvert"


# -- le profil de ce processus --------------------------------------------
def courant():
    """Le profil que ce processus sert : celui que le serveur a posé au démarrage."""
    slug = (os.environ.get("MNEMOPTRA_PROFIL") or "").strip()
    return slug if slug and existe(slug) else ""


def environnement(slug):
    """Les variables à poser avant de servir un profil.

    Les modules lisent leur racine à l'import : le changement de profil est donc un
    nouveau départ du serveur, avec cet environnement-là.
    """
    profil = _lire()["profils"].get(slug or "")
    if not profil:
        return {}
    donnees = profil.get("donnees") or os.path.join(DOSSIER_PROFILS, slug, "donnees")
    env = {
        "MNEMOPTRA_PROFIL": slug,
        "MNEMOPTRA_RACINE": profil.get("memoire") or "",
        "MNEMOPTRA_DONNEES": donnees,
        "MNEMOPTRA_REGLAGES": os.path.join(donnees, "reglages.json"),
        "MNEMOPTRA_MOTEUR_VOIX": profil.get("moteur") or MOTEUR_DEFAUT,
    }
    prompt = profil.get("prompt") or SOCLE
    if prompt != SOCLE:
        env["MNEMOPTRA_PROMPT"] = os.path.join(DOSSIER_PROMPTS, prompt + ".md")
    ligne = personnage(slug)
    if ligne:
        env["MNEMOPTRA_PERSONNAGE"] = ligne
    return env


def _porte_une_memoire(dossier):
    """Vrai si ce dossier porte déjà une mémoire : un fichier sous un « memoire… ».

    Les noms comptent : memoire/, memoire-vivante/, memoire-etendue/, les
    conversations. C'est ce qui distingue une instance qui a déjà vécu (Miroir, dont
    le dépôt privé EST la mémoire) d'une installation neuve.
    """
    try:
        enfants = os.listdir(dossier)
    except OSError:
        return False
    for nom in enfants:
        if not nom.startswith("memoire"):
            continue
        chemin = os.path.join(dossier, nom)
        if os.path.isfile(chemin):
            return True
        for _, _, fichiers in os.walk(chemin):
            if fichiers:
                return True
    return False


def amorcer(memoire=None, donnees=None):
    """Le profil de départ, s'il n'y en a aucun. Rend son slug, ou "" s'il n'y a rien à faire.

    Trois cas, et deux précautions :
    - une racine désignée hors du programme (le lanceur la donne) : le profil la
      reprend telle quelle, aucun fichier ne bouge ;
    - la racine du programme **porte déjà une mémoire** (une instance privée comme
      Miroir vit dans son propre dépôt) : on ne crée rien, et on le dit sur la sortie
      d'erreur. Créer un profil qui bascule la racine rendrait cette mémoire invisible
      du jour au lendemain — c'est le seul geste irréversible de cette affaire ;
    - sinon, installation neuve : la mémoire du profil naît **hors du programme**.
    """
    if _lire()["profils"]:
        return ""
    racine = memoire or os.environ.get("MNEMOPTRA_RACINE") or RACINE_CODE
    if dans_le_code(racine):
        if _porte_une_memoire(racine):
            sys.stderr.write("[profil] rien de créé : %s porte déjà une mémoire, et elle "
                             "reste la racine de ce serveur.\n" % racine)
            return ""
        racine = os.path.join(os.path.expanduser("~/.local/share/mnemoptra"), "memoire")
    ok, message, slug = creer(
        "Miroir", genre="n", superadmin=True, mot_de_passe="",
        prompt=SOCLE, moteur=MOTEUR_DEFAUT,
        memoire=racine, donnees=donnees or _DOSSIER_DONNEES)
    return slug if ok else ""


def etat():
    """Ce que l'administration affiche : les profils et le profil courant."""
    return {"profils": lister(), "courant": courant(), "schemas": DOSSIER_PROMPTS}
