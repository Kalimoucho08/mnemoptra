"""Les clés d'accès aux modèles — posées, remplacées, effacées, jamais relues.

Le fichier vit hors du dépôt (~/.config/mnemoptra/cles.json, droits 600) : une clé
appartient à la personne qui la paie, pas au programme. La page d'administration peut
la poser, la remplacer ou l'effacer ; elle n'affiche jamais sa valeur, même masquée.
"""
import json
import os
import tempfile
from pathlib import Path

import modeles

CHEMIN = Path(modeles.FICHIER_CLES)
# Les noms admis sont ceux de la table des modèles : un nom libre écrirait n'importe
# quoi dans le fichier, et le programme lirait une clé qui n'existe pas.
ADMIS = ("deepseek", "ollama_cloud", "xiaomi")


def lire():
    """La table entière. Réservée au programme : elle contient les valeurs."""
    try:
        with open(CHEMIN, encoding="utf-8") as fichier:
            table = json.load(fichier)
    except (OSError, ValueError):
        return {}
    return table if isinstance(table, dict) else {}


def etat():
    """Ce que la page a le droit de savoir : pour chaque clé, présente ou non."""
    table = lire()
    return {"fichier": str(CHEMIN),
            "cles": {nom: bool(str(table.get(nom) or "").strip()) for nom in ADMIS}}


def ecrire(nom, valeur):
    """Pose ou remplace une clé. Rend l'état, jamais la valeur."""
    nom = (nom or "").strip()
    valeur = (valeur or "").strip()
    if nom not in ADMIS:
        raise ValueError("clé inconnue : %s" % nom)
    if not 8 <= len(valeur) <= 4096 or any(c in valeur for c in " \t\r\n"):
        raise ValueError("la valeur ne ressemble pas à une clé")
    table = lire()
    table[nom] = valeur
    CHEMIN.parent.mkdir(parents=True, exist_ok=True)
    # Écrit à côté puis renommé : une clé à moitié écrite serait une clé perdue, et un
    # fichier en 644 le temps de l'écriture la laisserait lire aux autres comptes.
    descripteur, provisoire = tempfile.mkstemp(dir=str(CHEMIN.parent), prefix=".cles-")
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as flux:
            json.dump(table, flux, ensure_ascii=False, indent=2)
            flux.write("\n")
        os.chmod(provisoire, 0o600)
        os.replace(provisoire, CHEMIN)
    except Exception:
        try:
            os.unlink(provisoire)
        except OSError:
            pass
        raise
    return etat()


def effacer(nom):
    """Retire une clé du fichier. Rend l'état."""
    nom = (nom or "").strip()
    if nom not in ADMIS:
        raise ValueError("clé inconnue : %s" % nom)
    table = lire()
    if nom in table:
        del table[nom]
        with open(CHEMIN, "w", encoding="utf-8") as flux:
            json.dump(table, flux, ensure_ascii=False, indent=2)
            flux.write("\n")
        os.chmod(CHEMIN, 0o600)
    return etat()
