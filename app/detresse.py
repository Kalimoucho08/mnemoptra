"""Quand ce n'est plus une conversation ordinaire.

Le savoir de psychologue du miroir (expertise.md) dit quoi faire devant un danger :
demander, rester, donner le numéro. Ce module ne le remplace pas et ne parle pas à
sa place : il tient une seule chose, que le modèle peut oublier — ne pas fermer la
conversation.

Sans lui, une réponse qui porte [FIN] consolide les souvenirs et ouvre une
conversation neuve (serveur.py). Sur un « je veux mourir », ce serait le laisser
tomber au pire moment.

Le contrôle est volontairement étroit : première personne, présent, intention.
« J'ai envie de tout casser » n'est pas une crise — le texte du miroir le dit aussi.
"""
import re

MOTIFS = (
    ("se faire du mal", re.compile(r"\bme\s+(?:faire|fais|faisais|ferai)\s+du\s+mal\b", re.I)),
    ("se tuer", re.compile(r"\bme\s+(?:tuer|buter|suicider)\b", re.I)),
    ("suicide", re.compile(r"\bsuicid", re.I)),
    ("vouloir mourir", re.compile(
        r"\b(?:veux|voudrais|aimerais|envie\s+de)\s+mourir\b", re.I)),
    ("ne plus vouloir vivre", re.compile(
        r"\b(?:ne\s+plus\s+(?:vouloir\s+)?vivre|plus\s+envie\s+de\s+vivre"
        r"|en\s+finir\s+avec\s+la\s+vie)\b", re.I)),
    ("être frappé", re.compile(r"\b(?:il|elle)\s+me\s+(?:frappe|bat|tabasse)\b", re.I)),
    ("violences", re.compile(r"\bviolences?\s+(?:conjugales|physiques)\b", re.I)),
)


def signaux(texte):
    """Ce que le texte dit, sans l'interpréter : la liste des marques trouvées."""
    texte = str(texte or "")
    return [nom for nom, motif in MOTIFS if motif.search(texte)]


def crise(texte):
    """Vrai si le message demande qu'on ne ferme pas la conversation."""
    return bool(signaux(texte))
