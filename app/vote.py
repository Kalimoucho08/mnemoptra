"""Les deux recherches votent.

Le sens ne sert plus seulement à trier ce que les mots ont trouvé : il cherche, sur
toute la mémoire. Les mots cherchent aussi. Les deux classements votent — deux voix
pour le sens, une pour les mots — et on sert les premiers du vote.

Mesuré le 04/11/2026 sur cent questions réelles (essais/banc-final.py) : 88 bons
passages sur 98 dans les vingt servis, contre 65 pour les mots seuls.

Sans numpy, ou sans carte des sens, on rend exactement la recherche d'avant : une
brique qui manque ne doit pas dégrader le service.
"""
import os
import re

import ollama
import recherche
import semantique
import vecteurs

SERVIS = 20
PROFONDEUR = 20
POIDS_SENS = 2.0
LISSE = 60
REFAIRE_AU_BOUT_DE = 200
# Plancher de similarite pour le sens. Mesure du 02/12/2026 sur 24 questions :
# les 18 questions dont la reponse EST dans la memoire ont un cosinus maximal de
# 0,564 au pire (mediane 0,616) ; les 6 questions dont la reponse N'EST PAS dans
# la memoire plafonnent a 0,509. A 0,55, les 18 passent et aucune des 6.
# C'est ce plancher qui rend possible le cas « rien de precis » : sans lui, le
# sens rendait toujours vingt voisins, meme pour la capitale du Japon.
PLANCHER_SENS = float(os.environ.get("MNEMOPTRA_PLANCHER", "0.55"))

_garde = {"signature": None, "taille": 0, "matrice": None, "lignes": None, "cles": None}


def _numpy():
    try:
        import numpy
    except Exception:
        return None
    return numpy


def _carte(documents, entrees):
    """La mémoire sur une matrice, et de quoi passer d'une ligne du calcul à une position."""
    numpy = _numpy()
    if numpy is None or not entrees:
        return None
    signature = (id(entrees), len(documents))
    if (_garde["signature"] == signature
            and abs(len(entrees) - _garde["taille"]) < REFAIRE_AU_BOUT_DE):
        return _garde
    lignes, positions, cles = [], [], {}
    for position, document in enumerate(documents):
        cle = vecteurs._cle(document)
        entree = entrees.get(cle)
        if not entree:
            continue
        positions.append(position)
        lignes.append(entree["v"])
        cles[cle] = position
    if not lignes:
        return None
    matrice = numpy.array(lignes, dtype=numpy.float32)
    matrice /= numpy.maximum(numpy.linalg.norm(matrice, axis=1, keepdims=True), 1e-9)
    _garde.update(signature=signature, taille=len(entrees), matrice=matrice,
                  lignes=positions, cles=cles)
    return _garde


def _scores(question, garde):
    """Le cosinus de la question avec chaque passage, ou None si le modèle se tait."""
    numpy = _numpy()
    if not ollama.pret(vecteurs.MODELE):
        # Le port d'Ollama est fermé : la connexion ne serait pas refusée mais
        # suspendue (127 s le 11/11/2026, une question « qui réfléchit »). On
        # réveille en fond, et le vote se tait : les mots suffisent.
        ollama.assurer(vecteurs.MODELE)
        return None
    try:
        vecteur = numpy.array(vecteurs._appeler([question])[0], dtype=numpy.float32)
    except Exception:
        # Le modèle d'embeddings ne répond plus : le vote se tait, les mots restent.
        return None
    norme = float(numpy.linalg.norm(vecteur))
    if not norme:
        return None
    vecteur /= norme
    return garde["matrice"] @ vecteur


def par_le_sens(question, documents, entrees, profondeur=PROFONDEUR, seuil=PLANCHER_SENS):
    """Les passages les plus proches du sens de la question (positions dans la mémoire)."""
    garde = _carte(documents, entrees)
    if garde is None:
        return []
    scores = _scores(question, garde)
    if scores is None:
        return []
    numpy = _numpy()
    ordre = numpy.argsort(-scores)[:profondeur]
    return [garde["lignes"][int(i)] for i in ordre
            if float(scores[int(i)]) >= seuil]


def melanger(sens, mots, profondeur=PROFONDEUR, poids=POIDS_SENS, lisse=LISSE):
    """Le vote : deux voix pour le sens, une pour les mots. Rend (position, points), du plus fort au plus faible.

    Deux voix et non une : mesuré sur cent questions, 2:1 donne 84 là où 1:1 donne 79. De
    2:1 à 6:1 et de 20 à 200 pour le lissage, le résultat ne bouge plus (mesures du
    03/11/2026) — ce n'est pas un réglage fragile.
    """
    points = {}
    for liste, voix in ((sens, poids), (mots, 1.0)):
        for rang, position in enumerate(list(liste)[:profondeur], 1):
            points[position] = points.get(position, 0.0) + voix / (lisse + rang)
    return sorted(points.items(), key=lambda couple: -couple[1])


def chercher(question, ix, nombre=SERVIS, profond=False):
    """La recherche de Mnemoptra : les mots, le sens, et le vote des deux."""
    resultat = dict(ix.chercher(question, nombre=PROFONDEUR, plafond=PROFONDEUR,
                                profond=profond, sens=False))
    entrees = semantique.entrees()
    garde = _carte(ix._documents, entrees)
    if garde is None:
        # Pas de carte ou pas de numpy : la recherche d'avant, telle quelle.
        resultat["extraits"] = resultat["extraits"][:nombre]
        resultat["vote"] = False
        return resultat
    # Le cosinus maximal sert au-dehors (serveur) à décider s'il faut avouer
    # qu'on n'a rien : il est calculé une seule fois, ici.
    sens = []
    resultat["cosinus_max"] = None
    scores = _scores(question, garde)
    if scores is not None:
        numpy = _numpy()
        resultat["cosinus_max"] = round(float(scores.max()), 3)
        ordre = numpy.argsort(-scores)[:PROFONDEUR]
        sens = [garde["lignes"][int(i)] for i in ordre
                if float(scores[int(i)]) >= PLANCHER_SENS]
    mots = []
    for extrait in resultat["extraits"]:
        position = garde["cles"].get(vecteurs._cle(extrait))
        if position is not None:
            mots.append(position)
    melange = melanger(sens, mots)
    extraits = []
    for position, points in melange[:nombre]:
        extrait = dict(ix._documents[position])
        extrait["score"] = round(points, 3)
        extrait["genre_lisible"] = recherche.GENRES_LISIBLES.get(
            extrait["genre"], extrait["genre"])
        extraits.append(extrait)
    # « Qui est X ? » demande le portrait, et le portrait vit dans la fiche (leçon du
    # 27/10/2026 : la question ouvrait sur un garage). La règle de la recherche
    # ordinaire s'applique donc aussi au vote.
    if re.match(r"^\s*qui\s+(est|sont|c'?est|était|étaient)\b", question or "", re.IGNORECASE):
        fiches = [e for e in extraits if e["genre"] in ("primordiale", "etendue")]
        if fiches:
            extraits = [fiches[0]] + [e for e in extraits if e is not fiches[0]]
    resultat["extraits"] = extraits
    resultat["vote"] = True
    return resultat
