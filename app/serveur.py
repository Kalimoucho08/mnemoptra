#!/usr/bin/env python3
"""Serveur local du Mnemoptra — http://127.0.0.1:8812

Stdlib uniquement. Le serveur ne fait que deux choses : chercher dans la
mémoire (locale) et, si on le lui demande, faire rédiger une réponse ancrée
dans les extraits trouvés.
"""
import argparse
import datetime
import json
import os
import re
import signal
import sys
import suivi
import unicodedata
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

RACINE_APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RACINE_APP)

import archive
import banque
import compagnons
import cles
import contradictions
import detresse
import dictee
import effacement
import ecoute
import faits
import fil
import flux
import acces
import atelier
import charge
import journal
import nuit
import liens
import modeles
import motifs
import notation
import ollama
import parler
import profil
import profils
import prompt
import catalogue
import vote
import recherche
import redaction
import reglages
import regles
import sauvegarde_externe
import semantique
import souvenirs
import tableau
import traits
import zonos

# Même convention que recherche.py : la mémoire peut venir d'ailleurs (banc).
RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(RACINE_APP)
STATIQUE = os.path.join(RACINE_APP, "static")
VERSION = "0.1"
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}
CORPS_MAX = 64 * 1024

# -- les profils ----------------------------------------------------------
# Les modules lisent leur racine À L'IMPORT (RACINE ci-dessus, fil.DOSSIER,
# prompt.CHEMIN, reglages.CHEMIN…) : changer de profil n'est donc pas un réglage, c'est
# un nouveau départ du processus. Le serveur se remplace lui-même — même pid, même
# port — après avoir laissé la réponse de connexion partir. Personne ne relance rien
# à la main, et le lanceur ne voit pas passer la bascule.
PROFILS_CLES = ("MNEMOPTRA_PROFIL", "MNEMOPTRA_RACINE", "MNEMOPTRA_DONNEES",
                "MNEMOPTRA_REGLAGES", "MNEMOPTRA_MOTEUR_VOIX", "MNEMOPTRA_PROMPT",
                "MNEMOPTRA_PERSONNAGE")


def _relancer(env, delai=0.0):
    """Remplace ce processus par le même, avec un autre environnement.

    Le délai laisse la réponse HTTP partir : une page qui apprend « on ouvre » doit
    recevoir son 200 avant que le serveur ne meure. Un échec ne coupe pas la session
    en cours — il la laisse telle quelle et le dit sur la sortie d'erreur.
    """
    def _partir():
        try:
            sys.stdout.flush()
            sys.stderr.flush()
            os.execve(sys.executable, [sys.executable] + list(sys.argv), env)
        except OSError as erreur:
            sys.stderr.write("[profil] relance impossible : %s\n" % erreur)

    if delai:
        threading.Timer(delai, _partir).start()
    else:
        _partir()


def _porte_ouverte():
    """La porte des profils n'existe que s'il y a des profils.

    Sans registre, la maison reste ouverte exactement comme avant : ajouter un
    profil ne doit pas fermer une porte que personne n'a demandée — Miroir, qui vit
    dans son propre dépôt et ne veut pas de profils, garde son comportement.
    """
    return bool(profils.lister()) and not profils.courant()


def _env_sans_profil():
    """L'environnement du processus, débarrassé des chemins d'un profil.

    Les clés d'un profil précédent ne doivent pas survivre : un prompt de banque
    d'avant, sans cette coupe, resterait en vigueur chez le suivant — et un serveur
    fermé garderait en mémoire les chemins de celui qu'on vient de quitter.
    """
    return {cle: valeur for cle, valeur in os.environ.items() if cle not in PROFILS_CLES}


def _appliquer_profil():
    """Pose les chemins du profil désigné, puis se relance pour qu'ils soient lus.

    Rend True si l'on s'est relancé (l'appel ne revient alors pas). Sans profil, ou
    avec un profil inconnu, on laisse la page de connexion faire son travail.
    """
    slug = (os.environ.get("MNEMOPTRA_PROFIL") or "").strip()
    if not slug or os.environ.get("MNEMOPTRA_PROFIL_APPLIQUE"):
        return False
    env = profils.environnement(slug)
    if not env:
        sys.stderr.write("[profil] %s est inconnu : page de connexion\n" % slug)
        return False
    nouveau = _env_sans_profil()
    nouveau.update(env)
    nouveau["MNEMOPTRA_PROFIL_APPLIQUE"] = "1"
    sys.stderr.write("[profil] %s ouvre sa mémoire : %s\n" % (slug, env["MNEMOPTRA_RACINE"]))
    _relancer(nouveau)
    return True

# Combien d'extraits la recherche en donne à la rédaction. Cinq laissait
# dehors des faits pourtant écrits, souvent au sixième ou septième rang. Huit
# ramène 81 % des réponses du banc dans le prompt, contre 67 % (mesuré le
# 29/10 sur 36 questions : essais/mesure-recherche.py).
SERVIS = vote.SERVIS  # vingt passages ; l'ancien nom « HUIT » mentait (revue du 02/12/2026)
# Nombre de tours que les prompts d'extraction lisent vraiment (redaction :
# tours[-30:]). Une tranche plus large serait marquée consolidée sans être lue.
TOURS_PAR_PASSE = redaction.TOURS_CONSOLIDES

# Demandes qui autorisent les dates et les citations : « d'où tu tiens ça ? ».
# En dehors de ces cas, Mnemoptra parle comme un ami, sans références.
# Le deuil : quand il parle d'un mort, on ne lui sert pas la logistique des
# obsèques. Les extraits qui en parlent sont écartés tant qu'il ne demande pas.
# Les mots par lesquels on ferme une conversation. Courts seulement, pour ne pas
# déclencher sur « je te laisse imaginer… » au milieu d'une phrase.
MOTIFS_FIN = re.compile(
    r"\b(au revoir|bonne nuit|bonne soiree|bonne soirée|a demain|à demain|"
    r"a bientot|à bientôt|je te laisse|je vais me coucher|on s'arrete la|"
    r"on s'arrête là|bonne journee|bonne journée|bye|ciao|a plus|à plus)\b",
    re.IGNORECASE)

MOTS_DEUIL = re.compile(r"\b(père|papa|mon vieux|il me manque|deuil|décès|mort)\b", re.IGNORECASE)

# Tapes au clavier, les accents sautent : « pere » doit compter comme « père ».
MOTS_DEUIL_NU = re.compile(r"\b(pere|papa|mon vieux|il me manque|deuil|deces|mort)\b", re.IGNORECASE)

JOURS_RELATIFS = (("avant-hier", 2), ("hier", 1), ("ce matin", 0), ("ce midi", 0),
                  ("cet apres-midi", 0), ("cet après-midi", 0), ("ce soir", 0),
                  ("tout a l'heure", 0), ("tout à l'heure", 0))
MOTS_LOGISTIQUE = re.compile(
    r"obsèques|crémation|crématorium|enterrement|cérémonie|hommage|musiques?|fleurs|"
    r"cercueil|mise en bière|convoi|funèbres|diaporama|tombe", re.IGNORECASE)

MOTIFS_RAPPEL = re.compile(r"tu (?:ne )?te souviens|tu (?:ne )?te rappelles|te souviens-tu|souviens-toi|rappelle-toi|tu t ?es souvenu|on a parl|la derni.re fois|il y a longtemps", re.IGNORECASE)

# Une demande de récapitulatif : ses mots ne recollent à aucun souvenir précis, il
# faut donc lui apporter le résumé de la dernière conversation close.
MOTIFS_CONVERSATION = re.compile(
    r"r[ée]sume|de quoi (?:on|nous) (?:a|avons) parl|ce qu'on s'est dit|"
    r"qu'est-ce qu'on s'est dit|notre conversation|la conversation (?:de|d'|ce|cet)|"
    r"on s'est dit quoi", re.IGNORECASE)

MOTIFS_PROVENANCE = re.compile(
    r"(dans quelle conversation|quelles? conversations?|"
    r"o[uù] (?:est-ce que )?j'ai (?:dit|parlé|raconté|écrit)|"
    r"quand (?:est-ce que )?j'ai (?:dit|parlé|raconté|écrit)|"
    r"quand (?:est-ce que )?(?:je t'ai|c'était|on a)|"
    r"tu te souviens (?:de )?(?:quand|o[uù])|c'était quand|"
    r"quel(?:le)? contexte|dans quel contexte|"
    r"tu tiens ça d'o[uù]|d'o[uù] tu (?:tiens|sais)|"
    r"montre(?:-moi)? (?:le |les )?passages?|"
    r"sources?|citations?)",
    re.IGNORECASE)


VEILLE_SECONDES = int(os.environ.get("MNEMOPTRA_VEILLE_SECONDES", "360"))

# -- ce que le serveur est en train d'écrire ------------------------------
# Le lanceur s'en sert pour ne pas couper Mnemoptra au milieu d'une écriture : il
# demande la fermeture, le serveur répond « j'écris encore » et ferme seul
# quand c'est fini. Une occupation porte le nom que verra l'utilisateur.
_TRAVAUX = {}
_VERROU_TRAVAUX = threading.Lock()

# Ce que le dernier rangement a écrit : le reçu affiché sous le bouton « ranger ».
_DERNIER_RANGEMENT = {}
ARRET_DEMANDE = threading.Event()
# Une demande d'arrêt venue de l'extérieur (le lanceur) ne se traite qu'une fois.
ARRET_EN_COURS = threading.Event()
SERVEUR = None


class Travail:
    """Signale qu'une écriture est en cours (visible dans /api/etat)."""

    def __init__(self, nom):
        self.nom = nom

    def __enter__(self):
        with _VERROU_TRAVAUX:
            _TRAVAUX[self.nom] = _TRAVAUX.get(self.nom, 0) + 1
        return self

    def __exit__(self, *_):
        with _VERROU_TRAVAUX:
            reste = _TRAVAUX.get(self.nom, 0) - 1
            if reste > 0:
                _TRAVAUX[self.nom] = reste
            else:
                _TRAVAUX.pop(self.nom, None)
        return False


def travail(nom):
    return Travail(nom)


def travaux_en_cours():
    with _VERROU_TRAVAUX:
        return sorted(_TRAVAUX)


def _sauvegarder(motif=""):
    """Copie l'état hors Git sur l'autre disque. Ne casse jamais le serveur."""
    try:
        bilan = sauvegarde_externe.sauver(sauvegarde_externe.DEST, motif)
        sys.stderr.write("sauvegarde : %s (%d fichiers)\n"
                         % (bilan["archive"], bilan["fichiers"]))
        return bilan
    except (SystemExit, OSError) as erreur:
        sys.stderr.write("sauvegarde impossible : %s\n" % erreur)
        return None


def _fermer_quand_possible():
    """Laisse finir ce qui écrit, sauvegarde, puis ferme le serveur."""
    while travaux_en_cours():
        time.sleep(0.5)
    time.sleep(0.3)
    if SERVEUR is not None:
        SERVEUR.shutdown()


# Le dernier tour pour lequel la soirée a déjà été rangée. Sans ce repère, la
# veille rangerait de nouveau toutes les six minutes, indéfiniment.
_SILENCE_RANGE = [0.0]


def _apres_silence(maintenant=None):
    """Après un long silence : ranger la soirée, sans fermer la conversation.

    Jusqu'au 02/12/2026 la veille fermait le fil après six minutes sans un mot,
    et la conversation disparaissait. Mesuré ce jour-là : fil clos à 21 h 19
    pendant que l'utilisateur était en pause, huit échanges partis aux archives, et le
    déroulé du miroir réduit à « rien encore dit dans cette conversation ».
    Il l'a demandé : la conversation court du lancement jusqu'à « arrêter ». Le
    rangement périodique reste — les souvenirs, le journal du soir — mais il ne
    touche plus au fil : rien ne s'efface derrière son dos.

    Rend True quand elle a rangé (une fois par silence, pas à chaque passage).
    """
    dernier = fil.dernier()
    if not dernier:
        return False
    if (maintenant if maintenant is not None else time.time()) - dernier < VEILLE_SECONDES:
        return False
    # « Attends, je reviens » : il a dit qu'il ne partait pas pour de bon, la
    # veille attend son retour au lieu de ranger dans son dos.
    if fil.en_pause():
        return False
    if dernier <= _SILENCE_RANGE[0]:      # ce silence a déjà été rangé
        return False
    _SILENCE_RANGE[0] = dernier
    _consolider_souvenirs(seuil=1)
    atelier.noter_conversation()
    _ranger_la_nuit("silence", _debut_du_fil())
    sys.stderr.write("soirée rangée après %d s de silence, le fil reste ouvert\n"
                     % VEILLE_SECONDES)
    return True


def _veiller():
    """La veille : après un long silence, un ami range la soirée, sans fermer le fil."""
    sys.stderr.write("veille active : %d s\n" % VEILLE_SECONDES)
    while True:
        time.sleep(15)
        try:
            _apres_silence()
        except Exception:
            pass


# Les dossiers de mémoire que l'on peut lire et corriger depuis la page « sa mémoire ».
MEMOIRE_EDITABLE = ("memoire", "memoire-etendue", "memoire-vivante", "memoire-episodique",
                    "memoire-conversations")
HISTORIQUE = os.path.join(RACINE, "memoire-historique")


def _chemin_memoire(rel):
    """Rend le chemin absolu si rel est un fichier de mémoire autorisé, sinon None."""
    rel = (rel or "").replace("\\", "/").strip("/")
    if not rel or ".." in rel.split("/"):
        return None
    if rel.split("/")[0] not in MEMOIRE_EDITABLE:
        return None
    absolu = os.path.normpath(os.path.join(RACINE, rel))
    if not absolu.startswith(os.path.join(RACINE, rel.split("/")[0]) + os.sep):
        return None
    return absolu

