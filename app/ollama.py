"""Réveiller Ollama sur Windows quand Mnemoptra a besoin du sens des mots.

l'utilisateur ne laisse pas Ollama tourner en permanence. Le 11/11/2026, une question
a attendu **2 min 07** : l'appel d'embedding partait vers un port Windows
fermé et, en réseau WSL « mirrored », la connexion reste suspendue au lieu
d'être refusée — 127 s, la durée d'abandon de Linux. Il n'y avait aucune panne
visible : juste le miroir qui « réfléchissait ».

Ce module fait trois choses, dans cet ordre, et **jamais dans une réponse** :

- `pret(modele)` dit en deux secondes au plus si le serveur répond **et** si le
  modèle est chargé (quelques millisecondes quand tout va bien) ;
- `assurer(modele)` relance « ollama app.exe » sur Windows s'il est arrêté, attend
  qu'il réponde, puis charge le modèle une fois — en arrière-plan ;
- `etat()` publie ce qui s'est passé, lisible dans `/api/etat`.

Mesures du 11/11/2026 sur ce poste : lancement de l'application Windows → serveur
qui répond en **1 s** ; chargement à froid de bge-m3 → **22 s** (1,2 Go sur le
processeur). D'où le `keep_alive` : le modèle reste chaud le temps d'une
conversation, au lieu de repayer 22 s à chaque question.

Le chemin de l'application est **trouvé**, jamais écrit avec un nom de compte :
le fixe et le portable n'ont pas le même. `MNEMOPTRA_OLLAMA` force un chemin, et
vaut `aucun` pour interdire tout lancement (c'est ce que font les tests).
"""
import glob
import json
import os
import subprocess
import threading
import time
import urllib.request

BASE = os.environ.get("MNEMOPTRA_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")

ATTENTE_SERVEUR = 40        # s : au total, après le lancement (mesuré 1 à 3 s)
ATTENTE_PAR_METHODE = 12    # s : avant d'essayer la façon suivante
DELAI_CHARGEMENT = 180      # s : le chargement à froid de bge-m3 (mesuré 22 s)
PAUSE_ENTRE_LANCEMENTS = 60  # s : deux questions d'affilée ne lancent pas deux fois
GARDE = os.environ.get("MNEMOPTRA_OLLAMA_KEEP", "30m")
CACHE_PRET = 5.0            # s : ne pas reprober à chaque passage

_etat = {"serveur": None, "modele_charge": None, "lancements": 0,
         "methode": None, "essai": 0.0, "dernier": None, "raison": "pas encore essayé"}
_garde = threading.Lock()
_cache = {"quand": 0.0, "pret": False}
_travail = None
# Pendant un réveil, le serveur peut lister le modèle avant qu'il soit chargé :
# un appel d'embedding partirait alors attendre les 22 s de chargement **dans
# une réponse** (vu le 11/11/2026 : première question à 25 s). Tant que ce
# drapeau est levé, on considère que le sens n'est pas prêt.
_reveil = threading.Event()


def etat():
    return dict(_etat)


def _noter(raison, **autres):
    with _garde:
        _etat["raison"] = raison
        _etat["dernier"] = time.time()
        _etat.update(autres)


def chemin_windows():
    """Le chemin de « ollama app.exe », ou None (hors Windows, ou MNEMOPTRA_OLLAMA=aucun).

    On le **trouve** : un chemin avec un nom de compte casse sur l'autre poste
    (règle du 02/11/2026). L'installeur officiel le pose sous
    %LOCALAPPDATA%\\Programs\\Ollama.
    """
    force = os.environ.get("MNEMOPTRA_OLLAMA")
    if force is not None:
        if force.strip().lower() in ("", "aucun", "non", "0", "off", "false"):
            return None
        return force if os.path.exists(force) else None
    if not os.path.isdir("/mnt/c"):
        return None
    motifs = ["/mnt/c/Users/*/AppData/Local/Programs/Ollama/ollama app.exe",
              "/mnt/c/Program Files/Ollama/ollama app.exe"]
    for motif in motifs:
        for chemin in sorted(glob.glob(motif)):
            if os.path.exists(chemin):
                return chemin
    return None


def _facons(chemin):
    """Les façons de démarrer l'application, essayées dans cet ordre.

    ⚠️ **Le dossier de travail compte.** Lancé depuis WSL avec un dossier courant
    sous \\\\wsl.localhost\\…, cmd.exe refuse les chemins UNC et `start` ne démarre
    rien — sans le moindre message (mesuré le 11/11/2026 : la même commande
    marche depuis C:\\, échoue depuis /home). D'où `cwd="/mnt/c"`.

    **PowerShell est essayé en premier** : c'est la seule des deux qui a abouti à
    tous les coups le 11/11 (trois réveils de suite), et elle ne dépend pas du
    dossier courant. `start` reste en second, au cas où PowerShell manquerait.

    ⚠️ **Un chemin Linux ne doit jamais atteindre Windows** : le 11/11/2026,
    `start` recevait `/mnt/c/Users/…`, Windows le lisait `\\mnt\\c\\Users\\…` et
    ouvrait une **fenêtre d'erreur** (« Windows ne trouve pas… ») à chaque essai —
    trois fenêtres sur le bureau. Les deux façons reçoivent donc le chemin
    Windows, et `_demarrer` vérifie que le fichier existe avant de partir.
    """
    cmd = "/mnt/c/Windows/System32/cmd.exe"
    powershell = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    windows = "C:\\" + chemin.replace("/mnt/c/", "").replace("/", "\\")
    facons = []
    if os.path.exists(powershell):
        facons.append(("powershell", [powershell, "-NoProfile", "-Command",
                                      "Start-Process -FilePath '%s'" % windows], "/mnt/c"))
    if os.path.exists(cmd):
        facons.append(("start", [cmd, "/c", "start", "Ollama", windows], "/mnt/c"))
    return facons


