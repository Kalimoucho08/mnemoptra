"""La consolidation : ce que la nuit du miroir fait — quatrième étape des poids vivants.

À la fin d'une conversation (et au démarrage suivant, pour ce qui n'aurait pas été traité),
le miroir range sa journée. Ce module en écrit le journal : ce qui a monté, ce qui s'est
éloigné, ce qui est prêt à devenir un fait, avec la raison en une ligne. C'est de
l'observation — il ne décide de rien tout seul.

Ce qu'il n'écrit pas encore : la transformation « épisode → fait » elle-même (un moment
réactivé dans trois contextes sur deux semaines devient un trait de sa vie). Il la DÉTECTE et
la liste ; l'écriture dans memoire-notation attend un mot de l'utilisateur, parce qu'elle change la
nature d'une trentaine de souvenirs — c'est son magasin, pas le mien. Le jour où il le dit,
la commande « python3 app/nuit.py --consolider » la fera, et l'ancienne version restera dans
l'historique.

Le journal vit dans memoire-vivante/nuits/AAAA-MM-JJ.md : versionné, relisible, un fichier par
jour. Il ne s'écrit que s'il y a quelque chose à dire — une journée sans mouvement laisse le
dossier tranquille.
"""
import datetime
import os
import sys
import threading

import acces
import charge
import journal
import notation

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
NUITS = os.environ.get("MNEMOPTRA_NUITS") or os.path.join(RACINE, "memoire-vivante", "nuits")

CONSOLIDABLE_CONTEXTES = 3
CONSOLIDABLE_JOURS = 14
PLUS_MONTE = 10
FENETRE_MOUVEMENT = 7
MOUVEMENT_MINIME = 0.005
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre")


def _titre(chemin, titres=None):
    """Un titre lisible : celui du journal, sinon le nom du fichier sans le dossier."""
    if titres and titres.get(chemin):
        return titres[chemin]
    base = os.path.basename(chemin or "")
    return base[:-3] if base.endswith(".md") else base


def _quand(valeur):
    """Une date du journal, quelle que soit la forme sous laquelle elle a été écrite."""
    if not valeur:
        return None
    if isinstance(valeur, datetime.datetime):
        return valeur
    texte = str(valeur).strip()
    for forme in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(texte[:19] if "T" in texte else texte[:10], forme)
        except ValueError:
            continue
    return None


def _nombre(valeur):
    """Un nombre à la française : 0,96 plutôt que 0.96."""
    return ("%.2f" % valeur).replace(".", ",")


def _scan(maintenant=None):
    """Une seule lecture du journal : quand, où et sous quel titre chaque souvenir est revenu.

    Un tour compte comme un moment montré ; une reprise aussi (c'est un moment où il en a
    reparlé). Ce qui est arrivé après le moment demandé ne compte pas.
    """
    moments, sections, titres = {}, {}, {}
    for ligne in journal.lire():
        quand = _quand(ligne.get("quand"))
        if not quand or (maintenant is not None and quand > maintenant):
            continue
        if ligne.get("type") == "tour":
            for extrait in ligne.get("servis") or []:
                chemin = extrait.get("chemin")
                if not chemin:
                    continue
                moments.setdefault(chemin, []).append(quand)
                section = (extrait.get("section") or "").strip()
                if section:
                    sections.setdefault(chemin, set()).add(section)
                titre = (extrait.get("titre") or "").strip()
                if titre and len(titre) <= 60:
                    titres.setdefault(chemin, titre)
        elif ligne.get("type") == "reprise":
            for cible in ligne.get("cibles") or []:
                chemin = cible.get("chemin")
                if chemin:
                    moments.setdefault(chemin, []).append(quand)
    return {"moments": moments, "sections": sections, "titres": titres}


