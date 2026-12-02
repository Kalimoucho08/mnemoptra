"""Quel modèle écrit les réponses, et comment en changer sans toucher au code.

Trois niveaux, du plus fort au plus faible :

1. la variable d'environnement MNEMOPTRA_MODELE (bancs et essais) ;
2. le fichier de réglages de l'application (reglages.json, dans le dossier
   d'état) : c'est ce que le bouton « Réglages » écrira ;
3. le défaut, écrit ici.

Chaque modèle porte son adresse, le NOM de sa clé et une remarque honnête. On ne
lit jamais une clé : on regarde seulement si elle existe.
"""
import json
import os
import time
import urllib.error
import urllib.request

ETAT = os.path.expanduser(os.environ.get("MNEMOPTRA_ETAT", "~/.local/share/mnemoptra"))
REGLAGES = os.path.join(ETAT, "reglages.json")
FICHIER_CLES = os.path.expanduser("~/.config/mnemoptra/cles.json")

# Les modèles qu'on sait joindre. « cle » est le NOM de la clé dans
# ~/.config/mnemoptra/cles.json (jamais sa valeur) ; None = pas de clé (service local).
TABLE = {
    "deepseek-chat": {
        "nom": "DeepSeek direct — chat",
        "modele": "deepseek-chat",
        "adresse": "https://api.deepseek.com/chat/completions",
        "cle": "deepseek",
        "remarque": "le modèle du quotidien : rapide et peu cher",
    },
    "deepseek-reasoner": {
        "nom": "DeepSeek direct — raisonnement",
        "modele": "deepseek-reasoner",
        "adresse": "https://api.deepseek.com/chat/completions",
        "cle": "deepseek",
        "remarque": "plus lent et plus cher : à garder pour une question difficile",
    },
    # Les deux routes ajoutées le 29/10/2026, recopiées du harnais de l'utilisateur (qui
    # tourne sur la première) : adresses vérifiées le même jour par une réponse
    # 401 « clé invalide », donc vivantes. Les noms techniques sont ceux qu'emploie
    # son harnais, pas des noms inventés. Aucune clé n'est encore dans
    # ~/.config/mnemoptra/cles.json : la table le dit au lieu d'échouer en silence.
    "ollama-cloud": {
        "nom": "DeepSeek par Ollama Cloud",
        "modele": "deepseek-v4.1-flash",
        "adresse": "https://ollama.com/v1/chat/completions",
        "cle": "ollama_cloud",
        "remarque": "l'abonnement Pro déjà payé ; même modèle que la route directe",
    },
    "xiaomi-mimo": {
        "nom": "Xiaomi MiMo Flash",
        "modele": "mimo-v2.6-flash",
        "adresse": "https://api.xiaomimimo.com/v1/chat/completions",
        "cle": "xiaomi",
        "remarque": "le moins cher au token ; sa voix n'est pas encore jugée",
    },
    "local-qwen": {
        "nom": "Qwen 8B, sur le poste",
        "modele": "qwen3:8b",
        "adresse": "http://127.0.0.1:11434/v1/chat/completions",
        "cle": None,
        "remarque": "gratuit et hors réseau, mais bien plus faible : à vérifier",
    },
}

DEFAUT = "deepseek-chat"


def _lire(chemin):
    try:
        with open(chemin, encoding="utf-8") as fichier:
            return json.load(fichier)
    except (OSError, ValueError):
        return {}


def lire_reglages():
    reglages = _lire(REGLAGES)
    return reglages if isinstance(reglages, dict) else {}


def ecrire_reglage(identifiant):
    """Choisit le modèle du quotidien, et le garde pour les démarrages suivants."""
    if identifiant not in TABLE:
        raise ValueError("modèle inconnu : %s" % identifiant)
    reglages = lire_reglages()
    reglages["modele"] = identifiant
    os.makedirs(os.path.dirname(REGLAGES) or ".", exist_ok=True)
    temporaire = REGLAGES + ".partiel"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        json.dump(reglages, fichier, ensure_ascii=False, indent=2)
    os.replace(temporaire, REGLAGES)
    return identifiant


