#!/usr/bin/env python3
"""La sortie de secours du verrou — retirer ou poser un mot de passe sans l'application.

Le mot de passe d'un profil ne chiffre rien : les dossiers d'une mémoire restent
lisibles sur le disque. Il est là pour dissuader, et un oubli ne doit donc pas
enfermer dehors — sinon le verrou ne gênerait que son propriétaire. Un superadmin
lève le verrou d'un autre profil depuis la page d'administration ; quand plus
personne ne peut entrer, c'est cette commande.

    python3 app/motdepasse.py                    les profils, et qui a un verrou
    python3 app/motdepasse.py --effacer portier le verrou tombe
    python3 app/motdepasse.py --poser portier   en poser un (demandé deux fois)

Le mot de passe n'est jamais affiché, ni écrit autrement qu'en empreinte.
"""
import argparse
import getpass
import os
import sys

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
import profils  # noqa: E402


def lister():
    profils.amorcer()
    lignes = profils.lister()
    if not lignes:
        print("Aucun profil : l'application en créera un au premier démarrage.")
        return 1
    print("Registre : %s" % profils.CHEMIN)
    print("")
    for profil in lignes:
        marques = []
        if profil.get("superadmin"):
            marques.append("superadmin")
        marques.append("verrouillé" if profil.get("verrou") else "sans mot de passe")
        print("  %-16s %-24s %s" % (profil["slug"], profil.get("nom") or "",
                                    " · ".join(marques)))
    print("")
    print("Effacer un verrou : python3 app/motdepasse.py --effacer <profil>")
    return 0


def effacer(slug):
    if not profils.existe(slug):
        print("Profil inconnu : %s" % slug)
        return 2
    ok, message = profils.oter_mot_de_passe(slug)
    print(message)
    return 0 if ok else 1


def poser(slug):
    if not profils.existe(slug):
        print("Profil inconnu : %s" % slug)
        return 2
    premier = getpass.getpass("Mot de passe pour %s : " % slug)
    second = getpass.getpass("Encore une fois : ")
    if premier != second:
        print("Les deux saisies diffèrent : rien n'a été changé.")
        return 1
    ok, message = profils.definir_mot_de_passe(slug, premier)
    print(message)
    return 0 if ok else 1


def main():
    analyseur = argparse.ArgumentParser(
        description="Les verrous des profils de Mnemoptra (mot de passe, sans chiffrement).")
    groupe = analyseur.add_mutually_exclusive_group()
    groupe.add_argument("--effacer", metavar="PROFIL", help="retirer le verrou d'un profil")
    groupe.add_argument("--poser", metavar="PROFIL", help="poser un mot de passe sur un profil")
    arguments = analyseur.parse_args()
    if arguments.effacer:
        return effacer(arguments.effacer)
    if arguments.poser:
        return poser(arguments.poser)
    return lister()


if __name__ == "__main__":
    sys.exit(main())
