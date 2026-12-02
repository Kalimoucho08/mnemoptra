"""La voix du miroir, fabriquée par l'onglet Zyphra Voice Studio du navigateur.

Le studio n'expose aucune API : ce worker passe par le pont pont-studio.mjs, qui
pilote l'onglet par CDP (texte -> Speak -> Export A as WAV) et rend un fichier WAV.
Même contrat que les autres workers : « ready » au démarrage, puis une réponse par
synthèse. Le modèle vit dans la page ; ici on ne charge donc rien.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent
PONT = RACINE / "pont-studio.mjs"


def trouver_node():
    """Le node du système (18) n'a pas WebSocket : on prend celui de nvm (22+)."""
    force = os.environ.get("MNEMOPTRA_STUDIO_NODE")
    if force:
        return force
    nvm = Path(os.path.expanduser("~/.nvm/versions/node"))
    versions = sorted((p for p in nvm.glob("v*/bin/node") if p.is_file()), reverse=True)
    if versions:
        return str(versions[0])
    return shutil.which("node") or "node"


NODE = trouver_node()
DELAI = int(os.environ.get("MNEMOPTRA_STUDIO_DELAI") or 180)
ATELIER = Path(os.environ.get("MNEMOPTRA_STUDIO_ATELIER") or "/tmp/miroir-voix-studio")


def repondre(charge):
    sys.stdout.write(json.dumps(charge, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def nettoyer():
    """Enlève les restes des synthèses qui n'ont pas abouti (une heure de recul)."""
    if not ATELIER.is_dir():
        return
    limite = time.time() - 3600
    for reste in ATELIER.iterdir():
        try:
            if reste.stat().st_mtime < limite:
                reste.unlink()
        except OSError:
            pass


def fabriquer(texte):
    ATELIER.mkdir(parents=True, exist_ok=True)
    nettoyer()
    base = "%d-%d" % (os.getpid(), int(time.time() * 1000))
    entree = ATELIER / (base + ".txt")
    sortie = ATELIER / (base + ".wav")
    entree.write_text(texte, encoding="utf-8")
    try:
        proc = subprocess.run(
            [NODE, str(PONT), str(entree), str(sortie)],
            capture_output=True, text=True, timeout=DELAI)
    except subprocess.TimeoutExpired:
        return None, "l'onglet du studio ne répond plus"
    except FileNotFoundError:
        return None, "le programme node est absent"
    finally:
        try:
            entree.unlink()
        except OSError:
            pass
    if proc.returncode != 0 or not sortie.is_file():
        detail = (proc.stderr or "").strip().splitlines()
        return None, (detail[-1] if detail else "le pont du studio a échoué")
    return sortie, None


def principal():
    if not PONT.is_file():
        repondre({"ok": False, "erreur": "le pont du studio est absent"})
        return 1
    repondre({"event": "ready"})
    for ligne in sys.stdin:
        ligne = ligne.strip()
        if not ligne:
            continue
        try:
            demande = json.loads(ligne)
        except json.JSONDecodeError:
            repondre({"ok": False, "erreur": "demande illisible"})
            continue
        texte = (demande.get("texte") or "").strip()
        if not texte:
            repondre({"ok": False, "erreur": "texte vide"})
            continue
        chemin, erreur = fabriquer(texte)
        if chemin is None:
            repondre({"ok": False, "erreur": erreur})
        else:
            repondre({"ok": True, "chemin": str(chemin)})
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(principal())