"""Le fil de la conversation — mémoire courte, locale, hors du dépôt.

Les tours sont écrits dans ~/.local/share/mnemoptra/conversations : ce sont des
paroles intimes, elles ne doivent pas partir dans Git. Le résumé roulant est
tenu à part, pour que la conversation se souvienne des grandes lignes au-delà
des derniers tours.
"""
import json
import os
import threading
from datetime import datetime, timedelta

import nettoyage

RACINE = (os.environ.get("MNEMOPTRA_DONNEES")
          or os.path.join(os.path.expanduser("~"), ".local", "share", "mnemoptra"))
DOSSIER = os.path.join(RACINE, "conversations")
CHEMIN_FIL = os.path.join(DOSSIER, "fil.jsonl")
CHEMIN_ETAT = os.path.join(DOSSIER, "etat.json")
VERROU = threading.Lock()


def _assurer():
    os.makedirs(DOSSIER, exist_ok=True)


def _ecrire_atomique(chemin, texte):
    temporaire = chemin + ".part"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        fichier.write(texte)
    os.replace(temporaire, chemin)


def _lire_etat():
    try:
        with open(CHEMIN_ETAT, encoding="utf-8") as fichier:
            etat = json.load(fichier)
    except (OSError, ValueError):
        etat = {}
    etat.setdefault("resume", "")
    etat.setdefault("resume_jusqu_a", 0)
    etat.setdefault("souvenirs_jusqu_a", 0)
    etat.setdefault("cree_le", datetime.now().isoformat(timespec="seconds"))
    return etat


def _ecrire_etat(etat):
    _assurer()
    _ecrire_atomique(CHEMIN_ETAT, json.dumps(etat, ensure_ascii=False, indent=1))


def tours():
    # Une ligne abimee (coupure de courant, disque plein) ne doit pas jeter tout
    # le fil : mesure du 27/10, 3 tours valides + 1 ligne tronquee rendaient 0.
    sortie = []
    try:
        with open(CHEMIN_FIL, encoding="utf-8") as fichier:
            for ligne in fichier:
                if not ligne.strip():
                    continue
                try:
                    tour = json.loads(ligne)
                except ValueError:
                    continue
                # Les artefacts de transcription ne sont ni affichés ni servis ;
                # le fichier d'origine, lui, garde ce qui a été dit.
                if isinstance(tour, dict) and isinstance(tour.get("texte"), str):
                    tour["texte"] = nettoyage.nettoyer(tour["texte"])
                sortie.append(tour)
    except OSError:
        return []
    return sortie


def nombre():
    return len(tours())


def ajouter(role, texte):
    with VERROU:
        _assurer()
        tour = {"role": role, "texte": texte,
                "quand": datetime.now().isoformat(timespec="seconds")}
        etat = _lire_etat()
        if etat.pop("pause_jusqu_a", None):
            _ecrire_etat(etat)
        with open(CHEMIN_FIL, "a", encoding="utf-8") as fichier:
            fichier.write(json.dumps(tour, ensure_ascii=False) + "\n")
        etat = _lire_etat()
        if not etat.get("cree_le"):
            etat["cree_le"] = tour["quand"]
            _ecrire_etat(etat)
        return tour


def resume():
    return _lire_etat().get("resume", "")


def resume_jusqu_a():
    return int(_lire_etat().get("resume_jusqu_a", 0))


def souvenirs_jusqu_a():
    return int(_lire_etat().get("souvenirs_jusqu_a", 0))


def ecrire_souvenirs_jusqu_a(jusqu_a):
    with VERROU:
        etat = _lire_etat()
        etat["souvenirs_jusqu_a"] = jusqu_a
        _ecrire_etat(etat)


def _archiver_resume(ancien, nouveau):
    """Le resume roulant se reecrit a chaque cycle : on garde les versions.

    Il se compresse sinon indefiniment, et une conversation longue perd son
    debut (constate le 27/10 : 2 200 caracteres pour 121 tours).
    """
    if not nouveau or nouveau == ancien:
        return None
    _assurer()
    chemin = os.path.join(DOSSIER, "resumes.md")
    with open(chemin, "a", encoding="utf-8") as fichier:
        entete = "## " + datetime.now().strftime("%d/%m/%Y %H:%M") + chr(10) + chr(10)
        fichier.write(entete + str(nouveau).strip() + chr(10) + chr(10))
    return chemin


def ecrire_resume(texte, jusqu_a):
    with VERROU:
        etat = _lire_etat()
        try:
            _archiver_resume(etat.get("resume") or "", texte)
        except OSError:
            pass
        etat["resume"] = texte
        etat["resume_jusqu_a"] = jusqu_a
        _ecrire_etat(etat)


