"""Worker de voix d'ESSAI — ZONOS3-Mini servi en local (http://127.0.0.1:1919).

Même protocole que voix-worker.py (une ligne JSON par demande sur stdin, une ligne en
sortie) pour que app/parler.py puisse l'utiliser sans rien changer d'autre :
    MNEMOPTRA_MOTEUR_VOIX=zonos  (défaut depuis le 21/11 ; kyutai = l'ancienne voix)

Rien ne sort de la machine : le serveur Zonos tourne sur 127.0.0.1.
"""
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request

import zonos   # lance le service Zonos a la demande, et note qu'il vient de servir

import flux   # les reglages de la voix et la demande au moteur

SESSION = os.environ.get("ZONOS_SESSION") or "miroir-voix"


def dire(objet):
    sys.stdout.write(json.dumps(objet, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def synthetiser(texte):
    """Un WAV d'un bloc : le chemin d'avant, garde comme repli du flux."""
    audio = flux.fichier(texte)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as sortie:
        sortie.write(audio)
        return sortie.name


def principal():
    # Zonos n'est plus un service lance au demarrage de la session (22/11/2026) : c'est
    # Mnemoptra qui le demarre au moment ou il en a besoin. Le premier appel peut attendre
    # une minute ; les suivants trouvent le moteur deja pret.
    zonos.demarrer()
    try:
        with urllib.request.urlopen(flux.SERVEUR + "/v2/health", timeout=5) as reponse:
            sante = json.loads(reponse.read().decode("utf-8"))
    except Exception as erreur:
        dire({"event": "ready", "avertissement": "serveur Zonos injoignable: %s" % str(erreur)[:120]})
    else:
        dire({"event": "ready", "serveur": flux.SERVEUR, "voix": flux.VOIX, "langue": flux.LANGUE,
              "sante": str(sante)[:120]})

    for ligne in sys.stdin:
        ligne = ligne.strip()
        if not ligne:
            continue
        debut = time.time()
        try:
            demande = json.loads(ligne)
            chemin = synthetiser((demande.get("texte") or "").strip())
            dire({"ok": True, "chemin": chemin, "secondes": round(time.time() - debut, 2)})
        except urllib.error.HTTPError as erreur:
            detail = erreur.read()[:300].decode("utf-8", "replace")
            dire({"ok": False, "erreur": "HTTP %s : %s" % (erreur.code, detail)})
        except Exception as erreur:
            dire({"ok": False, "erreur": "%s: %s" % (type(erreur).__name__, str(erreur)[:200])})


if __name__ == "__main__":
    principal()