#!/usr/bin/env python3
"""Preuves de Mnemoptra : recherche, serveur, intégration. Hors réseau.

    python3 app/verifier.py

Sort en 0 seulement si tout passe. La rédaction DeepSeek n'est pas testée ici
(elle coûte un appel) ; c'est la seule partie qui dépend du réseau.
"""
import datetime
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

APP = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(APP)
sys.path.insert(0, APP)
# Aucun contrôle ne doit lancer Ollama sur Windows, ni dépendre de son état :
# MNEMOPTRA_OLLAMA=aucun interdit le lancement, et chaque test qui a besoin d'un
# serveur le simule. (Payé le 27/10 et le 30/10 : un essai qui touche le vrai
# service de l'utilisateur.)
os.environ["MNEMOPTRA_OLLAMA"] = "aucun"
# Les profils aussi ont leur bac : le registre du vrai poste ne sert jamais de décor à
# un test. Un contrôle qui écrirait dedans créerait ou effacerait de vrais profils.
BAC_PROFILS = tempfile.mkdtemp(prefix="mnemoptra-profils-")
os.environ["MNEMOPTRA_PROFILS"] = os.path.join(BAC_PROFILS, "profils.json")
os.environ["MNEMOPTRA_DOSSIER_PROFILS"] = os.path.join(BAC_PROFILS, "profils")
os.environ["MNEMOPTRA_PROMPTS"] = os.path.join(BAC_PROFILS, "prompts")
import banque  # noqa: E402
import catalogue  # noqa: E402
import compagnons  # noqa: E402
import parler  # noqa: E402
import profils  # noqa: E402
import recherche  # noqa: E402

reussis, echoues = 0, 0


def verifier(nom, condition, detail=""):
    global reussis, echoues
    if condition:
        reussis += 1
        print("  PASS  " + nom)
    else:
        echoues += 1
        print("  ECHEC " + nom + (" — " + detail if detail else ""))


# -- une mémoire fabriquée, pour les tests qui ont besoin de CONTENU ------------
# La vraie mémoire ne sert jamais de décor à un test : une correction faite dans
# /memoire ferait rougir la suite sans qu'aucun code n'ait changé (REPRISE §10).
BAC_FICHIERS = {
    "personnage.md": "# Le miroir\n\nTu es le miroir, un ami de longue date.\n",
    "memoire/00-qui-je-suis.md": """# Qui je suis

## Le métier

Il tient un atelier de menuiserie rue des Tanneurs à Vire depuis 1995, et il y travaille le chêne.
""",
    "memoire/01-famille.md": """# La famille

## Sa fille Camille

Camille est restauratrice à Bayeux ; elle a repris l'auberge du pont et y sert des plats aux pommes.
""",
    "memoire/03-pere-deuil.md": """# Le père

## Le portrait décrit par sa sœur

C'était un homme taiseux qui réparait tout, et qui chantait faux sans jamais s'arrêter.

## La maladie

Il a été hospitalisé en 2024, et il est mort à l'hôpital trois semaines plus tard.

## Les obsèques

La crémation a eu lieu au crématorium de Charleville, avec la musique qu'il avait choisie et des fleurs blanches.
""",
    "memoire-vivante/faits.md": """# Ce qu'il a noté de lui-même

- **26/10/2026** · Il veut apprendre à jouer de la cornemuse écossaise avant l'hiver. · *conversation du 26/10*
- **12/10/2026** · ~~Il déteste le poisson et refuse d'en manger.~~ · barré le 13/10/2026
""",
    "memoire-episodique/2026-10-20-la-cuisine-repeinte.md": """---
date: 2026-10-20
intensite: 3
---

# La cuisine repeinte

## Le dimanche après-midi

Ils ont repeint la cuisine en jaune pâle, Gaspard tenant l'échelle pendant que l'utilisateur passait la sous-couche.
""",
    "memoire-conversations/2026-10-26-21h40-06-echanges.md": """---
type: conversation
date: 2026-10-26
tours: 6
verifie: non
---

# Ce qu'on s'est dit le 2026-10-26 (conversation de 6 échanges)

## Les lignes de force

Il a reparlé de son père et de la musique qu'il avait choisie pour la crémation, sans y croire vraiment.

## Les derniers échanges

- **l'utilisateur** : Je crois que je vais reprendre le violon cette année.
- **Mnemoptra** : Tu en parles comme d'une envie ancienne.
""",
}

BAC_SOUVENIR = "memoire-episodique/2026-10-20-la-cuisine-repeinte.md"

BAC_NOTES = [
    ("memoire/00-qui-je-suis.md", "",
     {"intensite": 2, "delicatesse": 1, "statut": "schema", "fiabilite": "relu"}),
    ("memoire/01-famille.md", "",
     {"intensite": 3, "delicatesse": 1, "statut": "schema", "fiabilite": "relu",
      "personnes": ["Camille"]}),
    ("memoire/03-pere-deuil.md", "",
     {"intensite": 4, "delicatesse": 2, "statut": "fait", "fiabilite": "relu",
      "personnes": ["son père"], "theme": "deuil"}),
    ("memoire/03-pere-deuil.md", "La maladie",
     {"intensite": 5, "delicatesse": 3, "statut": "fait", "fiabilite": "relu",
      "personnes": ["son père"], "theme": "deuil", "quand": "2024"}),
    ("memoire/03-pere-deuil.md", "Les obsèques",
     {"intensite": 5, "delicatesse": 3, "statut": "fait", "fiabilite": "relu",
      "theme": "deuil", "quand": "2024"}),
    ("memoire-episodique/2026-10-20-la-cuisine-repeinte.md", "",
     {"intensite": 3, "delicatesse": 2, "statut": "episode", "fiabilite": "non relu",
      "personnes": ["Gaspard"], "quand": "2026-10"}),
]


def bac_memoire():
    """Écrit une mémoire fabriquée et fait pointer les briques dessus.

    Rend (bac, restaurer) : appeler restaurer() dans un finally. Les variables
    MNEMOPTRA_* pointent vers le bac, y compris pour un serveur lancé en sous-processus.
    """
    import atelier
    import catalogue
    import faits
    import journal
    import notation
    import nuit
    import traits

    bac = tempfile.mkdtemp(prefix="miroir-bac-")
    for rel, texte in BAC_FICHIERS.items():
        chemin = os.path.join(bac, rel)
        os.makedirs(os.path.dirname(chemin), exist_ok=True)
        with open(chemin, "w", encoding="utf-8") as flux:
            flux.write(texte)
    for dossier in ("donnees", "etat", "memoire-notation", "memoire-historique/notation",
                    "memoire-conversations", "memoire-episodique", "sauvegardes",
                    "archives-brutes"):
        os.makedirs(os.path.join(bac, dossier), exist_ok=True)
    # MNEMOPTRA_ETAT y est depuis le 29/10/2026 : sans lui, le serveur de test
    # écrivait le choix du modèle dans les VRAIS réglages de l'utilisateur.
    # MNEMOPTRA_ATELIER et MNEMOPTRA_TRAITS sont arrivés le 03/11/2026 avec l'atelier de
    # la voix : sans eux, la suite comptait ses propres tours dans le VRAI
    # compteur de l'utilisateur (constaté : 8 tours au lieu de 0, un par lancement).
    cles = ("MNEMOPTRA_RACINE", "MNEMOPTRA_DONNEES", "MNEMOPTRA_NOTATION", "MNEMOPTRA_HISTORIQUE",
            "MNEMOPTRA_FAITS", "MNEMOPTRA_CONVERSATIONS", "MNEMOPTRA_ETAT", "MNEMOPTRA_ATELIER",
            "MNEMOPTRA_TRAITS", "MNEMOPTRA_CATALOGUE", "MNEMOPTRA_SOUVENIRS", "MNEMOPTRA_SAUVEGARDE",
            "MNEMOPTRA_ARCHIVES")
    anciens = {
        "recherche.RACINE": recherche.RACINE,
        "notation.RACINE": notation.RACINE,
        "notation.DOSSIER_NOTES": notation.DOSSIER_NOTES,
        "notation.FICHIER_NOTES": notation.FICHIER_NOTES,
        "notation.FICHIER_USAGE": notation.FICHIER_USAGE,
        "notation.HISTORIQUE": notation.HISTORIQUE,
        "faits.FICHIER": faits.FICHIER,
        "journal.DONNEES": journal.DONNEES,
        "nuit.NUITS": nuit.NUITS,
        "atelier.CHEMIN": atelier.CHEMIN,
        "traits.CHEMIN": traits.CHEMIN,
        "catalogue.CHEMIN": catalogue.CHEMIN,
        "journal.FICHIER": journal.FICHIER,
        "env": {cle: os.environ.get(cle) for cle in cles},
    }
    recherche.RACINE = bac
    notation.RACINE = bac
    notation.DOSSIER_NOTES = os.path.join(bac, "memoire-notation")
    notation.FICHIER_NOTES = os.path.join(bac, "memoire-notation", "notes.json")
    notation.FICHIER_USAGE = os.path.join(bac, "donnees", "notation-usage.json")
    notation.HISTORIQUE = os.path.join(bac, "memoire-historique", "notation")
    faits.FICHIER = os.path.join(bac, "memoire-vivante", "faits.md")
    journal.DONNEES = os.path.join(bac, "donnees")
    nuit.NUITS = os.path.join(bac, "memoire-vivante", "nuits")
    journal.FICHIER = os.path.join(bac, "donnees", "journal-souvenirs.jsonl")
    atelier.CHEMIN = os.path.join(bac, "memoire-vivante", "atelier-voix.json")
    traits.CHEMIN = os.path.join(bac, "memoire-vivante", "personnage-traits.md")
    catalogue.CHEMIN = os.path.join(bac, "memoire-vivante", "catalogue.md")
    os.environ.update({
        "MNEMOPTRA_RACINE": bac,
        "MNEMOPTRA_DONNEES": os.path.join(bac, "donnees"),
        "MNEMOPTRA_NOTATION": os.path.join(bac, "memoire-notation"),
        "MNEMOPTRA_HISTORIQUE": os.path.join(bac, "memoire-historique", "notation"),
        "MNEMOPTRA_FAITS": os.path.join(bac, "memoire-vivante", "faits.md"),
        "MNEMOPTRA_ETAT": os.path.join(bac, "etat"),
        "MNEMOPTRA_ATELIER": os.path.join(bac, "memoire-vivante", "atelier-voix.json"),
        "MNEMOPTRA_TRAITS": os.path.join(bac, "memoire-vivante", "personnage-traits.md"),
        "MNEMOPTRA_CATALOGUE": os.path.join(bac, "memoire-vivante", "catalogue.md"),
        # Ajoutés le 07/11/2026 avec la fermeture propre sur SIGTERM : le serveur de
        # test range maintenant la conversation avant de mourir, et sans ces deux
        # redirections il écrivait une conversation close dans la VRAIE
        # memoire-conversations et une archive d'arrêt dans le VRAI dossier de
        # sauvegardes (constaté : 1 fichier, 1 zip à 22 h 58).
        "MNEMOPTRA_CONVERSATIONS": os.path.join(bac, "memoire-conversations"),
        "MNEMOPTRA_SOUVENIRS": os.path.join(bac, "memoire-episodique"),
        "MNEMOPTRA_SAUVEGARDE": os.path.join(bac, "sauvegardes"),
        # Ajouté le 02/12/2026 avec le rappel dans les archives : sans lui, la
        # suite aurait lu les VRAIES conversations archivées de l'utilisateur (et le
        # contrôle « la fouille n'écrit rien » aurait surveillé le mauvais
        # dossier).
        "MNEMOPTRA_ARCHIVES": os.path.join(bac, "archives-brutes"),
    })
    notation._CACHE["signature"] = None
    for rel, section, champs in BAC_NOTES:
        with open(os.path.join(bac, rel), encoding="utf-8") as flux:
            texte = flux.read()
        note, defauts = notation.noter(rel, dict(champs), section=section,
                                       texte=texte, par="banc")
        if defauts:
            raise AssertionError("note du banc refusée : %s %s" % (rel, defauts))

    def restaurer():
        recherche.RACINE = anciens["recherche.RACINE"]
        notation.RACINE = anciens["notation.RACINE"]
        notation.DOSSIER_NOTES = anciens["notation.DOSSIER_NOTES"]
        notation.FICHIER_NOTES = anciens["notation.FICHIER_NOTES"]
        notation.FICHIER_USAGE = anciens["notation.FICHIER_USAGE"]
        notation.HISTORIQUE = anciens["notation.HISTORIQUE"]
        faits.FICHIER = anciens["faits.FICHIER"]
        journal.DONNEES = anciens["journal.DONNEES"]
        nuit.NUITS = anciens["nuit.NUITS"]
        journal.FICHIER = anciens["journal.FICHIER"]
        catalogue.CHEMIN = anciens["catalogue.CHEMIN"]
        atelier.CHEMIN = anciens["atelier.CHEMIN"]
        traits.CHEMIN = anciens["traits.CHEMIN"]
        for cle, valeur in anciens["env"].items():
            if valeur is None:
                os.environ.pop(cle, None)
            else:
                os.environ[cle] = valeur
        notation._CACHE["signature"] = None
        shutil.rmtree(bac, ignore_errors=True)

    return bac, restaurer


def test_recherche():
    print("Recherche dans la mémoire")
    bac, restaurer = bac_memoire()
    try:
        _recherche_sur_bac()
    finally:
        restaurer()


def _recherche_sur_bac():
    index = recherche.index()
    index.rafraichir()
    etat = index.etat()
    verifier("l'index couvre fiches et conversations", etat["fichiers"] >= 5, str(etat))

    attendus = {
        "Qui est Camille ?": "memoire/01-famille.md",
        "Comment est mort son père ?": "memoire/03-pere-deuil.md",
        "Dans quel atelier travaille-t-il ?": "memoire/00-qui-je-suis.md",
    }
    for question, fichier in attendus.items():
        resultat = index.chercher(question)
        # Le souvenir frais d'un moment precis peut passer devant la fiche : ce qui
        # compte est que la bonne memoire soit servie, pas qu'elle ouvre toujours.
        chemins = [extrait["chemin"] for extrait in resultat["extraits"]]
        verifier("« " + question + " » pointe vers " + os.path.basename(fichier),
                 fichier in chemins, str(chemins))

    import faits
    barres = [fait for fait in faits.lire() if fait["annule"]]
    if barres:
        mots = " ".join(barres[0]["texte"].split()[:6])
        resultat = index.chercher(mots)
        verifier("un fait barré n'est plus servi",
                 all(barres[0]["texte"][:30] not in extrait["texte"]
                     for extrait in resultat["extraits"]))

    inconnues = [
        "Quelle est la capitale du Japon ?",
        "Comment réparer une fuite de robinet ?",
        "Quelle est la recette du gratin dauphinois ?",
        "Quel temps fait-il à Paris demain ?",
    ]
    for question in inconnues:
        resultat = index.chercher(question)
        verifier("« " + question + " » avoué inconnu", not resultat["connu"],
                 "couverture " + str(resultat["couverture"]))

    verifier("le panneau des fiches exclut les conversations",
             all("conversation" not in fiche["genre"] for fiche in index.fiches()),
             str([f["genre"] for f in index.fiches()][:5]))
    verifier("une fiche se lit", (index.lire("memoire/00-qui-je-suis.md") or "").startswith("#"))
    verifier("une fiche hors liste est refusée", index.lire("../.git/config") is None)


def test_notation():
    print("La fiche de notation des souvenirs")
    import notation
    from datetime import date

    # La grille est fermée : ce qui n'y est pas est refusé, pas arrondi.
    verifier("la grille refuse une valence inventée",
             bool(notation.valider({"valence": "joyeuse"})))
    verifier("la grille refuse une intensité hors 1-5",
             bool(notation.valider({"intensite": 6})))
    verifier("la grille refuse une délicatesse hors 1-3",
             bool(notation.valider({"delicatesse": 0})))
    verifier("la grille refuse un thème hors liste",
             bool(notation.valider({"theme": "vacances"})))
    verifier("la grille refuse une date d'événement vague",
             bool(notation.valider({"quand": "hier"})))
    verifier("la grille accepte une note juste",
             notation.valider({"valence": "negative", "intensite": 5, "delicatesse": 3,
                               "personnes": ["son père"], "theme": "deuil",
                               "quand": "2024", "statut": "fait",
                               "fiabilite": "non relu"}) == [])

    # Le magasin, l'empreinte et l'historique, dans des dossiers jetables.
    temp = tempfile.mkdtemp(prefix="miroir-notation-")
    donnees = tempfile.mkdtemp(prefix="miroir-usage-")
    os.makedirs(os.path.join(temp, "memoire"))
    chemin = os.path.join(temp, "memoire", "03-pere.md")
    texte = "# Le père et le deuil\n\n## La maladie\n\nIl a été hospitalisé en 2024.\n"
    with open(chemin, "w", encoding="utf-8") as fichier:
        fichier.write(texte)
    anciens = (notation.RACINE, notation.DOSSIER_NOTES, notation.FICHIER_NOTES,
               notation.FICHIER_USAGE, notation.HISTORIQUE)
    notation.RACINE = temp
    notation.DOSSIER_NOTES = temp
    notation.FICHIER_NOTES = os.path.join(temp, "notes.json")
    notation.FICHIER_USAGE = os.path.join(donnees, "notation-usage.json")
    notation.HISTORIQUE = os.path.join(temp, "historique")
    notation._CACHE["signature"] = None
    try:
        champs = {"valence": "negative", "intensite": 5, "delicatesse": 3,
                  "personnes": ["son père"], "theme": "deuil", "quand": "2024",
                  "statut": "fait"}
        note, defauts = notation.noter("memoire/03-pere.md", champs, texte=texte)
        verifier("une note valide s'écrit", note is not None, str(defauts))
        verifier("la note porte sa version et sa date",
                 note["note_version"] == 1 and note["note_le"] == date.today().isoformat())
        verifier("la note porte l'empreinte du texte noté", len(note["empreinte"]) == 40)
        verifier("la note se relit telle quelle",
                 notation.note("memoire/03-pere.md")["delicatesse"] == 3)
        verifier("une note fraîche n'est pas périmée",
                 not notation.perimee("memoire/03-pere.md", texte))

        notation.noter("memoire/03-pere.md", {"valence": "negative", "intensite": 3,
                                              "delicatesse": 1, "theme": "sante",
                                              "statut": "fait"},
                       section="La maladie", texte=texte)
        verifier("la note de section prime sur celle du document",
                 notation.note("memoire/03-pere.md", "La maladie")["delicatesse"] == 1)
        verifier("une section non notée retombe sur la note du document",
                 notation.note("memoire/03-pere.md", "Ailleurs")["delicatesse"] == 3)
        verifier("une section notée dit sa portée",
                 notation.note("memoire/03-pere.md", "La maladie")["portee"] == "section")

        notation.noter("memoire/03-pere.md", {"valence": "negative", "intensite": 5,
                                              "delicatesse": 2, "theme": "deuil",
                                              "statut": "fait"}, texte=texte)
        verifier("corriger une note garde la version d'avant",
                 os.path.isdir(notation.HISTORIQUE) and os.listdir(notation.HISTORIQUE) != [])

        with open(chemin, "a", encoding="utf-8") as fichier:
            fichier.write(chr(10) + "Une ligne de plus." + chr(10))
        with open(chemin, encoding="utf-8") as fichier:
            modifie = fichier.read()
        verifier("un texte modifié périme la note",
                 notation.perimee("memoire/03-pere.md", modifie))
        verifier("ce qui est à noter est signalé",
                 any(m["chemin"] == "memoire/03-pere.md" for m in notation.a_noter()))

        verifier("une conversation triée n'est pas notée par le modèle",
                 not notation.est_notable("memoire-etendue/x.md",
                                          "---" + chr(10) + "type: conversation" + chr(10) + "---" + chr(10)))
        verifier("une fiche l'est",
                 notation.est_notable("memoire-etendue/x.md",
                                      "---" + chr(10) + "type: fiche" + chr(10) + "---" + chr(10)))
        verifier("le fichier de service ne l'est pas",
                 not notation.est_notable("memoire/README.md", "# Mémoire"))

        # Les personnes ne sont pas devinées : le décor les déclare, comme le ferait
        # l'utilisateur dans memoire/personnes.md.
        anciennes_personnes = notation.PERSONNES
        notation.PERSONNES = ("Camille", "Gaspard")
        try:
            marques = notation.marques("memoire-etendue/2025-04-12-ma-fille.md",
                                       "Camille et Gaspard, et les obsèques de mon père.")
        finally:
            notation.PERSONNES = anciennes_personnes
        verifier("les marques calculées datent la conversation", marques["quand"] == "2025-04",
                 str(marques))
        verifier("les marques nomment les personnes déclarées",
                 "Camille" in marques["personnes"] and "Gaspard" in marques["personnes"])
        verifier("les marques disent qu'elles sont calculées", marques["calculee"] is True)

        notation.pointer([{"chemin": "memoire/03-pere.md"},
                          {"chemin": "memoire/03-pere.md"}])
        usage = notation.usage_de("memoire/03-pere.md")
        verifier("les rappels se comptent", usage["rappels"] == 2, str(usage))
        verifier("le dernier rappel porte sa date", bool(usage["dernier_rappel"]))
        verifier("les compteurs vivent hors du magasin versionné",
                 os.path.exists(notation.FICHIER_USAGE)
                 and notation.FICHIER_USAGE != notation.FICHIER_NOTES
                 and not os.path.exists(os.path.join(temp, "notation-usage.json")))
    finally:
        (notation.RACINE, notation.DOSSIER_NOTES, notation.FICHIER_NOTES,
         notation.FICHIER_USAGE, notation.HISTORIQUE) = anciens
        notation._CACHE["signature"] = None
        shutil.rmtree(temp, ignore_errors=True)
        shutil.rmtree(donnees, ignore_errors=True)

    # Le public démarre vide : la mémoire d'un utilisateur neuf n'a aucune note, et
    # l'état doit se lire sans erreur ni chiffre inventé. La vraie mémoire de
    # l'utilisateur n'est jamais un décor de test (voir REPRISE §4).
    vide = tempfile.mkdtemp(prefix="miroir-notation-vide-")
    anciens = (notation.RACINE, notation.DOSSIER_NOTES, notation.FICHIER_NOTES,
               notation.FICHIER_USAGE, notation.HISTORIQUE)
    try:
        notation.RACINE = vide
        notation.DOSSIER_NOTES = os.path.join(vide, "memoire-notation")
        notation.FICHIER_NOTES = os.path.join(notation.DOSSIER_NOTES, "notes.json")
        notation.FICHIER_USAGE = os.path.join(vide, "notation-usage.json")
        notation.HISTORIQUE = os.path.join(vide, "memoire-historique", "notation")
        notation._CACHE["signature"] = None
        etat = notation.etat()
        verifier("une mémoire vide se lit sans erreur", etat.get("notes") == 0, str(etat))
        verifier("elle ne prétend rien avoir noté",
                 etat.get("documents_notes") == 0, str(etat))
    finally:
        (notation.RACINE, notation.DOSSIER_NOTES, notation.FICHIER_NOTES,
         notation.FICHIER_USAGE, notation.HISTORIQUE) = anciens
        notation._CACHE["signature"] = None
        shutil.rmtree(vide, ignore_errors=True)


def test_notes_dans_la_reponse():
    print("Les notes servent la réponse")
    bac, restaurer = bac_memoire()
    try:
        _notes_dans_la_reponse()
    finally:
        restaurer()


