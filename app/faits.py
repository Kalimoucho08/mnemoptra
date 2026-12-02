"""La mémoire vivante — ce qu'le miroir ajoute de lui-même, daté, sans rien effacer.

Une fiche est une synthèse relue ; ce fichier-ci, c'est ce qui se dépose : une
ligne par fait retenu, avec sa date et son origine. On n'y supprime jamais : une
ligne fausse est barrée, avec la date de la correction. Le fichier est lisible
dans l'application, c'est lui qui remplace une demande de permission.
"""
import difflib
import functools
from collections import Counter
import os
import re
import threading
import unicodedata
from datetime import date

import nettoyage

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICHIER = (os.environ.get("MNEMOPTRA_FAITS")
           or os.path.join(RACINE, "memoire-vivante", "faits.md"))
DEBUT = "# Ce qu'il a noté de lui-même\n\nChaque ligne est datée et vient d'un moment de conversation.\nUne ligne fausse est barrée, jamais effacée.\n"
SEUIL_DOUBLON = 0.8

# Ce fichier est réécrit entier à chaque barre ou rétablissement (462 Ko). Deux
# écritures concurrentes — une route et la consolidation de fond — se perdaient
# l'une l'autre, et une coupure en cours laissait le fichier tronqué (revue du
# 02/12/2026). Un verrou, et le motif .part + os.replace des autres mémoires.
VERROU = threading.RLock()


def _sous_verrou(fonction):
    """Une seule modification de faits.md à la fois : lire, valider et écrire ensemble."""
    @functools.wraps(fonction)
    def enveloppe(*arguments, **nommes):
        with VERROU:
            return fonction(*arguments, **nommes)
    return enveloppe


def _reecrire(lignes):
    """Écrit le fichier entier d'un coup, en gardant ses droits."""
    try:
        mode = os.stat(FICHIER).st_mode & 0o777
    except OSError:
        mode = 0o600
    temporaire = FICHIER + ".part"
    with open(temporaire, "w", encoding="utf-8") as flux:
        flux.write("\n".join(lignes))
        flux.flush()
        os.fsync(flux.fileno())
    os.chmod(temporaire, mode)
    os.replace(temporaire, FICHIER)


def vider():
    """Efface tous les faits d'un coup : le fichier ne garde que son en-tête.

    Miroir ne supprime jamais, il barre. Mnemoptra, lui, est un outil d'essai :
    son propriétaire veut pouvoir repartir de zéro (demandé le 02/12/2026).
    """
    with VERROU:
        _reecrire([DEBUT])
        return 0


def _normaliser(texte):
    texte = unicodedata.normalize("NFD", str(texte))
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", texte.lower()).strip()


# Ce qu'un modèle ajoute de lui-même quand il ne sait pas : une hypothèse, pas un
# fait. Les mêmes mots servent au fil et à la relecture de l'historique.
# « possiblement » manquait, et c'est ainsi qu'un fait faux est entré le 27/10 :
# « l'utilisateur est lié à la date du 21 septembre 1976, possiblement sa date de
# naissance » — c'était la date de naissance de son frère (barré le 28/10).
MOTS_DOUTE = ("vraisemblablement", "probablement", "possiblement", "peut-être", "peut être",
              "sans doute", "sans certitude", "il se pourrait", "semble", "semblerait",
              "aurait", "serait", "on ne sait pas", "hypothèse", "suppose")


def citation_existe(citation, tours, longueur=120):
    """La citation doit exister mot pour mot dans ce qui a été dit.

    C'est le garde-fou qui empêche le modèle d'inventer : un fait sans phrase
    d'origine vérifiable n'entre pas dans la mémoire.
    """
    citation = " ".join(str(citation or "").split())
    if not citation:
        return False
    dit = _normaliser(" ".join(str((tour or {}).get("texte") or "") for tour in tours))
    return _normaliser(citation[:longueur]) in dit


def hesite(texte):
    """Vrai si le fait énonce une hypothèse au lieu d'un fait."""
    cible = _normaliser(texte)
    return any(mot in cible for mot in MOTS_DOUTE)


def _lignes():
    if not os.path.isfile(FICHIER):
        return []
    with open(FICHIER, encoding="utf-8") as flux:
        return flux.read().split("\n")


# Les corps de faits, lus et nettoyés une seule fois tant que le fichier ne bouge
# pas. Sans ce cache, chaque candidat relisait les 2 769 lignes et repassait un
# nettoyage : 0,19 s par fait, donc huit minutes pour une entrée de 3 000 faits
# (mesuré le 28/10/2026).
_CACHE = {"signature": None, "corps": ()}


