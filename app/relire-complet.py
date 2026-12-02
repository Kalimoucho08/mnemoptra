#!/usr/bin/env python3
"""Relire les échanges ENTIERS — ce que Perplexity a répondu compris.

Premier passage (app/relire.py) : ses questions seules. Ici, on ouvre le fichier
complet de chaque conversation, on le lit, et on en tire ce qui parle de lui :
un verdict définitif et, quand il y a lieu, des faits datés — avec la phrase
exacte qui les porte. Rien n'entre dans la mémoire : ces faits sont des
candidats, à valider.

    python3 app/relire-complet.py --essai
    python3 app/relire-complet.py --ouvriers 6
    python3 app/relire-complet.py --etat
    python3 app/relire-complet.py --candidats   # écrit faits-candidats.md

Reprise automatique : les conversations déjà lues sont sautées. Sortie hors Git
dans ~/.local/share/mnemoptra/relire/.
"""
import argparse
import json
import os
import re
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
SORTIE = os.path.join(DOSSIER, "complet.jsonl")
SORTIE_GROS = os.path.join(DOSSIER, "complet-gros.jsonl")
ETAT = os.path.join(DOSSIER, "etat-complet.json")
ETAT_GROS = os.path.join(DOSSIER, "etat-complet-gros.json")
JOURNAL = os.path.join(DOSSIER, "journal-complet.log")
BIB = os.path.expanduser("~/mnemoptra/bibliotheque/out")
BORNE = 60000        # au-delà, on garde le début et la fin (les échanges géants)
BRUT = False         # --brut : lire sans nettoyer (pour mesurer l'écart)

CONSIGNES = """Tu lis un échange complet entre l'utilisateur et Perplexity : ce qu'il a demandé, ce qu'on lui a répondu, ce qu'il a collé. Tu ne classes pas par mots-clés : tu lis, et tu dis ce que ça raconte de lui.

Tu rends UN SEUL objet JSON, sans texte avant ni après :
- sujet : ce dont ça parle, en une phrase ;
- parle_de_lui : "oui", "un peu" ou "non" ;
- apprend : ce qu'on apprend de lui, en une phrase, ou "" ;
- verdict : "garder" (ça parle de lui), "effleure" (ça le touche de loin) ou "rien" ;
- faits : une liste de 0 à 5 faits durables sur sa vie, chacun avec :
  - fait : une phrase courte à la troisième personne ;
  - quand : la date écrite dans l'échange (AAAA, AAAA-MM ou AAAA-MM-JJ), sinon "";
  - theme : un mot parmi identite, famille, enfants, deuil, couple, sante, travail, ecriture, emotions, amis, lieux, quotidien ;
  - personnes : les prénoms réellement écrits, au plus 4 ;
  - citation : la phrase exacte de l'utilisateur qui porte le fait, ou "".

Ne retiens comme fait que ce qui est durable : une relation, un événement daté, une décision, une valeur, une difficulté, un projet qui lui tient à cœur. Pas la logistique du jour, pas une réponse générique de Perplexity, pas une hypothèse. N'invente ni date, ni nom : ce qui n'est pas écrit ne s'écrit pas."""

CONSIGNES_MORCEAU = """Tu lis un MORCEAU d'un très long échange entre l'utilisateur et Perplexity. Tu ne conclus pas encore sur l'ensemble : tu dis ce que ce morceau raconte de lui.

Tu rends UN SEUL objet JSON, sans texte avant ni après :
- parle_de_lui : "oui", "un peu" ou "non" ;
- faits : une liste de 0 à 3 faits durables sur sa vie, chacun avec fait (une phrase courte à la troisième personne), quand (date écrite, sinon ""), theme (un mot : identite, famille, enfants, deuil, couple, sante, travail, ecriture, emotions, amis, lieux, quotidien), personnes (prénoms écrits, 4 au plus), citation (la phrase exacte de l'utilisateur, ou "").

Ne retiens que ce qui est durable et écrit. Rien d'inventé."""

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


def deja_faits(chemin=SORTIE):
    faits = set()
    if not os.path.isfile(chemin):
        return faits
    with open(chemin, encoding="utf-8") as fichier:
        for ligne in fichier:
            try:
                faits.add(json.loads(ligne)["slug"])
            except (ValueError, KeyError):
                continue
    return faits


