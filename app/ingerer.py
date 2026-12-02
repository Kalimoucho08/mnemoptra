#!/usr/bin/env python3
"""Intégrer une sélection approuvée dans la mémoire étendue.

Entrée : un dossier « recueil » préparé par le projet Mémoire des espaces
(ou à la main), contenant soit un manifeste.json, soit des fichiers Markdown
avec un en-tête de provenance.

Rien n'entre sans provenance ni accord explicite. Les fichiers non listés dans
le manifeste, ou marqués approuve: non, sont IGNORÉS (et signalés).
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import date

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST_DEFAUT = os.path.join(RACINE, "memoire-etendue")
CHAMPS = ("titre", "source", "url", "date", "approuve")


def slug(texte, longueur=44):
    texte = unicodedata.normalize("NFD", texte.lower())
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    texte = re.sub(r"[^a-z0-9]+", "-", texte).strip("-")
    return texte[:longueur] or "document"


def approuve(valeur):
    if isinstance(valeur, bool):
        return valeur
    return str(valeur).strip().lower() in ("oui", "true", "1", "yes", "approuve", "approuvé")


def lire_entete(texte):
    """Rend (champs, corps). Sans en-tête, champs vide."""
    if not texte.startswith("---"):
        return {}, texte
    fin = texte.find("\n---", 3)
    if fin == -1:
        return {}, texte
    entete = texte[3:fin].strip()
    corps = texte[fin + 4:].lstrip("\n")
    champs = {}
    for ligne in entete.splitlines():
        if ":" in ligne:
            cle, valeur = ligne.split(":", 1)
            champs[cle.strip().lower()] = valeur.strip().strip('"').strip("'")
    return champs, corps


def empreinte(texte):
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def charger_manifeste(dossier):
    chemin = os.path.join(dossier, "manifeste.json")
    if not os.path.isfile(chemin):
        return None
    with open(chemin, encoding="utf-8") as fichier:
        return json.load(fichier)


def charger_etat(dest):
    chemin = os.path.join(dest, "manifeste.json")
    if os.path.isfile(chemin):
        with open(chemin, encoding="utf-8") as fichier:
            return json.load(fichier)
    return {"documents": []}


def main():
    analyseur = argparse.ArgumentParser(description="Intégrer un recueil approuvé")
    analyseur.add_argument("recueil")
    analyseur.add_argument("--dest", default=DEST_DEFAUT)
    analyseur.add_argument("--essai", action="store_true", help="montrer sans écrire")
    arguments = analyseur.parse_args()

    dossier = os.path.abspath(arguments.recueil)
    if not os.path.isdir(dossier):
        sys.exit("recueil introuvable : " + dossier)
    manifeste = charger_manifeste(dossier)
    entrees = {}
    if manifeste:
        for entree in manifeste.get("fichiers", []):
            nom = entree.get("nom") or entree.get("fichier")
            if nom:
                entrees[nom] = entree

    etat = charger_etat(arguments.dest)
    connues = {document["empreinte"] for document in etat.get("documents", [])}
    today = date.today().isoformat()
    ingeres, ignores, doublons = [], [], []

    for nom in sorted(os.listdir(dossier)):
        if not nom.lower().endswith(".md"):
            continue
        chemin = os.path.join(dossier, nom)
        with open(chemin, encoding="utf-8", errors="replace") as fichier:
            texte = fichier.read()
        champs, corps = lire_entete(texte)

        if manifeste is not None:
            if nom not in entrees:
                ignores.append((nom, "non listé dans le manifeste"))
                continue
            fiche = dict(champs)
            fiche.update({k: v for k, v in entrees[nom].items() if v is not None})
            if not fiche.get("source"):
                fiche["source"] = manifeste.get("source", "Perplexity")
        else:
            fiche = dict(champs)
            if not fiche:
                ignores.append((nom, "aucune provenance (ni manifeste, ni en-tête)"))
                continue

        if not approuve(fiche.get("approuve")):
            ignores.append((nom, "non approuvé"))
            continue
        if not fiche.get("url"):
            ignores.append((nom, "provenance incomplète (url)"))
            continue
        marque = empreinte(corps)
        if marque in connues:
            doublons.append((nom, "déjà intégré"))
            continue

        titre = fiche.get("titre") or os.path.splitext(nom)[0]
        jour = fiche.get("date") or today
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(jour)):
            ignores.append((nom, "date invalide (AAAA-MM-JJ attendu)"))
            continue
        base = "%s-%s" % (jour, slug(titre))
        cible = os.path.join(arguments.dest, base + ".md")
        compteur = 2
        while os.path.exists(cible):
            cible = os.path.join(arguments.dest, "%s-%d.md" % (base, compteur))
            compteur += 1

        type_doc = fiche.get("type") or "fiche"
        verifie = fiche.get("verifie")
        if verifie is None:
            verifie = "non" if type_doc == "conversation" else "oui"
        entete = (
            "---\n"
            "titre: %s\n"
            "source: %s\n"
            "url: %s\n"
            "date: %s\n"
            "type: %s\n"
            "verifie: %s\n"
            "approuve: oui\n"
            "ajoute_le: %s\n"
            "---\n\n" % (titre, fiche.get("source", "Perplexity"), fiche["url"], jour,
                           type_doc, verifie, today)
        )
        contenu = entete + corps.strip() + "\n"

        if not arguments.essai:
            os.makedirs(arguments.dest, exist_ok=True)
            with open(cible, "w", encoding="utf-8") as fichier:
                fichier.write(contenu)
        connues.add(marque)
        entree = {
            "fichier": os.path.basename(cible),
            "titre": titre,
            "source": fiche.get("source", "Perplexity"),
            "url": fiche["url"],
            "date": jour,
            "type": type_doc,
            "verifie": verifie,
            "ajoute_le": today,
            "empreinte": marque,
        }
        etat.setdefault("documents", []).append(entree)
        ingeres.append((os.path.basename(cible), titre))

    if not arguments.essai and ingeres:
        os.makedirs(arguments.dest, exist_ok=True)
        with open(os.path.join(arguments.dest, "manifeste.json"), "w", encoding="utf-8") as fichier:
            json.dump(etat, fichier, ensure_ascii=False, indent=1)

    print("Recueil : " + dossier)
    print("Intégrés : %d" % len(ingeres))
    for nom, titre in ingeres:
        print("  + " + nom + "  (" + titre[:60] + ")")
    print("Ignorés : %d" % len(ignores))
    for nom, raison in ignores:
        print("  - " + nom + " : " + raison)
    print("Déjà présents : %d" % len(doublons))
    for nom, raison in doublons:
        print("  = " + nom + " : " + raison)
    if arguments.essai:
        print("(essai : rien n'a été écrit)")
    if ingeres:
        print("Relance la page Mnemoptra : la mémoire étendue est lue au prochain rafraîchissement.")


if __name__ == "__main__":
    main()
