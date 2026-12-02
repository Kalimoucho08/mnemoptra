"""Le rappel dans les conversations brutes : ce qui a été dit, mot pour mot.

La mémoire de Mnemoptra est une mémoire d'ami - ce qui a été jugé digne d'être
retenu. Les conversations archivées gardent tout ce qui s'est dit, et rien n'en
est cherché aujourd'hui : mesuré le 02/12/2026, aucun des passages indexés ne
vient des archives.

Ce module les fouille, mais seulement sur demande explicite : le miroir est un ami,
pas un magnétophone. Une question ordinaire ne déclenche rien, et la fouille
n'écrit rien, ne met rien en cache, ne fait grossir aucun index.

Mesuré le 02/12/2026 sur 31 conversations archivées (741 tours, 339 passages de
800 caractères) : la fouille par les mots prend 0,1 ms.
"""
import glob
import json
import math
import os
import re
import unicodedata

DOSSIER = "~/.local/share/mnemoptra/conversations"
MOTIF = re.compile(r"[a-z0-9']{3,}")
TAILLE = 800
NOMBRE = 3

DEMANDES = (
    r"rappel d'archives?",
    r"dans (?:ma |mes |la |les )?vieilles? conversations?",
    r"dans l'archive",
    r"dit exactement",
    r"mot pour mot",
)

VIDES = set("""avec dans pour mais elle nous vous ils elles que qui quoi dont cest
etre avoir fait faire plus tres bien tout tous toute toutes meme aussi comme
quand alors donc car son sa ses leur leurs mon ma mes ton ta tes ceci cela celui
celle ceux celles etait suis es est sont ai as a ont aurais etais
""".split())


def _dossier(dossier=None):
    return os.path.expanduser(dossier or os.environ.get("MNEMOPTRA_ARCHIVES") or DOSSIER)


def _sans_accent(texte):
    decompose = unicodedata.normalize("NFD", texte)
    return "".join(c for c in decompose if unicodedata.category(c) != "Mn")


def _mots(texte):
    return [mot for mot in MOTIF.findall(_sans_accent(texte).lower()) if mot not in VIDES]


def est_demande(question):
    """Vrai si l utilisateur demande explicitement un rappel dans les archives.

    Comparaison litterale, sans score : soit la tournure est la, soit elle n'y
    est pas. Une dictee qui deforme un mot ne declenche rien - l'erreur tombe du
    bon cote, le miroir repond alors normalement.
    """
    texte = _sans_accent((question or "").lower())
    return any(re.search(motif, texte) for motif in DEMANDES)


def lire(dossier=None):
    """Les tours archives, du plus ancien au plus recent."""
    tours = []
    for chemin in sorted(glob.glob(os.path.join(_dossier(dossier), "archive-*.jsonl"))):
        try:
            with open(chemin, encoding="utf-8", errors="ignore") as fichier:
                for ligne in fichier:
                    ligne = ligne.strip()
                    if not ligne:
                        continue
                    try:
                        objet = json.loads(ligne)
                    except ValueError:
                        continue
                    if not isinstance(objet, dict):
                        continue
                    texte = (objet.get("texte") or "").strip()
                    if texte:
                        tours.append({"quand": str(objet.get("quand") or ""),
                                      "role": str(objet.get("role") or ""),
                                      "texte": texte})
        except OSError:
            continue
    return tours


def _nom(role):
    return {"moi": "Toi", "miroir": "Mnemoptra"}.get(role, role or "?")


def decouper(tours, taille=TAILLE):
    """Des passages de taille caracteres, chacun avec sa date et ses auteurs."""
    passages, courant, quand, roles = [], [], "", []
    for tour in tours:
        ligne = "%s : %s" % (_nom(tour["role"]), tour["texte"])
        if courant and sum(len(m) + 1 for m in courant) + len(ligne) > taille:
            passages.append({"quand": quand, "roles": roles, "texte": "\n".join(courant)})
            courant, quand, roles = [], "", []
        if not courant:
            quand = tour["quand"]
        roles.append(_nom(tour["role"]))
        courant.append(ligne)
    if courant:
        passages.append({"quand": quand, "roles": roles, "texte": "\n".join(courant)})
    return passages


def chercher(question, nombre=NOMBRE, dossier=None):
    """Les passages les plus proches par les mots (BM25). Ne lit que des fichiers."""
    passages = decouper(lire(dossier))
    if not passages:
        return []
    jetons = [_mots(p["texte"]) for p in passages]
    longueurs = [len(liste) for liste in jetons]
    moyenne = sum(longueurs) / max(len(longueurs), 1)
    documents = {}
    for liste in jetons:
        for mot in set(liste):
            documents[mot] = documents.get(mot, 0) + 1
    total = len(passages)
    requete = _mots(question or "")
    scores = []
    for i, liste in enumerate(jetons):
        compte = {}
        for mot in liste:
            compte[mot] = compte.get(mot, 0) + 1
        score = 0.0
        for mot in requete:
            frequence = compte.get(mot, 0)
            if not frequence:
                continue
            idf = math.log(1 + (total - documents[mot] + 0.5) / (documents[mot] + 0.5))
            score += idf * frequence * 2.5 / (
                frequence + 1.5 * (1 - 0.75 + 0.75 * longueurs[i] / (moyenne or 1)))
        if score:
            scores.append((score, i))
    scores.sort(reverse=True)
    return [passages[i] for _, i in scores[:nombre]]


def extraits(question, nombre=NOMBRE, dossier=None):
    """Les passages prets pour le prompt, marques comme extraits bruts."""
    trouves = chercher(question, nombre=nombre, dossier=dossier)
    resultat = []
    for passage in trouves:
        quand = passage["quand"][:10]
        auteurs = " et ".join(dict.fromkeys(passage["roles"]))
        resultat.append({
            "chemin": "archives",
            "section": "archive brute",
            "titre": "%s · %s" % (quand or "date inconnue", auteurs),
            "texte": passage["texte"],
            "date": quand,
            "genre": "archive",
            "proche": True,
        })
    return resultat
