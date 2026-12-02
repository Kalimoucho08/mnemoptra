#!/usr/bin/env python3
"""Construire un recueil de conversations à partir du tri de l'historique.

Lit tri.json (projet Mémoire des espaces), garde les catégories demandées,
écrit un dossier recueil avec manifeste.json et les Markdown copiés — puis
app/ingerer.py l'intègre dans memoire-etendue/.

    python3 app/recueil-historique.py \
      --tri ~/mnemoptra/bibliotheque/tri.json \
      --out ~/mnemoptra/bibliotheque/out \
      --recueil /tmp/recueil-personnel \
      --categorie personnel \
      --exclure-etat donnees/papa-05d1d17e/etat.json

Aucun document n'est modifié : le recueil est une copie, à relire avant
intégration. --essai montre sans copier.
"""
import argparse
import json
import os
import shutil
import sys

PERTINENCE = {"personnel": "vie, famille, santé, travail",
              "personnel-faible": "indice personnel à confirmer"}


def main():
    analyseur = argparse.ArgumentParser(description="Recueil depuis le tri de l'historique")
    analyseur.add_argument("--tri", required=True)
    analyseur.add_argument("--out", required=True, help="dossier des Markdown (out/)")
    analyseur.add_argument("--recueil", required=True)
    analyseur.add_argument("--categorie", action="append", default=[],
                           help="personnel / personnel-faible (répétable)")
    analyseur.add_argument("--exclure-etat", action="append", default=[],
                           help="etat.json dont les conversations sont déjà ailleurs")
    analyseur.add_argument("--verifie", default="non", choices=["oui", "non"])
    analyseur.add_argument("--essai", action="store_true")
    arguments = analyseur.parse_args()

    categories = arguments.categorie or ["personnel"]
    with open(arguments.tri, encoding="utf-8") as fichier:
        tri = json.load(fichier)
    deja = set()
    for chemin in arguments.exclure_etat:
        chemin = chemin if os.path.isabs(chemin) else os.path.join(recherche_racine(), chemin)
        with open(chemin, encoding="utf-8") as fichier:
            etat = json.load(fichier)
        deja |= {c["id"] for c in etat.get("conversations", []) if c.get("id")}

    choisis, absents, doublons = [], [], []
    for conversation in tri:
        if conversation.get("categorie") not in categories:
            continue
        slug = conversation.get("slug")
        if not slug:
            continue
        if slug in deja:
            doublons.append(slug)
            continue
        chemin = os.path.join(arguments.out, slug + ".md")
        if not os.path.isfile(chemin):
            absents.append(slug)
            continue
        choisis.append((conversation, chemin))

    manifeste = {
        "source": "Perplexity — historique complet, tri du 26/10/2026 (catégories : " +
                  ", ".join(categories) + ")",
        "approuve_le": "2026-10-26",
        "fichiers": [],
    }
    taille = 0
    if not arguments.essai:
        os.makedirs(arguments.recueil, exist_ok=True)
    for conversation, chemin in choisis:
        nom = conversation["date"] + "-" + conversation["slug"] + ".md"
        if not arguments.essai:
            shutil.copy(chemin, os.path.join(arguments.recueil, nom))
        taille += os.path.getsize(chemin)
        manifeste["fichiers"].append({
            "nom": nom,
            "titre": (conversation.get("titre") or "")[:120],
            "url": "https://www.perplexity.ai/search/" + conversation["slug"],
            "date": conversation["date"],
            "type": "conversation",
            "verifie": arguments.verifie,
            "approuve": True,
        })
    if not arguments.essai:
        with open(os.path.join(arguments.recueil, "manifeste.json"), "w", encoding="utf-8") as fichier:
            json.dump(manifeste, fichier, ensure_ascii=False, indent=1)

    print("Tri : " + arguments.tri)
    print("Catégories : " + ", ".join(categories))
    print("Retenues : %d   (%.1f Mo)" % (len(choisis), taille / 1e6))
    print("Déjà présentes ailleurs : %d" % len(doublons))
    print("Fichier Markdown introuvable : %d" % len(absents))
    if arguments.essai:
        print("(essai : rien n'a été écrit)")
    else:
        print("Recueil écrit : " + arguments.recueil)
        print("À relire, puis : python3 app/ingerer.py " + arguments.recueil)


def recherche_racine():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


if __name__ == "__main__":
    main()
