"""Ce qui revient chez lui — le motif, pas le souvenir.

Un souvenir se raconte. Un motif se répète : accepter puis en vouloir, se taire
quand il est blessé, demander de l'aide puis la refuser. le miroir ne peut pas le
nommer s'il ne l'a pas compté : la mémoire répond à ce qu'il dit, pas à ce qu'il
refait.

Ce module tient trois choses, et rien d'autre :
- le fichier memoire-vivante/motifs.md, écrit à la main par l'utilisateur ou par la
  passe du soir — il se relit, se corrige, se supprime ;
- l'extraction : lire des conversations et proposer des motifs, en refusant ceux
  qui ne sont vus qu'une fois (un motif vu une fois n'est pas un motif) ;
- le service : dire au modèle, au bon moment, ce qui revient et depuis quand.

Ce qu'il ne fait pas : juger. Un motif est une constatation datée, pas une
interprétation. L'interprétation, c'est le miroir qui la propose, en la marquant
comme une hypothèse — et seulement si l'utilisateur ouvre.
"""
import datetime
import json
import os
import re
import unicodedata

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.environ.get("MNEMOPTRA_MOTIFS") or os.path.join(
    RACINE, "memoire-vivante", "motifs.md")
VUS = os.environ.get("MNEMOPTRA_MOTIFS_VUS") or os.path.join(
    RACINE, "memoire-vivante", "motifs-vus.json")

INTITULE = "CE QUI REVIENT CHEZ LUI — et qu'il ne voit pas toujours :"
CONSIGNE = """Ces mots se répètent chez lui, et tu as les dates. Quand c'est le sujet de ce qu'il raconte, tu peux le nommer sans demander la permission de le contredire : « je te l'ai déjà vu faire », « la dernière fois, c'était le 26 octobre ». Tu le dis comme un constat, avec sa date, jamais comme un reproche ni un diagnostic. S'il ne veut pas en parler, tu lâches le sujet sans discuter.

Ce que tu ne fais pas : ramener un motif quand il parle d'autre chose, et conclure à sa place ce qu'il devrait en faire."""

MAX_MOTIFS = 12
MAX_OCCURRENCES = 6
OCCURRENCES_MINIMES = 2
MOTS_VIDES = frozenset((
    "chose", "choses", "quelque", "quelques", "moment", "moments", "truc", "trucs",
    "faire", "fais", "fait", "dire", "dit", "parler", "parle", "passe", "passer",
    "encore", "toujours", "jamais", "vraiment", "quand", "comme", "avec", "dans",
    "pour", "plus", "moins", "aussi", "alors", "donc", "parce", "autre", "autres"))


def _sans_accent(texte):
    return "".join(c for c in unicodedata.normalize("NFD", str(texte or ""))
                   if unicodedata.category(c) != "Mn")


def _mots(texte):
    """Les mots porteurs, ramenés à leur racine : « demande » et « demander » sont le même."""
    mots = re.findall(r"[a-zA-ZÀ-ÿ]{4,}", _sans_accent(texte).lower())
    return {mot[:5] for mot in mots if mot not in MOTS_VIDES}


def jours(motif):
    """Les jours où le motif a été vu, sans doublon."""
    return sorted({o["quand"] for o in (motif.get("occurrences") or []) if o.get("quand")})


def valable(motif):
    """Deux fois le même jour n'est pas un motif : il faut deux journées."""
    return len(jours(motif)) >= OCCURRENCES_MINIMES


def lire(chemin=None):
    """Les motifs du fichier, dans l'ordre. Un fichier absent rend une liste vide."""
    chemin = chemin or CHEMIN
    try:
        with open(chemin, encoding="utf-8") as flux:
            texte = flux.read()
    except OSError:
        return []
    motifs, courant = [], None
    for ligne in texte.splitlines():
        if ligne.startswith("## "):
            courant = {"titre": ligne[3:].strip(), "theme": "", "occurrences": []}
            motifs.append(courant)
        elif courant is not None and ligne.lower().startswith("thème :"):
            courant["theme"] = ligne.split(":", 1)[1].strip()
        elif courant is not None and ligne.startswith("- "):
            morceau = ligne[2:].strip()
            quand, _, citation = morceau.partition(" | ")
            courant["occurrences"].append({"quand": quand.strip(), "citation": citation.strip()})
    return [motif for motif in motifs if motif["titre"]]


def ecrire(motifs, chemin=None):
    """Écrit le fichier, en entier. Rend le nombre de motifs gardés."""
    chemin = chemin or CHEMIN
    gardes = [m for m in motifs if m.get("titre")][:MAX_MOTIFS]
    morceaux = ["# Ce qui revient chez l'utilisateur", "",
                "> Un motif vu une seule fois n'est pas un motif : il lui faut au moins",
                "> deux dates. Le fichier se corrige à la main — une ligne retirée ne",
                "> revient pas.", ""]
    for motif in gardes:
        occurrences = [o for o in motif.get("occurrences") or [] if o.get("quand")][:MAX_OCCURRENCES]
        if not valable(motif):
            continue
        morceaux.append("## " + motif["titre"])
        if motif.get("theme"):
            morceaux.append("thème : " + motif["theme"])
        for o in occurrences:
            morceaux.append("- %s | %s" % (o["quand"], o.get("citation") or ""))
        morceaux.append("")
    dossier = os.path.dirname(chemin)
    if dossier:
        os.makedirs(dossier, exist_ok=True)
    temporaire = chemin + ".part"
    with open(temporaire, "w", encoding="utf-8") as flux:
        flux.write(chr(10).join(morceaux))
    os.replace(temporaire, chemin)
    return len([m for m in gardes if valable(m)])


