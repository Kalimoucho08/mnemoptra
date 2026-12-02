"""Les contradictions — ce que la mémoire affirme deux fois, autrement.

Sans modèle : on lit dans chaque fait ce qu'il dit d'une personne connue (un
sujet, un attribut, une valeur), puis on compare les faits qui parlent du même
sujet et du même attribut. Rien n'est corrigé ici : le contrôle **signale**, et
c'est l'utilisateur qui tranche.

Trois raisons d'être, vues le 28/10 :

- deux faits peuvent se contredire sur un même sujet (« Gaspard avait 13 ans »
  contre « aucun âge n'est donné dans le corpus ») et être servis ensemble ;
- un fait peut ne rien dire de lui mais parler du **corpus** (« aucun âge n'est
  donné ») : c'est un commentaire de lecture, pas un souvenir, et il contredit
  ensuite tout ce qui est vrai ;
- la mémoire grandit sans jamais s'effacer : une contradiction non vue reste.

Ce que le contrôle ne fait pas : deviner. Une valeur n'est attribuée à quelqu'un
que si elle est **dans les mots qui suivent son nom** — sinon « il y a 10 ans »
passerait pour son âge (mesuré : 81 paires fausses au premier essai). L'âge est
rendu à part : deux âges peuvent être vrais à deux dates, donc on les montre
sans les appeler contradictions.
"""
import datetime
import difflib
import os
import re
import unicodedata

import faits as memoire_vivante
import notation

# Les attributs qui ne peuvent pas porter deux valeurs à la fois. Chaque motif
# est cherché **dans la fenêtre qui suit un nom connu** (voir fiche()).
ATTRIBUTS = (
    ("naissance", re.compile(r"\bn[ée]e?\s+le\s+(\d{1,2})(?:er)?\s+([a-zéèêàçûô]+)\s+(\d{4})"),
     "stable"),
    ("ville", re.compile(r"\b(?:habite|vit|r[ée]side|demeure|s'est install[ée]e?)\s+"
                         r"(?:à|a|au|aux|en|dans)\s+([A-ZÉÈÀÂÎÔÛ][\w'\u2019-]+)"), "stable"),
    # Pluriel seulement, et après le verbe avoir : « il a un enfant scolarisé » dit
    # qu'il en a au moins un, ce n'est pas le compte « 1 » (mesuré le 28/10).
    ("enfants", re.compile(r"\b(?:a|avait|aura|ont|avaient)\s+"
                           r"(\d{1,2}|deux|trois|quatre|cinq|six|sept|huit|neuf|dix)\s+enfants\b"),
     "stable"),
    # Un âge n'est celui de quelqu'un que s'il suit le verbe avoir (« a 54 ans »,
    # « Gaspard avait 13 ans au 28/10 »). Sans cette ancre, « des enfants de 10 ans »
    # ou « un enfant de 12 ans » devenaient l'âge du sujet (mesuré : 7 faux sur 8).
    ("age", re.compile(r"\b(?:a|avait|aura|ont|avaient|est âg[ée]e? de)\s+(\d{1,2})\s*ans\b"),
     "mouvant"),
)

# Une valeur peut appartenir à un proche et non à lui : « il a un frère qui vit
# à Paris » ne dit pas où il habite. Une relation citée est donc un sujet à part
# entière (mesuré le 28/10 : c'est ce qui faisait de Paris une contradiction).
RELATIONS = re.compile(
    r"\b(?:son|sa|ses|un|une|le|la|mon|ma)\s+"
    r"(fr[èe]re|s[œoe]ur|p[èe]re|m[èe]re|fils|fille|compagne|compagnon|ex|ami|amie|"
    r"voisin|voisine|coll[èe]gue|belle-s[œoe]ur|oncle|tante|neveu|ni[èe]ce)\b", re.IGNORECASE)

# Un pays n'est pas une ville : « habite en France » ne contredit pas une adresse.
PAYS = {"france", "belgique", "suisse", "espagne", "italie", "allemagne", "europe",
        "canada", "etats-unis", "luxembourg"}

# Ce qu'un fait dit du corpus ne dit rien de lui : c'est un commentaire de
# lecture qui, une fois entré, contredit ce que la mémoire dit vraiment.
MOTIFS_META = re.compile(
    r"\ble corpus\b|\bles fichiers? de m[ée]moire\b|\bla m[ée]moire ne\b|"
    r"\baucun[e]? (?:information|[ée]l[ée]ment|d[ée]tail|âge|date)\b|"
    r"n'est pas (?:donn[ée]e?|pr[ée]cis[ée]e?|mentionn[ée]e?)|pas d'information|"
    r"on ne sait pas|non (?:renseign|pr[ée]cis)", re.IGNORECASE)

