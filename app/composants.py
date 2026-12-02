"""L'atelier de Mnemoptra : ses oreilles et sa voix, dans son propre dossier.

L'application n'emprunte rien à une autre installation : elle pose ses outils dans
un dossier à elle, sous ~/.local/share/mnemoptra/atelier (un environnement Python
à part, avec le transcripteur et le moteur de voix) et ses modèles sous
~/.local/share/mnemoptra/modeles. Le reste du programme n'a besoin que de la
bibliothèque standard ; tout ce qui pèse lourd vit ici.

    python3 app/composants.py --etat        ce qui est installé, ce qui manque
    python3 app/composants.py --installer   installe ce qui manque (long, réseau)
    python3 app/composants.py --desinstaller efface l'atelier et ses modèles

Rien ne sort de la machine, sauf les téléchargements de l'installation.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

RACINE_APP = Path(__file__).resolve().parent
DONNEES = Path(os.environ.get("MNEMOPTRA_DONNEES")
               or Path.home() / ".local" / "share" / "mnemoptra")
ATELIER = DONNEES / "atelier"
VENV = ATELIER / "venv"
PYTHON = VENV / "bin" / "python"
MODELES = DONNEES / "modeles"
CACHE_MODELE = MODELES / "hf"
JOURNAL = ATELIER / "installation.log"

WORKER_DICTEE = RACINE_APP / "ecoute-whisper.py"
WORKER_VOIX = RACINE_APP / "voix-worker.py"

# Deux outils, deux Pythons : celui de la voix et celui de l'écoute. Quand ils sont
# déjà quelque part sur la machine, on les prend par un lien au lieu de les copier
# ou de les retélécharger — rien n'est dupliqué, et l'application ne modifie pas
# ce qu'elle emprunte (voir --prendre).
LIEN_VOIX = ATELIER / "voix"
LIEN_DICTEE = ATELIER / "dictee"
LIEN_MODELES = MODELES / "hf"


def _python_de(lien):
    """Le Python d'un environnement pris par un lien, s'il existe encore."""
    candidat = lien / "bin" / "python"
    return candidat if candidat.is_file() else None

# Ce qui s'installe : les bibliothèques, puis les modèles. Les noms sont ceux des
# paquets ; chacun porte la raison de sa présence.
PAQUETS = (
    ("faster-whisper", "transcrire la dictée, sur processeur ou sur la carte"),
    ("numpy<2", "les calculs audio, dans la version qu'attend le moteur de voix"),
    ("soundfile", "écrire les WAV de la voix"),
    ("sentencepiece", "le découpage du texte du moteur de voix"),
    ("huggingface-hub", "télécharger puis retrouver les modèles"),
    ("moshi", "la voix (Kyutai TTS)"),
)
TORCH_INDEX = "https://download.pytorch.org/whl/cu128"

MODELE_DICTEE = "large-v3-turbo"
REPO_VOIX = "kyutai/tts-1.6b-en_fr"
SILERO = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.jit"


def _journaliser(ligne):
    ATELIER.mkdir(parents=True, exist_ok=True)
    with open(JOURNAL, "a", encoding="utf-8") as flux:
        flux.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + ligne + "\n")


def dire(ligne=""):
    print(ligne, flush=True)
    _journaliser(ligne)


def python_voix():
    """Le Python de la voix : celui de l'atelier, celui d'un lien, ou None."""
    if PYTHON.is_file():
        return PYTHON
    return _python_de(LIEN_VOIX)


def python_dictee():
    """Le Python de l'écoute : celui de l'atelier, celui d'un lien, ou None."""
    if PYTHON.is_file():
        return PYTHON
    return _python_de(LIEN_DICTEE)


def etat():
    """Ce qui est là et ce qui manque, sans rien installer."""
    return {
        "atelier": str(ATELIER),
        "python": str(PYTHON) if PYTHON.is_file() else None,
        "python_voix": str(python_voix()) if python_voix() else None,
        "python_dictee": str(python_dictee()) if python_dictee() else None,
        "liens": {nom: str(chemin) for nom, chemin in
                  (("voix", LIEN_VOIX), ("dictee", LIEN_DICTEE), ("modeles", LIEN_MODELES))
                  if chemin.exists()},
        "worker_dictee": str(WORKER_DICTEE) if WORKER_DICTEE.is_file() else None,
        "worker_voix": str(WORKER_VOIX) if WORKER_VOIX.is_file() else None,
        "modeles": str(MODELES),
        "modeles_presents": sorted(p.name for p in MODELES.glob("*")) if MODELES.is_dir() else [],
        "installe": bool(PYTHON.is_file()),
    }


def _lancer(commande, **options):
    dire("  $ " + " ".join(str(morceau) for morceau in commande))
    resultat = subprocess.run([str(morceau) for morceau in commande],
                              capture_output=True, text=True, **options)
    if resultat.returncode != 0:
        _journaliser((resultat.stdout or "")[-2000:])
        _journaliser((resultat.stderr or "")[-2000:])
        raise RuntimeError("%s a échoué (code %s) : %s" % (
            Path(str(commande[0])).name, resultat.returncode,
            (resultat.stderr or resultat.stdout or "").strip().splitlines()[-1:]))
    return resultat


