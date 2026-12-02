"""L'accès d'un souvenir — deuxième étape des poids vivants.

Le poids d'une famille dit ce que le souvenir VAUT. Il ne dit pas où il en est. Aujourd'hui,
le bonus de fraîcheur du moteur se calcule sur la DATE DE L'ÉVÉNEMENT : une anecdote d'hier
garde son avantage pour toujours, même jamais reprise, et un souvenir de 1985 ne peut pas la
rattraper — pourtant relancé trois fois cette semaine. Ce qu'on veut compter, c'est le temps
depuis le DERNIER USAGE.

Trois facteurs, bornés, lus dans ce qui existe déjà (le journal des souvenirs de l'étape 1,
et les compteurs de rappels d'avant) :

    R = (1 + 19*Δt/(81*S))**(-1/2)     l'accès : 0,9 quand Δt vaut S (courbe de FSRS)
    accès = 0,6 + 0,4*R                de 0,6 à 1 — un souvenir frais vaut 1, pas plus
    fréquence = 1 + 0,15*min(n,4)      n = reprises des 28 derniers jours
    fenêtre chaude = 1,25 les sept premiers jours après une reprise

Pourquoi 0,6 à 1 et non la bande 0,75 à 1,25 de la note : une bande qui monte au moment où
le souvenir est SERVI, c'est le miroir qui se félicite d'avoir parlé. À chaque tour, les
passages qu'il vient de servir repasseraient devant, et au bout de six mois le classement
suivrait sa propre prose — le défaut que la note nomme « servi n'est pas repris ». Ici, servir
ne peut JAMAIS dépasser 1 : tout ce qui vient d'être montré vaut exactement son poids, tout ce
qui vieillit descend, et seule une reprise (fenêtre chaude, fréquence) passe au-dessus de 1.

Deux règles que la note tient, et qui décident de la justesse du mécanisme :

- servi n'est pas repris. Être mis dans le contexte ne renforce pas la force S : seule une
  reprise (il reprend un mot rare du passage) la fait monter. Sinon le classement suivrait ce
  que le miroir aime resservir, pas ce qui compte pour lui.
- la force ne monte qu'une fois par jour : l'effet d'espacement se mesure en jours, pas en
  minutes. Relire le même passage trois fois dans un tour ne vaut pas trois rappels.

Un souvenir JAMAIS servi n'a aucun signal d'accès : son facteur vaut 1. On ne punit pas ce
qu'on n'a jamais eu l'occasion de montrer — c'est aussi ce qui rend l'étape sans danger le
premier jour, quand le journal est encore presque vide.

Ce module ne calcule que l'accès et la fenêtre chaude (l'horloge du tour). La charge et la
montée de force à la passe de nuit viendront avec la consolidation : ici, la force se déduit
de l'histoire à chaque lecture, donc rien n'est écrit et rien ne peut se désynchroniser.
"""
import datetime
import os
import threading

import journal
import notation

S0 = 7.0                 # jours : force d'un souvenir qu'on n'a jamais repris
S_MAX = 365.0
MARGE = 0.02             # Δt minimal en jours (~30 min) : évite l'infini pour un même instant
PLANCHER = 0.60          # accès d'un souvenir presque oublié
ETENDUE = 0.40           # l'accès va de PLANCHER (oublié) à 1 (frais)
TOLERANCE = 0.02         # un écart de moins de 2 % ne fait que départager des ex æquo
PLAFOND = 2.0            # le produit des trois facteurs ne peut pas écraser le classement
FENETRE = 7.0            # jours de fenêtre chaude
RETOUR = 1.25            # bonus de la fenêtre chaude, avant retour progressif
SEUIL_OUBLI = 0.2        # sous cet accès, il faut un indice fort (pas encore branché)
JOURS_FREQUENCE = 28
GAIN = 1.7               # coefficient d'espacement de FSRS

