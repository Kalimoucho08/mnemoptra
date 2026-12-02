"""Ce que le micro entend, tranche par tranche : du silence, un bruit, une voix.

    ecoute.disponible()       -- le detecteur est-il la ?
    ecoute.voix(pcm, debut=..) -- une probabilite de voix par tranche de 32 ms

Le detecteur est Silero VAD : 2,3 Mo, il tourne sur le processeur, hors ligne,
aucun jeton. Il n'est charge qu'a la premiere demande (Mnemoptra doit s'ouvrir
sans lui) ; s'il manque, disponible() dit non et la page garde son ancienne
regle de niveau.

Juge le 03/11/2026 sur les enregistrements de test (essais/juger-vad.py) :
le silence et les bruits courts ne declenchent aucune coupure, les phrases si.
"""
import os
import threading

TRANCHE = 512             # echantillons par tranche : 32 ms a 16 kHz
TAILLE_MAX = 64000        # deux secondes de son par demande
SECONDE = TRANCHE / 16000.0

SEUIL = 0.5               # au-dela, le detecteur dit qu'on parle
COURTE = 0.8              # sous cette duree de voix continue, c'est un « hmm »
COUPE = 0.8               # au-dela, Mnemoptra se tait et ecoute

_verrou = threading.Lock()            # protege l'usage du modele, un flux a la fois
_verrou_chargement = threading.Lock()  # protege le chargement (1 a 3 s), une fois
_modele = None
_essaye = False
_pret = False
_client = None
_etats = {}               # la voix en cours, par page (une par onglet ouvert)


def chemin_modele():
    return os.environ.get("MNEMOPTRA_VAD") or os.path.join(
        os.path.expanduser("~"), ".local", "share", "mnemoptra", "modeles", "silero_vad.jit")


def _charger():
    """Charge le modele une seule fois ; les appelants suivants attendent son verdict.

    Le chargement prend une a trois secondes. Marquer « essaye » avant la fin
    ferait repondre « absent » a la requete suivante, qui arrive 256 ms plus
    tard : le detecteur serait declare manquant au premier essai.
    """
    global _modele, _essaye, _pret
    if _pret:
        return True
    with _verrou_chargement:
        if _essaye:
            return _pret
        _essaye = True
        chemin = chemin_modele()
        if not os.path.isfile(chemin):
            return False
        try:
            import torch

            _modele = torch.jit.load(chemin, map_location="cpu")
            _modele.eval()
        except Exception:
            _modele = None
            return False
        _pret = True
        return True


def disponible():
    return _charger()


def trancher(voix, client=None, debut=False):
    """Ce qu'il faut faire du paquet : couper, repondre par un « hmm », ou rien.

    La duree, qui ne savait pas separer un « hmm » d'une phrase courte, devient
    le signal de l'ecoute active : sous 0,8 s de voix continue, Mnemoptra repond par
    un « hmm » et ne coupe pas ; au-dela, il se tait. C'est la revision du
    3 novembre : deux cas mesures, pas trois.

    Rend {"courante": duree en cours, "coupe": vrai, "court": duree ou None}.
    """
    cle = client or ""
    if debut:
        _etats.pop(cle, None)
    etat = _etats.setdefault(cle, {"prise": 0.0, "dit": False})
    coupe = False
    court = None
    for probabilite in voix or []:
        if probabilite > SEUIL:
            etat["prise"] = round(etat["prise"] + SECONDE, 3)
            # Une seule fois par prise : sans ca, chaque paquet d'une phrase
            # longue redemanderait la coupure (3 638 sur les enregistrements).
            if etat["prise"] >= COUPE and not etat["dit"]:
                coupe = True
                etat["dit"] = True
        elif etat["prise"]:
            if etat["prise"] < COURTE:
                court = etat["prise"]
            etat["prise"] = 0.0
            etat["dit"] = False
    return {"courante": etat["prise"], "coupe": coupe, "court": court}


def voix(pcm, debut=False, client=None):
    """Une probabilite de voix par tranche de 32 ms. Liste vide si le detecteur manque.

    Un seul modele, donc un seul etat : deux pages ouvertes en meme temps
    melangeraient leurs tranches. Quand c'est une autre page qui parle, l'etat
    est remis a zero plutot que de melanger deux voix.
    """
    global _client
    if not pcm or not _charger():
        return []
    import numpy as np
    import torch

    with _verrou:
        if debut or (client and _client and client != _client):
            _modele.reset_states()
        if client:
            _client = client
        son = np.frombuffer(pcm[: len(pcm) - (len(pcm) % 2)], dtype=np.int16).astype(np.float32) / 32768.0
        sortie = []
        for depart in range(0, len(son) - TRANCHE + 1, TRANCHE):
            with torch.no_grad():
                morceau = torch.from_numpy(son[depart:depart + TRANCHE]).unsqueeze(0)
                sortie.append(round(float(_modele(morceau, 16000)), 3))
        return sortie
