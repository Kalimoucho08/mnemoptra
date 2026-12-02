"""Effacer, pour de vrai — conversations, faits, fiches, souvenirs.

Miroir barre et corrige : une ligne fausse reste lisible, avec sa date. Ici,
Mnemoptra est un outil d'essai, et son propriétaire veut pouvoir tout jeter :
ses conversations de test, un fait faux, ou la mémoire entière, sans jamais
toucher aux clés d'API (demandé le 02/12/2026).

Une suppression se mesure : chaque fonction rend le nombre de fichiers partis,
le nombre d'échecs, et ce qui reste. Un échec avalé en silence ferait croire à
une mémoire vide qui ne l'est pas (revue du 02/12/2026).
"""
import os

import faits
import fil

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRIVE = fil.RACINE  # ~/.local/share/mnemoptra (ou MNEMOPTRA_DONNEES)


def _dossier(environ, defaut):
    return os.environ.get(environ) or os.path.join(RACINE, defaut)


FICHES = _dossier("MNEMOPTRA_FICHES", "memoire-vivante")
RESUMES = _dossier("MNEMOPTRA_CONVERSATIONS", "memoire-conversations")

# Tout ce qui garde une trace de ce qu'on s'est dit. La liste suit celle de la
# sauvegarde (sauvegarder.DOSSIERS) : ce qui se sauvegarde est ce qui s'efface,
# sinon le « tout effacer » laisserait des souvenirs derrière lui.
DOSSIERS_MEMOIRE = ("memoire", "memoire-etendue", "memoire-episodique",
                    "memoire-notation", "memoire-historique")


def _dossier_memoire(nom):
    if nom == "memoire-vivante":
        return FICHES
    if nom == "memoire-conversations":
        return RESUMES
    return os.path.join(RACINE, nom)


def _compter(dossier, motifs=None):
    """Combien de fichiers restent ; -1 si le dossier est illisible."""
    try:
        noms = os.listdir(dossier)
    except OSError:
        return 0
    fichiers = [n for n in noms if os.path.isfile(os.path.join(dossier, n))]
    if motifs is None:
        return len(fichiers)
    return len([n for n in fichiers if n.endswith(motifs)])


def _essuyer(dossier, motifs=None):
    """Efface les fichiers d'un dossier. Rend (partis, echecs, restes)."""
    partis = echecs = 0
    try:
        noms = os.listdir(dossier)
    except OSError:
        return 0, 0, 0
    for nom in noms:
        if motifs is not None and not nom.endswith(motifs):
            continue
        chemin = os.path.join(dossier, nom)
        if not os.path.isfile(chemin):
            continue
        try:
            os.unlink(chemin)
            partis += 1
        except OSError:
            echecs += 1
    return partis, echecs, _compter(dossier, motifs)


def conversations():
    """Efface le fil courant, ses archives et les résumés de conversations."""
    with fil.VERROU:
        fil_partis, fil_echecs, fil_restes = _essuyer(fil.DOSSIER)
    res_partis, res_echecs, res_restes = _essuyer(RESUMES, (".md",))
    return {"conversations_effacees": fil_partis,
            "resumes_effaces": res_partis,
            "echecs": fil_echecs + res_echecs,
            "restant_conversations": fil_restes,
            "restant_resumes": res_restes}


def faits_():
    """Vide les faits retenus, en gardant l'en-tête du fichier."""
    with faits.VERROU:
        avant = len(faits.lire())
        faits.vider()
    restant = len(faits.lire())
    return {"faits_effaces": avant - restant, "restant_faits": restant}