_FIABILITE = {"non relu": 0.6, "relu": 2.0, "corrige": 0.5}
_CACHE = {"cle": None, "facteurs": {}, "acces": {}}
VERROU = threading.Lock()


def actif():
    """MNEMOPTRA_ACCES=non rend le moteur exactement comme avant (bancs, comparaisons)."""
    return (os.environ.get("MNEMOPTRA_ACCES") or "oui").strip().lower() not in (
        "non", "0", "off", "false")


def acces(dt_jours, force):
    """L'accès selon FSRS : vaut 0,9 quand le temps écoulé égale la force."""
    dt = max(float(dt_jours), MARGE)
    return (1.0 + 19.0 * dt / (81.0 * max(force, MARGE))) ** -0.5


def _quand(valeur):
    if not valeur:
        return None
    if isinstance(valeur, datetime.datetime):
        return valeur
    texte = str(valeur).strip()
    for forme in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(texte[:19] if "T" in texte else texte[:10], forme)
        except ValueError:
            continue
    return None


def _mtime(chemin):
    try:
        return os.path.getmtime(chemin)
    except OSError:
        return 0.0


def _ajouter(table, chemin, quand):
    if not chemin:
        return
    table.setdefault(chemin, [])
    if quand not in table[chemin]:
        table[chemin].append(quand)


def historique(maintenant=None):
    """Quand chaque souvenir a été montré, et quand l'utilisateur l'a repris.

    Ce qui est arrivé APRÈS le moment demandé ne compte pas : l'état d'un souvenir à une date
    ne dépend que de ce qui s'est passé jusque-là. Sans ce filtre, demander « où en était-il il
    y a une semaine ? » renvoyait l'état d'aujourd'hui — et la nuit ne voyait aucun mouvement.

    Deux sources : le journal des tours (depuis l'étape 1) et les compteurs de rappels
    d'avant lui. Un compteur ne dit qu'une date, celle du dernier service : il suffit pour
    l'accès, jamais pour la force — un rappel servi ne prouve pas une reprise.
    """
    montres, repris = {}, {}
    for ligne in journal.lire():
        quand = _quand(ligne.get("quand"))
        if not quand:
            continue
        if maintenant is not None and quand > maintenant:
            continue
        if ligne.get("type") == "tour":
            for extrait in ligne.get("servis") or []:
                _ajouter(montres, extrait.get("chemin"), quand)
        elif ligne.get("type") == "reprise":
            for cible in ligne.get("cibles") or []:
                _ajouter(repris, cible.get("chemin"), quand)
                _ajouter(montres, cible.get("chemin"), quand)
    for chemin, usage in (notation.usage() or {}).items():
        quand = _quand((usage or {}).get("dernier_rappel"))
        if maintenant is not None and quand and quand > maintenant:
            continue
        if quand and (chemin not in montres or quand > montres[chemin][-1]):
            _ajouter(montres, chemin, quand)
    for liste in montres.values():
        liste.sort()
    for liste in repris.values():
        liste.sort()
    return montres, repris


def _force(reprises, montres, fiabilite):
    """La force, rejouée depuis le début de l'histoire connue.

    Elle ne monte que sur une reprise, et d'autant plus que le souvenir était près d'être
    oublié ; une seule hausse par jour.
    """
    force = S0 * _FIABILITE.get((fiabilite or "").strip(), 1.0)
    vus = set()
    for quand in reprises:
        precedent = quand
        for montre in montres:
            if montre <= quand:
                precedent = montre
            else:
                break
        dt = (quand - precedent).total_seconds() / 86400.0
        jour = quand.date()
        if jour in vus:
            continue
        vus.add(jour)
        force = min(S_MAX, force * (1.0 + GAIN * (1.0 - acces(dt, force))))
    return force