def _corps():
    try:
        infos = os.stat(FICHIER)
    except OSError:
        _CACHE["signature"], _CACHE["corps"] = None, ()
        return ()
    signature = (infos.st_mtime_ns, infos.st_size)
    if signature == _CACHE["signature"]:
        return _CACHE["corps"]
    corps = []
    for numero, ligne in enumerate(_lignes()):
        if not ligne.startswith("- ") or "~~" in ligne:
            # Une ligne barree n'est plus dans la memoire : elle ne peut pas faire
            # refuser une correction presque identique (paye le 28/10 : la correction
            # de l utilisateur a ete refusee comme doublon de la phrase qu'elle corrigeait).
            continue
        texte = re.sub(r"^-[^·]*·", "", ligne)          # enlève la puce et la date
        texte = texte.split(" · *")[0]                   # enlève l origine
        texte = _normaliser(re.sub(r"\*\*|~~|\*", "", texte))
        if texte:
            corps.append((numero, texte, Counter(texte)))
    _CACHE["signature"], _CACHE["corps"] = signature, tuple(corps)
    return _CACHE["corps"]


def _plafond(compteur, longueur, corps, compteur_corps):
    """Ratio maximal que difflib peut atteindre (borne haute).

    difflib.quick_ratio compte les caractères communs sans chercher les blocs :
    il majore toujours le vrai ratio. S'il tombe sous le seuil, la comparaison
    caractère par caractère ne peut pas le dépasser — on l'évite sans changer
    le verdict.
    """
    if not longueur or not corps:
        return 0.0
    communs = sum(min(n, compteur_corps.get(caractere, 0))
                  for caractere, n in compteur.items())
    return 2.0 * communs / (longueur + len(corps))


def deja_la(texte, ignorer=()):
    """Vrai si cette phrase est deja dans la memoire.

    ignorer : les numeros de ligne a ne pas regarder — la correction d'un fait ne
    doit pas etre refusee a cause de la phrase qu'elle remplace.
    """
    cible = _normaliser(texte)
    if not cible:
        return False
    compteur = Counter(cible)
    for numero, corps, compteur_corps in _corps():
        if numero in ignorer:
            continue
        if _plafond(compteur, len(cible), corps, compteur_corps) <= SEUIL_DOUBLON:
            continue
        if difflib.SequenceMatcher(None, cible, corps).ratio() > SEUIL_DOUBLON:
            return True
    return False


@_sous_verrou
def ajouter(texte, origine="", importance=0.0):
    """Ajoute une ligne datée. Rend la ligne écrite, ou None si c'était déjà là."""
    texte = " ".join(str(texte or "").split())
    if len(texte) < 12:
        return None
    if deja_la(texte):
        return None
    os.makedirs(os.path.dirname(FICHIER), exist_ok=True)
    nouveau = not os.path.isfile(FICHIER)
    ligne = "- **%s** · %s%s" % (
        date.today().strftime("%d/%m/%Y"), texte,
        (" · *%s*" % origine.strip()) if origine else "")
    with open(FICHIER, "a", encoding="utf-8") as flux:
        if nouveau:
            flux.write(DEBUT + "\n")
        flux.write(ligne + "\n")
    return ligne


def delicats_restants(delicats):
    """Les faits à vérifier qui sont encore dans la mémoire, et non barrés.

    La liste « à vérifier » est la photo du dernier passage de relecture ; ce
    filtre la remet d'accord avec la mémoire : dès qu'une ligne est barrée, elle
    quitte la liste au lieu d'y rester comme si le clic n'avait rien fait.
    """
    etat = {fait["numero"]: fait["annule"] for fait in lire()}
    restants = []
    for delicat in delicats or []:
        if not isinstance(delicat, dict):
            continue
        try:
            numero = int(delicat.get("numero", -1))
        except (TypeError, ValueError):
            continue
        if etat.get(numero) is False:
            restants.append(delicat)
    return restants


def recents(nombre=20):
    """Les derniers faits vivants, avec leur numero — pour reperer un fait contredit."""
    vivants = [fait for fait in lire(avec_annules=False) if len(fait["texte"]) >= 12]
    return vivants[-nombre:]


def _corps_de(ligne):
    """Le texte d'un fait, qu'il soit vivant ou barre.

    Une ligne barree s'ecrit « - ~~**date** · texte · *origine*~~ · barre le ... » :
    sans ce depouillement, la page affichait les ~~ et la raison du barre (vu le 28/10).
    """
    corps = ligne[2:] if ligne.startswith("- ") else ligne
    # Deux formes existent : le barre enveloppe tout (« - ~~**date** · texte~~ »)
    # ou seulement le texte (« - **date** · ~~texte~~ »). On les depouille toutes.
    if corps.startswith("~~"):
        corps = corps[2:]
    corps = re.sub(r"^\*\*[^*]+\*\*\s*·\s*", "", corps)
    if corps.startswith("~~"):
        corps = corps[2:]
    corps = corps.split("~~")[0]
    corps = corps.split(" · *")[0]
    return corps.split(" · barré le")[0].strip()


