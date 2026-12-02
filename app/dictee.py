"""Dictée locale — le micro de la page, transcrit par Whisper, chez soi.

Le transcripteur est un petit service livré avec l'application (app/ecoute-whisper.py),
lancé par le Python de l'atelier (app/composants.py : faster-whisper large-v3-turbo dans
~/.local/share/mnemoptra). Il garde le modèle chargé entre deux dictées et rend la
carte graphique après cinq minutes. Rien n'est envoyé à un service externe.
"""
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

# Le transcripteur vit hors du programme : un petit service qui garde le modèle
# en mémoire entre deux dictées. Celui de l'application est livré avec elle
# (app/ecoute-whisper.py) ; l'atelier fournit le Python qui sait le faire tourner.
# Les variables d'environnement restent, pour qui installe ailleurs.
import composants

WORKER = Path(os.environ.get("MNEMOPTRA_WHISPER_WORKER") or (Path(__file__).resolve().parent / "ecoute-whisper.py"))
PYTHON = Path(os.environ.get("MNEMOPTRA_PYTHON_DICTEE") or (composants.python_dictee() or sys.executable))
# Le modèle de transcription de l'application. « large-v3-turbo » rend le même texte
# que « large-v3 » sur de vraies dictées — mêmes mots, et surtout rien d'ajouté en fin
# de dictée (mesuré le 07/11/2026 : 16 s, 81 s et 2 min 51 s ; T11 et T12 dans
# voix-lab/docs/tests.md). Il coûte deux fois moins de calcul et 1,3 Go de carte au
# lieu de 3,5. L'essai du 27/10 disait l'inverse, la mesure ne le retrouve pas.
# Le type de calcul reste réglable : int8_float16 tient dans la VRAM restante
# quand la voix occupe déjà la carte.
MODELE = os.environ.get("MNEMOPTRA_WHISPER_MODELE", "large-v3-turbo")
TYPE_CALCUL = os.environ.get("MNEMOPTRA_WHISPER_TYPE", "int8_float16")
LANGUE = "fr"
# Le texte d'amorce donné à Whisper avant la dictée : il l'aide à écrire les noms
# propres que le programme connaît déjà. Un utilisateur neuf n'a rien à annoncer,
# donc rien d'inventé ; l'amorce se règle par MNEMOPTRA_AMORCE_DICTEE.
AMORCE = (os.environ.get("MNEMOPTRA_AMORCE_DICTEE", "").strip()
          # Le nom du produit, pour que Whisper l'écrive comme il faut plutôt que
          # d'inventer (« Mnumoptra », mesuré le 02/12/2026).
          or "Conversation en français, à propos de Mnemoptra.")
CHARGEMENT_MAX = 150
TRANSCRIPTION_MAX = 120
INACTIVITE_MAX = 300
TAILLE_MIN = 1024