# La fenêtre qui suit un nom : au-delà, la valeur n'est plus de lui.
FENETRE = 80


def _variante(gauche, droit):
    """Deux façons d'écrire le même lieu ne se contredisent pas : c'est une
    orthographe à unifier, pas un fait faux.

    La comparaison porte aussi sur le premier mot : « Bonny » et « Vire »
    ne se ressemblent pas entiers, mais c'est la même commune (vu le 28/10).
    """
    if difflib.SequenceMatcher(None, gauche, droit).ratio() >= 0.8:
        return True
    if gauche.split("-")[0] and droit.split("-")[0]:
        return difflib.SequenceMatcher(
            None, gauche.split("-")[0], droit.split("-")[0]).ratio() >= 0.6
    return False


MOIS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
        "juillet": 7, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11,
        "decembre": 12}


def _sans_accent(texte):
    texte = unicodedata.normalize("NFD", str(texte or ""))
    return "".join(c for c in texte if unicodedata.category(c) != "Mn").lower()


NOMBRES = {"un": "1", "une": "1", "deux": "2", "trois": "3", "quatre": "4", "cinq": "5",
           "six": "6", "sept": "7", "huit": "8", "neuf": "9", "dix": "10"}

_CACHE_NOMS = {"signature": None, "noms": ()}


def _noms():
    """Les noms propres connus de la mémoire, lus dans les notes.

    Ils viennent des notes (champ « personnes ») : c'est la mémoire elle-même qui
    dit comment on appelle quelqu'un, pas une liste écrite ici. Les mots de
    famille (« mère », « fils ») sont écartés : ils ne désignent personne.
    """
    # Le fichier des notes est celui de l'application (même variable d'environnement
    # que notation.py) : le banc à sable le redirige sans qu'on y pense.
    try:
        infos = os.stat(notation.FICHIER_NOTES)
    except OSError:
        return ()
    signature = (infos.st_mtime_ns, infos.st_size)
    if signature == _CACHE_NOMS["signature"]:
        return _CACHE_NOMS["noms"]
    import json
    try:
        with open(notation.FICHIER_NOTES, encoding="utf-8") as flux:
            documents = json.load(flux).get("documents") or {}
    except (OSError, ValueError):
        documents = {}
    noms = set()
    # La liste des personnes de la mémoire est déjà écrite dans notation.py : on
    # la reprend au lieu d'en fabriquer une seconde, qui divergerait.
    for nom in notation.PERSONNES:
        for mot in re.findall(r"[A-ZÉÈÀÂÎÔÛ][\w'\u2019-]+", str(nom)):
            if len(mot) >= 3:
                noms.add(mot)
    for note in documents.values():
        for nom in (note or {}).get("personnes") or []:
            for mot in re.findall(r"[A-ZÉÈÀÂÎÔÛ][\w'\u2019-]+", str(nom)):
                if len(mot) >= 3:
                    noms.add(mot)
    _CACHE_NOMS["signature"], _CACHE_NOMS["noms"] = signature, tuple(sorted(noms))
    return _CACHE_NOMS["noms"]


# Un fait est écrit sur lui : sans nom devant, « il » ou « je » le désignent.
PRONOM = re.compile(r"\b(?:il|elle|je|j')\b", re.IGNORECASE)


def _nom_avant(texte, position, noms):
    """À qui appartient la valeur : le nom ou la relation le plus proche DEVANT.
    Sinon lui."""
    meilleur, fin = None, -1
    for nom in noms:
        for trouve in re.finditer(r"\b" + re.escape(nom) + r"\b", texte):
            if trouve.start() >= position:
                break
            if position - trouve.start() > FENETRE or trouve.start() < fin:
                continue
            meilleur, fin = nom, trouve.start()
    for trouve in RELATIONS.finditer(texte):
        if trouve.start() >= position or position - trouve.start() > FENETRE:
            continue
        if trouve.start() > fin:
            meilleur, fin = trouve.group(0).lower(), trouve.start()
    if meilleur:
        return meilleur
    # « il » dans un fait de sa mémoire, c'est lui : le fait est écrit sur lui.
    if PRONOM.search(texte[:position]):
        return notation.PERSONNES[0]
    return None


