"""Worker de synthèse vocale locale — Kyutai TTS (tts-1.6b-en_fr), voix « Fabien ».

Lancé par app/parler.py avec le python du venv ~/.venvs/voix (moshi + torch).
Protocole : une ligne JSON par demande sur stdin, une ligne JSON par réponse sur stdout.
Rien ne sort de la machine.
"""
import argparse
import json
import os
import sys
import tempfile
import time

REPO = "kyutai/tts-1.6b-en_fr"
# La voix par défaut est féminine : Mnemoptra n'est pas Miroir, et deux applications
# qui parlent avec la même voix se confondent (demandé le 02/12/2026). Celle-ci vient
# de cml-tts/fr, un corpus français : 10177, médium, 201 Hz mesurés.
VOIX_DEFAUT = os.environ.get("MNEMOPTRA_VOIX", "cml-tts/fr/10177_10625_000134-0003_enhanced.wav")
VITESSE = float(os.environ.get("MNEMOPTRA_VITESSE_VOIX", "1.08"))


def dire(objet):
    sys.stdout.write(json.dumps(objet, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def principal():
    analyseur = argparse.ArgumentParser()
    analyseur.add_argument("--voix", default=os.environ.get("MNEMOPTRA_VOIX", VOIX_DEFAUT))
    analyseur.add_argument("--appareil", default="auto")
    options = analyseur.parse_args()

    import numpy as np
    import torch
    import soundfile as sf
    from moshi.models.loaders import CheckpointInfo
    from moshi.models.tts import TTSModel

    if options.appareil == "auto":
        peripherique = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    else:
        peripherique = torch.device(options.appareil)
    dire({"event": "chargement", "appareil": str(peripherique)})

    debut = time.time()
    infos = CheckpointInfo.from_hf_repo(REPO)
    modele = TTSModel.from_checkpoint_info(infos, n_q=32, temp=0.6, device=peripherique)
    chemin_voix = modele.get_voice_path(options.voix)
    # Le conditionnement de la voix ne dépend pas du texte : on le calcule une fois.
    attributs_voix = modele.make_condition_attributes([chemin_voix], cfg_coef=2.0)
    dire({"event": "ready", "appareil": str(peripherique), "voix": str(options.voix),
          "chargement_s": round(time.time() - debut, 1)})

    for ligne in sys.stdin:
        ligne = ligne.strip()
        if not ligne:
            continue
        try:
            demande = json.loads(ligne)
        except ValueError:
            dire({"ok": False, "erreur": "demande illisible"})
            continue
        texte = (demande.get("texte") or "").strip()
        if not texte:
            dire({"ok": False, "erreur": "texte vide"})
            continue
        debut = time.time()
        try:
            entrees = modele.prepare_script([texte], padding_between=1)
            trames = []

            def sur_trame(trame):
                if (trame != -1).all():
                    trames.append(trame[:, 1:, :].detach().clone())

            with modele.mimi.streaming(1):
                modele.generate([entrees], [attributs_voix], on_frame=sur_trame)
            if trames:
                codes = torch.cat(trames, dim=2)
                pcm = modele.mimi.decode(codes).detach().cpu().numpy()
                audio = np.clip(pcm[0, 0], -1, 1)
            else:
                audio = np.zeros(0, dtype=np.float32)
            descripteur, chemin = tempfile.mkstemp(prefix="miroir-voix-", suffix=".wav")
            os.close(descripteur)
            if abs(VITESSE - 1.0) > 0.01:
                # Accélérer sans monter le timbre : atempo garde la hauteur.
                brut = chemin + ".brut.wav"
                sf.write(brut, audio, modele.mimi.sample_rate)
                import subprocess
                try:
                    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", brut,
                                    "-filter:a", "atempo=%.3f" % VITESSE,
                                    "-ar", str(modele.mimi.sample_rate), chemin], check=True, timeout=60)
                finally:
                    try:
                        os.unlink(brut)
                    except OSError:
                        pass
            else:
                sf.write(chemin, audio, modele.mimi.sample_rate)
            dire({"ok": True, "chemin": chemin,
                  "secondes": round(len(audio) / modele.mimi.sample_rate, 2),
                  "duree_s": round(time.time() - debut, 2)})
        except Exception as erreur:  # le worker reste vivant
            dire({"ok": False, "erreur": "%s: %s" % (type(erreur).__name__, str(erreur)[:200])})


if __name__ == "__main__":
    principal()