_RESUME_EN_COURS = threading.Lock()


def _resumer_en_fond():
    """Avance le resume roulant d'UNE tranche, hors du chemin de la reponse.

    Mesure du 29/10/2026 : 113 tours resumes d'un coup dans le fil de la
    reponse, 28,9 s avant le premier mot de Mnemoptra, et un echec repayait tout
    au tour suivant (un appel par tour, resume fige pour toujours). Ici :
    une tranche par tour, en tache de fond, et le curseur n'avance qu'apres
    une tranche reussie - donc un echec coute un appel, pas la conversation.

    Le verrou empeche deux requetes simultanees (deux onglets, renvoi apres
    timeout) de resumer la meme tranche en parallele et d'ecraser l'ecriture
    de l'autre : la deuxieme passe simplement son tour.
    """
    if not _RESUME_EN_COURS.acquire(blocking=False):
        return
    try:
        tours = fil.tours()
        if tours and tours[-1].get("role") == "moi":
            # La question en cours n'a pas encore sa reponse : la resumer
            # maintenant mettrait une question sans issue dans la memoire.
            tours = tours[:-1]
        deja = fil.resume_jusqu_a()
        a_resumer = tours[deja:]
        if len(a_resumer) < 6:
            return
        tranche = a_resumer[:redaction.TAILLE_TRANCHE]
        ancien = fil.resume() or ""
        resume = redaction.resumer(ancien, tranche)
        if not resume:
            return
        if ancien and len(resume) < len(ancien) * 0.4:
            # 40 caracteres a la place de 2 500 videraient la memoire servie :
            # on garde l'ancien resume et on le dit dans le journal.
            _signaler("resume", ValueError(
                "resume trop court, garde : %d au lieu de %d"
                % (len(resume), len(ancien))))
            return
        fil.ecrire_resume(resume, deja + len(tranche))
    except Exception as erreur:
        _signaler("resume", erreur)
    finally:
        _RESUME_EN_COURS.release()


# Une seule passe de l'atelier a la fois : le travail est la relecture du meme
# materiau, la refaire en parallele ne donne rien de plus.
_ATELIER_EN_COURS = threading.Event()


def _lancer_atelier(tours):
    """Un passage de l'atelier de la voix, quand le matériau le justifie.

    Il part en tâche de fond : la réponse ne doit pas attendre la relecture de
    l'échange, qui prend une minute. S'il échoue, les compteurs restent en
    place et la passe suivante réessaiera.
    """
    try:
        if not tours or not atelier.du_travail():
            return None
    except Exception as erreur:
        _signaler("atelier de la voix", erreur)
        return None
    echange = list(tours)
    if _ATELIER_EN_COURS.is_set():
        # Une passe est deja en cours : en lancer une seconde sur le meme
        # materiau doublerait le travail pour les memes lignes.
        return None
    _ATELIER_EN_COURS.set()

    def travaillle():
        try:
            with travail("atelier de la voix"):
                compte = atelier.passer(echange)
        except Exception as erreur:
            _signaler("atelier de la voix", erreur)
            return
        finally:
            _ATELIER_EN_COURS.clear()
        try:
            suivi.noter(dict(compte, evenement="atelier-voix"))
        except OSError:
            pass
        if compte.get("gardees"):
            sys.stderr.write("traits de la voix : %d ligne(s)\n" % compte["gardees"])

    threading.Thread(target=travaillle, daemon=True).start()
    return True


def _consolider_souvenirs(seuil=10):
    """Consolide, en le disant au lanceur : il ne faut pas couper au milieu."""
    with travail("écriture de la mémoire"):
        return _consolider(seuil)


def _consolider(seuil):
    """Transforme les tours non consolidés en souvenirs datés (mémoire épisodique)."""
    tours = fil.tours()
    depuis = fil.souvenirs_jusqu_a()
    if len(tours) - depuis < seuil:
        return []
    compte = {}
    # Les prompts d'extraction ne lisent que les trente derniers tours : on leur
    # donne donc les trente PREMIERS de l'arriéré, et le curseur n'avance que de
    # ce qui a été lu. Avant, un arriéré de plus de trente tours était marqué
    # « consolidé » sans que le modèle en ait vu la moitié (03/12/2026).
    a_voir = tours[depuis:]
    if len(a_voir) > TOURS_PAR_PASSE:
        a_voir = a_voir[:TOURS_PAR_PASSE]
    ecrits = souvenirs.consolider(a_voir, redaction.extraire_souvenirs,
                        redaction.extraire_faits, compte)
    if ecrits is None:
        # Rien n a ete retenu parce que l extraction a echoue : la soiree sera
        # reprise au prochain passage, on n avance pas le curseur. On le DIT :
        # sans ce drapeau, un echec s'affichait comme « rien de neuf » (03/11).
        _DERNIER_RANGEMENT["echec"] = True
        return []
    fil.ecrire_souvenirs_jusqu_a(depuis + len(a_voir))
    # Les règles de conduite se rangent à part : ce n'est pas un souvenir de ce
    # qui est arrivé, c'est une consigne pour la suite.
    _garder_les_regles(a_voir)
    _reviser_profil(a_voir)
    _lancer_atelier(tours)
    try:
        suivi.noter(dict(compte, evenement="consolidation",
                         tours=len(tours) - depuis))
    except OSError:
        pass
    _DERNIER_RANGEMENT["souvenirs"] = len(ecrits)
    if ecrits:
        _DERNIER_RANGEMENT["quand"] = datetime.datetime.now().strftime("%H:%M")
    if ecrits:
        sys.stderr.write("souvenirs consolidés : %d\n" % len(ecrits))
    return ecrits


def _recu_rangement(prefixe="rangé"):
    """Le reçu du dernier rangement, tel qu'il s'affiche sous les boutons."""
    souvenirs_ecrits = _DERNIER_RANGEMENT.get("souvenirs", 0)
    regles_ecrites = _DERNIER_RANGEMENT.get("regles", 0)
    morceaux = []
    if souvenirs_ecrits:
        morceaux.append("%d souvenir%s" % (souvenirs_ecrits, "s" if souvenirs_ecrits > 1 else ""))
    if regles_ecrites:
        morceaux.append("%d règle%s" % (regles_ecrites, "s" if regles_ecrites > 1 else ""))
    if not morceaux:
        if _DERNIER_RANGEMENT.get("echec"):
            return {"ok": True, "texte": "l'écriture a échoué — rien n'est perdu, "
                    "il réessaiera", "souvenirs": 0, "regles": 0, "echec": True}
        return {"ok": True, "texte": "rien de neuf à ranger", "souvenirs": 0, "regles": 0}
    return {"ok": True, "texte": prefixe + " : " + ", ".join(morceaux),
            "souvenirs": souvenirs_ecrits, "regles": regles_ecrites}


def _recu_fin(precedent, recu):
    """Le reçu de la fin, corrigé quand le rangement précédent avait déjà tout écrit.

    Une conversation se range aussi toute seule tous les dix tours : au moment
    d'appuyer sur « arrêter », il n'y a souvent plus rien de neuf. Dire « rien de
    neuf à ranger » laisse croire que rien n'a été gardé (lu par l'utilisateur le
    03/11/2026, juste après une vraie conversation) ; on dit ce qui a été écrit
    et quand.
    """
    if recu.get("souvenirs") or recu.get("regles") or recu.get("echec"):
        return recu
    deja = precedent.get("souvenirs") or 0
    if not deja:
        return recu
    quand = precedent.get("quand")
    corrige = dict(recu)
    corrige["texte"] = ("déjà rangé %s (%d souvenir%s) — la prochaine repart à neuf"
                        % (("à " + quand) if quand else "à l'instant", deja,
                           "s" if deja > 1 else ""))
    return corrige


def _terminer_maintenant():
    """La vraie fin : ranger, écrire le résumé, fermer la conversation, ranger la nuit.

    C'est ce que faisait seulement un au revoir reconnu. Le bouton le fait quand
    l'utilisateur le décide, sans attendre six minutes de silence.
    """
    # Ce que le rangement precedent a ecrit est garde : si celui-ci n'a rien de
    # neuf, le recu doit dire « deja range a telle heure » et non « rien de neuf »
    # (l'utilisateur a lu ca apres une vraie conversation, le 03/11/2026).
    precedent = dict(_DERNIER_RANGEMENT)
    _DERNIER_RANGEMENT.clear()
    _consolider_souvenirs(seuil=1)
    debut = _debut_du_fil()
    # Une conversation fermée compte pour l'atelier de la voix, même si elle
    # n'avait rien de neuf à consolider.
    tours = fil.tours()
    atelier.noter_conversation()
    fil.nouveau()
    _lancer_atelier(tours)
    try:
        _ranger_la_nuit("il a appuyé sur arrêter", debut)
    except Exception as erreur:
        _signaler("nuit", erreur)
    return _recu_fin(precedent, _recu_rangement("conversation rangée"))


def _ranger_puis_fermer():
    """Range la conversation comme le bouton « arrêter », puis éteint le serveur.

    C'est le geste que le lanceur demande quand on clique sur son bouton
    d'arrêt : sans lui, la séance fermée par là gardait ses mots mais perdait
    son résumé, ses règles et ses souvenirs (constaté le 03/11 : le serveur
    laissait finir le travail en cours, puis s'éteignait sans rien ranger).
    """
    try:
        with travail("fin de conversation"):
            _terminer_maintenant()
    except Exception as erreur:      # un rangement qui échoue ne bloque pas l'arrêt
        _signaler("arrêt", erreur)
    finally:
        _fermer_quand_possible()


def _demander_arret():
    """Le geste d'arrêt demandé de l'extérieur, tel qu'on répond au lanceur.

    On répond « occupé » exprès : le lanceur n'insiste pas quand un programme
    dit qu'il travaille, et le rangement peut dépasser ses dix secondes
    d'attente (il interroge le modèle).
    """
    if not ARRET_EN_COURS.is_set():
        ARRET_EN_COURS.set()
        threading.Thread(target=_ranger_puis_fermer, daemon=True).start()
    return {"ok": True, "occupe": True, "travaux": ["fin de conversation"],
            "message": "Mnemoptra range la conversation, puis se ferme tout seul."}


def _reviser_profil(tours):
    """Réécrit « ce qui compte pour lui » à partir des verbatims, en fin de conversation.

    Il ne range rien et n'efface rien : c'est un critère de lecture qui entre dans les
    consignes d'extraction des conversations suivantes. Une panne laisse le profil
    d'avant en place — un critère faux se corrige la nuit suivante, une perte ne se
    rattrape pas.
    """
    if not tours:
        return 0
    try:
        ancien = profil.lire()
        nouveau = profil.reviser(tours, ancien, datetime.date.today().isoformat())
        if not nouveau or nouveau.strip() == ancien.strip():
            return 0
        profil.ecrire(nouveau)
    except Exception as erreur:
        _signaler("profil", erreur)
        return 0
    _DERNIER_RANGEMENT["profil"] = 1
    sys.stderr.write("profil d'importance : révisé\n")
    return 1


def _garder_les_regles(tours):
    """Range ce que l'utilisateur a demandé, ce qu'il a demandé d'arrêter, et ce que le miroir a promis.

    Un échec du modèle n'interrompt pas la consolidation : les souvenirs et les
    faits sont déjà écrits, et la conversation suivante reprendra la demande.
    """
    if not tours:
        return 0
    try:
        propose = redaction.extraire_regles(tours, datetime.date.today().isoformat())
    except Exception as erreur:
        _signaler("regles", erreur)
        return 0
    if not propose:
        return 0
    try:
        compte = regles.ajouter(propose.get("consignes"), propose.get("engagements"))
    except OSError as erreur:
        _signaler("regles", erreur)
        return 0
    _DERNIER_RANGEMENT["regles"] = compte.get("ecrites", 0)
    if compte.get("ecrites"):
        sys.stderr.write("regles de conduite : %d ecrite(s)\n" % compte["ecrites"])
    return compte.get("ecrites", 0)


