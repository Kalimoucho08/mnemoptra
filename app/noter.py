#!/usr/bin/env python3
"""Note la mémoire — un balayage, huit champs, une grille fermée.

    python3 app/noter.py --essai        # ce qui serait noté, sans appel
    python3 app/noter.py                # note ce qui manque (souvenirs, fiches)
    python3 app/noter.py --forcer       # renote même si la note est fraîche

Le modèle ne fait que proposer : chaque note est validée contre la grille de
notation.py avant d'être écrite, et la fiabilité est décidée par le code (un
document dont l'en-tête porte relu_le est « relu », les autres « non relu »).
Les conversations triées ne passent pas ici : elles reçoivent des marques
calculées.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
import notation  # noqa: E402
import recherche  # noqa: E402
import redaction  # noqa: E402

CONSIGNES = """Tu notes la mémoire d'un homme, pour qu'elle soit servie au bon moment et avec les bons mots.

Tu reçois un document (une fiche de synthèse) et ses sections, ou un souvenir (un moment vécu). Pour chacun, tu rends les champs suivants, dans une grille fermée :

- valence : "positive", "negative" ou "ambivalente" — la couleur du souvenir pour lui.
- intensite : 1 à 5.
  1 = un détail de la vie, ni chaud ni froid ;
  2 = ça compte un peu (une journée racontée, un petit agacement) ;
  3 = ça compte (un moment partagé, une décision, une contrariété réelle) ;
  4 = ça pèse (une inquiétude pour un enfant, une dispute, une peur) ;
  5 = ça engage (un deuil, une séparation, une blessure de fond).
- delicatesse : 1 à 3.
  1 = on peut en parler librement ;
  2 = à aborder avec ménagement, et seulement si le sujet vient ;
  3 = ne pas évoquer sans qu'il ouvre lui-même la porte (deuil, blessure, honte).
