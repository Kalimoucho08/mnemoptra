"""Le sens des phrases, en plus de leurs mots.

La recherche compare des mots : « quelle surface ? » ne rencontre jamais
« 120 m² ». Ce module ajoute une seconde mesure, celle du sens, donnée par un
modèle d'embeddings qui tourne **sur le processeur** (la carte graphique est
prise par les modèles audio).

Rien n'est bloquant : la carte des sens se charge tout de suite si elle existe,
se reconstruit en fond sinon, et la recherche reste celle d'avant tant qu'elle
n'est pas prête. Ollama absent = recherche lexicale, exactement comme hier.
"""
import functools
import os
import threading

import ollama
import recherche
import vecteurs

CACHE = os.path.expanduser(os.environ.get("MNEMOPTRA_CACHE", "~/.cache/miroir/vecteurs.json"))

_entrees = {}
_etat = {"actif": False, "raison": "pas encore essayé", "carte": 0,
         "en_cours": False, "recalculés": 0, "modele": vecteurs.MODELE}
# Deux constructions de la carte pouvaient se chevaucher (démarrage et réveil
# d'Ollama) et écrire le même fichier temporaire de cache (revue du 02/12/2026).
_verrou = threading.Lock()


def etat():
    return dict(_etat)


def entrees():
    # La carte des sens installee (cle du passage -> vecteur), vide si pas prete.
    return _entrees


def demande():
    """Peut-on se servir du sens ? (MNEMOPTRA_SENS=non l'éteint : bancs, essais)"""
    return os.environ.get("MNEMOPTRA_SENS", "oui").strip().lower() not in (
        "non", "0", "off", "false", "no")


def _installer(entrees):
    global _entrees
    _entrees = entrees
    recherche.SEMANTIQUE = functools.partial(vecteurs.appliquer, entrees=entrees)
    _etat["actif"] = True
    _etat["carte"] = len(entrees)


def _progres(faits, total):
    _etat["carte"] = faits
    _etat["a_calculer"] = total


def demarrer(suivre=True):
    """Installe le sens, puis met la carte à jour en fond. Ne lève jamais."""
    if not demande():
        _etat["raison"] = "mis à l'arrêt (MNEMOPTRA_SENS)"
        return etat()
    try:
        entrees = vecteurs.charger(CACHE)
    except Exception as erreur:
        entrees = {}
        _etat["raison"] = "carte illisible (%s)" % type(erreur).__name__
    if entrees:
        _installer(entrees)
        _etat["raison"] = "carte chargée"
    elif not _etat["raison"].startswith("carte illisible"):
        _etat["raison"] = "carte absente"
    # l'utilisateur ne laisse pas Ollama tourner en permanence : on le réveille, et on
    # charge le modèle une fois, sans bloquer le démarrage du serveur.
    if not ollama.pret(vecteurs.MODELE):
        _etat["raison"] += " ; Ollama arrêté, réveil lancé"
        ollama.assurer(vecteurs.MODELE, _apres_reveil)
    if suivre:
        threading.Thread(target=_entretenir, daemon=True).start()
    return etat()


def _apres_reveil():
    """Le serveur vient de répondre : la carte peut servir, et se mettre à jour."""
    if _entrees and recherche.SEMANTIQUE is None:
        _installer(_entrees)
    _etat["raison"] = "serveur réveillé, carte servie"
    threading.Thread(target=_entretenir, daemon=True).start()


def _entretenir():
    with _verrou:
        if _etat["en_cours"]:
            return
        _etat["en_cours"] = True
    if not ollama.pret(vecteurs.MODELE):
        _etat["raison"] = "carte prête ; Ollama ne répond pas (réveil demandé)"
        ollama.assurer(vecteurs.MODELE, _apres_reveil)
        _etat["en_cours"] = False
        return
    try:
        index = recherche.index()
        index.chercher("amorce")  # remplit la liste des passages
        entrees, faits = vecteurs.construire(index._documents, CACHE, progres=_progres)
        if entrees:
            _installer(entrees)
            _etat["recalculés"] = faits
            _etat["carte"] = len(entrees)
            _etat["raison"] = "carte à jour" if faits else "carte déjà à jour"
    except Exception as erreur:
        _etat["raison"] = "échec : %s" % type(erreur).__name__
    finally:
        _etat["en_cours"] = False