def tout():
    """Remet la mémoire à zéro : conversations, faits, fiches, souvenirs.

    Les clés d'API vivent dans ~/.config/mnemoptra : ce module ne les connaît
    pas, et ne doit pas les connaître. Ce qui est effacé ici, ce sont les mots.
    """
    bilan = conversations()
    bilan.update(faits_())
    echecs = bilan.get("echecs", 0)
    for nom in DOSSIERS_MEMOIRE + ("memoire-vivante",):
        partis, rates, _restes = _essuyer(_dossier_memoire(nom))
        bilan["effaces_" + nom] = partis
        echecs += rates
    for fichier in ("journal-souvenirs.jsonl",):
        chemin = os.path.join(PRIVE, fichier)
        try:
            os.unlink(chemin)
            bilan["effaces_" + fichier] = 1
        except FileNotFoundError:
            bilan["effaces_" + fichier] = 0
        except OSError:
            echecs += 1
    bilan["echecs"] = echecs
    bilan["restant_conversations"] = _compter(fil.DOSSIER)
    bilan["restant_faits"] = len(faits.lire())
    bilan["ok"] = echecs == 0 and bilan["restant_conversations"] == 0 \
        and bilan["restant_faits"] == 0
    return bilan


def _dossiers(avec_fiches=False):
    """Les endroits où vivent nos traces, et ce qu'on peut y effacer.

    Les fiches de memoire-vivante ne sont proposées qu'au « tout effacer » :
    ce ne sont pas des conversations, et les effacer une à une depuis une
    liste ne rendrait pas service (consignes.md porte des règles, pas des
    propos).
    """
    traces = ((fil.DOSSIER, "conversation"), (RESUMES, "résumé"))
    if avec_fiches:
        traces = traces + ((FICHES, "fiche"),)
    return traces


def lister():
    """Ce qu'il y a à effacer, fichier par fichier, pour qu'on choisisse."""
    from datetime import datetime
    traces = []
    for dossier, genre in _dossiers():
        try:
            noms = os.listdir(dossier)
        except OSError:
            continue
        for nom in sorted(noms):
            chemin = os.path.join(dossier, nom)
            if not os.path.isfile(chemin):
                continue
            if nom == "fil.jsonl":
                sousgenre = "conversation en cours"
            elif nom.startswith("archive-"):
                sousgenre = "conversation close"
            else:
                sousgenre = genre
            tours = 0
            if nom.endswith(".jsonl"):
                try:
                    with open(chemin, "rb") as flux:
                        tours = sum(1 for ligne in flux if ligne.strip())
                except OSError:
                    tours = -1
            try:
                octets = os.path.getsize(chemin)
                quand = datetime.fromtimestamp(
                    os.path.getmtime(chemin)).strftime("%d/%m/%Y %H:%M")
            except OSError:
                octets, quand = 0, ""
            traces.append({"nom": nom, "genre": sousgenre, "tours": tours,
                           "octets": octets, "quand": quand})
    return traces


def supprimer_fichier(nom):
    """Efface UNE trace, désignée par son nom, et rien d'autre.

    Le nom est réduit à son basename et cherché dans les dossiers connus : un
    nom fabriqué ne peut donc pas sortir de la mémoire pour effacer ailleurs.
    """
    nom = os.path.basename(str(nom or "")).strip()
    if not nom or nom in (".", ".."):
        raise ValueError("nom invalide")
    if nom == "faits.md":
        raise ValueError("les faits s'effacent depuis leur page")
    for dossier, _genre in _dossiers():
        chemin = os.path.join(dossier, nom)
        if not os.path.isfile(chemin):
            continue
        with fil.VERROU:
            if nom == "fil.jsonl":
                # On tronque au lieu de supprimer : le fil courant reste
                # utilisable, et il ne contient plus rien.
                try:
                    open(chemin, "w", encoding="utf-8").close()
                except OSError as erreur:
                    raise ValueError("fichier illisible : " + (erreur.strerror or "?"))
                return {"efface": nom, "restant": _compter(fil.DOSSIER)}
            try:
                os.unlink(chemin)
            except OSError as erreur:
                raise ValueError("fichier illisible : " + (erreur.strerror or "?"))
        return {"efface": nom, "restant": _compter(fil.DOSSIER)}
    raise ValueError("fichier inconnu")


def etat():
    return {"conversations": _compter(fil.DOSSIER),
            "resumes": _compter(RESUMES, (".md",)),
            "faits": len(faits.lire()),
            "traces": lister()}
