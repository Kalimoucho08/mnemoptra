"""Effacer, pour de vrai — conversations, faits, souvenirs.

Miroir barre et corrige : une ligne fausse reste lisible, avec sa date. Ici,
Mnemoptra est un outil d'essai, et son propriétaire veut pouvoir tout jeter :
ses conversations de test, un fait faux, ou la mémoire entière (demandé le
02/12/2026).

Ce module ne fait que des suppressions, il rend toujours un compte de ce qui
restait avant et de ce qu'il reste après : une suppression qu'on ne peut pas
mesurer est une suppression qu'on croit faite.
"""
import os
import shutil

import faits
import fil

RACINE = fil.RACINE and os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _dossier(environ, defaut):
    return os.environ.get(environ) or os.path.join(RACINE, defaut)


def _compter(dossier, motif=None):
    try:
        noms = os.listdir(dossier)
    except OSError:
        return 0
    if motif is None:
        return len([n for n in noms if os.path.isfile(os.path.join(dossier, n))])
    return len([n for n in noms if n.endswith(motif)])


def conversations():
    """Efface le fil courant, ses archives et les résumés de conversations."""
    avant = _compter(fil.DOSSIER)
    with fil.VERROU:
        try:
            for nom in os.listdir(fil.DOSSIER):
                chemin = os.path.join(fil.DOSSIER, nom)
                if os.path.isfile(chemin):
                    try:
                        os.unlink(chemin)
                    except OSError:
                        pass
        except OSError:
            pass
    resumes = _dossier("MNEMOPTRA_CONVERSATIONS", "memoire-conversations")
    essuyes = 0
    try:
        for nom in os.listdir(resumes):
            if nom.endswith(".md"):
                try:
                    os.unlink(os.path.join(resumes, nom))
                    essuyes += 1
                except OSError:
                    pass
    except OSError:
        pass
    return {"conversations_effacees": avant, "resumes_effaces": essuyes,
            "restant": _compter(fil.DOSSIER)}


def faits_():
    """Vide les faits retenus, en gardant l'en-tête du fichier."""
    with faits.VERROU:
        avant = len(faits.lire())
        faits.vider()
    return {"faits_effaces": avant, "restant": len(faits.lire())}


def tout():
    """Remet la mémoire à zéro : conversations, faits, fiches, journal."""
    bilan = conversations()
    bilan.update(faits_())
    racine = RACINE
    for dossier, motifs in ((_dossier("MNEMOPTRA_CONVERSATIONS", "memoire-conversations"), (".md",)),
                            (os.path.join(racine, "memoire-vivante"), (".md",)),
                            (os.path.join(racine, "memoire-notation"), (".json", ".md"))):
        try:
            for nom in os.listdir(dossier):
                if nom.endswith(motifs):
                    try:
                        os.unlink(os.path.join(dossier, nom))
                    except OSError:
                        pass
        except OSError:
            pass
    journal = os.path.join(fil.RACINE, "journal-souvenirs.jsonl")
    try:
        os.unlink(journal)
    except OSError:
        pass
    bilan["restant_conversations"] = _compter(fil.DOSSIER)
    bilan["restant_faits"] = len(faits.lire())
    return bilan


def etat():
    return {"conversations": _compter(fil.DOSSIER),
            "resumes": _compter(_dossier("MNEMOPTRA_CONVERSATIONS", "memoire-conversations"), ".md"),
            "faits": len(faits.lire())}
