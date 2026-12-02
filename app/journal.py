"""Le journal des souvenirs servis — la brique qui manque pour mesurer l'accès.

À chaque réponse, une ligne : quels souvenirs ont été servis, avec leur chemin, leur
section, leur genre et le poids qu'ils avaient ce jour-là. Au tour suivant, on regarde ce
que l'utilisateur a repris de lui-même : parmi les souvenirs servis la fois d'avant, ceux dont
un mot rare du titre ou de la section revient dans sa phrase.

Pourquoi un journal et pas seulement le compteur de rappels : notation.pointer() dit
combien de fois un document a été servi, jamais QUAND dans la conversation, ni ce qui a
suivi. Or l'accès d'un souvenir (est-ce qu'il revient, à quelle vitesse il s'efface) ne se
calcule que sur cette suite-là. Sans journal, aucune courbe n'est vérifiable.

Le fichier est en ajout seul (une ligne JSON par événement), hors Git, dans le dossier
d'état comme les compteurs d'usage : il change à chaque tour. MNEMOPTRA_DONNEES le redirige,
donc une suite de tests peut le poser dans un dossier temporaire.

Ce que ce journal ne sait pas encore dire : un souvenir que l'utilisateur évoque sans qu'il ait
été servi (l'événement « il en parle de lui-même » de la note). Il faudrait lire sa phrase
contre la mémoire entière, pas contre la dernière réponse : c'est l'étape suivante.
"""
import json
import os
import re
import threading
import unicodedata
from datetime import datetime

