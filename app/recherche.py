"""Recherche dans la mémoire de Mnemoptra.

Trois familles de documents, par ordre d'autorité :
- memoire/          la mémoire primordiale, réécrite et datée (figée en v1)
- memoire-etendue/  ce que l'utilisateur a approuvé depuis d'autres espaces Perplexity
- donnees/*/out/    les conversations brutes, dictées, non relues

Aucune dépendance : BM25 maison, suffisant pour une trentaine de documents.
"""
from __future__ import annotations

import datetime
import glob
import math
import os
import re
import threading
import unicodedata

import acces
import charge
import nettoyage
import notation

# MNEMOPTRA_RACINE déplace la racine de la MÉMOIRE lue, pas celle du code : les
# tests font ainsi travailler l'index sur une mémoire fabriquée, jamais sur la
# vraie (une correction dans /memoire ne doit pas faire rougir la suite).
RACINE = (os.environ.get("MNEMOPTRA_RACINE")
          or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAMILLES = [
    {"motif": "memoire/*.md", "genre": "primordiale", "poids": 1.7},
    {"motif": "memoire-etendue/**/*.md", "genre": "etendue", "poids": 1.35},
    {"motif": "memoire-episodique/**/*.md", "genre": "souvenir", "poids": 1.45},
    {"motif": "memoire-vivante/*.md", "genre": "vivante", "poids": 1.55},
    {"motif": "memoire-conversations/*.md", "genre": "conversation_resumee", "poids": 1.45},
    {"motif": "donnees/*/approuvees/*.md", "genre": "approuvee", "poids": 1.35},
    {"motif": "donnees/*/out/*.md", "genre": "brute", "poids": 1.0},
]

# Ces trois fichiers parlent de la mémoire, pas de l'utilisateur : les chercher
# ramènerait des consignes au lieu de faits.
EXCLUS = {"memoire/README.md", "memoire/PLAN-ENTRETIEN.md", "memoire/99-sommaire.md"}

GENRES_LISIBLES = {
    "primordiale": "fiche",
    "etendue": "fiche approuvée",
    "approuvee": "conversation approuvée",
    "conversation_approuvee": "conversation approuvée",
    "conversation_triee": "conversation triée (non relue)",
    "souvenir": "souvenir",
    "vivante": "ce qu'il a noté",
    "conversation_resumee": "ce qu'on s'est dit",
    "brute": "conversation",
}

# Seuils de prudence : en dessous, Mnemoptra dit qu'il n'a rien noté.
COUVERTURE_MIN = 0.65
SCORE_MIN = 1.2

# Le sens des mots, quand un modèle de compréhension est branché (vecteurs.py).
# Nul par défaut : la recherche reste exactement lexicale, et rien ne dépend
# d'un service qui pourrait être éteint. Celui qui branche le crochet est appelé
# avec (question, notes triées, documents) et rend les notes réordonnées.
SEMANTIQUE = None

# Une question factuelle (« quand est mort mon père ? ») demande un fait, pas une
# conversation qui parle de ce fait. Mesuré le 29/10 : à cette question, les neuf
# premiers passages étaient des conversations et des fiches sur la mort, et la
# ligne qui porte la date et l'heure arrivait douzième — donc jamais servie.
# Ce facteur les remet derrière les faits datés. 0 = aucune correction.
FACTEUR_CONVERSATION_FACTUELLE = 0.7
MOTIF_QUESTION_FACTUELLE = re.compile(
    r"^\s*(quand|quel|quelle|quels|quelles|combien|où|ou\b|qui|comment"
    r"|[àa] quelle heure)", re.I)
# Une question qui demande une date (« quand ? », « à quelle heure ? ») trouve sa
# réponse dans le passage qui porte une date, pas dans celui qui parle du même
# sujet sans la dater.
BONUS_QUESTION_DATE = 2.2
MOTIF_QUESTION_DATE = re.compile(
    r"\b(quand|[àa] quelle heure|quelle date|quel jour|depuis quand)\b", re.I)
# La date en tête d'une ligne de mémoire vivante dit quand la ligne a été
# écrite, pas quand le fait a eu lieu : elle ne compte pas comme « ce passage
# porte une date ».
MOTIF_ENTETE_DATE = re.compile(r"^\s*(?:[-–—*]\s*)?\**\d{1,2}/\d{1,2}/\d{4}\**\s*·?\s*")
MOTIF_DATE = re.compile(
    r"\b\d{1,2}\s*/\s*\d{1,2}\s*/\s*\d{4}\b"
    r"|\ble\s+\d{1,2}\s+(?:janvier|février|fevrier|mars|avril|mai|juin|juillet|"
    r"août|aout|septembre|octobre|novembre|décembre|decembre)\b"
    r"|\b\d{1,2}\s*h\s*\d{2}\b", re.I)

MOTS_VIDES = set("""
a ai aie ainsi alors au aucun aussi autre aux avais avait avant avec avoir
bon c ca ce ces cet cette ceux chaque ci comme comment dans de dehors depuis des
du elle elles en encore est et etaient etais etait etant etre eu eux
fait faire fois font hors ici il ils je juste la le les leur leurs lui ma
mais malgre me meme mes mien moi mon ne ni non nos notre nous on ont ou oui
par parce pas peu peut plus plusieurs pour pourquoi quand que quel quelle qui
quoi sa sans se ses si sien soi son sont sous suis sur ta te tes toi ton tu
un une va vers voici voila vos votre vous y
qu quels quelles combien cela celui celle ceux dont donc puis
vu voir dit dire parle parler arrive arriver passe passer prend prendre
sais savoir veux vouloir peux pouvoir dois devoir faut faudrait
tout tous toute toutes rien vraiment plutot beaucoup tres
passee passees passent passait passe
arrivee arrivees arrivent arrivait
souviens souvenir rappelle rappeler
""".split())


def normaliser(texte):
    texte = unicodedata.normalize("NFD", texte.lower())
    return "".join(c for c in texte if unicodedata.category(c) != "Mn")


MOTS_VIDES = {normaliser(m) for m in MOTS_VIDES}


def mots(texte):
    return [m for m in re.findall(r"[a-z0-9]+", normaliser(texte))
            if len(m) > 1 and m not in MOTS_VIDES]


def nettoyer(texte):
    texte = re.sub(r"<[^>]+>", " ", texte)
    texte = re.sub(r"\[\^\d+_\d+\]", "", texte)
    texte = texte.replace("**", "").replace("__", "")
    texte = re.sub(r"[ \t]+", " ", texte)
    # Ce que Whisper a inventé dans une conversation ne doit pas être servi
    # comme un souvenir (signale le 27/10 : « sous-titrage », « merci merci »).
    return nettoyage.nettoyer(texte.strip())


def entete(texte):
    """Lit le petit en-tete YAML de provenance (--- ... ---)."""
    if not texte.startswith("---"):
        return {}
    fin = texte.find("\n---", 3)
    if fin == -1:
        return {}
    champs = {}
    for ligne in texte[3:fin].strip().splitlines():
        if ":" in ligne:
            cle, valeur = ligne.split(":", 1)
            champs[cle.strip().lower()] = valeur.strip().strip('"').strip("'")
    return champs


def sans_entete(texte):
    """Neutralise l'en-tete de provenance en gardant les numeros de ligne."""
    if not texte.startswith("---"):
        return texte
    fin = texte.find("\n---", 3)
    if fin == -1:
        return texte
    fin = texte.find("\n", fin + 1)
    fin = len(texte) if fin == -1 else fin + 1
    return "\n" * texte[:fin].count("\n") + texte[fin:]


def _titre_document(texte, chemin):
    for ligne in texte.splitlines():
        m = re.match(r"^#\s+(.+)$", ligne.strip())
        if m:
            return nettoyer(m.group(1))[:120]
    return os.path.splitext(os.path.basename(chemin))[0]


def _sections(texte):
    """Découpe un fichier Markdown en sections de niveau 1 à 4."""
    sections = []
    courante = {"titre": "", "debut": 1, "lignes": []}
    for numero, ligne in enumerate(texte.splitlines(), 1):
        m = re.match(r"^(#{1,4})\s+(.+?)\s*$", ligne)
        if m:
            if courante["lignes"]:
                sections.append(courante)
            # Le titre de niveau 1 est déjà le titre du document : le garder comme
            # titre de section ferait gagner le chapô à toutes les questions.
            titre_section = "" if len(m.group(1)) == 1 else nettoyer(m.group(2))
            courante = {"titre": titre_section, "debut": numero, "lignes": []}
        else:
            courante["lignes"].append((numero, ligne))
    if courante["lignes"]:
        sections.append(courante)
    return sections


def _blocs(section, taille_max=800):
    """Regroupe les lignes d'une section en blocs d'environ taille_max caractères."""
    blocs, tampon, debut, taille, fin = [], [], None, 0, 0
    for numero, ligne in section["lignes"]:
        if not ligne.strip():
            continue
        if debut is None:
            debut = numero
        tampon.append(ligne)
        taille += len(ligne) + 1
        fin = numero
        if taille >= taille_max:
            blocs.append((debut, fin, "\n".join(tampon)))
            tampon, debut, taille = [], None, 0
    if tampon:
        blocs.append((debut, fin, "\n".join(tampon)))
    return blocs



CHAMPS_NOTE = ("valence", "intensite", "delicatesse", "statut", "fiabilite",
              "theme", "quand", "personnes", "portee", "calculee")


def _note_compacte(note):
    """Ce que l'extrait emporte de sa note, sans alourdir l'index."""
    if not note:
        return None
    return {champ: note.get(champ) for champ in CHAMPS_NOTE if champ in note}


def _date_pleine(quand):
    """AAAA -> 1er juillet, AAAA-MM -> le 15 : une fraîcheur approximative vaut
    mieux qu'aucune, et on ne fait jamais semblant d'avoir le jour."""
    quand = str(quand or "").strip()
    if len(quand) == 4:
        return quand + "-07-01"
    if len(quand) == 7:
        return quand + "-15"
    if len(quand) == 10:
        return quand
    return ""


# Les mots par lesquels on parle de quelqu'un, et le nom que la mémoire porte.
# Sans ce pont, « ma fille » ne mène jamais au fait qui dit « Camille ». Les noms
# ne sont pas devinés : ils se déclarent dans memoire/personnes.md, une ligne par
# lien, sous la forme « ma fille : Camille ». Au départ le fichier n'existe pas,
# et aucun pont n'est posé.
def _ponts_declares():
    chemin = os.path.join(RACINE, "memoire", "personnes.md")
    ponts = []
    try:
        with open(chemin, encoding="utf-8") as flux:
            lignes = list(flux)
    except OSError:
        return ()
    for ligne in lignes:
        ligne = ligne.strip(" -\t\r\n")
        if not ligne or ligne.startswith("#") or ":" not in ligne:
            continue
        expression, _, noms = ligne.partition(":")
        expression = normaliser(expression).strip()
        lies = tuple(n.strip() for n in noms.split(",") if n.strip())
        if expression and lies:
            ponts.append((expression, lies))
    return tuple(ponts)


ALIAS = _ponts_declares()


# Ce que pèse un document qui nomme la personne cherchée sans partager un mot
# avec la question. Calé pour entrer dans les quinze candidats, pas pour passer
# devant un document qui répond vraiment aux mots de la question.
BONUS_ENTITE = 6.0


def _entites(question):
    """Les noms de la mémoire que la question désigne sans les nommer."""
    texte = normaliser(question)
    noms = set()
    for expression, lies in ALIAS:
        if expression in texte:
            noms.update(lies)
    return noms


def _fraicheur(date_texte):
    """Le récent pèse au moins autant que l'ancien : la mémoire se nourrit, elle ne se classe pas.

    Sans date, un document garde son poids de famille. Avec une date, il peut
    doubler le jour même et retrouve son poids après quelques mois : vieillir
    n'efface pas, mais laisse passer devant ce qui est vif.
    """
    try:
        quand = datetime.date.fromisoformat(str(date_texte)[:10])
    except (TypeError, ValueError):
        return 1.0
    age = (datetime.date.today() - quand).days
    if age < 0:
        age = 0
    return 1.0 + 0.6 * math.exp(-age / 45.0)


class Index:
    def __init__(self):
        self._verrou = threading.Lock()
        self._signature = None
        self._documents = []
        self._lexique = []
        self._df = {}
        self._longueur_moyenne = 0.0
        self._construit_le = None

    # -- construction -------------------------------------------------
    def _fichiers(self):
        trouves = []
        for famille in FAMILLES:
            motif = os.path.join(RACINE, famille["motif"])
            for chemin in sorted(glob.glob(motif, recursive=True)):
                rel = os.path.relpath(chemin, RACINE).replace(os.sep, "/")
                if rel in EXCLUS or not os.path.isfile(chemin):
                    continue
                try:
                    infos = os.stat(chemin)
                except OSError:
                    continue
                # st_ctime_ns change meme quand une restauration remet la date :
                # sans lui, un fichier reecrit a taille egale restait indexe a l ancien.
                trouves.append((rel, infos.st_mtime_ns, infos.st_size, infos.st_ctime_ns))
        return tuple(trouves)

    def rafraichir(self):
        signature = self._fichiers()
        if signature == self._signature:
            return
        with self._verrou:
            if signature == self._signature:
                return
            documents = []
            for famille in FAMILLES:
                motif = os.path.join(RACINE, famille["motif"])
                for chemin in sorted(glob.glob(motif, recursive=True)):
                    rel = os.path.relpath(chemin, RACINE).replace(os.sep, "/")
                    if rel in EXCLUS or not os.path.isfile(chemin):
                        continue
                    try:
                        with open(chemin, encoding="utf-8", errors="replace") as fichier:
                            texte = fichier.read()
                    except OSError:
                        continue
                    documents.extend(self._decouper(rel, texte, famille))
            lexique = []
            df = {}
            for document in documents:
                tf = {}
                for mot in mots(document["titre"] + " " + document["section"]):
                    tf[mot] = tf.get(mot, 0) + 1
                for mot in mots(document["texte"]):
                    tf[mot] = tf.get(mot, 0) + 1
                document["longueur"] = sum(tf.values()) or 1
                lexique.append(tf)
                for mot in tf:
                    df[mot] = df.get(mot, 0) + 1
            self._documents = documents
            self._lexique = lexique
            self._df = df
            self._longueur_moyenne = (
                sum(d["longueur"] for d in documents) / len(documents) if documents else 0.0)
            self._signature = signature
            self._construit_le = True

    def _decouper(self, rel, texte, famille):
        entete_doc = entete(texte)
        texte = sans_entete(texte)
        titre = _titre_document(texte, rel)
        genre = famille["genre"]
        poids = famille["poids"]
        if genre == "etendue" and entete_doc.get("type") == "conversation":
            genre = ("conversation_approuvee" if entete_doc.get("verifie") == "oui"
                     else "conversation_triee")
        # La note du document (ou, pour une conversation triée, ses marques
        # calculées) : couleur, poids, délicatesse, date de l'événement.
        note_doc = notation.note(rel)
        if not note_doc and genre.startswith("conversation"):
            note_doc = notation.marques(rel, texte)
        if genre.startswith("conversation") and genre != "conversation_resumee":
            # Une dictée brute ne pèse pas autant qu'une fiche relue : à
            # pertinence égale, la fiche doit passer devant.
            poids = 0.95
        elif genre == "etendue":
            poids = 1.5
        elif genre == "souvenir":
            # La mémoire humaine est attachée aux émotions : plus le moment a
            # compté, plus le souvenir remonte. La note du modèle fait foi
            # quand elle existe ; l'en-tête du fichier n'est que le filet.
            intensite = None
            if note_doc and note_doc.get("intensite"):
                intensite = int(note_doc["intensite"])
            else:
                try:
                    intensite = int(entete_doc.get("intensite", "1"))
                except ValueError:
                    intensite = 1
            poids = min(1.8, 1.2 + 0.12 * max(0, min(5, intensite)))
        # La fraîcheur ne s'applique qu'aux moments vécus : un souvenir, une
        # conversation. La date d'une fiche dit quand elle a été écrite, pas
        # quand les choses sont arrivées — elle ne doit pas la faire remonter.
        # Pour un souvenir, c'est la date de l'ÉVÉNEMENT notée par le modèle
        # qui compte : un fait de 2020 ne rajeunit pas parce qu'on le note.
        date_doc = entete_doc.get("date", "")
        date_evenement = date_doc
        if genre == "souvenir" and note_doc and note_doc.get("quand"):
            date_evenement = _date_pleine(note_doc["quand"]) or date_doc
        if date_evenement and (genre == "souvenir" or genre.startswith("conversation")):
            poids *= _fraicheur(date_evenement)
        if genre == "vivante":
            # Un fait par extrait : dans un fichier de 2 700 lignes, des blocs de
            # cinq faits ne laissaient servir que deux faits par reponse
            # (mesure du 27/10) — et un fait barre restait indexe, donc servi.
            sections = [{"titre": "", "lignes": [(numero, ligne)]}
                        for numero, ligne in enumerate(texte.split(chr(10)), 1)
                        if ligne.startswith("- ") and "~~" not in ligne]
        else:
            sections = _sections(texte)
        if genre.startswith("conversation"):
            # Une conversation exportée mêle SES mots (### Question) et la prose de
            # Perplexity (### Réponse). La mémoire, c'est ce qu'il a dit : on ne
            # garde que les questions. Sans cette coupe, les réponses génériques
            # de Perplexity (« comment réparer un robinet ») entrent comme si
            # c'étaient des faits sur lui.
            questions = [s for s in sections if s["titre"].strip().lower() == "question"]
            if questions:
                sections = questions
        sorties = []
        for section in sections:
            note_section = notation.note(rel, section["titre"]) if section["titre"] else None
            note = _note_compacte(note_section or note_doc)
            for debut, fin, brut in _blocs(section):
                contenu = nettoyer(brut)
                if len(contenu) < 40:
                    continue
                sorties.append({
                    "chemin": rel,
                    "genre": genre,
                    "poids": poids,
                    "note": note,
                    "titre": titre,
                    "date": entete_doc.get("date", ""),
                    "section": section["titre"],
                    "debut": debut,
                    "fin": fin,
                    "texte": contenu,
                })
        return sorties

    # -- recherche ----------------------------------------------------
    def _idf(self, mot, total):
        df = self._df.get(mot, 0)
        return math.log(1 + (total - df + 0.5) / (df + 0.5))

    def chercher(self, question, nombre=6, profond=False, plafond=5, coupe=0.25,
                 par_fichier_max=3, sens=True):
        # plafond et coupe existent pour le banc du juge de classement : il lui faut
        # plus de candidats que les cinq servis. Les valeurs par defaut sont celles
        # de l'application — aucun changement pour elle.
        self.rafraichir()
        termes = sorted(set(mots(question)))
        entites_normalises = {normaliser(nom) for nom in _entites(question)}
        if not termes or not self._documents:
            return {"extraits": [], "connu": False, "couverture": 0.0,
                    "meilleur": 0.0, "termes": termes}
        total = len(self._documents)
        moyenne = self._longueur_moyenne or 1.0
        k1, b = 1.3, 0.75
        # Un mot inconnu du corpus cherche ses cousins par les cinq premières
        # lettres : "enseigne" trouve "enseignant" sans stemmer tout le français.
        variantes = {}
        for terme in termes:
            if self._df.get(terme):
                variantes[terme] = [terme]
            elif len(terme) >= 5:
                prefixe = terme[:5]
                variantes[terme] = [t for t in self._df if t.startswith(prefixe)][:6]

        factuelle = bool(MOTIF_QUESTION_FACTUELLE.match(question))
        question_date = bool(MOTIF_QUESTION_DATE.search(question))

        notes = []
        brut = {}
        for position, document in enumerate(self._documents):
            tf = self._lexique[position]
            score = 0.0
            for terme in termes:
                formes = variantes.get(terme) or []
                f = max((tf.get(forme, 0) for forme in formes), default=0)
                if not f:
                    continue
                poids_idf = (min(self._idf(forme, total) for forme in formes)
                             if formes and formes != [terme] else self._idf(terme, total))
                score += poids_idf * (f * (k1 + 1)) / (
                    f + k1 * (1 - b + b * document["longueur"] / moyenne))
            # Le pont ne servait à rien quand aucun mot ne se recoupait : le
            # document était écarté avant d'être vu (« naissance » contre « né le
            # 10 juin 1972 », mesuré le 28/10). Un document qui nomme ce que la
            # question désigne entre donc au classement, même sans mot commun.
            nomme_l_entite = bool(entites_normalises) and any(
                nom in tf for nom in entites_normalises)
            if score <= 0 and not nomme_l_entite:
                continue
            if score <= 0:
                score = 1.0
            score *= document["poids"]
            # L'accès (note §7) : ce que le souvenir vaut, corrigé par où il en est.
            # Un souvenir jamais servi garde son poids intact (facteur 1).
            # L'accès ordonne, la pertinence décide qui est servi : on garde le score
            # d'avant, qui sert à la coupe et au seuil « je sais ».
            brut[position] = score
            score *= acces.facteur(document["chemin"])
            # La charge (note §7) : l'intensité que la vie a ajoutée à la note.
            score *= charge.facteur(document["chemin"])
            if factuelle and document["genre"] in ("souvenir", "conversation_resumee",
                                                  "conversation_approuvee"):
                score *= FACTEUR_CONVERSATION_FACTUELLE
            if question_date and BONUS_QUESTION_DATE != 1.0 and MOTIF_DATE.search(
                    MOTIF_ENTETE_DATE.sub("", document["texte"], count=1)):
                score *= BONUS_QUESTION_DATE
            if nomme_l_entite:
                # Le lexique porte des mots normalisés (sans accent, en
                # minuscules) : « Léa » et « Angelique » y sont le même.
                # Un bonus ajouté, et non un simple facteur : multiplier un score
                # déjà faible ne suffisait pas à faire entrer le passage dans les
                # quinze candidats (« naissance » contre « né le 10 juin 1972 »).
                score += BONUS_ENTITE
            note = document.get("note") or {}
            # Il nomme quelqu'un : ce qui le concerne passe devant. Les
            # personnes viennent de la note (lues dans le texte), jamais d'une
            # supposition.
            if note.get("personnes") and any(
                    personne.lower() in question.lower() for personne in note["personnes"]):
                score *= 1.15
            if note.get("delicatesse", 0) >= 3:
                # Une chose délicate n'est pas moins vraie : on ne la fait pas
                # remonter pour autant, mais elle ne doit pas non plus être
                # servie par hasard. Le prompt décide de la dire ou non.
                score *= 0.95
            if profond:
                # « Tu te souviens ? » : il demande d'aller chercher loin. Les
                # fiches et les vieilles conversations passent devant ce qui vient
                # d'être dit — c'est l'inverse d'une question de suivi.
                genre = document["genre"]
                if genre == "primordiale":
                    score *= 1.3
                elif genre == "etendue":
                    score *= 1.15
                elif genre.startswith("conversation"):
                    score *= 0.8
                elif genre == "souvenir":
                    # En mode profond, on retire aussi le bonus de fraîcheur :
                    # « tu te souviens ? » demande justement d'aller chercher
                    # dans ce qui n'est pas d'hier.
                    # La date qui compte est celle de l EVENEMENT, comme pour le
                    # poids : un souvenir de 1985 ecrit en 2026 ne doit pas etre
                    # traite comme recent (trouve par la revue du 27/10).
                    quand = (document.get("note") or {}).get("quand") or ""
                    date_doc = quand or document.get("date", "")
                    attenuation = _fraicheur(date_doc) if date_doc else 1.0
                    score *= 0.9 / attenuation
                # Un moment vécu répond mieux à « tu te souviens ? » qu'un
                # trait de caractère.
                if (document.get("note") or {}).get("statut") == "episode":
                    score *= 1.1
                elif (document.get("note") or {}).get("statut") == "schema":
                    score *= 0.95
            # Le titre de section compte, et le NOM DU FICHIER aussi :
            # "01-enfants.md" est une etiquette choisie a la main.
            mots_titre = set(mots(document["titre"] + " " + document["section"]))
            if document["section"] and any(terme in mots_titre for terme in termes):
                score *= 1.3
            if document["genre"] != "brute":
                nom = set(mots(os.path.basename(document["chemin"])))
                if any(terme in nom for terme in termes):
                    score *= 1.25
            # Coherence : un bloc qui ne porte qu un mot sur trois est moins
            # pertinent qu un bloc qui les porte tous, a score BM25 egal.
            presents = set(termes) & set(tf)
            coherence = sum(self._idf(t, total) for t in presents)
            total_requete = sum(self._idf(t, total) for t in termes) or 1.0
            score *= 0.5 + 0.5 * (coherence / total_requete)
            notes.append((score, position))
        notes.sort(reverse=True)
        if sens and SEMANTIQUE is not None:
            notes = SEMANTIQUE(question, notes, self._documents)
        meilleur = notes[0][0] if notes else 0.0
        meilleur_brut = max(brut.values()) if brut else 0.0
        meilleur_position = notes[0][1] if notes else None

        idf = {terme: self._idf(terme, total) for terme in termes}
        vocabulaire_meilleur = set(self._lexique[meilleur_position]) if meilleur_position is not None else set()
        presents = set()
        for terme in termes:
            formes = variantes.get(terme) or []
            if terme in vocabulaire_meilleur or any(forme in vocabulaire_meilleur for forme in formes):
                presents.add(terme)
        denominateur = sum(idf.values()) or 1.0
        couverture = sum(idf[t] for t in presents) / denominateur
        # La question désigne quelqu'un sans le nommer (« ma fille ») : si le
        # meilleur document le nomme, c'est une vraie réponse même si aucun mot
        # ne se recoupe. Sans ce plancher, il répondait « je ne crois pas » à une
        # question dont il avait la réponse (mesuré le 28/10 : 0,26).
        if (entites_normalises and meilleur_position is not None
                and any(nom in self._lexique[meilleur_position] for nom in entites_normalises)):
            couverture = max(couverture, 0.7)

        extraits, par_fichier = [], {}
        servies = []
        for score, position in notes:
            # On garde les souvenirs qui valent au moins le quart du meilleur :
            # à 45 %, une seule ligne passait, et le modèle recevait un fragment
            # là où la mémoire en avait cinq (constaté le 27/10 sur une vraie
            # conversation : 40 questions sur 61 n'avaient qu'un extrait).
            # L'ordre tient compte de l'accès, donc la pertinence n'est plus décroissante :
            # on écarte l'extrait, on ne s'arrête pas.
            if brut.get(position, score) < coupe * meilleur_brut and extraits:
                continue
            document = self._documents[position]
            if par_fichier.get(document["chemin"], 0) >= par_fichier_max:
                continue
            par_fichier[document["chemin"]] = par_fichier.get(document["chemin"], 0) + 1
            extrait = dict(document)
            extrait["score"] = round(score, 2)
            extrait["genre_lisible"] = GENRES_LISIBLES.get(document["genre"], document["genre"])
            extraits.append(extrait)
            servies.append(position)
            if len(extraits) >= min(nombre, plafond):
                break

        # « Qui est X ? » demande le portrait, et le portrait vit dans la fiche.
        # Les souvenirs récents d'un moment précis passaient devant (constaté le
        # 27/10 : « Qui est Léa ? » ouvrait sur un garage) : la fiche
        # ouvre, les moments suivent, dans l'ordre des scores.
        if re.match(r"^\s*qui\s+(est|sont|c'?est|était|étaient)\b", question or "", re.IGNORECASE):
            fiches = [e for e in extraits if e["genre"] in ("primordiale", "etendue")]
            if fiches:
                extraits = [fiches[0]] + [e for e in extraits if e is not fiches[0]]

        # La couverture se mesurait sur le seul document le mieux classé. Un
        # extrait servi plus loin peut porter la réponse : « le nom de mon
        # médecin » servait le fait qui le nomme en quatrième position, et la
        # couverture restait à 0,52 — donc « je ne crois pas » alors qu'il savait.
        # On retient la meilleure couverture PARMI CE QUI EST SERVI.
        for position in servies:
            vocabulaire = set(self._lexique[position])
            presents_ici = set()
            for terme in termes:
                formes = variantes.get(terme) or []
                if terme in vocabulaire or any(forme in vocabulaire for forme in formes):
                    presents_ici.add(terme)
            valeur = sum(idf[t] for t in presents_ici) / denominateur
            if entites_normalises and any(nom in vocabulaire for nom in entites_normalises):
                valeur = max(valeur, 0.7)
            couverture = max(couverture, valeur)

        # « Je sais / je ne sais pas » se juge sur la pertinence, pas sur la fraîcheur :
        # sinon tout souvenir frais ferait croire qu'il sait.
        connu = couverture >= COUVERTURE_MIN and meilleur_brut >= SCORE_MIN
        return {"extraits": extraits, "connu": connu, "couverture": round(couverture, 2),
                "meilleur": round(meilleur, 2), "termes": termes}

    # -- état, fiches -------------------------------------------------
    def etat(self):
        self.rafraichir()
        par_genre = {}
        fichiers_par_genre = {}
        for document in self._documents:
            par_genre[document["genre"]] = par_genre.get(document["genre"], 0) + 1
            fichiers_par_genre.setdefault(document["genre"], set()).add(document["chemin"])
        return {
            "extraits": len(self._documents),
            "fichiers": len({d["chemin"] for d in self._documents}),
            "par_genre": par_genre,
            "fichiers_par_genre": {g: len(c) for g, c in fichiers_par_genre.items()},
        }

    def resumes_conversation(self, nombre=2, jour=None):
        """Les resumes de conversation close, du plus recent au plus ancien.

        jour (2026-10-27) restreint a une date : « resume-moi ce qu on s est
        dit hier » ne doit pas servir la conversation d aujourd hui.
        """
        self.rafraichir()
        par_fichier = {}
        for document in self._documents:
            if document["genre"] == "conversation_resumee":
                par_fichier.setdefault(document["chemin"], []).append(document)
        chemins = sorted(par_fichier, reverse=True)
        if jour:
            # Un jour nomme sans conversation close : on ne sert pas celle d un
            # autre jour en silence (trouve par la revue du 27/10), on rend rien
            # et le prompt dira qu il ne retrouve pas.
            chemins = [c for c in chemins if os.path.basename(c).startswith(jour)]
        extraits = []
        for chemin in chemins[:nombre]:
            blocs = sorted(par_fichier[chemin], key=lambda d: d["debut"])
            for bloc in blocs[:3]:
                extrait = dict(bloc)
                extrait["genre_lisible"] = GENRES_LISIBLES.get(bloc["genre"], bloc["genre"])
                extrait["score"] = 0.0
                extraits.append(extrait)
        return extraits

    def extraits_de(self, chemin, section=None, limite=3):
        """Rend des extraits d'un fichier precis (utile pour le portrait d'un mort)."""
        self.rafraichir()
        sorties = []
        for document in self._documents:
            if document["chemin"] != chemin:
                continue
            if section and section.lower() not in document["section"].lower():
                continue
            extrait = dict(document)
            extrait["genre_lisible"] = GENRES_LISIBLES.get(document["genre"], document["genre"])
            extrait["score"] = 0.0
            sorties.append(extrait)
            if len(sorties) >= limite:
                break
        return sorties

    def fiches(self):
        self.rafraichir()
        vues = {}
        for document in self._documents:
            if document["genre"] not in ("primordiale", "etendue", "souvenir"):
                continue
            fiche = vues.setdefault(document["chemin"], {
                "chemin": document["chemin"], "titre": document["titre"],
                "genre": GENRES_LISIBLES.get(document["genre"], document["genre"]),
            })
            fiche["sections"] = fiche.get("sections", 0) + 1
        return sorted(vues.values(), key=lambda f: f["chemin"])

    def lire(self, chemin):
        self.rafraichir()
        autorises = {d["chemin"] for d in self._documents}
        if chemin not in autorises:
            return None
        with open(os.path.join(RACINE, chemin), encoding="utf-8", errors="replace") as fichier:
            return fichier.read()


_INDEX = Index()


def index():
    return _INDEX