class Mnemoptra(BaseHTTPRequestHandler):
    server_version = "Mnemoptra/" + VERSION

    # -- outils -------------------------------------------------------
    def _hote_ok(self):
        hote = (self.headers.get("Host") or "").strip().lower()
        nom = hote.rsplit(":", 1)[0]
        return nom in ("127.0.0.1", "localhost", "::1", "[::1]")

    def _origine_ok(self):
        origine = self.headers.get("Origin")
        if not origine:
            return True
        autorisees = {
            "http://127.0.0.1:%d" % self.server.server_port,
            "http://localhost:%d" % self.server.server_port,
            # La forme IPv6 de la boucle locale : sans elle, les corrections
            # étaient refusées à qui ouvrait la page par [::1] (revue du 27/10).
            "http://[::1]:%d" % self.server.server_port,
        }
        return origine in autorisees

    def _envoyer(self, code, corps, type_mime):
        self.send_response(code)
        self.send_header("Content-Type", type_mime)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # Une page visitee ne doit pas pouvoir encadrer /memoire et cliquer a sa place.
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(corps)

    def _json(self, code, donnees):
        corps = json.dumps(donnees, ensure_ascii=False).encode("utf-8")
        self._envoyer(code, corps, "application/json; charset=utf-8")

    def _refus(self):
        self._json(403, {"erreur": "adresse non locale"})

    def log_request(self, code="-", size="-"):
        # Jamais de question dans le journal : seulement la route.
        sys.stderr.write("%s %s %s\n" % (self.command, urlparse(self.path).path, code))

    def log_message(self, format, *args):
        pass

    # -- lecture ------------------------------------------------------
    def do_GET(self):
        if not self._hote_ok():
            return self._refus()
        url = urlparse(self.path)
        chemin = url.path
        parametres = parse_qs(url.query)
        # Sans profil ouvert, il n'y a rien à servir. La page de connexion est la seule
        # porte, et elle n'a besoin que de la liste des prénoms. Une API répond 401 :
        # une page qui reçoit du HTML à la place d'un JSON échoue en silence.
        if _porte_ouverte():
            if chemin in ("/connexion", "/"):
                return self._statique("/connexion.html")
            if chemin == "/api/profils":
                return self._json(200, {"profils": profils.publics()})
            if chemin.startswith("/api/"):
                return self._json(401, {"ferme": True})
            return self._statique("/connexion.html")
        try:
            if chemin == "/api/profil":
                return self._profil_etat()
            if chemin == "/api/banque":
                return self._banque_etat()
            if chemin == "/api/roles":
                return self._json(200, {"roles": compagnons.lister()})
            if chemin == "/api/essai-voix":
                return self._essai_voix(parametres)
            if chemin == "/connexion":
                # Déjà ouvert : la page sert à changer de profil, pas à en ouvrir un second.
                return self._statique("/connexion.html")
            if chemin == "/api/etat":
                return self._etat()
            if chemin == "/api/modeles":
                return self._modeles()
            if chemin == "/api/fiches":
                return self._json(200, {"fiches": recherche.index().fiches()})
            if chemin == "/api/fiche":
                return self._fiche(parametres)
            if chemin == "/api/chercher":
                return self._chercher(parametres)
            if chemin == "/api/traits":
                return self._traits()
            if chemin == "/api/catalogue":
                return self._catalogue()
            if chemin == "/api/memoire":
                return self._memoire()
            if chemin == "/api/memoire/texte":
                return self._memoire_texte(parametres)
            if chemin == "/memoire":
                return self._statique("/memoire.html")
            if chemin == "/admin":
                return self._statique("/admin.html")
            if chemin == "/api/prompt":
                return self._prompt()
            if chemin == "/api/effacer":
                # Ce qui reste, en clair : une suppression qu'on ne mesure pas
                # est une suppression qu'on croit faite.
                return self._json(200, effacement.etat())
            if chemin == "/api/voix":
                # La voix choisie et les quatre proposées ; le fichier dit tout.
                return self._json(200, reglages.etat())
            if chemin == "/api/cles":
                # Ce que la page peut savoir : présente ou absente. Jamais la valeur.
                return self._json(200, cles.etat())
            if chemin == "/api/faits":
                return self._json(200, {"faits": faits.lire()})
            if chemin == "/api/a-verifier":
                return self._a_verifier()
            if chemin == "/api/tableau":
                return self._tableau()
            if chemin == "/api/relire":
                return self._relire()
            if chemin == "/faits":
                return self._statique("/faits.html")
            if chemin == "/api/parler/etat":
                parler.prechauffer()
                return self._json(200, parler.instance().etat())
            # L'application s'ouvre sur le miroir : c'est là qu'on parle. Le fil
            # écrit est l'autre vue, à côté, pas l'entrée.
            if chemin in ("/", ""):
                return self._statique("/miroir.html")
            if chemin == "/miroir":
                return self._statique("/miroir.html")
            if chemin == "/fil":
                return self._statique("/index.html")
            if chemin == "/api/fil":
                # Toute la conversation active, sans coupure : le miroir la déroule
                # en pause (demandé le 02/12/2026). Tronquer à quarante tours faisait
                # disparaître le début d'une longue conversation, et c'est justement
                # le début qu'on veut relire.
                tours = fil.tours()
                return self._json(200, {"tours": tours, "resume": fil.resume(),
                                        "nombre": len(tours)})
            return self._statique(chemin)
        except Exception as erreur:  # jamais de trace technique à l'écran
            sys.stderr.write("ERREUR %s: %s\n" % (chemin, type(erreur).__name__))
            return self._json(500, {"erreur": "erreur interne"})

    def _etat(self):
        ix = recherche.index()
        donnees = ix.etat()
        donnees["fiches"] = len(ix.fiches())
        donnees.update({
            "version": VERSION,
            "moteur": "deepseek" if redaction.disponible() else "extractif",
            "genres": recherche.GENRES_LISIBLES,
            "seuils": {"couverture": recherche.COUVERTURE_MIN, "score": recherche.SCORE_MIN},
            "notation": notation.etat(),
            "sens": semantique.etat(),
            "ollama": ollama.etat(),
            "travaux": travaux_en_cours(),
        })
        return self._json(200, donnees)

    def _sauvegarde(self):
        bilan = _sauvegarder("à la demande")
        if bilan is None:
            return self._json(500, {"ok": False,
                                    "message": "Sauvegarde impossible : le disque G n'est pas monté ?"})
        return self._json(200, {
            "ok": True, "archive": bilan["archive"], "fichiers": bilan["fichiers"],
            "message": "Sauvegardé : %d fichiers, %.1f Mo, dans %s"
                       % (bilan["fichiers"], bilan["octets_zip"] / 1e6, bilan["archive"]),
        })

    def _fin(self):
        """La page se ferme : c'est une fin de conversation, donc la nuit se range tout de suite.

        On ne ferme pas le fil ici : un simple rechargement de page ne doit pas couper la
        conversation en deux. Le fil se ferme au silence (veille) ou sur un vrai départ.
        """
        chemin = _ranger_la_nuit("page fermée", _debut_du_fil())
        return self._json(200, {"ok": True, "nuit": chemin})

    def _terminer(self):
        """Arrêter vraiment la conversation : ranger, puis fermer, puis le dire."""
        with travail("fin de conversation"):
            fait = _terminer_maintenant()
        return self._json(200, fait)

    def _quitter(self):
        """Le bouton d'arrêt du lanceur : ranger la conversation, puis fermer."""
        return self._json(200, _demander_arret())

    # -- les modèles ---------------------------------------------------------
    def _modeles(self):
        """Ceux qu'on sait joindre, et celui qui écrit en ce moment."""
        actif = modeles.actif()
        liste = []
        for identifiant, entree in modeles.TABLE.items():
            liste.append({
                "identifiant": identifiant,
                "nom": entree["nom"],
                "modele": entree["modele"],
                "remarque": entree["remarque"],
                "sur_le_poste": not entree.get("cle"),
                "cle": modeles.a_une_cle(entree),
                # Le NOM de la clé, jamais sa valeur : l'écran dit laquelle manque.
                "cle_nom": entree.get("cle"),
                "actif": identifiant == actif["identifiant"],
            })
        return self._json(200, {
            "actif": actif,
            "modeles": liste,
            # Quand la variable d'environnement décide, le bouton ne peut rien
            # changer : la page le dit au lieu de faire semblant (bancs, essais).
            "force": actif["source"] == "variable d'environnement",
        })

    def _choisir_modele(self):
        """Choisit le modèle du quotidien ; il écrit au tour suivant, sans redémarrage."""
        demande = self._corps_json()
        if demande is None:
            return
        identifiant = str(demande.get("modele") or "").strip()
        if identifiant not in modeles.TABLE:
            return self._json(400, {"erreur": "modèle inconnu : %s" % identifiant})
        if os.environ.get("MNEMOPTRA_MODELE"):
            return self._json(409, {"erreur": "le modèle est forcé par la variable MNEMOPTRA_MODELE"})
        entree = modeles.TABLE[identifiant]
        if not modeles.a_une_cle(entree):
            # Choisir un modèle sans clé rend le miroir muet : le refus arrive ici,
            # pas dans une réponse vide que personne ne comprend (29/10/2026).
            return self._json(409, {
                "erreur": "aucune clé « %s » : l'ajouter une fois, puis réessayer" % entree["cle"],
                "cle_nom": entree["cle"],
            })
        modeles.ecrire_reglage(identifiant)
        actif = redaction.rafraichir_cible()
        return self._json(200, {
            "ok": True,
            "actif": actif,
            "message": "%s écrit maintenant les réponses." % modeles.TABLE[identifiant]["nom"],
        })

    def _tester_modele(self):
        """Un essai minuscule : la clé répond-elle, et en combien de temps ?"""
        demande = self._corps_json()
        if demande is None:
            return
        identifiant = str(demande.get("modele") or "").strip() or None
        if identifiant and identifiant not in modeles.TABLE:
            return self._json(400, {"erreur": "modèle inconnu : %s" % identifiant})
        with travail("essai du modèle"):
            essai = modeles.tester(identifiant)
        essai["identifiant"] = identifiant or modeles.actif()["identifiant"]
        return self._json(200, essai)

    def _fiche(self, parametres):
        chemin = (parametres.get("chemin") or [""])[0]
        texte = recherche.index().lire(chemin)
        if texte is None:
            return self._json(404, {"erreur": "fiche inconnue"})
        return self._json(200, {"chemin": chemin, "texte": texte})

    def _chercher(self, parametres):
        question = (parametres.get("q") or [""])[0].strip()
        if not question:
            return self._json(400, {"erreur": "question vide"})
        resultat = vote.chercher(question[:1000], recherche.index(), nombre=SERVIS)
        resultat["question"] = question
        return self._json(200, resultat)

    def _statique(self, chemin):
        if chemin in ("/", ""):
            chemin = "/index.html"
        nom = os.path.basename(chemin)
        fichier = os.path.join(STATIQUE, nom)
        if not os.path.isfile(fichier):
            return self._json(404, {"erreur": "introuvable"})
        with open(fichier, "rb") as flux:
            corps = flux.read()
        self._envoyer(200, corps, TYPES.get(os.path.splitext(nom)[1], "application/octet-stream"))

    # -- question -----------------------------------------------------
    def do_POST(self):
        # Une panne dans un POST ne doit pas couper la connexion sans reponse :
        # la page resterait avec une question sans reponse (revue du 27/10).
        try:
            return self._router_post()
        except Exception as erreur:
            _signaler("POST " + urlparse(self.path).path, erreur)
            try:
                self._json(500, {"erreur": "le serveur a eu une panne"})
            except Exception:
                pass

    def _router_post(self):
        if not self._hote_ok() or not self._origine_ok():
            return self._refus()
        if _porte_ouverte():
            if urlparse(self.path).path == "/api/connexion":
                return self._connexion()
            return self._json(401, {"ferme": True})
        if urlparse(self.path).path == "/api/profil/quitter":
            return self._profil_quitter()
        if urlparse(self.path).path == "/api/profil/ouvrir":
            return self._profil_ouvrir()
        if urlparse(self.path).path == "/api/profil/modifier":
            return self._profil_modifier()
        if urlparse(self.path).path == "/api/profil/creer":
            return self._profil_creer()
        if urlparse(self.path).path == "/api/profil/supprimer":
            return self._profil_supprimer()
        if urlparse(self.path).path == "/api/profil/mot-de-passe":
            return self._profil_mot_de_passe()
        if urlparse(self.path).path == "/api/banque":
            return self._banque_ecrire()
        if urlparse(self.path).path == "/api/sauvegarde":
            return self._sauvegarde()
        if urlparse(self.path).path == "/api/fin":
            return self._fin()
        if urlparse(self.path).path == "/api/terminer":
            return self._terminer()
        if urlparse(self.path).path == "/api/quitter":
            return self._quitter()
        if urlparse(self.path).path == "/api/modeles/choisir":
            return self._choisir_modele()
        if urlparse(self.path).path == "/api/modeles/tester":
            return self._tester_modele()
        if urlparse(self.path).path == "/api/transcrire":
            return self._transcrire()
        if urlparse(self.path).path == "/api/ecoute":
            return self._ecoute()
        if urlparse(self.path).path == "/api/demander/flux":
            return self._demander_flux()
        if urlparse(self.path).path == "/api/memoire/ecrire":
            return self._memoire_ecrire()
        if urlparse(self.path).path == "/api/prompt/ecrire":
            return self._prompt_ecrire()
        if urlparse(self.path).path == "/api/cles":
            return self._cles_ecrire()
        if urlparse(self.path).path == "/api/cles/effacer":
            return self._cles_effacer()
        if urlparse(self.path).path == "/api/prompt/defaut":
            return self._prompt_defaut()
        if urlparse(self.path).path == "/api/faits/annuler":
            return self._annuler_fait()
        if urlparse(self.path).path == "/api/faits/supprimer":
            return self._supprimer_fait()
        if urlparse(self.path).path == "/api/faits/corriger":
            return self._corriger_fait()
        if urlparse(self.path).path == "/api/faits/retablir":
            return self._retablir_fait()
        if urlparse(self.path).path == "/api/traits/retirer":
            return self._retirer_trait()
        if urlparse(self.path).path == "/api/catalogue/ajouter":
            return self._ajouter_au_catalogue()
        if urlparse(self.path).path == "/api/catalogue/retirer":
            return self._retirer_du_catalogue()
        if urlparse(self.path).path == "/api/visite":
            return self._marquer_visite()
        if urlparse(self.path).path == "/api/notation":
            return self._notation_ecrire()
        if urlparse(self.path).path == "/api/effacer":
            return self._effacer()
        if urlparse(self.path).path == "/api/effacer/fichier":
            return self._effacer_fichier()
        if urlparse(self.path).path == "/api/voix":
            return self._voix_choisir()
        if urlparse(self.path).path == "/api/parler":
            return self._parler()
        if urlparse(self.path).path == "/api/nouveau":
            ecrits = _consolider_souvenirs(seuil=4)
            debut_conversation = _debut_du_fil()
            tours = fil.tours()
            atelier.noter_conversation()
            fil.nouveau()
            _lancer_atelier(tours)
            _ranger_la_nuit("conversation neuve", debut_conversation)
            return self._json(200, {"ok": True, "souvenirs": len(ecrits)})
        if urlparse(self.path).path != "/api/demander":
            return self._json(404, {"erreur": "introuvable"})
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > CORPS_MAX:
            return self._json(413, {"erreur": "question trop longue"})
        try:
            demande = json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"erreur": "demande illisible"})
        question = (demande.get("question") or "").strip()
        if not question:
            return self._json(400, {"erreur": "question vide"})
        rediger = bool(demande.get("rediger", True))
        return self._demander(question[:1000], rediger)

    def _controle(self):
        """Ce que la mémoire demande de regarder : contradictions, âges faux, délicats.

        Calculé à chaque chargement, pas dans une commande que personne ne lance.
        Un contrôle qui casse ne ferme pas la page : l'erreur part au journal.
        """
        vivants = faits.lire(avec_annules=False)
        try:
            controle = contradictions.analyser(vivants)
        except Exception as erreur:
            sys.stderr.write("CONTRADICTIONS %s\n" % type(erreur).__name__)
            return {"ecarts": [], "ages_incoherents": [], "metas": [], "mesures": len(vivants)}
        controle["delicats"] = len(faits.delicats_restants(_photo_a_verifier()))
        return controle

    def _tableau(self):
        """Les nombres du haut de la page : ce que la mémoire contient, ce qui attend."""
        tous = faits.lire()
        controle = self._controle()
        # Même règle que /api/relire : sans visite enregistrée, « depuis » c'est
        # aujourd'hui — sinon l'en-tête et la file annoncent deux nombres différents.
        depuis = tableau.depuis_le_fichier(_chemin_visite()) or datetime.date.today()
        resultat = tableau.chiffres(tous, tableau.compter_fichiers(recherche.RACINE),
                                    notation.etat().get("notes", 0), controle, depuis)
        resultat["lisible"] = tableau.lisible(resultat)
        resultat["controle"] = controle
        return self._json(200, resultat)

    def _relire(self):
        """Tout ce qui attend une decision, en un seul appel.

        Les faits entres depuis la derniere visite viennent en tete : c'est ce que
        la memoire a retenu des conversations, et ce qu'il peut barrer ou corriger.
        """
        tous = faits.lire()
        vivants = [fait for fait in tous if not fait["annule"]]
        controle = self._controle()
        depuis = tableau.depuis_le_fichier(_chemin_visite())
        # Première visite : on montre ce qui est entré aujourd'hui plutôt que rien.
        # Sans ça, il faudrait cliquer « j'ai tout vu » avant de voir quoi que ce soit.
        reference = depuis or datetime.date.today()
        nouveaux = [fait for fait in vivants
                    if (tableau._jour(fait.get("date")) or datetime.date.min) >= reference]
        return self._json(200, {"controle": controle,
                                "delicats": faits.delicats_restants(_photo_a_verifier()),
                                "nouveaux": nouveaux[-50:],
                                "nouveaux_total": len(nouveaux),
                                "visite": depuis.isoformat() if depuis else None})

    def _marquer_visite(self):
        jour = tableau.noter_visite(_chemin_visite())
        return self._json(200, {"ok": True, "visite": jour.isoformat()})

    def _a_verifier(self):
        """Les faits délicats du dernier passage de relecture, et son bilan."""
        dossier = os.path.join(fil.RACINE, "relire")

        def lire_json(nom, defaut):
            try:
                with open(os.path.join(dossier, nom), encoding="utf-8") as flux:
                    return json.load(flux)
            except (OSError, ValueError):
                return defaut

        # La liste est une photo du dernier passage : on la remet d'accord avec
        # la mémoire, sinon un fait barré reste affiché comme à vérifier.
        return self._json(200, {"faits": faits.delicats_restants(lire_json("a-verifier.json", [])),
                                "dernier": lire_json("dernier-passage.json", {}),
                                "controle": self._controle()})

    def _memoire(self):
        # Les notes de section, rangées par document : c'est là que se trouve
        # la nuance (une fiche peut être anodine et sa section « Famille »
        # délicate). On les sert avec le document, sinon elles restent invisibles.
        notes_par_document = {}
        for cle_note, note in notation.toutes().items():
            chemin_note, _, section_note = cle_note.partition("#")
            if not section_note:
                continue
            notes_par_document.setdefault(chemin_note, {})[section_note] = {
                "section": section_note,
                "theme": note.get("theme", ""),
                "intensite": note.get("intensite", 0),
                "delicatesse": note.get("delicatesse", 0),
                "statut": note.get("statut", ""),
            }
        # Un dossier ne dit pas ce que contient un fichier : memoire-etendue/
        # porte les cinq fiches écrites ET les 48 conversations importées.
        # Les mélanger sous une seule étiquette fait lire des conversations
        # brutes en croyant lire des fiches (payé le 27/10).
        par_section = {}
        for dossier in ("memoire-vivante", "memoire", "memoire-episodique", "memoire-etendue",
                        "memoire-conversations"):
            absolu = os.path.join(RACINE, dossier)
            if not os.path.isdir(absolu):
                continue
            for base, _, noms in os.walk(absolu):
                for nom in sorted(noms):
                    if not nom.endswith(".md"):
                        continue
                    chemin = os.path.join(base, nom)
                    rel = os.path.relpath(chemin, RACINE).replace(os.sep, "/")
                    try:
                        with open(chemin, encoding="utf-8", errors="replace") as flux:
                            complet = flux.read()
                        octets = os.path.getsize(chemin)
                    except OSError:
                        # Un fichier qu'on ne peut pas lire (droits, lien mort) ne
                        # doit pas fermer toute la page « sa mémoire » : on saute
                        # cette fiche et on sert les autres (revue du 27/10).
                        continue
                    tete = complet[:4000]
                    titre = ""
                    m = re.search(r"^titre:\s*(.+)$", tete, re.MULTILINE)
                    if m:
                        titre = m.group(1).strip()
                    if not titre:
                        m = re.search(r"^#\s+(.+)$", tete, re.MULTILINE)
                        titre = m.group(1).strip() if m else nom[:-3]
                    d = re.search(r"^date:\s*(.+)$", tete, re.MULTILINE)
                    entete = notation.entete_du(complet)
                    note = notation.note_ou_marques(rel)
                    emotion = (entete.get("emotion") or "").strip()
                    if note and emotion.lower() not in ("", "emotion", "émotion"):
                        # L'émotion d'un souvenir est écrite dans son en-tête,
                        # pas dans la grille : on la montre avec le reste. Un
                        # en-tête qui ne contient que le mot « émotion » est un
                        # champ vide déguisé : on ne l'affiche pas.
                        note = dict(note)
                        note["emotion"] = emotion
                    ordre = [s["titre"].strip() for s in
                             recherche._sections(recherche.sans_entete(complet))]
                    notes_sections = [notes_par_document[rel][nom_section]
                                      for nom_section in ordre
                                      if nom_section and nom_section in notes_par_document.get(rel, {})]
                    cle_section = dossier
                    if dossier == "memoire-etendue":
                        cle_section = ("memoire-etendue-fiches"
                                       if entete.get("type") == "fiche"
                                       else "memoire-etendue-conversations")
                    fichiers = par_section.setdefault(cle_section, [])
                    fichiers.append({"chemin": rel, "titre": titre[:120],
                                     "date": (d.group(1).strip()[:10] if d else ""),
                                     "octets": octets,
                                     "note": note,
                                     "sections_notes": notes_sections,
                                     "note_perimee": (notation.note(rel) is not None
                                                      and notation.perimee(rel, complet)),
                                     "usage": notation.usage_de(rel)})
        ordre_sections = ("memoire-vivante", "memoire", "memoire-episodique",
                          "memoire-etendue-fiches", "memoire-etendue-conversations")
        sections = [{"dossier": cle, "fichiers": par_section.get(cle, [])}
                    for cle in ordre_sections if par_section.get(cle)]
        # Ce qui monte, ce qui s'éloigne (note §13) : lecture seule, replié par défaut
        # dans la page. C'est l'observation qui permet de voir si le mécanisme dérive.
        try:
            vu = nuit.veillee()
            poids_vivants = {"acces": acces.etat(), "charge": charge.etat(),
                             "montes": vu["montes"], "eloignes": vu["eloignes"],
                             "consolidables": len(vu["consolidables"])}
        except (OSError, ValueError):
            poids_vivants = {}
        return self._json(200, {"sections": sections, "faits": faits.lire(),
                                "grille": notation.grille(),
                                "poids_vivants": poids_vivants})

    def _memoire_texte(self, parametres):
        absolu = _chemin_memoire((parametres.get("chemin") or [""])[0])
        if not absolu or not os.path.isfile(absolu):
            return self._json(404, {"erreur": "fichier inconnu"})
        with open(absolu, encoding="utf-8", errors="replace") as flux:
            return self._json(200, {"texte": flux.read()})

    def _memoire_ecrire(self):
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > 2 * 1024 * 1024:
            return self._json(413, {"erreur": "texte trop long"})
        try:
            demande = json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"erreur": "demande illisible"})
        absolu = _chemin_memoire(str(demande.get("chemin") or ""))
        if not absolu or not os.path.isfile(absolu):
            return self._json(404, {"erreur": "fichier inconnu"})
        texte = str(demande.get("texte") or "")
        if not texte.strip():
            return self._json(400, {"erreur": "texte vide"})
        with open(absolu, encoding="utf-8", errors="replace") as flux:
            ancien = flux.read()
        if ancien == texte:
            return self._json(200, {"ok": True, "change": False})
        # Une copie datée : on corrige, on ne perd pas la version d'avant.
        os.makedirs(HISTORIQUE, exist_ok=True)
        rel = os.path.relpath(absolu, RACINE).replace(os.sep, "-")
        # Deux corrections le meme jour ne doivent pas ecraser la meme sauvegarde
        # (trouve par la revue du 27/10) : on numerote, et on ecrit a cote puis
        # on remplace, pour qu une coupure ne laisse pas un fichier a moitie ecrit.
        base = os.path.join(HISTORIQUE, datetime.date.today().isoformat() + "-" + rel)
        copie = base
        rang = 2
        while os.path.exists(copie):
            copie = base + "-" + str(rang)
            rang += 1
        with open(copie + ".part", "w", encoding="utf-8") as flux:
            flux.write(ancien)
        # Ce sont des paroles intimes : lisibles par lui seul, jamais par le groupe
        # (la copie naissait en 0664, revue du 02/12/2026).
        os.chmod(copie + ".part", 0o600)
        os.replace(copie + ".part", copie)
        # On marque la relecture dans l'en-tête : une fiche corrigée par lui
        # n'est plus « non relue ».
        jour = datetime.date.today().isoformat()
        if texte.startswith("---\n"):
            fin = texte.find("\n---", 4)
            if fin > 0:
                tete, reste = texte[:fin], texte[fin:]
                tete = re.sub(r"^relu_le:.*$", "", tete, flags=re.MULTILINE).rstrip()
                texte = tete + "\nrelu_le: " + jour + reste
        with open(absolu + ".part", "w", encoding="utf-8") as flux:
            flux.write(texte)
        # Une fiche est en 0600 ; la réécrire sans mode la passait en 0664
        # (mesuré : umask 0002, revue du 02/12/2026). On garde ses droits.
        try:
            os.chmod(absolu + ".part", os.stat(absolu).st_mode & 0o777)
        except OSError:
            os.chmod(absolu + ".part", 0o600)
        os.replace(absolu + ".part", absolu)
        sys.stderr.write("MEMOIRE corrigée : %s\n" % os.path.relpath(absolu, RACINE))
        return self._json(200, {"ok": True, "change": True, "copie": os.path.relpath(copie, RACINE)})

    # -- le prompt système (administration) ---------------------------
    def _prompt(self):
        """Le prompt en vigueur, son origine, et ce que le programme y lit encore."""
        en_vigueur = prompt.lire(redaction.CONSIGNES)
        return self._json(200, {
            "texte": en_vigueur,
            "source": prompt.source(),
            "defaut": redaction.CONSIGNES,
            "reperes": prompt.reperes(en_vigueur),
            "longueur": len(en_vigueur),
            "longueur_defaut": len(redaction.CONSIGNES),
            "fichier": os.path.relpath(prompt.CHEMIN, RACINE),
            "plancher": prompt.PLANCHER,
        })

    def _prompt_ecrire(self):
        """Enregistre le prompt écrit par l'utilisateur : une copie, le défaut reste."""
        demande = self._corps_json()
        if demande is None:
            return
        texte = demande.get("texte")
        if not isinstance(texte, str):
            return self._json(400, {"erreur": "texte manquant"})
        # Un prompt de la banque sert à plusieurs profils : seul le superadmin le
        # corrige. Un profil ordinaire corrige sa copie locale, pas celle des autres.
        ouvert = profils.lire(profils.courant())
        banque_de_prompt = (ouvert.get("prompt") or profils.SOCLE) != profils.SOCLE
        if banque_de_prompt and not ouvert.get("superadmin"):
            return self._json(403, {"erreur": "ce prompt vient de la banque et sert à "
                                              "d'autres profils : seul le superadmin le corrige"})
        ok, message = prompt.ecrire(texte)
        if not ok:
            return self._json(400, {"erreur": message})
        en_vigueur = prompt.lire(redaction.CONSIGNES)
        sys.stderr.write("PROMPT enregistre : %d caracteres\n" % len(en_vigueur))
        return self._json(200, {"ok": True, "message": message,
                                "source": prompt.source(),
                                "longueur": len(en_vigueur),
                                "reperes": prompt.reperes(en_vigueur)})

    def _cles_ecrire(self):
        """Pose ou remplace une clé. Le journal note le nom, jamais la valeur."""
        demande = self._corps_json()
        if demande is None:
            return
        try:
            etat = cles.ecrire(demande.get("nom"), demande.get("valeur"))
        except ValueError as erreur:
            return self._json(400, {"erreur": str(erreur)})
        sys.stderr.write("CLE posee : %s\n" % (demande.get("nom") or "?"))
        return self._json(200, dict(etat, ok=True))

    def _cles_effacer(self):
        """Retire une clé. Le modèle qui s'en servait le dira au prochain essai."""
        demande = self._corps_json()
        if demande is None:
            return
        try:
            etat = cles.effacer(demande.get("nom"))
        except ValueError as erreur:
            return self._json(400, {"erreur": str(erreur)})
        sys.stderr.write("CLE retiree : %s\n" % (demande.get("nom") or "?"))
        return self._json(200, dict(etat, ok=True))

    def _prompt_defaut(self):
        """Revenir au prompt d'origine : on efface la copie, le socle du code reprend."""
        # Si le prompt vient de la banque, l'effacer effacerait le texte des autres
        # profils qui le désignent. On refuse, et on dit le geste qui va bien.
        ouvert = profils.lire(profils.courant())
        if (ouvert.get("prompt") or profils.SOCLE) != profils.SOCLE:
            return self._json(400, {"erreur": "ce prompt vient de la banque : choisissez "
                                              "« socle » dans le profil plutôt que de l'effacer"})
        effacee = prompt.revenir()
        sys.stderr.write("PROMPT revenu au defaut (copie effacee : %s)\n" % effacee)
        return self._json(200, {"ok": True, "copie_effacee": effacee,
                                "texte": redaction.CONSIGNES,
                                "source": prompt.source(),
                                "longueur": len(redaction.CONSIGNES),
                                "reperes": prompt.reperes(redaction.CONSIGNES)})

    def _notation_ecrire(self):
        """Corrige une note. C'est un geste de l'utilisateur, et il est marqué comme tel."""
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > CORPS_MAX:
            return self._json(413, {"erreur": "demande trop longue"})
        try:
            demande = json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"erreur": "demande illisible"})
        rel = str(demande.get("chemin") or "")
        absolu = _chemin_memoire(rel)
        if not absolu or not os.path.isfile(absolu):
            return self._json(404, {"erreur": "fichier inconnu"})
        champs = demande.get("champs")
        if not isinstance(champs, dict) or not champs:
            return self._json(400, {"erreur": "note vide"})
        if isinstance(champs.get("personnes"), str):
            champs["personnes"] = [p.strip() for p in champs["personnes"].split(",") if p.strip()]
        note, defauts = notation.noter(rel, champs,
                                       section=str(demande.get("section") or ""),
                                       par="moi", fusion=bool(demande.get("fusion")))
        if defauts:
            return self._json(400, {"erreur": " ; ".join(defauts), "defauts": defauts})
        sys.stderr.write("NOTE corrigée : %s\n" % rel)
        return self._json(200, {"ok": True, "note": note})

    def _annuler_fait(self):
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > CORPS_MAX:
            return self._json(413, {"erreur": "demande trop longue"})
        try:
            demande = json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"erreur": "demande illisible"})
        try:
            numero = int(demande.get("numero", -1))
        except (TypeError, ValueError):
            return self._json(400, {"erreur": "numéro illisible"})
        ok = faits.annuler(numero, str(demande.get("raison") or ""),
                           str(demande.get("texte") or "") or None)
        return self._json(200 if ok else 400, {"ok": ok, "faits": faits.lire()})

    def _supprimer_fait(self):
        """Efface un fait pour de bon (le miroir, lui, ne fait que barrer)."""
        demande = self._corps_json()
        if demande is None:
            return None
        if not isinstance(demande, dict):
            return self._json(400, {"erreur": "demande illisible"})
        try:
            numero = int(demande.get("numero", -1))
        except (TypeError, ValueError):
            return self._json(400, {"erreur": "numéro illisible"})
        texte = str(demande.get("texte") or "").strip()
        if not texte:
            # Sans le texte, on effacerait une ligne au seul numéro, et le
            # numéro glisse quand une ligne est ajoutée ou barrée ailleurs.
            return self._json(400, {"erreur": "il manque le texte du fait"})
        ok = faits.supprimer(numero, texte)
        return self._json(200 if ok else 400, {"ok": ok, "faits": faits.lire()})

    def _corps_json(self, maximum=None):
        """Le corps d'un POST, ou None si la demande ne tient pas debout."""
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > (maximum or CORPS_MAX):
            self._json(413, {"erreur": "demande trop longue"})
            return None
        try:
            return json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"erreur": "demande illisible"})
            return None

    def _corriger_fait(self):
        """Remplace un fait par sa version corrigée : l'ancien est barré, le neuf entre."""
        demande = self._corps_json()
        if demande is None:
            return
        numero = demande.get("numero")
        texte = str(demande.get("texte") or "")
        nouveau = str(demande.get("nouveau") or "")
        if not isinstance(numero, int) or not texte or not nouveau.strip():
            return self._json(400, {"erreur": "il manque le numéro, le texte attendu ou la correction"})
        # La phrase qu'on corrige compte comme elle-même : sans l'exclure, une
        # correction de près était refusée comme doublon (vécu le 28/10).
        if faits.deja_la(nouveau, ignorer={numero}):
            return self._json(400, {"erreur": "cette phrase est déjà dans la mémoire",
                                    "faits": faits.lire()})
        ligne = faits.corriger(numero, nouveau, texte_attendu=texte)
        if not ligne:
            return self._json(400, {"erreur": "cette ligne a changé : recharge la page",
                                    "faits": faits.lire()})
        return self._json(200, {"ok": True, "ligne": ligne, "faits": faits.lire()})

    def _retablir_fait(self):
        """Défait un barre : la ligne redevient vivante, et le geste est daté."""
        demande = self._corps_json()
        if demande is None:
            return
        numero = demande.get("numero")
        if not isinstance(numero, int):
            return self._json(400, {"erreur": "il manque le numéro"})
        ok = faits.retablir(numero, texte_attendu=str(demande.get("texte") or "") or None)
        return self._json(200 if ok else 400, {"ok": ok, "faits": faits.lire()})

    def _parler(self):
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > CORPS_MAX:
            return self._json(413, {"erreur": "texte trop long"})
        try:
            demande = json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"erreur": "demande illisible"})
        texte = (demande.get("texte") or "").strip()
        if not texte:
            return self._json(400, {"erreur": "texte vide"})
        # Une seule prise pour toute la réponse, servie au fur et à mesure : le ton
        # ne peut pas sauter d'une phrase à l'autre, et le premier son arrive en
        # avance (mesures dans app/flux.py). Le WAV d'un bloc reste le repli.
        if demande.get("flux") and parler.MOTEUR == "zonos":
            return self._parler_en_flux(texte[:1200])
        try:
            audio = parler.instance().synthetiser(texte[:1200])
        except Exception as erreur:
            _signaler("voix", erreur)
            return self._json(503, {"erreur": str(erreur)[:200]})
        return self._envoyer(200, audio, "audio/wav")

    def _effacer(self):
        """Efface conversations, faits ou tout — sans retour possible."""
        demande = self._corps_json(4096)
        if demande is None:
            return None
        if not isinstance(demande, dict):
            return self._json(400, {"erreur": "demande illisible"})
        quoi = str(demande.get("quoi") or "").strip()
        if quoi == "conversations":
            return self._json(200, effacement.conversations())
        if quoi == "faits":
            return self._json(200, effacement.faits_())
        if quoi == "tout":
            return self._json(200, effacement.tout())
        return self._json(400, {"erreur": "quoi effacer ?"})

    def _effacer_fichier(self):
        """Efface une seule trace (une conversation close, un résumé)."""
        demande = self._corps_json(4096)
        if demande is None:
            return None
        if not isinstance(demande, dict):
            return self._json(400, {"erreur": "demande illisible"})
        try:
            bilan = effacement.supprimer_fichier(demande.get("nom"))
        except ValueError as erreur:
            return self._json(400, {"erreur": str(erreur)})
        bilan.update(effacement.etat())
        return self._json(200, bilan)

    # Ce que l'échantillon dit : une phrase courte, qui ne dépend d'aucune mémoire.
    ESSAI_VOIX = ("Bonjour. Voilà ma voix. Elle lira tes souvenirs à voix haute, "
                  "si tu le souhaites.")

    def _essai_voix(self, parametres):
        """Fait entendre une voix sans la garder : l'essai est rendu une fois, puis rangé.

        Choisir une voix à l'aveugle, c'est choisir un prénom sans visage. L'échantillon
        se fabrique avec la voix demandée, part au navigateur, et le réglage du profil
        revient à sa valeur d'avant dans tous les cas — même si la synthèse échoue.
        Le fichier est ensuite gardé sous le dossier du profil : réécouter ne coûte plus
        ni chargement de modèle ni seconde de calcul.
        """
        demande = (parametres.get("voix") or [""])[0].strip()
        fichier = reglages.fichier_de(demande)
        if not fichier and demande in reglages.FICHIERS:
            fichier = demande
        if not fichier:
            return self._json(404, {"erreur": "voix inconnue : a, b, c ou d"})
        cle = next((v["cle"] for v in reglages.VOIXES if v["fichier"] == fichier), "x")
        dossier = os.path.join(os.path.dirname(str(reglages.CHEMIN)), "voix-essais")
        garde = os.path.join(dossier, "%s-%s.wav" % (parler.MOTEUR, cle))
        try:
            with open(garde, "rb") as flux:
                return self._envoyer(200, flux.read(), "audio/wav")
        except OSError:
            pass
        ancienne = reglages.voix()
        essayee = False
        try:
            if ancienne != fichier:
                reglages.ecrire("voix", fichier)
                parler.changer_voix()
                essayee = True
            audio = parler.instance().synthetiser(self.ESSAI_VOIX)
        except Exception as erreur:
            _signaler("voix", erreur)
            return self._json(503, {"erreur": "la voix n'est pas disponible ici : %s"
                                    % str(erreur)[:160]})
        finally:
            if essayee:
                reglages.ecrire("voix", ancienne)
                parler.changer_voix()
        try:
            os.makedirs(dossier, exist_ok=True)
            temporaire = garde + ".part"
            with open(temporaire, "wb") as flux:
                flux.write(audio)
            os.replace(temporaire, garde)
        except OSError as erreur:
            _signaler("voix", erreur)      # l'essai a marché : il part quand même
        return self._envoyer(200, audio, "audio/wav")

    def _voix_choisir(self):
        """Pose la voix choisie : elle prend effet au prochain mot dit."""
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > 4096:
            return self._json(413, {"erreur": "demande trop longue"})
        try:
            demande = json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"erreur": "demande illisible"})
        fichier = (demande.get("voix") or "").strip()
        try:
            reglages.ecrire_voix(fichier)
        except ValueError:
            return self._json(400, {"erreur": "voix inconnue"})
        try:
            parler.changer_voix()
        except Exception as erreur:
            _signaler("voix", erreur)
            return self._json(503, {"erreur": "la voix ne se relance pas"})
        return self._json(200, reglages.etat())

    def _parler_en_flux(self, texte):
        """Le son au fur et à mesure (44 100 Hz, un canal, flottant 32 bits)."""
        # Le premier morceau part avant les entêtes : si le moteur est en panne,
        # on peut encore répondre une erreur lisible au lieu d'un flux vide.
        generateur = flux.flux(texte)
        try:
            premier = next(generateur)
        except StopIteration:
            premier = b""
        except Exception as erreur:
            _signaler("voix", erreur)
            return self._json(503, {"erreur": str(erreur)[:200]})
        self.protocol_version = "HTTP/1.1"
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "audio/pcm")
        self.send_header("X-Echantillons", str(flux.ECHANTILLONS))
        self.send_header("X-Canaux", str(flux.CANAUX))
        self.send_header("X-Flottant", "1")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()

        def ecrire(morceau):
            self.wfile.write(("%x\r\n" % len(morceau)).encode("ascii"))
            self.wfile.write(morceau + b"\r\n")
            self.wfile.flush()

        try:
            if premier:
                ecrire(premier)
            for morceau in generateur:
                ecrire(morceau)
        except Exception as erreur:
            _signaler("voix", erreur)
        finally:
            # La prise en cours est fermée, même si la page a coupé avant la fin.
            try:
                generateur.close()
            except Exception:
                pass
        try:
            # Sans cette fin, la page attend un flux qui n'en a plus.
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except OSError:
            pass

    def _traits(self):
        """Les traits de voix, un par un, pour la page : il peut en retirer un d'un clic."""
        return self._json(200, {"traits": [{"numero": numero, "texte": texte}
                                           for numero, texte in traits.lignes()],
                                "chemin": os.path.relpath(traits.CHEMIN, RACINE)})

    def _catalogue(self):
        """Ce qui est daté, un fait par ligne, pour la page : il peut en retirer un."""
        return self._json(200, {"faits": [{"numero": rang, "date": ligne["date"],
                                           "heure": ligne["heure"],
                                           "sujet": ligne["sujet"],
                                           "fait": ligne["fait"]}
                                          for rang, ligne in enumerate(catalogue.lignes(), 1)],
                                "chemin": os.path.relpath(catalogue.CHEMIN, RACINE)})

    def _corps_court(self, limite=2000):
        """Le corps JSON d'une demande courte, ou None si elle est illisible."""
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > limite:
            self.close_connection = True
            self._json(413, {"erreur": "demande trop longue"})
            return None
        try:
            return json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, TypeError, UnicodeDecodeError):
            self._json(400, {"erreur": "demande illisible"})
            return None

    def _ajouter_au_catalogue(self):
        demande = self._corps_court()
        if demande is None:
            return
        ecrite = catalogue.ajouter(str(demande.get("date") or ""),
                                   str(demande.get("fait") or ""),
                                   str(demande.get("heure") or ""),
                                   str(demande.get("sujet") or ""))
        if ecrite is None:
            return self._json(400, {"erreur": "il faut une date (2026-11-04) et un fait, "
                                              "et pas deux fois le même"})
        return self._json(200, {"ok": True, "fait": ecrite["ligne"],
                                "faits": [{"numero": rang, "date": ligne["date"],
                                           "heure": ligne["heure"],
                                           "sujet": ligne["sujet"],
                                           "fait": ligne["fait"]}
                                          for rang, ligne in enumerate(catalogue.lignes(), 1)]})

    def _retirer_du_catalogue(self):
        demande = self._corps_court()
        if demande is None:
            return
        try:
            numero = int(demande.get("numero") or 0)
        except (ValueError, TypeError):
            return self._json(400, {"erreur": "demande illisible"})
        if not catalogue.retirer(numero):
            return self._json(404, {"erreur": "ce fait daté n'existe pas"})
        return self._json(200, {

            "ok": True,
            "faits": [{"numero": rang, "date": ligne["date"], "heure": ligne["heure"],
                       "sujet": ligne["sujet"], "fait": ligne["fait"]}
                      for rang, ligne in enumerate(catalogue.lignes(), 1)]})

    def _retirer_trait(self):
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > 2000:
            self.close_connection = True
            return self._json(413, {"erreur": "demande trop longue"})
        try:
            demande = json.loads(self.rfile.read(longueur).decode("utf-8"))
            numero = int(demande.get("numero") or 0)
        except (ValueError, TypeError, UnicodeDecodeError):
            return self._json(400, {"erreur": "demande illisible"})
        if not traits.retirer(numero):
            return self._json(404, {"erreur": "ce trait n'existe pas"})
        return self._json(200, {"ok": True,
                                "traits": [{"numero": rang, "texte": texte}
                                           for rang, texte in traits.lignes()]})

    def _ecoute(self):
        """Ce que le micro entend : une probabilite de voix par tranche de 32 ms.

        La page envoie le son brut (16 bits, 16 kHz, mono) par paquets de 256 ms
        pendant que Mnemoptra parle ; ?debut=1 remet le detecteur a zero au debut
        d'un tour.
        """
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > ecoute.TAILLE_MAX:
            # Le corps n'est pas lu : on ferme la connexion plutôt que de laisser
            # ses octets se faire passer pour la requete suivante (HTTP/1.1).
            self.close_connection = True
            return self._json(413, {"erreur": "trop de son d'un coup"})
        # Un client qui annonce une longueur puis se tait ne doit pas tenir un fil.
        try:
            self.connection.settimeout(5)
        except OSError:
            pass
        pcm = self.rfile.read(longueur)
        if not ecoute.disponible():
            return self._json(200, {"disponible": False, "voix": []})
        parametres = parse_qs(urlparse(self.path).query)
        debut = (parametres.get("debut") or ["0"])[0] == "1"
        client = (parametres.get("client") or [""])[0][:32] or None
        try:
            voix = ecoute.voix(pcm, debut=debut, client=client)
        except Exception as erreur:
            _signaler("ecoute", erreur)
            return self._json(500, {"erreur": "le detecteur n'a pas repondu"})
        # La decision se prend ici, avec le son sous la main : la page recoit
        # « coupe » ou « court » et n'a plus a refaire le calcul.
        decision = ecoute.trancher(voix, client=client, debut=debut)
        return self._json(200, {"disponible": True, "voix": voix, **decision})

    def _transcrire(self):
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > 12 * 1024 * 1024:
            return self._json(413, {"erreur": "enregistrement trop long"})
        audio = self.rfile.read(longueur)
        try:
            texte = dictee.transcrire_audio(audio)
        except Exception as erreur:
            _signaler("dictee", erreur)
            return self._json(503, {"erreur": str(erreur)[:200]})
        return self._json(200, {"texte": texte})

    def _preparer(self, question):
        debut = time.time()
        fil.ajouter("moi", question)
        # L'atelier de la voix compte les tours à mesure : il travaille au
        # matériau, pas au calendrier (dix conversations fermées, ou cent
        # cinquante tours).
        try:
            atelier.noter_tours()
        except OSError as erreur:
            _signaler("atelier de la voix", erreur)
        tours = fil.tours()
        if len(tours) - fil.resume_jusqu_a() >= 6:
            # Hors du chemin de la reponse : voir _resumer_en_fond. Le resume
            # de ce tour-la servira au suivant, comme avant.
            threading.Thread(target=_resumer_en_fond, daemon=True).start()
        # Le tour qu on vient d ecrire ne fait pas partie de l historique :
        # la question part deja dans le dernier message, la repeter deux fois
        # au modele lui faisait repondre a cote (constate le 27/10).
        historique = tours[:-1][-12:] if tours else []
        ix = recherche.index()
        provenance = bool(MOTIFS_PROVENANCE.search(question))
        rappel = bool(MOTIFS_RAPPEL.search(question))
        # Les mots et le sens votent (vote.py) : le bon passage sort 87 fois sur 98,
        # contre 65 pour les mots seuls, pour un dixième de seconde et aucun appel.
        try:
            trouve = vote.chercher(question[:1000], ix, nombre=SERVIS, profond=rappel)
        except TypeError:
            trouve = vote.chercher(question[:1000], ix, nombre=SERVIS)
        extraits = trouve["extraits"]
        fin = bool(MOTIFS_FIN.search(question)) and len(question) <= 80
        deuil = bool(MOTS_DEUIL.search(question) or MOTS_DEUIL_NU.search(_sans_accent(question)))
        deuil = deuil and not MOTS_LOGISTIQUE.search(question)
        if deuil:
            sans_logistique = [
                extrait for extrait in extraits
                if not MOTS_LOGISTIQUE.search(extrait["section"] + " " + extrait["titre"] + " "
                                              + extrait["texte"][:300])]
            if len(sans_logistique) >= 2:
                extraits = sans_logistique
            sur_le_pere = [
                extrait for extrait in extraits
                if re.search(r"\bpère\b|\bpapa\b", extrait["titre"] + " " + extrait["texte"][:400],
                             re.IGNORECASE)]
            if len(sur_le_pere) >= 2:
                extraits = sur_le_pere
            # Le portrait de l'homme, pas les circonstances : on le remet en tete.
            portrait = ix.extraits_de("memoire/03-pere-deuil.md", "décrit", 2)
            connus = {(e["chemin"], e["section"], e["debut"]) for e in extraits}
            extraits = [e for e in portrait if (e["chemin"], e["section"], e["debut"]) not in connus] + extraits
            extraits = sorted(extraits, key=lambda e: 0 if e["genre"] == "primordiale" else 1)[:6]
        resultat = {
            "question": question,
            "connu": trouve["connu"],
            "couverture": trouve["couverture"],
            "extraits": extraits,
        }
        demande_ceremonie = (MOTS_LOGISTIQUE.search(question) is not None
                             and re.search(r"\bpère\b|\bpapa\b", question, re.IGNORECASE) is not None)
        if demande_ceremonie:
            section = ix.extraits_de("memoire/03-pere-deuil.md", "obsèques", 2)
            connus = {(e["chemin"], e["section"], e["debut"]) for e in extraits}
            extraits = [e for e in section if (e["chemin"], e["section"], e["debut"]) not in connus] + extraits
            extraits = extraits[:6]
            resultat["extraits"] = extraits
        resultat["provenance"] = provenance
        # « Résume-moi ce qu'on s'est dit » : aucune de ses phrases ne recollera
        # aux notes, donc on apporte le résumé de la dernière conversation close,
        # en tête. C'est ce qui évite « je ne retrouve pas ce dont tu parles ».
        if MOTIFS_CONVERSATION.search(question):
            recents = ix.resumes_conversation(1, jour=_jour_demande(question))
            if recents:
                extraits = recents + extraits
                resultat["extraits"] = extraits[:6]
        resultat["deuil"] = deuil
        resultat["fin"] = fin
        # Une question qui ne trouve rien doit l'avouer ; un simple récit garde les
        # extraits les plus proches, pour que Mnemoptra relie ce qu'il raconte à ce
        # qu'il sait déjà (sinon il répond « tu ne m'en as jamais parlé »).
        # On n'apporte pas la logistique d'un enterrement dans une question qui
        # n'en parle pas : c'est ainsi que « reprendre le travail » s'est retrouvé
        # « la veille des obsèques ».
        if not MOTS_LOGISTIQUE.search(question) and not deuil:
            sans_logistique = [e for e in extraits
                               if not MOTS_LOGISTIQUE.search(e["section"] + " " + e["titre"] + " "
                                                             + e["texte"][:300])]
            if len(sans_logistique) >= 2:
                extraits = sans_logistique
                resultat["extraits"] = extraits
        est_question = ("?" in question) or bool(re.match(
            r"^(qui|que|quoi|où|quand|comment|pourquoi|quel|quelle|quels|quelles|"
            r"est-ce|tu te souviens|rappelle|dis-moi|sais-tu)", question.strip(), re.IGNORECASE))
        # Question non reconnue : des moments proches, marques comme tels. Fait ici,
        # une fois, pour les deux chemins (le non-flux vidait encore la memoire).
        if not trouve["connu"]:
            extraits = _marquer_proches(extraits)
            resultat["extraits"] = extraits
        # Le sens a un plancher (vote.PLANCHER_SENS, calibre le 02/12/2026) :
        # quand ni la couverture des mots ni le meilleur cosinus n'atteignent le
        # nécessaire, on ne sert RIEN au modèle. Vingt souvenirs lointains sont
        # une invitation à inventer ; c'est le cas « je n'ai rien de précis » que
        # le prompt sait déjà dire. Les extraits restent dans le résultat, pour
        # que la page et la trace puissent les montrer.
        cosinus = trouve.get("cosinus_max")
        # Le rappel dans les archives brutes ne part que sur demande explicite
        # (« dans mes vieilles conversations… », « mot pour mot »). Il ne touche
        # ni la notation, ni le journal, ni la trace : seuls les passages servis
        # au modèle changent, et ils portent leur marque d'extrait brut.
        bruts = []
        if archive.est_demande(question):
            try:
                bruts = archive.extraits(question, nombre=archive.NOMBRE)
            except OSError:
                bruts = []
        ignorance = bool(not bruts and not trouve["connu"] and cosinus is not None
                         and cosinus < vote.PLANCHER_SENS)
        extraits_pour_le_prompt = [] if ignorance else bruts + extraits
        # Chaque document effectivement servi prend un rappel de plus : c'est
        # ainsi qu'on saura ce qui compte vraiment, sans le demander à personne.
        try:
            notation.pointer(extraits)
        except OSError:
            pass
        # Le journal des souvenirs (note §10, étape 1) : ce qui a été servi, et ce qu'il
        # a repris de lui-même depuis le tour d'avant. Écrit hors Git, en ajout seul.
        try:
            journal.reprendre(question)
            journal.noter_tour(question, extraits)
        except OSError:
            pass
        # La trace du tour, pour pouvoir auditer apres coup : ce qui a ete cherche,
        # ce qui a ete servi, et si c est passe pour du sur ou du proche.
        entree = {"question": question, "connu": trouve["connu"],
                 "couverture": trouve["couverture"], "meilleur": trouve["meilleur"],
                 "trouves": len(trouve["extraits"]), "servis": len(extraits),
                 "proche": any(e.get("proche") for e in extraits),
                 "ignorance": ignorance, "cosinus_max": cosinus,
                 "archives": len(bruts),
                 "chemins": [e["chemin"] for e in extraits],
                 "resume": len(fil.resume() or ""), "rappel": rappel,
                 "provenance": provenance}
        try:
            suivi.noter(entree)
        except OSError:
            pass
        return {"question": question, "trouve": trouve, "extraits": extraits,
                "extraits_prompt": extraits_pour_le_prompt, "ignorance": ignorance,
                "provenance": provenance, "deuil": deuil, "fin": fin,
                "historique": historique, "est_question": est_question,
                "debut": debut, "rappel": rappel, "resultat": resultat}


    def _demander_flux(self):
        # Même pipeline que _demander, mais le texte part au fil de l eau (NDJSON).
        longueur = int(self.headers.get("Content-Length") or 0)
        if longueur <= 0 or longueur > CORPS_MAX:
            return self._json(413, {"erreur": "question trop longue"})
        try:
            demande = json.loads(self.rfile.read(longueur).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"erreur": "demande illisible"})
        question = (demande.get("question") or "").strip()
        if not question:
            return self._json(400, {"erreur": "question vide"})
        prep = self._preparer(question[:1000])
        extraits = prep["extraits"]
        trouve = prep["trouve"]
        est_question = prep["est_question"]
        resultat = prep["resultat"]
        provenance = prep["provenance"]
        deuil = prep["deuil"]
        fin = prep["fin"]
        historique = prep["historique"]
        debut = prep["debut"]
        rappel = prep.get("rappel", False)
        aujourdhui = datetime.date.today().isoformat()
        # Flux : HTTP/1.1 et encodage « chunked », sinon le navigateur attend la fin
        # de la réponse pour en livrer le premier octet.
        self.protocol_version = "HTTP/1.1"
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # Une page visitee ne doit pas pouvoir encadrer /memoire et cliquer a sa place.
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()

        def ecrire(objet):
            charge = (json.dumps(objet, ensure_ascii=False) + "\n").encode("utf-8")
            self.wfile.write(("%x\r\n" % len(charge)).encode("ascii"))
            self.wfile.write(charge + b"\r\n")
            self.wfile.flush()

        def terminer():
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()

        # Le modele commence parfois sa reponse par [FIN] ou [PAUSE] : ces
        # marques ne doivent jamais s afficher (trouve par la revue du 27/10).
        emission = _Emission()

        def emettre(morceau):
            texte = emission.morceau(morceau)
            if texte:
                ecrire({"t": texte})

        try:
            redige = redaction.rediger_flux(question, prep["extraits_prompt"], aujourdhui, emettre, provenance,
                                           deuil, historique, fil.resume(), fin, rappel=rappel)
        except Exception as erreur:
            _signaler("flux", erreur)
            ecrire({"erreur": "erreur interne"})
            # Sans terminer(), la connexion restait ouverte et le navigateur
            # attendait la fin d'un flux qui n'en avait plus (revue du 27/10).
            terminer()
            return
        if redige["ok"] and not (redige.get("texte") or "").strip():
            # Filet de sécurité, quelle que soit la cause : un texte vide à
            # l'arrivée n'est jamais une réponse (vu le 29/10 : écran vide).
            redige = {"ok": False, "erreur": "réponse vide du modèle"}
        if redige["ok"]:
            texte = redige["texte"]
            marque_fin = "[FIN]" in texte or "[fin]" in texte
            marque_pause = "[PAUSE]" in texte or "[pause]" in texte
            for marque in ("[FIN]", "[fin]", "[PAUSE]", "[pause]"):
                texte = texte.replace(marque, "")
            texte, retenus = _prendre_retenus(texte)
            if retenus and _noter_retenus(retenus):
                resultat["retenus"] = len(retenus)
            texte = texte.strip()
            resultat.update({"mode": "redige", "reponse": texte, "modele": redige.get("modele")})
            fil.ajouter("miroir", texte)
            if _doit_fermer(fin, marque_fin, question):
                _consolider_souvenirs(seuil=1)
                debut_conversation = _debut_du_fil()
                atelier.noter_conversation()
                fil.nouveau()
                _ranger_la_nuit("il part", debut_conversation)
                # Le chemin en flux est celui de la page : il doit ranger les
                # motifs comme l'autre, sinon ils ne s'écrivent jamais (03/12).
                threading.Thread(target=_apprendre_les_motifs, daemon=True).start()
                resultat["fin"] = True
            elif marque_pause:
                fil.pauser()
                resultat["pause"] = True
            elif fil.nombre() - fil.souvenirs_jusqu_a() >= 10:
                threading.Thread(target=_consolider_souvenirs, kwargs={"seuil": 10}, daemon=True).start()
        else:
            resultat.update(_echec_redaction(trouve["connu"], redige.get("erreur") or "panne"))
        if provenance:
            ordonnes = sorted(extraits, key=lambda e: 1 if e.get("date") else 0, reverse=True)
            resultat["passages"] = [{"date": e.get("date", ""), "titre": e.get("titre", ""),
                                     "texte": e["texte"][:600],
                                     "fiabilite": (e.get("note") or {}).get("fiabilite", ""),
                                     "delicatesse": (e.get("note") or {}).get("delicatesse", 0)}
                                    for e in ordonnes[:3]]
        else:
            resultat["passages"] = []
        resultat["duree_ms"] = int((time.time() - debut) * 1000)
        try:
            suivi.noter({"evenement": "fin", "duree_ms": resultat["duree_ms"],
                         "reponse": len(resultat.get("reponse") or ""),
                         "mode": resultat.get("mode")})
        except OSError:
            pass
        ecrire({"fin_flux": True, "reponse": resultat.get("reponse"),
                "mode": resultat.get("mode"), "fin": resultat.get("fin", False),
                "pause": resultat.get("pause", False), "passages": resultat.get("passages", []),
                "duree_ms": resultat.get("duree_ms")})
        terminer()

    def _demander(self, question, rediger):
        prep = self._preparer(question)
        question = prep["question"]
        trouve = prep["trouve"]
        extraits = prep["extraits"]
        provenance = prep["provenance"]
        deuil = prep["deuil"]
        fin = prep["fin"]
        historique = prep["historique"]
        est_question = prep["est_question"]
        debut = prep["debut"]
        rappel = prep.get("rappel", False)
        resultat = prep["resultat"]
        if rediger:
            aujourdhui = datetime.date.today().isoformat()
            redige = redaction.rediger(question, prep["extraits_prompt"], aujourdhui, provenance, deuil,
                                       historique, fil.resume(), fin, rappel=rappel)
            if redige["ok"] and not (redige.get("texte") or "").strip():
                # Un texte vide n'est pas une réponse : il devient une panne
                # nommée, jamais une bulle muette dans le fil.
                redige = {"ok": False, "erreur": "réponse vide du modèle"}
            if redige["ok"]:
                texte = redige["texte"]
                marque_fin = "[FIN]" in texte or "[fin]" in texte
                marque_pause = "[PAUSE]" in texte or "[pause]" in texte
                for marque in ("[FIN]", "[fin]", "[PAUSE]", "[pause]"):
                    texte = texte.replace(marque, "")
                texte, retenus = _prendre_retenus(texte)
                if retenus and _noter_retenus(retenus):
                    resultat["retenus"] = len(retenus)
                texte = texte.strip()
                resultat.update({"mode": "redige", "reponse": texte,
                                 "modele": redige.get("modele")})
                fil.ajouter("miroir", texte)
                if _doit_fermer(fin, marque_fin, question):
                    # Il part : on range tout ce qui reste, puis on archive le fil.
                    _consolider_souvenirs(seuil=1)
                    debut_conversation = _debut_du_fil()
                    atelier.noter_conversation()
                    fil.nouveau()
                    _ranger_la_nuit("il part", debut_conversation)
                    threading.Thread(target=_apprendre_les_motifs, daemon=True).start()
                    resultat["fin"] = True
                elif marque_pause:
                    fil.pauser()
                    resultat["pause"] = True
                elif fil.nombre() - fil.souvenirs_jusqu_a() >= 10:
                    threading.Thread(target=_consolider_souvenirs, kwargs={"seuil": 10},
                                     daemon=True).start()
            else:
                resultat.update(_echec_redaction(trouve["connu"], redige["erreur"]))
        else:
            if trouve["connu"]:
                resultat.update({"mode": "extraits", "reponse": None})
            else:
                resultat.update({"mode": "rien", "reponse":
                                 "Je ne crois pas que tu m'aies parlé de ça. Si je me trompe, dis-le-moi."})
        if provenance:
            # Les sources datées d'abord : « c'était le 12 octobre » vaut mieux
            # qu'une fiche sans date quand il demande d'où vient une chose.
            ordonnes = sorted(extraits, key=lambda e: 1 if e.get("date") else 0, reverse=True)
            resultat["passages"] = [
                {"date": extrait.get("date", ""), "titre": extrait.get("titre", ""),
                 "texte": extrait["texte"][:600],
                 "fiabilite": (extrait.get("note") or {}).get("fiabilite", ""),
                 "delicatesse": (extrait.get("note") or {}).get("delicatesse", 0)}
                for extrait in ordonnes[:3]]
        else:
            resultat["passages"] = []
        resultat["duree_ms"] = int((time.time() - debut) * 1000)
        try:
            suivi.noter({"evenement": "fin", "duree_ms": resultat["duree_ms"],
                         "reponse": len(resultat.get("reponse") or ""),
                         "mode": resultat.get("mode")})
        except OSError:
            pass
        return self._json(200, resultat)


    # -- les profils ---------------------------------------------------
    def _profil_etat(self):
        """Ce que la page d'administration doit savoir du profil ouvert."""
        slug = profils.courant()
        ouvert = profils.lire(slug)
        ouvert["slug"] = slug
        superadmin = bool(ouvert.get("superadmin"))
        return self._json(200, {
            "profil": ouvert,
            "superadmin": superadmin,
            # La liste des autres profils ne sort que pour un superadmin : un profil
            # ordinaire n'a aucune raison d'apprendre qui existe sur le poste.
            "profils": profils.lister() if superadmin else [],
            "banque": banque.lister(),
        })

    def _banque_etat(self):
        return self._json(200, {"prompts": banque.lister()})

    def _connexion(self):
        """Ouvre un profil : le serveur repart avec ses chemins, la page se recharge."""
        demande = self._corps_court() or {}
        slug = demande.get("slug") or ""
        ok, message = profils.connexion(slug, demande.get("mot_de_passe") or "")
        if not ok:
            sys.stderr.write("CONNEXION refusee : %s\n" % (slug or "?"))
            return self._json(401, {"erreur": message})
        env = dict(os.environ)
        env["MNEMOPTRA_PROFIL"] = slug
        env.pop("MNEMOPTRA_PROFIL_APPLIQUE", None)
        sys.stderr.write("CONNEXION : %s\n" % slug)
        _relancer(env, delai=0.4)
        return self._json(200, {"ok": True, "relance": True})

    def _profil_quitter(self):
        """Ferme la session : le processus repart sans profil, donc sur la connexion."""
        env = _env_sans_profil()
        env["MNEMOPTRA_PROFIL_APPLIQUE"] = "1"
        sys.stderr.write("PROFIL ferme\n")
        _relancer(env, delai=0.4)
        return self._json(200, {"ok": True, "relance": True})

    def _profil_ouvrir(self):
        """Un superadmin entre dans un profil sans son mot de passe : c'est sa raison d'être."""
        ici = profils.lire(profils.courant())
        demande = self._corps_court() or {}
        slug = demande.get("slug") or ""
        if not ici.get("superadmin"):
            return self._json(403, {"erreur": "seul un superadmin ouvre les autres profils"})
        if not profils.existe(slug):
            return self._json(404, {"erreur": "profil inconnu"})
        env = dict(os.environ)
        env["MNEMOPTRA_PROFIL"] = slug
        env.pop("MNEMOPTRA_PROFIL_APPLIQUE", None)
        sys.stderr.write("PROFIL ouvert par le superadmin : %s\n" % slug)
        _relancer(env, delai=0.4)
        return self._json(200, {"ok": True, "relance": True})

    def _profil_modifier(self):
        """Change le prénom, le genre, la voix, le prompt d'un profil."""
        ici = profils.lire(profils.courant())
        demande = self._corps_court() or {}
        slug = demande.get("slug") or profils.courant()
        if slug != profils.courant() and not ici.get("superadmin"):
            return self._json(403, {"erreur": "seul un superadmin modifie les autres profils"})
        champs = {cle: demande[cle] for cle in ("nom", "genre", "moteur", "prompt")
                  if cle in demande}
        if "superadmin" in demande:
            if not ici.get("superadmin"):
                return self._json(403, {"erreur": "seul un superadmin nomme les superadmins"})
            champs["superadmin"] = bool(demande["superadmin"])
        if not champs:
            return self._json(400, {"erreur": "rien à changer"})
        if champs.get("prompt") not in (None, profils.SOCLE) and not banque.existe(champs["prompt"]):
            return self._json(400, {"erreur": "ce prompt n'est pas dans la banque"})
        ok, message = profils.modifier(slug, **champs)
        if not ok:
            return self._json(400, {"erreur": message})
        # Le prénom, le genre, la voix et le prompt vivent dans l'environnement du
        # processus : on se relance pour qu'ils prennent effet tout de suite.
        nouveau = profils.slugifier(champs.get("nom") or "") or slug
        nouveau = nouveau if profils.existe(nouveau) else slug
        env = dict(os.environ)
        env["MNEMOPTRA_PROFIL"] = nouveau
        env.pop("MNEMOPTRA_PROFIL_APPLIQUE", None)
        sys.stderr.write("PROFIL enregistre : %s\n" % nouveau)
        _relancer(env, delai=0.5)
        return self._json(200, {"ok": True, "message": message, "relance": True})

    def _profil_creer(self):
        """Un nouveau profil : son prénom, son prompt, sa voix, sa mémoire."""
        ici = profils.lire(profils.courant())
        if not ici.get("superadmin"):
            return self._json(403, {"erreur": "seul un superadmin crée des profils"})
        demande = self._corps_court() or {}
        prompt = demande.get("prompt") or profils.SOCLE
        if prompt != profils.SOCLE and not banque.existe(prompt):
            return self._json(400, {"erreur": "ce prompt n'est pas dans la banque"})
        ok, message, slug = profils.creer(
            (demande.get("nom") or "").strip(),
            genre=demande.get("genre") or "n",
            superadmin=bool(demande.get("superadmin")),
            mot_de_passe=demande.get("mot_de_passe") or "",
            prompt=prompt,
            moteur=demande.get("moteur") or profils.MOTEUR_DEFAUT)
        if not ok:
            return self._json(400, {"erreur": message})
        sys.stderr.write("PROFIL cree : %s\n" % slug)
        return self._json(200, {"ok": True, "slug": slug, "message": message})

    def _profil_supprimer(self):
        """Retire un profil du registre ; sa mémoire reste sur le disque."""
        ici = profils.lire(profils.courant())
        if not ici.get("superadmin"):
            return self._json(403, {"erreur": "seul un superadmin supprime un profil"})
        demande = self._corps_court() or {}
        if demande.get("oui") is not True:
            return self._json(400, {"erreur": "il faut confirmer"})
        slug = demande.get("slug") or ""
        ok, message, memoire = profils.supprimer(slug)
        if not ok:
            return self._json(400, {"erreur": message})
        sys.stderr.write("PROFIL supprime : %s\n" % slug)
        if slug == profils.courant():
            env = dict(os.environ)
            env["MNEMOPTRA_PROFIL"] = ""
            env["MNEMOPTRA_PROFIL_APPLIQUE"] = "1"
            _relancer(env, delai=0.5)
            return self._json(200, {"ok": True, "message": message, "memoire": memoire,
                                    "relance": True})
        return self._json(200, {"ok": True, "message": message, "memoire": memoire})

    def _profil_mot_de_passe(self):
        """Pose ou retire le verrou d'un profil. Le mot de passe n'est jamais renvoyé."""
        ici = profils.lire(profils.courant())
        demande = self._corps_court() or {}
        slug = demande.get("slug") or profils.courant()
        if slug != profils.courant() and not ici.get("superadmin"):
            return self._json(403, {"erreur": "seul un superadmin change les autres verrous"})
        mot_de_passe = demande.get("mot_de_passe") or ""
        if mot_de_passe:
            ok, message = profils.definir_mot_de_passe(slug, mot_de_passe)
        else:
            ok, message = profils.oter_mot_de_passe(slug)
        sys.stderr.write("PROFIL verrou : %s (%s)\n" % (slug, "pose" if mot_de_passe else "retire"))
        return self._json(200 if ok else 400, {"ok": ok, "message": message})

    def _banque_ecrire(self):
        """La banque de prompts : créer, écrire, copier, supprimer."""
        ici = profils.lire(profils.courant())
        if not ici.get("superadmin"):
            return self._json(403, {"erreur": "la banque est tenue par le superadmin"})
        demande = self._corps_court(limite=120 * 1024) or {}
        action = demande.get("action") or ""
        if action == "depuis-socle":
            nom = (demande.get("nom") or "").strip()
            slug = banque.slugifier(nom)
            if not slug:
                return self._json(400, {"erreur": "il faut un nom"})
            if banque.existe(slug):
                return self._json(400, {"erreur": "ce nom est déjà pris"})
            ok, message = banque.ecrire(slug, redaction.CONSIGNES)
        elif action == "copier":
            ok, message, slug = banque.copier(demande.get("depuis") or "",
                                             demande.get("nom") or "")
        elif action in ("ecrire", "creer"):
            slug = demande.get("slug") or banque.slugifier(demande.get("nom") or "")
            ok, message = banque.ecrire(slug, demande.get("texte") or "")
        elif action == "supprimer":
            slug = demande.get("slug") or ""
            ok, message = banque.supprimer(slug)
        else:
            return self._json(400, {"erreur": "action inconnue"})
        if not ok:
            return self._json(400, {"erreur": message})
        sys.stderr.write("BANQUE %s : %s\n" % (action, slug))
        return self._json(200, {"ok": True, "message": message, "slug": slug,
                                "prompts": banque.lister()})