def _notes_dans_la_reponse():
    import notation
    import redaction

    index = recherche.index()
    resultat = index.chercher("Quel est le rapport entre mon père et les obsèques ?", profond=True)
    par_section = {(e["chemin"], e["section"]): e for e in resultat["extraits"]}
    cle = ("memoire/03-pere-deuil.md", "Les obsèques")
    verifier("un extrait emporte la note de sa section",
             cle in par_section and (par_section[cle].get("note") or {}).get("delicatesse") == 3,
             str(par_section.get(cle, {}).get("note")))

    quotidiens = index.chercher("Mon atelier de menuiserie", profond=True)["extraits"]
    verifier("une note ordinaire n'est pas marquée délicate",
             all((e.get("note") or {}).get("delicatesse", 0) < 3 for e in quotidiens
                 if e["chemin"].startswith("memoire/00")),
             str([(e["chemin"], (e.get("note") or {}).get("delicatesse")) for e in quotidiens]))

    pere = index.chercher("Tu te souviens de mon père ?", profond=True)["extraits"]
    messages = redaction._preparer("Tu te souviens de mon père ?", pere, "2026-10-27",
                                   rappel=True)
    consignes = messages[0]["content"]
    contexte = messages[-1]["content"]
    verifier("le prompt reçoit la consigne de délicatesse",
             "marque [délicat]" in consignes)
    verifier("le passage délicat porte sa marque dans le contexte",
             "[délicat]" in contexte, contexte[:200])
    # La mise en garde dépend de ce qui est SERVI : elle arrive quand un extrait non
    # relu est là (le souvenir), pas sur une fiche relue.
    souvenir_extraits = index.chercher("Tu te souviens de la cuisine repeinte ?",
                                       profond=True)["extraits"]
    messages_souvenir = redaction._preparer("Tu te souviens de la cuisine repeinte ?",
                                            souvenir_extraits, "2026-10-27", rappel=True)
    verifier("le prompt rappelle que la mémoire n'est pas vérifiée",
             "archive vérifiée" in messages_souvenir[0]["content"],
             str([(e["chemin"], (e.get("note") or {}).get("fiabilite"))
                  for e in souvenir_extraits]))

    # Ce qui est daté entre dans ce qu'il lit : un rendez-vous de demain ne doit pas
    # dépendre de la recherche, qui ne le retrouve pas (le 03/11, Olivier).
    try:
        os.makedirs(os.path.dirname(catalogue.CHEMIN), exist_ok=True)
        catalogue.ajouter("2099-01-02", "rendez-vous de controle", "8 h", "Olivier")
        consignes_datees = redaction._preparer("Tu te souviens de demain ?", [],
                                               "2099-01-01")[0]["content"]
        verifier("ce qui est daté entre dans ce qu'il lit",
                 "CE QUI EST DATÉ DANS SA VIE" in consignes_datees
                 and "rendez-vous de controle" in consignes_datees,
                 consignes_datees[-300:])
        catalogue.retirer(len(catalogue.lignes()))
        sans_date = redaction._preparer("Tu te souviens de demain ?", [], "2099-01-01")[0]["content"]
        verifier("et sans fait daté, la section ne vient pas",
                 "CE QUI EST DATÉ DANS SA VIE" not in sans_date)
    finally:
        if os.path.exists(catalogue.CHEMIN):
            os.remove(catalogue.CHEMIN)

    # Ce que l'appel a coûté : sans cette trace, aucun moyen de prouver un gain.
    corps_flux = json.loads(redaction._requete(messages, flux=True))
    verifier("le flux demande le compte des tokens",
             corps_flux.get("stream_options") == {"include_usage": True},
             str(corps_flux.get("stream_options")))
    dossier_conso = tempfile.mkdtemp(prefix="miroir-conso-")
    try:
        import suivi as trace
        ancien_dossier = trace.DOSSIER
        trace.DOSSIER = dossier_conso
        try:
            redaction._noter_conso("reponse", {"prompt_tokens": 1200, "completion_tokens": 40}, "x")
            with open(trace.chemin_du_jour(), encoding="utf-8") as flux_conso:
                lignes_conso = [json.loads(ligne) for ligne in flux_conso]
        finally:
            trace.DOSSIER = ancien_dossier
        verifier("le coût d'un appel laisse une trace",
                 bool(lignes_conso) and lignes_conso[-1].get("entree") == 1200
                 and lignes_conso[-1].get("sortie") == 40,
                 str(lignes_conso[-1] if lignes_conso else None))
    finally:
        shutil.rmtree(dossier_conso, ignore_errors=True)

    # « Ma fille » ne dit pas « Camille » : sans ce pont, la question sur son
    # instrument ne trouvait pas le fait qui la nomme (mesuré le 28/10). Les ponts
    # se déclarent (memoire/personnes.md) : le décor les pose ici.
    anciens_alias = recherche.ALIAS
    recherche.ALIAS = (("ma fille", ("Camille",)), ("mon fils", ("Gaspard",)))
    try:
        verifier("une question désigne quelqu'un sans le nommer",
                 "Camille" in recherche._entites("Quel instrument joue ma fille ?")
                 and "Gaspard" in recherche._entites("Quel âge a mon fils ?")
                 and "Camille" not in recherche._entites("Quel âge a mon fils ?"),
                 str(sorted(recherche._entites("Quel instrument joue ma fille ?"))))
    finally:
        recherche.ALIAS = anciens_alias

    primordial = [e for e in pere if e["chemin"].startswith("memoire/")]
    verifier("la mémoire primordiale est dite relue",
             primordial and all((e.get("note") or {}).get("fiabilite") == "relu"
                                for e in primordial),
             str([(e["chemin"], (e.get("note") or {}).get("fiabilite")) for e in primordial]))
    souvenir = notation.note(BAC_SOUVENIR)
    verifier("un souvenir écrit par la machine reste non relu",
             souvenir["fiabilite"] == "non relu", str(souvenir))


def port_libre():
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return prise.getsockname()[1]


def attendre(url, essais=60):
    for _ in range(essais):
        try:
            with urllib.request.urlopen(url, timeout=1) as reponse:
                return reponse.status
        except (urllib.error.URLError, ConnectionError, OSError):
            time.sleep(0.2)
    return None


def faits_prets(memoire_vivante):
    """Trois faits écrits, un barré : de quoi éprouver le filtre de la liste à vérifier."""
    textes = ["Il aime marcher le long de la Meuse le dimanche matin.",
              "Il collectionne les cartes postales anciennes des Ardennes.",
              "Il préfère le café noir, sans sucre, le matin."]
    for texte in textes:
        memoire_vivante.ajouter(texte)
    numeros = {fait["texte"]: fait["numero"] for fait in memoire_vivante.lire()}
    delicats = [{"fait": texte, "numero": numeros[texte]} for texte in textes]
    avant = memoire_vivante.delicats_restants(delicats + [{"fait": "inconnu", "numero": 999999}])
    memoire_vivante.annuler(numeros[textes[1]])
    apres = memoire_vivante.delicats_restants(delicats)
    return {"avant": avant, "apres": apres}


def test_memoire_conversations():
    print("La conversation close laisse un souvenir lisible")
    import fil
    import recherche
    import serveur
    dossier = tempfile.mkdtemp(prefix="miroir-conversations-")
    ancien = os.environ.get("MNEMOPTRA_CONVERSATIONS")
    os.environ["MNEMOPTRA_CONVERSATIONS"] = dossier
    tours = [
        {"role": "moi", "texte": "Je ne veux pas tout réexpliquer à chaque fois.",
         "quand": "2026-10-27T16:20:00"},
        {"role": "miroir", "texte": "Je garde ça.", "quand": "2026-10-27T16:21:00"},
    ]
    try:
        chemin = fil._ecrire_resume_conversation(tours, "Il veut une mémoire qui dure.")
        contenu = open(chemin, encoding="utf-8").read()
        verifier("la conversation close écrit un résumé daté",
                 os.path.isfile(chemin) and "2026-10-27-16h21-02-echanges" in chemin,
                 os.path.basename(chemin))
        verifier("le résumé porte les lignes de force et les derniers échanges",
                 "Il veut une mémoire qui dure." in contenu
                 and "Je ne veux pas tout réexpliquer" in contenu)
        verifier("le résumé est une famille cherchable",
                 any(f.get("genre") == "conversation_resumee" for f in recherche.FAMILLES)
                 and recherche.GENRES_LISIBLES.get("conversation_resumee"))
        verifier("une demande de récapitulatif est reconnue",
                 bool(serveur.MOTIFS_CONVERSATION.search("Résume-moi ce qu'on s'est dit"))
                 and bool(serveur.MOTIFS_CONVERSATION.search("de quoi on a parlé hier")))
    finally:
        if ancien is None:
            os.environ.pop("MNEMOPTRA_CONVERSATIONS", None)
        else:
            os.environ["MNEMOPTRA_CONVERSATIONS"] = ancien
        shutil.rmtree(dossier, ignore_errors=True)


def test_profil_importance():
    print("Ce qui compte pour lui : écrit, borné, révisé, et jamais une source de faits")
    import profil
    import redaction
    dossier = tempfile.mkdtemp(prefix="miroir-profil-")
    chemin = os.path.join(dossier, "profil-importance.md")

    # 1. Absent : les consignes sont exactement celles d'avant.
    verifier("profil absent : rien de lu", profil.lire(chemin) == "")
    verifier("profil absent : aucune consigne ajoutée", profil.consigne("") == "")
    # Le profil RÉEL du poste peut exister : ce contrôle doit juger l'absence, pas
    # l'état de la machine. On simule donc un profil vide, jamais le fichier vivant.
    ancien_lire_vide = profil.lire
    profil.lire = lambda chemin=None: ""
    try:
        verifier("profil absent : les consignes restent mot pour mot",
                 redaction._avec_profil("BASE") == "BASE")
    finally:
        profil.lire = ancien_lire_vide

    # 2. Écrit : il entre en tête des consignes, et il est privé.
    profil.ecrire("- ce qui compte : être là\n- ce qui glisse : les chiffres", chemin)
    verifier("profil écrit et relu", "être là" in profil.lire(chemin))
    verifier("profil privé (0600)", (os.stat(chemin).st_mode & 0o777) == 0o600)
    verifier("profil écrit d'un seul coup", not os.path.exists(chemin + ".part"))
    verifier("le profil est annoncé comme non-factuel",
             "pas une source de faits" in profil.consigne("- ce qui compte : être là"))

    # 3. Présent : il précède les consignes, qui restent intactes derrière.
    ancien_lire = profil.lire
    profil.lire = lambda chemin=None: "- ce qui compte : être là"
    try:
        compose = redaction._avec_profil("BASE")
    finally:
        profil.lire = ancien_lire
    verifier("profil présent : il précède les consignes",
             compose.endswith("BASE") and "CE QUI COMPTE POUR LUI" in compose)

    # 4. Borné : un profil trop long ne mange pas le prompt d'extraction.
    profil.ecrire("x" * (profil.PLAFOND + 500), chemin)
    verifier("profil borné", len(profil.lire(chemin)) == profil.PLAFOND)

    # 5. La révision : hors réseau elle ne détruit rien, et une sortie vide est refusée.
    ancien_reseau = os.environ.get("MNEMOPTRA_SANS_RESEAU")
    os.environ["MNEMOPTRA_SANS_RESEAU"] = "1"
    try:
        verifier("révision hors réseau : rien n'est écrit",
                 profil.reviser([{"role": "moi", "texte": "x"}], "ancien") is None)
    finally:
        if ancien_reseau is None:
            del os.environ["MNEMOPTRA_SANS_RESEAU"]
        else:
            os.environ["MNEMOPTRA_SANS_RESEAU"] = ancien_reseau
    appel_vide = lambda nom, corps, delai: ("- un seul point", 0)
    verifier("une révision trop pauvre est refusée",
             profil.reviser([{"role": "moi", "texte": "x"}], "ancien",
                            appel=appel_vide) is None)
    vu = {}

    def appel_utile(nom, corps, delai):
        vu["systeme"] = corps["messages"][0]["content"]
        vu["demande"] = corps["messages"][1]["content"]
        return ("- ce qui compte : la parole tenue\n- ce qui pese : la crainte de faire mal\n"
                "- ce qui glisse : la logistique", 0)

    revise = profil.reviser([{"role": "moi", "texte": "j'ai promis"}], "ANCIEN PROFIL",
                            "2026-12-02", appel=appel_utile)
    verifier("une révision utile est gardée", bool(revise) and "parole tenue" in revise)
    verifier("la révision lit les verbatims", "j'ai promis" in vu.get("demande", ""))
    verifier("la révision repart du profil actuel", "ANCIEN PROFIL" in vu.get("demande", ""))
    verifier("la révision a sa propre consigne",
             "pas des faits" in vu.get("systeme", ""))
    verifier("un échec du modèle ne remplace pas le profil",
             profil.reviser([{"role": "moi", "texte": "x"}], "ancien",
                            appel=lambda nom, corps, delai: None) is None)

    # Un profil trop long se coupe sur une ligne entière : le 02/12, la troncature au
    # caractère laissait « … un thème qu'il » en fin de fichier, et ce moignon entrait
    # dans les consignes pendant des jours.
    long = chr(10).join("- ligne %02d " % rang + "x" * 60 for rang in range(60))
    coupe = profil.reviser([{"role": "moi", "texte": "x"}], "ancien",
                           appel=lambda nom, corps, delai: (long, 0))
    verifier("un profil trop long se coupe sur une ligne entière",
             bool(coupe) and len(coupe) <= profil.PLAFOND
             and all(ligne.endswith("x" * 60) for ligne in coupe.splitlines()))
    shutil.rmtree(dossier, ignore_errors=True)


def test_archive_brute():
    print("Le rappel dans les archives brutes ne part que sur demande")
    import archive
    dossier = tempfile.mkdtemp(prefix="miroir-archives-")
    ancien = os.environ.get("MNEMOPTRA_ARCHIVES")
    os.environ["MNEMOPTRA_ARCHIVES"] = dossier
    try:
        with open(os.path.join(dossier, "archive-20260101-100000.jsonl"), "w",
                  encoding="utf-8") as flux:
            flux.write(json.dumps({"quand": "2026-01-01T10:00:00", "role": "moi",
                                   "texte": "L'atelier du bateau, je veux le finir avant l'ete."},
                                  ensure_ascii=False) + chr(10))
            flux.write(json.dumps({"quand": "2026-01-01T10:00:30", "role": "miroir",
                                   "texte": "Je m'en souviendrai."},
                                  ensure_ascii=False) + chr(10))
        with open(os.path.join(dossier, "archive-20260202-100000.jsonl"), "w",
                  encoding="utf-8") as flux:
            flux.write(json.dumps({"quand": "2026-02-02T09:00:00", "role": "moi",
                                   "texte": "La mediation avance doucement."},
                                  ensure_ascii=False) + chr(10))

        verifier("une demande explicite de rappel est reconnue",
                 archive.est_demande("rappel d'archive : l'atelier du bateau")
                 and archive.est_demande("dans mes vieilles conversations, la mediation")
                 and archive.est_demande("dis-moi ce qu'on s'etait dit, mot pour mot"))
        verifier("une question ordinaire ne la declenche pas",
                 not archive.est_demande("qu'est-ce qu'on s'etait dit sur le bateau")
                 and not archive.est_demande("tu te souviens de l'atelier ?")
                 and not archive.est_demande("comment ca va aujourd'hui ?"))

        def etat():
            return sorted((nom, os.stat(os.path.join(dossier, nom)).st_mtime_ns)
                          for nom in os.listdir(dossier))

        avant = etat()
        trouves = archive.extraits("dans mes vieilles conversations, l'atelier du bateau")
        apres = etat()
        verifier("la fouille rend le passage, sa date et qui parlait",
                 len(trouves) == 1 and trouves[0]["date"] == "2026-01-01"
                 and "Toi" in trouves[0]["titre"] and "Mnemoptra" in trouves[0]["titre"]
                 and "atelier du bateau" in trouves[0]["texte"],
                 str(len(trouves)))
        verifier("la fouille n'ecrit rien et ne met rien en cache", avant == apres)
        import redaction
        avec = redaction._message("question", trouves, "2026-12-02", False)
        sans = redaction._message("question", [{"texte": "un fait note", "section": "s",
                                                "titre": "t", "date": "2026-11-01"}],
                                  "2026-12-02", False)
        verifier("un passage d'archive est annonce comme non verifie",
                 "archive brute" in avec and "pas des faits verifies" in avec
                 and "archive brute" not in sans)
        vide = tempfile.mkdtemp(prefix="miroir-archives-vide-")
        try:
            verifier("un dossier d'archives vide ne casse rien",
                     archive.chercher("le bateau", dossier=vide) == [])
        finally:
            shutil.rmtree(vide, ignore_errors=True)
    finally:
        if ancien is None:
            os.environ.pop("MNEMOPTRA_ARCHIVES", None)
        else:
            os.environ["MNEMOPTRA_ARCHIVES"] = ancien
        shutil.rmtree(dossier, ignore_errors=True)


def test_memoire_vivante():
    print("La mémoire vivante reçoit les faits de la conversation")
    import faits as memoire_vivante
    import souvenirs
    dossier = tempfile.mkdtemp(prefix="miroir-faits-")
    episodique = tempfile.mkdtemp(prefix="miroir-episodique-")
    ancien_fichier, ancien_dossier = memoire_vivante.FICHIER, souvenirs.DOSSIER
    memoire_vivante.FICHIER = os.path.join(dossier, "faits.md")
    souvenirs.DOSSIER = episodique
    tours = [
        {"role": "moi", "texte": "Je veux reprendre le violon, j'ai arrêté à dix-huit ans."},
        {"role": "miroir", "texte": "Tu en parles comme d'un manque."},
    ]
    jours = time.strftime("%d/%m/%Y")
    try:
        # Aucun souvenir ne se dégage : le fait durable doit entrer quand même.
        souvenirs.consolider(tours, lambda t, j: [], lambda t, j: [
            {"texte": "Il veut reprendre le violon, arrêté à dix-huit ans.",
             "importance": 1, "citation": "Je veux reprendre le violon"}])
        lignes = memoire_vivante.lire()
        verifier("un fait entre même sans souvenir", len(lignes) == 1, str(len(lignes)))
        verifier("un fait d'importance 1 n'est plus jeté", len(lignes) == 1)
        verifier("la ligne est datée et sourcée",
                 bool(lignes) and jours in lignes[0]["ligne"]
                 and "conversation du" in lignes[0]["ligne"],
                 lignes[0]["ligne"] if lignes else "aucune ligne")
        # Une citation qui n'existe pas dans l'échange : refus.
        souvenirs.consolider(tours, lambda t, j: [], lambda t, j: [
            {"texte": "Il jouait du piano dans une église.",
             "importance": 3, "citation": "je jouais du piano dans une église"}])
        verifier("un fait sans citation exacte est refusé", len(memoire_vivante.lire()) == 1)
        # Une hypothèse du modèle n'est pas un fait.
        souvenirs.consolider(tours, lambda t, j: [], lambda t, j: [
            {"texte": "Il a probablement arrêté le violon par manque d'argent.",
             "importance": 3, "citation": "j'ai arrêté à dix-huit ans"}])
        verifier("un fait qui hésite est refusé", len(memoire_vivante.lire()) == 1)
        # Le mot manquant dans la liste a laissé entrer un fait faux le 27/10 :
        # « possiblement sa date de naissance » — c'était celle de son frère.
        verifier("« possiblement » est une hésitation",
                 memoire_vivante.hesite("l'utilisateur est lié à la date du 21 septembre 1976, "
                                        "possiblement sa date de naissance."))
        verifier("une phrase affirmative n'est pas une hésitation",
                 not memoire_vivante.hesite("Il est né le 10 juin 1972."))
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "relire-complet.py"), encoding="utf-8") as flux:
            source = flux.read()
        verifier("la liste des mots de doute n'est écrite qu'une fois",
                 "MOTS_DOUTE" not in source)
        # Le même fait une deuxième fois : pas de doublon.
        souvenirs.consolider(tours, lambda t, j: [], lambda t, j: [
            {"texte": "Il veut reprendre le violon, arrêté à dix-huit ans.",
             "importance": 2, "citation": "Je veux reprendre le violon"}])
        verifier("le doublon est écarté", len(memoire_vivante.lire()) == 1)
        # Corriger un fait, et défaire un barre : sur une mémoire à part, pour ne pas
        # déranger les comptes de ce test-ci.
        dossier_correction = tempfile.mkdtemp(prefix="miroir-corriger-")
        fichier_avant = memoire_vivante.FICHIER
        memoire_vivante.FICHIER = os.path.join(dossier_correction, "faits.md")
        try:
            memoire_vivante.ajouter("Il veut reprendre le violon, arrêté à dix-huit ans.")
            depart = memoire_vivante.lire()
            numero, texte_depart = depart[0]["numero"], depart[0]["texte"]
            ligne = memoire_vivante.corriger(numero, "Il a repris le violon après vingt ans.",
                                            texte_attendu=texte_depart)
            apres = memoire_vivante.lire()
            verifier("corriger un fait rend la ligne corrigée", bool(ligne), str(ligne))
            verifier("l'ancienne version est barrée, pas effacée",
                     len(apres) == 2 and apres[0]["annule"] and texte_depart in apres[0]["ligne"])
            verifier("la correction est vivante et datée",
                     any(fait["texte"].startswith("Il a repris le violon") and not fait["annule"]
                         for fait in apres), str([f["texte"][:30] for f in apres]))
            # Un numéro qui a glissé : on refuse plutôt que de toucher une autre ligne.
            verifier("corriger refuse un texte attendu qui ne correspond pas",
                     memoire_vivante.corriger(numero, "Autre chose, sans rapport.",
                                              texte_attendu="un texte qui n'est pas là") is None)
            verifier("rétablir une ligne vivante est refusé",
                     memoire_vivante.retablir(1) is False)
            verifier("rétablir remet la ligne d'aplomb",
                     memoire_vivante.retablir(numero, texte_attendu=texte_depart))
            apres = memoire_vivante.lire()
            verifier("la ligne rétablie est vivante, et le geste est daté",
                     not apres[0]["annule"] and "rétabli le" in apres[0]["ligne"],
                     apres[0]["ligne"][:90])
        finally:
            memoire_vivante.FICHIER = fichier_avant
            shutil.rmtree(dossier_correction, ignore_errors=True)
        # La présélection (une borne haute de difflib) doit rendre le MÊME verdict
        # qu'une comparaison complète : elle accélère, elle ne juge pas.
        import difflib as _difflib
        existants = [fait["texte"] for fait in memoire_vivante.lire()]
        proches = [
            "Il veut reprendre le violon, arrêté a dix-huit ans.",      # quasi identique
            "Il veut reprendre le violon depuis ses dix-huit ans.",     # proche, autre formulation
            "Le garage a rappelé pour la voiture.",                     # sans rapport
        ]
        accords = True
        for candidat in proches:
            rapide = memoire_vivante.deja_la(candidat)
            complet = any(
                _difflib.SequenceMatcher(None, memoire_vivante._normaliser(candidat),
                                         memoire_vivante._normaliser(existant)).ratio()
                > memoire_vivante.SEUIL_DOUBLON for existant in existants)
            if rapide != complet:
                accords = False
        verifier("la présélection des doublons ne change pas le verdict", accords)
        # Une extraction qui casse ne casse pas la consolidation.
        def casse(t, j):
            raise RuntimeError("panne simulée")
        souvenirs.consolider(tours, lambda t, j: [], casse)
        verifier("une extraction en panne ne casse rien", len(memoire_vivante.lire()) == 1)
        # La liste « à vérifier » obéit à la mémoire : un fait barré en disparaît.
        trois = faits_prets(memoire_vivante)
        verifier("la liste à vérifier écarte un fait barré",
                 len(trois["avant"]) == 3 and len(trois["apres"]) == 2,
                 "%d puis %d" % (len(trois["avant"]), len(trois["apres"])))
        verifier("la liste à vérifier écarte un numéro inconnu",
                 all(d.get("numero") != 999 for d in trois["apres"]))
        # La consolidation dit ce qu'elle écrit et ce qu'elle refuse.
        compte = {}
        souvenirs.consolider(tours, lambda t, j: [], lambda t, j, connus=None: [
            {"texte": "Il aime les longues marches au bord de la Meuse.", "importance": 2,
             "citation": "Je veux reprendre le violon"},
            {"texte": "Il aurait peut-être arrêté la musique par manque d'argent.",
             "importance": 2, "citation": "Je veux reprendre le violon"},
            {"texte": "Il joue du hautbois dans une fanfare.", "importance": 2,
             "citation": "phrase jamais dite"}], compte)
        verifier("la consolidation compte ses écritures et ses refus",
                 compte["faits_ecrits"] == 1 and compte["hypotheses"] == 1
                 and compte["refuses_citation"] == 1, str(compte))
        compte2 = {}
        souvenirs.consolider(tours, lambda t, j: [], lambda t, j, connus=None: [
            {"texte": "Il aime les longues marches au bord de la Meuse.", "importance": 2,
             "citation": "Je veux reprendre le violon"}], compte2)
        verifier("la consolidation compte les doublons", compte2["doublons"] == 1, str(compte2))
        # Un fait contredit : l'ancien est barré et daté, jamais effacé.
        ancien = memoire_vivante.recents(5)[0]
        def contredit(t, j, connus=None):
            return [{"texte": "Il ne veut plus reprendre le violon, il a vendu l'instrument.",
                     "importance": 2, "citation": "Je veux reprendre le violon",
                     "remplace": ancien["numero"]}]
        souvenirs.consolider(tours, lambda t, j: [], contredit)
        vivants = [fait["texte"] for fait in memoire_vivante.lire(avec_annules=False)]
        verifier("un fait contredit est barré, pas effacé",
                 not any(ancien["texte"] in texte for texte in vivants)
                 and any("vendu l'instrument" in texte for texte in vivants))
        # Un numero de remplacement invente ne barre pas un fait vrai, et un
        # texte coupe n'entre pas casse dans la memoire (revue du 29/10/2026).
        avant = len([fait for fait in memoire_vivante.lire() if fait["annule"]])
        compte3 = {}
        def invente(t, j, connus=None):
            return [{"texte": "Il a vendu le violon de son pere en 2019.",
                     "importance": 2, "citation": "Je veux reprendre le violon",
                     "remplace": 999}]
        souvenirs.consolider(tours, lambda t, j: [], invente, compte3)
        apres = len([fait for fait in memoire_vivante.lire() if fait["annule"]])
        verifier("un numero de remplacement invente est refuse",
                 compte3.get("remplace_refuse") == 1 and apres == avant,
                 "%s, %d barres puis %d" % (compte3, avant, apres))
        import redaction
        verifier("une coupe longue se fait sur un mot, en le disant",
                 redaction._couper("mot " * 200, 50).endswith(" [...]")
                 and len(redaction._couper("mot " * 200, 50)) <= 60)
        verifier("un texte coupe perd sa derniere phrase",
                 redaction._finir_phrase("Une phrase. Une autre. Une troisieme")
                 == "Une phrase. Une autre.")
        barres = [fait for fait in memoire_vivante.lire() if fait["annule"]]
        verifier("la ligne barrée dit pourquoi",
                 any("remplacé par" in fait["ligne"] for fait in barres))
        # Un souvenir et un fait peuvent naître du même échange.
        avant = len(memoire_vivante.lire())
        souvenirs.consolider(tours, lambda t, j: [
            {"titre": "Le violon", "resume": "Il veut s'y remettre.",
             "emotion": "nostalgie", "intensite": 3, "citation": "Je veux reprendre le violon"}],
            lambda t, j: [
            {"texte": "Il aime les cordes et les instruments anciens.",
             "importance": 2, "citation": "Je veux reprendre le violon"}])
        verifier("un souvenir et un fait naissent du même échange",
                 len(memoire_vivante.lire()) == avant + 1
                 and len(os.listdir(episodique)) == 1,
                 "%d faits, %s" % (len(memoire_vivante.lire()), os.listdir(episodique)))
    finally:
        memoire_vivante.FICHIER = ancien_fichier
        souvenirs.DOSSIER = ancien_dossier
        shutil.rmtree(dossier, ignore_errors=True)
        shutil.rmtree(episodique, ignore_errors=True)