def nettoyer(texte):
    """Enlever le décor avant de lire : sources, liens, images, métadonnées.

    Mesuré le 27/10 sur 300 fichiers : sources, liens, images, citations de
    sources et métadonnées pèsent 28 % du texte. Les envoyer, c'est payer des
    tokens pour des URL et diluer la lecture. On garde les questions et les
    réponses.
    """
    texte = re.sub(r"(?m)^- (créée le|auteur|tours) :.*$", "", texte)
    texte = re.sub(r"(?ms)^### Sources\s*$.*?(?=^## |\Z)", "", texte)
    texte = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", texte)
    texte = re.sub(r"\[([^\]]*)\]\((?:https?://|mailto:)[^)]*\)", r"\1", texte)
    texte = re.sub(r"https?://\S+", "", texte)
    texte = re.sub(r"\[\d{1,3}\]", "", texte)
    # Les blocs de code : 39 % du texte restant, et rien sur sa vie. Ses
    # questions disent déjà ce qu'il construisait.
    texte = re.sub(r"(?s)```.*?```", "[code retiré]", texte)
    texte = re.sub(r"[ \t]+$", "", texte, flags=re.MULTILINE)
    texte = re.sub(r"\n{3,}", "\n\n", texte)
    return texte.strip()


def _date_du_fichier(slug):
    """La date de la conversation, lue dans l'en-tête brut (le nettoyage la retire)."""
    try:
        with open(os.path.join(BIB, slug + ".md"), encoding="utf-8", errors="replace") as fichier:
            tete = fichier.read(1200)
    except OSError:
        return ""
    m = re.search(r"(?m)^- créée le : (\d{4}-\d{2}-\d{2})", tete)
    if m:
        return m.group(1)
    m = re.search(r"(?m)^- créée le : (\d{4})", tete)
    return m.group(1) if m else ""


def _texte(slug, brut=False):
    chemin = os.path.join(BIB, slug + ".md")
    try:
        with open(chemin, encoding="utf-8", errors="replace") as fichier:
            texte = fichier.read()
    except OSError:
        return None, False
    brut_longueur = len(texte)
    if not brut:
        texte = nettoyer(texte)
    if len(texte) > BORNE:
        # Un échange géant : le début porte le sujet, la fin porte souvent ce
        # qu'il a fini par dire de lui. On dit qu'on a coupé.
        texte = (texte[:45000] + chr(10) + "[… coupé : échange très long …]" + chr(10)
                 + texte[-15000:])
        return texte, True
    return texte, False


def _appel(texte, consignes=CONSIGNES):
    corps = {"model": redaction.MODELE,
             "messages": [{"role": "system", "content": consignes},
                          {"role": "user", "content": texte}],
             "temperature": 0.1, "max_tokens": 900}
    donnees = json.dumps(corps, ensure_ascii=False).encode()
    for cle in redaction._cles():
        requete = urllib.request.Request(
            redaction.URL_API, data=donnees,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + cle})
        try:
            with urllib.request.urlopen(requete, timeout=180) as reponse:
                return json.load(reponse)
        except urllib.error.HTTPError as erreur:
            if erreur.code in (401, 403, 429):
                continue
            return None
        except (urllib.error.URLError, TimeoutError, OSError):
            return None
    return None


def lire_une(slug, meta):
    texte, tronque = _texte(slug, brut=BRUT)
    if texte is None:
        return {"slug": slug, "verdict": "erreur", "raison": "fichier absent", **meta}
    reponse = _appel(texte)
    if not reponse:
        return {"slug": slug, "verdict": "erreur", "raison": "appel impossible", **meta}
    contenu = reponse["choices"][0]["message"]["content"].replace(chr(96), "").strip()
    a, b = contenu.find("{"), contenu.rfind("}")
    try:
        jugement = json.loads(contenu[a:b + 1]) if a >= 0 and b > a else {}
    except ValueError:
        jugement = {}
    jugement["slug"] = slug
    jugement.setdefault("verdict", "erreur")
    jugement["tronque"] = tronque
    jugement["octets_lus"] = len(texte)
    jugement.update(meta)
    return jugement


def _morceaux(texte, taille=24000):
    """Couper un échange géant aux titres de tour, sans dépasser la taille."""
    morceaux, courant = [], ""
    for bloc in re.split(r"(?m)^(?=## Tour )", texte):
        if courant and len(courant) + len(bloc) > taille:
            morceaux.append(courant)
            courant = bloc
        else:
            courant += bloc
    if courant.strip():
        morceaux.append(courant)
    return morceaux or [texte]


