#!/usr/bin/env python3
"""Relire l'historique Perplexity — une conversation à la fois, PAR LA LECTURE.

Ce n'est pas un tri par mots-clés : le modèle lit ce que l'utilisateur a demandé, dit
ce dont ça parle, ce que ça apprend de lui, et s'il faut garder, lire en entier
ou écarter — avec sa raison.

Le travail vit dans un programme détaché, pas dans la conversation : chaque
verdict est écrit dans un fichier au fur et à mesure, et une reprise saute ce
qui est déjà fait. Sortie hors Git (ce sont des résumés de sa vie privée) :
~/.local/share/mnemoptra/relire/

    python3 app/relire.py --depuis ~/mnemoptra/bibliotheque/digests.jsonl
    python3 app/relire.py --essai          # combien il reste, sans appel
    python3 app/relire.py --etat           # où en est le fichier de sortie
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
import redaction  # noqa: E402

DONNEES = (os.environ.get("MNEMOPTRA_DONNEES")
           or os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra"))
DOSSIER = os.path.join(DONNEES, "relire")
VERDICTS = os.path.join(DOSSIER, "verdicts.jsonl")
ETAT = os.path.join(DOSSIER, "etat.json")
JOURNAL = os.path.join(DOSSIER, "journal.log")
DEPUIS = os.path.expanduser("~/mnemoptra/bibliotheque/digests.jsonl")

CONSIGNES = """Tu lis ce que l'utilisateur a demandé à Perplexity au fil des années. Tu ne classes pas par mots-clés : tu lis ce que la personne raconte et tu dis ce que ça dit d'elle.

Tu rends un seul objet JSON, sans texte avant ni après :
- sujet : une phrase, ce dont ça parle vraiment ;
- parle_de_lui : "oui", "un peu" ou "non" — est-ce que ça parle de l'utilisateur, de sa vie, de ce qu'il a fait, de ce qu'il ressent, de ses gens ?
- apprend : ce qu'on apprend de lui, en une phrase, ou "" ;
- verdict : "garder" (ça parle de lui), "lire_en_entier" (doute : il faut lire ses réponses) ou "ecarter" (rien sur lui, travail générique, recette, outil) ;
- raison : en quelques mots, pourquoi.

Une demande d'aide technique peut parler de lui si elle dit ce qu'il vit ; une conversation qui ne dit que « comment réparer un robinet » n'en dit rien. Ne devine pas : ce qui n'est pas dans ses mots ne s'invente pas."""

VERROU = threading.Lock()


def _ecrire_atomique(chemin, texte):
    temporaire = chemin + ".part"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        fichier.write(texte)
    os.replace(temporaire, chemin)


def _journal(ligne):
    with VERROU:
        with open(JOURNAL, "a", encoding="utf-8") as fichier:
            fichier.write(datetime.now().strftime("%H:%M:%S ") + ligne + chr(10))


def deja_faits():
    faits = set()
    if not os.path.isfile(VERDICTS):
        return faits
    with open(VERDICTS, encoding="utf-8") as fichier:
        for ligne in fichier:
            try:
                faits.add(json.loads(ligne)["slug"])
            except (ValueError, KeyError):
                continue
    return faits


def _appel(conversation):
    corps = {"model": redaction.MODELE,
             "messages": [{"role": "system", "content": CONSIGNES},
                          {"role": "user", "content": json.dumps(conversation, ensure_ascii=False)}],
             "temperature": 0.1, "max_tokens": 400}
    donnees = json.dumps(corps, ensure_ascii=False).encode()
    for cle in redaction._cles():
        requete = urllib.request.Request(
            redaction.URL_API, data=donnees,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + cle})
        try:
            with urllib.request.urlopen(requete, timeout=90) as reponse:
                return json.load(reponse)
        except urllib.error.HTTPError as erreur:
            if erreur.code in (401, 403, 429):
                continue
            return None
        except (urllib.error.URLError, TimeoutError, OSError):
            return None
    return None


