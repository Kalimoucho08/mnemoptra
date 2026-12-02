"""Comment l'utilisateur parle, et ce qu'il attend de toi — les traits de sa voix.

Ce fichier n'est **pas** sa fiche de personnage : celle-là, il l'a écrite, et la
machine n'y touche jamais. Ici, la machine ajoute ce qu'elle remarque à l'usage
— sa façon de parler, ce qui le froisse, ce qu'il ne supporte pas qu'on fasse —
une ligne datée par trait, chacune citant la conversation d'où elle vient.

Trente lignes au plus, 2 700 caractères : plein, il faut fusionner ou retirer
avant d'ajouter. Le fichier vit dans memoire-vivante/, donc il se lit et se
corrige depuis la page « sa mémoire », sans toucher au code.

Forme d'une ligne (trois champs séparés par « | ») :

    - 2026-11-02 | Il coupe ses phrases et reprend ; ne pas finir à sa place. | d'après la conversation du 2 novembre
"""
import datetime
import os

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.environ.get("MNEMOPTRA_TRAITS") or os.path.join(
    RACINE, "memoire-vivante", "personnage-traits.md")
COPIES = os.environ.get("MNEMOPTRA_PERSONNAGES") or os.path.join(
    RACINE, "memoire-vivante", "personnages")

PLAFOND = 2700           # caractères, comme la conception
LIGNES_MAX = 30          # au-delà, il faut fusionner ou oublier
NOUVELLES_MAX = 3        # trois lignes nouvelles par passage, pas plus

INTITULE = ("COMMENT IL PARLE, ET CE QU'IL ATTEND DE TOI — des traits observés à l'usage, "
            "pas des faits sur sa vie. Ils disent le ton, pas la permission : un trait ne "
            "t'autorise jamais à faire ce qu'une règle de conduite interdit.")

ENTETE = ("# Comment il parle\n\n"
          "Une ligne par trait : la date, le trait, et la conversation d'où il vient.\n"
          "Une ligne que tu retires ici disparaît de ce qu'il lit.\n")


def _texte():
    try:
        with open(CHEMIN, encoding="utf-8") as fichier:
            return fichier.read()
    except OSError:
        return ""


def lire():
    """Rend ce qui entre dans le prompt : le fichier, coupé proprement au plafond."""
    texte = _texte().strip()
    if not texte:
        return ""
    if len(texte) > PLAFOND:
        texte = texte[:PLAFOND]
        coupe = texte.rfind("\n")
        texte = texte[:coupe] if coupe > 0 else ""
    return texte


def lignes():
    """Rend [(numero, texte)] des traits, sans l'entête ni les titres."""
    trouvees = []
    for ligne in _texte().splitlines():
        depouillee = ligne.strip()
        if depouillee.startswith("- "):
            trouvees.append((len(trouvees) + 1, depouillee[2:]))
    return trouvees


def _ecrire(texte):
    """Écrit le fichier d'un coup : un fichier à moitié écrit ne doit jamais arriver."""
    os.makedirs(os.path.dirname(CHEMIN) or ".", exist_ok=True)
    temporaire = CHEMIN + ".part"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        fichier.write(texte)
    os.replace(temporaire, CHEMIN)


def _composer(nouvelles):
    corps = ENTETE
    for trait in nouvelles:
        corps += "- " + trait + "\n"
    return corps


def ajouter(nouvelles):
    """Ajoute trois traits au plus. Rend le nombre de lignes gardées.

    Refuse ce qui dépasserait les trente lignes ou le plafond : c'est à la passe
    de fusionner ou de retirer avant d'ajouter, pas au fichier de déborder.
    """
    propres = [" ".join(str(trait).split()) for trait in nouvelles if str(trait).strip()]
    if len(propres) > NOUVELLES_MAX:
        propres = propres[:NOUVELLES_MAX]
    deja = [trait for _, trait in lignes()]
    gardees = []
    for trait in propres:
        if trait in deja or trait in gardees:
            continue
        candidat = _composer(deja + gardees + [trait])
        if len(deja) + len(gardees) + 1 > LIGNES_MAX or len(candidat) > PLAFOND:
            break
        gardees.append(trait)
    if not gardees:
        return 0
    _ecrire(_composer(deja + gardees))
    return len(gardees)


def retirer(numero):
    """Retire le trait numero (1 pour le premier). Rend True s'il existait."""
    actuel = lignes()
    if numero < 1 or numero > len(actuel):
        return False
    restants = [trait for rang, trait in actuel if rang != numero]
    _ecrire(_composer(restants))
    return True


def copie_datee(maintenant=None):
    """Garde une copie du fichier avant un passage, pour pouvoir le défaire.

    Rend le chemin de la copie, ou None si le fichier n'existe pas encore.
    """
    texte = _texte()
    if not texte.strip():
        return None
    os.makedirs(COPIES, exist_ok=True)
    jour = (maintenant or datetime.datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    chemin = os.path.join(COPIES, "personnage-traits-%s.md" % jour)
    with open(chemin, "w", encoding="utf-8") as fichier:
        fichier.write(texte)
    _elaguer()
    return chemin


COPIES_GARDEES = 10


def _elaguer():
    """Ne garde que les dix dernieres copies : une passe par conversation en
    laisserait vingt par jour, et le dossier grossirait sans fin (03/11/2026)."""
    try:
        noms = sorted(n for n in os.listdir(COPIES)
                      if n.startswith("personnage-traits-") and n.endswith(".md"))
    except OSError:
        return
    for nom in noms[:-COPIES_GARDEES]:
        try:
            os.unlink(os.path.join(COPIES, nom))
        except OSError:
            pass