def lire_gros(slug, meta):
    """Un échange trop long : on le lit par morceaux, en entier, puis on rassemble."""
    texte, _ = _texte(slug)
    if texte is None:
        return {"slug": slug, "verdict": "erreur", "raison": "fichier absent", **meta}
    morceaux = _morceaux(texte)
    verdicts, faits, sujets = [], [], []
    for numero, morceau in enumerate(morceaux, 1):
        reponse = _appel("Morceau %d/%d." % (numero, len(morceaux)) + chr(10) + chr(10) + morceau,
                         CONSIGNES_MORCEAU)
        if not reponse:
            continue
        contenu = reponse["choices"][0]["message"]["content"].replace(chr(96), "").strip()
        a, b = contenu.find("{"), contenu.rfind("}")
        try:
            jugement = json.loads(contenu[a:b + 1]) if a >= 0 and b > a else {}
        except ValueError:
            continue
        verdicts.append(jugement.get("parle_de_lui") or "non")
        faits.extend(jugement.get("faits") or [])
    vus, gardes = set(), []
    for fait in faits:
        if not isinstance(fait, dict):
            continue
        texte_fait = " ".join(str(fait.get("fait") or "").split())
        if len(texte_fait) < 12:
            continue
        cle = texte_fait.lower()[:60]
        if cle in vus:
            continue
        vus.add(cle)
        gardes.append(fait)
    if "oui" in verdicts:
        verdict = "garder"
    elif "un peu" in verdicts:
        verdict = "effleure"
    elif verdicts:
        verdict = "rien"
    else:
        verdict = "erreur"
    return {"slug": slug, "verdict": verdict, "parle_de_lui": ("oui" if verdict == "garder" else "un peu"),
            "sujet": "", "apprend": "", "faits": gardes[:8], "tronque": False,
            "morceaux": len(morceaux), "octets_lus": len(texte), **meta}


def boucle(slugs, metadonnees, ouvriers, etat, gros=False):
    attente = list(slugs)
    index = {"prochain": 0}
    fini = {"n": 0}
    debut = time.time()
    verrou = threading.Lock()

    def travailleur():
        while True:
            with verrou:
                if index["prochain"] >= len(attente):
                    return
                slug = attente[index["prochain"]]
                index["prochain"] += 1
            jugement = (lire_gros(slug, metadonnees.get(slug, {})) if gros
                        else lire_une(slug, metadonnees.get(slug, {})))
            with VERROU:
                with open(SORTIE_GROS if gros else SORTIE, "a", encoding="utf-8") as fichier:
                    fichier.write(json.dumps(jugement, ensure_ascii=False) + chr(10))
            with verrou:
                fini["n"] += 1
                etat["faits"] = etat.get("faits", 0) + 1
                if jugement.get("verdict") == "erreur":
                    etat["erreurs"] = etat.get("erreurs", 0) + 1
                if etat.get("faits", 0) % 20 == 0 or etat.get("faits", 0) == len(attente):
                    ecoule = max(0.001, time.time() - debut)
                    etat["mis_a_jour"] = datetime.now().isoformat(timespec="seconds")
                    etat["par_minute"] = round(fini["n"] / ecoule * 60, 1)
                    _ecrire_atomique(ETAT, json.dumps(etat, ensure_ascii=False, indent=2) + chr(10))
                    _journal("%d/%d lus (%d erreurs, %.1f/min)"
                             % (etat["faits"], etat.get("total", 0), etat.get("erreurs", 0),
                                etat["par_minute"]))

    fils = [threading.Thread(target=travailleur, daemon=True) for _ in range(ouvriers)]
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join()


def _meta(chemin_verdicts):
    metadonnees = {}
    if not os.path.isfile(chemin_verdicts):
        return metadonnees
    with open(chemin_verdicts, encoding="utf-8") as fichier:
        for ligne in fichier:
            try:
                v = json.loads(ligne)
            except ValueError:
                continue
            metadonnees[v["slug"]] = {"titre": v.get("titre"), "date": v.get("date"),
                                      "verdict_questions": v.get("verdict"),
                                      "categorie_du_tri": v.get("categorie_du_tri")}
    return metadonnees