def _demarrer(chemin):
    """Démarre l'application par la première façon qui **aboutit vraiment**.

    Une commande partie n'est pas un serveur debout : on attend que /api/version
    réponde avant de dire que c'est réglé (12 s par façon). Rend le nom retenu.
    """
    if not os.path.exists(chemin):
        _noter("application introuvable (%s)" % chemin)
        return None
    for nom, commande, dossier in _facons(chemin):
        try:
            subprocess.Popen(commande, cwd=dossier,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as erreur:
            _noter("lancement impossible par %s (%s)" % (nom, type(erreur).__name__))
            continue
        with _garde:
            _etat["lancements"] += 1
            _etat["methode"] = nom
        _noter("lancement demandé (%s)" % nom)
        fin = time.time() + ATTENTE_PAR_METHODE
        while time.time() < fin:
            if disponible(1.0):
                return nom
            time.sleep(0.5)
    _noter("le serveur n'est pas revenu : aucune façon n'a abouti")
    return None


def _lire(chemin_api, delai):
    with urllib.request.urlopen(BASE + chemin_api, timeout=delai) as reponse:
        return json.load(reponse)


def disponible(delai=2.0):
    """Le serveur répond-il ? (2 s : c'est le seul délai qu'on s'autorise)"""
    try:
        return bool(_lire("/api/version", delai).get("version"))
    except Exception:
        return False


def modele_charge(modele, delai=2.0):
    """Le modèle est-il déjà en mémoire ? (sinon la première question paierait 22 s)"""
    try:
        charges = _lire("/api/ps", delai).get("models") or []
    except Exception:
        return False
    court = (modele or "").split(":")[0]
    return any(((m.get("name") or m.get("model") or "").split(":")[0] == court)
               for m in charges)


def pret(modele, delai=2.0, cache=CACHE_PRET):
    """Serveur vivant **et** modèle chargé : la seule condition pour se servir du sens."""
    if _reveil.is_set():
        return False
    maintenant = time.time()
    with _garde:
        if cache and maintenant - _cache["quand"] < cache:
            return _cache["pret"]
    serveur = disponible(delai)
    resultat = serveur and modele_charge(modele, delai)  # noqa: E501 (deux sondes, pas une)
    with _garde:
        _cache.update({"quand": maintenant, "pret": resultat})
        _etat["serveur"] = serveur
        _etat["modele_charge"] = resultat
    return resultat


def _oublier_cache():
    with _garde:
        _cache.update({"quand": 0.0, "pret": False})


def chauffer(modele, garde=GARDE, delai=DELAI_CHARGEMENT):
    """Charge le modèle avec une phrase minuscule, et le garde au chaud."""
    corps = json.dumps({"model": modele, "input": ["réveil"], "keep_alive": garde},
                       ensure_ascii=False).encode("utf-8")
    requete = urllib.request.Request(BASE + "/api/embed", data=corps,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(requete, timeout=delai) as reponse:
            return reponse.status == 200
    except Exception as erreur:
        _noter("modèle non chargé (%s)" % type(erreur).__name__)
        return False


def assurer(modele, apres=None):
    """S'assure **en arrière-plan** que le serveur tourne et que le modèle est chaud.

    Rend tout de suite : une réponse n'attend jamais Ollama. Un seul travail à la
    fois — deux questions d'affilée ne lancent pas deux serveurs.
    """
    global _travail
    with _garde:
        if _travail is not None and _travail.is_alive():
            return False
        _travail = threading.Thread(target=_veiller, args=(modele, apres), daemon=True)
        _travail.start()
    return True


def _veiller(modele, apres):
    _reveil.set()
    try:
        _veiller_une_fois(modele, apres)
    finally:
        _reveil.clear()
        _oublier_cache()


def _vivant(modele, delai=2.0):
    """Serveur vivant et modèle chargé, sans tenir compte du réveil en cours."""
    return disponible(delai) and modele_charge(modele, delai)


def _veiller_une_fois(modele, apres):
    if _vivant(modele):
        _noter("déjà prêt", serveur=True, modele_charge=True)
        if apres:
            apres()
        return
    chemin = chemin_windows()
    if not disponible(1.0):
        if chemin is None:
            _noter("serveur arrêté et introuvable sur Windows (MNEMOPTRA_OLLAMA ?)")
            return
        if time.time() - (_etat.get("essai") or 0.0) < PAUSE_ENTRE_LANCEMENTS:
            return
        _noter("serveur arrêté : lancement", essai=time.time())
        if _demarrer(chemin) is None:
            return
    _oublier_cache()
    if chauffer(modele):
        with _garde:
            _etat["serveur"] = True
            _etat["modele_charge"] = True
            _cache.update({"quand": time.time(), "pret": True})
        _noter("serveur réveillé, modèle chaud", serveur=True, modele_charge=True)
    else:
        _noter("serveur réveillé, modèle non chargé")
    if apres:
        apres()
