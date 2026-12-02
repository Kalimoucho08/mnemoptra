"""Les plis de forme qui font dire « c'est un robot », vus sans modèle.

Le 03/11, sur 52 échanges : 17 réponses sur 26 finissaient par une question, et 17
commençaient par reprendre les mots de l'utilisateur. Ce n'est pas une question de contenu :
c'est une forme qui revient, et c'est elle qu'il entend. Un modèle à qui on demande
« est-ce que ta réponse est bonne ? » répond oui ; ici, on ne lui demande rien : on
regarde des faits de forme, qui ne se flattent pas.

Ce module ne réécrit rien. Il dit ce qu'il voit, et ce qu'il voit sert à le dire au
modèle au tour suivant — gratuitement, sans une seconde de latence en plus.
"""
import re

import recherche

# Ce qu'il ne supporte pas, dans ses mots : « une grande partie de tes phrases c'est
# reprendre ce que je viens de te dire » et « tu termines juste à chaque fois par une
# petite question ».
MOTS_REPRISE = 3          # trois de ses mots en tête, c'est une reprise
ENTETE_MOTS = 8           # on ne regarde que le début de la réponse

# Les ouvertures par lesquelles il entend « tu me renvoies ce que je viens de dire » :
# « Oui — », « D'accord — », « Ce que tu dis là… ». Mesuré sur la conversation du
# 03/11 : 14 réponses sur 26 s'ouvraient comme ça, dont 7 paires de suite.
OUVERTURES = ("oui", "d'accord", "alors", "ça me", "ce que tu", "tu as raison", "ça, je",
              "bien passé", "c'est vrai", "je le prends", "peut-être", "ah")


def finit_par_question(texte):
    """Vrai si la réponse se termine par une question."""
    texte = str(texte or "").strip()
    return texte.endswith("?")


def ouverture_reprise(texte):
    """Vrai si la réponse s'ouvre sur une formule d'acquiescement ou de renvoi.

    C'est la forme qu'il a nommée : « une grande partie de tes phrases c'est reprendre ce
    que je viens de te dire ». Une fois ne veut rien dire ; deux fois de suite, c'est un
    pli, et c'est là qu'on le lui dit.
    """
    debut = " ".join(str(texte or "").lower().split())[:40]
    return any(debut.startswith(ou) for ou in OUVERTURES)


def reprend(texte, question):
    """Vrai si la réponse commence par les mots de la question.

    On compare les mots porteurs (recherche.mots enlève les mots vides), pas les
    caractères : « ce que tu dis là » ne reprend rien, « ta journée, elle s'est bien
    passée » reprend « journée » et « passée ».
    """
    siens = set(recherche.mots(question or ""))
    if not siens:
        return False
    debut = recherche.mots(" ".join(str(texte or "").split()[:ENTETE_MOTS]))
    return len([mot for mot in debut if mot in siens]) >= MOTS_REPRISE


def redit(texte, deja_dit):
    """Vrai si la réponse répète, presque mot pour mot, une réponse déjà faite."""
    mots = recherche.mots(texte or "")
    if len(mots) < 4:
        return False
    ensemble = set(mots)
    for ancien in deja_dit or []:
        autres = set(recherche.mots(ancien or ""))
        if not autres:
            continue
        if len(ensemble & autres) / float(len(ensemble | autres)) >= 0.5:
            return True
    return False


def avertissements(historique, question=None, deja_dit=None):
    """Ce qu'il faut rappeler au modèle sur sa propre forme, en une ou deux phrases.

    `historique` est la liste des tours (role, texte) de la conversation. On ne
    parle que si le pli est là : une réponse qui finit par une question alors que la
    précédente aussi, une réponse qui s'ouvre sur les mots de l'utilisateur, une réponse qui
    redit la même chose. Sinon, rien — un avertissement toujours présent serait une
    consigne de plus, et il en a déjà trop.
    """
    siennes = [tour.get("texte") or "" for tour in (historique or [])
               if (tour.get("role") or "") != "moi"]
    avis = []
    # On ne parle qu'au DÉBUT d'une série : deux réponses de suite avec le même pli, et
    # celle d'avant sans. Sinon l'avertissement serait là vingt-deux fois sur vingt-six
    # et deviendrait une consigne de plus — exactement ce qu'on veut éviter.
    def serie(pli):
        if len(siennes) < 2 or not pli(siennes[-1]) or not pli(siennes[-2]):
            return False
        return len(siennes) < 3 or not pli(siennes[-3])

    if serie(finit_par_question):
        avis.append("Tes deux dernières réponses finissaient par une question : celle-ci ne "
                    "finit pas comme ça.")
    if serie(ouverture_reprise):
        avis.append("Tes deux dernières réponses commençaient par lui renvoyer ses mots : cette "
                    "fois, tu entres dans le sujet sans le lui réciter.")
    if siennes and question and reprend(siennes[-1], question):
        avis.append("Ta réponse d'avant s'ouvrait sur ses propres mots, et ça l'agace : cette "
                    "fois, tu réponds, tu ne lui renvoies pas ce qu'il vient de dire.")
    if siennes and redit(siennes[-1], (deja_dit or siennes[:-1])):
        avis.append("Tu viens de lui dire quelque chose de très proche de ce que tu as déjà dit : "
                    "change de route ou tais-toi.")
    return avis