def _naissance(texte):
    """La date de naissance déclarée dans un fait : (année, (mois, jour)) ou
    (année, None) si seul l'an est dit."""
    texte = _sans_accent(texte)
    trouve = re.search(r"\bne+e? le (\d{1,2})(?:er)? ([a-z]+) (\d{4})", texte)
    if trouve and MOIS.get(trouve.group(2)):
        return int(trouve.group(3)), (MOIS[trouve.group(2)], int(trouve.group(1)))
    trouve = re.search(r"\bne+e? en (\d{4})", texte)
    if trouve:
        return int(trouve.group(1)), None
    return None


def _jour(texte):
    """Une date écrite 2024-05-29 ou 28/10/2026, en date."""
    if not texte:
        return None
    texte = str(texte)
    for motif, ordre in ((r"(\d{4})-(\d{2})-(\d{2})", ("a", "m", "j")),
                         (r"(\d{2})/(\d{2})/(\d{4})", ("j", "m", "a"))):
        trouve = re.match(motif, texte)
        if not trouve:
            continue
        morceaux = dict(zip(ordre, (int(g) for g in trouve.groups())))
        try:
            return datetime.date(morceaux["a"], morceaux["m"], morceaux["j"])
        except ValueError:
            return None
    return None


def _age_a_la_naissance(naissance, quand):
    """L'âge attendu à cette date, et la marge : nulle si le jour est connu,
    d'un an si l'on ne connaît que l'année."""
    annee, jour = naissance
    if jour and quand:
        mois, quantieme = jour
        attendu = quand.year - annee - ((quand.month, quand.day) < (mois, quantieme))
        return attendu, 0
    return quand.year - annee, 1


def fiche(fait, noms=None):
    """Ce que ce fait affirme : (sujet, attribut, valeur), valeur attribuée au nom
    qui la précède le plus près — jamais à tous les noms de la phrase."""
    noms = noms if noms is not None else _noms()
    texte = str(fait.get("texte") or "")
    sortie = {"numero": fait.get("numero"), "date": fait.get("date"),
              "evenement": fait.get("evenement") or "",
              "texte": texte, "dit": texte[:110],
              "meta": bool(MOTIFS_META.search(texte)), "affirmations": []}
    for attribut, motif, genre in ATTRIBUTS:
        for trouve in motif.finditer(texte):
            sujet = _nom_avant(texte, trouve.start(), noms)
            if not sujet:
                continue
            valeur = " ".join(g.strip() for g in trouve.groups() if g is not None)
            if attribut == "ville" and _sans_accent(valeur) in PAYS:
                continue
            if attribut == "enfants":
                valeur = NOMBRES.get(_sans_accent(valeur), valeur)
            sortie["affirmations"].append({"sujet": sujet, "attribut": attribut,
                                           "genre": genre,
                                           "valeur": _sans_accent(valeur)})
    return sortie


def analyser(liste, noms=None):
    """Rend les attributs affirmés deux fois autrement, et les faits méta.

    Le regroupement se fait par (sujet, attribut) : c'est ce qui rend le contrôle
    linéaire malgré 2 700 faits, et ce qui évite d'annoncer quinze fois la même
    valeur qui contredit la même autre.
    """
    noms = noms if noms is not None else _noms()
    fiches = [fiche(fait, noms) for fait in liste]
    meta = [f for f in fiches if f["meta"]]
    groupes = {}
    for f in fiches:
        if f["meta"]:
            continue
        for affirmation in f["affirmations"]:
            cle = (affirmation["sujet"], affirmation["attribut"])
            groupes.setdefault(cle, {"genre": affirmation["genre"], "valeurs": {}})
            groupes[cle]["valeurs"].setdefault(affirmation["valeur"], []).append(
                {"numero": f["numero"], "date": f["date"]})
    # L'âge se juge aussi contre la date de naissance : deux faits peuvent être
    # d'accord entre eux et faux tous les deux. On prend la naissance la plus
    # précise connue pour le propriétaire de la mémoire.
    proprietaire = notation.PERSONNES[0]
    naissance = None
    for f in fiches:
        if f["meta"] or proprietaire not in [a["sujet"] for a in f["affirmations"]]:
            continue
        trouvee = _naissance(f["texte"])
        if not trouvee:
            continue
        if naissance is None or (trouvee[1] and not naissance[1]):
            naissance = trouvee

    ages_faux = []
    if naissance:
        for f in fiches:
            if f["meta"]:
                continue
            for a in f["affirmations"]:
                if a["attribut"] != "age" or a["sujet"] != proprietaire:
                    continue
                quand = _jour(f["evenement"]) or _jour(f["date"])
                if not quand:
                    continue
                try:
                    dit = int(a["valeur"])
                except (TypeError, ValueError):
                    continue
                attendu, marge = _age_a_la_naissance(naissance, quand)
                if abs(dit - attendu) > marge:
                    ages_faux.append({"numero": f["numero"], "dit": dit, "attendu": attendu,
                                      "quand": quand.isoformat(), "texte": f["dit"],
                                      "naissance": list(naissance)})

    textes = {f["numero"]: f["dit"] for f in fiches}
    ecarts = []
    for (sujet, attribut), groupe in groupes.items():
        if len(groupe["valeurs"]) < 2:
            continue
        valeurs = sorted(groupe["valeurs"].items())
        tous_les_memes = all(_variante(gauche[0], droit[0])
                             for i, gauche in enumerate(valeurs) for droit in valeurs[i + 1:])
        ecarts.append({"sujet": sujet, "attribut": attribut, "genre": groupe["genre"],
                       "type": "variante" if tous_les_memes else "contradiction",
                       "valeurs": [{"valeur": valeur, "faits": faits,
                                    "dit": textes.get(faits[0]["numero"], "")}
                                   for valeur, faits in valeurs]})
    ecarts.sort(key=lambda e: (e["type"] != "contradiction", e["genre"] != "stable",
                               e["sujet"], e["attribut"]))
    return {"ecarts": ecarts, "metas": meta, "ages_incoherents": ages_faux,
            "naissance": ([naissance[0], list(naissance[1]) if naissance[1] else None]
                          if naissance else None), "mesures": len(fiches),
            "sans_sujet": sum(1 for f in fiches if not f["affirmations"]),
            "avec_valeur": sum(1 for f in fiches if f["affirmations"])}