def candidats(sortie):
    """Les faits proposés, groupés par thème, avec leur origine — à valider."""
    if not os.path.isfile(SORTIE) and not os.path.isfile(SORTIE_GROS):
        return "aucun échange lu"
    # La lecture par morceaux (complet-gros.jsonl) fait foi sur la lecture
    # tronquée du même échange : c'est elle qui a tout lu.
    par_slug = {}
    for chemin in (SORTIE, SORTIE_GROS):
        if not os.path.isfile(chemin):
            continue
        with open(chemin, encoding="utf-8") as fichier:
            for ligne in fichier:
                try:
                    jugement = json.loads(ligne)
                except ValueError:
                    continue
                par_slug[jugement.get("slug")] = jugement
    faits = []
    vus = set()
    for jugement in par_slug.values():
            for fait in jugement.get("faits") or []:
                if not isinstance(fait, dict):
                    continue
                texte = " ".join(str(fait.get("fait") or "").split())
                if len(texte) < 12:
                    continue
                cle = texte.lower()[:60]
                if cle in vus:
                    continue
                vus.add(cle)
                faits.append({"fait": texte, "quand": str(fait.get("quand") or ""),
                              "theme": str(fait.get("theme") or ""),
                              "personnes": fait.get("personnes") or [],
                              "citation": str(fait.get("citation") or ""),
                              "source": jugement.get("slug"),
                              "date_source": jugement.get("date") or ""})
    par_theme = {}
    for fait in faits:
        par_theme.setdefault(fait["theme"] or "sans theme", []).append(fait)
    lignes = ["# Ce qu'on apprend de toi — faits candidats", "",
              "**%d faits proposés** par la lecture des échanges entiers. "
              "Rien n'est entré dans ta mémoire : tu valides." % len(faits), ""]
    for theme in sorted(par_theme, key=lambda t: (t == "sans theme", t)):
        lignes.append("## " + theme)
        lignes.append("")
        for fait in sorted(par_theme[theme], key=lambda f: f["quand"]):
            quand = (" (" + fait["quand"] + ")") if fait["quand"] else ""
            lignes.append("- %s%s" % (fait["fait"], quand))
            if fait["personnes"]:
                lignes.append("  *personnes* : " + ", ".join(fait["personnes"]))
            if fait["citation"]:
                lignes.append("  > « " + fait["citation"][:220] + " »")
        lignes.append("")
    with open(sortie, "w", encoding="utf-8") as fichier:
        fichier.write(chr(10).join(lignes) + chr(10))
    return "%s : %d faits candidats." % (sortie, len(faits))


def _normaliser(texte):
    import unicodedata
    texte = unicodedata.normalize("NFD", str(texte).lower())
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", texte).strip()


def _jugements():
    par_slug = {}
    for chemin in (SORTIE, SORTIE_GROS):
        if not os.path.isfile(chemin):
            continue
        with open(chemin, encoding="utf-8") as fichier:
            for ligne in fichier:
                try:
                    jugement = json.loads(ligne)
                except ValueError:
                    continue
                par_slug[jugement.get("slug")] = jugement
    return par_slug


THEMES_DELICATS = ("deuil", "couple", "sante")

# Le thème ne suffit pas : un projet sexuel ou un conflit juridique n'entre
# dans aucune des trois cases, et ce sont justement des choses qu'on n'aborde
# pas de soi-même. On regarde aussi les mots.
MOTS_SENSIBLES = ("onlyfans", "mym", "sexe", "sexuel", "nudite", "erotique", "porn",
                  "avocat", "tribunal", "juge", "garde des enfants", "pension alimentaire",
                  "dette", "decouvert", "suicide", "hopital", "hospitalise", "cancer",
                  "medicament", "psychologue", "psychiatre", "antidepresseur",
                  "separation", "divorce", "deuil", "mort", "deces", "enterrement",
                  "cremation", "harcelement", "viol", "avortement", "maladie")

# Un fait qui hésite n'est pas un fait : « vraisemblablement », « possiblement »,
# « semble » sont des hypothèses du modèle, pas ce que l'utilisateur a dit. La liste vit
# dans faits.py — elle y était recopiée, et les deux copies avaient divergé.

