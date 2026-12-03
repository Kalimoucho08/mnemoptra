"""La banque de prompts système — des textes nommés, partagés par des profils.

Un prompt n'appartient pas à un profil : « Amerigolo » peut servir à Marcel et à
Stéphanie, et corriger le prompt corrige les deux. C'est pourquoi il vit dans un
dossier à part, hors des mémoires (~/.local/share/mnemoptra/prompts), et non dans
`memoire-vivante/prompt.md` — ce dernier reste la copie locale d'un profil qui n'a
pas de prompt de banque, et rien ne change pour lui.

Le socle (le prompt écrit dans le code) n'est pas dans la banque : il ne se
supprime pas et ne se réécrit pas. La banque commence là où quelqu'un a écrit.

    banque.lister()               les prompts, et qui les utilise
    banque.lire(slug)             le texte, ou ""
    banque.ecrire(slug, texte)    (ok, message)
    banque.copier(depuis, nom)    dupliquer pour modifier sans toucher aux autres
    banque.supprimer(slug)        refusé si un profil s'en sert
"""
import os
import re

import profils

DOSSIER = profils.DOSSIER_PROMPTS
PLANCHER = 800          # même plancher que prompt.py : en dessous, ce n'est plus un prompt


def slugifier(nom):
    return profils.slugifier(nom)


def chemin(slug):
    return os.path.join(DOSSIER, slug + ".md")


def _slugs():
    try:
        noms = os.listdir(DOSSIER)
    except OSError:
        return []
    return sorted(n[: -len(".md")] for n in noms
                  if n.endswith(".md") and not n.startswith("."))


def lire(slug):
    try:
        with open(chemin(slug), encoding="utf-8") as flux:
            return flux.read().strip()
    except OSError:
        return ""


def existe(slug):
    return bool(slug) and os.path.isfile(chemin(slug))


def utilisateurs(slug):
    """Les profils qui désignent ce prompt (un prénom, pas un slug, pour être lisible)."""
    return [p["nom"] for p in profils.lister() if (p.get("prompt") or profils.SOCLE) == slug]


def lister():
    return [{"slug": slug, "taille": len(lire(slug)), "profils": utilisateurs(slug)}
            for slug in _slugs()]


def ecrire(slug, texte):
    """Enregistre un prompt de la banque. Rend (ok, message)."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", slug or ""):
        return False, "nom de prompt invalide"
    texte = (texte or "").replace("\r\n", "\n").strip()
    if len(texte) < PLANCHER:
        return False, ("trop court pour être un prompt : %d caractères, il en faut %d"
                       % (len(texte), PLANCHER))
    try:
        os.makedirs(DOSSIER, exist_ok=True)
        temporaire = chemin(slug) + ".part"
        with open(temporaire, "w", encoding="utf-8") as flux:
            flux.write(texte + "\n")
        os.replace(temporaire, chemin(slug))
    except OSError:
        return False, "écriture impossible"
    return True, "enregistré"


def copier(depuis, nom):
    """Duplique un prompt sous un nouveau nom. Rend (ok, message, slug)."""
    texte = lire(depuis)
    if not texte:
        return False, "prompt de départ introuvable", ""
    slug = slugifier(nom) or "copie"
    base, numero = slug, 2
    while existe(slug):
        slug, numero = "%s-%d" % (base, numero), numero + 1
    ok, message = ecrire(slug, texte)
    return ok, message, slug if ok else ""


def supprimer(slug):
    """Retire un prompt de la banque, sauf si un profil s'en sert. Rend (ok, message)."""
    if not existe(slug):
        return False, "prompt inconnu"
    noms = utilisateurs(slug)
    if noms:
        return False, ("ce prompt sert encore à %s : changez d'abord leur prompt"
                       % ", ".join(noms))
    try:
        os.remove(chemin(slug))
    except OSError:
        return False, "suppression impossible"
    return True, "prompt supprimé"