def lire(avec_annules=True):
    faits = []
    for numero, ligne in enumerate(_lignes()):
        if not ligne.startswith("- "):
            continue
        if "~~" in ligne and not avec_annules:
            continue
        evenement = re.search(r"événement (\d{4}-\d{2}-\d{2})", ligne)
        faits.append({"numero": numero, "ligne": ligne,
                      "annule": "~~" in ligne,
                      # La date de l'ÉVÉNEMENT, quand la ligne la porte : un âge ou
                      # un lieu se juge à cette date-là, pas au jour de l'entrée.
                      "evenement": evenement.group(1) if evenement else "",
                      "date": (re.search(r"\*\*(\d{2}/\d{2}/\d{4})\*\*", ligne) or [None, ""])[1],
                      "texte": nettoyage.nettoyer(_corps_de(ligne))})
    return faits


@_sous_verrou
def corriger(numero, nouveau, texte_attendu=None):
    """Remplace un fait par sa version corrigée : l'ancien est barré, le neuf entre.

    On ne réécrit jamais la ligne : l'ancienne reste lisible, barrée et datée, et
    la correction est un fait de plus, avec sa propre date. C'est la règle de la
    maison — et elle permet de revenir sur une correction.
    """
    nouveau = " ".join(str(nouveau or "").split())
    if len(nouveau) < 12:
        return None
    if not annuler(numero, raison="corrigé le " + date.today().strftime("%d/%m/%Y"),
                   texte_attendu=texte_attendu):
        return None
    return ajouter(nouveau, origine="correction du " + date.today().strftime("%d/%m/%Y"))


@_sous_verrou
def supprimer(numero, texte_attendu=None):
    """Efface une ligne pour de bon — ce que le miroir ne fait jamais.

    Mnemoptra est un outil d'essai : un fait faux doit pouvoir disparaître au
    lieu d'être barré (demandé le 02/12/2026). Le numéro peut avoir glissé,
    donc on refuse plutôt que d'effacer un autre fait en silence.
    """
    with VERROU:
        lignes = _lignes()
        if numero < 0 or numero >= len(lignes) or not lignes[numero].startswith("- "):
            return False
        if texte_attendu:
            # On compare au texte que la page affiche — celui de lire(), barré
            # ou non — et non à la ligne brute, sinon un fait barré refuserait
            # de s'effacer (mesure du 02/12/2026).
            corps_lu = " ".join(nettoyage.nettoyer(_corps_de(lignes[numero])).split())
            if corps_lu != " ".join(str(texte_attendu).split()):
                return False
        _reecrire(lignes[:numero] + lignes[numero + 1:])
        return True


def retablir(numero, texte_attendu=None):
    """Défait un barre : la ligne redevient vivante, et le geste est daté.

    Le texte d'origine est vérifié quand il est fourni (le numéro de ligne peut
    avoir glissé). Rien n'est effacé : la ligne garde « rétabli le … ».
    """
    lignes = _lignes()
    if numero < 0 or numero >= len(lignes) or not lignes[numero].startswith("- "):
        return False
    ligne = lignes[numero]
    if "~~" not in ligne:
        return False
    if texte_attendu:
        # Le texte lu s'arrête à la première marque : ~~ de la ligne barrée, ou
        # « · origine ». Sans ça, la raison du barre passait dans le texte comparé.
        corps_lu = re.sub(r"^-\s+(?:~~)?\*\*[^*]+\*\*\s*·\s*", "", ligne)
        corps_lu = corps_lu.split("~~")[0].split(" · *")[0]
        if " ".join(corps_lu.split()) != " ".join(str(texte_attendu).split()):
            return False
    corps = ligne[2:]
    # Enlève les deux ~~ et le suffixe « barré le …, raison » ajouté par annuler().
    if corps.startswith("~~") and "~~" in corps[2:]:
        debut, _, reste = corps[2:].partition("~~")
        reste = reste.split(" · barré le")[0]
        corps = debut + reste
    else:
        return False
    lignes[numero] = "- " + corps.rstrip() + " · rétabli le %s" % date.today().strftime("%d/%m/%Y")
    _reecrire(lignes)
    return True


@_sous_verrou
def annuler(numero, raison="", texte_attendu=None):
    """Barre une ligne (jamais de suppression). Rend True si elle a été barrée."""
    lignes = _lignes()
    if numero < 0 or numero >= len(lignes) or not lignes[numero].startswith("- "):
        return False
    if "~~" in lignes[numero]:
        return False
    # Le numero de ligne peut avoir glisse (une ligne ajoutee, barree, corrigee) :
    # si le texte attendu ne correspond pas, on refuse plutot que de barrer
    # un autre fait en silence (trouve par la revue du 27/10).
    if texte_attendu:
        corps_lu = re.sub(r"^-\s+\*\*[^*]+\*\*\s*·\s*", "", lignes[numero]).split(" · *")[0]
        attendu = " ".join(str(texte_attendu).split())
        if " ".join(corps_lu.split()) != attendu:
            return False
    corps = lignes[numero][2:]
    lignes[numero] = "- ~~%s~~ · barré le %s%s" % (
        corps, date.today().strftime("%d/%m/%Y"),
        ((" · " + raison.strip()) if raison else ""))
    _reecrire(lignes)
    return True
