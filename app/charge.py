"""La charge émotionnelle — troisième étape des poids vivants.

Un souvenir ne pèse pas seulement ce que sa note dit le jour où elle a été écrite. Quand il
revient pendant que l'utilisateur parle de choses qui comptent, il prend un peu de poids : plus tard,
il remontera plus tôt et sera abordé avec plus de précaution. C'est la charge C (0 à 2), qui
s'ajoute à l'intensité notée (1 à 5).

Trois choses la font monter, et il faut les trois (note §7) :
- le souvenir a été servi dans les trois tours qui précèdent (fenêtre de reconsolidation) ;
- la phrase de l'utilisateur porte une émotion (lexique fermé, celui de la notation) ;
- il n'a pas déjà monté aujourd'hui (une hausse par jour au plus).

Le rythme retenu le 31/10/2026, après sa réponse « plus vite que trois semaines » : +0,2 par
jour de hausse, donc le plein poids en une dizaine de jours de conversations chargées. Et une
descente : passé trente jours sans être ni servi ni repris, la charge redescend de 0,05 par
jour. Sans elle, une charge qui monte vite resterait gonflée pour toujours — ce serait un
moteur d'émotion, pas une mémoire.

Comme l'accès, tout se recalcule depuis le journal : aucun état écrit, donc rien à
désynchroniser. Et MNEMOPTRA_CHARGE=non rend le moteur comme avant.

Ce que ce module ne fait pas : la passe de nuit du §10 (un modèle relit la journée pour
attribuer la charge fine). Ici, seule la détection par lexique compte — c'est le garde-fou :
un mot d'émotion dans sa phrase, pas une humeur devinée par un modèle.
"""
import datetime
import os
import re
import threading

import journal
import notation

HAUSSE = 0.2             # par jour de hausse
PLAFOND = 2.0
FENETRE = 3              # tours de reconsolidation
DESCENTE_APRES = 30      # jours sans usage avant que la charge redescende
DESCENTE = 0.05
TOLERANCE = 0.01
_CACHE = {"cle": None, "valeurs": {}}
VERROU = threading.Lock()

# Le lexique vient de la notation (les mêmes mots qui devinent le thème), plus ce qui dit un
# état sans être un thème : c'est volontairement fermé, et volontairement petit.
_MOTS = {
    "deuil": ("père", "papa", "mère", "maman", "obsèques", "crémation", "hommage", "deuil",
              "mort", "morte", "décès", "enterré", "cimetière", "vide"),
    "peur": ("peur", "angoisse", "inquiet", "inquiétude", "cauchemar", "panique", "terreur"),
    "colere": ("colère", "en colère", "furieux", "haine", "rage", "injustice", "révolte"),
    "tristesse": ("triste", "tristesse", "chagrin", "pleuré", "pleurs", "larme", "abattu",
                  "déprimé", "seul", "solitude"),
    "honte": ("honte", "humiliation", "gêne", "coupable", "culpabilité", "regret"),
    "joie": ("joie", "heureux", "bonheur", "fier", "fierté", "content", "rire", "rire aux éclats"),
}
_EMOTION = re.compile("|".join("|".join(re.escape(mot) for mot in mots)
                               for mots in _MOTS.values()), re.IGNORECASE)


def actif():
    return (os.environ.get("MNEMOPTRA_CHARGE") or "oui").strip().lower() not in (
        "non", "0", "off", "false")


def porte_une_emotion(texte):
    """Vrai quand la phrase porte un mot d'émotion du lexique fermé."""
    return bool(texte and _EMOTION.search(texte))


def _quand(valeur):
    if not valeur:
        return None
    if isinstance(valeur, datetime.datetime):
        return valeur
    texte = str(valeur).strip()
    for forme in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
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