- personnes : les prénoms ou rôles réellement écrits dans le texte (au plus 6), sinon [].
- theme : un seul mot de cette liste, exactement : identite, famille, enfants, deuil, couple, sante, travail, ecriture, emotions, amis, lieux, quotidien.
- quand : la date de l'événement SI elle est écrite dans le texte ("2025", "2025-04" ou "2025-04-12"), sinon "".
- statut : "episode" (un moment vécu et daté), "fait" (un fait stable sur lui), "schema" (un trait de caractère, une manière d'être).

Règles :
- N'invente rien. Ce qui n'est pas écrit vaut "" ; ne devine jamais une date, une personne, une émotion.
- Un fait douloureux est délicat même s'il est ancien : la délicatesse ne baisse pas avec le temps.
- Un document entier est noté par son ensemble ; une section par ce qu'elle dit.
- Rends UNIQUEMENT un JSON valide, sans texte avant ni après, sans commentaire.
"""

FORMAT_SECTIONS = """Rends ce JSON :
{"document": {"valence": "...", "intensite": 0, "delicatesse": 0, "personnes": [], "theme": "...", "quand": "", "statut": "..."},
 "sections": [{"section": "<titre exact de la section>", "valence": "...", "intensite": 0, "delicatesse": 0, "personnes": [], "theme": "...", "quand": "", "statut": "..."}]}
Une entrée par section, avec son titre exact."""

FORMAT_SOUVENIR = """Rends ce JSON :
{"document": {"valence": "...", "intensite": 0, "delicatesse": 0, "personnes": [], "theme": "...", "quand": "", "statut": "..."}}"""

CHAMPS = ("valence", "intensite", "delicatesse", "personnes", "theme", "quand", "statut")


def _appel(messages, max_tokens=1800):
    """Un appel au modèle. Rend le texte, ou None."""
    corps = {"model": redaction.MODELE, "messages": messages,
             "temperature": 0.1, "max_tokens": max_tokens}
    donnees = json.dumps(corps, ensure_ascii=False).encode("utf-8")
    derniere = ""
    for cle in redaction._cles():
        requete = urllib.request.Request(
            redaction.URL_API, data=donnees,
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + cle})
        try:
            with urllib.request.urlopen(requete, timeout=120) as reponse:
                return json.load(reponse)["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as erreur:
            derniere = "HTTP %s" % erreur.code
            if erreur.code in (401, 403):
                continue
            break
        except (urllib.error.URLError, TimeoutError, OSError) as erreur:
            derniere = type(erreur).__name__
            break
    sys.stderr.write("NOTE appel impossible : %s\n" % derniere)
    return None


def _json(texte):
    if not texte:
        return None
    texte = texte.replace(chr(96), "").strip()
    debut, fin = texte.find("{"), texte.rfind("}")
    if debut < 0 or fin <= debut:
        return None
    try:
        return json.loads(texte[debut:fin + 1])
    except ValueError:
        return None


def _sections(texte):
    """Les sections du document, avec leur titre normalisé (celui de l'index)."""
    sorties = []
    for section in recherche._sections(recherche.sans_entete(texte)):
        titre = section["titre"].strip()
        corps = "\n".join(ligne for _, ligne in section["lignes"]).strip()
        if titre and len(corps) >= 40:
            sorties.append((titre, corps))
    return sorties


def _fiabilite(rel, texte):
    """Qui a relu ce document ? Le code le décide, pas le modèle.

    La mémoire primordiale (memoire/) a été relue et figée en v1 avec l'accord
    de l'utilisateur : elle est « relue ». Une fiche corrigée dans la page porte
    relu_le. Tout le reste — souvenirs écrits par la machine, fiches étendues,
    conversations triées — est « non relu ».
    """
    entete = notation.entete_du(texte)
    if entete.get("relu_le"):
        return "relu"
    if rel.startswith("memoire/"):
        return "relu"
    return "non relu"


def recalculer_fiabilite():
    """Remet la fiabilité de chaque note en accord avec son document, sans
    toucher au reste : c'est une marque de méthode, pas la note elle-même."""
    documents = {document["chemin"]: document["texte"] for document in notation.documents()}
    documents_notes = notation.toutes()
    changees = 0
    for cle_note, note in list(documents_notes.items()):
        rel = cle_note.split("#", 1)[0]
        texte = documents.get(rel)
        if texte is None:
            continue
        voulue = _fiabilite(rel, texte)
        if note.get("fiabilite") != voulue:
            note = dict(note)
            note["fiabilite"] = voulue
            documents_notes[cle_note] = note
            changees += 1
    if changees:
        notation._enregistrer(documents_notes)
    return changees


# Des noms qui ne sont pas des personnes de sa vie : le modèle les voit dans
# le texte, mais noter « Mnemoptra » comme une personne fausse la grille.
PAS_DES_PERSONNES = {"miroir", "mnemoptra", "perplexity", "chatgpt", "deepseek", "openai"}


def _champs(propose):
    if not isinstance(propose, dict):
        return None
    champs = {nom: propose.get(nom) for nom in CHAMPS if nom in propose}
    personnes = champs.get("personnes")
    if isinstance(personnes, list):
        champs["personnes"] = [p for p in personnes
                               if isinstance(p, str) and p.strip().lower() not in PAS_DES_PERSONNES]
    return champs


def noter_document(document, forcer=False):
    """Note un document (et ses sections). Rend (écrites, refusées)."""
    rel, texte = document["chemin"], document["texte"]
    if not forcer and not notation.perimee(rel, texte):
        return 0, []
    entete = notation.entete_du(texte)
    titre = entete.get("titre") or os.path.basename(rel)[:-3]
    sections = _sections(texte)
    if sections:
        morceaux = ["Document : %s (%s)" % (titre, rel), ""]
        for nom, corps in sections:
            morceaux.append("## " + nom)
            morceaux.append(corps[:2500])
            morceaux.append("")
        format_demande = FORMAT_SECTIONS
    else:
        morceaux = ["Souvenir : %s (%s)" % (titre, rel), "", texte[:6000]]
        format_demande = FORMAT_SOUVENIR
    message = "\n".join(morceaux) + "\n\n" + format_demande
    propose = _json(_appel([{"role": "system", "content": CONSIGNES},
                            {"role": "user", "content": message}]))
    if not propose:
        return 0, [rel + " : réponse illisible"]
    ecrites, refusees = 0, []
    document_propose = _champs(propose.get("document"))
    if document_propose:
        champs = dict(document_propose)
        champs["fiabilite"] = _fiabilite(rel, texte)
        note, defauts = notation.noter(rel, champs, par="modele", texte=texte)
        if note:
            ecrites += 1
        else:
            refusees.append("%s : %s" % (rel, " ; ".join(defauts)))
    else:
        refusees.append(rel + " : note du document absente")
    titres = {nom for nom, _ in sections}
    for section in propose.get("sections") or []:
        if not isinstance(section, dict):
            continue
        nom = " ".join(str(section.get("section") or "").split())
        if nom not in titres:
            refusees.append("%s : section inconnue %r" % (rel, nom))
            continue
        # Sa correction fait foi : le passage du modele ne la reecrit pas,
        # et une section dont le texte n a pas bouge n a pas besoin d etre
        # renotee (trouve par la revue du 27/10).
        ancienne = notation.note(rel, nom)
        if ancienne and str(ancienne.get("par") or "") == "moi" and not forcer:
            refusees.append("%s : note de « %s » gardee (corrigee a la main)" % (rel, nom))
            continue
        if not forcer and not notation.perimee(rel, texte, nom):
            continue
        champs = _champs(section)
        if not champs:
            continue
        champs["fiabilite"] = _fiabilite(rel, texte)
        note, defauts = notation.noter(rel, champs, section=nom, par="modele", texte=texte)
        if note:
            ecrites += 1
        else:
            refusees.append("%s#%s : %s" % (rel, nom, " ; ".join(defauts)))
    return ecrites, refusees


def main():
    analyseur = argparse.ArgumentParser(description="Noter la mémoire de Mnemoptra.")
    analyseur.add_argument("--essai", action="store_true",
                           help="montrer ce qui serait noté, sans appeler le modèle")
    analyseur.add_argument("--forcer", action="store_true",
                           help="renoter même si la note est fraîche")
    analyseur.add_argument("--seulement", default="",
                           help="ne noter que les chemins qui contiennent ce texte")
    analyseur.add_argument("--fiabilite", action="store_true",
                           help="seulement remettre la fiabilité en accord avec les documents")
    options = analyseur.parse_args()

    if options.fiabilite:
        changees = recalculer_fiabilite()
        print("%d note(s) de fiabilité corrigée(s)." % changees)
        return 0

    if options.essai:
        a_faire = notation.a_noter() if not options.forcer else [
            {"chemin": d["chemin"], "motif": "forcé"}
            for d in notation.documents()
            if notation.est_notable(d["chemin"], d["texte"])]
        for manque in a_faire:
            print("à noter : %s (%s)" % (manque["chemin"], manque["motif"]))
        print("%d document(s) à noter, %d note(s) déjà écrites."
              % (len(a_faire), len(notation.toutes())))
        return 0

    total, refusees = 0, []
    for document in notation.documents():
        if not notation.est_notable(document["chemin"], document["texte"]):
            continue
        if options.seulement and options.seulement not in document["chemin"]:
            continue
        ecrites, rates = noter_document(document, forcer=options.forcer)
        total += ecrites
        refusees.extend(rates)
        if ecrites or rates:
            print("%s : %d note(s)" % (document["chemin"], ecrites))
    for refus in refusees:
        print("  REFUS " + refus)
    print("")
    print("%d note(s) écrite(s), %d refus." % (total, len(refusees)))
    return 1 if refusees else 0


if __name__ == "__main__":
    sys.exit(main())
