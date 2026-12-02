"""Retire de ses mots les artefacts de transcription.

Whisper invente des formules (« Sous-titrage Société Radio-Canada », « sous-titres
Amara ») et répète des fins de phrase (« merci merci merci », « voilà voilà »).
Ce ne sont pas ses mots : on ne les affiche pas et on ne les sert pas au modèle.

Rien n'est réécrit sur le disque : ce nettoyage se fait à la lecture. La mémoire
ne s'efface pas ; on cesse seulement de répéter le bruit.
"""
import re

MARQUES = re.compile(
    r"(sous\s*[- ]?\s*titrage[^.!?\n]*"
    r"|sous\s*[- ]?\s*titres?[^.!?\n]*(?:amara(?:\s*\.\s*org)?|radio\s*[- ]?\s*canada)[^.!?\n]*"
    r"|amara\s*\.\s*org[^.!?\n]*"
    r"|merci d['’]avoir regard[ée][^.!?\n]*"
    r"|abonnez[- ]vous[^.!?\n]*"
    r"|thanks for watching[^.!?\n]*"
    r"|subtitles? by[^.!?\n]*)",
    re.IGNORECASE)

RADIO_SEUL = re.compile(r"(^|[.!?])\s*radio\s*[- ]?\s*canada[\s.!?…]*$", re.IGNORECASE)

# Ce qu'il répète en fin de dictée : on n'en garde qu'un.
REPETITION = re.compile(
    r"\b(merci|voilà|voila|d'accord|allez)\b(?:[\s,.!…]+\1\b){2,}",
    re.IGNORECASE)


def nettoyer(texte):
    """Rend le texte sans les formules inventées ni les répétitions en série."""
    texte = str(texte or "").strip()
    if not texte:
        return ""
    court = len(texte) <= 25
    texte = MARQUES.sub(" ", texte)
    if court and re.fullmatch(r"[\s.!?…]*radio\s*[- ]?\s*canada[\s.!?…]*", texte, re.IGNORECASE):
        texte = ""
    elif RADIO_SEUL.search(texte):
        texte = RADIO_SEUL.sub(lambda trouve: trouve.group(1), texte)
    texte = REPETITION.sub(lambda trouve: trouve.group(1), texte)
    texte = re.sub(r"\s+", " ", texte).strip()
    texte = re.sub(r"^[\s,.!?…;:–—-]+", "", texte)
    return texte.strip()