def _calculer(maintenant):
    """La charge de chaque souvenir, rejouée depuis le journal.

    On avance tour par tour. Quand la phrase d'un tour porte une émotion, les souvenirs servis
    aux trois tours d'avant prennent 0,2 — une fois par jour au plus, et jamais au-delà de 2.
    """
    lignes = journal.lire()
    tours = [tour for tour in lignes
             if tour.get("type") == "tour" and _quand(tour.get("quand"))]
    tours.sort(key=lambda tour: _quand(tour.get("quand")))
    serve = {}
    vus = {}
    dernier = {}
    charges = {}
    fenetre = []                      # les trois derniers tours, du plus ancien au plus récent
    for ligne in tours:
        quand = _quand(ligne.get("quand"))
        chemins = [e.get("chemin") for e in (ligne.get("servis") or []) if e.get("chemin")]
        for chemin in chemins:
            serve[chemin] = serve.get(chemin, 0) + 1
            dernier[chemin] = max(dernier.get(chemin) or quand, quand)
        if porte_une_emotion(ligne.get("question")):
            for bloc in fenetre:
                for chemin in bloc.get("chemins") or []:
                    jour = quand.date()
                    if vus.get(chemin) == jour:
                        continue
                    vus[chemin] = jour
                    charges[chemin] = min(PLAFOND, charges.get(chemin, 0.0) + HAUSSE)
        fenetre.append({"chemins": chemins, "quand": quand})
        fenetre = fenetre[-FENETRE:]
    for chemin, charge in list(charges.items()):
        if not charge:
            continue
        dt = (maintenant - dernier.get(chemin, maintenant)).days
        if dt > DESCENTE_APRES:
            charge = max(0.0, charge - DESCENTE * (dt - DESCENTE_APRES))
        charges[chemin] = round(charge, 4)
    return charges, serve


def _cle(maintenant):
    return (_mtime(journal.FICHIER), _mtime(notation.FICHIER_NOTES),
            maintenant.date().isoformat())


def _rafraichir(maintenant=None):
    maintenant = maintenant or datetime.datetime.now()
    cle = _cle(maintenant)
    with VERROU:
        if _CACHE["cle"] != cle:
            valeurs, _ = _calculer(maintenant)
            _CACHE["valeurs"] = valeurs
            _CACHE["cle"] = cle
        return _CACHE["valeurs"]


def valeur(chemin, maintenant=None):
    """La charge ajoutée à un souvenir, de 0 à 2."""
    if not actif():
        return 0.0
    return _rafraichir(maintenant).get(chemin, 0.0)


def intensite(chemin, maintenant=None):
    """L'intensité effective : la note (1 à 5) plus la charge, plafonnée à 5."""
    note = (notation.toutes() or {}).get(chemin) or {}
    notee = note.get("intensite")
    if not isinstance(notee, (int, float)):
        return None
    return round(min(5.0, float(notee) + valeur(chemin, maintenant)), 4)


def facteur(chemin, maintenant=None):
    """Ce que la charge fait au poids d'un souvenir : son intensité effective, rapportée à la note.

    Le poids d'un souvenir vaut 1,2 + 0,12 × intensité (recherche.py). On rapporte l'intensité
    chargée à l'intensité notée, donc une fiche sans intensité ne bouge pas.
    """
    if not actif():
        return 1.0
    charge = valeur(chemin, maintenant)
    if charge <= 0:
        return 1.0
    note = (notation.toutes() or {}).get(chemin) or {}
    notee = note.get("intensite")
    if not isinstance(notee, (int, float)):
        return 1.0
    avant = 1.2 + 0.12 * float(notee)
    apres = 1.2 + 0.12 * min(5.0, float(notee) + charge)
    return round(apres / avant, 4)


def etat(maintenant=None):
    """Ce que la page mémoire pourra dire : combien de souvenirs ont pris du poids."""
    maintenant = maintenant or datetime.datetime.now()
    if not actif():
        return {"actif": False, "raison": "MNEMOPTRA_CHARGE=non", "charges": 0}
    valeurs = _rafraichir(maintenant)
    bougees = {c: v for c, v in valeurs.items() if v > 0}
    return {"actif": True, "charges": len(bougees),
            "plafond": PLAFOND, "hausse": HAUSSE,
            "total": round(sum(bougees.values()), 3)}


def vider_cache():
    with VERROU:
        _CACHE["cle"] = None
        _CACHE["valeurs"] = {}
