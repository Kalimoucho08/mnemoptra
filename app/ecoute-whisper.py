"""Les oreilles de Mnemoptra — transcription locale d'un fichier WAV par Whisper.

Lancé par app/dictee.py avec le Python de l'atelier de l'application (voir
app/atelier.py). Protocole : une ligne JSON par demande sur stdin, une ligne JSON
par réponse sur stdout. Le modèle reste chargé entre deux dictées ; « release »
le rend et termine. Rien ne sort de la machine.
"""
import argparse
import json
import os
import sys


def dire(objet):
    sys.stdout.write(json.dumps(objet, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def lire_wav(chemin):
    """Le WAV en nombres, sans passer par PyAV.

    faster-whisper ouvre un fichier avec av.open(), qui casse sur ce poste (version de
    PyAV trop ancienne pour l'option metadata_errors). Or la dictée arrive toujours en
    WAV 16 kHz mono : on la lit avec la bibliothèque standard, et le transcripteur ne
    décode plus rien.
    """
    import array
    import wave

    import numpy as np

    with wave.open(str(chemin), "rb") as flux:
        canaux, largeur, frequence = flux.getnchannels(), flux.getsampwidth(), flux.getframerate()
        brut = flux.readframes(flux.getnframes())
    if largeur != 2:
        raise ValueError("WAV attendu en 16 bits, reçu en %s bits" % (largeur * 8))
    nombres = np.frombuffer(brut, dtype="<i2").astype(np.float32) / 32768.0
    if canaux > 1:
        nombres = nombres.reshape(-1, canaux).mean(axis=1)
    if frequence != 16000:
        # Rééchantillonnage linéaire : suffisant pour de la parole, et sans dépendance.
        duree = nombres.shape[0] / float(frequence)
        positions = np.linspace(0, nombres.shape[0] - 1, int(duree * 16000))
        nombres = np.interp(positions, np.arange(nombres.shape[0]), nombres).astype(np.float32)
    return nombres


def principal():
    analyseur = argparse.ArgumentParser()
    analyseur.add_argument("--model", default=os.environ.get("MNEMOPTRA_MODELE_DICTEE",
                                                             "large-v3-turbo"))
    analyseur.add_argument("--device", default="auto")
    analyseur.add_argument("--compute-type", default="int8_float16")
    analyseur.add_argument("--racine-modeles",
                           default=os.environ.get("MNEMOPTRA_MODELES", ""))
    options = analyseur.parse_args()

    import time
    from faster_whisper import WhisperModel

    appareil = options.device
    if appareil == "auto":
        try:
            import torch
            appareil = "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:
            appareil = "cpu"
    type_calcul = options.compute_type
    if appareil == "cpu":
        # int8_float16 n'existe pas sur processeur : on retombe sur un type qui marche.
        type_calcul = "int8"

    debut = time.time()
    try:
        modele = WhisperModel(options.model, device=appareil, compute_type=type_calcul,
                              download_root=(options.racine_modeles or None))
        # Les modèles vivent sous MNEMOPTRA_MODELES (HF_HOME) : rien à télécharger
        # s'ils sont déjà là, téléchargement automatique sinon.
    except Exception as erreur:
        dire({"event": "failed", "message": "%s: %s" % (type(erreur).__name__, str(erreur)[:200])})
        return 1
    dire({"event": "ready", "model": options.model, "appareil": appareil,
          "loadSeconds": round(time.time() - debut, 1)})

    for ligne in sys.stdin:
        ligne = ligne.strip()
        if not ligne:
            continue
        try:
            demande = json.loads(ligne)
        except ValueError:
            dire({"ok": False, "error": "demande illisible"})
            continue
        commande = demande.get("cmd")
        if commande == "release":
            break
        if commande != "transcribe":
            dire({"ok": False, "error": "commande inconnue"})
            continue
        try:
            debut = time.time()
            segments, infos = modele.transcribe(
                lire_wav(demande.get("path")),
                language=(demande.get("language") or None),
                initial_prompt=(demande.get("initialPrompt") or None),
                vad_filter=True,
                beam_size=5,
            )
            texte = "".join(segment.text for segment in segments).strip()
            dire({"ok": True, "text": texte, "duree_s": round(time.time() - debut, 2),
                  "langue": getattr(infos, "language", None)})
        except Exception as erreur:  # le worker reste vivant après une dictée ratée
            dire({"ok": False, "error": "%s: %s" % (type(erreur).__name__, str(erreur)[:200])})
    return 0


if __name__ == "__main__":
    sys.exit(principal())
