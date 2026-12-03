"""Le prompt systeme du miroir, tel qu'il part au modele.

Le socle est dans le code (redaction.CONSIGNES). C'est le defaut, et il reste :
la page /admin en depose une copie dans memoire-vivante/prompt.md a la
premiere retouche, et c'est la copie qui part. « Revenir au prompt d'origine »
l'efface — le defaut n'est jamais perdu, seulement recouvert.

Meme regle que le reste de la memoire vivante : ce qu'un homme ecrit se relit et
se corrige sans toucher au code ; ce que le code ecrit ne se perd pas.

    prompt.lire(defaut)      le texte en vigueur
    prompt.ecrire(texte)     enregistre la copie (refus si trop court)
    prompt.revenir()         efface la copie, le socle reprend
    prompt.reperes(texte)    ce que le programme sait encore y lire
"""
import os

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.environ.get("MNEMOPTRA_PROMPT") or os.path.join(
    RACINE, "memoire-vivante", "prompt.md")

# En dessous, ce n'est plus un prompt : c'est un accident (un champ vide, une
# fiche collee a la place). On refuse d'ecrire plutot que de laisser le miroir
# muet sans que rien ne le dise.
PLANCHER = 800

# Ce que le programme lit DANS le prompt pour fonctionner. S'il manque, la page
# le montre : sans ces marques, les fins de conversation et les faits dates ne
# sont plus reconnus, et rien d'autre ne le signalerait.
REPERES = (
    ("les marqueurs de fin", ("[FIN]", "[PAUSE]")),
    ("la ligne [RETENIR]", ("[RETENIR]",)),
    ("la limite de longueur", ("LA LONGUEUR",)),
    ("l'interdiction d'inventer", ("Inventer un fait",)),
)


def _copie():
    try:
        with open(CHEMIN, encoding="utf-8") as flux:
            return flux.read().strip()
    except OSError:
        return ""


def source():
    """« fichier » si une copie est en vigueur, « code » sinon."""
    return "fichier" if len(_copie()) >= PLANCHER else "code"


def personnage():
    """La ligne d'identité du profil — « Tu t'appelles Marcel, tu es un homme ».

    Elle n'est jamais écrite dans le prompt : le serveur la pose dans l'environnement au
    moment d'ouvrir un profil, et elle part devant le texte, pour le tour seulement. Sans
    elle, le modèle reçoit « tu es le miroir » et répond au nom du socle, pas au prénom
    que la personne a choisi.
    """
    return (os.environ.get("MNEMOPTRA_PERSONNAGE") or "").strip()


def avec_personnage(texte):
    """Le texte du prompt précédé de l'identité du profil, s'il y en a une."""
    ligne = personnage()
    return (ligne + "\n\n" + texte) if ligne else texte


def lire(defaut):
    """Le prompt en vigueur : la copie si elle tient debout, sinon le defaut."""
    copie = _copie()
    return copie if len(copie) >= PLANCHER else defaut


def ecrire(texte):
    """Enregistre la copie, ou dit pourquoi elle n'entre pas. Rend (ok, message)."""
    texte = (texte or "").replace("\r\n", "\n").strip()
    if len(texte) < PLANCHER:
        return False, ("trop court pour etre un prompt : %d caracteres, il en faut %d"
                       % (len(texte), PLANCHER))
    dossier = os.path.dirname(CHEMIN)
    try:
        os.makedirs(dossier, exist_ok=True)
        with open(CHEMIN + ".part", "w", encoding="utf-8") as flux:
            flux.write(texte + "\n")
        os.replace(CHEMIN + ".part", CHEMIN)
    except OSError:
        return False, "ecriture impossible"
    return True, "enregistre"


def revenir():
    """Efface la copie : le socle du code reprend. Rend True s'il y en avait une."""
    try:
        os.remove(CHEMIN)
        return True
    except OSError:
        return False


def reperes(texte):
    """Ce que le programme sait encore lire dans ce prompt."""
    return [{"nom": nom, "present": all(motif in texte for motif in motifs)}
            for nom, motifs in REPERES]
