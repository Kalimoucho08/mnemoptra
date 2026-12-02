"""Les liens qui ne sautent pas aux yeux.

Deux souvenirs n'ont pas besoin de se ressembler pour parler de la même chose.
La similarité ramène le proche — souvent « la même histoire dite autrement ».
Un lien, c'est autre chose : deux moments qui partagent une structure, avec
d'autres personnes et d'autres mots. C'est comme ça que la mémoire humaine
fonctionne, et c'est ce qui fait dire « tiens, c'est encore ça ».

Le programme ne juge pas l'analogie : il ne sait pas lire deux souvenirs
ensemble. Il choisit des couples qui partagent un domaine (la note de thème)
mais qui ne se ressemblent pas dans les mots, et il demande au modèle ce qu'ils
ont en commun — et surtout où l'analogie s'arrête. Un lien qui ne sait pas dire
où il s'arrête est un horoscope.

Ce qui sort est une hypothèse datée, jamais une vérité : elle se propose comme
une question, et le fichier se corrige à la main.
"""
import datetime
import json
import os
import re

RACINE = os.environ.get("MNEMOPTRA_RACINE") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
CHEMIN = os.environ.get("MNEMOPTRA_LIENS") or os.path.join(
    RACINE, "memoire-vivante", "liens.md")

INTITULE = "UNE PISTE — un lien entre deux souvenirs, à proposer comme une question :"
CONSIGNE = """Ce lien est une hypothèse, pas une vérité : tu le proposes (« ça te fait penser à… ? »), tu ne l'affirmes jamais. Tu dis aussi où l'analogie s'arrête, sinon ce n'est qu'une impression. S'il secoue la tête, tu laisses tomber sans insister."""

MAX_LIENS = 8
MAX_DEMANDES = 40
MOTS_VIDES = frozenset((
    "chose", "choses", "quelque", "moment", "truc", "faire", "dire", "parler",
    "encore", "toujours", "jamais", "vraiment", "quand", "comme", "avec", "dans",
    "pour", "plus", "moins", "aussi", "alors", "donc", "parce", "autre"))


def _mots(texte):
    import unicodedata
    depouille = "".join(c for c in unicodedata.normalize("NFD", str(texte or ""))
                        if unicodedata.category(c) != "Mn").lower()
    return {mot[:5] for mot in re.findall(r"[a-z]{4,}", depouille)
            if mot not in MOTS_VIDES}


def lire(chemin=None):
    """Les liens du fichier : [{jour, a, b, commun, limite}]."""
    chemin = chemin or CHEMIN
    try:
        with open(chemin, encoding="utf-8") as flux:
            texte = flux.read()
    except OSError:
        return []
    liens, courant = [], None
    for ligne in texte.splitlines():
        if ligne.startswith("## "):
            courant = {"jour": ligne[3:].strip(), "a": "", "b": "", "commun": "", "limite": ""}
            liens.append(courant)
        elif courant is None:
            continue
        elif ligne.startswith("- **") and "** ↔ **" in ligne:
            a, _, b = ligne[2:].partition(" ↔ ")
            courant["a"] = a.replace("**", "").strip()
            courant["b"] = b.replace("**", "").strip()
        elif "ce qui est commun :" in ligne:
            courant["commun"] = ligne.split(":", 1)[1].strip()
        elif "où ça s'arrête :" in ligne:
            courant["limite"] = ligne.split(":", 1)[1].strip()
    return [lien for lien in liens if lien["a"] and lien["b"] and lien["commun"]]


def ecrire(liens, chemin=None):
    """Écrit le fichier, en entier. Rend le nombre de liens gardés."""
    chemin = chemin or CHEMIN
    gardes = [l for l in liens if l.get("a") and l.get("b") and l.get("commun")][:MAX_LIENS]
    morceaux = ["# Les liens entre les souvenirs", "",
                "> Des hypothèses, pas des vérités : chacune porte sa date, ce qui est",
                "> commun, et où l'analogie s'arrête. Une ligne retirée à la main ne",
                "> revient pas.", ""]
    for lien in gardes:
        morceaux.append("## " + (lien.get("jour") or "")[:10])
        morceaux.append("- **" + lien["a"] + "** ↔ **" + lien["b"] + "**")
        morceaux.append("  ce qui est commun : " + lien["commun"])
        if lien.get("limite"):
            morceaux.append("  où ça s'arrête : " + lien["limite"])
        morceaux.append("")
    dossier = os.path.dirname(chemin)
    if dossier:
        os.makedirs(dossier, exist_ok=True)
    with open(chemin + ".part", "w", encoding="utf-8") as flux:
        flux.write(chr(10).join(morceaux))
    os.replace(chemin + ".part", chemin)
    return len(gardes)