def texte(extraits, motifs=None):
    """Le bloc à ajouter aux consignes, ou None si aucun motif ne touche le tour."""
    motifs = lire() if motifs is None else motifs
    if not motifs:
        return None
    mots_du_tour = set()
    for extrait in extraits or []:
        mots_du_tour |= _mots((extrait.get("titre") or "") + " " + (extrait.get("texte") or "")[:600])
    if not mots_du_tour:
        return None
    retenus = []
    for motif in motifs:
        if not valable(motif):
            continue
        communs = _mots(motif["titre"]) & mots_du_tour
        if len(communs) < 2:
            continue
        retenus.append((motif, sorted(communs)))
    if not retenus:
        return None
    lignes = [INTITULE + "", CONSIGNE, ""]
    for motif, communs in retenus[:3]:
        dates = ", ".join(o["quand"] for o in motif["occurrences"][-3:])
        lignes.append("- " + motif["titre"] + " (" + str(len(motif["occurrences"]))
                      + " fois : " + dates + ")")
    return chr(10).join(lignes)


# --- l'extraction -----------------------------------------------------------

DEMANDE = """Tu lis des résumés de conversations entre l'utilisateur et son assistant, et les
motifs déjà connus. Tu cherches ce qui REVIENT d'une conversation à l'autre : pas un
sujet, une façon de faire qui se répète (accepter puis en vouloir, se taire quand il
est blessé, demander de l'aide puis la refuser, revenir sur ce qu'il vient de laisser).

Réponds uniquement dans ce format, un bloc par motif, et rien d'autre :

MOTIF: une phrase courte, à la troisième personne
THEME: un seul mot parmi identite, famille, enfants, deuil, couple, sante, travail, ecriture, emotions, amis, lieux, quotidien
VU: AAAA-MM-JJ | « quelques mots de l'utilisateur, mot pour mot »
VU: AAAA-MM-JJ | « quelques mots »
FIN

Règles dures :
- un motif doit être vu dans AU MOINS DEUX conversations différentes ; sinon tu ne
  l'écris pas ;
- si un motif déjà connu se confirme, tu réécris le bloc avec l'ancien titre et la
  nouvelle date en plus ;
- tu ne donnes aucun conseil, aucun diagnostic, aucun jugement ;
- si tu ne vois rien qui traverse les conversations, tu réponds : RIEN
"""


def vus(lire_seulement=True, ajouter=None, chemin=None):
    """Les résumés déjà passés en revue, pour ne pas repayer deux fois."""
    chemin = chemin or VUS
    try:
        with open(chemin, encoding="utf-8") as flux:
            connus = json.load(flux)
    except (OSError, ValueError):
        connus = []
    if not isinstance(connus, list):
        connus = []
    if ajouter:
        connus = sorted(set(connus) | set(ajouter))
        os.makedirs(os.path.dirname(chemin) or ".", exist_ok=True)
        with open(chemin + ".part", "w", encoding="utf-8") as flux:
            json.dump(connus, flux, ensure_ascii=False, indent=1)
        os.replace(chemin + ".part", chemin)
    return connus


def _blocs(texte):
    """Ce que le modèle a répondu, découpé en motifs. Ce qui ne se lit pas est jeté."""
    motifs, courant = [], None
    for ligne in str(texte or "").splitlines():
        ligne = ligne.strip()
        if ligne.upper().startswith("MOTIF:"):
            courant = {"titre": ligne[6:].strip(), "theme": "", "occurrences": []}
            motifs.append(courant)
        elif courant is None:
            continue
        elif ligne.upper().startswith("THEME:"):
            courant["theme"] = ligne[6:].strip().lower()
        elif ligne.upper().startswith("VU:"):
            morceau = ligne[3:].strip()
            quand, _, citation = morceau.partition("|")
            quand = quand.strip()
            if re.match(r"^\d{4}-\d{2}-\d{2}$", quand):
                courant["occurrences"].append(
                    {"quand": quand, "citation": citation.strip()[:160]})
    return [m for m in motifs if m["titre"] and valable(m)]


def fusionner(anciens, nouveaux):
    """Ajoute les occurrences au même motif, sinon ajoute le motif."""
    resultat = [{"titre": m["titre"], "theme": m.get("theme") or "",
                 "occurrences": list(m.get("occurrences") or [])} for m in anciens]
    for motif in nouveaux:
        jumeau = None
        for existant in resultat:
            if (existant.get("theme") or "") != (motif.get("theme") or ""):
                continue
            communs = _mots(existant["titre"]) & _mots(motif["titre"])
            if len(_mots(existant["titre"]) | _mots(motif["titre"])) and \
                    len(communs) * 2 >= len(_mots(motif["titre"])):
                jumeau = existant
                break
        if jumeau is None:
            resultat.append(motif)
            continue
        vues = {o["quand"] for o in jumeau["occurrences"]}
        for occurrence in motif["occurrences"]:
            if occurrence["quand"] not in vues:
                jumeau["occurrences"].append(occurrence)
    return resultat