def _signaler(ou, erreur):
    """Une panne se dit au journal et laisse une trace datée."""
    nom = type(erreur).__name__
    sys.stderr.write("%s %s: %s\n" % (ou, "?", nom))
    try:
        suivi.noter({"evenement": "erreur", "ou": ou, "type": nom,
                     "message": str(erreur)[:300]})
    except OSError:
        pass


def _marquer_proches(extraits):
    """Ces extraits ne repondent pas exactement : le prompt doit le dire."""
    for extrait in extraits:
        extrait["proche"] = True
    return extraits


def _echec_redaction(connu, erreur):
    """Ce qu'on montre quand la rédaction n'a pas pu se faire.

    Le 29/10/2026, l'utilisateur choisit Xiaomi sans avoir la clé : l'écran répondait
    « réponse vide », et sur une question sans extrait « je ne crois pas que tu
    m'aies parlé de ça » — un mensonge sur sa mémoire. Un échec se nomme.
    """
    if os.environ.get("MNEMOPTRA_SANS_RESEAU") == "1":
        # Banc : la rédaction est coupée exprès. Les scénarios gardent le décor
        # d'avant (extraits sans phrase, ou l'aveu d'ignorance).
        if connu:
            return {"mode": "extraits", "reponse": None,
                    "avertissement": "Réponse non rédigée : " + erreur}
        return {"mode": "rien",
                "reponse": "Je ne crois pas que tu m'aies parlé de ça. Si je me trompe, dis-le-moi."}
    return {"mode": "panne", "panne": erreur,
            "reponse": ("Je n'ai pas pu écrire : %s. Le modèle choisi ne répond pas ; "
                        "choisis-en un autre avec le bouton « modèle »." % erreur)}


