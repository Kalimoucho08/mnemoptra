"""Ce qui compte pour lui : le profil d'importance, révisé à chaque consolidation.

Un petit fichier Markdown, lisible, réécrit en entier à chaque passage de la nuit. Il
n'est pas une mémoire : c'est un **critère de rangement** qui entre dans les consignes
d'extraction (« chez lui, ce qui pèse, c'est plutôt X que Y »). Il ne décide donc de
rien de définitif : un profil faux se corrige à la révision suivante, et la mémoire,
elle, n'a jamais été amputée.

Le fichier vit dans memoire-vivante/profil-importance.md, en 0600 comme le reste de sa
mémoire. Absent, il ne change rien : les consignes sont celles d'avant.
"""
import os

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
FICHIER = os.environ.get("MNEMOPTRA_PROFIL") or os.path.join(
    RACINE, "memoire-vivante", "profil-importance.md")

PLAFOND = 2000      # au-delà, le profil rognerait le prompt d'extraction
LIGNES_MIN = 3      # en dessous, la révision est jugée vide


def lire(chemin=None):
    """Le profil en texte. Vide s'il n'y en a pas encore : c'est l'état normal au début."""
    chemin = chemin or FICHIER
    try:
        with open(chemin, encoding="utf-8") as fichier:
            return fichier.read().strip()[:PLAFOND]
    except FileNotFoundError:
        return ""
    except OSError:
        return ""


def ecrire(texte, chemin=None):
    """Réécrit le profil d'un seul coup (temporaire puis renommage), en 0600.

    Une écriture interrompue laisse l'ancien profil intact : jamais de fichier à
    moitié écrit, c'est lui qui entre dans les consignes au prochain tour.
    """
    chemin = chemin or FICHIER
    texte = (texte or "").strip()[:PLAFOND]
    if not texte:
        return None
    dossier = os.path.dirname(chemin)
    if dossier:
        os.makedirs(dossier, exist_ok=True)
    temporaire = chemin + ".part"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        fichier.write(texte + chr(10))
    os.chmod(temporaire, 0o600)
    os.replace(temporaire, chemin)
    return chemin


def consigne(texte=None):
    """Le bloc à poser en tête des consignes d'extraction, ou une chaîne vide.

    Il dit au modèle comment juger, pas quoi écrire : le profil ne doit jamais
    devenir une source de faits.
    """
    texte = lire() if texte is None else (texte or "").strip()
    if not texte:
        return ""
    return (
        "CE QUI COMPTE POUR LUI (appris au fil des conversations, à titre indicatif).\n"
        "Ce n'est pas une source de faits : ne le recopie jamais tel quel, ne le cite pas.\n"
        "Sers-t'en seulement pour reconnaître ce qui pèse et ce qui glisse.\n\n"
        + texte)


def reviser(tours, ancien="", aujourdhui="", appel=None):
    """Réécrit le profil à partir des verbatims de la conversation. Rend le texte, ou None.

    Une panne rend None et laisse l'ancien profil en place : on ne remplace pas un
    critère utile par du vide.
    """
    if os.environ.get("MNEMOPTRA_SANS_RESEAU") == "1":
        return None
    import redaction  # import tardif : redaction importe ce module

    morceaux = ["Date : " + (aujourdhui or ""), "", "Échanges :"]
    for tour in list(tours)[-30:]:
        morceaux.append(("Toi" if tour.get("role") == "moi" else "Le miroir") + " : "
                        + str(tour.get("texte") or "")[:1200])
    if ancien:
        morceaux += ["", "PROFIL ACTUEL (à réviser, pas à réécrire de zéro) :", ancien]
    corps = {
        "model": redaction.MODELE,
        "messages": [{"role": "system", "content": redaction.CONSIGNES_PROFIL},
                     {"role": "user", "content": chr(10).join(morceaux)}],
        "temperature": 0.3, "max_tokens": 900,
    }
    essai = appel or redaction._appel_texte
    resultat = essai("profil", corps, 60)
    if not resultat:
        return None
    texte = resultat[0].strip()
    lignes = [ligne.rstrip() for ligne in texte.splitlines()
              if ligne.strip() and ligne.strip().strip(chr(96)) != ""]
    if len(lignes) < LIGNES_MIN:
        return None
    # Couper sur une ligne ENTIÈRE : une troncature au caractère laissait un profil
    # qui finissait au milieu d'une phrase (« … un thème qu'il »), et ce moignon
    # entrait dans les consignes pendant des jours.
    gardees, total = [], 0
    for ligne in lignes:
        if total + len(ligne) + 1 > PLAFOND:
            break
        gardees.append(ligne)
        total += len(ligne) + 1
    return chr(10).join(gardees) if gardees else None
