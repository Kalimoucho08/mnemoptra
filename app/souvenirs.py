"""Consolidation du fil en souvenirs datés — la mémoire qui apprend des échanges.

Un ami ne retient pas tout : il retient ce qui a compté. Après un moment de
conversation, on demande au modèle de sortir zéro à trois souvenirs (un moment,
une émotion, une décision, une confidence), avec leur intensité. Ils sont écrits
en Markdown dans memoire-episodique/ et deviennent cherchables comme le reste.
"""
import difflib
import faits as memoire_vivante
import json
import os
import re
import unicodedata
from datetime import date

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Les essais écrivent ailleurs : la mémoire réelle ne doit jamais se nourrir
# des conversations de test (leçon du 26/10 : de faux souvenirs « Camille »).
DOSSIER = (os.environ.get("MNEMOPTRA_SOUVENIRS")
           or os.path.join(RACINE, "memoire-episodique"))


def _slug(texte, longueur=48):
    texte = unicodedata.normalize("NFD", texte.lower())
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    texte = re.sub(r"[^a-z0-9]+", "-", texte).strip("-")
    return texte[:longueur] or "souvenir"


def _proche(texte, corps):
    return difflib.SequenceMatcher(None, texte, corps).ratio() > 0.65


def deja_la(souvenir):
    if not os.path.isdir(DOSSIER):
        return False
    for nom in os.listdir(DOSSIER):
        if not nom.endswith(".md"):
            continue
        with open(os.path.join(DOSSIER, nom), encoding="utf-8") as fichier:
            existant = fichier.read()
        corps = existant.split(chr(10) + "---", 1)[-1]
        if _proche(souvenir["resume"], corps):
            return True
    return False


def ecrire(souvenir, jour):
    os.makedirs(DOSSIER, exist_ok=True)
    if deja_la(souvenir):
        return None
    base = os.path.join(DOSSIER, jour + "-" + _slug(souvenir["titre"]))
    chemin = base + ".md"
    compteur = 2
    while os.path.exists(chemin):
        chemin = "%s-%d.md" % (base, compteur)
        compteur += 1
    entete = chr(10).join([
        "---",
        "titre: " + str(souvenir["titre"]),
        "date: " + jour,
        "type: souvenir",
        "emotion: " + str(souvenir.get("emotion", "")),
        "intensite: " + str(souvenir.get("intensite", "")),
        "verifie: non",
        "source: conversation du " + jour,
        "ajoute_le: " + date.today().isoformat(),
        "---",
        "",
        "",
    ])
    corps = souvenir["resume"].strip()
    if souvenir.get("citation"):
        corps += chr(10) + chr(10) + "> « " + souvenir["citation"].strip() + " »"
    with open(chemin, "w", encoding="utf-8") as fichier:
        fichier.write(entete + corps + chr(10))
    return chemin


def consolider(tours, extraire, extraire_faits=None, compte=None):
    """tours : tours du fil non encore consolidés. Rend la liste des fichiers écrits.

    Les faits durables sont demandés **même quand aucun souvenir ne se dégage** :
    un échange sans moment marquant peut apprendre quelque chose de durable. La
    demande de faits était derrière un retour anticipé (« pas de souvenir, donc
    rien »), et un fait d'importance 1 était jeté sans le dire (constaté le
    27/10 en relisant ce code).
    """
    compte = compte if compte is not None else {}
    compte.clear()
    compte.update({"souvenirs": 0, "faits_proposes": 0, "faits_ecrits": 0,
                   "refuses_citation": 0, "hypotheses": 0, "doublons": 0,
                   "remplaces": 0})
    if not tours:
        return []
    aujourdhui = date.today().isoformat()
    ecrits = []
    proposes = extraire(tours, aujourdhui)
    if proposes is None:
        # L extraction n a pas abouti (panne reseau, cle refusee) : ce n est pas
        # « rien a retenir ». On le dit a l appelant, qui ne fera pas avancer le
        # curseur — sinon une soiree entiere est perdue en silence.
        compte["echec"] = 1
        return None
    proposes = proposes or []
    for souvenir in proposes[:3]:
        if not souvenir.get("titre") or not souvenir.get("resume"):
            continue
        chemin = ecrire(souvenir, aujourdhui)
        if chemin:
            ecrits.append(chemin)
    compte["souvenirs"] = len(ecrits)
    # Ce qui est durable sur lui se dépose dans la mémoire vivante : une ligne
    # datée, avec sa source, sans rien demander ni rien effacer. Trois
    # garde-fous : la citation exacte, pas d'hypothèse, pas de doublon.
    if extraire_faits:
        # Ce qu il a deja note part avec la demande : le modele peut dire qu un
        # fait est contredit. On ne supprime rien, on barre l ancien, date.
        connus = memoire_vivante.recents(20)
        try:
            durables = extraire_faits(tours, aujourdhui, connus)
            if durables is None:
                compte["echec"] = 1
                return None
        except TypeError:
            # Une extraction qui ne prend pas la liste (un essai, un autre
            # appelant) : on la rappelle sans elle. Une panne, elle, n'écrit
            # rien et se dit : le curseur ne doit pas avancer sur des tours
            # dont personne n'a lu l'extraction (revue du 03/12/2026).
            try:
                durables = extraire_faits(tours, aujourdhui)
            except Exception as erreur:
                compte["erreur"] = "%s: %s" % (type(erreur).__name__, str(erreur)[:120])
                compte["echec"] = 1
                return None
        except Exception as erreur:
            # Une panne ne se tait plus : rendue comme « rien de neuf », elle
            # faisait avancer le curseur sur des tours que personne n'avait lus
            # (revue du 03/12/2026).
            compte["erreur"] = "%s: %s" % (type(erreur).__name__, str(erreur)[:120])
            compte["echec"] = 1
            return None
        if durables is None:
            compte["echec"] = 1
            return None
        compte["faits_proposes"] = len(durables)
        for fait in durables[:3]:
            if not isinstance(fait, dict):
                continue
            texte = " ".join(str(fait.get("texte") or "").split())
            if len(texte) < 12 or memoire_vivante.hesite(texte):
                compte["hypotheses"] += 1
                continue
            if not memoire_vivante.citation_existe(fait.get("citation"), tours):
                compte["refuses_citation"] += 1
                continue
            try:
                importance = int(fait.get("importance", 1))
            except (TypeError, ValueError):
                importance = 1
            ecrit = memoire_vivante.ajouter(texte, origine="conversation du " + aujourdhui,
                                        importance=importance)
            if ecrit:
                compte["faits_ecrits"] += 1
            else:
                compte["doublons"] += 1
            remplace = fait.get("remplace")
            if ecrit and remplace not in (None, "", 0):
                try:
                    numero = int(remplace)
                except (TypeError, ValueError):
                    numero = None
                # Un numero invente ne doit pas barrer un fait vrai : on ne
                # remplace qu'un fait montre au modele, et la citation du fait
                # nouveau a deja ete verifiee plus haut.
                connus_numeros = set()
                for connu in connus or []:
                    try:
                        connus_numeros.add(int(connu.get("numero")))
                    except (TypeError, ValueError):
                        pass
                if numero is not None and numero in connus_numeros:
                    memoire_vivante.annuler(numero, "remplacé par : " + texte[:80])
                    compte["remplaces"] += 1
                else:
                    compte["remplace_refuse"] = compte.get("remplace_refuse", 0) + 1
    return ecrits