MARQUES_INTERNES = ("[FIN]", "[fin]", "[PAUSE]", "[pause]")


def _doit_fermer(fin, marque_fin, question):
    """Une conversation ne se ferme jamais sur un signal de detresse.

    Le texte du miroir demande de rester avec lui ; le code le tient, meme si le
    modele a quand meme pose [FIN] ou si le message ressemble a un « bonne nuit ».
    Fermer ici consoliderait les souvenirs et ouvrirait un fil neuf : sur un
    « je veux mourir », ce serait le laisser tomber au pire moment.
    """
    if not (fin or marque_fin):
        return False
    return not detresse.crise(question)


def _sans_marques(texte):
    """Enleve les marques internes, ou qu elles soient."""
    texte = str(texte or "")
    for marque in MARQUES_INTERNES:
        texte = texte.replace(marque, "")
    return texte.lstrip()


class _Emission:
    """Ce qui part vers la page : les marques de tete retirees, jamais coupees.

    Une marque partie au fil ne peut plus etre retiree ; une ligne [RETENIR] envoyee
    en morceaux se lirait a voix haute. D'ou l'attente tant que le debut du texte
    peut encore en etre une (regle trouvee le 27/10, etendue le 03/11).
    """

    def __init__(self):
        self.tampon = ""
        self.ouvert = False

    def morceau(self, morceau):
        if self.ouvert:
            return morceau
        self.tampon += morceau
        texte = self.tampon.lstrip()
        if not texte:
            return ""
        haut = texte.upper()
        if "[RETENIR]".startswith(haut) or haut.startswith("[RETENIR]"):
            # « [RET » peut encore devenir une ligne de fait : on ne dit rien tant
            # qu'elle n'est pas finie (sinon les morceaux se lisent à voix haute).
            if "\n" not in self.tampon:
                return ""
        if any(marque.startswith(texte) for marque in MARQUES_INTERNES):
            return ""
        self.ouvert = True
        sortie, _ = _prendre_retenus(_sans_marques(self.tampon))
        return sortie