DONNEES = (os.environ.get("MNEMOPTRA_DONNEES")
           or os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra"))
FICHIER = os.path.join(DONNEES, "journal-souvenirs.jsonl")

LONGUEUR_MOT_RARE = 6
QUESTIONS_GARDEES = 20
TAILLE_COMPACTAGE = 512 * 1024      # « père » revient trop souvent pour prouver une reprise
VOIX = threading.Lock()

# Le vocabulaire du magasin lui-même : « conversation », « résumé », « fiche » apparaissent dans
# les titres et les sections, mais ils parlent de nos fichiers, jamais de sa vie. Les compter comme
# une reprise donnerait un chiffre flatteur et faux (vu au banc : « conversation » a fait une reprise).
MOTS_DU_MAGASIN = frozenset("""conversation conversations echange echanges resume resumes
section sections extrait extraits fichier fichiers memoire memoires note notes fiche fiches
souvenir souvenirs primordiale vivante etendue chronologie paragraphe chapitre""".split())

# Les mots qui ne disent rien de la mémoire : ils sont partout, donc ils ne prouvent rien.
MOTS_VIDES = frozenset("""alors aussi autre avec avoir beaucoup bien cela celle celui certain
comme comment dans depuis derrière devant dire donc dont elle elles encore enfin ensuite entre
être faire fait fois grand heure ici jamais leur lorsque mais même mieux moins moment n'est
parce parmi pendant peu plus plusieurs plutôt pour pourquoi presque quand quelque sans savoir
selon seulement serait ses siens sinon sujet suis surtout temps toujours toute toutes très
trouve trop vers voici voilà votre vous veut vrai vraiment""".split())


def sans_accent(texte):
    texte = unicodedata.normalize("NFD", (texte or "").lower())
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


def _mots(texte):
    """Les mots d'un titre, en minuscules, sans accent, assez longs pour être un indice."""
    sortie = []
    for mot in re.findall(r"[a-zà-ÿ']{3,}", sans_accent(texte)):
        mot = mot.strip("'")
        avant, _, apres = mot.partition("'")
        if len(avant) <= 2:          # l'atelier, d'un père, qu'il : le mot est celui d'après
            mot = apres
        if (len(mot) >= LONGUEUR_MOT_RARE and mot not in MOTS_VIDES
                and mot not in MOTS_DU_MAGASIN):
            sortie.append(mot)
    return sortie


def _mots_courants(texte):
    return set(re.findall(r"[a-zà-ÿ0-9]{3,}", sans_accent(texte)))


def _meme_question(a, b):
    """Deux fois la même question (ou presque) : il répète sa demande, il ne reprend rien.
    Sans cette garde, le banc comptait une reprise à chaque question rejouée."""
    premier, second = _mots_courants(a), _mots_courants(b)
    if not premier or not second:
        return False
    return len(premier & second) / float(len(premier | second)) >= 0.8


def signature(extrait):
    """Les mots qui identifient un extrait : titre et section, jamais le corps.
    Un corps contient tout, donc il ne prouve aucune reprise."""
    return _mots("%s %s" % (extrait.get("titre") or "", extrait.get("section") or ""))


def _compacter():
    """Ne garde les phrases de l'utilisateur que pour les derniers tours — le verrou est déjà tenu.

    Seule la dernière phrase sert (reconnaître une reprise) ; les garder toutes ferait un
    fichier qui grossit sans fin et qui retient ses mots pour rien. Les autres champs — quand,
    quels souvenirs ont été servis — ne bougent pas : l'accès, la charge et la nuit continuent
    de tout lire. Rend le nombre de phrases effacées.
    """
    lignes = lire()
    tours = [rang for rang, ligne in enumerate(lignes) if ligne.get("type") == "tour"]
    gardes = set(tours[-QUESTIONS_GARDEES:])
    effacees = 0
    for rang, ligne in enumerate(lignes):
        if rang not in gardes and ligne.get("question"):
            ligne["question"] = ""
            effacees += 1
    if not effacees:
        return 0
    temporaire = FICHIER + ".part"
    with open(temporaire, "w", encoding="utf-8") as flux:
        for ligne in lignes:
            flux.write(json.dumps(ligne, ensure_ascii=False) + chr(10))
    os.replace(temporaire, FICHIER)
    return effacees


def _ajouter(ligne):
    ligne["quand"] = ligne.get("quand") or datetime.now().isoformat(timespec="seconds")
    os.makedirs(DONNEES, exist_ok=True)
    with VOIX:
        with open(FICHIER, "a", encoding="utf-8") as fichier:
            fichier.write(json.dumps(ligne, ensure_ascii=False) + chr(10))
        try:
            if os.path.getsize(FICHIER) > TAILLE_COMPACTAGE:
                _compacter()
        except OSError:
            pass
    return ligne


def _dernier_tour():
    """Le dernier événement « tour », même si une ligne de reprise le suit.
    Sans ça, un arrêt entre les deux écritures ferait perdre une comparaison."""
    for ligne in reversed(lire(60)):
        if ligne.get("type") == "tour":
            return ligne
    return None


def tour_suivant():
    derniere = _dernier_tour()
    try:
        return int((derniere or {}).get("tour") or 0) + 1
    except (TypeError, ValueError):
        return 1


def noter_tour(question, extraits):
    """Ce qui a été servi dans cette réponse. Une ligne, jamais réécrite."""
    servis = []
    for extrait in extraits or []:
        chemin = (extrait.get("chemin") or "").strip()
        if not chemin:
            continue
        poids = extrait.get("poids")
        servis.append({"chemin": chemin,
                       "titre": (extrait.get("titre") or "").strip(),
                       "section": (extrait.get("section") or "").strip(),
                       "genre": extrait.get("genre") or "",
                       "poids": round(float(poids), 3) if isinstance(poids, (int, float)) else None,
                       "mots": signature(extrait)})
    if not servis:
        return {}
    return _ajouter({"type": "tour", "tour": tour_suivant(),
                     "question": (question or "")[:500], "servis": servis})


def reprendre(question, tour=None):
    """Ce que l'utilisateur a repris du tour d'avant, d'après les mots de sa phrase.

    Mesure grossière, et assumée : elle ne reconnaît une reprise que si un mot rare du
    titre ou de la section revient dans sa phrase. Un souvenir sans titre ni section
    (« vivante » : un fait par extrait) n'a pas de signature — il n'est donc jamais
    compté comme repris, ni comme non repris.
    """
    derniere = _dernier_tour()
    if not derniere:
        return []
    if _meme_question(question, derniere.get("question")):
        return []
    phrase = sans_accent(question or "")
    if not phrase:
        return []
    cibles = []
    for extrait in derniere.get("servis") or []:
        trouves = [mot for mot in (extrait.get("mots") or []) if re.search(r"\b" + re.escape(mot), phrase)]
        if trouves:
            cibles.append({"chemin": extrait.get("chemin"), "mots": trouves})
    if not cibles:
        return []
    _ajouter({"type": "reprise", "tour": tour or tour_suivant(),
              "du_tour": derniere.get("tour"), "cibles": cibles})
    return cibles


def lire(limite=None):
    lignes = []
    try:
        with open(FICHIER, encoding="utf-8") as fichier:
            for ligne in fichier:
                try:
                    objet = json.loads(ligne)
                except ValueError:
                    continue
                if isinstance(objet, dict):
                    lignes.append(objet)
    except OSError:
        return []
    return lignes[-limite:] if limite else lignes


def etat():
    """Ce que la page mémoire pourra afficher : combien de tours, combien de reprises."""
    lignes = lire()
    tours = [ligne for ligne in lignes if ligne.get("type") == "tour"]
    reprises = [ligne for ligne in lignes if ligne.get("type") == "reprise"]
    servis = sum(len(t.get("servis") or []) for t in tours)
    return {"fichier": FICHIER, "tours": len(tours), "servis": servis,
            "reprises": len(reprises),
            "dernier": (lignes[-1].get("quand") if lignes else "")}