def lire_une(digest):
    conversation = {"date": digest.get("date") or "",
                    "titre": digest.get("titre"),
                    "questions": digest.get("questions")}
    reponse = _appel(conversation)
    if not reponse:
        return {"slug": digest["slug"], "verdict": "erreur", "raison": "appel impossible",
                "titre": digest.get("titre"), "date": digest.get("date"),
                "categorie_du_tri": digest.get("categorie")}
    texte = reponse["choices"][0]["message"]["content"].replace(chr(96), "").strip()
    a, b = texte.find("{"), texte.rfind("}")
    try:
        jugement = json.loads(texte[a:b + 1]) if a >= 0 and b > a else {}
    except ValueError:
        jugement = {}
    jugement["slug"] = digest["slug"]
    jugement.setdefault("verdict", "erreur")
    jugement["titre"] = digest.get("titre")
    jugement["date"] = digest.get("date")
    jugement["categorie_du_tri"] = digest.get("categorie")
    return jugement


def boucle(conversations, ouvriers, etat):
    file_attente = list(conversations)
    index = {"prochain": 0}
    fini = {"n": 0, "erreurs": 0}
    debut = time.time()
    verrou_index = threading.Lock()

    def travailleur():
        while True:
            with verrou_index:
                if index["prochain"] >= len(file_attente):
                    return
                digest = file_attente[index["prochain"]]
                index["prochain"] += 1
            jugement = lire_une(digest)
            with VERROU:
                with open(VERDICTS, "a", encoding="utf-8") as fichier:
                    fichier.write(json.dumps(jugement, ensure_ascii=False) + chr(10))
            fini["n"] += 1
            if jugement.get("verdict") == "erreur":
                fini["erreurs"] += 1
            etat["faits"] = etat.get("faits", 0) + 1
            etat["erreurs"] = etat.get("erreurs", 0) + (1 if jugement.get("verdict") == "erreur" else 0)
            if fini["n"] % 25 == 0 or fini["n"] == len(file_attente):
                ecoule = max(0.001, time.time() - debut)
                etat["mis_a_jour"] = datetime.now().isoformat(timespec="seconds")
                etat["par_minute"] = round(fini["n"] / ecoule * 60, 1)
                _ecrire_atomique(ETAT, json.dumps(etat, ensure_ascii=False, indent=2) + chr(10))
                _journal("%d/%d faits (%d erreurs, %.1f/min)"
                         % (etat["faits"], etat.get("total", 0), etat["erreurs"], etat["par_minute"]))

    fils = [threading.Thread(target=travailleur, daemon=True) for _ in range(ouvriers)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join()




def _dates_du_tri(chemin_tri):
    """Les dates ne sont pas dans les digests : on les reprend du tri."""
    dates = {}
    if not os.path.isfile(chemin_tri):
        return dates
    try:
        with open(chemin_tri, encoding="utf-8") as fichier:
            entrees = json.load(fichier)
    except (OSError, ValueError):
        return dates
    for entree in entrees:
        if isinstance(entree, dict) and entree.get("slug"):
            dates[entree["slug"]] = entree.get("date") or ""
    return dates


def construire_liste(chemin_tri, sortie):
    """La liste à faire valider : ce qui parle de lui, daté, avec ce qu'on apprend."""
    verdicts = []
    if not os.path.isfile(VERDICTS):
        return "aucun verdict"
    with open(VERDICTS, encoding="utf-8") as fichier:
        for ligne in fichier:
            try:
                verdicts.append(json.loads(ligne))
            except ValueError:
                continue
    dates = _dates_du_tri(chemin_tri)
    comptes = {}
    for verdict in verdicts:
        cle = verdict.get("verdict", "?")
        comptes[cle] = comptes.get(cle, 0) + 1
    def date_de(verdict):
        return dates.get(verdict.get("slug"), verdict.get("date") or "")[:10]
    def annee_de(verdict):
        date = date_de(verdict)
        return date[:4] if len(date) >= 4 else "sans date"

    garder = [v for v in verdicts if v.get("verdict") == "garder"]
    lire = [v for v in verdicts if v.get("verdict") == "lire_en_entier"]
    for liste in (garder, lire):
        liste.sort(key=date_de, reverse=True)

    entete = ["Lu par un programme, une conversation à la fois — ses mots, pas les réponses. "
              "%d conversations : %s." % (
                  len(verdicts),
                  ", ".join("%s %d" % (nom, nombre) for nom, nombre in sorted(comptes.items())))]

    lignes = ["# Ce qui parle de toi", ""] + entete + ["",
              "## Les %d conversations qui parlent de toi sans détour" % len(garder), ""]
    annee = None
    for verdict in garder:
        if annee_de(verdict) != annee:
            annee = annee_de(verdict)
            lignes.extend(["", "### " + annee, ""])
        lignes.append("- **%s** — %s" % (date_de(verdict) or "sans date", verdict.get("titre") or "?"))
        if verdict.get("sujet"):
            lignes.append("  %s" % verdict["sujet"])
        if verdict.get("apprend"):
            lignes.append("  *Ce qu'on apprend* : %s" % verdict["apprend"])
    dossier = os.path.dirname(sortie)
    with open(os.path.join(dossier, "a-garder.md"), "w", encoding="utf-8") as fichier:
        fichier.write(chr(10).join(lignes) + chr(10))

    lignes = ["# Ce qu'il faut regarder de plus près", ""] + entete + ["",
              "Une ligne par conversation : de quoi ça parle, et ce que ça laisse deviner de toi.",
              "", "## Les %d conversations à lire en entier pour décider" % len(lire), ""]
    annee = None
    for verdict in lire:
        if annee_de(verdict) != annee:
            annee = annee_de(verdict)
            lignes.extend(["", "### " + annee, ""])
        apprend = (verdict.get("apprend") or "").strip()
        lignes.append("- **%s** — %s%s" % (date_de(verdict) or "sans date",
                                           verdict.get("titre") or "?",
                                           (" — *" + apprend + "*") if apprend else ""))
    with open(os.path.join(dossier, "a-relire.md"), "w", encoding="utf-8") as fichier:
        fichier.write(chr(10).join(lignes) + chr(10))

    with open(sortie, "w", encoding="utf-8") as fichier:
        fichier.write(chr(10).join(["# La relecture de ton historique", ""] + entete + [
            "", "- a-garder.md : %d conversations qui parlent de toi" % len(garder),
            "- a-relire.md : %d conversations à regarder de plus près" % len(lire)]) + chr(10))
    return "%d à garder, %d à regarder de près." % (len(garder), len(lire))


def main():
    analyseur = argparse.ArgumentParser(description="Relire l'historique Perplexity.")
    analyseur.add_argument("--depuis", default=DEPUIS)
    analyseur.add_argument("--ouvriers", type=int, default=4)
    analyseur.add_argument("--limite", type=int, default=0)
    analyseur.add_argument("--essai", action="store_true")
    analyseur.add_argument("--etat", action="store_true")
    analyseur.add_argument("--liste", action="store_true",
                           help="écrire la liste à faire valider")
    analyseur.add_argument("--tri",
                           default=os.path.expanduser("~/mnemoptra/bibliotheque/tri.json"))
    options = analyseur.parse_args()

    os.makedirs(DOSSIER, exist_ok=True)

    if options.liste:
        sortie = os.path.join(DOSSIER, "liste-a-valider.md")
        print(construire_liste(options.tri, sortie))
        return 0

    if options.etat:
        if os.path.isfile(ETAT):
            with open(ETAT, encoding="utf-8") as fichier:
                print(fichier.read())
        else:
            print("aucun état")
        return 0

    digests = []
    with open(options.depuis, encoding="utf-8") as fichier:
        for ligne in fichier:
            if ligne.strip():
                digests.append(json.loads(ligne))
    faits = deja_faits()
    restant = [d for d in digests if d["slug"] not in faits]
    if options.limite:
        restant = restant[:options.limite]

    if options.essai:
        print("%d conversations, %d déjà lues, %d à lire." % (len(digests), len(faits), len(restant)))
        return 0

    etat = {"total": len(digests), "faits": len(faits), "erreurs": 0,
            "demarre": datetime.now().isoformat(timespec="seconds"),
            "fichier": options.depuis, "restant": len(restant)}
    _ecrire_atomique(ETAT, json.dumps(etat, ensure_ascii=False, indent=2) + chr(10))
    _journal("démarrage : %d à lire, %d ouvriers" % (len(restant), options.ouvriers))
    boucle(restant, options.ouvriers, etat)
    etat["termine"] = datetime.now().isoformat(timespec="seconds")
    _ecrire_atomique(ETAT, json.dumps(etat, ensure_ascii=False, indent=2) + chr(10))
    _journal("terminé : %d faits" % etat["faits"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