def _telecharger(url, cible):
    if cible.is_file() and cible.stat().st_size > 0:
        dire("  déjà là : %s" % cible.name)
        return
    cible.parent.mkdir(parents=True, exist_ok=True)
    dire("  téléchargement : %s" % url)
    partiel = cible.with_suffix(cible.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as reponse, open(partiel, "wb") as flux:
        shutil.copyfileobj(reponse, flux)
    # Un fichier de modèle ne se renomme qu'une fois entier : un .part qui traîne
    # se voit, un modèle tronqué se charge et échoue plus tard (leçon du 24/10).
    partiel.rename(cible)


def prendre(voix, dictee, modeles):
    """Prend des outils déjà installés ailleurs, par un lien : rien n'est copié.

    Le dossier d'origine n'est jamais touché ; c'est l'application qui s'y accroche.
    Si on l'efface un jour, la voix et l'écoute manquent, et rien d'autre ne casse.
    """
    for lien, source in ((LIEN_VOIX, Path(voix)), (LIEN_DICTEE, Path(dictee)),
                         (LIEN_MODELES, Path(modeles))):
        source = source.expanduser().resolve()
        if not source.exists():
            raise SystemExit("introuvable : %s" % source)
        if lien.is_symlink() or lien.is_file():
            lien.unlink()
        elif lien.is_dir():
            shutil.rmtree(lien)
        lien.parent.mkdir(parents=True, exist_ok=True)
        lien.symlink_to(source, target_is_directory=True)
        dire("lien : %s -> %s" % (lien, source))
    return etat()


def installer():
    """Installe l'atelier et les modèles. Long : compte vingt minutes et ~7 Go."""
    donnes = DONNEES
    donnes.mkdir(parents=True, exist_ok=True)
    MODELES.mkdir(parents=True, exist_ok=True)
    ATELIER.mkdir(parents=True, exist_ok=True)
    dire("Atelier de Mnemoptra : %s" % ATELIER)

    if not PYTHON.is_file():
        dire("1. environnement Python à part")
        _lancer([sys.executable, "-m", "venv", str(VENV)])
    else:
        dire("1. environnement Python déjà en place")

    dire("2. bibliothèques")
    _lancer([PYTHON, "-m", "pip", "install", "--quiet", "--upgrade", "pip", "wheel"])
    _lancer([PYTHON, "-m", "pip", "install", "--quiet", *[nom for nom, _ in PAQUETS]])

    dire("3. moteur de calcul (torch) — le plus gros morceau")
    essai = subprocess.run([str(PYTHON), "-c", "import torch"], capture_output=True)
    if essai.returncode != 0:
        _lancer([PYTHON, "-m", "pip", "install", "--quiet", "torch", "torchaudio",
                 "--index-url", TORCH_INDEX])
    else:
        dire("  torch déjà là")

    dire("4. modèles")
    environnement = dict(os.environ, HF_HOME=str(CACHE_MODELE))
    _telecharger(SILERO, MODELES / "silero_vad.jit")
    _lancer([PYTHON, "-c",
             "from faster_whisper import download_model;"
             "print(download_model(%r, cache_dir=%r))" % (MODELE_DICTEE, str(MODELES / "whisper"))],
            env=environnement)
    _lancer([PYTHON, "-c",
             "from huggingface_hub import snapshot_download;"
             "print(snapshot_download(%r, cache_dir=%r))" % (REPO_VOIX, str(CACHE_MODELE))],
            env=environnement)

    dire("")
    dire("Atelier prêt. La dictée et la voice se lancent d'elles-mêmes au premier usage.")
    return etat()


def desinstaller():
    if ATELIER.is_dir():
        shutil.rmtree(ATELIER, ignore_errors=True)
    if MODELES.is_dir():
        shutil.rmtree(MODELES, ignore_errors=True)
    dire("Atelier et modèles effacés.")


def principal():
    import argparse
    analyseur = argparse.ArgumentParser(description="L'atelier de Mnemoptra (voix et écoute)")
    groupe = analyseur.add_mutually_exclusive_group(required=True)
    groupe.add_argument("--etat", action="store_true", help="ce qui est installé")
    groupe.add_argument("--installer", action="store_true", help="installe ce qui manque")
    groupe.add_argument("--desinstaller", action="store_true", help="efface l'atelier")
    groupe.add_argument("--prendre", nargs=3, metavar=("VOIX", "DICTEE", "MODELES"),
                        help="se lie à des outils déjà installés, sans rien copier")
    options = analyseur.parse_args()
    if options.etat:
        print(json.dumps(etat(), ensure_ascii=False, indent=2))
    elif options.prendre:
        prendre(*options.prendre)
        print(json.dumps(etat(), ensure_ascii=False, indent=2))
    elif options.installer:
        installer()
    else:
        desinstaller()


if __name__ == "__main__":
    principal()
