"""Le sens des mots : placer un texte sur une carte, rapprocher ce qui se ressemble.

Ollama porte le modèle (bge-m3) et le fait tourner sur le processeur : la carte
graphique reste aux modèles audio. Tout est mis en cache — une position calculée
une fois ne se recalcule que si le texte du souvenir a changé.

Si Ollama n'est pas lancé, on ne dit rien : la recherche reste lexicale, comme
avant. Un service absent ne doit pas casser ce qui marchait.
"""
import array
import base64
import json
import ollama
import os
import urllib.error
import urllib.request
import zlib

URL = "http://127.0.0.1:11434/api/embed"
MODELE = "bge-m3"
DIMENSIONS = 1024
LOT = 16

# Combien de passages on reclasse, et de quel poids. Mesuré le 29/10 : au-delà de
# 600 passages, le coût en Python pur (sans numpy) dépasse ce que la question
# gagne — et les faits à rattraper sont presque toujours dans les premiers.
SEUIL_ENTREE = 600

# Poids mesuré le 29/10 sur les 36 questions du banc (essais/mesure-recherche.py),
# servis / en tête : sans le sens 32/15, 2.0 → 31/13, 3.0 → 31/15, 4.0 → 31/17,
# 8.0 → 33/18, 10.0 → 33/18, 12.0 → 34/19, 14.0 → 34/19, 16.0 → 34/19 (452, 447
# et 451 caractères), 24.0 → 34/19 mais 607 caractères servis. La courbe plafonne
# à 12 : au-delà, on paie du contexte sans rien rattraper. Restent mesurés sans
# effet le même soir : baisser la fiche de synthèse ancienne (1.7 → 1.45) ou
# monter l'archive approuvée (1.35 → 1.45), et trois façons d'élargir les
# candidats par le sens (balayage complet, complément en bas de liste,
# élargissement quand les mots ne trouvent presque rien) — toutes coûtent au
# moins une bonne réponse : le sens reclasse ce que les mots ont trouvé, il ne
# remplace pas leurs candidats, et servir plus d'extraits pour servir plus large
# remplit la place de passages hors sujet.
#
# Remesuré le 03/11/2026, et le résultat est le même, pour une raison qui manquait :
# le sens SAIT trouver seul (par le sens seul, « 120 m² » est au 2e rang pour « ma
# maison, elle fait quelle surface ? », « Calonges » au 4e, « 140 » au 3e, alors que
# le mélange les laisse aux 22e, 64e et 39e rangs). Mais l'ajouter aux candidats, à
# volume égal de passages servis (onze) : 31 servis sur 36 avec, 32 sans. Un ajout
# prend la place d'un passage que les mots avaient trouvé juste. Le sens ne sert donc
# qu'à trier — et pour trouver vraiment, il faudrait un second étage qui LIT les
# passages : essayé le même soir avec un appel court au modèle, 2,19 s par réponse,
# 20 appels sur 36 questions, zéro gain (il ne peut choisir que parmi les douze qu'on
# lui montre, les manquants étant aux rangs 10 à 64). Cette piste a été suivie puis
# fermée le 04/11/2026 : le modèle qui lit donne 70 quand le vote du sens et des mots
# donne 85 (voir vote.py et docs/ESSAIS-NUIT-2026-11-03.md).
POIDS = 12.0
MILIEU = 0.45


def disponible():
    """Le modèle répond-il ? (deux secondes, sans rien charger s'il tourne déjà)"""
    return ollama.disponible()