def actif():
    """Le modèle qui écrit, avec d'où vient le choix (pour l'écran de réglages)."""
    force = os.environ.get("MNEMOPTRA_MODELE")
    if force and force in TABLE:
        entree = dict(TABLE[force])
        entree["identifiant"] = force
        entree["source"] = "variable d'environnement"
        return entree
    choisi = lire_reglages().get("modele")
    if choisie_valide(choisi):
        entree = dict(TABLE[choisi])
        entree["identifiant"] = choisi
        entree["source"] = "réglages"
        return entree
    entree = dict(TABLE[DEFAUT])
    entree["identifiant"] = DEFAUT
    entree["source"] = "défaut"
    return entree


def choisie_valide(identifiant):
    return isinstance(identifiant, str) and identifiant in TABLE


def fichier_cles():
    """Le fichier des clés ; MNEMOPTRA_CLES le déplace pour les bancs (29/10/2026).

    Sans ça, la suite de tests lisait les vraies clés de l'utilisateur : un modèle
    « sans clé » ne l'était que par accident, et un contrôle aurait changé de
    verdict le jour où il en ajoute une.
    """
    return os.path.expanduser(os.environ.get("MNEMOPTRA_CLES") or FICHIER_CLES)


def cles(entree):
    """Les clés à essayer, dans l'ordre : la variable d'environnement d'abord."""
    nom = entree.get("cle")
    if not nom:
        return [None]
    trouvees = []
    valeur = os.environ.get(nom.upper() + "_API_KEY") or os.environ.get(nom.upper() + "API_KEY")
    if valeur:
        trouvees.append(valeur)
    autres = _lire(fichier_cles())
    valeur = autres.get(nom)
    if isinstance(valeur, str) and valeur:
        trouvees.append(valeur)
    elif isinstance(valeur, list):
        trouvees.extend(c for c in valeur if isinstance(c, str) and c)
    return trouvees or []


def a_une_cle(entree):
    return bool(cles(entree)) or not entree.get("cle")


def tester(identifiant=None):
    """Une question minuscule au modèle : la clé répond-elle, et en combien de temps ?

    Sert au bouton « tester » des réglages. Ne rend jamais la clé ni un extrait
    de la réponse au-delà de trente caractères.
    """
    entree = dict(TABLE[identifiant]) if identifiant else actif()
    entree.setdefault("identifiant", identifiant or entree.get("identifiant"))
    # Une clé absente se dit tout de suite : inutile d'appeler le service pour
    # s'entendre répondre 401.
    if entree.get("cle") and not cles(entree):
        return {"ok": False, "erreur": "aucune clé : %s" % entree["cle"]}
    corps = json.dumps({"model": entree["modele"],
                        "max_tokens": 12,
                        "messages": [{"role": "user",
                                      "content": "Réponds seulement : ok"}]}).encode("utf-8")
    for cle in (cles(entree) or [None]):
        entetes = {"Content-Type": "application/json"}
        if cle:
            entetes["Authorization"] = "Bearer " + cle
        requete = urllib.request.Request(entree["adresse"], data=corps, headers=entetes)
        debut = time.time()
        try:
            with urllib.request.urlopen(requete, timeout=30) as reponse:
                objet = json.load(reponse)
            texte = (objet.get("choices") or [{}])[0].get("message", {}).get("content", "")
            return {"ok": True, "ms": int(1000 * (time.time() - debut)),
                    "modele": objet.get("model", entree["modele"]),
                    "texte": (texte or "").strip()[:30]}
        except urllib.error.HTTPError as erreur:
            if erreur.code in (401, 403):
                continue
            return {"ok": False, "erreur": "HTTP %s" % erreur.code}
        except Exception as erreur:
            return {"ok": False, "erreur": type(erreur).__name__}
    return {"ok": False, "erreur": "aucune clé utilisable"}
