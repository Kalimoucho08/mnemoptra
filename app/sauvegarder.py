#!/usr/bin/env python3
"""Sauvegarder la memoire reelle avant d y toucher.

    python3 app/sauvegarder.py --motif "avant la reindexation"

Ecrit une archive datee dans ~/.local/share/mnemoptra/sauvegardes (hors du depot, donc
hors de Git), contenant la memoire versionnee ET la memoire privee : fiches, faits,
souvenirs, notes, resumes de conversation, fil et archives. Garde les 20 dernieres.
Ne modifie rien d autre.
"""
import argparse
import datetime
import os
import tarfile

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRIVE = os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra")
SAUVEGARDES = os.path.join(PRIVE, "sauvegardes")
GARDER = 20
DOSSIERS = ("memoire", "memoire-etendue", "memoire-episodique", "memoire-vivante",
            "memoire-notation", "memoire-historique", "memoire-conversations")


def _motif_propre(motif):
    propre = "".join(c if c.isalnum() or c in "-_" else "-" for c in (motif or "avant-modification"))
    return propre.strip("-")[:40] or "avant-modification"


def sauvegarder(motif="avant-modification"):
    os.makedirs(SAUVEGARDES, exist_ok=True)
    nom = "%s-%s.tar.gz" % (datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S"), _motif_propre(motif))
    chemin = os.path.join(SAUVEGARDES, nom)
    with tarfile.open(chemin, "w:gz") as archive:
        for dossier in DOSSIERS:
            absolu = os.path.join(RACINE, dossier)
            if os.path.isdir(absolu):
                archive.add(absolu, arcname=os.path.join("memoire-versionnee", dossier))
        for dossier in ("conversations", "trace"):
            absolu = os.path.join(PRIVE, dossier)
            if os.path.isdir(absolu):
                archive.add(absolu, arcname=os.path.join("memoire-privee", dossier))
    _elaguer()
    return chemin


def _elaguer():
    archives = sorted(nom for nom in os.listdir(SAUVEGARDES) if nom.endswith(".tar.gz"))
    for vieux in archives[:-GARDER]:
        try:
            os.remove(os.path.join(SAUVEGARDES, vieux))
        except OSError:
            pass


def lister():
    if not os.path.isdir(SAUVEGARDES):
        return []
    return sorted(os.listdir(SAUVEGARDES))


def principal():
    parseur = argparse.ArgumentParser(description="Sauvegarder la memoire avant d y toucher")
    parseur.add_argument("--motif", default="avant-modification")
    parseur.add_argument("--liste", action="store_true")
    options = parseur.parse_args()
    if options.liste:
        for nom in lister():
            print(nom)
        return 0
    chemin = sauvegarder(options.motif)
    print(chemin)
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