def texte(extraits, liens=None):
    """Le bloc à ajouter quand un souvenir servi est l'un des deux du lien."""
    liens = lire() if liens is None else liens
    if not liens or not extraits:
        return None
    retenus = []
    for lien in liens:
        for cote in ("a", "b"):
            titre = lien.get(cote) or ""
            for extrait in extraits:
                mots_titre = _mots(titre)
                if not mots_titre:
                    continue
                communs = mots_titre & _mots((extrait.get("titre") or "") + " " +
                                             (extrait.get("texte") or "")[:400])
                if len(communs) * 2 >= len(mots_titre):
                    retenus.append(lien)
                    break
            else:
                continue
            break
    if not retenus:
        return None
    lignes = [INTITULE, CONSIGNE, ""]
    for lien in retenus[:2]:
        lignes.append("- « " + lien["a"] + " » et « " + lien["b"] + " » ont quelque chose")
        lignes.append("  en commun : " + lien["commun"])
        if lien.get("limite"):
            lignes.append("  mais cela s'arrête là : " + lien["limite"])
    return chr(10).join(lignes)


# --- la passe ---------------------------------------------------------------

DEMANDE = """Tu lis des souvenirs de l'utilisateur, tous du même domaine, avec leurs titres.
Tu cherches des liens qui ne sautent pas aux yeux : deux souvenirs qui parlent de
choses différentes mais qui ont la même chose dessous (la même peur, le même besoin,
la même façon de se protéger, la même scène avec un autre visage).

Réponds uniquement dans ce format, un bloc par lien, et rien d'autre :

LIEN:
A: le titre exact du premier souvenir
B: le titre exact du second souvenir
VERDICT: LIEN ou REPETITION
COMMUN: une phrase, ce qu'ils partagent vraiment
LIMITE: une phrase, où l'analogie s'arrête
FIN

Règles dures :
- les deux titres doivent être écrits exactement comme dans la liste ;
- VERDICT vaut REPETITION quand les deux souvenirs racontent déjà le même épisode
  (deux versions d'une même scène, deux fiches du même moment) : ce n'est pas un
  lien, et tu le dis dans ce champ plutôt que de le ranger dans LIMITE ;
- si tu n'as rien de solide, tu réponds : RIEN. Une belle impression qui ne tient
  pas est pire que rien.
"""


def _morceaux(documents, combien=MAX_DEMANDES):
    lignes = []
    vus = set()
    for document in documents:
        titre = (document.get("titre") or "").strip()
        if not titre or titre in vus:
            continue
        texte = (document.get("texte") or "").strip().replace(chr(10), " ")
        if len(texte) < 80:
            continue
        vus.add(titre)
        lignes.append("- " + titre + " : " + texte[:260])
        if len(lignes) >= combien:
            break
    return lignes


def demande(morceaux):
    return [{"role": "system", "content": DEMANDE},
            {"role": "user", "content": chr(10).join(morceaux)}]


def _meme_histoire(a, b):
    """Deux titres qui se ressemblent trop racontent le même moment."""
    mots_a, mots_b = _mots(a), _mots(b)
    if not mots_a or not mots_b:
        return False
    return len(mots_a & mots_b) * 2 >= min(len(mots_a), len(mots_b))


def _blocs(texte, titres):
    """Ce que le modèle a répondu ; un lien dont les titres n'existent pas est jeté."""
    liens, courant = [], None
    for ligne in str(texte or "").splitlines():
        depouillee = ligne.strip()
        if depouillee.upper().startswith("LIEN"):
            courant = {"jour": "", "a": "", "b": "", "commun": "", "limite": "",
                       "verdict": ""}
            liens.append(courant)
        elif courant is None:
            continue
        elif depouillee.upper().startswith("A:"):
            courant["a"] = depouillee[2:].strip().strip("«»\" ")
        elif depouillee.upper().startswith("B:"):
            courant["b"] = depouillee[2:].strip().strip("«»\" ")
        elif depouillee.upper().startswith("VERDICT:"):
            courant["verdict"] = depouillee[8:].strip().upper()
        elif depouillee.upper().startswith("COMMUN:"):
            courant["commun"] = depouillee[7:].strip()
        elif depouillee.upper().startswith("LIMITE:"):
            courant["limite"] = depouillee[7:].strip()
    gardes = []
    for lien in liens:
        if not (lien["a"] and lien["b"] and lien["commun"]):
            continue
        if lien["a"] not in titres or lien["b"] not in titres or lien["a"] == lien["b"]:
            continue
        if "REPETITION" in (lien.get("verdict") or ""):
            continue
        if _meme_histoire(lien["a"], lien["b"]):
            continue
        gardes.append(lien)
    return gardes


def fondre(anciens, nouveaux, jour=None):
    """Un lien déjà connu (même couple) n'est pas redoublé."""
    jour = jour or datetime.date.today().isoformat()
    resultat = [lien for lien in anciens]
    couples = {frozenset((lien["a"], lien["b"])) for lien in anciens}
    for lien in nouveaux:
        if frozenset((lien["a"], lien["b"])) in couples:
            continue
        lien = dict(lien)
        lien["jour"] = jour
        resultat.append(lien)
        couples.add(frozenset((lien["a"], lien["b"])))
    return resultat


# --- la passe ---------------------------------------------------------------

