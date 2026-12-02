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

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICHES = (os.environ.get("MNEMOPTRA_FICHES")
          or os.path.join(RACINE, "memoire-vivante"))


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
                            (FICHES, (".md",)),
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
            "faits": len(faits.lire()),
            "traces": lister()}

def _dossiers(avec_fiches=False):
    """Les endroits où vivent nos traces, et ce qu'on peut y effacer.

    Les fiches de memoire-vivante ne sont proposées qu'au « tout effacer » :
    ce ne sont pas des conversations, et les effacer une à une depuis une
    liste ne rendrait pas service (consignes.md porte des règles, pas des
    propos).
    """
    dossier = (_dossier("MNEMOPTRA_CONVERSATIONS", "memoire-conversations"), "résumé")
    traces = ((fil.DOSSIER, "conversation"), dossier)
    if avec_fiches:
        traces = traces + ((FICHES, "fiche"),)
    return traces


def lister():
    """Ce qu'il y a à effacer, fichier par fichier, pour qu'on choisisse."""
    from datetime import datetime
    traces = []
    for dossier, genre in _dossiers():
        try:
            noms = os.listdir(dossier)
        except OSError:
            continue
        for nom in sorted(noms):
            chemin = os.path.join(dossier, nom)
            if not os.path.isfile(chemin):
                continue

            if nom == "fil.jsonl":
                sousgenre = "conversation en cours"
            elif nom.startswith("archive-"):
                sousgenre = "conversation close"
            else:
                sousgenre = genre
            tours = 0
            if nom.endswith(".jsonl"):
                try:
                    with open(chemin, "rb") as flux:
                        tours = sum(1 for ligne in flux if ligne.strip())
                except OSError:
                    tours = -1
            try:
                octets = os.path.getsize(chemin)
                quand = datetime.fromtimestamp(os.path.getmtime(chemin)).strftime("%d/%m/%Y %H:%M")
            except OSError:
                octets, quand = 0, ""
            traces.append({"nom": nom, "genre": sousgenre, "tours": tours,
                           "octets": octets, "quand": quand})
    return traces


def supprimer_fichier(nom):
    """Efface UNE trace, désignée par son nom, et rien d'autre.

    Le nom est réduit à son basename et cherché dans les dossiers connus : un
    nom fabriqué ne peut donc pas sortir de la mémoire pour effacer ailleurs.
    """
    nom = os.path.basename(str(nom or "")).strip()
    if not nom or nom in (".", ".."):
        raise ValueError("nom invalide")
    if nom == "faits.md":
        raise ValueError("les faits s'effacent depuis leur page")
    for dossier, _genre in _dossiers():
        chemin = os.path.join(dossier, nom)
        if not os.path.isfile(chemin):
            continue
        with fil.VERROU:
            if nom == "fil.jsonl":
                # On tronque au lieu de supprimer : le fil courant reste
                # utilisable, et il ne contient plus rien.
                try:
                    open(chemin, "w", encoding="utf-8").close()
                except OSError as erreur:
                    raise ValueError("fichier illisible : " + erreur.strerror)
                return {"efface": nom, "restant": _compter(fil.DOSSIER)}
            try:
                os.unlink(chemin)
            except OSError as erreur:
                raise ValueError("fichier illisible : " + erreur.strerror)
        return {"efface": nom, "restant": _compter(fil.DOSSIER)}
    raise ValueError("fichier inconnu")
