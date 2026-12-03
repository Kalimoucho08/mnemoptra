"""Les réglages qu'on choisit à la main — pour l'instant, la voix.

Ils vivent à côté des données de la personne (~/.local/share/mnemoptra), jamais
dans le dépôt : ce qui est à elle ne part pas avec le code. Le fichier est écrit
en une fois (tmp puis rename), et n'est jamais relu pour y chercher des secrets.

Les quatre voix viennent de kyutai/tts-voices, corpus français cml-tts/fr :
mesurées le 02/12/2026 à 178, 201, 215 et 234 Hz. La médium est la voix par
défaut — c'est celle que Jérôme a gardée pour Mnemoptra.
"""
import json
import os
import tempfile
from pathlib import Path

CHEMIN = Path(os.environ.get("MNEMOPTRA_REGLAGES")
              or os.path.expanduser("~/.local/share/mnemoptra/reglages.json"))

VOIXES = [
    {"cle": "a", "nom": "A · grave",  "fichier": "cml-tts/fr/12205_11650_000004-0002_enhanced.wav"},
    {"cle": "b", "nom": "B · médium", "fichier": "cml-tts/fr/10177_10625_000134-0003_enhanced.wav"},
    {"cle": "c", "nom": "C · claire", "fichier": "cml-tts/fr/1591_1028_000108-0004_enhanced.wav"},
    {"cle": "d", "nom": "D · aiguë",  "fichier": "cml-tts/fr/12080_11650_000047-0001_enhanced.wav"},
]
VOIX_DEFAUT = VOIXES[1]["fichier"]
FICHIERS = [v["fichier"] for v in VOIXES]


def lire():
    """Le dictionnaire des réglages ; un fichier absent ou illisible donne {}."""
    try:
        with open(CHEMIN, "r", encoding="utf-8") as flux:
            donnees = json.load(flux)
        return donnees if isinstance(donnees, dict) else {}
    except (OSError, ValueError):
        return {}


def ecrire(cle, valeur):
    """Pose un réglage sans écraser les autres (fichier temporaire puis rename)."""
    donnees = lire()
    donnees[cle] = valeur
    CHEMIN.parent.mkdir(parents=True, exist_ok=True)
    descripteur, temporaire = tempfile.mkstemp(prefix=".reglages-", dir=str(CHEMIN.parent))
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as flux:
            json.dump(donnees, flux, ensure_ascii=False, indent=2)
        os.chmod(temporaire, 0o644)
        os.replace(temporaire, CHEMIN)
    except Exception:
        try:
            os.unlink(temporaire)
        except OSError:
            pass
        raise
    return donnees


def voix():
    """Le fichier de voix choisi, ou la médium si le réglage est absent ou inconnu."""
    choisie = lire().get("voix")
    return choisie if choisie in FICHIERS else VOIX_DEFAUT


def fichier_de(cle):
    """Le fichier de voix qui porte cette clé (a, b, c, d), ou "" si elle est inconnue."""
    for voix_possible in VOIXES:
        if voix_possible["cle"] == (cle or "").strip():
            return voix_possible["fichier"]
    return ""


def nom_de(fichier):
    """Le nom lisible d'un fichier de voix (« B · médium »), ou "" s'il est inconnu."""
    for voix_possible in VOIXES:
        if voix_possible["fichier"] == fichier:
            return voix_possible["nom"]
    return ""


def ecrire_voix(fichier):
    """Pose la voix ; refuse un nom qui n'est pas dans la liste."""
    if fichier not in FICHIERS:
        raise ValueError("voix inconnue")
    ecrire("voix", fichier)
    return fichier


def etat():
    return {"voix": voix(), "choix": VOIXES}