LIGNE_RETENIR = re.compile(r"^\s*\[retenir\]\s*(.*)$", re.IGNORECASE)


def _prendre_retenus(texte):
    """Retire les lignes [RETENIR] et rend les faits qu'elles portent.

    Le modele ecrit ces lignes quand l'utilisateur demande qu'on retienne quelque chose, ou
    quand ce qu'il dit porte une date. Elles ne doivent jamais se lire ni se dire :
    on les enleve ici, et le fait part dans le catalogue des choses datees.
    Rend (texte sans les lignes, liste des faits).
    """
    faits, gardees = [], []
    for ligne in str(texte or "").splitlines():
        trouve = LIGNE_RETENIR.match(ligne)
        if trouve:
            fait = trouve.group(1).strip()
            if fait:
                faits.append(fait)
            continue
        gardees.append(ligne)
    # Pas de strip ici : au fil de l'eau, un morceau qui finit par une espace la
    # garde, sinon « Bonne nuit » et « l'utilisateur » se collent (scénario S23).
    return "\n".join(gardees), faits


def _noter_retenus(faits):
    """Range les faits retenus dans le catalogue. Rend le nombre de lignes ecrites."""
    ecrits = 0
    for fait in faits or []:
        champs = [champ.strip() for champ in fait.split("|")]
        if len(champs) < 2:
            continue
        date, reste = champs[0], champs[1:]
        while len(reste) < 3:
            reste.append("")
        heure, sujet, texte = reste[0], reste[1], " | ".join(reste[2:])
        if catalogue.ajouter(date, texte, heure, sujet) is not None:
            ecrits += 1
    return ecrits


