"""Ce qui est daté : le catalogue des faits qui ont une date.

Sa mémoire garde ce qui a mordu — les souvenirs d'émotion. Elle laissait filer ce
qui n'a pas d'émotion mais compte quand même : un rendez-vous, une chose promise,
une date. Le 3 novembre, Mnemoptra avait parlé du rendez-vous du mercredi avec
Olivier le 2 au soir, et le 3 il répondait « là, je ne retrouve pas » : le fait
avait été rangé en tristesse, pas en rendez-vous.

Ici, une ligne par fait, courte, pour tenir dans ce qu'il lit à chaque réponse :

    - 2026-11-04 | 8 h | Olivier | ramener la voiture de mon père chez ma mère

Le catalogue n'est pas la mémoire entière : c'est le dessus de la pile. Les
détails restent dans la mémoire des moments, lue seulement quand la ligne
accroche. C'est ainsi qu'on peut avoir deux mille faits sans les lui donner tous.
"""
import datetime
import os
import re

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.environ.get("MNEMOPTRA_CATALOGUE") or os.path.join(
    RACINE, "memoire-vivante", "catalogue.md")

LIGNES_MAX = 400         # au-delà, les plus anciennes sortent
INJECTEES_MAX = 40       # ce qui part dans le prompt, pas plus
CARACTERES_MAX = 2500
JOURS_DEVANT = 60        # ce qui vient, jusqu'à deux mois
JOURS_DERRIERE = 14      # ce qui vient de se passer

INTITULE = ("CE QUI EST DATÉ DANS SA VIE — les choses à date, pas les souvenirs : "
            "ce qu'il a noté, ce qui l'attend. Tu t'en sers quand le moment s'y prête, "
            "tu ne le récites pas.")

ENTETE = ("# Ce qui est daté\n\n"
          "Une ligne par fait : la date, l'heure, la personne, et le fait.\n"
          "Une ligne que tu retires ici disparaît de ce qu'il lit.\n\n")

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _date(texte):
    """2026-11-04 -> datetime.date ; None si ce n'est pas une date."""
    m = _ISO.match((texte or "").strip())
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _texte():
    try:
        with open(CHEMIN, encoding="utf-8") as fichier:
            return fichier.read()
    except OSError:
        return ""


def lignes(contenu=None):
    """Les lignes du catalogue, rangées par date, la plus proche d'abord.

    Une ligne : - 2026-11-04 | 8 h | Olivier | ramener la voiture de mon père.
    Une ligne sans date lisible est ignorée, jamais devinée.
    """
    contenu = _texte() if contenu is None else contenu
    trouvees = []
    for brute in contenu.splitlines():
        brute = brute.strip()
        if not brute.startswith("- "):
            continue
        champs = [champ.strip() for champ in brute[2:].split("|")]
        if len(champs) < 4:
            continue
        quand = _date(champs[0])
        if quand is None:
            continue
        fait = " | ".join(champs[3:]).strip()
        if not fait:
            continue
        trouvees.append({"date": quand.isoformat(), "quand": quand,
                         "heure": champs[1], "sujet": champs[2], "fait": fait,
                         "ligne": brute})
    trouvees.sort(key=lambda l: (l["quand"], l["heure"]))
    return trouvees


def _ecrire(lignes_a_garder):
    os.makedirs(os.path.dirname(CHEMIN), exist_ok=True)
    morceaux = [ENTETE]
    for ligne in lignes_a_garder:
        morceaux.append(ligne["ligne"] + "\n")
    provisoire = CHEMIN + ".part"
    with open(provisoire, "w", encoding="utf-8") as fichier:
        fichier.write("".join(morceaux))
    os.replace(provisoire, CHEMIN)


def ajouter(date, fait, heure="", sujet="", aujourdhui=None):
    """Ajoute un fait daté. Rend la ligne écrite, ou None si elle y était déjà.

    Le doublon se juge sur la date et le fait, pas sur l'heure ni sur la personne :
    redire deux fois le même rendez-vous ne crée pas deux rendez-vous.
    """
    quand = _date(date)
    fait = " ".join((fait or "").split())
    if quand is None or not fait:
        return None
    heure = " ".join((heure or "").split())
    sujet = " ".join((sujet or "").split())
    catalogue = lignes()
    for ligne in catalogue:
        if ligne["date"] == quand.isoformat() and ligne["fait"].lower() == fait.lower():
            return None
    nouvelle = {"date": quand.isoformat(), "quand": quand, "heure": heure,
                "sujet": sujet, "fait": fait,
                "ligne": "- %s | %s | %s | %s" % (quand.isoformat(), heure, sujet, fait)}
    catalogue.append(nouvelle)
    catalogue.sort(key=lambda l: (l["quand"], l["heure"]))
    trop = len(catalogue) - LIGNES_MAX
    if trop > 0:
        catalogue = catalogue[trop:]
    _ecrire(catalogue)
    return nouvelle


def retirer(rang):
    """Retire la ligne numérotée (1 = la première). Rend True si elle existait."""
    catalogue = lignes()
    if not (1 <= rang <= len(catalogue)):
        return False
    catalogue.pop(rang - 1)
    _ecrire(catalogue)
    return True


def texte(aujourdhui=None, devant=JOURS_DEVANT, derriere=JOURS_DERRIERE,
          lignes_max=INJECTEES_MAX, caracteres_max=CARACTERES_MAX):
    """Ce qui part dans le prompt : ce qui vient, puis ce qui vient de se passer."""
    aujourdhui = aujourdhui or datetime.date.today()
    if isinstance(aujourdhui, str):
        aujourdhui = _date(aujourdhui) or datetime.date.today()
    catalogue = lignes()
    if not catalogue:
        return ""
    limite_basse = aujourdhui - datetime.timedelta(days=derriere)
    limite_haute = aujourdhui + datetime.timedelta(days=devant)
    devant_lui = [l for l in catalogue if aujourdhui <= l["quand"] <= limite_haute]
    derriere_lui = [l for l in catalogue if limite_basse <= l["quand"] < aujourdhui]
    morceaux = []
    budget = caracteres_max
    restants = lignes_max
    for titre, groupe in (("Ce qui l'attend :", devant_lui),
                          ("Ce qui vient de se passer :", derriere_lui)):
        if not groupe:
            continue
        bloc = [titre]
        for ligne in groupe:
            if restants <= 0 or budget <= 0:
                break
            morceau = "- %s%s — %s" % (
                ligne["date"],
                (", " + ligne["heure"]) if ligne["heure"] else "",
                ligne["fait"])
            if budget - len(morceau) < 0:
                break
            bloc.append(morceau)
            budget -= len(morceau)
            restants -= 1
        if len(bloc) > 1:
            morceaux.append("\n".join(bloc))
    return "\n\n".join(morceaux)
