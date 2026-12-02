"""La trace d'un tour : ce qui a ete cherche, ce qui a ete servi, ce qui est parti au modele.

Rien n'est ecrit dans les journaux du serveur : la trace vit dans le dossier prive de
la memoire (~/.local/share/mnemoptra/trace), un fichier par jour, hors du depot.
MNEMOPTRA_TRACE=0 la coupe.
"""
import datetime
import json
import os

RACINE = (os.environ.get("MNEMOPTRA_DONNEES")
          or os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra"))
DOSSIER = os.environ.get("MNEMOPTRA_TRACE_DOSSIER") or os.path.join(RACINE, "trace")


def active():
    return os.environ.get("MNEMOPTRA_TRACE", "1") != "0"


def chemin_du_jour(jour=None):
    jour = jour or datetime.date.today().isoformat()
    return os.path.join(DOSSIER, jour + ".jsonl")


JOURS_CONSERVES = 30
_purge_faite = False


def purger(jours=JOURS_CONSERVES):
    """Retire les traces trop vieilles : une par jour, jamais relues, elles
    s'accumuleraient sans fin (revue du 27/10). Rend le nombre effacé."""
    if not os.path.isdir(DOSSIER):
        return 0
    limite = datetime.date.today() - datetime.timedelta(days=jours)
    effaces = 0
    for nom in os.listdir(DOSSIER):
        if not nom.endswith(".jsonl"):
            continue
        try:
            jour = datetime.date.fromisoformat(nom[:-6])
        except ValueError:
            continue
        if jour >= limite:
            continue
        try:
            os.unlink(os.path.join(DOSSIER, nom))
        except OSError:
            continue
        effaces += 1
    return effaces


def noter(entree):
    """Ajoute une ligne a la trace du jour. Rend le chemin, ou None."""
    global _purge_faite
    if not active():
        return None
    if not _purge_faite:
        _purge_faite = True
        try:
            purger()
        except OSError:
            pass
    ligne = dict(entree or {})
    ligne.setdefault("quand", datetime.datetime.now().isoformat(timespec="seconds"))
    try:
        os.makedirs(DOSSIER, exist_ok=True)
        with open(chemin_du_jour(), "a", encoding="utf-8") as fichier:
            fichier.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        return chemin_du_jour()
    except OSError:
        return None


def lire(jour=None):
    tours = []
    try:
        with open(chemin_du_jour(jour), encoding="utf-8") as fichier:
            for ligne in fichier:
                if ligne.strip():
                    tours.append(json.loads(ligne))
    except (OSError, ValueError):
        return []
    return tours
