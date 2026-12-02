#!/usr/bin/env python3
"""Cherche les artefacts de transcription dans les conversations enregistrees.

    python3 app/artefacts.py            # le bilan, sans afficher le contenu
    python3 app/artefacts.py --exemples # ajoute un court extrait (a eviter)

Ne lit que les tours du fil et de ses archives (hors Git). N'affiche jamais une
phrase entiere : seulement le motif repete, son nombre et le role du tour.
"""
import argparse
import glob
import json
import os
import re

DOSSIER = os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra", "conversations")

# Les mots que Whisper repete en fin de dictee, et les marques qu'il invente.
REPETES = ("merci", "voila", "voilà", "d'accord", "accord", "bon", "allez", "oui",
           "sous-titrage", "sous-titres", "radio-canada")
MARQUES = re.compile(r"(sous\s*-?\s*titrage|sous\s*-?\s*titres?|amara|radio\s*-?\s*canada"
                     r"|st\s*501|st501|merci d['’]avoir regard)", re.IGNORECASE)


def lire_tours():
    tours = []
    for chemin in sorted(glob.glob(os.path.join(DOSSIER, "*.jsonl"))):
        with open(chemin, encoding="utf-8") as flux:
            for ligne in flux:
                ligne = ligne.strip()
                if not ligne:
                    continue
                try:
                    tour = json.loads(ligne)
                except ValueError:
                    continue
                texte = str(tour.get("texte") or "")
                if texte:
                    tours.append({"fichier": os.path.basename(chemin),
                                  "role": tour.get("role", "?"),
                                  "quand": tour.get("quand", ""),
                                  "texte": texte})
    return tours


def repetitions(texte):
    """Rend [(mot, combien de fois de suite)] pour les mots repetes 3 fois ou plus."""
    mots = re.findall(r"[a-zA-Zà-ÿ']+", texte.lower())
    sorties = []
    i = 0
    while i < len(mots):
        j = i
        while j + 1 < len(mots) and mots[j + 1] == mots[i]:
            j += 1
        if j - i + 1 >= 3:
            sorties.append((mots[i], j - i + 1))
        i = j + 1
    return sorties


def main():
    analyseur = argparse.ArgumentParser(description="Artefacts de transcription")
    analyseur.add_argument("--exemples", action="store_true", help="montre un court extrait")
    arguments = analyseur.parse_args()

    tours = lire_tours()
    print("tours lus : %d (roles : %s)" % (
        len(tours), ", ".join("%s=%d" % (r, sum(1 for t in tours if t["role"] == r))
                              for r in sorted({t["role"] for t in tours}))))
    par_role = {}
    marques = []
    fins_repetees = []
    for tour in tours:
        cle = (tour["role"], tour["quand"][:10])
        par_role[cle] = par_role.get(cle, 0) + 1
        if MARQUES.search(tour["texte"]):
            marques.append(tour)
        for mot, combien in repetitions(tour["texte"]):
            if mot in REPETES or combien >= 4:
                fins_repetees.append((tour, mot, combien))

    print("\nMarques inventees : %d tour(s)" % len(marques))
    for tour in marques[:8]:
        trouves = sorted({m.group(0).lower() for m in MARQUES.finditer(tour["texte"])})
        print("  %s  %s  ->  %s" % (tour["role"], tour["fichier"], ", ".join(trouves)))

    print("\nMots repetes a la suite : %d tour(s)" % len(fins_repetees))
    for tour, mot, combien in fins_repetees:
        debut = tour["texte"].lower().find(mot)
        extrait = tour["texte"][debut:debut + 80] if arguments.exemples else ""
        print("  %s  %s  ->  « %s » x%d  %s" % (tour["role"], tour["fichier"], mot, combien,
                                                extrait.replace(chr(10), " ")))

    print("\nTours par role et par jour :")
    for (role, jour), combien in sorted(par_role.items()):
        print("  %-6s %-10s %d" % (role, jour or "sans date", combien))


if __name__ == "__main__":
    main()
