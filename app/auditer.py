#!/usr/bin/env python3
"""Auditer une journee de conversation : ce que la memoire a donne, et ce qu'elle n'a pas donne.

    python3 app/auditer.py                 # aujourd'hui
    python3 app/auditer.py --jour 2026-10-27
    python3 app/auditer.py --jour 2026-10-27 --tout   # chaque tour, en detail

Lit la trace privee (~/.local/share/mnemoptra/trace). Ne modifie rien.
Sort en 0 s'il y a une trace, en 2 sinon.
"""
import argparse
import collections
import datetime
import sys

import suivi as trace


def principal():
    parseur = argparse.ArgumentParser(description="Auditer une journee de conversation")
    parseur.add_argument("--jour", default=datetime.date.today().isoformat())
    parseur.add_argument("--tout", action="store_true", help="afficher chaque tour")
    options = parseur.parse_args()

    toutes = trace.lire(options.jour)
    # La trace porte aussi les fins de tour, les pannes et les consolidations :
    # les statistiques de recherche ne comptent que les tours eux-memes.
    tours = [t for t in toutes if not t.get("evenement")]
    pannes = [t for t in toutes if t.get("evenement") == "erreur"]
    consolidations = [t for t in toutes if t.get("evenement") == "consolidation"]
    if not tours:
        print("Aucune trace pour le %s (%s)." % (options.jour, trace.chemin_du_jour(options.jour)))
        return 2

    sans = [t for t in tours if not t.get("servis")]
    proches = [t for t in tours if t.get("proche")]
    servis = [t.get("servis") or 0 for t in tours]
    latences = [t.get("latence_ms") or 0 for t in tours if t.get("latence_ms")]
    print("Journee du %s : %d tours" % (options.jour, len(tours)))
    print("  sans aucun souvenir servi : %d (%.0f %%)" % (len(sans), 100.0 * len(sans) / len(tours)))
    print("  servis comme « moments proches » : %d (%.0f %%)" % (len(proches), 100.0 * len(proches) / len(tours)))
    print("  souvenirs servis par tour : moyenne %.1f, max %d" % (sum(servis) / len(servis), max(servis)))
    if latences:
        latences.sort()
        print("  latence : mediane %d ms, max %d ms" % (latences[len(latences) // 2], latences[-1]))
    erreurs = pannes
    if erreurs:
        print("  erreurs : %d" % len(erreurs))

    compte = collections.Counter()
    for tour in tours:
        for chemin in tour.get("chemins") or []:
            compte[chemin] += 1
    if compte:
        print("  documents les plus servis :")
        for chemin, nombre in compte.most_common(5):
            print("    %3d  %s" % (nombre, chemin))

    if consolidations:
        print("  consolidations : %d" % len(consolidations))
        for c in consolidations[-3:]:
            chiffres = (c.get("souvenirs"), c.get("faits_ecrits"), c.get("refuses_citation"),
                        c.get("hypotheses"), c.get("doublons"), c.get("remplaces"))
            print("    %s : %s souvenirs, %s faits ecrits, %s refuses (citation), %s hypotheses, %s doublons, %s remplaces" % ((c.get("quand", "")[11:19],) + chiffres))

    if sans:
        print("  les tours sans memoire (a regarder) :")
        for tour in sans[:10]:
            question = (tour.get("question") or "(question non enregistree)")[:90]
            print("    - %s  | couverture %s" % (question, tour.get("couverture")))

    if options.tout:
        print("")
        for tour in tours:
            print("%s | %d servis | proche=%s | %s" % (
                tour.get("quand", "")[11:19], tour.get("servis") or 0,
                tour.get("proche"), (tour.get("question") or "")[:70]))
    return 0


if __name__ == "__main__":
    sys.exit(principal())