class Dictee:
    def __init__(self):
        self._verrou = threading.Lock()
        self._proc = None
        self._infos = {}
        self._dernier = 0.0
        self._surveillance = False

    # -- interne ------------------------------------------------------
    def _lire(self, delai):
        pret, _, _ = select.select([self._proc.stdout], [], [], delai)
        if not pret:
            raise TimeoutError("le worker Whisper ne répond pas")
        ligne = self._proc.stdout.readline()
        if not ligne:
            raise RuntimeError("le worker Whisper s'est arrêté")
        return json.loads(ligne)

    def _demarrer(self):
        if not str(WORKER) or not WORKER.is_file() or not PYTHON.is_file():
            # Le message s'adresse à la personne devant l'écran, pas à qui installe :
            # les noms de variables restent dans le journal, pour le diagnostic.
            sys.stderr.write("[dictee] transcripteur absent : %s ou %s manque.\n"
                             % (WORKER, PYTHON))
            raise RuntimeError("La dictée n'est pas encore installée : je peux écrire "
                               "à la place, si tu veux.")
        self._proc = subprocess.Popen(
            [str(PYTHON), str(WORKER), "--model", MODELE,
             "--device", os.environ.get("MNEMOPTRA_APPAREIL_DICTEE", "auto"),
             "--compute-type", TYPE_CALCUL],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1, env=dict(os.environ, HF_HOME=str(composants.CACHE_MODELE)))
        fin = time.time() + CHARGEMENT_MAX
        while time.time() < fin:
            message = self._lire(CHARGEMENT_MAX)
            if message.get("event") == "ready":
                self._infos = message
                self._dernier = time.time()
                sys.stderr.write("[dictee] modèle prêt (%s s, %s Mio)\n" % (
                    message.get("loadSeconds"), message.get("vramMiB")))
                return
            if message.get("event") == "failed":
                raise RuntimeError(message.get("message") or "chargement impossible")
        raise TimeoutError("chargement du modèle trop long")

    # -- public -------------------------------------------------------
    def transcrire(self, chemin):
        with self._verrou:
            if not self._proc or self._proc.poll() is not None:
                self._demarrer()
            self._dernier = time.time()
            self._proc.stdin.write(json.dumps({
                "cmd": "transcribe", "path": str(chemin),
                "language": LANGUE, "initialPrompt": AMORCE}) + "\n")
            self._proc.stdin.flush()
            fin = time.time() + TRANSCRIPTION_MAX
            while time.time() < fin:
                message = self._lire(TRANSCRIPTION_MAX)
                if "ok" in message:
                    if not message.get("ok"):
                        raise RuntimeError(message.get("error") or "transcription refusée")
                    self._dernier = time.time()
                    return message.get("text", "").strip()
            raise TimeoutError("transcription trop longue")

    def arreter(self, raison="inactivité"):
        with self._verrou:
            if self._proc and self._proc.poll() is None:
                try:
                    self._proc.stdin.write('{"cmd": "release"}\n')
                    self._proc.stdin.flush()
                    self._proc.wait(timeout=10)
                except Exception:
                    self._proc.kill()
                sys.stderr.write("[dictee] VRAM rendue (%s)\n" % raison)
            self._proc = None
            self._infos = {}

    def etat(self):
        vivant = bool(self._proc and self._proc.poll() is None)
        return {"actif": vivant, "modele": self._infos.get("model") if vivant else None,
                "inactiviteSecondes": round(time.time() - self._dernier, 1) if vivant else None}

    def surveiller(self):
        if self._surveillance:
            return
        self._surveillance = True

        def boucle():
            while True:
                time.sleep(20)
                etat = self.etat()
                if (etat["actif"] and etat["inactiviteSecondes"]
                        and etat["inactiviteSecondes"] > INACTIVITE_MAX):
                    self.arreter()

        threading.Thread(target=boucle, daemon=True).start()


DICTEE = Dictee()


def vers_wav16(brut):
    """webm/opus (ou autre) -> WAV 16 kHz mono PCM16, dans un dossier privé."""
    dossier = Path(tempfile.mkdtemp(prefix="miroir-dictee-"))
    source = dossier / "entree.webm"
    source.write_bytes(brut)
    cible = dossier / "entree.wav"
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(source),
                        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(cible)],
                       check=True, timeout=60)
    except FileNotFoundError:
        raise RuntimeError("ffmpeg est absent")
    except subprocess.CalledProcessError:
        raise RuntimeError("l'audio n'a pas pu être lu")
    if not cible.is_file() or cible.stat().st_size < TAILLE_MIN:
        raise RuntimeError("le micro n'a rien enregistré")
    return cible


def transcrire_audio(brut):
    if not brut:
        raise RuntimeError("aucun son reçu")
    chemin = vers_wav16(brut)
    try:
        DICTEE.surveiller()
        return DICTEE.transcrire(chemin)
    finally:
        # Le WAV est une pièce de travail : sans ce ménage il restait dans /tmp
        # à chaque dictée (revue du 27/10).
        shutil.rmtree(str(chemin.parent), ignore_errors=True)
