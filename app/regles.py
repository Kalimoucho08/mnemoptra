"""Ce que l'utilisateur a demandé de faire, ou de ne plus faire.

Un seul fichier, deux sections plus les promesses du miroir, lu à chaque réponse.
Il vit dans memoire-vivante/, donc il est lisible et corrigeable depuis la page
« sa mémoire » : une règle que la machine a mal comprise se retire d'un clic,
sans toucher au code.

Le fichier ne contient que le durable. Une remarque ponctuelle n'y entre pas :
elle reste dans le résumé de la conversation. Chaque ligne porte la date, la
règle, et la phrase de l'utilisateur entre guillemets — sans elle, la règle est refusée.

Forme d'une ligne (trois champs séparés par « | ») :

    - 2026-11-02 | Ne me dis plus que tu es désolé. | « arrête de me dire ça »
"""
import datetime
import os

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.environ.get("MNEMOPTRA_CONSIGNES") or os.path.join(
    RACINE, "memoire-vivante", "consignes.md")

# Le plafond de la conception : 1 200 caractères de règles, 600 d'engagements.
# Au-delà, les lignes les plus anciennes ne sont plus lues du tout.
PLAFOND = 1800

INTITULE = ("CE QUE L'UTILISATEUR T'A DEMANDÉ DE FAIRE, OU DE NE PLUS FAIRE — des "
            "règles de conduite, pas des faits sur sa vie. Elles passent avant ta fiche de "
            "personnage : un trait de ton caractère ne t'autorise jamais à faire ce "
            "qui est interdit ici, et il ne t'autorise pas non plus à ignorer ce qui "
            "est demandé.")

ENTETE = ("# Ce que je te demande\n\n"
          "Une ligne par règle : la date, la règle, et la phrase de l'utilisateur entre guillemets.\n"
          "Une ligne que tu retires ici disparaît de ce qu'il lit.\n")

SECTIONS = (("faire", "## À continuer"),
            ("ne_plus_faire", "## À ne plus faire"),
            ("engagement", "## Ce que j'ai promis"))


def lire():
    """Rend le texte du fichier, coupé au plafond, ou "" s'il n'existe pas encore."""
    try:
        with open(CHEMIN, encoding="utf-8") as fichier:
            texte = fichier.read()
    except OSError:
        return ""
    texte = texte.strip()
    if not texte:
        return ""
    if len(texte) > PLAFOND:
        # On coupe sur une fin de ligne : une règle à moitié lue vaut moins que
        # pas de règle du tout.
        texte = texte[:PLAFOND]
        coupe = texte.rfind("\n")
        texte = texte[:coupe] if coupe > 0 else ""
    return texte


def _nu(texte):
    """Forme comparable d'une règle : minuscules, espaces simples, ponctuation ôtée."""
    return " ".join(str(texte or "").lower().split()).strip(" .!?,;:—-«»\"'")


def _relire(textes):
    """Rend les lignes du fichier, et ce qu'elles disent déjà."""
    return [ligne.rstrip("\n") for ligne in textes.splitlines()] if textes else []


def _regles_ecrites(lignes):
    """Rend [(indice, sens, texte)] pour chaque ligne de règle déjà présente."""
    trouvees = []
    sens = ""
    for indice, ligne in enumerate(lignes):
        depouillee = ligne.strip()
        for cle, titre in SECTIONS:
            if depouillee == titre:
                sens = cle
                break
        if not depouillee.startswith("- ") or not sens:
            continue
        champs = [" ".join(morceau.split()) for morceau in depouillee[2:].split(" | ")]
        if len(champs) < 3:
            continue
        trouvees.append((indice, sens, _nu(champs[1])))
    return trouvees


def _ecrire(lignes):
    """Écrit le fichier en entier, par fichier temporaire : jamais à moitié."""
    dossier = os.path.dirname(CHEMIN)
    if dossier:
        os.makedirs(dossier, exist_ok=True)
    temporaire = CHEMIN + ".part"
    with open(temporaire, "w", encoding="utf-8") as fichier:
        fichier.write("\n".join(lignes).rstrip() + "\n")
    os.replace(temporaire, CHEMIN)


def _squelette():
    lignes = ENTETE.rstrip("\n").split("\n") + [""]
    for _, titre in SECTIONS:
        lignes += [titre, ""]
    return lignes


def _ajouter_une(lignes, sens, texte, citation, aujourdhui, compte):
    """Ajoute une règle au fichier, ou dit pourquoi elle n'entre pas."""
    texte = " ".join(str(texte or "").split())
    citation = " ".join(str(citation or "").split())
    if len(texte) < 12:
        compte["refusees_courtes"] += 1
        return
    if not citation:
        # Sans la phrase de l'utilisateur, on ne saurait plus d'où sort la règle.
        compte["refusees_citation"] += 1
        return
    neuve = _nu(texte)
    deja = _regles_ecrites(lignes)
    for indice, sens_connu, texte_connu in deja:
        if texte_connu != neuve:
            continue
        if sens_connu == sens:
            compte["doublons"] += 1
            return
        # La même phrase, mais dans l'autre sens : la plus récente gagne, et
        # l'ancienne reste lisible, barrée de sa date.
        lignes[indice] = lignes[indice] + " (remplacée le " + aujourdhui + ")"
        compte["remplacees"] += 1
        break
    titre = dict(SECTIONS)[sens]
    if titre in [ligne.strip() for ligne in lignes]:
        place = [ligne.strip() for ligne in lignes].index(titre) + 1
    else:
        lignes += ["", titre]
        place = len(lignes)
    # Les plus récentes d'abord : la première lue est celle qui vient d'être dite.
    lignes.insert(place, "- " + aujourdhui + " | " + texte + " | « " + citation + " »")
    compte["ecrites"] += 1


def ajouter(consignes=None, engagements=None, aujourdhui=None):
    """Écrit les règles durables d'un échange. Rend le compte rendu de ce qu'il a fait.

    Cinq garde-fous, dans cet ordre : la règle doit être assez longue pour vouloir
    dire quelque chose, porter la phrase de l'utilisateur, ne pas être déjà là, ne pas
    dépasser le plafond, et une contradiction ne supprime jamais l'ancienne ligne.
    """
    aujourdhui = aujourdhui or datetime.date.today().isoformat()
    compte = {"ecrites": 0, "doublons": 0, "remplacees": 0, "refusees_citation": 0,
              "refusees_courtes": 0, "plein": 0}
    textes = ""
    try:
        with open(CHEMIN, encoding="utf-8") as fichier:
            textes = fichier.read()
    except OSError:
        pass
    lignes = _relire(textes) if textes.strip() else _squelette()
    for regle in (consignes or []):
        if not isinstance(regle, dict):
            continue
        sens = str(regle.get("sens") or "ne_plus_faire").strip()
        if sens not in dict(SECTIONS):
            continue
        _ajouter_une(lignes, sens, regle.get("texte"), regle.get("citation"),
                     aujourdhui, compte)
    for promesse in (engagements or []):
        if not isinstance(promesse, dict):
            continue
        _ajouter_une(lignes, "engagement", promesse.get("texte"),
                     promesse.get("citation"), aujourdhui, compte)
    if compte["ecrites"] == 0:
        return compte
    if len("\n".join(lignes)) > PLAFOND:
        # Plein : on n'écrit rien plutôt que de jeter une règle en silence.
        compte["plein"] = 1
        compte["ecrites"] = 0
        return compte
    try:
        _ecrire(lignes)
    except OSError:
        compte["ecrites"] = 0
    return compte