def dernier():
    """Horodatage du dernier tour, en secondes epoch (0 si aucun)."""
    liste = tours()
    if not liste:
        return 0
    try:
        return datetime.fromisoformat(liste[-1]["quand"]).timestamp()
    except (KeyError, ValueError):
        return 0


def pauser(minutes=15):
    with VERROU:
        etat = _lire_etat()
        etat["pause_jusqu_a"] = (datetime.now().replace(microsecond=0)
                                 + timedelta(minutes=minutes)).isoformat()
        _ecrire_etat(etat)


def en_pause():
    valeur = _lire_etat().get("pause_jusqu_a")
    if not valeur:
        return False
    try:
        return datetime.fromisoformat(valeur) > datetime.now()
    except ValueError:
        return False


def nouveau():
    """Archive le fil courant et repart à zéro.

    Avant de repartir, la conversation close laisse un souvenir : ses lignes de
    force et ses derniers échanges, dans memoire-conversations/. C'est ce qui
    permet de demander « résume-moi notre conversation d'hier » et d'obtenir une
    réponse, au lieu d'un fil qui disparaît sans laisser de trace lisible.
    """
    with VERROU:
        _assurer()
        try:
            _ecrire_resume_conversation(tours(), _lire_etat().get("resume") or "")
        except OSError:
            pass
        horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
        suffixe, rang = "", 2
        # Deux conversations closes dans la meme seconde ecrasaient la
        # premiere (mesure du 27/10) : on ne reutilise jamais un nom pris.
        while (os.path.exists(os.path.join(DOSSIER, "archive-" + horodatage + suffixe + ".json"))
               or os.path.exists(os.path.join(DOSSIER, "archive-" + horodatage + suffixe + ".jsonl"))):
            suffixe = "-" + str(rang)
            rang += 1
        if os.path.exists(CHEMIN_FIL) and os.path.getsize(CHEMIN_FIL) > 0:
            os.replace(CHEMIN_FIL, os.path.join(DOSSIER, "archive-" + horodatage + suffixe + ".jsonl"))
        if os.path.exists(CHEMIN_ETAT):
            os.replace(CHEMIN_ETAT, os.path.join(DOSSIER, "archive-" + horodatage + suffixe + ".json"))
        _ecrire_etat({"resume": "", "resume_jusqu_a": 0,
                      "cree_le": datetime.now().isoformat(timespec="seconds")})

def _ecrire_resume_conversation(tours, resume):
    """Garde la conversation close sous forme de souvenir lisible et cherchable.

    Les tours bruts restent hors du dépôt ; ce qui reste dans la mémoire, c'est
    ce qu'on s'est dit — les lignes de force — pour qu'il puisse demander
    « résume-moi notre conversation d'hier » et que la réponse existe.
    """
    if not tours:
        return None
    dossier = os.environ.get("MNEMOPTRA_CONVERSATIONS") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "memoire-conversations")
    os.makedirs(dossier, exist_ok=True)
    debut = str(tours[0].get("quand") or "")
    fin = str(tours[-1].get("quand") or "")
    jour = (fin or debut)[:10] or datetime.now().strftime("%Y-%m-%d")
    heure = (fin or debut)[11:16].replace(":", "h") or "00h00"
    base = "%s-%s-%02d-echanges" % (jour, heure, len(tours))
    chemin = os.path.join(dossier, base + ".md")
    rang = 2
    while os.path.exists(chemin):
        chemin = os.path.join(dossier, base + "-" + str(rang) + ".md")
        rang += 1
    lignes = ["---",
              "type: conversation",
              "date: " + jour,
              "tours: " + str(len(tours)),
              "verifie: non",
              "---",
              "",
              "# Ce qu'on s'est dit le %s (conversation de %d échanges)" % (jour, len(tours)),
              ""]
    if resume:
        lignes += ["## Les lignes de force", "", str(resume).strip(), ""]
    lignes += ["## Les derniers échanges", ""]
    for tour in tours[-8:]:
        texte = " ".join(str(tour.get("texte") or "").split())
        lignes.append("- **%s** : %s" % ("l'utilisateur" if tour.get("role") == "moi" else "Mnemoptra",
                                         texte[:400]))
    lignes.append("")
    contenu = chr(10).join(lignes)
    # Reecrire la meme conversation ne doit pas fabriquer un doublon
    # (constate le 27/10 : un second passage a cree un fichier -2 identique).
    if os.path.exists(chemin):
        with open(chemin, encoding="utf-8") as deja:
            if deja.read() == contenu:
                return chemin
    with open(chemin, "w", encoding="utf-8") as fichier:
        fichier.write(contenu)
    return chemin