def _chaud(dt_jours):
    """1,25 dans les sept jours qui suivent, retour à 1 au bout de deux semaines."""
    if dt_jours <= FENETRE:
        return RETOUR
    if dt_jours >= 2 * FENETRE:
        return 1.0
    return 1.0 + (RETOUR - 1.0) * (2 * FENETRE - dt_jours) / FENETRE


def _calculer(maintenant):
    """L'accès du jour, pour chaque souvenir qui a un signal d'usage.

    L'horloge de l'oubli part de la dernière REPRISE ; un souvenir jamais repris compte depuis
    sa PREMIÈRE exposition. Servir à nouveau ne remet donc pas le compteur à zéro : sinon les
    passages que le miroir vient de servir se rajeuniraient eux-mêmes à chaque tour.
    """
    montres, repris = historique(maintenant)
    notes = notation.toutes() or {}
    facteurs, acces_valeurs = {}, {}
    for chemin, quand_liste in montres.items():
        reprises = repris.get(chemin) or []
        dernier = reprises[-1] if reprises else quand_liste[0]
        dt = (maintenant - dernier).total_seconds() / 86400.0
        fiabilite = (notes.get(chemin) or {}).get("fiabilite")
        force = _force(reprises, quand_liste, fiabilite)
        r = acces(max(dt, 0.0), force)
        n = sum(1 for quand in reprises if (maintenant - quand).days <= JOURS_FREQUENCE)
        chaud = _chaud(max(dt, 0.0)) if reprises else 1.0
        valeur = (PLANCHER + ETENDUE * r) * (1.0 + 0.15 * min(n, 4)) * chaud
        if abs(valeur - 1.0) < TOLERANCE:
            valeur = 1.0
        facteurs[chemin] = round(min(PLAFOND, max(PLANCHER, valeur)), 4)
        acces_valeurs[chemin] = round(r, 4)
    return facteurs, acces_valeurs


def _cle(maintenant):
    return (_mtime(journal.FICHIER), _mtime(notation.FICHIER_USAGE),
            _mtime(notation.FICHIER_NOTES), maintenant.date().isoformat())


def _rafraichir(maintenant=None):
    maintenant = maintenant or datetime.datetime.now()
    cle = _cle(maintenant)
    with VERROU:
        if _CACHE["cle"] != cle:
            _CACHE["facteurs"], _CACHE["acces"] = _calculer(maintenant)
            _CACHE["cle"] = cle
        return _CACHE


def facteur(chemin, maintenant=None):
    """Le multiplicateur d'accès absolu d'un souvenir (1 quand on n'a aucun signal)."""
    if not actif():
        return 1.0
    return _rafraichir(maintenant)["facteurs"].get(chemin, 1.0)


def facteurs(maintenant=None):
    return dict(_rafraichir(maintenant)["facteurs"]) if actif() else {}


def oublie(chemin, maintenant=None):
    """Vrai quand l'accès est passé sous le seuil : il faudra un indice fort."""
    if not actif():
        return False
    return _rafraichir(maintenant)["acces"].get(chemin, 1.0) < SEUIL_OUBLI


def etat(maintenant=None):
    """Ce que la page mémoire pourra dire : combien de souvenirs vivent, combien s'effacent."""
    maintenant = maintenant or datetime.datetime.now()
    if not actif():
        return {"actif": False, "raison": "MNEMOPTRA_ACCES=non", "documents": 0}
    cache = _rafraichir(maintenant)
    facteurs = cache["facteurs"]
    return {"actif": True,
            "journal": journal.FICHIER,
            "documents": len(facteurs),
            "moyenne": round(sum(facteurs.values()) / len(facteurs), 3) if facteurs else 1.0,
            "chauds": sum(1 for v in facteurs.values() if v > 1.0),
            "sous_le_seuil": sum(1 for v in cache["acces"].values() if v < SEUIL_OUBLI),
            "plafond": PLAFOND}


def vider_cache():
    with VERROU:
        _CACHE["cle"] = None
        _CACHE["facteurs"] = {}
        _CACHE["acces"] = {}