def entrer(dossier_liste, essai=False):
    """Faire entrer les faits dans la mémoire vivante — sans demander la permission.

    Trois garde-fous, et pas un quatrième :
    - la **citation** doit exister vraiment dans la conversation (sinon le fait
      est refusé : c'est ce qui empêche le modèle d'inventer) ;
    - le **doublon** est écarté (contre la mémoire existante et dans le lot) ;
    - la ligne est datée, sourcée, et **barrée plutôt qu'effacée** si elle est
      fausse. C'est la règle de la maison.
    Ce qui reste à voir par l'utilisateur : seulement les faits délicats, pas le reste.
    """
    import difflib
    import faits as memoire_vivante

    par_slug = _jugements()
    deja = [_normaliser(fait["texte"]) for fait in memoire_vivante.lire(avec_annules=True)]
    aujourdhui = datetime.now().strftime("%d/%m/%Y")
    acceptes, sans_citation, doublons, douteux = [], [], [], []
    vus = list(deja)
    for slug, jugement in sorted(par_slug.items()):
        texte_source, _ = _texte(slug)
        source = _normaliser(texte_source or "")
        for fait in jugement.get("faits") or []:
            if not isinstance(fait, dict):
                continue
            corps = " ".join(str(fait.get("fait") or "").split())
            if len(corps) < 15:
                continue
            citation = " ".join(str(fait.get("citation") or "").split())
            if not citation or _normaliser(citation[:120]) not in source:
                sans_citation.append(corps)
                continue
            if memoire_vivante.hesite(corps):
                douteux.append(corps)
                continue
            normalise = _normaliser(corps)
            if any(difflib.SequenceMatcher(None, normalise, autre).ratio() > 0.82
                   for autre in vus):
                doublons.append(corps)
                continue
            vus.append(normalise)
            acceptes.append({"fait": corps, "quand": str(fait.get("quand") or ""),
                             "theme": str(fait.get("theme") or ""),
                             "personnes": fait.get("personnes") or [],
                             "citation": citation,
                             "slug": slug,
                             "date_source": (jugement.get("date")
                                             or _date_du_fichier(slug))})

    if not essai:
        os.makedirs(os.path.dirname(memoire_vivante.FICHIER), exist_ok=True)
        nouveau = not os.path.isfile(memoire_vivante.FICHIER)
        with open(memoire_vivante.FICHIER, "a", encoding="utf-8") as fichier:
            if nouveau:
                fichier.write(memoire_vivante.DEBUT + chr(10))
            for fait in acceptes:
                morceaux = ["- **%s** · %s" % (aujourdhui, fait["fait"])]
                origine = []
                if fait["quand"]:
                    origine.append("événement " + fait["quand"])
                origine.append("archive Perplexity du " + (fait["date_source"] or "sans date"))
                morceaux.append(" · *" + " · ".join(origine) + "*")
                fichier.write("".join(morceaux) + chr(10))

    # La petite liste à regarder : seulement le délicat. La page /memoire la
    # lit dans ce JSON (avec le numéro de ligne pour barrer d'un clic).
    delicats = [fait for fait in acceptes
                if fait["theme"] in THEMES_DELICATS
                or any(mot in _normaliser(fait["fait"] + " " + fait["citation"])
                       for mot in MOTS_SENSIBLES)]
    chemin = os.path.join(dossier_liste, "a-verifier.md")
    lignes = ["# Ce qui entre dans ta mémoire, et ce qu'il faut regarder", "",
              "**%d faits retenus**, dont **%d délicats**. Rien n'a été effacé : une ligne "
              "fausse se barre, elle ne disparaît pas." % (len(acceptes), len(delicats)),
              "",
              "Tu n'as pas à tout lire. Ce qui suit est ce qui peut peser, ou ce qui "
              "mérite un coup d'œil. Le reste est déjà dans ta mémoire, et tu le "
              "corrigeras le jour où il te contredira.", "",
              "## Les faits délicats (%d)" % len(delicats), ""]
    for fait in sorted(delicats, key=lambda f: f["theme"]):
        lignes.append("- **%s** — %s" % (fait["theme"], fait["fait"]))
        if fait["quand"]:
            lignes.append("  *quand* : " + fait["quand"])
        lignes.append("  > « " + fait["citation"][:200] + " »")
    lignes.extend(["", "## Ce qui a été écarté", "",
                   "- **%d** faits sans citation vérifiable (le modèle a pu broder : refusés)."
                   % len(sans_citation),
                   "- **%d** faits qui hésitent (vraisemblablement, peut-être) : "
                   "une hypothèse n'est pas un fait." % len(douteux),
                   "- **%d** doublons d'un fait déjà présent." % len(doublons), ""])
    with open(chemin, "w", encoding="utf-8") as fichier:
        fichier.write(chr(10).join(lignes) + chr(10))

    # Les faits délicats, avec leur numéro de ligne dans la mémoire vivante.
    numeros = {}
    for fait in memoire_vivante.lire(avec_annules=True):
        numeros[_normaliser(fait["texte"])] = fait["numero"]
    for fait in delicats:
        fait["numero"] = numeros.get(_normaliser(fait["fait"]))
    with open(os.path.join(dossier_liste, "a-verifier.json"), "w", encoding="utf-8") as fichier:
        json.dump(delicats, fichier, ensure_ascii=False, indent=2)
    with open(os.path.join(dossier_liste, "dernier-passage.json"), "w", encoding="utf-8") as fichier:
        json.dump({"quand": datetime.now().isoformat(timespec="seconds"),
                   "retenus": len(acceptes), "delicats": len(delicats),
                   "sans_citation": len(sans_citation), "douteux": len(douteux),
                   "doublons": len(doublons)}, fichier, ensure_ascii=False, indent=2)

    return {"retenus": len(acceptes), "delicats": len(delicats),
            "sans_citation": len(sans_citation), "douteux": len(douteux),
            "doublons": len(doublons), "liste": chemin}