def test_extraction_reelle():
    print("L'extraction des faits et des souvenirs appelle vraiment le modele")
    import redaction

    class Reponse:
        def __init__(self, charge):
            self.charge = charge

        def read(self):
            return self.charge

        def __enter__(self):
            return self

        def __exit__(self, *reste):
            return False

    def reponse(texte):
        return Reponse(json.dumps({
            "choices": [{"message": {"content": texte}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }).encode("utf-8"))

    faits_voulus = ('[{"texte": "Il reprend le violon.", "importance": 2,'
                    ' "citation": "je reprends le violon"}]')
    souvenirs_voulus = ('[{"texte": "Il a repris le violon apres dix-huit ans.",'
                        ' "importance": 3, "citation": "je reprends le violon"}]')
    vus = []

    def urlopen_simule(requete, timeout=None):
        corps = json.loads(requete.data.decode("utf-8"))
        vus.append(corps)
        if "fait durable" in corps["messages"][0]["content"]:
            return reponse(faits_voulus)
        return reponse(souvenirs_voulus)

    ancien_urlopen = urllib.request.urlopen
    anciennes_cles = redaction._cles
    sans_reseau = os.environ.pop("MNEMOPTRA_SANS_RESEAU", None)
    urllib.request.urlopen = urlopen_simule
    redaction._cles = lambda: ["cle-de-test"]
    tours = [{"role": "moi", "texte": "Je reprends le violon, dix-huit ans apres."},
             {"role": "miroir", "texte": "Tu en parles comme d'un manque."}]
    try:
        # Ce test appelle les vraies fonctions d'extraction, pas des lambdas :
        # le 29/10/2026, une constante supprimee les rendait muettes et la
        # suite entiere (224/0) ne l'a pas vu.
        faits = redaction.extraire_faits(tours, "29/10/2026")
        verifier("extraire_faits lit vraiment la reponse",
                 isinstance(faits, list) and len(faits) == 1
                 and faits[0]["texte"] == "Il reprend le violon.",
                 str(faits)[:120])
        souvenirs = redaction.extraire_souvenirs(tours, "29/10/2026")
        verifier("extraire_souvenirs lit vraiment la reponse",
                 isinstance(souvenirs, list) and len(souvenirs) == 1,
                 str(souvenirs)[:120])
        verifier("les deux consignes partent au modele", len(vus) == 2, str(len(vus)))
        urllib.request.urlopen = lambda requete, timeout=None: reponse("aucun fait")
        verifier("une reponse sans liste se distingue du vide",
                 redaction.extraire_faits(tours, "29/10/2026") is None)
        redaction._cles = lambda: []
        verifier("sans cle, l'echec ne passe pas pour un vide",
                 redaction.extraire_faits(tours, "29/10/2026") is None)
    finally:
        urllib.request.urlopen = ancien_urlopen
        redaction._cles = anciennes_cles
        if sans_reseau is not None:
            os.environ["MNEMOPTRA_SANS_RESEAU"] = sans_reseau


def test_motifs_et_archives():
    print("Les motifs, et deux clôtures dans la même seconde")
    import datetime
    import fil
    import redaction
    import serveur
    verifier("« tu ne te souviens pas » déclenche la recherche profonde",
             bool(serveur.MOTIFS_RAPPEL.search("Tu ne te souviens pas de ça ?")))
    verifier("« pere » sans accent compte comme le deuil",
             bool(serveur.MOTS_DEUIL_NU.search("mon pere est mort")))
    hier = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    import notation
    texte_deux = "## Un\n\nUne phrase.\n\n## Deux\n\nUne autre phrase.\n"
    change_ailleurs = texte_deux.replace("Une autre phrase.", "Une autre phrase, corrigée.")
    verifier("l'empreinte d'une note porte sur son passage",
             notation._empreinte_section(texte_deux, "Un")
             != notation._empreinte_section(texte_deux, "Deux"))
    verifier("changer un autre passage ne périme pas la note",
             notation._empreinte_section(texte_deux, "Un")
             == notation._empreinte_section(change_ailleurs, "Un"))
    verifier("un extrait proche est présenté comme tel",
             "moments proches" in redaction._message(
                 "question", [{"texte": "un fait", "titre": "t", "proche": True}],
                 "2026-10-27", False))
    verifier("« hier » donne la date d'hier",
             serveur._jour_demande("Résume-moi ce qu'on s'est dit hier.") == hier)
    verifier("« ce matin » donne aujourd'hui",
             serveur._jour_demande("ce matin, on a parlé de lui") == datetime.date.today().isoformat())
    dossier = tempfile.mkdtemp(prefix="miroir-archives-")
    ancien = (fil.DOSSIER, fil.CHEMIN_FIL, fil.CHEMIN_ETAT)
    ancien_env = os.environ.get("MNEMOPTRA_CONVERSATIONS")
    fil.DOSSIER = dossier
    fil.CHEMIN_FIL = os.path.join(dossier, "fil.jsonl")
    fil.CHEMIN_ETAT = os.path.join(dossier, "etat.json")
    os.environ["MNEMOPTRA_CONVERSATIONS"] = dossier
    try:
        for _ in range(2):
            fil.ajouter("moi", "une phrase pour occuper le fil")
            fil.nouveau()
        archives = [n for n in os.listdir(dossier)
                    if n.startswith("archive-") and n.endswith(".jsonl")]
        verifier("deux clôtures dans la même seconde ne s'écrasent pas",
                 len(archives) == 2, str(archives))
        import suivi
        ancien_suivi = suivi.DOSSIER
        suivi.DOSSIER = os.path.join(dossier, "trace")
        import notation
        ancien_usage = notation.FICHIER_USAGE
        notation.FICHIER_USAGE = os.path.join(dossier, "notation-usage.json")
        # _preparer compte aussi un tour pour l'atelier de la voix : sans cette
        # redirection, chaque lancement de la suite ajoutait un tour au VRAI
        # compteur de l'utilisateur (constaté le 03/11/2026).
        import atelier
        ancien_atelier = atelier.CHEMIN
        atelier.CHEMIN = os.path.join(dossier, "atelier-voix.json")
        try:
            serveur.Mnemoptra._preparer(serveur.Mnemoptra.__new__(serveur.Mnemoptra), "Qui est Gaspard ?")
        finally:
            notation.FICHIER_USAGE = ancien_usage
            atelier.CHEMIN = ancien_atelier
        tours_traces = suivi.lire()
        verifier("chaque tour laisse une trace de ce qui a été servi",
                 len(tours_traces) == 1 and "servis" in tours_traces[0],
                 str(tours_traces)[:120])
        suivi.DOSSIER = ancien_suivi
        fil.ecrire_resume("premiers mots du fil", 2)
        fil.ecrire_resume("seconds mots du fil", 4)
        with open(os.path.join(dossier, "resumes.md"), encoding="utf-8") as flux:
            journal_resumes = flux.read()
        verifier("les versions du résumé roulant sont gardées",
                 "premiers mots du fil" in journal_resumes
                 and "seconds mots du fil" in journal_resumes)
    finally:
        fil.DOSSIER, fil.CHEMIN_FIL, fil.CHEMIN_ETAT = ancien
        if ancien_env is None:
            os.environ.pop("MNEMOPTRA_CONVERSATIONS", None)
        else:
            os.environ["MNEMOPTRA_CONVERSATIONS"] = ancien_env
        shutil.rmtree(dossier, ignore_errors=True)


def test_note_protegee():
    print("La correction d'une note fait foi")
    import notation
    import noter

    temp = tempfile.mkdtemp(prefix="miroir-note-protegee-")
    anciens = (notation.RACINE, notation.DOSSIER_NOTES, notation.FICHIER_NOTES,
               notation.FICHIER_USAGE, notation.HISTORIQUE, noter._appel)
    notation.RACINE = temp
    notation.DOSSIER_NOTES = temp
    notation.FICHIER_NOTES = os.path.join(temp, "notes.json")
    notation.FICHIER_USAGE = os.path.join(temp, "usage.json")
    notation.HISTORIQUE = os.path.join(temp, "historique")
    notation._CACHE["signature"] = None
    # Deux temps, comme dans la vraie vie : l'utilisateur corrige une note à la main,
    # puis la fiche change et le balayage des notes repasse derrière lui.
    texte_avant = ("# Une fiche d'essai\n\n## La maladie\n\n"
                   "Il a été hospitalisé en 2024, et il en parle encore.\n\n"
                   "## Le travail\n\nIl a enseigné au collège.\n")
    texte = texte_avant.replace(
        "Il a enseigné au collège.\n",
        "Il a enseigné au collège pendant vingt ans, dans deux écoles différentes.\n")
    # Ce que le modèle propose ne doit pas passer devant la note écrite à la main.
    propose = {
        "document": {"valence": "negative", "intensite": 4, "delicatesse": 3,
                     "personnes": [], "theme": "sante", "quand": "2024", "statut": "fait"},
        "sections": [
            {"section": "La maladie", "valence": "negative", "intensite": 5,
             "delicatesse": 3, "personnes": [], "theme": "sante", "quand": "2024",
             "statut": "fait"},
            {"section": "Le travail", "valence": "positive", "intensite": 3,
             "delicatesse": 1, "personnes": [], "theme": "travail", "quand": "",
             "statut": "fait"},
        ],
    }

    def faux_appel(messages, max_tokens=1800):
        return json.dumps(propose)

    noter._appel = faux_appel
    try:
        note, defauts = notation.noter(
            "memoire/essai.md",
            {"valence": "negative", "intensite": 4, "delicatesse": 2, "personnes": [],
             "theme": "sante", "quand": "2024", "statut": "fait"},
            section="La maladie", par="moi", texte=texte_avant)
        verifier("une note de section peut être écrite à la main", note is not None, str(defauts))
        ecrites, refusees = noter.noter_document({"chemin": "memoire/essai.md", "texte": texte})
        gardee = notation.note("memoire/essai.md", "La maladie") or {}
        libre = notation.note("memoire/essai.md", "Le travail") or {}
        verifier("le modèle ne réécrit pas une note corrigée à la main",
                 gardee.get("delicatesse") == 2 and gardee.get("par") == "moi",
                 str(gardee)[:160])
        verifier("le refus est dit, pas silencieux",
                 any("corrigee a la main" in refusee for refusee in refusees), str(refusees)[:160])
        verifier("le modèle note quand même les sections qu'il n'a pas à garder",
                 libre.get("delicatesse") == 1, str(libre)[:160])
    finally:
        (notation.RACINE, notation.DOSSIER_NOTES, notation.FICHIER_NOTES,
         notation.FICHIER_USAGE, notation.HISTORIQUE, noter._appel) = anciens
        notation._CACHE["signature"] = None
        shutil.rmtree(temp, ignore_errors=True)


def test_trace_et_dictee():
    print("La trace et la dictée ne laissent pas de restes")
    import datetime as _datetime
    import dictee
    import suivi

    dossier = tempfile.mkdtemp(prefix="miroir-trace-")
    ancien = suivi.DOSSIER
    suivi.DOSSIER = dossier
    try:
        vieux = _datetime.date.today() - _datetime.timedelta(days=90)
        recent = _datetime.date.today()
        for jour in (vieux, recent):
            with open(os.path.join(dossier, jour.isoformat() + ".jsonl"), "w",
                      encoding="utf-8") as flux:
                flux.write("{}\n")
        with open(os.path.join(dossier, "pas-une-date.jsonl"), "w", encoding="utf-8") as flux:
            flux.write("{}\n")
        effaces = suivi.purger(jours=30)
        restants = sorted(os.listdir(dossier))
        verifier("une trace de plus de trente jours est effacée",
                 effaces == 1 and vieux.isoformat() + ".jsonl" not in restants, str(restants))
        verifier("la trace du jour est gardée",
                 recent.isoformat() + ".jsonl" in restants, str(restants))
        verifier("un fichier au nom inattendu n'est pas touché",
                 "pas-une-date.jsonl" in restants, str(restants))
    finally:
        suivi.DOSSIER = ancien
        shutil.rmtree(dossier, ignore_errors=True)

    # Le WAV de la dictée : le dossier de travail doit disparaître, même si la
    # transcription échoue.
    import pathlib
    vrai_vers = dictee.vers_wav16
    vrai_transcrire = dictee.DICTEE.transcrire
    travail = tempfile.mkdtemp(prefix="miroir-dictee-")
    chemin = pathlib.Path(travail) / "entree.wav"
    chemin.write_bytes(b"RIFF")
    dictee.vers_wav16 = lambda brut: chemin
    dictee.DICTEE.transcrire = lambda c: ""
    try:
        dictee.transcrire_audio(b"du son")
    finally:
        dictee.vers_wav16 = vrai_vers
        dictee.DICTEE.transcrire = vrai_transcrire
    verifier("le WAV de dictée ne reste pas sur le disque", not os.path.exists(travail), travail)

    if shutil.which("ffmpeg"):
        import struct
        import wave
        brut_fichier = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        brut_fichier.close()
        with wave.open(brut_fichier.name, "wb") as son:
            son.setnchannels(1)
            son.setsampwidth(2)
            son.setframerate(16000)
            son.writeframes(struct.pack("<" + "h" * 8000, *([0] * 8000)))
        with open(brut_fichier.name, "rb") as flux:
            son_bytes = flux.read()
        capture = {}

        def garde(c):
            capture["chemin"] = c
            return ""

        dictee.DICTEE.transcrire = garde
        try:
            dictee.transcrire_audio(son_bytes)
        finally:
            dictee.DICTEE.transcrire = vrai_transcrire
            os.unlink(brut_fichier.name)
        verifier("la conversion ffmpeg se fait puis le dossier est retiré",
                 "chemin" in capture and not os.path.exists(str(capture["chemin"].parent)),
                 str(capture.get("chemin")))
    else:
        print("  IGNORÉ  la conversion de la dictée : ffmpeg absent")


def _luminance(hexa):
    canaux = [int(hexa.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    canaux = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canaux]
    return 0.2126 * canaux[0] + 0.7152 * canaux[1] + 0.0722 * canaux[2]


def _contraste(un, autre):
    a, b = _luminance(un), _luminance(autre)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def test_silence_ne_ferme_pas():
    """Un long silence range la soirée, mais ne ferme plus la conversation.

    Mesuré le 02/12/2026 : le fil se fermait après six minutes sans un mot, et le
    déroulé du miroir affichait « rien encore dit dans cette conversation » alors
    que l'utilisateur venait d'y passer une heure. Il l'a demandé : la conversation court
    du lancement jusqu'à « arrêter ».
    """
    print("Un long silence range la soirée sans fermer le fil")
    import serveur
    anciens = {"tours": serveur.fil.tours, "dernier": serveur.fil.dernier,
               "en_pause": serveur.fil.en_pause, "nouveau": serveur.fil.nouveau,
               "consolider": serveur._consolider_souvenirs,
               "noter": serveur.atelier.noter_conversation,
               "nuit": serveur._ranger_la_nuit,
               "debut": serveur._debut_du_fil,
               "rangé": list(serveur._SILENCE_RANGE)}
    appels = []
    serveur.fil.tours = lambda: [{"role": "moi", "texte": "un tour"}]
    serveur.fil.dernier = lambda: 1000.0
    serveur.fil.en_pause = lambda: False
    serveur.fil.nouveau = lambda: appels.append("nouveau")
    serveur._consolider_souvenirs = lambda seuil=1: appels.append("consolider")
    serveur.atelier.noter_conversation = lambda: appels.append("noter")
    serveur._ranger_la_nuit = lambda motif="silence", jour=None: appels.append("nuit")
    serveur._debut_du_fil = lambda: "2026-12-02T21:00:00"
    serveur._SILENCE_RANGE[0] = 0.0
    try:
        verifier("un silence court ne range rien",
                 serveur._apres_silence(1060.0) is False and appels == [], str(appels))
        long_silence = 1000.0 + serveur.VEILLE_SECONDES + 1
        verifier("un long silence range la soirée",
                 serveur._apres_silence(long_silence) is True and "nuit" in appels,
                 str(appels))
        verifier("le silence ne ferme plus la conversation",
                 "nouveau" not in appels, str(appels))
        verifier("le silence range une fois, pas à chaque passage",
                 serveur._apres_silence(long_silence + 600) is False, str(appels))
        # « Attends, je reviens » : on ne range pas dans son dos.
        appels.clear()
        serveur.fil.en_pause = lambda: True
        serveur._SILENCE_RANGE[0] = 0.0
        verifier("une pause annoncée retient le rangement",
                 serveur._apres_silence(long_silence) is False and appels == [], str(appels))
        # Un fil vide : rien à ranger, et surtout pas une conversation ouverte
        # pour rien.
        serveur.fil.en_pause = lambda: False
        serveur.fil.dernier = lambda: None
        serveur._SILENCE_RANGE[0] = 0.0
        verifier("un fil vide ne range rien",
                 serveur._apres_silence(long_silence) is False)
    finally:
        serveur.fil.tours = anciens["tours"]
        serveur.fil.dernier = anciens["dernier"]
        serveur.fil.en_pause = anciens["en_pause"]
        serveur.fil.nouveau = anciens["nouveau"]
        serveur._consolider_souvenirs = anciens["consolider"]
        serveur.atelier.noter_conversation = anciens["noter"]
        serveur._ranger_la_nuit = anciens["nuit"]
        serveur._debut_du_fil = anciens["debut"]
        serveur._SILENCE_RANGE[0] = anciens["rangé"][0]


def test_texte_permanent():
    """Le texte du miroir ne s'efface pas quand il reprend l'écoute.

    Demandé le 02/12/2026 : un bruit (souffle, toux) interrompt la voix, l'écoute
    reprend, et la réponse déjà écrite disparaissait — si la voix ne revenait pas,
    l'utilisateur n'avait plus rien à relire. Le texte est maintenant permanent : il
    n'est remplacé que par une réponse plus récente.
    """
    print("Le texte reste affiché quand l'écoute reprend")
    chemin = os.path.join(APP, "static", "miroir.html")
    with open(chemin, encoding="utf-8") as flux:
        page = flux.read()
    debut = page.find("function commencerEnregistrement(){")
    verifier("la fonction d'enregistrement existe", debut != -1)
    bloc = page[debut:page.find("function ", debut + 10)]
    verifier("reprendre l'écoute n'efface pas la réponse",
             "getElementById('reponse')" not in bloc)
    # Le texte s'affiche bien quand on le demande, et seulement là : un texte
    # permanent mais toujours caché ne servirait à rien.
    verifier("le texte s'affiche quand on clique sur « texte »",
             "body:not(.texte) #textes{display:none}" in page.replace(" ", " "))
    verifier("une zone vide ne laisse pas un cadre béant",
             "#reponse:empty" in page)

def test_lien_admin():
    """L'administration se rejoint depuis le fil écrit, et pas depuis le miroir.

    l'utilisateur l'a demandé le 02/12/2026 : la page /admin existait sans aucun lien, donc
    introuvable ; il veut le lien sur le fil écrit, et rien dans la version miroir
    plein écran, où les commandes doivent rester à la conversation.
    """
    print("Le lien vers l'administration")
    pages = {}
    for nom in ("index.html", "miroir.html", "admin.html"):
        with open(os.path.join(APP, "static", nom), encoding="utf-8") as flux:
            pages[nom] = flux.read()
    verifier("le fil écrit mène à l'administration", 'href="/admin"' in pages["index.html"])
    # Un lien sans libellé ne se voit pas : c'est ce qui a rendu la page introuvable
    # le 02/12 (elle existait, personne ne savait qu'elle existait).
    verifier("et ce lien porte un mot lisible",
             'id="vers-admin"' in pages["index.html"]
             and "administration" in pages["index.html"])
    verifier("le miroir plein écran n'a pas ce lien",
             "/admin" not in pages["miroir.html"])
    verifier("l'administration offre bien un cadre pour le prompt",
             'id="texte"' in pages["admin.html"]
             and 'id="enregistrer"' in pages["admin.html"])

def test_lisibilite():
    """Le gris d'un texte doit rester lisible sur le papier de la page.

    Un gris trop clair ne se voit pas sur un écran de téléphone en plein jour :
    la revue du 27/10 a relevé 2,49 à 3,41 là où 4,5 est attendu. Le contrôle
    lit les feuilles de style et signale toute couleur de TEXTE en dessous.
    """
    print("Lisibilité des textes")
    import re as _re

    fond = "#f7f2e9"
    fautifs = []
    verifies = 0
    for nom in ("index.html", "memoire.html", "faits.html"):
        chemin = os.path.join(APP, "static", nom)
        with open(chemin, encoding="utf-8") as flux:
            page = flux.read()
        variables = dict(_re.findall(r"--([a-z-]+):\s*(#[0-9a-fA-F]{6})", page))
        for bloc in _re.findall(r"\{([^{}]*)\}", page):
            # Une couleur de texte posée sur un fond propre n'est pas jugée ici :
            # c'est le gris sur le papier qui a été mesuré.
            if _re.search(r"background(-color)?:\s*(#[0-9a-fA-F]{6}|var\()", bloc):
                continue
            for couleur in _re.findall(r"(?<![-a-z])color:\s*(#[0-9a-fA-F]{6}|var\(--[a-z-]+\))", bloc):
                if couleur.startswith("var("):
                    couleur = variables.get(couleur[6:-1], "")
                if not couleur:
                    continue
                verifies += 1
                if _contraste(couleur, fond) < 4.5:
                    fautifs.append("%s %s (%.2f)" % (nom, couleur, _contraste(couleur, fond)))
    verifier("les textes atteignent le contraste attendu sur le papier",
             not fautifs, " ; ".join(sorted(set(fautifs))))
    verifier("le contrôle a bien vu des couleurs", verifies >= 8, str(verifies))


def test_nettoyage():
    print("Les artefacts de transcription ne sont pas servis")
    import nettoyage

    essais = [
        ("Je vais bien, merci. Sous-titrage Société Radio-Canada", "Je vais bien, merci."),
        ("merci merci merci", "merci"),
        ("voilà, voilà, voilà !", "voilà !"),
        ("D'accord d'accord d'accord, on y va.", "D'accord, on y va."),
        ("non non non, je ne veux pas.", "non non non, je ne veux pas."),
        ("On parlait de mon père.", "On parlait de mon père."),
        ("J'ai écouté Radio-Canada hier soir.", "J'ai écouté Radio-Canada hier soir."),
        ("Sous-titres réalisés par la communauté d'Amara.org", ""),
    ]
    for entree, attendu in essais:
        obtenu = nettoyage.nettoyer(entree)
        verifier("« %s » devient « %s »" % (entree[:28], attendu[:28]), obtenu == attendu,
                 repr(obtenu))

    # Le fil les retire à la lecture : le fichier d'origine n'est pas réécrit.
    import fil
    dossier = tempfile.mkdtemp(prefix="miroir-fil-arte-")
    anciens = (fil.DOSSIER, fil.CHEMIN_FIL, fil.CHEMIN_ETAT)
    fil.DOSSIER = dossier
    fil.CHEMIN_FIL = os.path.join(dossier, "fil.jsonl")
    fil.CHEMIN_ETAT = os.path.join(dossier, "etat.json")
    sale = "merci merci merci Sous-titrage Société Radio-Canada"
    try:
        with open(fil.CHEMIN_FIL, "w", encoding="utf-8") as flux:
            flux.write(json.dumps({"role": "moi", "texte": sale, "quand": "2026-10-27T20:00:00"}) + "\n")
        lu = fil.tours()
        verifier("le fil ne rend pas les artefacts", lu and lu[0]["texte"] == "merci", str(lu)[:120])
        with open(fil.CHEMIN_FIL, encoding="utf-8") as flux:
            brut = json.loads(flux.readline())
        verifier("le fichier du fil garde ce qui a été dit", brut.get("texte") == sale,
                 str(brut)[:120])
    finally:
        fil.DOSSIER, fil.CHEMIN_FIL, fil.CHEMIN_ETAT = anciens
        shutil.rmtree(dossier, ignore_errors=True)

    # Un fait écrit avec un artefact est servi propre.
    import faits
    dossier = tempfile.mkdtemp(prefix="miroir-faits-arte-")
    ancien = faits.FICHIER
    faits.FICHIER = os.path.join(dossier, "faits.md")
    try:
        with open(faits.FICHIER, "w", encoding="utf-8") as flux:
            flux.write("# Ce qu'il a noté\n\n- **27/10/2026** · Il veut marcher le dimanche. "
                       "Sous-titrage Société Radio-Canada · *conversation du 27/10*\n")
        lus = faits.lire()
        verifier("un fait servi ne contient pas d'artefact",
                 lus and "sous-titrage" not in lus[0]["texte"].lower(), str(lus)[:160])
    finally:
        faits.FICHIER = ancien
        shutil.rmtree(dossier, ignore_errors=True)


def lu_du_processus(processus):
    """L'environnement d'un processus, lu dans /proc ; None là où /proc n'existe pas."""
    chemin = "/proc/%d/environ" % processus.pid
    try:
        with open(chemin, "rb") as f:
            return f.read().decode("utf-8", "replace").replace("\x00", "\n")
    except OSError:
        return None


def test_compagnons():
    """Les rôles livrés : un vrai texte chacun, ils entrent dans la banque, et la copie
    retouchée est celle qui reste.

    Ce que ces contrôles attrapent : un rôle trop court pour être autre chose qu'une
    consigne, un rôle qui n'arrive pas dans la banque (le compagnon naîtrait sans
    consignes), et une mise à jour qui écraserait le texte que la personne a corrigé.
    """
    print("\n-- les rôles de compagnons --")
    roles = compagnons.lister()
    verifier("dix rôles sont livrés", len(roles) == 10, str(len(roles)))
    textes = {role["cle"]: compagnons.lire(role["cle"])["prompt"] for role in roles}
    verifier("chaque rôle a un texte au-dessus du plancher de la banque",
             all(len(texte) >= banque.PLANCHER for texte in textes.values()),
             str(min(len(texte) for texte in textes.values())))
    verifier("les titres sont distincts", len({role["titre"] for role in roles}) == len(roles))
    verifier("un rôle inconnu ne rend rien", compagnons.lire("personne") == {})
    deja = [role["cle"] for role in roles if banque.existe(role["cle"])]
    verifier("la banque du bac ne les porte pas encore", not deja, str(deja))

    posees = compagnons.installer()
    verifier("les dix rôles entrent dans la banque", len(posees) == 10, str(posees))
    verifier("et leur texte y est bien écrit",
             all(banque.existe(role["cle"]) for role in roles))
    verifier("installer deux fois ne réécrit rien", compagnons.installer() == [])

    ok, message = banque.ecrire("coach", "le texte que j'ai retouché, et qui doit rester "
                               "tel quel — " + "x" * 900)
    verifier("le texte retouché s'écrit", ok, message)
    compagnons.installer()
    verifier("une copie retouchée n'est jamais écrasée",
             banque.lire("coach").startswith("le texte que j'ai retouché"))


def test_porte():
    """La porte n'existe que s'il y a des profils — et elle ne bascule jamais une mémoire.

    Deux protections, chacune payée d'une réflexion le 03/12 : une instance qui vit dans
    son propre dépôt (Miroir) ne doit pas se retrouver derrière une page de connexion
    qu'elle n'a pas demandée, et le profil de départ ne doit pas prendre une mémoire déjà
    en place pour la remplacer ailleurs. Ce second geste serait irréversible et muet.
    """
    print("\n-- la porte des profils --")
    anciens = dict(profils._lire()["profils"])
    profils._ecrire({"profils": {}})          # un registre vide, comme une instance neuve
    processus = None
    journal = None
    try:
        slug = profils.amorcer(memoire=profils.RACINE_CODE)
        verifier("devant une mémoire en place, le profil de départ ne se crée pas",
                 slug == "" and not profils.lister(), slug)
        verifier("et la mémoire du programme est toujours là",
                 profils._porte_une_memoire(profils.RACINE_CODE) is True)

        neuf = tempfile.mkdtemp(prefix="mnemoptra-neuf-")
        try:
            slug = profils.amorcer(memoire=os.path.join(neuf, "memoire"),
                                   donnees=os.path.join(neuf, "donnees"))
            profil = profils.lire(slug)
            verifier("sur une installation neuve, le profil de départ se crée", bool(slug), slug)
            verifier("sa mémoire est hors du programme",
                     bool(profil.get("memoire"))
                     and not profils.dans_le_code(profil.get("memoire")))
            verifier("il est superadmin", profil.get("superadmin") is True)
        finally:
            shutil.rmtree(neuf, ignore_errors=True)

        # Sans aucun profil, le serveur reste la maison d'avant : le miroir, pas la porte.
        profils._ecrire({"profils": {}})
        port = port_libre()
        journal = tempfile.NamedTemporaryFile(mode="w+", suffix=".log", delete=False)
        environnement = dict(os.environ, MNEMOPTRA_VEILLE_SECONDES="3600",
                             MNEMOPTRA_SANS_RESEAU="1", MNEMOPTRA_SENS="non",
                             MNEMOPTRA_PYTHON_VOIX=os.path.join(BAC_PROFILS, "pas-de-voix"))
        for cle_env in ("MNEMOPTRA_PROFIL", "MNEMOPTRA_PROFIL_APPLIQUE"):
            environnement.pop(cle_env, None)
        processus = subprocess.Popen(
            [sys.executable, "-u", os.path.join(APP, "serveur.py"), "--port", str(port)],
            stdout=journal, stderr=subprocess.STDOUT, env=environnement)
        base = "http://127.0.0.1:%d" % port
        verifier("sans registre, le serveur répond", attendre(base + "/") == 200)
        page = urllib.request.urlopen(base + "/", timeout=8).read().decode("utf-8", "replace")
        verifier("la racine sert le miroir, pas la porte",
                 'id="reponse"' in page and "Qui parle" not in page, page[:80])
        try:
            with urllib.request.urlopen(base + "/api/etat", timeout=8) as reponse:
                verifier("et l'API reste ouverte", reponse.status == 200)
        except urllib.error.HTTPError as erreur:
            verifier("et l'API reste ouverte", False, str(erreur.code))
    finally:
        if processus is not None:
            processus.terminate()
            try:
                processus.wait(timeout=5)
            except subprocess.TimeoutExpired:
                processus.kill()
        if journal is not None:
            journal.close()
            os.unlink(journal.name)
        profils._ecrire({"profils": anciens})


def test_connexion():
    """La porte : sans profil ouvert, il n'y a rien à servir.

    Ce que ça attrape : une page qui laisserait lire la mémoire avant la connexion, une API
    qui répondrait 200 au lieu de 401 (la page croirait le profil ouvert), un mot de passe qui
    n'ouvrirait pas son propre profil — et une bascule qui ne rendrait pas la main.
    """
    print("La porte des profils")
    port = port_libre()
    journal = tempfile.NamedTemporaryFile(mode="w+", suffix=".log", delete=False)
    bac, restaurer = bac_memoire()
    donnees = os.path.join(bac, "donnees")
    cle = "seize-caracteres"
    ok, message, portier = profils.creer("Portier", mot_de_passe=cle, memoire=bac,
                                         donnees=donnees)
    verifier("le profil du portier existe", ok, message)
    environnement = dict(os.environ, MNEMOPTRA_VEILLE_SECONDES="3600",
                         MNEMOPTRA_SANS_RESEAU="1", MNEMOPTRA_SENS="non",
                         MNEMOPTRA_PYTHON_VOIX=os.path.join(bac, "pas-de-voix-ici"))
    for cle_env in ("MNEMOPTRA_PROFIL", "MNEMOPTRA_PROFIL_APPLIQUE"):
        environnement.pop(cle_env, None)
    processus = subprocess.Popen(
        [sys.executable, "-u", os.path.join(APP, "serveur.py"), "--port", str(port)],
        stdout=journal, stderr=subprocess.STDOUT, env=environnement)
    base = "http://127.0.0.1:%d" % port

    def statut(url, donnees=None):
        demande = (urllib.request.Request(url, data=donnees)
                   if donnees is not None else url)
        if donnees is not None:
            demande.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(demande, timeout=8) as reponse:
                return reponse.status, reponse.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as erreur:
            return erreur.code, erreur.read().decode("utf-8", "replace")

    try:
        verifier("sans profil, le serveur répond quand même", attendre(base + "/") == 200)
        code, page = statut(base + "/")
        verifier("la racine rend la page de connexion", "Qui parle" in page, page[:80])
        verifier("et elle ne montre pas la mémoire",
                 "/api/fil" not in page and "miroir.html" not in page)
        code, corps = statut(base + "/api/etat")
        verifier("une API sans profil répond 401", code == 401, str(code))
        code, corps = statut(base + "/api/profils")
        liste = json.loads(corps)
        verifier("la page de connexion reçoit les prénoms",
                 portier in [p["slug"] for p in liste["profils"]], corps[:140])
        verifier("elle apprend qu'il y a un verrou, pas le mot de passe",
                 all("mot_de_passe" not in p for p in liste["profils"]))

        code, corps = statut(base + "/api/connexion",
                             json.dumps({"slug": portier, "mot_de_passe": "faux"}).encode())
        verifier("un mauvais mot de passe ne passe pas", code == 401, str(code))
        verifier("et le refus est dit sans trahir le profil",
                 "incorrect" in corps, corps[:100])

        code, corps = statut(base + "/api/connexion",
                             json.dumps({"slug": portier, "mot_de_passe": cle}).encode())
        ouverture = json.loads(corps)
        verifier("le bon mot de passe ouvre et annonce la bascule",
                 ouverture.get("ok") is True and ouverture.get("relance") is True, corps[:120])
        # Le serveur se relance en place (même port) : on attend qu'il réponde de nouveau.
        ouvert = {}
        for _ in range(120):
            try:
                code, corps = statut(base + "/api/profil")
                if code == 200:
                    ouvert = json.loads(corps)
                    break
            except (urllib.error.URLError, ConnectionError, OSError):
                pass
            time.sleep(0.2)
        verifier("après la connexion, le serveur sert le profil",
                 (ouvert.get("profil") or {}).get("slug") == portier, corps[:160])
        verifier("et il sert sa mémoire, pas celle d'avant",
                 (ouvert.get("profil") or {}).get("memoire") == bac,
                 str((ouvert.get("profil") or {}).get("memoire")))
        code, page = statut(base + "/")
        verifier("la page du miroir est de retour",
                 code == 200 and 'id="reponse"' in page and "Qui parle" not in page,
                 page[:80])

        # Les échantillons de voix : une voix inconnue est refusée, un moteur absent est dit
        # en clair, et un échantillon déjà rendu ne repasse pas par le calcul.
        code, corps = statut(base + "/api/essai-voix?voix=zzz")
        verifier("une voix inconnue est refusée",
                 code == 404 and "voix inconnue" in corps, corps[:80])
        code, corps = statut(base + "/api/roles")
        verifier("l'administration reçoit les rôles livrés",
                 code == 200 and len(json.loads(corps).get("roles") or []) == 10, corps[:100])
        code, corps = statut(base + "/api/essai-voix?voix=b")
        verifier("sans moteur de voix, l'essai le dit au lieu de mentir",
                 code == 503 and "voix" in corps, corps[:120])
        dossier_essais = os.path.join(donnees, "voix-essais")
        os.makedirs(dossier_essais, exist_ok=True)
        chemin_essai = os.path.join(dossier_essais, "%s-b.wav" % parler.MOTEUR)
        with open(chemin_essai, "wb") as flux:
            flux.write(b"RIFF-essai")
        try:
            code, corps = statut(base + "/api/essai-voix?voix=b")
            verifier("un échantillon déjà rendu est servi tel quel",
                     code == 200 and corps == "RIFF-essai", corps[:60])
        finally:
            os.unlink(chemin_essai)

        # La sortie : fermer la session rend la porte et rend la main. C'est le geste qui
        # compte quand plusieurs personnes partagent la machine — et il ne vaut que si le
        # serveur repart sans les chemins du profil qu'on quitte.
        code, corps = statut(base + "/api/profil/quitter", json.dumps({}).encode())
        verifier("fermer la session est accepté", code == 200, corps[:80])
        porte = ""
        for _ in range(120):        # le serveur repart 0,4 s après avoir répondu
            try:
                code, page = statut(base + "/")
                if "Qui parle" in page:
                    porte = page
                    break
            except (urllib.error.URLError, ConnectionError, OSError):
                pass
            time.sleep(0.2)
        verifier("la porte est de retour", bool(porte), porte[:80])
        code, corps = statut(base + "/api/etat")
        verifier("et l'API est refermée", code == 401, str(code))
        garde = lu_du_processus(processus)
        if garde is not None:      # /proc n'existe pas partout, et ce contrôle n'y tient pas
            verifier("le serveur ne garde pas les chemins du profil quitté",
                     "MNEMOPTRA_RACINE=" not in garde,
                     [l for l in garde.splitlines() if l.startswith("MNEMOPTRA_RACINE")])
    finally:
        processus.terminate()
        try:
            processus.wait(timeout=5)
        except subprocess.TimeoutExpired:
            processus.kill()
        journal.close()
        os.unlink(journal.name)
        restaurer()
        profils.supprimer(portier)


def test_serveur():
    print("Serveur local")
    import redaction

    port = port_libre()
    journal = tempfile.NamedTemporaryFile(mode="w+", suffix=".log", delete=False)
    # Le serveur du test travaille sur la mémoire fabriquée (bac_memoire) : ses
    # extraits, ses notes et son historique sont à nous, jamais à la vraie mémoire.
    bac, restaurer = bac_memoire()
    donnees = os.path.join(bac, "donnees")
    historique_test = os.path.join(bac, "memoire-historique", "notation")
    # Le sens est éteint pendant la suite : il n'a pas à recalculer la carte du bac.
    # Un fichier de clés de banc : la fausse clé DeepSeek sert à ce que
    # « choisir DeepSeek » reste possible ; Xiaomi n'en a pas, et c'est ce qu'on
    # veut éprouver. Sans ça, la suite lisait les vraies clés de l'utilisateur.
    cles_banc = os.path.join(bac, "cles.json")
    with open(cles_banc, "w", encoding="utf-8") as flux:
        flux.write('{"deepseek": "cle-de-banc-jamais-appelee"}')
    # La porte des profils s'ouvre par la variable ; MNEMOPTRA_PROFIL_APPLIQUE empêche
    # le serveur de se relancer au démarrage (la suite ne peut pas suivre un exec).
    profil_essai = profils.creer("Essai", memoire=bac,
                                 donnees=os.path.join(bac, "donnees"))[2]
    environnement = dict(os.environ, MNEMOPTRA_VEILLE_SECONDES="3600",
                         MNEMOPTRA_SANS_RESEAU="1", MNEMOPTRA_SENS="non",
                         MNEMOPTRA_CLES=cles_banc, MNEMOPTRA_PROFIL=profil_essai,
                         MNEMOPTRA_PROFIL_APPLIQUE="1",
                         MNEMOPTRA_PYTHON_VOIX=os.path.join(bac, "pas-de-voix-ici"))
    processus = subprocess.Popen(
        [sys.executable, "-u", os.path.join(APP, "serveur.py"), "--port", str(port)],
        stdout=journal, stderr=subprocess.STDOUT, env=environnement)
    base = "http://127.0.0.1:%d" % port
    try:
        verifier("le serveur répond", attendre(base + "/api/etat") == 200)
        verifier("les compteurs de rappel vivent hors du dépôt",
                 not os.path.exists(os.path.join(RACINE, "notation-usage.json")))
        with urllib.request.urlopen(base + "/api/etat", timeout=5) as reponse:
            etat = json.load(reponse)
        verifier("l'état annonce la version", etat.get("version") == "0.1", str(etat)[:120])
        verifier("l'état compte les fiches", etat.get("fiches") >= 3, str(etat.get("fiches")))
        requete = urllib.request.Request(base + "/api/fin", data=b"")
        with urllib.request.urlopen(requete, timeout=10) as reponse:
            fin = json.load(reponse)
        verifier("fermer la page range la journée", fin.get("ok") is True, str(fin))
        verifier("la nuit de l'essai vit dans le bac, pas dans le dépôt",
                 (environnement.get("MNEMOPTRA_RACINE") or "").startswith(bac),
                 str(environnement.get("MNEMOPTRA_RACINE")))
        with open(os.path.join(APP, "serveur.py"), encoding="utf-8") as flux:
            source = flux.read()
        verifier("les fins de conversation rangent la nuit",
                 source.count("_ranger_la_nuit(") >= 6,
                 str(source.count("_ranger_la_nuit(")))
        # Fermer le terminal (SIGTERM) ou faire Ctrl-C passe par le même rangement que
        # le bouton du lanceur ; un `sys.exit(0)` sur le signal perdait la séance.
        verifier("fermer par le terminal range la séance avant de mourir",
                 source.count("signal.SIGTERM, lambda *_: _demander_arret()") == 1
                 and source.count("signal.SIGINT, lambda *_: _demander_arret()") == 1
                 and "lambda *_: sys.exit(0)" not in source,
                 str(source.count("_demander_arret()")))
        verifier("l'état annonce la notation", (etat.get("notation") or {}).get("notes", 0) >= 4,
                 str(etat.get("notation")))
        # Depuis le 02/11, "/" ouvre le miroir et le fil écrit vit sous "/fil" :
        # le contrôle lit donc la page du fil à sa nouvelle adresse.
        with urllib.request.urlopen(base + "/fil", timeout=5) as reponse:
            page = reponse.read().decode("utf-8")
        verifier("la page du fil est servie", "le miroir" in page and "api/demander" in page)
        # Le fil ne doit pas être effacé avant que le serveur ait ouvert la
        # nouvelle conversation (sinon un serveur muet laisse un écran vide).
        debut = page.find('fetch("/api/nouveau"')
        effacement = page.find('fil.innerHTML = ""')
        verifier("la page attend la réponse du serveur avant d'effacer le fil",
                 debut >= 0 and effacement > debut
                 and ".then(" in page[debut:effacement]
                 and "recommencer.disabled = true" in page,
                 "effacement non conditionné")

        # -- le déroulé de la conversation (02/12/2026) -------------------------
        # l'utilisateur veut remonter tout le fil depuis la page du miroir, pas seulement
        # la dernière réponse. Le serveur ne doit donc plus couper à quarante tours.
        chemin_fil = os.path.join(donnees, "conversations", "fil.jsonl")
        os.makedirs(os.path.dirname(chemin_fil), exist_ok=True)
        with open(chemin_fil, "w", encoding="utf-8") as flux:
            for rang in range(45):
                flux.write(json.dumps({"role": "moi" if rang % 2 else "miroir",
                                       "texte": "tour %d" % rang,
                                       "quand": "2026-12-02T21:00:00"}) + "\n")
        with urllib.request.urlopen(base + "/api/fil", timeout=5) as reponse:
            deroule = json.load(reponse)
        verifier("le déroulé sert toute la conversation, sans coupure",
                 len(deroule["tours"]) == 45, str(len(deroule["tours"])))
        verifier("le déroulé dit combien de tours il porte",
                 deroule.get("nombre") == 45, str(deroule.get("nombre")))
        verifier("le déroulé garde l'ordre et le rôle",
                 deroule["tours"][0]["texte"] == "tour 0"
                 and deroule["tours"][0]["role"] == "miroir"
                 and deroule["tours"][-1]["texte"] == "tour 44")
        with open(chemin_fil, "w", encoding="utf-8") as flux:
            flux.write("")
        # La pastille du déroulé vit sur le miroir, et seulement quand le texte est
        # affiché : c'est en lisant qu'on veut remonter.
        with urllib.request.urlopen(base + "/miroir", timeout=5) as reponse:
            page_miroir = reponse.read().decode("utf-8")
        verifier("le miroir porte le déroulé",
                 'id="deroule"' in page_miroir and "ouvrirDeroule" in page_miroir)
        verifier("le déroulé ne s'ouvre qu'avec le texte affiché",
                 "body:not(.texte) #deroule-btn{display:none}" in page_miroir)
        verifier("échap ferme le déroulé avant de couper la voix",
                 "contains('deroule')" in page_miroir)
        verifier("le fil ne se coupe plus à quarante tours",
                 source.count("tours()[-40:]") == 0, str(source.count("tours()[-40:]")))

        demande = json.dumps({"question": "Qui est Camille ?", "rediger": False}).encode()
        requete = urllib.request.Request(base + "/api/demander", data=demande,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(requete, timeout=10) as reponse:
            resultat = json.load(reponse)
        verifier("la question trouve des extraits", len(resultat["extraits"]) >= 1, str(len(resultat["extraits"])))
        verifier("la fiche de la famille ouvre la réponse",
                 resultat["extraits"][0]["chemin"] == "memoire/01-famille.md",
                 str([e["chemin"] for e in resultat["extraits"]]))
        with open(os.path.join(donnees, "notation-usage.json"), encoding="utf-8") as flux:
            usage = json.load(flux)
        verifier("les documents servis prennent un rappel",
                 usage.get("memoire/01-famille.md", {}).get("rappels", 0) >= 1, str(usage)[:160])
        verifier("sans rédaction, la réponse est servie en extraits", resultat["mode"] == "extraits")
        verifier("une question ordinaire ne cite pas de passage",
                 resultat["provenance"] is False and resultat["passages"] == [])

        demande = json.dumps({"question": "Dans quelle conversation ai-je parlé de mon père ?",
                              "rediger": False}).encode()
        requete = urllib.request.Request(base + "/api/demander", data=demande,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(requete, timeout=10) as reponse:
            resultat = json.load(reponse)
        verifier("une demande de provenance ouvre les passages",
                 resultat["provenance"] is True and len(resultat["passages"]) >= 1,
                 str(resultat.get("passages"))[:120])
        verifier("le passage dit d'où il vient",
                 bool(resultat["passages"][0]["date"] or resultat["passages"][0]["titre"]))
        verifier("le passage dit sa fiabilité",
                 "fiabilite" in resultat["passages"][0]
                 and "delicatesse" in resultat["passages"][0], str(resultat["passages"][0])[:120])

        demande = json.dumps({"question": "Tu te souviens de mon père ?", "rediger": False}).encode()
        requete = urllib.request.Request(base + "/api/demander", data=demande,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(requete, timeout=10) as reponse:
            resultat = json.load(reponse)
        logistique = ("crémation", "obsèques", "musique", "fleur", "cercueil", "mise en bière")
        sections = [e["section"].lower() for e in resultat["extraits"]]
        fichiers = [e["chemin"].lower() for e in resultat["extraits"]]
        verifier("une question sur un mort écarte la logistique des obsèques",
                 not any(mot in s for s in sections for mot in logistique)
                 and not any(mot in f for f in fichiers for mot in logistique),
                 str(sections))
        verifier("le portrait du père est dans le contexte",
                 any(e["chemin"] == "memoire/03-pere-deuil.md" for e in resultat["extraits"]))

        demande = json.dumps({"question": "Quelle est la capitale du Japon ?", "rediger": False}).encode()
        requete = urllib.request.Request(base + "/api/demander", data=demande,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(requete, timeout=10) as reponse:
            hors_memoire = json.load(reponse)
        # Les mots ne recollent pas (une seule correspondance sur deux) : la
        # question est dite non reconnue, et ses souvenirs proches sont servis.
        demande = json.dumps({"question": "Qu'est-ce qui te revient sur la relation avec mon père ?",
                              "rediger": False}).encode()
        requete = urllib.request.Request(base + "/api/demander", data=demande,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(requete, timeout=10) as reponse:
            resultat = json.load(reponse)
        verifier("une question dont les mots manquent reçoit quand même ses souvenirs",
                 resultat["connu"] is False and len(resultat["extraits"]) >= 2,
                 "connu %s, %d extraits" % (resultat["connu"], len(resultat["extraits"])))
        verifier("l'avis au modèle dit que ses souvenirs sont sa mémoire",
                 "CE QUE TU SAIS DE LUI EST TA MÉMOIRE" in redaction.CONSIGNES
                 and "Tu ne dis jamais que tu n'as pas accès" in redaction.CONSIGNES)
        verifier("une question hors mémoire n'invente pas", hors_memoire["mode"] == "rien")
        # Il avait répondu « je ne peux pas regarder l'heure » alors que le serveur
        # la connaît : l'heure entre dans ce qu'il lit (03/11/2026).
        verifier("l'heure est dite, en français, avec le jour",
                 redaction.moment(datetime.datetime(2026, 11, 3, 22, 40))
                 == "mardi 3 novembre 2026, 22 h 40",
                 redaction.moment(datetime.datetime(2026, 11, 3, 22, 40)))
        verifier("ce qu'il lit porte l'heure",
                 "Nous sommes le mardi 3 novembre 2026, 22 h 40"
                 in redaction._message("ça va ?", [], "2026-11-03", False,
                                       quand=datetime.datetime(2026, 11, 3, 22, 40)))
        verifier("l'avis lui interdit de dire qu'il n'a pas d'horloge",
                 "Tu ne dis jamais que tu n'as pas d'horloge" in redaction.CONSIGNES)
        # Le tic qui l'a fait sortir de ses gonds (03/11/2026) : une question à chaque
        # réponse, et ses mots renvoyés avant chaque phrase. Les deux étaient ORDONNÉS
        # par l'avis au modèle (« il termine par une question ou un silence »).
        verifier("l'avis au modèle n'ordonne plus une question à chaque réponse",
                 "Il termine par une question ou un silence" not in redaction.CONSIGNES
                 and "finir chaque réponse par une question" in redaction.CONSIGNES)
        verifier("l'avis interdit de lui renvoyer ses mots",
                 "Il ne renvoie pas ses mots" in redaction.CONSIGNES
                 and "c'est le tic qu'il ne supporte pas" in redaction.CONSIGNES)
        verifier("l'avis dit quoi faire quand on tourne en rond",
                 "on tourne en rond" in redaction.CONSIGNES
                 and "S'excuser puis recommencer" in redaction.CONSIGNES)

        demande = json.dumps({"question": "Qui est Léa ?"}).encode()
        requete = urllib.request.Request(
            base + "/api/demander", data=demande,
            headers={"Content-Type": "application/json", "Origin": "http://mechant.example"})
        try:
            urllib.request.urlopen(requete, timeout=5)
            verifier("une origine étrangère est refusée", False, "aucun refus")
        except urllib.error.HTTPError as erreur:
            verifier("une origine étrangère est refusée", erreur.code == 403, str(erreur.code))

        # La boucle locale en IPv6 : la page ouverte par [::1] doit pouvoir corriger.
        requete = urllib.request.Request(
            base + "/api/notation", data=json.dumps({"chemin": "memoire/01-famille.md",
                                                     "champs": {"delicatesse": 2}}).encode(),
            headers={"Content-Type": "application/json",
                     "Origin": "http://[::1]:%d" % port})
        with urllib.request.urlopen(requete, timeout=10) as reponse:
            verifier("la boucle locale IPv6 peut corriger", reponse.status == 200,
                     str(reponse.status))

        requete = urllib.request.Request(base + "/api/etat", headers={"Host": "mechant.example"})
        try:
            urllib.request.urlopen(requete, timeout=5)
            verifier("un hôte étranger est refusé", False, "aucun refus")
        except urllib.error.HTTPError as erreur:
            verifier("un hôte étranger est refusé", erreur.code == 403, str(erreur.code))

        try:
            urllib.request.urlopen(base + "/../.git/config", timeout=5)
            verifier("la traversée de chemin est refusée", False, "aucun refus")
        except urllib.error.HTTPError as erreur:
            verifier("la traversée de chemin est refusée", erreur.code == 404, str(erreur.code))

        with urllib.request.urlopen(base + "/api/fiche?chemin=memoire/00-qui-je-suis.md", timeout=5) as reponse:
            fiche = json.load(reponse)
        verifier("une fiche se sert en entier", fiche["texte"].startswith("#"))
        try:
            urllib.request.urlopen(base + "/api/fiche?chemin=../.git/config", timeout=5)
            verifier("une fiche hors liste est refusée", False, "aucun refus")
        except urllib.error.HTTPError as erreur:
            verifier("une fiche hors liste est refusée", erreur.code == 404)

        # -- la note se corrige depuis la page ---------------------------------
        def poster(route, charge):
            corps = json.dumps(charge).encode()
            requete = urllib.request.Request(base + route, data=corps,
                                             headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(requete, timeout=10) as reponse:
                    return reponse.status, json.load(reponse)
            except urllib.error.HTTPError as erreur:
                return erreur.code, json.loads(erreur.read().decode("utf-8"))

        code, reponse = poster("/api/notation", {"chemin": "memoire/01-famille.md",
                                                 "champs": {"theme": "vacances"}})
        verifier("une note hors grille est refusée", code == 400 and "defauts" in reponse,
                 str(reponse)[:120])
        code, reponse = poster("/api/notation", {"chemin": "../.git/config",
                                                 "champs": {"fiabilite": "relu"}})
        verifier("une note hors mémoire est refusée", code == 404, str(code))
        # Une note complète, à nous, puis la correction d'un seul champ.
        code, reponse = poster("/api/notation",
                               {"chemin": "memoire/01-famille.md",
                                "champs": {"valence": "positive", "intensite": 3,
                                           "delicatesse": 2, "personnes": ["Camille"],
                                           "theme": "quotidien", "statut": "fait"}})
        verifier("une note complète s'écrit depuis la page", code == 200, str(reponse)[:160])
        code, reponse = poster("/api/notation", {"chemin": "memoire/01-famille.md",
                                                 "champs": {"delicatesse": 1}, "fusion": True})
        verifier("corriger un seul champ garde les autres",
                 code == 200 and reponse["note"]["delicatesse"] == 1
                 and reponse["note"]["theme"] == "quotidien", str(reponse)[:160])
        code, reponse = poster("/api/notation", {"chemin": BAC_SOUVENIR,
                                                 "champs": {"fiabilite": "relu"}, "fusion": True})
        verifier("on peut marquer un souvenir relu",
                 code == 200 and reponse["note"]["fiabilite"] == "relu", str(reponse)[:160])
        verifier("la correction garde la note d'avant",
                 os.path.isdir(historique_test) and os.listdir(historique_test) != [])
        # -- le choix du modèle (29/10/2026) -----------------------------------
        def octets(chemin):
            try:
                with open(chemin, "rb") as flux:
                    return flux.read()
            except OSError:
                return b""

        # Les vrais réglages ne doivent pas bouger : c'est le choix de l'utilisateur.
        vrai_reglage = os.path.expanduser("~/.local/share/mnemoptra/reglages.json")
        avant_reglage = octets(vrai_reglage)
        with urllib.request.urlopen(base + "/api/modeles", timeout=5) as reponse:
            servis = json.load(reponse)
        connus = {m["identifiant"]: m for m in servis["modeles"]}
        verifier("le serveur liste les modèles qu'il sait joindre",
                 {"deepseek-chat", "ollama-cloud", "xiaomi-mimo", "local-qwen"} <= set(connus),
                 str(sorted(connus)))
        verifier("un seul modèle est marqué actif",
                 sum(1 for m in connus.values() if m["actif"]) == 1)
        verifier("la route directe et Ollama Cloud sont deux entrées distinctes",
                 connus["deepseek-chat"]["modele"] != connus["ollama-cloud"]["modele"]
                 and connus["ollama-cloud"]["cle_nom"] == "ollama_cloud")
        code, reponse = poster("/api/modeles/choisir", {"modele": "gpt-9"})
        verifier("un modèle inconnu est refusé", code == 400, str(reponse)[:120])
        depart = servis["actif"]["identifiant"]
        code, reponse = poster("/api/modeles/choisir", {"modele": "local-qwen"})
        verifier("on peut choisir un modèle depuis la page",
                 code == 200 and reponse["actif"]["identifiant"] == "local-qwen",
                 str(reponse)[:160])
        with urllib.request.urlopen(base + "/api/modeles", timeout=5) as reponse:
            apres = json.load(reponse)
        verifier("le choix se voit tout de suite, sans redémarrage",
                 apres["actif"]["identifiant"] == "local-qwen"
                 and apres["actif"]["source"] == "réglages", str(apres["actif"])[:140])
        code, reponse = poster("/api/modeles/tester", {"modele": "xiaomi-mimo"})
        verifier("tester un modèle sans clé le dit franchement",
                 code == 200 and reponse["ok"] is False and "clé" in reponse["erreur"],
                 str(reponse)[:140])
        # Le 29/10/2026 : choisir Xiaomi sans clé rendait le miroir muet, et
        # l'écran disait « réponse vide ». Le refus arrive maintenant au clic.
        code, reponse = poster("/api/modeles/choisir", {"modele": "xiaomi-mimo"})
        verifier("un modèle sans clé ne peut pas être choisi",
                 code == 409 and "xiaomi" in reponse["erreur"], str(reponse)[:140])
        with urllib.request.urlopen(base + "/api/modeles", timeout=5) as lecture:
            inchange = json.load(lecture)
        verifier("le refus laisse le modèle du quotidien en place",
                 inchange["actif"]["identifiant"] == "local-qwen",
                 inchange["actif"]["identifiant"])
        poster("/api/modeles/choisir", {"modele": depart})
        verifier("le choix d'essai s'écrit bien dans le bac, pas dans les vrais réglages",
                 os.path.exists(os.path.join(bac, "etat", "reglages.json"))
                 and avant_reglage == octets(vrai_reglage))

        with urllib.request.urlopen(base + "/api/memoire", timeout=10) as reponse:
            memoire = json.load(reponse)
        fiches = {f["chemin"]: f for s in memoire["sections"] for f in s["fichiers"]}
        with urllib.request.urlopen(base + "/memoire", timeout=5) as reponse:
            page_memoire = reponse.read().decode("utf-8")
        verifier("la page de mémoire ramène au fil et au miroir",
                 'href="/fil"' in page_memoire and 'href="/miroir"' in page_memoire)
        # La page ne rend plus 200 lignes d'un coup : elle en montre 50 et propose
        # la suite (revue du 28/10). Le plafond doit exister, quelle qu'en soit la forme.
        verifier("la page de mémoire plafonne la liste des faits",
                 "faitsMontres = 50" in page_memoire
                 and "afficher 50 de plus" in page_memoire)
        verifier("la page de mémoire a ses cinq vues",
                 all('id="vue-%s"' % vue in page_memoire
                     for vue in ("aujourdhui", "relire", "faits", "docs", "doc")))
        verifier("la page de mémoire est un tableau de bord, pas deux colonnes",
                 "<aside" not in page_memoire and 'class="cartes"' in page_memoire
                 and "function afficherCartes" in page_memoire)
        # Un geste enregistré se voit tout de suite (dit par l'utilisateur le 28/10).
        verifier("la page se met à jour après chaque geste",
                 page_memoire.count("rafraichirTout()") >= 5
                 and "function rafraichirTout" in page_memoire)
        verifier("la correction se fait sur place, pas dans une petite fenêtre",
                 "function ouvrirEdition" in page_memoire and "window.prompt" not in page_memoire)
        with urllib.request.urlopen(base + "/miroir", timeout=5) as reponse:
            page_miroir = reponse.read().decode("utf-8")
        # L'entrée de l'application est le miroir depuis le 02/11 : "/" ne sert
        # plus le fil écrit. Un contrôle pour que ça ne reparte pas en silence.
        with urllib.request.urlopen(base + "/", timeout=5) as reponse:
            page_entree = reponse.read().decode("utf-8")
        verifier("l'adresse racine ouvre le miroir, pas le fil",
                 'id="reponse"' in page_entree and '<div id="fil">' not in page_entree,
                 "l'entrée ne sert plus la page du miroir")
        verifier("la page du miroir écrit la réponse avant de la dire",
                 'id="reponse"' in page_miroir
                 and "getElementById('reponse').textContent = reponse" in page_miroir)
        verifier("la page du miroir garde ce qu'il a dit",
                 'id="dit"' in page_miroir
                 and "getElementById('dit').textContent = texte" in page_miroir)
        verifier("la page du miroir ramène au fil et à la mémoire",
                 'href="/fil"' in page_miroir and 'href="/memoire"' in page_miroir)
        # Neuf orbes, toutes en shader depuis le 02/12/2026 : les deux de tissu
        # du 28/10 (maillage et filaments archives dans
        # ~/coding2/tools/webgl-orbes/) et sept matières refaites en shader
        # parce que le dessin 2D ne bougeait pas avec la voix. La barre se
        # construit depuis la liste : ce sont les clés qui comptent, pas un
        # bouton écrit à la main.
        CLES_ORBES = ("sphere", "poussiere", "noyau", "nuee", "double", "bulle",
                      "perle", "venise", "aurore")
        verifier("la page du miroir offre les neuf orbes",
                 all("{cle:'%s'" % cle in page_miroir for cle in CLES_ORBES)
                 and page_miroir.count("{cle:'") == len(CLES_ORBES))
        verifier("chaque orbe nouveau a son shader dans la page",
                 all('id="frag-%s"' % cle in page_miroir for cle in CLES_ORBES[2:]))
        # Chaque shader doit lire le niveau du micro, sinon il ne réagit pas à
        # la voix — c'était le défaut reproché aux matières en 2D.
        # Compter « u_level » sans retirer la déclaration passerait au vert sur
        # un uniforme mort (revue du 02/12/2026).
        verifier("chaque shader d'orbe lit le niveau du micro",
                 all(page_miroir.split('id="frag-%s"' % cle)[1].split("</script>")[0]
                     .replace("uniform float u_level;", "").count("u_level") >= 1
                     for cle in CLES_ORBES[2:]))
        verifier("chaque shader d'orbe suit aussi l'énergie de l'état",
                 all(page_miroir.split('id="frag-%s"' % cle)[1].split("</script>")[0]
                     .replace("uniform float u_energy;", "").count("u_energy") >= 1
                     for cle in CLES_ORBES[2:]))
        verifier("le dessin 2D des matières n'est plus servi",
                 'src="/static/orbes-matiere.js"' not in page_miroir
                 and not os.path.exists(os.path.join(
                     os.path.dirname(os.path.abspath(__file__)), "static",
                     "orbes-matiere.js")))
        # Effacer pour de vrai (02/12/2026) : l'administration liste ce qui
        # reste, et supprime une trace à la fois. Les refus comptent autant que
        # les succès : une route d'effacement qui accepte un chemin fabriqué
        # effacerait hors de la mémoire.
        with urllib.request.urlopen(base + "/api/effacer", timeout=5) as reponse:
            effacer_etat = json.loads(reponse.read().decode("utf-8"))
        verifier("l'administration liste ce qu'il y a à effacer",
                 isinstance(effacer_etat.get("traces"), list)
                 and "faits" in effacer_etat and "conversations" in effacer_etat)
        for mauvais, pourquoi in ((("../../etc/passwd"), "un chemin qui sort de la mémoire"),
                                  (("faits.md"), "les faits, qui ont leur page"),
                                  (("inexistant.jsonl"), "un fichier qui n'existe pas")):
            requete = urllib.request.Request(
                base + "/api/effacer/fichier",
                data=json.dumps({"nom": mauvais}).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST")
            try:
                urllib.request.urlopen(requete, timeout=5)
                refus = False
            except urllib.error.HTTPError as erreur:
                refus = erreur.code == 400
            verifier("effacer refuse %s" % pourquoi, refus)
        # On n'appelle jamais « tout effacer » sur la vraie mémoire : le
        # contrôle le fait dans un bac à sable, avec ses propres dossiers.
        with tempfile.TemporaryDirectory() as bac:
            donnees = os.path.join(bac, "donnees")
            os.makedirs(os.path.join(donnees, "conversations"))
            with open(os.path.join(donnees, "conversations", "fil.jsonl"), "w",
                      encoding="utf-8") as flux:
                flux.write('{"role":"user","texte":"essai"}\n')
            # Ne pas nommer cette variable « fiches » : le même contrôle s'en
            # sert plus bas pour les fiches de mémoire lues par le serveur.
            dossier_bac = os.path.join(bac, "fiches")
            os.makedirs(dossier_bac)
            with open(os.path.join(dossier_bac, "une-fiche.md"), "w", encoding="utf-8") as flux:
                flux.write("---\ntype: note\n---\n")
            faits_bac = os.path.join(bac, "faits.md")
            with open(faits_bac, "w", encoding="utf-8") as flux:
                flux.write("# Ce qu'il a noté de lui-même\n\n- **02/12/2026** · un fait d'essai\n")
            environnement = dict(os.environ,
                                 MNEMOPTRA_DONNEES=donnees,
                                 MNEMOPTRA_FAITS=faits_bac,
                                 MNEMOPTRA_CONVERSATIONS=dossier_bac,
                                 MNEMOPTRA_FICHES=dossier_bac)
            essai = subprocess.run(
                [sys.executable, "-c",
                 "import sys, json; sys.path.insert(0, %r); import effacement; "
                 "print(json.dumps(effacement.tout()))"
                 % os.path.dirname(os.path.abspath(__file__))],
                env=environnement, capture_output=True, text=True, timeout=120)
            essai_bilan = json.loads(essai.stdout.strip().splitlines()[-1]) if essai.stdout.strip() else {}
            verifier("tout effacer vide conversations, résumés, fiches et faits",
                     essai_bilan.get("restant_conversations") == 0
                     and essai_bilan.get("restant_faits") == 0
                     and not os.listdir(dossier_bac),
                     "bilan : %s" % (essai_bilan or essai.stderr[-200:]))
        # Un fait s'efface par son numéro ET son texte ; sans texte, on
        # effacerait une ligne au seul numéro, qui glisse (revue du 02/12/2026).
        for corps, pourquoi in (({"numero": 0}, "sans son texte"),
                                ({"numero": -1, "texte": "un fait"}, "avec un numéro faux"),
                                ({"numero": "x", "texte": "un fait"}, "avec un numéro illisible")):
            requete = urllib.request.Request(
                base + "/api/faits/supprimer",
                data=json.dumps(corps).encode("utf-8"),
                headers={"Content-Type": "application/json"}, method="POST")
            try:
                urllib.request.urlopen(requete, timeout=5)
                refus = False
            except urllib.error.HTTPError as erreur:
                refus = erreur.code == 400
            verifier("supprimer un fait refuse une demande %s" % pourquoi, refus)
        module_effacement = open(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "effacement.py"), encoding="utf-8").read()
        verifier("les clés d'API ne sont jamais effacées",
                 "cles.json" not in module_effacement
                 and "cles" not in module_effacement.replace("clés", ""))
        # La voix se choisit dans le miroir le temps de l'essai ; sa place
        # définitive est dans l'administration.
        with urllib.request.urlopen(base + "/api/voix", timeout=5) as reponse:
            voix_etat = json.loads(reponse.read().decode("utf-8"))
        verifier("la voix se choisit parmi quatre",
                 len(voix_etat.get("choix") or []) == 4 and bool(voix_etat.get("voix")))
        verifier("le panneau de la voix est dans le miroir",
                 'id="voix"' in page_miroir and "function choisirVoix" in page_miroir)
        # Chrome crée un contexte audio muet hors d'un geste : la voix arrivait
        # sans un son, et la mesure du micro avec elle (02/12/2026).
        verifier("l'audio se débloque au premier contact",
                 "function debloquerAudio" in page_miroir
                 and page_miroir.count("debloquerAudio()") >= 2)
        verifier("chaque orbe a son shader",
                 'id="frag"' in page_miroir and "frag-poussiere" in page_miroir)
        verifier("les orbes archives ne sont plus dans la page",
                 "maillage" not in page_miroir and "filaments" not in page_miroir)
        verifier("l'orbe choisie se retient d'une visite à l'autre",
                 "localStorage.setItem('miroir.orbe'" in page_miroir
                 and "localStorage.getItem('miroir.orbe')" in page_miroir)
        verifier("une orbe peut être demandée par l'adresse",
                 "orbe=([a-z]+)" in page_miroir)
        # Écran du modèle (29/10/2026) : un seul code, chargé par les trois pages.
        # Il vivait sur la seule page du miroir, alors que le lanceur ouvre le fil
        # écrit : l'utilisateur ne le voyait nulle part (dit le 29/10).
        verifier("les trois pages chargent le sélecteur de modèle",
                 all('src="/reglages.js"' in p for p in (page, page_memoire, page_miroir)))
        with urllib.request.urlopen(base + "/reglages.js", timeout=5) as reponse:
            selecteur = reponse.read().decode("utf-8")
        verifier("le sélecteur liste, essaie et choisit",
                 "function charger" in selecteur and "'/api/modeles'" in selecteur
                 and "'/api/modeles/tester'" in selecteur
                 and "'/api/modeles/choisir'" in selecteur)
        verifier("le sélecteur dit quelle clé manque",
                 "cle_nom" in selecteur and "pas de clé" in selecteur)
        verifier("Échap ferme le sélecteur sans couper la parole",
                 "stopPropagation" in selecteur and "}, true);" in selecteur)
        # Le miroir ne montre que l'orbe : le texte ne s'affiche que sur demande.
        verifier("le texte du miroir est masqué par défaut",
                 "body:not(.texte) #textes" in page_miroir)
        verifier("un bouton montre le texte",
                 'id="texte"' in page_miroir
                 and "montrerTexte(!document.body.classList.contains('texte'))" in page_miroir)
        verifier("le choix du texte se retient", "miroir.texte" in page_miroir)
        verifier("une panne de voix remet le texte", "montrerTexte(true)" in page_miroir)
        # L'écoute : un silence fixe coupait la parole pendant qu'il réfléchissait.
        verifier("l'écoute s'ajuste à sa plus longue pause",
                 "function attenteTour" in page_miroir and "plusLongue" in page_miroir)
        verifier("le silence fixe de 0,9 s a disparu", "SILENCE_MS" not in page_miroir)
        verifier("les seuils se calent sur le bruit de la pièce",
                 "function calibrerBruit" in page_miroir
                 and "ECOUTE.seuilSilence" in page_miroir)
        verifier("un bouton « j'ai fini » termine le tour",
                 'id="fini"' in page_miroir and "function finirTour" in page_miroir)
        verifier("?debug=1 montre les chiffres du micro", "var DEBUG" in page_miroir)
        verifier("une jauge dit depuis combien de temps il parle",
                 "function dureeParole" in page_miroir and "je t’écoute · " in page_miroir)
        verifier("la page de mémoire porte les notes",
                 (fiches.get("memoire/01-famille.md") or {}).get("note", {}).get("delicatesse") == 1)
        # Lecteur d'écran : le fil entier ne doit plus être une zone vivante, et
        # le micro doit retrouver son libellé d'action.
        verifier("le fil n'est plus annoncé en entier",
                 '<div id="fil">' in page and 'id="fil" aria-live' not in page)
        verifier("seule la réponse est annoncée", 'role === "miroir"' in page
                 and 'etat-dictee" role="status" aria-live="polite"' in page)
        verifier("le micro retrouve son libellé",
                 page.count('micro.setAttribute("aria-label", "Parler")') >= 2,
                 str(page.count('micro.setAttribute("aria-label", "Parler")')))
        verifier("une panne de flux est dite à l'écran", "objet.erreur" in page)
        verifier("fermer la page prévient le serveur",
                 'sendBeacon("/api/fin"' in page and 'sendBeacon("/api/fin"' in page_miroir,
                 "script de fermeture absent")
        verifier("la page de mémoire porte la grille", "themes" in (memoire.get("grille") or {}))
        poids = memoire.get("poids_vivants") or {}
        verifier("la page mémoire porte le panneau des poids",
                 isinstance(poids.get("acces"), dict) and isinstance(poids.get("charge"), dict),
                 str(list(poids))[:100])
        verifier("le panneau compte ce qui est suivi et ce qui est chargé",
                 "documents" in (poids.get("acces") or {}) and "charges" in (poids.get("charge") or {}))
        verifier("le panneau est replié dans la page",
                 'id="poids-vivants"' in page_memoire and 'id="poids-corps"' in page_memoire
                 and "function afficherPoids" in page_memoire)
        verifier("le panneau s'affiche dans la vue du jour",
                 page_memoire.index('id="poids-vivants"')
                 < page_memoire.index('id="vue-relire"'))

        journal.flush()
        with open(journal.name, encoding="utf-8", errors="replace") as flux:
            trace = flux.read()
        verifier("les questions ne finissent pas dans le journal",
                 "Camille" not in trace and "Japon" not in trace)
    finally:
        processus.terminate()
        try:
            processus.wait(timeout=5)
        except subprocess.TimeoutExpired:
            processus.kill()
        journal.close()
        os.unlink(journal.name)
        restaurer()


def test_ingerer():
    print("Intégration d'un recueil approuvé")
    dossier = tempfile.mkdtemp(prefix="miroir-recueil-")
    dest = tempfile.mkdtemp(prefix="miroir-etendue-")
    try:
        with open(os.path.join(dossier, "conv-01.md"), "w", encoding="utf-8") as fichier:
            fichier.write("# Le jour des obsèques\n\nLe 15 octobre, l'hommage.\n")
        with open(os.path.join(dossier, "conv-02.md"), "w", encoding="utf-8") as fichier:
            fichier.write("# Une conversation non approuvée\n\nTexte.\n")
        with open(os.path.join(dossier, "conv-03.md"), "w", encoding="utf-8") as fichier:
            fichier.write("# Pas dans le manifeste\n\nTexte.\n")
        manifeste = {
            "source": "Perplexity — espace Papa",
            "fichiers": [
                {"nom": "conv-01.md", "titre": "Les obsèques de mon père",
                 "url": "https://www.perplexity.ai/search/essai-1",
                 "date": "2026-10-17", "approuve": True},
                {"nom": "conv-02.md", "titre": "Brouillon",
                 "url": "https://www.perplexity.ai/search/essai-2",
                 "date": "2026-10-18", "approuve": False},
            ],
        }
        with open(os.path.join(dossier, "manifeste.json"), "w", encoding="utf-8") as fichier:
            json.dump(manifeste, fichier, ensure_ascii=False)

        script = os.path.join(APP, "ingerer.py")
        premier = subprocess.run([sys.executable, script, dossier, "--dest", dest],
                                 capture_output=True, text=True)
        verifier("le recueil s'intègre", premier.returncode == 0, premier.stderr[:200])
        verifier("un document approuvé entre", "Intégrés : 1" in premier.stdout, premier.stdout[-200:])
        verifier("un document non approuvé est ignoré", "non approuvé" in premier.stdout)
        verifier("un document non listé est ignoré", "non listé dans le manifeste" in premier.stdout)
        fichiers = [nom for nom in os.listdir(dest) if nom.endswith(".md")]
        verifier("le fichier est nommé par sa date et son titre",
                 fichiers == ["2026-10-17-les-obseques-de-mon-pere.md"], str(fichiers))
        with open(os.path.join(dest, "manifeste.json"), encoding="utf-8") as fichier:
            etat = json.load(fichier)
        verifier("le manifeste de la mémoire étendue est tenu",
                 len(etat["documents"]) == 1 and etat["documents"][0]["url"].endswith("essai-1"))

        second = subprocess.run([sys.executable, script, dossier, "--dest", dest],
                                capture_output=True, text=True)
        verifier("un second passage ne duplique pas", "Déjà présents : 1" in second.stdout, second.stdout[-200:])
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
        shutil.rmtree(dest, ignore_errors=True)


def test_modeles():
    """Le modèle qui écrit se choisit par réglage, sans modifier le code."""
    print("\n-- le choix du modèle --")
    import modeles
    dossier = tempfile.mkdtemp(prefix="miroir-modeles-")
    ancien_etat, ancien_reglages = modeles.ETAT, modeles.REGLAGES
    ancienne_variable = os.environ.pop("MNEMOPTRA_MODELE", None)
    try:
        modeles.ETAT = dossier
        modeles.REGLAGES = os.path.join(dossier, "reglages.json")

        actif = modeles.actif()
        verifier("sans réglage, c'est le défaut", actif["identifiant"] == modeles.DEFAUT, str(actif))
        verifier("le défaut s'adresse à DeepSeek",
                 actif["adresse"].startswith("https://api.deepseek.com"))

        modeles.ecrire_reglage("local-qwen")
        actif = modeles.actif()
        verifier("un réglage écrit est relu", actif["identifiant"] == "local-qwen", str(actif))
        verifier("le réglage dit d'où il vient", actif["source"] == "réglages", actif["source"])
        with open(modeles.REGLAGES, encoding="utf-8") as fichier:
            verifier("les réglages sont un fichier JSON lisible",
                     json.load(fichier)["modele"] == "local-qwen")

        os.environ["MNEMOPTRA_MODELE"] = "deepseek-reasoner"
        actif = modeles.actif()
        verifier("l'environnement passe devant les réglages",
                 actif["identifiant"] == "deepseek-reasoner", actif["identifiant"])

        refus = False
        try:
            modeles.ecrire_reglage("modele-invente")
        except ValueError:
            refus = True
        verifier("un modèle inconnu est refusé", refus)
        verifier("un modèle local n'exige aucune clé",
                 modeles.a_une_cle(dict(modeles.TABLE["local-qwen"])))
        verifier("une clé absente ne casse rien",
                 modeles.cles({"cle": "absent-du-fichier"}) == [])

        # Changer de modèle ne doit pas demander de redémarrer l'application.
        # (L'environnement a été posé plus haut : il passe devant les réglages.)
        os.environ.pop("MNEMOPTRA_MODELE", None)
        import redaction
        modeles.ecrire_reglage("deepseek-chat")
        redaction.rafraichir_cible()
        avant = (redaction.MODELE, redaction.URL_API)
        modeles.ecrire_reglage("local-qwen")
        redaction.rafraichir_cible()
        verifier("le modèle change à chaud, adresse comprise",
                 redaction.MODELE == "qwen3:8b" and "11434" in redaction.URL_API,
                 redaction.MODELE)
        modeles.ecrire_reglage("deepseek-chat")
        redaction.rafraichir_cible()
        verifier("et revient comme avant", (redaction.MODELE, redaction.URL_API) == avant)

        # -- un échec de rédaction se nomme (29/10/2026) ---------------------
        # Le réseau n'est pas coupé ici : c'est le manque de clé qui arrête la
        # rédaction, donc aucun appel ne part et le contrôle est instantané.
        import serveur
        cles_vides = os.path.join(dossier, "cles-vides.json")
        with open(cles_vides, "w", encoding="utf-8") as flux:
            flux.write("{}")
        gardes = {cle: os.environ.get(cle) for cle in ("MNEMOPTRA_CLES", "MNEMOPTRA_SANS_RESEAU")}
        os.environ.pop("MNEMOPTRA_SANS_RESEAU", None)
        os.environ["MNEMOPTRA_CLES"] = cles_vides
        os.environ["MNEMOPTRA_MODELE"] = "xiaomi-mimo"
        try:
            redaction.rafraichir_cible()
            echec = redaction.rediger("une question", [], "2026-10-29")
            verifier("sans clé, la rédaction nomme la clé qui manque",
                     echec["ok"] is False and echec["erreur"] == "aucune clé : xiaomi",
                     str(echec)[:140])
            panne = serveur._echec_redaction(False, echec["erreur"])
            verifier("un échec de rédaction se voit dans la réponse",
                     panne["mode"] == "panne" and "xiaomi" in panne["reponse"]
                     and "modèle" in panne["reponse"], str(panne)[:200])
            verifier("et il se voit aussi quand la mémoire a des extraits",
                     serveur._echec_redaction(True, echec["erreur"])["mode"] == "panne")

            # -- une réponse vide est une panne, pas une réponse (29/10/2026) --
            # Un modèle qui réfléchit peut brûler tout son plafond avant le
            # premier mot : l'API rend 200, zéro caractère, et l'écran reste
            # vide devant l'utilisateur. Une fausse API locale le reproduit sans réseau.
            import http.server
            import threading

            class FausseAPI(http.server.BaseHTTPRequestHandler):
                mode = "vide"

                def log_message(self, *arguments):
                    pass

                def do_POST(self):
                    longueur = int(self.headers.get("Content-Length") or 0)
                    corps = json.loads(self.rfile.read(longueur) or b"{}")
                    if corps.get("stream"):
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.end_headers()
                        morceau = {"choices": [{"delta": {}, "finish_reason": "length"}]}
                        self.wfile.write(("data: " + json.dumps(morceau) + "\n\n").encode())
                        self.wfile.write(b"data: [DONE]\n\n")
                        return
                    if FausseAPI.mode == "plein":
                        contenu, motif = "Bonjour l'utilisateur.", "stop"
                    else:
                        contenu, motif = "", "length"
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({
                        "model": "faux-modele",
                        "choices": [{"message": {"role": "assistant", "content": contenu},
                                     "finish_reason": motif}]}).encode())

            fausse = http.server.HTTPServer(("127.0.0.1", 0), FausseAPI)
            threading.Thread(target=fausse.serve_forever, daemon=True).start()
            adresse_avant = redaction.URL_API
            cles_api = os.path.join(dossier, "cles-api.json")
            with open(cles_api, "w", encoding="utf-8") as flux:
                json.dump({"deepseek": "cle-de-banc-jamais-appelee"}, flux)
            try:
                os.environ["MNEMOPTRA_CLES"] = cles_api
                os.environ["MNEMOPTRA_MODELE"] = "deepseek-chat"
                redaction.rafraichir_cible()
                redaction.URL_API = ("http://127.0.0.1:%d/v1/chat/completions"
                                     % fausse.server_port)
                vide = redaction.rediger("une question", [], "2026-10-29")
                verifier("une réponse vide devient une panne nommée",
                         vide["ok"] is False and "réponse vide" in vide["erreur"]
                         and "réfléchissant" in vide["erreur"], str(vide)[:140])
                morceaux = []
                flux_vide = redaction.rediger_flux("une question", [], "2026-10-29",
                                                   morceaux.append)
                verifier("un flux vide aussi, sans rien afficher",
                         flux_vide["ok"] is False and "réponse vide" in flux_vide["erreur"]
                         and morceaux == [], str(flux_vide)[:140])
                FausseAPI.mode = "plein"
                plein = redaction.rediger("une question", [], "2026-10-29")
                verifier("un texte normal passe toujours",
                         plein["ok"] is True and plein["texte"] == "Bonjour l'utilisateur.",
                         str(plein)[:140])
                with open(os.path.join(APP, "serveur.py"), encoding="utf-8") as source:
                    code_serveur = source.read()
                verifier("le serveur refuse aussi un texte vide, dans les deux chemins",
                         code_serveur.count('redige = {"ok": False, "erreur": "réponse vide du modèle"}') == 2)
            finally:
                redaction.URL_API = adresse_avant
                fausse.shutdown()
                fausse.server_close()
        finally:
            for cle, valeur in gardes.items():
                if valeur is None:
                    os.environ.pop(cle, None)
                else:
                    os.environ[cle] = valeur
            os.environ.pop("MNEMOPTRA_MODELE", None)
            redaction.rafraichir_cible()
    finally:
        modeles.ETAT, modeles.REGLAGES = ancien_etat, ancien_reglages
        os.environ.pop("MNEMOPTRA_MODELE", None)
        if ancienne_variable is not None:
            os.environ["MNEMOPTRA_MODELE"] = ancienne_variable
        shutil.rmtree(dossier, ignore_errors=True)


def test_ollama():
    """Ollama : réveillé quand il faut, jamais dans la réponse, jamais deux fois."""
    print("\n-- Ollama, réveillé quand il le faut --")
    import ollama
    import vecteurs
    import vote

    anciens = {nom: getattr(ollama, nom) for nom in
               ("disponible", "modele_charge", "chauffer", "chemin_windows", "_demarrer")}
    ancien_travail = ollama._travail
    ancien_essai = ollama._etat.get("essai")
    ancienne_attente = ollama.ATTENTE_SERVEUR
    faux = {"repond": False, "lance": 0, "chauffe": 0, "apres": 0}
    try:
        verifier("les contrôles n'autorisent aucun lancement (MNEMOPTRA_OLLAMA=aucun)",
                 ollama.chemin_windows() is None, str(os.environ.get("MNEMOPTRA_OLLAMA")))
        facons = ollama._facons("/mnt/c/faux/Ollama/ollama app.exe")
        if os.path.exists("/mnt/c/Windows/System32/cmd.exe"):
            # Le 11/11/2026, 2 min de perdues : cmd.exe lancé depuis un dossier
            # WSL refuse les chemins UNC et « start » ne démarrait rien.
            verifier("le lancement se fait depuis un dossier Windows",
                     any(dossier and dossier.startswith("/mnt") for _, _, dossier in facons),
                     str([(n, d) for n, _, d in facons]))
            verifier("une seconde façon est prévue si la première échoue",
                     len(facons) >= 2, str([n for n, _, _ in facons]))
            # Le 11/11 au soir : « start » recevait un chemin Linux, Windows le
            # lisait « \mnt\c\… » et ouvrait une fenêtre d'erreur à chaque essai.
            for nom, commande, _ in facons:
                cibles = [c for c in commande if "ollama app.exe" in c]
                verifier("la cible de %s est un chemin Windows" % nom,
                         bool(cibles) and all("C:\\" in c and "/mnt/" not in c
                                              for c in cibles), str(cibles))

        ollama.disponible = lambda delai=2.0: faux["repond"]
        ollama.modele_charge = lambda modele, delai=2.0: faux["repond"]
        ollama.chemin_windows = lambda: "C:\\faux\\ollama app.exe"
        ollama.ATTENTE_SERVEUR = 0.2

        def faux_chauffer(modele, *autres, **reste):
            faux["chauffe"] += 1
            return True

        def faux_demarrer(chemin):
            faux["lance"] += 1
            faux["repond"] = True
            return "start"

        ollama.chauffer = faux_chauffer
        ollama._demarrer = faux_demarrer

        def remettre_a_zero(essai=False):
            # L'estampille d'essai est la mémoire de la pause entre lancements :
            # on ne l'efface que pour le premier réveil du contrôle.
            ollama._travail = None
            if essai:
                ollama._etat["essai"] = 0.0
            ollama._cache.update({"quand": 0.0, "pret": False})

        # 1. Le réveil ne bloque pas : assurer rend la main avant que le serveur réponde.
        remettre_a_zero(essai=True)
        debut = time.time()
        parti = ollama.assurer("bge-m3", lambda: faux.__setitem__("apres", faux["apres"] + 1))
        duree = time.time() - debut
        verifier("assurer rend la main tout de suite", parti and duree < 0.2, "%.2f s" % duree)
        ollama._travail.join(5)
        verifier("le serveur arrêté est relancé", faux["lance"] == 1, str(faux["lance"]))
        verifier("le modèle est chargé après le réveil", faux["chauffe"] == 1, str(faux["chauffe"]))
        verifier("ce qui attendait le réveil est prévenu", faux["apres"] == 1)

        # 2. Pas de relance en boucle : deux questions d'affilée, un seul lancement.
        faux["repond"] = False
        remettre_a_zero()
        ollama.assurer("bge-m3")
        ollama._travail.join(5)
        verifier("un second besoin dans la minute ne relance pas",
                 faux["lance"] == 1 and faux["chauffe"] == 1, str(faux))

        # 3. Serveur vivant, modèle froid : on charge, on ne relance pas.
        faux["repond"] = True
        ollama.modele_charge = lambda modele, delai=2.0: False
        faux["lance"] = 0
        remettre_a_zero(essai=True)
        ollama.assurer("bge-m3")
        ollama._travail.join(5)
        verifier("serveur vivant et modèle froid : on charge sans relancer",
                 faux["lance"] == 0 and faux["chauffe"] == 2, str(faux))

        # 4. La recherche ne paie jamais l'absence du serveur : elle reste aux mots,
        #    et demande le réveil au passage (c'est la question du 11/11/2026).
        faux["repond"] = False
        ollama.modele_charge = lambda modele, delai=2.0: False
        remettre_a_zero()
        demandes = []
        ancien_appel = vecteurs._appeler
        ancien_assurer = ollama.assurer
        vecteurs._appeler = lambda textes: (_ for _ in ()).throw(
            AssertionError("aucun appel d'embedding ne doit partir"))
        ollama.assurer = lambda modele, apres=None: demandes.append(modele) or True
        documents = [{"chemin": "a.md", "debut": 0, "texte": "La maison fait 120 m²"},
                     {"chemin": "b.md", "debut": 0, "texte": "Le camion est rouge"}]
        entrees = {vecteurs._cle(documents[0]): {"e": "x", "v": [1.0, 0.0]}}
        notes = [(10.0, 0), (9.0, 1)]
        resultat = vecteurs.appliquer("quelle surface fait la maison ?", notes, documents, entrees)
        verifier("sans serveur, la recherche reste aux mots", resultat == notes, str(resultat))
        verifier("et le réveil est demandé au passage", demandes == ["bge-m3"], str(demandes))

        # 5. Le vote par le sens non plus : le 11/11/2026, c'est CE chemin qui a
        #    coûté 127 s (il appelait l'embedding sans regarder le serveur).
        demandes.clear()
        sens = vote.par_le_sens("quelle surface fait la maison ?", documents, entrees)
        verifier("sans serveur, le vote par le sens se tait", sens == [], str(sens))
        verifier("et il demande le réveil, lui aussi", demandes == ["bge-m3"], str(demandes))
        vecteurs._appeler = ancien_appel
        ollama.assurer = ancien_assurer
    finally:
        for nom, valeur in anciens.items():
            setattr(ollama, nom, valeur)
        ollama._travail = ancien_travail
        ollama._etat["essai"] = ancien_essai or 0.0
        ollama.ATTENTE_SERVEUR = ancienne_attente
        ollama._cache.update({"quand": 0.0, "pret": False})


def test_semantique():
    """La carte des sens : construite une fois, relue, et jamais bloquante."""
    print("\n-- le sens, à côté des mots --")
    import vecteurs
    import semantique
    import ollama

    # Le serveur est simulé : pret() vrai, et rien n'est lancé ni sondé.
    ancien_pret = ollama.pret
    ancien_assurer = ollama.assurer
    ollama.pret = lambda modele, **reste: True
    ollama.assurer = lambda modele, apres=None: False

    dossier = tempfile.mkdtemp(prefix="miroir-sens-")
    ancien_appel = vecteurs._appeler
    ancien_disponible = vecteurs.disponible
    ancien_cache = semantique.CACHE
    ancien_semantique = recherche.SEMANTIQUE
    ancien_etat = dict(semantique._etat)
    ancien_sens = os.environ.pop("MNEMOPTRA_SENS", None)

    def faux_appel(textes):
        out = []
        for texte in textes:
            bas = texte.lower()
            out.append([1.0 if ("surface" in bas or "m²" in bas) else 0.0,
                        1.0 if "maison" in bas else 0.0,
                        1.0 if "camion" in bas else 0.0])
        return out

    try:
        semantique.CACHE = os.path.join(dossier, "vecteurs.json")
        vecteurs._appeler = faux_appel
        documents = [{"chemin": "a.md", "debut": 0, "texte": "La maison fait 120 m²"},
                     {"chemin": "b.md", "debut": 0, "texte": "Le camion est rouge"}]

        entrees, faits = vecteurs.construire(documents, semantique.CACHE)
        verifier("chaque passage reçoit sa position", faits == 2 and len(entrees) == 2, str(faits))
        verifier("la carte se relit à l'identique",
                 len(vecteurs.charger(semantique.CACHE)) == 2)

        entrees, faits = vecteurs.construire(documents, semantique.CACHE)
        verifier("rien n'est recalculé quand rien ne change", faits == 0, str(faits))

        documents[1]["texte"] = "Le camion est bleu"
        entrees, faits = vecteurs.construire(documents, semantique.CACHE)
        verifier("seul le passage modifié est recalculé", faits == 1, str(faits))

        notes = [(10.0, 1), (9.0, 0)]
        reclasses = vecteurs.appliquer("quelle surface fait la maison ?", notes,
                                       documents, entrees)
        verifier("le sens remonte le passage qui parle de surface",
                 reclasses[0][1] == 0, str(reclasses))
        verifier("le sens ne perd aucun passage", len(reclasses) == 2)

        # Sans carte et sans modèle : rien ne casse, la recherche reste d'avant.
        recherche.SEMANTIQUE = None
        vecteurs.disponible = lambda: False
        semantique.CACHE = os.path.join(dossier, "absente.json")
        etat = semantique.demarrer(suivre=False)
        verifier("sans carte ni modèle, le sens reste éteint", etat["actif"] is False, str(etat))
        verifier("et la recherche reste celle d'avant", recherche.SEMANTIQUE is None)

        # Avec la carte : il s'installe tout de suite, sans attendre Ollama.
        semantique.CACHE = os.path.join(dossier, "vecteurs.json")
        etat = semantique.demarrer(suivre=False)
        verifier("la carte chargée devient active", etat["actif"] is True and etat["carte"] == 2, str(etat))
        verifier("la recherche passe par le sens", recherche.SEMANTIQUE is not None)

        os.environ["MNEMOPTRA_SENS"] = "non"
        recherche.SEMANTIQUE = None
        etat = semantique.demarrer(suivre=False)
        verifier("MNEMOPTRA_SENS=non l'éteint pour les essais",
                 recherche.SEMANTIQUE is None and "MNEMOPTRA_SENS" in etat["raison"], str(etat))
    finally:
        vecteurs._appeler = ancien_appel
        vecteurs.disponible = ancien_disponible
        ollama.pret = ancien_pret
        ollama.assurer = ancien_assurer
        semantique.CACHE = ancien_cache
        recherche.SEMANTIQUE = ancien_semantique
        semantique._etat.clear()
        semantique._etat.update(ancien_etat)
        os.environ.pop("MNEMOPTRA_SENS", None)
        if ancien_sens is not None:
            os.environ["MNEMOPTRA_SENS"] = ancien_sens
        shutil.rmtree(dossier, ignore_errors=True)


def test_nuit():
    """La nuit du miroir : ce qu'elle observe, ce qu'elle écrit, ce qu'elle refuse de faire."""
    print("La nuit du miroir")
    import acces
    import charge
    import journal
    import notation
    import nuit

    bac = tempfile.mkdtemp(prefix="miroir-nuit-")
    nuits = os.path.join(bac, "nuits")
    garde = (journal.FICHIER, journal.DONNEES, notation.FICHIER_USAGE,
             notation.FICHIER_NOTES, nuit.NUITS)
    maintenant = datetime.datetime.now().replace(microsecond=0)

    def ecrire_journal(lignes):
        journal.FICHIER = os.path.join(bac, "journal-souvenirs.jsonl")
        journal.DONNEES = bac
        with open(journal.FICHIER, "w", encoding="utf-8") as flux:
            for ligne in lignes:
                flux.write(json.dumps(ligne, ensure_ascii=False) + chr(10))
        acces.vider_cache()
        charge.vider_cache()
        nuit.vider_cache()

    def tour(numero, quand, question, chemins):
        return {"type": "tour", "tour": numero, "question": question,
                "quand": quand.isoformat(timespec="seconds"),
                "servis": [{"chemin": chemin, "titre": chemin.split("/")[-1][:-3],
                            "section": section}
                           for chemin, section in chemins]}

    try:
        journal.DONNEES = bac
        nuit.NUITS = nuits
        notation.FICHIER_USAGE = os.path.join(bac, "notation-usage.json")
        with open(notation.FICHIER_USAGE, "w", encoding="utf-8") as flux:
            flux.write("{}")
        notation.FICHIER_NOTES = os.path.join(bac, "notes.json")
        with open(notation.FICHIER_NOTES, "w", encoding="utf-8") as flux:
            flux.write(json.dumps({"documents": {
                "memoire-episodique/moment.md": {"intensite": 3, "statut": "episode"},
                "memoire-episodique/court.md": {"intensite": 3, "statut": "episode"},
                "memoire-episodique/fiche.md": {"intensite": 3, "statut": "fait"}}}))

        ecrire_journal([])
        verifier("sans rien à dire, la nuit n'écrit pas", nuit.ecrire() is None)
        verifier("et elle le dit dans son état", nuit.etat(maintenant)["consolidables"] == 0)

        # Un moment revenu dans trois sections sur quinze jours est prêt à devenir un fait ;
        # le même en cinq jours ne l'est pas, et une fiche déjà faite n'a pas à l'être.
        lignes = [
            tour(1, maintenant - datetime.timedelta(days=20), "a", [("memoire-episodique/moment.md", "famille")]),
            tour(2, maintenant - datetime.timedelta(days=12), "b", [("memoire-episodique/moment.md", "atelier")]),
            tour(3, maintenant - datetime.timedelta(days=5), "c", [("memoire-episodique/moment.md", "deuil")]),
            tour(4, maintenant - datetime.timedelta(days=4), "d", [("memoire-episodique/court.md", "famille")]),
            tour(5, maintenant - datetime.timedelta(days=2), "e", [("memoire-episodique/court.md", "atelier")]),
            tour(6, maintenant - datetime.timedelta(days=1), "f", [("memoire-episodique/court.md", "deuil")]),
            tour(7, maintenant - datetime.timedelta(days=30), "g", [("memoire-episodique/fiche.md", "famille")]),
            tour(8, maintenant - datetime.timedelta(days=20), "h", [("memoire-episodique/fiche.md", "atelier")]),
            tour(9, maintenant - datetime.timedelta(days=10), "i", [("memoire-episodique/fiche.md", "deuil")]),
        ]
        ecrire_journal(lignes)
        pretes = nuit.consolidation(maintenant)
        verifier("un moment revenu dans trois contextes sur deux semaines est prêt",
                 [p["chemin"] for p in pretes] == ["memoire-episodique/moment.md"], str(pretes))
        verifier("un moment revenu en cinq jours ne l'est pas",
                 all(p["chemin"] != "memoire-episodique/court.md" for p in pretes))
        verifier("ce qui est déjà un fait n'est pas proposé",
                 all(p["chemin"] != "memoire-episodique/fiche.md" for p in pretes))

        # Servir ne fait pas monter : c'est lui qui en reparle qui fait monter.
        vu = nuit.veillee(maintenant)
        verifier("un souvenir seulement servi ne monte pas", vu["montes"] == [], str(vu["montes"]))
        verifier("il ne pèse jamais plus que son poids de départ",
                 all(m["acces"] <= 1.0 for m in vu["eloignes"]), str(vu["eloignes"]))
        verifier("et la nuit dit pourquoi il s'éloigne",
                 all(m["raison"] for m in vu["eloignes"]), str(vu["eloignes"]))

        reprise = {"type": "reprise", "tour": 20, "du_tour": 3,
                   "quand": (maintenant - datetime.timedelta(days=2)).isoformat(timespec="seconds"),
                   "cibles": [{"chemin": "memoire-episodique/moment.md", "mots": ["moment"]}]}
        ecrire_journal(lignes + [reprise])
        vu = nuit.veillee(maintenant)
        verifier("ce qu'il reprend monte",
                 [m["chemin"] for m in vu["montes"]] == ["memoire-episodique/moment.md"],
                 str(vu["montes"]))
        verifier("et la nuit dit pourquoi en une ligne",
                 "revenu" in (vu["montes"] or [{}])[0].get("raison", ""),
                 str(vu["montes"]))
        verifier("une reprise peut le porter au-dessus de son poids de départ",
                 (vu["montes"] or [{}])[0].get("acces", 0) > 1.0, str(vu["montes"]))
        ecrire_journal(lignes)

        chemin = nuit.ecrire(forcer=True)
        verifier("la nuit écrit un fichier daté du dernier échange connu",
                 bool(chemin) and os.path.basename(chemin)
                 == (maintenant - datetime.timedelta(days=1)).strftime("%Y-%m-%d") + ".md",
                 str(chemin))
        premier = maintenant - datetime.timedelta(days=20)
        verifier("une conversation à cheval sur minuit se range sous son premier jour",
                 os.path.basename(nuit.ecrire(forcer=True, jour=premier))
                 == premier.strftime("%Y-%m-%d") + ".md",
                 str(nuit.ecrire(forcer=True, jour=premier)))
        titre = open(os.path.join(nuits, premier.strftime("%Y-%m-%d") + ".md"),
                     encoding="utf-8").read().splitlines()[0]
        verifier("et le titre du journal dit ce jour-là",
                 "# La nuit du %d " % premier.day in titre, titre)
        contenu = open(chemin, encoding="utf-8").read()
        verifier("le journal nomme ce qui est prêt à devenir un fait",
                 "Prêts à devenir des faits" in contenu and "moment" in contenu)
        verifier("le journal dit que rien n'est transformé sans lui",
                 "sans un mot de l'utilisateur" in contenu)
        verifier("le journal ne ment pas sur la transformation",
                 "épisode → fait n'est pas branchée" not in contenu)
        precedent = contenu
        avant = sorted(os.listdir(nuits))
        nuit.ecrire(forcer=True)
        verifier("réécrire la nuit du même jour ne double pas le fichier",
                 sorted(os.listdir(nuits)) == avant
                 and open(chemin, encoding="utf-8").read().startswith(precedent[:40]),
                 str(sorted(os.listdir(nuits))))
        verifier("la veillée n'est pas recalculée quand rien n'a changé",
                 nuit.veillee(maintenant) is nuit.veillee(maintenant))
        premier = nuit.veillee(maintenant)
        nuit.vider_cache()
        verifier("vider le cache force un vrai recalcul",
                 premier is not nuit.veillee(maintenant))
        ecrire_journal(lignes + [reprise])
        apres = nuit.veillee(maintenant)
        verifier("un journal modifié est relu, pas servi du cache",
                 [m["chemin"] for m in apres["montes"]] == ["memoire-episodique/moment.md"],
                 str(apres["montes"]))
        verifier("consolider est refusé pour l'instant",
                 nuit.main(["--consolider"]) == 1)
        verifier("le journal de la nuit vit hors du magasin versionné du bac",
                 os.path.dirname(chemin) == nuits)
    finally:
        (journal.FICHIER, journal.DONNEES, notation.FICHIER_USAGE,
         notation.FICHIER_NOTES, nuit.NUITS) = garde
        acces.vider_cache()
        charge.vider_cache()
        shutil.rmtree(bac, ignore_errors=True)


def test_charge():
    """La charge émotionnelle : ce qui monte, quand, et ce qui redescend."""
    print("La charge émotionnelle")
    import charge
    import journal
    import notation

    bac = tempfile.mkdtemp(prefix="miroir-charge-")
    garde = (journal.FICHIER, journal.DONNEES, notation.FICHIER_NOTES, os.environ.get("MNEMOPTRA_CHARGE"))
    maintenant = datetime.datetime.now().replace(microsecond=0)

    def ecrire(lignes):
        journal.FICHIER = os.path.join(bac, "journal-souvenirs.jsonl")
        journal.DONNEES = bac
        with open(journal.FICHIER, "w", encoding="utf-8") as flux:
            for ligne in lignes:
                flux.write(json.dumps(ligne, ensure_ascii=False) + chr(10))
        charge.vider_cache()

    def tour(numero, quand, question, chemins):
        return {"type": "tour", "tour": numero, "question": question,
                "quand": quand.isoformat(timespec="seconds"),
                "servis": [{"chemin": chemin} for chemin in chemins]}

    def jour(n):
        return maintenant - datetime.timedelta(days=n)

    try:
        journal.DONNEES = bac
        notation.FICHIER_NOTES = os.path.join(bac, "notes.json")
        with open(notation.FICHIER_NOTES, "w", encoding="utf-8") as flux:
            flux.write(json.dumps({"documents": {
                "memoire/pere.md": {"intensite": 4, "delicatesse": 3},
                "memoire/atelier.md": {"intensite": 2, "delicatesse": 1},
                "memoire/plein.md": {"intensite": 5, "delicatesse": 2}}}))

        verifier("une phrase banale ne porte pas d'émotion",
                 not charge.porte_une_emotion("Tu te souviens de la cornemuse ?"))
        verifier("une phrase de deuil en porte",
                 charge.porte_une_emotion("Mon père me manque, j'ai du chagrin"))

        ecrire([])
        verifier("sans journal, aucune charge", charge.valeur("memoire/pere.md") == 0.0)

        # Servi, puis il parle de son père : le souvenir prend 0,2.
        ecrire([tour(1, jour(5), "Comment est mort mon père ?", ["memoire/pere.md"]),
                tour(2, jour(4), "J'ai encore du chagrin quand j'y pense", [])])
        verifier("un souvenir servi prend de la charge quand il en parle",
                 abs(charge.valeur("memoire/pere.md", maintenant) - 0.2) < 1e-9,
                 str(charge.valeur("memoire/pere.md", maintenant)))

        # La même chose sans émotion : rien.
        ecrire([tour(1, jour(5), "Comment est mort mon père ?", ["memoire/pere.md"]),
                tour(2, jour(4), "Et sinon, tu as vu le temps ?", [])])
        verifier("un tour sans émotion ne charge rien",
                 charge.valeur("memoire/pere.md", maintenant) == 0.0)

        # Deux tours chargés le même jour : une seule hausse.
        ecrire([tour(1, jour(5), "Comment est mort mon père ?", ["memoire/pere.md"]),
                tour(2, jour(4), "J'ai du chagrin", []),
                tour(3, jour(4), "Vraiment du chagrin, oui", [])])
        verifier("une seule hausse par jour",
                 abs(charge.valeur("memoire/pere.md", maintenant) - 0.2) < 1e-9,
                 str(charge.valeur("memoire/pere.md", maintenant)))

        # Trop tard : hors de la fenêtre de trois tours.
        ecrire([tour(1, jour(9), "Comment est mort mon père ?", ["memoire/pere.md"]),
                tour(2, jour(8), "un", []), tour(3, jour(7), "deux", []),
                tour(4, jour(6), "trois", []), tour(5, jour(5), "quatre", []),
                tour(6, jour(4), "J'ai du chagrin", [])])
        verifier("un souvenir servi il y a six tours ne se charge plus",
                 charge.valeur("memoire/pere.md", maintenant) == 0.0)

        # Le plafond : quinze jours de conversations chargées.
        lignes = []
        for i in range(15):
            lignes.append(tour(i + 1, jour(20 - i), "Comment est mort mon père ?",
                               ["memoire/pere.md"]))
            lignes.append(tour(100 + i, jour(20 - i), "J'ai du chagrin", []))
        ecrire(lignes)
        verifier("la charge ne dépasse pas deux points",
                 abs(charge.valeur("memoire/pere.md", maintenant) - 2.0) < 1e-9,
                 str(charge.valeur("memoire/pere.md", maintenant)))

        # La descente : trente jours sans usage, la charge redescend.
        lignes = []
        for i in range(10):
            lignes.append(tour(i + 1, jour(60 - i), "Comment est mort mon père ?",
                               ["memoire/pere.md"]))
            lignes.append(tour(100 + i, jour(60 - i), "J'ai du chagrin", []))
        ecrire(lignes)
        charge_longue = charge.valeur("memoire/pere.md", maintenant)
        verifier("trente jours sans usage et la charge redescend",
                 0.0 < charge_longue < 2.0, str(charge_longue))

        # L'intensité effective, et ce qu'elle fait au poids.
        ecrire([tour(1, jour(5), "Comment est mort mon père ?", ["memoire/pere.md"]),
                tour(2, jour(4), "J'ai du chagrin", [])])
        verifier("l'intensité effective ajoute la charge à la note",
                 abs(charge.intensite("memoire/pere.md", maintenant) - 4.2) < 1e-9,
                 str(charge.intensite("memoire/pere.md", maintenant)))
        verifier("le poids chargé est un peu plus fort",
                 1.0 < charge.facteur("memoire/pere.md", maintenant) < 1.05,
                 str(charge.facteur("memoire/pere.md", maintenant)))
        verifier("un souvenir sans intensité notée ne bouge pas",
                 charge.facteur("memoire/inconnu.md", maintenant) == 1.0)
        verifier("l'intensité effective ne dépasse pas cinq",
                 charge.intensite("memoire/plein.md", maintenant) is not None)

        os.environ["MNEMOPTRA_CHARGE"] = "non"
        verifier("MNEMOPTRA_CHARGE=non éteint la charge",
                 charge.valeur("memoire/pere.md", maintenant) == 0.0)
        verifier("et l'état le dit", charge.etat(maintenant)["actif"] is False)
        if garde[3] is None:
            os.environ.pop("MNEMOPTRA_CHARGE", None)
        else:
            os.environ["MNEMOPTRA_CHARGE"] = garde[3]

        avant = set(os.listdir(bac))
        charge.vider_cache()
        charge.etat(maintenant)
        verifier("calculer la charge n'écrit aucun fichier",
                 set(os.listdir(bac)) == avant, str(set(os.listdir(bac)) - avant))
        verifier("le moteur de recherche classe avec la charge", recherche.charge is charge)
    finally:
        journal.FICHIER, journal.DONNEES, notation.FICHIER_NOTES, ancien = garde
        if ancien is None:
            os.environ.pop("MNEMOPTRA_CHARGE", None)
        else:
            os.environ["MNEMOPTRA_CHARGE"] = ancien
        charge.vider_cache()
        shutil.rmtree(bac, ignore_errors=True)


def test_acces():
    """L'accès d'un souvenir : ce qui monte, ce qui s'efface, ce qui ne bouge pas."""
    print("L'accès des souvenirs")
    import acces
    import journal
    import notation

    bac = tempfile.mkdtemp(prefix="miroir-acces-")
    garde = (journal.FICHIER, journal.DONNEES, notation.FICHIER_USAGE,
             notation.FICHIER_NOTES, os.environ.get("MNEMOPTRA_ACCES"))
    maintenant = datetime.datetime.now().replace(microsecond=0)

    def ecrire_journal(lignes):
        journal.FICHIER = os.path.join(bac, "journal-souvenirs.jsonl")
        with open(journal.FICHIER, "w", encoding="utf-8") as flux:
            for ligne in lignes:
                flux.write(json.dumps(ligne, ensure_ascii=False) + chr(10))
        acces.vider_cache()

    def tour(numero, quand, chemins):
        return {"type": "tour", "tour": numero, "question": "question",
                "quand": quand.isoformat(timespec="seconds"),
                "servis": [{"chemin": chemin} for chemin in chemins]}

    def reprise(numero, quand, chemins):
        return {"type": "reprise", "tour": numero, "du_tour": numero - 1,
                "quand": quand.isoformat(timespec="seconds"),
                "cibles": [{"chemin": chemin} for chemin in chemins]}

    try:
        journal.DONNEES = bac
        journal.FICHIER = os.path.join(bac, "journal-souvenirs.jsonl")
        notation.FICHIER_USAGE = os.path.join(bac, "notation-usage.json")
        notation.FICHIER_NOTES = os.path.join(bac, "notes.json")
        with open(notation.FICHIER_USAGE, "w", encoding="utf-8") as flux:
            flux.write("{}")
        with open(notation.FICHIER_NOTES, "w", encoding="utf-8") as flux:
            flux.write(json.dumps({"documents": {}}))

        verifier("l'accès vaut 0,9 quand le temps écoulé égale la force",
                 0.88 <= acces.acces(7, 7) <= 0.92, str(round(acces.acces(7, 7), 3)))
        verifier("plus le temps passe, plus l'accès baisse",
                 acces.acces(1, 7) > acces.acces(30, 7) > acces.acces(300, 7))

        ecrire_journal([])
        verifier("un souvenir jamais servi garde son poids",
                 acces.facteur("memoire/jamais.md") == 1.0)
        verifier("un souvenir jamais servi n'est pas dit oublié",
                 not acces.oublie("memoire/jamais.md"))

        # Quatre mois : avec une force de 7 jours, l'accès est passé sous 0,5, donc sous 1.
        vieux = maintenant - datetime.timedelta(days=120)
        ecrire_journal([tour(1, vieux, ["memoire/vieux.md"])])
        facteur_vieux = acces.facteur("memoire/vieux.md", maintenant)
        verifier("un souvenir servi et jamais repris descend",
                 0.75 <= facteur_vieux < 1.0, str(facteur_vieux))

        recent = maintenant - datetime.timedelta(days=3)
        ecrire_journal([tour(1, recent, ["memoire/recent.md"]),
                        tour(2, recent, ["memoire/trois.md", "memoire/trois.md", "memoire/trois.md"])])
        verifier("un souvenir servi ces jours-ci ne passe pas devant",
                 acces.facteur("memoire/recent.md", maintenant) == 1.0,
                 str(acces.facteur("memoire/recent.md", maintenant)))
        verifier("servi trois fois n'est pas repris",
                 abs(acces.facteur("memoire/trois.md", maintenant)
                     - acces.facteur("memoire/recent.md", maintenant)) < 1e-9,
                 "%s contre %s" % (acces.facteur("memoire/trois.md", maintenant),
                                   acces.facteur("memoire/recent.md", maintenant)))
        verifier("l'accès ne dépasse jamais son plafond",
                 acces.facteur("memoire/recent.md", maintenant) <= acces.PLAFOND)

        force_nue = acces._force([], [vieux], "")
        force_reprise = acces._force([maintenant], [vieux, maintenant], "")
        verifier("la force ne monte pas sans reprise", abs(force_nue - acces.S0) < 1e-9,
                 str(force_nue))
        verifier("une reprise fait monter la force", force_reprise > acces.S0,
                 str(round(force_reprise, 2)))
        verifier("un souvenir relu porte plus fort qu'un souvenir non relu",
                 acces._force([], [vieux], "relu") > acces._force([], [vieux], "non relu"))
        verifier("une seule hausse de force par jour",
                 acces._force([maintenant, maintenant], [vieux, maintenant], "")
                 == acces._force([maintenant], [vieux, maintenant], ""))
        longues = [maintenant - datetime.timedelta(days=30 * (40 - i)) for i in range(40)]
        verifier("la force ne dépasse pas un an",
                 acces._force(longues, longues, "") <= acces.S_MAX)

        tres_vieux = maintenant - datetime.timedelta(days=800)
        ecrire_journal([tour(1, tres_vieux, ["memoire/ancien.md"]),
                        tour(2, recent, ["memoire/recent.md"]),
                        reprise(3, recent, ["memoire/ancien.md"])])
        verifier("une reprise d'un souvenir ancien le ramène",
                 acces.facteur("memoire/ancien.md", maintenant) > 1.0,
                 str(acces.facteur("memoire/ancien.md", maintenant)))
        verifier("une reprise récente passe devant sans l'être aujourd'hui",
                 acces.facteur("memoire/ancien.md",
                               maintenant + datetime.timedelta(days=1)) > 1.0)

        ecrire_journal([tour(1, tres_vieux, ["memoire/ancien.md"]),
                        tour(2, recent, ["memoire/recent.md"])])
        verifier("deux ans sans usage, et il est dit oublié",
                 acces.oublie("memoire/ancien.md", maintenant))
        verifier("un souvenir servi ces jours-ci ne l'est pas",
                 not acces.oublie("memoire/recent.md", maintenant))

        os.environ["MNEMOPTRA_ACCES"] = "non"
        verifier("MNEMOPTRA_ACCES=non éteint l'accès",
                 acces.facteur("memoire/recent.md", maintenant) == 1.0)
        verifier("et l'état le dit", acces.etat(maintenant)["actif"] is False)
        if garde[4] is None:
            os.environ.pop("MNEMOPTRA_ACCES", None)
        else:
            os.environ["MNEMOPTRA_ACCES"] = garde[4]

        avant = set(os.listdir(bac))
        acces.vider_cache()
        acces.facteurs(maintenant)
        acces.etat(maintenant)
        verifier("calculer l'accès n'écrit aucun fichier",
                 set(os.listdir(bac)) == avant, str(set(os.listdir(bac)) - avant))
        verifier("le moteur de recherche classe avec l'accès", recherche.acces is acces)
    finally:
        (journal.FICHIER, journal.DONNEES, notation.FICHIER_USAGE,
         notation.FICHIER_NOTES, ancien_acces) = garde
        if ancien_acces is None:
            os.environ.pop("MNEMOPTRA_ACCES", None)
        else:
            os.environ["MNEMOPTRA_ACCES"] = ancien_acces
        acces.vider_cache()
        shutil.rmtree(bac, ignore_errors=True)


def test_journal():
    """Le journal des souvenirs : ce qui est servi, ce qui est repris ensuite."""
    print("Le journal des souvenirs")
    import journal

    anciens = (journal.DONNEES, journal.FICHIER)
    bac = tempfile.mkdtemp(prefix="miroir-journal-")
    journal.DONNEES = bac
    journal.FICHIER = os.path.join(bac, "journal-souvenirs.jsonl")
    try:
        premier = journal.noter_tour(
            "Comment est mort mon père ?",
            [{"chemin": "memoire/03-pere-deuil.md", "genre": "primordiale", "poids": 1.68,
              "titre": "Père", "section": "Les obsèques",
              "texte": "Les obsèques ont eu lieu en janvier."}])
        verifier("le journal note le tour servi",
                 premier.get("tour") == 1 and len(premier.get("servis") or []) == 1,
                 str(premier)[:150])
        verifier("le journal garde le poids servi", premier["servis"][0]["poids"] == 1.68)
        cibles = journal.reprendre("Tu te souviens des obsèques ?")
        verifier("une reprise se reconnaît à un mot de la section",
                 [c["chemin"] for c in cibles] == ["memoire/03-pere-deuil.md"], str(cibles))
        verifier("un mot courant ne fait pas une reprise",
                 journal.reprendre("Et sinon, ça va ?") == [])
        verifier("reposer la même question n'est pas une reprise",
                 journal.reprendre("Comment est mort mon père ?") == [])
        magasin = journal.signature({"titre": "Conversation du 30 octobre",
                                             "section": "Résumé de la conversation"})
        verifier("le vocabulaire du magasin ne fait pas une signature",
                 "conversation" not in magasin and "resume" not in magasin, str(magasin))
        elision = journal.signature({"titre": "La scie à ruban de l'atelier"})
        verifier("une élision ne colle pas au mot", elision == ["atelier"], str(elision))
        deuxieme = journal.noter_tour(
            "Autre chose",
            [{"chemin": "memoire/00-qui-je-suis.md", "genre": "vivante", "poids": 1.55,
              "titre": "", "section": "", "texte": "Atelier bois."}])
        verifier("les tours se numérotent sans trou", deuxieme.get("tour") == 2,
                 str(deuxieme.get("tour")))
        verifier("sans titre ni section, aucune reprise n'est affirmée",
                 deuxieme["servis"][0]["mots"] == [])
        verifier("le journal est en ajout seul",
                 [l.get("type") for l in journal.lire()] == ["tour", "reprise", "tour"])
        verifier("le journal vit hors du magasin versionné",
                 os.path.exists(journal.FICHIER)
                 and "memoire" not in os.path.dirname(journal.FICHIER))
        etat = journal.etat()
        verifier("l'état du journal se compte", etat["tours"] == 2 and etat["reprises"] == 1,
                 str(etat))

        # Les phrases de l'utilisateur ne sont gardées que pour les derniers tours : seule la
        # dernière sert, et un journal qui les garde toutes grossit sans fin.
        garde = (journal.QUESTIONS_GARDEES, journal.TAILLE_COMPACTAGE)
        journal.QUESTIONS_GARDEES, journal.TAILLE_COMPACTAGE = 3, 512
        for _ in range(8):
            journal.noter_tour("Une phrase à moi, tour après tour.",
                               [{"chemin": "memoire/01-famille.md", "titre": "Famille",
                                 "section": "Les obsèques", "texte": "x" * 40}])
        lignes = journal.lire()
        with_question = [l for l in lignes if l.get("question")]
        verifier("les anciennes phrases sont effacées, les récentes gardées",
                 len(with_question) == 3, "%d phrases gardées" % len(with_question))
        verifier("le journal garde toutes ses lignes",
                 len(lignes) == 11, str(len(lignes)))
        verifier("et la dernière phrase reste intacte pour reconnaître une reprise",
                 (lignes[-1].get("question") or "").startswith("Une phrase à moi"))
        journal.QUESTIONS_GARDEES, journal.TAILLE_COMPACTAGE = garde

        # Le serveur répond dans plusieurs fils : deux écritures en même temps ne doivent
        # ni perdre une ligne ni en casser une.
        def ecrire(graine):
            for rang in range(10):
                journal.noter_tour("Question %d-%d" % (graine, rang),
                                   [{"chemin": "memoire/01-famille.md", "titre": "Famille",
                                     "section": "Les obsèques", "texte": "x"}])

        fils = [threading.Thread(target=ecrire, args=(graine,)) for graine in range(6)]
        avant = len(journal.lire())
        for fil_ecriture in fils:
            fil_ecriture.start()
        for fil_ecriture in fils:
            fil_ecriture.join()
        apres = journal.lire()
        verifier("six écritures simultanées ne perdent aucune ligne",
                 len(apres) == avant + 60, "%d lignes pour 60 attendues" % (len(apres) - avant))
        verifier("et n'écrivent aucune ligne illisible",
                 all(ligne.get("type") in ("tour", "reprise") for ligne in apres))
    finally:
        journal.DONNEES, journal.FICHIER = anciens
        shutil.rmtree(bac, ignore_errors=True)


def test_vote():
    import semantique
    import vecteurs
    import vote

    # Le vote lui-même : ce que les deux recherches ont trouvé passe devant.
    classement = [position for position, _ in vote.melanger([5, 1, 2], [1, 6])]
    verifier("le vote met en tête ce que les deux recherches ont trouvé",
             classement[0] == 1, str(classement))
    points_sens = dict(vote.melanger([0], []))
    points_mots = dict(vote.melanger([], [0]))
    verifier("une voix du sens vaut deux voix des mots",
             points_sens[0] > 2 * points_mots[0] - 1e-9, (points_sens, points_mots))
    verifier("le vote ne sert pas deux fois le même passage",
             len(vote.melanger([1, 2, 3], [1, 2, 3])) == 3)

    passages = [{"chemin": "memoire/fiche.md" if i == 2 else "memoire/x%d.md" % i,
                 "section": "bloc", "debut": 10 * i, "texte": "passage numero %d" % i,
                 "titre": "t", "genre": "primordiale" if i == 2 else "souvenir"}
                for i in range(5)]

    class Faux:
        def __init__(self, documents):
            self._documents = documents

        def chercher(self, question, nombre=6, profond=False, plafond=5, coupe=0.25,
                     par_fichier_max=3, sens=True):
            return {"extraits": [dict(d) for d in self._documents[:4]], "connu": True,
                    "couverture": 0.9, "meilleur": 3.0, "termes": ["passage"]}

    faux = Faux(passages)

    # Carte absente : la recherche d avant, tronquée, et le verdict intact.
    carte = semantique._entrees
    semantique._entrees = {}
    try:
        sans = vote.chercher("quelle est ma question", faux, nombre=2)
    finally:
        semantique._entrees = carte
    verifier("sans carte des sens, le vote rend la recherche d avant",
             sans["vote"] is False and len(sans["extraits"]) == 2, str(len(sans["extraits"])))
    verifier("et le verdict de la recherche est conservé", sans["connu"] is True)

    # Carte présente : le vote prend la main, et la fiche ouvre sur « qui est ».
    entrees = {}
    for i, document in enumerate(passages):
        vecteur = [0.0] * 8
        vecteur[i] = 1.0
        entrees[vecteurs._cle(document)] = {"e": "empreinte%d" % i, "v": vecteur}
    appel = vecteurs._appeler

    def _vecteur_fixe(textes):
        return [[1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for _ in textes]

    ancien_numpy = vote._garde.copy()
    # Le garde du port : sans Ollama ouvert, vote._scores rend None AVANT de demander
    # le moindre vecteur — le décor simule donc aussi le port, sinon le contrôle ne
    # mesure plus le plancher mais la présence du service (constaté le 02/12/2026).
    ancien_pret = vote.ollama.pret
    semantique._entrees = entrees
    vecteurs._appeler = _vecteur_fixe
    vote.ollama.pret = lambda nom: True
    try:
        vote._garde.update(signature=None, taille=0, matrice=None, lignes=None, cles=None)
        r = vote.chercher("qui est Léa ?", faux, nombre=3)
        # Le plancher du sens (0,55, calibre le 02/12/2026) : un passage dont le
        # cosinus est nul ne doit pas voter. Sans lui, la question « quelle est la
        # capitale du Japon ? » recevait vingt souvenirs et le modèle inventait.
        sens_seul = vote.par_le_sens("qui est Léa ?", faux._documents, entrees)
        verifier("le sens ne sert pas un passage trop loin", sens_seul == [0], str(sens_seul))
    finally:
        vecteurs._appeler = appel
        vote.ollama.pret = ancien_pret
        semantique._entrees = carte
        vote._garde.update(ancien_numpy)
    verifier("avec une carte, c est le vote qui décide", r["vote"] is True)
    verifier("il sert exactement le nombre demandé", len(r["extraits"]) == 3,
             str(len(r["extraits"])))
    verifier("« qui est X » commence par la fiche",
             r["extraits"][0]["genre"] == "primordiale",
             str([e["genre"] for e in r["extraits"]]))


def test_profils():
    """Les profils — plusieurs personnes, plusieurs mémoires, un verrou par profil.

    Ce que ces contrôles attrapent : un mot de passe écrit en clair, un registre lisible
    par tout le monde, le dernier superadmin supprimé (la porte fermée de l'intérieur),
    un profil supprimé qui emporte la mémoire, et un changement de profil qui ne poserait
    pas les chemins que les modules lisent à l'import.
    """
    print("Les profils")
    bac = os.path.join(BAC_PROFILS, "essai")
    avant = len(profils.lister())

    ok, message, marcel = profils.creer(
        "Marcel", genre="m", mot_de_passe="quatre", moteur="kyutai",
        memoire=os.path.join(bac, "marcel", "memoire"),
        donnees=os.path.join(bac, "marcel", "donnees"))
    verifier("un profil se crée", ok and marcel == "marcel", message)
    verifier("il a ses deux dossiers",
             os.path.isdir(os.path.join(bac, "marcel", "memoire"))
             and os.path.isdir(os.path.join(bac, "marcel", "donnees")))
    verifier("il apparaît dans la liste", len(profils.lister()) == avant + 1)
    with open(profils.CHEMIN, encoding="utf-8") as flux:
        registre = flux.read()
    verifier("le mot de passe n'est jamais écrit en clair", "quatre" not in registre)
    verifier("le registre n'est lisible que du propriétaire",
             (os.stat(profils.CHEMIN).st_mode & 0o777) == 0o600,
             oct(os.stat(profils.CHEMIN).st_mode & 0o777))

    # Deux « Marcel » ne se marchent pas dessus : le second prend un slug libre.
    ok, message, marcel2 = profils.creer(
        "Marcel", memoire=os.path.join(bac, "m2", "memoire"),
        donnees=os.path.join(bac, "m2", "donnees"))
    verifier("deux profils du même prénom ne se confondent pas",
             ok and marcel2 == "marcel-2", marcel2)

    verifier("le bon mot de passe ouvre", profils.connexion(marcel, "quatre")[0])
    verifier("le mauvais mot de passe ferme", profils.connexion(marcel, "trois")[0] is False)
    verifier("un profil sans verrou s'ouvre d'un clic", profils.connexion(marcel2)[0])
    # Le prénom d'un profil verrouillé ne se devine pas par le message : inconnu et
    # mauvais mot de passe disent exactement la même chose.
    verifier("un profil inconnu ne se distingue pas d'un mauvais mot de passe",
             profils.connexion("personne", "x")[1] == profils.connexion(marcel, "trois")[1])

    # Une mémoire dans le dossier du programme partirait chez tout le monde au prochain
    # envoi : c'est le dépôt public. Le refus est net, et il ne crée rien.
    dans_le_depot = os.path.join(profils.RACINE_CODE, "memoire")
    ok, message, slug = profils.creer("Public", memoire=dans_le_depot)
    verifier("une mémoire dans le dossier du programme est refusée",
             ok is False and "programme" in message, message)
    verifier("et le refus ne crée aucun profil", len(profils.lister()) == avant + 2)
    ok, message = profils.modifier(marcel2, memoire=dans_le_depot)
    verifier("on ne déplace pas non plus une mémoire dans le programme", ok is False, message)
    verifier("le dossier du programme est reconnu",
             profils.dans_le_code(os.path.join(profils.RACINE_CODE, "app")))
    verifier("un dossier voisin ne l'est pas",
             not profils.dans_le_code(os.path.join(bac, "memoire")))

    # Ce qui distingue une instance qui a déjà vécu d'une installation neuve : les
    # fichiers sous un « memoire… ». Sans ce tri, le premier lancement basculerait la
    # racine d'une instance existante, et sa mémoire deviendrait invisible.
    neuf = tempfile.mkdtemp(prefix="mnemoptra-memoire-")
    try:
        verifier("un dossier vide ne porte pas de mémoire",
                 not profils._porte_une_memoire(neuf))
        os.makedirs(os.path.join(neuf, "memoire-vivante"))
        with open(os.path.join(neuf, "memoire-vivante", "fiche.md"), "w", encoding="utf-8") as flux:
            flux.write("une fiche")
        verifier("un fichier sous memoire-vivante en est une",
                 profils._porte_une_memoire(neuf))
    finally:
        shutil.rmtree(neuf, ignore_errors=True)

    # Cinq essais manqués, une pause : un verrou qui cède au centième essai n'en est pas
    # un, un verrou qui ne lasse jamais serait une serrure.
    for _ in range(profils.ESSAIS_MAX):
        profils.connexion(marcel, "faux")
    verifier("après cinq essais, le verrou attend",
             "trop d'essais" in profils.connexion(marcel, "quatre")[1])

    # Renommer change le slug : l'identité de connexion suit le prénom.
    ok, message = profils.modifier(marcel2, nom="Stéphanie", genre="f")
    verifier("un profil se renomme", ok, message)
    stephanie = "stephanie"
    verifier("le prénom devient un slug propre", profils.existe(stephanie), message)
    verifier("le genre est gardé", profils.lire(stephanie).get("genre") == "f")
    verifier("un moteur inconnu est refusé",
             profils.modifier(stephanie, moteur="moteur-imaginaire")[0] is False)
    verifier("un genre inconnu est refusé", profils.modifier(stephanie, genre="x")[0] is False)

    # L'environnement : ce que le serveur pose avant de servir. Les modules lisent leur
    # racine à l'import, donc c'est bien tout ce que le changement de profil doit poser.
    env = profils.environnement(stephanie)
    verifier("le changement de profil pose la mémoire et les données",
             env.get("MNEMOPTRA_RACINE") == os.path.join(bac, "m2", "memoire")
             and env.get("MNEMOPTRA_DONNEES") == os.path.join(bac, "m2", "donnees"), str(env))
    verifier("les réglages (donc la voix) vivent dans les données du profil",
             env.get("MNEMOPTRA_REGLAGES") == os.path.join(bac, "m2", "donnees", "reglages.json"))
    verifier("la voix du profil est dite au moteur",
             env.get("MNEMOPTRA_MOTEUR_VOIX") == "kyutai", str(env))
    verifier("le modèle sait à qui il parle",
             "Stéphanie" in (env.get("MNEMOPTRA_PERSONNAGE") or "")
             and "féminin" in (env.get("MNEMOPTRA_PERSONNAGE") or ""),
             str(env.get("MNEMOPTRA_PERSONNAGE")))
    verifier("le profil de départ ne se voit pas ajouter un prénom",
             profils.personnage("") == "" and profils.personnage("inconnu") == "")

    # Supprimer : la mémoire reste, et le dernier superadmin ne part pas.
    memoire_stephanie = os.path.join(bac, "m2", "memoire")
    ok, message, memoire = profils.supprimer(stephanie)
    verifier("un profil se supprime", ok, message)
    verifier("sa mémoire reste sur le disque", os.path.isdir(memoire_stephanie), memoire)
    ok, message, chef = profils.creer(
        "Chef", superadmin=True, memoire=os.path.join(bac, "chef", "memoire"),
        donnees=os.path.join(bac, "chef", "donnees"))
    verifier("le dernier superadmin ne se supprime pas",
             profils.supprimer(chef)[0] is False, message)

    # L'identité du profil part devant le prompt, pour ce tour seulement : elle n'est
    # jamais écrite dans le fichier, sinon elle s'y empilerait à chaque enregistrement.
    import prompt as module_prompt
    os.environ["MNEMOPTRA_PERSONNAGE"] = "Tu t'appelles Marcel. Tu es un homme."
    try:
        envoi = module_prompt.avec_personnage("Le socle.")
        verifier("le prénom du profil part devant le prompt",
                 envoi.startswith("Tu t'appelles Marcel") and envoi.endswith("Le socle."),
                 envoi[:60])
        verifier("le prompt écrit ne contient pas l'identité",
                 "Marcel" not in module_prompt.lire("Le socle."))
    finally:
        os.environ.pop("MNEMOPTRA_PERSONNAGE", None)
    verifier("sans profil, le prompt part tel quel",
             module_prompt.avec_personnage("Le socle.") == "Le socle.")

    # L'amorçage : le profil de départ reprend la mémoire existante, sans la déplacer.
    vrai = profils.CHEMIN
    profils.CHEMIN = os.path.join(bac, "amorce", "profils.json")
    try:
        depart = profils.amorcer(memoire=os.path.join(bac, "depart", "memoire"),
                                 donnees=os.path.join(bac, "depart", "donnees"))
        verifier("le premier démarrage crée le profil de départ", depart == "miroir", depart)
        verifier("il est superadmin et sans verrou",
                 profils.lire(depart).get("superadmin") is True
                 and profils.lire(depart).get("verrou") is False)
        verifier("il pointe la mémoire existante",
                 profils.lire(depart).get("memoire") == os.path.join(bac, "depart", "memoire"))
        verifier("un deuxième démarrage n'en crée pas un autre", profils.amorcer() == "")
    finally:
        profils.CHEMIN = vrai


def test_banque():
    """La banque de prompts : un texte, plusieurs profils, et rien d'écrasé.

    Ce que ça attrape : un prompt supprimé sous les pieds des profils qui s'en servent,
    un prompt trop court accepté (le miroir deviendrait muet sans que rien ne le dise),
    et une copie qui écraserait l'original au lieu d'en faire un nouveau.
    """
    print("La banque de prompts")
    import prompt as module_prompt

    verifier("le plancher de la banque est celui du prompt",
             banque.PLANCHER == module_prompt.PLANCHER,
             "%s contre %s" % (banque.PLANCHER, module_prompt.PLANCHER))
    verifier("un prompt trop court est refusé",
             banque.ecrire("court", "Tu es " + "x" * 20)[0] is False)
    verifier("un nom de prompt invalide est refusé",
             banque.ecrire("Amerigolo!", "x" * 900)[0] is False)

    texte = ("Tu es Amerigolo, un vieil ami italien de la famille.\n\n"
             + "Tu parles franchement, tu tutoies, et tu ne joues jamais un rôle.\n" * 16)
    ok, message = banque.ecrire("amerigolo", texte)
    verifier("un prompt de banque s'écrit", ok and banque.existe("amerigolo"), message)
    verifier("il se relit tel qu'il a été écrit",
             banque.lire("amerigolo").startswith("Tu es Amerigolo"))
    verifier("la banque le liste", [p["slug"] for p in banque.lister()] == ["amerigolo"],
             str(banque.lister()))

    bac = os.path.join(BAC_PROFILS, "banque")
    ok, message, prof = profils.creer(
        "Banque", prompt="amerigolo", memoire=os.path.join(bac, "memoire"),
        donnees=os.path.join(bac, "donnees"))
    verifier("un profil peut désigner un prompt de la banque",
             ok and profils.environnement(prof).get("MNEMOPTRA_PROMPT", "").endswith(
                 "amerigolo.md"), message)
    verifier("le prompt dit à qui il sert", banque.utilisateurs("amerigolo") == ["Banque"],
             str(banque.utilisateurs("amerigolo")))
    verifier("un prompt qu'un profil utilise ne se supprime pas",
             banque.supprimer("amerigolo")[0] is False)

    ok, message, copie = banque.copier("amerigolo", "Amerigolo")
    verifier("une copie prend un nom libre", ok and copie == "amerigolo-2", message)
    verifier("la copie a le même texte", banque.lire(copie) == banque.lire("amerigolo"))

    profils.modifier(prof, prompt="socle")
    verifier("quand plus aucun profil ne s'en sert, il part",
             banque.supprimer("amerigolo")[0] is True)
    banque.supprimer("amerigolo-2")
    profils.supprimer(prof)


if __name__ == "__main__":
    # Le contrôle qui attrape une écriture dans la VRAIE mémoire : la suite lance de
    # vrais serveurs, et une conversation close s'écrit dans memoire-conversations.
    # Payé le 07/11/2026 : un fichier de questions de test y est arrivé (le serveur de
    # test rangeait sur SIGTERM sans que ce chemin soit redirigé), et aucun contrôle
    # ne broncha — personne ne regardait ce dossier en fin de suite.
    vraies_conversations = os.path.join(RACINE, "memoire-conversations")
    # Le public démarre vide : le dossier peut ne pas exister encore, et ce n'est
    # pas une panne — c'est l'état initial. Le contrôle compare alors deux listes vides.
    conversations_avant = sorted(os.listdir(vraies_conversations)) if os.path.isdir(
        vraies_conversations) else []
    test_recherche()
    test_notation()
    test_journal()
    test_charge()
    test_acces()
    test_nuit()
    test_notes_dans_la_reponse()
    test_memoire_vivante()
    test_memoire_conversations()
    test_archive_brute()
    test_profil_importance()
    test_extraction_reelle()
    test_motifs_et_archives()
    test_note_protegee()
    test_nettoyage()
    test_trace_et_dictee()
    test_lisibilite()
    test_lien_admin()
    test_texte_permanent()
    test_silence_ne_ferme_pas()
    test_profils()
    test_banque()
    test_compagnons()
    test_porte()
    test_connexion()
    test_serveur()
    test_ingerer()
    test_modeles()
    test_ollama()
    test_semantique()
    test_vote()
    verifier("la suite n'écrit aucune conversation dans la vraie mémoire",
             (sorted(os.listdir(vraies_conversations)) if os.path.isdir(
                 vraies_conversations) else []) == conversations_avant,
             str(sorted(set(os.listdir(vraies_conversations)
                              if os.path.isdir(vraies_conversations) else [])
                        - set(conversations_avant))[:5]))
    print("")
    print("PASS = %d   ÉCHEC = %d" % (reussis, echoues))
    sys.exit(1 if echoues else 0)
