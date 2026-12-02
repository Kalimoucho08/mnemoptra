"""L'atelier de la voix : ce qui fait que Mnemoptra apprend comment l'utilisateur parle.

Deux compteurs, le premier qui tombe : **dix conversations fermées**, ou **cent
cinquante tours** depuis le dernier passage. Le second existe parce qu'une seule
longue conversation ne ferme rien : sans lui, l'atelier dormirait une semaine.

Un passage ne demande rien à personne : une copie datée du fichier, la lecture
d'un échange, trois lignes nouvelles au plus. Si le modèle ne répond pas, les
compteurs ne sont pas remis à zéro : la passe suivante réessaiera.
"""
import datetime
import json
import os

import redaction
import traits

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.environ.get("MNEMOPTRA_ATELIER") or os.path.join(
    RACINE, "memoire-vivante", "atelier-voix.json")

CONVERSATIONS_AVANT = 10
TOURS_AVANT = 150


def etat():
    """Les compteurs depuis le dernier passage."""
    try:
        with open(CHEMIN, encoding="utf-8") as fichier:
            lu = json.load(fichier)
    except (OSError, ValueError):
        lu = {}
    if not isinstance(lu, dict):
        lu = {}
    return {"conversations": int(lu.get("conversations") or 0),
            "tours": int(lu.get("tours") or 0),
            "derniere": str(lu.get("derniere") or "")}


def _enregistrer(compte):
    os.makedirs(os.path.dirname(CHEMIN) or ".", exist_ok=True)
    temporaire = CHEMIN + ".part"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        json.dump(compte, fichier, ensure_ascii=False, indent=1)
    os.replace(temporaire, CHEMIN)


def noter_conversation(nombre=1):
    compte = etat()
    compte["conversations"] += nombre
    _enregistrer(compte)


def noter_tours(nombre=1):
    compte = etat()
    compte["tours"] += nombre
    _enregistrer(compte)


def du_travail():
    """Le materiau suffit-il pour un passage ?"""
    compte = etat()
    return (compte["conversations"] >= CONVERSATIONS_AVANT
            or compte["tours"] >= TOURS_AVANT)


def lire_archive(chemin):
    """Relit une conversation rangee : une ligne JSON par tour.

    Rend la liste des tours lisibles. Une ligne abimee est sautee sans bruit :
    une conversation a moitie ecrite vaut mieux que rien du tout.
    """
    tours = []
    try:
        with open(chemin, encoding="utf-8") as fichier:
            for ligne in fichier:
                ligne = ligne.strip()
                if not ligne:
                    continue
                try:
                    lu = json.loads(ligne)
                except ValueError:
                    continue
                if not isinstance(lu, dict):
                    continue
                texte = str(lu.get("texte") or "").strip()
                if texte:
                    tours.append({"role": str(lu.get("role") or "moi"), "texte": texte})
    except OSError:
        return []
    return tours


def passer_sur(chemins, aujourdhui=None):
    """Un passage demande a la main, sur des conversations deja rangees.

    Les compteurs ne bougent pas : c'est une passe voulue, pas le rythme
    automatique. Le reste est identique — copie datee, trois lignes au plus.
    """
    tours = []
    for chemin in chemins:
        tours.extend(lire_archive(chemin))
    if not tours:
        return {"fait": False, "raison": "aucun echange a relire"}
    lignes = redaction.extraire_traits(tours, aujourdhui)
    if lignes is None:
        return {"fait": False, "raison": "le modele n'a pas repondu", "tours": len(tours)}
    copie = traits.copie_datee() if lignes else None
    gardees = traits.ajouter(lignes) if lignes else 0
    return {"fait": True, "tours": len(tours), "proposees": len(lignes),
            "gardees": gardees, "copie": copie}


def passer(tours, aujourdhui=None):
    """Un passage de l'atelier. Rend ce qu'il a fait, pour le journal."""
    if not du_travail():
        return {"fait": False, "raison": "pas assez de matiere"}
    lignes = redaction.extraire_traits(tours, aujourdhui)
    if lignes is None:
        # Le modèle n'a pas répondu : on ne remet pas les compteurs à zéro, la
        # passe suivante réessaiera. Rien n'est perdu.
        return {"fait": False, "raison": "le modele n'a pas repondu"}
    copie = traits.copie_datee() if lignes else None
    gardees = traits.ajouter(lignes) if lignes else 0
    compte = etat()
    compte["conversations"] = 0
    compte["tours"] = 0
    compte["derniere"] = aujourdhui or datetime.date.today().isoformat()
    _enregistrer(compte)
    return {"fait": True, "proposees": len(lignes), "gardees": gardees, "copie": copie}

def _principal(arguments):
    """Lancer une passe a la main sur des conversations deja rangees.

        python3 app/atelier.py --sur ~/.local/share/mnemoptra/conversations/archive-*.jsonl
    """
    import argparse
    analyseur = argparse.ArgumentParser(description="Un passage de l'atelier de la voix")
    analyseur.add_argument("--sur", nargs="+", required=True,
                           help="les conversations rangees a relire")
    options = analyseur.parse_args(arguments)
    resultat = passer_sur(options.sur)
    if not resultat.get("fait"):
        print("rien fait : " + str(resultat.get("raison")))
        return 1
    print("%d tours relus, %d traits proposes, %d gardes"
          % (resultat["tours"], resultat["proposees"], resultat["gardees"]))
    if resultat.get("copie"):
        print("copie : " + resultat["copie"])
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_principal(sys.argv[1:]))