def _premiers(faits, combien=3):
    return ", ".join("n°%s" % f["numero"] for f in faits[:combien]) + \
        (" (+%d)" % (len(faits) - combien) if len(faits) > combien else "")


def rapport(resultat):
    """Le compte rendu lisible : ce qu'on a regardé, ce qui est signalé."""
    contradictions = [e for e in resultat["ecarts"] if e["type"] == "contradiction"]
    variantes = [e for e in resultat["ecarts"] if e["type"] == "variante"]
    ages = [e for e in contradictions if e["genre"] != "stable"]
    stables = [e for e in contradictions if e["genre"] == "stable"]
    lignes = ["%d fait(s) vivant(s) regardé(s) : %d portent une valeur attribuée à quelqu'un, "
              "%d n'en portent pas" % (resultat["mesures"], resultat["avec_valeur"],
                                       resultat["sans_sujet"]), ""]

    def bloc(titre, liste, combien):
        lignes.append("%s : %d" % (titre, len(liste)))
        for e in liste:
            lignes.append("  - %s, %s : %s" % (e["sujet"], e["attribut"], " / ".join(
                "« %s » (%s)" % (v["valeur"], _premiers(v["faits"], combien))
                for v in e["valeurs"])))
            for v in e["valeurs"]:
                if v.get("dit"):
                    lignes.append("      n°%s : %s" % (v["faits"][0]["numero"], v["dit"]))
        lignes.append("")

    bloc("Contradictions (deux valeurs qui ne coexistent pas)", stables, 3)
    bloc("Âges à vérifier (deux âges peuvent être vrais à deux dates)", ages, 2)
    bloc("Même valeur écrite autrement (orthographe à unifier)", variantes, 3)
    if resultat.get("ages_incoherents"):
        lignes.append("Âges qui ne collent pas avec la date de naissance : %d"
                      % len(resultat["ages_incoherents"]))
        for e in resultat["ages_incoherents"]:
            lignes.append("  - n°%s (%s) dit « %s ans » alors qu'il en avait %s : %s" % (
                e["numero"], e["quand"], e["dit"], e["attendu"], e["texte"]))
        lignes.append("")
    lignes.append("Faits qui parlent du corpus, pas de lui : %d" % len(resultat["metas"]))
    for meta in resultat["metas"]:
        lignes.append("  - n°%s (%s)" % (meta["numero"], meta["date"]))
    return "\n".join(lignes)


def main():
    import argparse
    analyseur = argparse.ArgumentParser(
        description="Signale les faits de la mémoire vivante qui se contredisent")
    analyseur.add_argument("--json", action="store_true", help="sortie machine")
    arguments = analyseur.parse_args()
    resultat = analyser(memoire_vivante.lire(avec_annules=False))
    if arguments.json:
        import json
        print(json.dumps(resultat, ensure_ascii=False, indent=1))
        return
    print(rapport(resultat))


if __name__ == "__main__":
    main()