def main():
    analyseur = argparse.ArgumentParser(description="Relire les échanges entiers.")
    analyseur.add_argument("--ouvriers", type=int, default=6)
    analyseur.add_argument("--limite", type=int, default=0)
    analyseur.add_argument("--essai", action="store_true")
    analyseur.add_argument("--etat", action="store_true")
    analyseur.add_argument("--candidats", action="store_true")
    analyseur.add_argument("--brut", action="store_true",
                           help="ne pas nettoyer (sources, liens) — pour comparer")
    analyseur.add_argument("--gros", action="store_true",
                           help="lire par morceaux les échanges trop longs")
    analyseur.add_argument("--entrer", action="store_true",
                           help="faire entrer les faits dans la mémoire vivante")
    options = analyseur.parse_args()
    global BRUT
    BRUT = options.brut
    os.makedirs(DOSSIER, exist_ok=True)

    if options.candidats:
        print(candidats(os.path.join(DOSSIER, "faits-candidats.md")))
        return 0
    if options.entrer:
        resultat = entrer(DOSSIER, essai=options.essai)
        print("%(retenus)d faits retenus, %(delicats)d délicats, "
              "%(sans_citation)d refusés faute de citation, %(douteux)d hypothèses, "
              "%(doublons)d doublons." % resultat)
        print("À regarder : " + resultat["liste"])
        return 0
    if options.etat:
        if os.path.isfile(ETAT):
            print(open(ETAT, encoding="utf-8").read())
        else:
            print("aucun état")
        return 0

    metadonnees = _meta(VERDICTS)
    chemin_etat = ETAT_GROS if options.gros else ETAT
    faits = deja_faits(SORTIE_GROS if options.gros else SORTIE)
    if options.gros:
        # Les échanges trop longs pour une seule lecture : on les repère par la
        # taille de leur texte NETTOYÉ (le brut ne dit pas ce qu'on enverra).
        a_lire = []
        for slug in sorted(metadonnees):
            if slug in faits:
                continue
            texte, _ = _texte(slug)
            if texte and len(texte) > BORNE:
                a_lire.append(slug)
        slugs = a_lire
        restant = a_lire[:options.limite] if options.limite else a_lire
        if options.essai:
            print("%d échanges géants à lire en morceaux (%d déjà lus)."
                  % (len(restant), len(faits)))
            return 0
    else:
        slugs = sorted(metadonnees)
        restant = [slug for slug in slugs if slug not in faits]
        if options.limite:
            restant = restant[:options.limite]
        if options.essai:
            print("%d conversations, %d déjà lues, %d à lire."
                  % (len(slugs), len(faits), len(restant)))
            return 0

    etat = {"total": len(slugs), "faits": len(faits), "erreurs": 0,
            "demarre": datetime.now().isoformat(timespec="seconds"),
            "restant": len(restant), "gros": bool(options.gros)}
    _ecrire_atomique(chemin_etat, json.dumps(etat, ensure_ascii=False, indent=2) + chr(10))
    _journal("démarrage : %d à lire, %d ouvriers%s"
             % (len(restant), options.ouvriers, " (par morceaux)" if options.gros else ""))
    boucle(restant, metadonnees, options.ouvriers, etat, gros=options.gros)
    etat["termine"] = datetime.now().isoformat(timespec="seconds")
    _ecrire_atomique(chemin_etat, json.dumps(etat, ensure_ascii=False, indent=2) + chr(10))
    _journal("terminé : %d lus" % etat["faits"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