def demande(resumes, motifs):
    """Les messages à envoyer au modèle, pour une passe d'extraction."""
    deja = ""
    if motifs:
        deja = chr(10).join("- " + m["titre"] for m in motifs)
    contenu = ("DÉJÀ CONNU :" + chr(10) + (deja or "(rien)") + chr(10) + chr(10)
               + "CONVERSATIONS :" + chr(10) + chr(10).join(resumes))
    return [{"role": "system", "content": DEMANDE},
            {"role": "user", "content": contenu}]


# --- la passe du soir --------------------------------------------------------

CONVERSATIONS = os.environ.get("MNEMOPTRA_CONVERSATIONS") or os.path.join(
    RACINE, "memoire-conversations")
PAR_PASSE = 8


def _resumes(chemins):
    """Ce qui part au modèle : les lignes de force de chaque conversation."""
    morceaux = []
    for chemin in chemins:
        try:
            with open(chemin, encoding="utf-8") as flux:
                texte = flux.read()
        except OSError:
            continue
        bloc = texte
        if "## Les lignes de force" in texte:
            bloc = texte.split("## Les lignes de force", 1)[1]
        if "## Les derniers échanges" in bloc:
            bloc = bloc.split("## Les derniers échanges", 1)[0]
        morceaux.append("### " + os.path.basename(chemin) + chr(10) + bloc.strip()[:1800])
    return morceaux


def a_apprendre(combien=None, dossier=None):
    """Les résumés de conversation pas encore passés en revue."""
    import glob
    dossier = dossier or CONVERSATIONS
    combien = combien or PAR_PASSE
    deja = set(vus())
    chemins = sorted(glob.glob(os.path.join(dossier, "*.md")))
    # Les plus anciens d'abord : une passe doit melanger les jours, pas reprendre
    # huit fois la meme soiree (mesure du 02/12 : deux motifs nes d'une seule journee).
    return [c for c in chemins if os.path.basename(c) not in deja][:combien]


def extraire(combien=None, garder_vus=True):
    """Une passe : lire des conversations, proposer des motifs, mettre le fichier à jour.

    Rend le nombre de motifs connus après la passe, ou None si rien n'a pu être fait.
    Ne touche à rien quand le réseau est coupé (MNEMOPTRA_SANS_RESEAU=1).
    """
    if os.environ.get("MNEMOPTRA_SANS_RESEAU") == "1":
        return None
    chemins = a_apprendre(combien=combien)
    if not chemins:
        return None
    import redaction  # tard : redaction lit deja motifs
    anciens = lire()
    corps = json.loads(redaction._requete(demande(_resumes(chemins), anciens)).decode("utf-8"))
    reponse = redaction._appel_texte("motifs", corps, 180)
    if not reponse:
        return None
    texte = (reponse[0] or "").strip()
    # On ne marque « vu » qu'après avoir su lire la réponse ET l'avoir écrite :
    # marquer avant, c'est perdre ces conversations pour toujours quand le
    # fichier ne se relit pas (revue du 03/12/2026).
    marques = [os.path.basename(c) for c in chemins] if garder_vus else []
    if not texte or texte.upper().startswith("RIEN"):
        if marques:
            vus(ajouter=marques)
        return len(anciens)
    nouveaux = _blocs(texte)
    if not nouveaux:
        if marques:
            vus(ajouter=marques)
        return len(anciens)
    connus = ecrire(fusionner(anciens, nouveaux))
    if marques:
        vus(ajouter=marques)
    return connus


def main(arguments):
    """python3 app/motifs.py            -> ce qui est connu, et depuis quand
       python3 app/motifs.py --extraire -> une passe sur les conversations pas vues
       python3 app/motifs.py --essai    -> ce que le modèle propose, sans rien écrire
    """
    if "--extraire" in arguments or "--essai" in arguments:
        essai = "--essai" in arguments
        if essai:
            chemins = a_apprendre()
            if not chemins:
                print("rien de neuf à lire")
                return 0
            import redaction
            corps = json.loads(redaction._requete(
                demande(_resumes(chemins), lire())).decode("utf-8"))
            reponse = redaction._appel_texte("motifs", corps, 180)
            print(((reponse or ("", ""))[0] or "").strip() or "(rien)")
            return 0
        total = extraire()
        print("motifs connus :", total if total is not None else "rien à faire")
        return 0
    connus = lire()
    if not connus:
        print("aucun motif pour l'instant — " + CHEMIN)
        return 0
    for motif in connus:
        dates = ", ".join(o["quand"] for o in motif["occurrences"])
        print("- %s [%s] (%d fois : %s)" % (motif["titre"], motif.get("theme") or "?",
                                            len(motif["occurrences"]), dates))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))