PAR_THEME = 5
THEMES_SUIVIS = ("deuil", "enfants", "famille", "identite", "couple", "sante",
                 "travail", "emotions", "ecriture")


def souvenirs(combien=MAX_DEMANDES, tour=0):
    """Un échantillon de souvenirs, un par conversation, pris dans tout l'historique.

    Ce qui se relie, ce sont les moments racontés, pas les paragraphes d'une fiche :
    chaque conversation est une histoire, et c'est entre elles que les liens existent.
    L'échantillon tourne à chaque passe, sinon le fichier se remplirait toujours des
    mêmes trois analogies.
    """
    import recherche
    ix = recherche.index()
    ix.rafraichir()
    propres = []
    for fiche in ix.fiches():
        try:
            texte = ix.lire(fiche.get("chemin") or "")
        except (OSError, ValueError):
            continue
        if not texte or len(texte) < 120:
            continue
        entete = recherche.entete(texte) or {}
        titre = (entete.get("titre") or "").strip()
        if not titre:
            continue
        propres.append({"titre": titre,
                        "date": (entete.get("date") or "").strip()[:10],
                        "texte": recherche.sans_entete(texte).strip()})
    # Deux fiches du même moment ne se relient pas : ce serait prendre une
    # répétition pour une découverte (vu le 02/12 : « La voiture qui se dégrade »
    # et « Une voiture qui se dégrade », deux versions du même dimanche).
    uniques = []
    for propre in propres:
        if any(_meme_histoire(propre["titre"], garde["titre"]) for garde in uniques):
            continue
        uniques.append(propre)
    propres = uniques
    if not propres:
        return []
    combien = min(combien, len(propres))
    pas = max(1, len(propres) // combien)
    depart = (tour * 7) % len(propres)
    return [propres[(depart + numero * pas) % len(propres)] for numero in range(combien)]


def _titres_connus(morceaux):
    return {(ligne[2:].split(" : ")[0]).strip() for ligne in morceaux if ligne.startswith("- ")}


def _deja_aujourd_hui():
    try:
        with open(CHEMIN + ".jour", encoding="utf-8") as flux:
            return flux.read().strip() == datetime.date.today().isoformat()
    except OSError:
        return False


def _noter_le_jour():
    with open(CHEMIN + ".jour", "w", encoding="utf-8") as flux:
        flux.write(datetime.date.today().isoformat())


def chercher(tour=None, forcer=False):
    """Une passe : lire un échantillon de souvenirs, proposer des liens, écrire.

    Une seule passe par jour : elle coûte un appel, et les liens ne changent pas
    d'une conversation à l'autre. `forcer=True` pour la lancer à la main.

    Rend le nombre de liens connus après la passe, ou None si rien n'a pu être fait.
    """
    if os.environ.get("MNEMOPTRA_SANS_RESEAU") == "1":
        return None
    if not forcer and _deja_aujourd_hui():
        return None
    anciens = lire()
    documents = souvenirs(tour=len(anciens) if tour is None else tour)
    if len(documents) < 6:
        return None
    morceaux = _morceaux(documents)
    if len(morceaux) < 6:
        return None
    import redaction  # tard : redaction lit deja liens
    corps = json.loads(redaction._requete(demande(morceaux)).decode("utf-8"))
    reponse = redaction._appel_texte("liens", corps, 180)
    if not reponse:
        return None
    texte = (reponse[0] or "").strip()
    # Le jour ne se marque qu'une fois la réponse lue : marqué avant, une
    # réponse illisible coûtait la passe du jour (revue du 03/12/2026).
    if not texte or texte.upper().startswith("RIEN"):
        _noter_le_jour()
        return len(anciens)
    nouveaux = _blocs(texte, _titres_connus(morceaux))
    if not nouveaux:
        _noter_le_jour()
        return len(anciens)
    connus = ecrire(fondre(anciens, nouveaux))
    _noter_le_jour()
    return connus


def main(arguments):
    """python3 app/liens.py            -> les liens connus
       python3 app/liens.py --chercher -> une passe sur un échantillon de souvenirs
       python3 app/liens.py --essai    -> ce que le modèle propose, sans rien écrire
    """
    if "--chercher" in arguments or "--essai" in arguments:
        if "--essai" in arguments:
            documents = souvenirs()
            morceaux = _morceaux(documents)
            if len(morceaux) < 6:
                print("pas assez de souvenirs pour une passe")
                return 0
            import redaction
            corps = json.loads(redaction._requete(demande(morceaux)).decode("utf-8"))
            reponse = redaction._appel_texte("liens", corps, 180)
            print(((reponse or ("", ""))[0] or "").strip() or "(rien)")
            return 0
        total = chercher(forcer=True)
        print("liens connus :", total if total is not None else "rien à faire")
        return 0
    connus = lire()
    if not connus:
        print("aucun lien pour l'instant — " + CHEMIN)
        return 0
    for lien in connus:
        print("- " + lien["a"] + "  <->  " + lien["b"])
        print("  commun : " + lien["commun"])
        if lien.get("limite"):
            print("  limite : " + lien["limite"])
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))