def _appeler(textes):
    # keep_alive : sans lui, Ollama oublie le modèle au bout de 5 min et la
    # question suivante repayait 22 s de chargement (mesuré le 11/11/2026).
    corps = json.dumps({"model": MODELE, "input": list(textes),
                        "options": {"num_gpu": 0},
                        "keep_alive": ollama.GARDE}).encode("utf-8")
    requete = urllib.request.Request(URL, data=corps,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(requete, timeout=600) as reponse:
        return json.load(reponse)["embeddings"]


def _empreinte(texte):
    return "%08x" % zlib.crc32(texte.encode("utf-8"))


def _cle(document):
    return document["chemin"] + "|" + str(document.get("debut", 0))


def _pack(vecteur):
    return base64.b64encode(array.array("f", vecteur).tobytes()).decode("ascii")


def _unpack(texte):
    # On garde un tableau de flottants (4 octets par dimension) et non une liste
    # Python : 5 000 passages tiennent alors en 20 Mo au lieu de 300.
    return array.array("f", base64.b64decode(texte))


def charger(chemin_cache):
    try:
        with open(chemin_cache, encoding="utf-8") as fichier:
            brut = json.load(fichier)
    except (OSError, ValueError):
        return {}
    if brut.get("modele") != MODELE:
        return {}
    for entree in brut["entrees"].values():
        entree["v"] = _unpack(entree["v"])
    return brut["entrees"]


def enregistrer(entrees, chemin_cache):
    os.makedirs(os.path.dirname(chemin_cache) or ".", exist_ok=True)
    brut = {"modele": MODELE, "dimensions": DIMENSIONS,
            "entrees": {c: {"e": e["e"], "v": _pack(e["v"])} for c, e in entrees.items()}}
    temporaire = chemin_cache + ".partiel"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        json.dump(brut, fichier)
    os.replace(temporaire, chemin_cache)


def construire(documents, chemin_cache, progres=None):
    """Place chaque passage sur la carte. Ne recalcule que ce qui a changé."""
    entrees = charger(chemin_cache)
    a_faire = [d for d in documents
               if _cle(d) not in entrees or entrees[_cle(d)]["e"] != _empreinte(d["texte"])]
    faits = 0
    for debut in range(0, len(a_faire), LOT):
        lot = a_faire[debut:debut + LOT]
        vecteurs = _appeler([d["texte"] for d in lot])
        for document, vecteur in zip(lot, vecteurs):
            entrees[_cle(document)] = {"e": _empreinte(document["texte"]), "v": vecteur}
        faits += len(lot)
        # On écrit au fur et à mesure : une carte de 13 minutes qui s'interrompt
        # ne doit pas tout perdre, seulement le dernier lot.
        if faits % (LOT * 25) < LOT:
            enregistrer(entrees, chemin_cache)
        if progres:
            progres(faits, len(a_faire))
    enregistrer(entrees, chemin_cache)
    return entrees, faits


def appliquer(question, notes, documents, entrees, poids=POIDS, seuil=SEUIL_ENTREE):
    """Réordonne les premiers passages par leur proximité de sens avec la question.

    ATTENTION (revue du 02/12/2026) : l'application ne passe plus par ici. Le
    rappel réel est vote.py, qui compare la question à TOUS les vecteurs. Cette
    fonction est un outil de banc (le seuil de 600 et le poids de 12 datent d'un
    temps où la comparaison était faite en Python pur, sans numpy).

    notes : liste de (score, position) triée. On n'y touche que sur les premiers,
    le reste garde son ordre derrière.
    """
    if not entrees or not notes:
        return notes
    if not ollama.pret(MODELE):
        # Le port Windows est fermé : la connexion ne serait pas refusée mais
        # suspendue (127 s le 11/11/2026, une question « qui réfléchit »). On
        # réveille Ollama en fond, et cette question reste aux mots.
        ollama.assurer(MODELE)
        return notes
    try:
        vecteur = _appeler([question])[0]
    except Exception:
        # Le modele d'embeddings a disparu ou ne repond plus (cas du 01/11/2026 :
        # bge-m3 absent du serveur Ollama). La recherche reste celle des mots,
        # exactement comme le promet l'en-tete de ce fichier : un service qui
        # manque ne doit pas transformer une question en « panne du serveur ».
        return notes
    gardes = notes[:seuil]
    restants = notes[seuil:]
    reclasses = []
    for score, position in gardes:
        document = documents[position]
        entree = entrees.get(_cle(document))
        if not entree:
            reclasses.append((score, position))
            continue
        autre = entree["v"]
        produit = 0.0
        carre_a = 0.0
        carre_b = 0.0
        for a, b in zip(vecteur, autre):
            produit += a * b
            carre_a += a * a
            carre_b += b * b
        if not carre_a or not carre_b:
            reclasses.append((score, position))
            continue
        cosinus = produit / ((carre_a ** 0.5) * (carre_b ** 0.5))
        reclasses.append((score * (1.0 + poids * (cosinus - MILIEU)), position))
    reclasses.sort(reverse=True)
    return reclasses + restants