def _chemin_visite():
    return os.path.join(notation.DONNEES, "derniere-visite.txt")


def _photo_a_verifier():
    """La photo du dernier passage de relecture (les faits délicats proposés)."""
    try:
        with open(os.path.join(fil.RACINE, "relire", "a-verifier.json"), encoding="utf-8") as flux:
            return json.load(flux)
    except (OSError, ValueError):
        return []


def _sans_accent(texte):
    texte = unicodedata.normalize("NFD", str(texte or ""))
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


def _jour_demande(question):
    texte = _sans_accent(question).lower()
    for mot, ecart in JOURS_RELATIFS:
        if mot in texte:
            return (datetime.date.today() - datetime.timedelta(days=ecart)).isoformat()
    return None


def _debut_du_fil():
    """La date du premier tour de la conversation : le jour sous lequel on la range."""
    tours = fil.tours() or []
    return (tours[0].get("quand") if tours else None)


def _apprendre_les_motifs():
    """La passe des motifs, en fond : ce qui revient, et depuis quand.

    Appelée quand une conversation se ferme — c'est le moment où son résumé vient
    d'être écrit. Elle ne bloque jamais la réponse : si le modèle ne répond pas, on
    ne perd rien, la prochaine fermeture reprendra les résumés non vus.
    """
    try:
        motifs.extraire()
    except Exception as erreur:
        sys.stderr.write("les motifs n'ont pas pu s'écrire : %s\n" % erreur)
    try:
        liens.chercher()  # une seule passe par jour, elle se garde elle-même
    except Exception as erreur:
        sys.stderr.write("les liens n'ont pas pu s'écrire : %s\n" % erreur)