def consolidation(maintenant=None, scan=None):
    """Les moments revenus dans assez de contextes pour devenir des faits.

    Trois sections différentes sur au moins deux semaines : c'est la définition de la note
    (§10). On ne regarde que les documents notés « episode » — les autres le sont déjà.
    """
    notes = notation.toutes() or {}
    scan = scan or _scan(maintenant)
    pretes = []
    for chemin, moments in scan["moments"].items():
        if (notes.get(chemin) or {}).get("statut") != "episode":
            continue
        dates = sorted(moments)
        sections = scan["sections"].get(chemin) or set()
        if len(sections) < CONSOLIDABLE_CONTEXTES or not dates:
            continue
        if (dates[-1] - dates[0]).days < CONSOLIDABLE_JOURS:
            continue
        pretes.append({"chemin": chemin, "titre": _titre(chemin, scan["titres"]),
                       "sections": sorted(sections),
                       "jour": dates[0].date().isoformat(),
                       "dernier": dates[-1].date().isoformat()})
    pretes.sort(key=lambda pret: -len(pret["sections"]))
    return pretes


VERROU = threading.Lock()
_CACHE = {"cle": None, "vu": None}


def _mtime(chemin):
    try:
        return os.stat(chemin).st_mtime_ns
    except OSError:
        return None


def _cle(maintenant):
    return (_mtime(journal.FICHIER), _mtime(notation.FICHIER_USAGE),
            _mtime(notation.FICHIER_NOTES), maintenant.date().isoformat())


def vider_cache():
    """Oublier ce qui est en mémoire : la page relit tout au prochain appel."""
    with VERROU:
        _CACHE["cle"] = None
        _CACHE["vu"] = None


def veillee(maintenant=None):
    """La veillée du jour, recalculée seulement quand quelque chose a changé sur le disque."""
    maintenant = maintenant or datetime.datetime.now()
    cle = _cle(maintenant)
    with VERROU:
        if _CACHE["cle"] == cle and _CACHE["vu"] is not None:
            return _CACHE["vu"]
        vu = _veillee(maintenant)
        _CACHE["cle"], _CACHE["vu"] = cle, vu
        return vu


def _veillee(maintenant=None):
    """Ce que la nuit a vu : ce qui monte, ce qui s'éloigne, ce qui est prêt à consolider.

    « Monte » ne veut pas dire « pèse plus qu'un autre » — un souvenir se compare à lui-même.
    Ce qui monte a repris du poids depuis une semaine ; ce qui s'éloigne en a perdu.
    """
    maintenant = maintenant or datetime.datetime.now()
    avant = maintenant - datetime.timedelta(days=FENETRE_MOUVEMENT)
    scan = _scan(maintenant)
    titres = scan["titres"]
    aujourdhui = acces.facteurs(maintenant)
    passe = acces.facteurs(avant)
    mouvements = []
    for chemin, facteur in aujourdhui.items():
        moments = scan["moments"].get(chemin) or []
        if not moments or min(moments) > avant:
            continue  # pas d'histoire avant la fenêtre : il n'y a rien à comparer
        delta = facteur - passe.get(chemin, facteur)
        if abs(delta) < MOUVEMENT_MINIME:
            continue
        recents = [quand for quand in moments if quand > avant]
        if delta > 0:
            raison = ("revenu %d fois ces sept jours" % len(recents)) if recents \
                else "revenu dans la fenêtre chaude"
        else:
            jours = (maintenant - max(moments)).days
            raison = ("pas revenu depuis %d jours" % jours) if jours >= 2 \
                else "revenu, mais plus ancien"
        mouvements.append({"chemin": chemin, "titre": _titre(chemin, titres),
                           "acces": facteur, "delta": delta, "raison": raison,
                           "charge": max(0.0, charge.valeur(chemin, maintenant))})
    montes = sorted([m for m in mouvements if m["delta"] > 0],
                    key=lambda m: -m["delta"])[:PLUS_MONTE]
    eloignes = sorted([m for m in mouvements if m["delta"] < 0],
                      key=lambda m: m["delta"])[:PLUS_MONTE]
    connus = [quand for moments in scan["moments"].values() for quand in moments]
    return {"quand": maintenant, "dernier": max(connus) if connus else None,
            "montes": montes, "eloignes": eloignes,
            "consolidables": consolidation(maintenant, scan),
            "notes": len(notation.toutes() or {})}


