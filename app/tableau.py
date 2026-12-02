"""Le tableau de bord — ce que la mémoire contient, et ce qui attend une décision.

Un seul endroit qui répond à « où j'en suis » : combien de faits, combien de
fiches, combien de conversations closes, et surtout **ce qui demande un geste**
(une contradiction, un fait délicat, un fait entré depuis la dernière visite).

Aucune décision n'est prise ici : les nombres sont comptés, pas jugés.
"""
import datetime
import os
import re

import faits as memoire_vivante

# Les tiroirs de la mémoire, avec leur nom lisible. L'ordre est celui de la
# lecture : ce qu'il a écrit, ce qu'il a vécu, ce qu'on a relu de l'extérieur.
TIROIRS = (
    ("memoire", "fiche", "fiches"),
    ("memoire-episodique", "souvenir", "souvenirs"),
    ("memoire-conversations", "conversation close", "conversations closes"),
    ("memoire-etendue", "conversation importée", "conversations importées"),
    ("memoire-vivante", "fait", "faits"),
)


def accord(nombre, singulier, pluriel):
    """« 1 fait », « 4 faits » : un nombre seul ne dit pas la même chose que lui."""
    return "%d %s" % (nombre, singulier if nombre in (0, 1) else pluriel)


def _jour(date_factuelle):
    """« 28/10/2026 » -> une date, ou None."""
    try:
        quantieme, mois, annee = str(date_factuelle).split("/")
        return datetime.date(int(annee), int(mois), int(quantieme))
    except (ValueError, AttributeError):
        return None


def chiffres(tous, fichiers, notes, controle=None, depuis=None):
    """Les nombres du bandeau.

    tous : les faits lus (barrés compris) ; fichiers : {tiroir: nombre} ;
    notes : le nombre de notes ; controle : le rendu de contradictions.analyser ;
    depuis : la date (datetime.date) de la dernière visite, pour compter les faits
    entrés depuis.
    """
    vivants = [fait for fait in tous if not fait.get("annule")]
    recents = 0
    if depuis:
        for fait in vivants:
            jour = _jour(fait.get("date"))
            if jour and jour >= depuis:
                recents += 1
    controle = controle or {}
    ecarts = [e for e in controle.get("ecarts") or [] if e.get("type") == "contradiction"]
    ages_faux = controle.get("ages_incoherents") or []
    delicats = controle.get("delicats") or 0
    return {
        "faits": {"vivants": len(vivants), "barres": len(tous) - len(vivants),
                  "depuis_la_derniere_visite": recents},
        "fichiers": dict(fichiers),
        "notes": notes,
        "a_relire": {
            "contradictions": len(ecarts),
            "ages_faux": len(ages_faux),
            "delicats": delicats,
            "nouveaux": recents,
            "total": len(ecarts) + len(ages_faux) + delicats + recents,
        },
    }


def compter_fichiers(racine=None):
    """Le nombre de fichiers Markdown par tiroir, sans lire leur contenu."""
    racine = racine or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    compte = {}
    for tiroir, _, _ in TIROIRS:
        dossier = os.path.join(racine, tiroir)
        try:
            compte[tiroir] = sum(1 for nom in os.listdir(dossier) if nom.endswith(".md"))
        except OSError:
            compte[tiroir] = 0
    return compte


def libelle(tiroir):
    return {dossier: pluriel for dossier, _, pluriel in TIROIRS}.get(tiroir, tiroir)


def lisible(resultat):
    """Le même contenu, en une phrase, pour un écran qui n'a pas de graphiques."""
    faits = resultat["faits"]
    morceaux = [accord(faits["vivants"], "fait", "faits")]
    if faits["barres"]:
        morceaux.append(accord(faits["barres"], "barré", "barrés"))
    for tiroir, singulier, pluriel in TIROIRS:
        if tiroir in ("memoire", "memoire-vivante"):
            continue
        nombre = resultat["fichiers"].get(tiroir)
        if nombre:
            morceaux.append(accord(nombre, singulier, pluriel))
    return " · ".join(morceaux)


def depuis_le_fichier(chemin):
    """La dernière visite, gardée hors du dépôt (comme les compteurs de rappels)."""
    try:
        with open(chemin, encoding="utf-8") as flux:
            texte = flux.read().strip()
        return datetime.date.fromisoformat(texte[:10])
    except (OSError, ValueError):
        return None


def noter_visite(chemin, jour=None):
    jour = jour or datetime.date.today()
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8") as flux:
        flux.write(jour.isoformat() + "\n")
    return jour