def _ranger_la_nuit(motif="démarrage", jour=None):
    """Ranger la journée : ce qui monte, ce qui s'éloigne, ce qui est prêt à devenir un fait.

    Appelée à chaque fin de conversation — silence, départ, conversation neuve, page fermée —
    et une fois au démarrage comme filet. Le fichier du jour est réécrit, jamais dupliqué.
    """
    try:
        chemin = nuit.ecrire(jour=jour)
    except OSError as erreur:
        sys.stderr.write("la nuit n'a pas pu s'écrire : %s\n" % erreur)
        return None
    if chemin:
        sys.stderr.write("nuit écrite (%s) : %s\n" % (motif, chemin))
    return chemin


def main():
    # Le profil de départ existe dès le premier démarrage : la page de connexion a
    # toujours au moins quelqu'un à proposer, et il reprend la mémoire déjà là.
    profils.amorcer()
    # Les rôles de compagnons arrivent dans la banque au premier démarrage. Sans profil,
    # on ne touche à rien : une instance qui vit dans sa propre mémoire (Miroir) n'a pas
    # demandé de banque de prompts.
    if profils.lister():
        posees = compagnons.installer()
        if posees:
            sys.stderr.write("[rôles] %d rôle(s) posé(s) dans la banque\n" % len(posees))
    if _appliquer_profil():
        return
    analyseur = argparse.ArgumentParser(description="Mnemoptra — serveur local")
    analyseur.add_argument("--port", type=int,
                           default=int(os.environ.get("MNEMOPTRA_PORT", "8812")))
    analyseur.add_argument("--hote", default="127.0.0.1")
    arguments = analyseur.parse_args()
    global SERVEUR
    serveur = ThreadingHTTPServer((arguments.hote, arguments.port), Mnemoptra)
    serveur.daemon_threads = True
    SERVEUR = serveur
    # Fermer le terminal (SIGTERM) ou faire Ctrl-C range la séance avant de mourir,
    # exactement comme le bouton du lanceur : un `sys.exit(0)` perdait le résumé, les
    # règles et les souvenirs de la conversation ouverte (constaté le 07/11/2026, la
    # fermeture par le terminal était la seule porte qui ne rangeait pas).
    signal.signal(signal.SIGTERM, lambda *_: _demander_arret())
    signal.signal(signal.SIGINT, lambda *_: _demander_arret())
    threading.Thread(target=_veiller, daemon=True).start()
    # Une copie sur l'autre disque à chaque démarrage : elle ne coûte rien.
    threading.Thread(target=_sauvegarder, args=("démarrage",), daemon=True).start()
    # La voix se charge pendant qu'il ouvre la page : le premier clic ne l'attend pas.
    # Zonos n'est plus lance au demarrage de la session (22/11/2026) : Mnemoptra le demarre
    # en s'ouvrant, et le rend des qu'il ne parle plus (voir app/zonos.py).
    if parler.MOTEUR == "zonos":
        threading.Thread(target=zonos.demarrer, daemon=True).start()
        threading.Thread(target=zonos.surveiller, daemon=True).start()
    threading.Thread(target=parler.prechauffer, daemon=True).start()
    # La carte des sens se charge tout de suite, puis se met à jour en fond.
    threading.Thread(target=semantique.demarrer, daemon=True).start()
    # La nuit du miroir (note §10) : la passe de rattrapage, pour ce qui n'aurait pas été
    # rangé à la fermeture. Elle n'écrit rien quand rien n'a bougé.
    threading.Thread(target=_ranger_la_nuit, daemon=True).start()
    print("Mnemoptra %s — http://%s:%d/" % (VERSION, arguments.hote, arguments.port), flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        serveur.server_close()
        # Mnemoptra ferme : la voix n'a plus de raison de tenir la carte.
        if parler.MOTEUR == "zonos":
            zonos.arreter()
        _sauvegarder("arrêt")


if __name__ == "__main__":
    main()