def _jour_de_rangement(vu, jour=None):
    """Sous quel jour ranger : celui du premier échange, à défaut le dernier tour connu.

    l'utilisateur l'a voulu ainsi (31/10/2026) : une conversation qui commence le 31 à 23 h 50 et finit
    le 1er à 00 h 10 se range sous le 31. On la retrouve et on l'ordonne même si un échec a
    retardé l'écriture.
    """
    for candidat in (jour, vu.get("dernier"), vu.get("quand")):
        quand = _quand(candidat)
        if quand:
            return quand
    return vu["quand"]


def texte(vu=None, jour=None):
    """Le journal de la nuit, en Markdown lisible."""
    vu = vu or veillee()
    quand = _jour_de_rangement(vu, jour)
    lignes = ["# La nuit du %d %s %d" % (quand.day, MOIS[quand.month - 1], quand.year), "",
              "_Écrit le %s par le miroir. Ce qui a changé de poids, et pourquoi._"
              % vu["quand"].strftime("%Y-%m-%d à %H:%M"), ""]
    if vu["montes"]:
        lignes.extend(["## Ce qui monte", ""])
        for element in vu["montes"]:
            raison = "accès %s (+%s), %s" % (_nombre(element["acces"]),
                                            _nombre(element["delta"]), element["raison"])
            if element["charge"]:
                raison += ", charge +%s" % _nombre(element["charge"])
            lignes.append("- **%s** — %s" % (element["titre"], raison))
        lignes.append("")
    if vu["eloignes"]:
        lignes.extend(["## Ce qui s'éloigne", ""])
        for element in vu["eloignes"]:
            lignes.append("- %s — accès %s (%s), %s"
                          % (element["titre"], _nombre(element["acces"]),
                             _nombre(element["delta"]), element["raison"]))
        lignes.append("")
    if vu["consolidables"]:
        lignes.extend(["## Prêts à devenir des faits", ""])
        for element in vu["consolidables"]:
            lignes.append("- **%s** — revenu dans %d contextes (%s), du %s au %s"
                          % (element["titre"], len(element["sections"]),
                             ", ".join(element["sections"]),
                             element["jour"], element["dernier"]))
        lignes.append("")
        lignes.append("_Rien n'est transformé sans un mot de l'utilisateur : "
                      "python3 app/nuit.py --consolider._")
        lignes.append("")
    if not (vu["montes"] or vu["eloignes"] or vu["consolidables"]):
        lignes.extend(["Rien n'a bougé aujourd'hui.", ""])
    return chr(10).join(lignes)


def ecrire(vu=None, forcer=False, jour=None):
    """Écrit le journal de la nuit, s'il y a quelque chose à dire. Rend le chemin, ou None."""
    vu = vu or veillee()
    if not forcer and not (vu["montes"] or vu["eloignes"] or vu["consolidables"]):
        return None
    quand = _jour_de_rangement(vu, jour)
    os.makedirs(NUITS, exist_ok=True)
    chemin = os.path.join(NUITS, quand.strftime("%Y-%m-%d") + ".md")
    temporaire = chemin + ".part"
    with open(temporaire, "w", encoding="utf-8") as flux:
        flux.write(texte(vu, jour))
    os.replace(temporaire, chemin)
    return chemin


def etat(maintenant=None):
    vu = veillee(maintenant)
    return {"nuits": NUITS, "montes": len(vu["montes"]),
            "eloignes": len(vu["eloignes"]),
            "consolidables": len(vu["consolidables"])}


def main(arguments):
    if "--consolider" in arguments:
        print("La transformation épisode → fait n'est pas encore branchée : elle attend un mot.")
        return 1
    vu = veillee()
    chemin = ecrire(vu, forcer="--forcer" in arguments)
    print(texte(vu))
    print("")
    print("écrit : %s" % (chemin or "rien à dire aujourd'hui"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
