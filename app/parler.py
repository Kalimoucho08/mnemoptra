"""La voix du miroir — synthèse locale par Kyutai, dans son propre atelier.

Le serveur reste en stdlib : le modèle vit dans un processus séparé, lancé une fois et
gardé en mémoire. Rien ne sort de la machine. L'atelier de l'application (app/composants.py :
un Python à part, avec le moteur de voix et ses modèles sous ~/.local/share/mnemoptra)
fournit ce Python ; MNEMOPTRA_PYTHON_VOIX peut en désigner un autre. Sans atelier, la
voix est simplement absente.
"""
import json
import os
import select
import subprocess
import sys
import threading
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent
# Moteur de voix : « kyutai » (la voix d'avant, remise par défaut le 02/12/2026 — il la
# préfère à celle de Zonos, même plus lente), « zonos » (le moteur local retenu le 21/11)
# ou « studio » (l'onglet Zyphra, piloté par pont-studio.mjs).
# Pour revenir à Zonos : MNEMOPTRA_MOTEUR_VOIX=zonos.
MOTEUR = (os.environ.get("MNEMOPTRA_MOTEUR_VOIX") or "kyutai").strip().lower()
WORKER = RACINE / {
    "zonos": "voix-worker-zonos.py",
    "studio": "voix-worker-studio.py",
}.get(MOTEUR, "voix-worker.py")
import composants
import reglages

PYTHON = Path(os.environ.get("MNEMOPTRA_PYTHON_VOIX") or (composants.python_voix() or sys.executable))
CHARGEMENT_MAX = 300     # premier chargement (processeur) : jusqu'à cinq minutes
SYNTHESE_MAX = 180


class Parler:
    def __init__(self):
        self._verrou = threading.Lock()
        self._proc = None
        self._pret = False
        self._derniere_erreur = None
        self._chargement = False

    # -- interne ------------------------------------------------------
    def _lire(self, delai):
        pret, _, _ = select.select([self._proc.stdout], [], [], delai)
        if not pret:
            raise TimeoutError("la voix ne répond pas")
        ligne = self._proc.stdout.readline()
        if not ligne:
            raise RuntimeError("le worker de voix s'est arrêté")
        return json.loads(ligne)

    def _demarrer(self):
        if not WORKER.is_file() or not PYTHON.is_file():
            # Même règle que la dictée : la personne lit une phrase simple, le
            # journal dit quoi régler.
            sys.stderr.write("[voix] atelier absent : %s ou %s manque.\n"
                             % (WORKER, PYTHON))
            raise RuntimeError("La voix n'est pas encore installée : je peux écrire "
                               "à la place, si tu veux.")
        commande = [str(PYTHON), str(WORKER)]
        voix = reglages.voix()
        if voix:
            commande += ["--voix", voix]
        self._proc = subprocess.Popen(
            commande,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1, env=dict(os.environ, HF_HOME=str(composants.CACHE_MODELE)))
        fin = time.time() + CHARGEMENT_MAX
        try:
            while time.time() < fin:
                try:
                    message = self._lire(min(10, max(1, fin - time.time())))
                except TimeoutError:
                    continue
                if message.get("event") == "ready":
                    self._pret = True
                    self._derniere_erreur = None
                    return
        except Exception:
            self._jeter_le_worker()
            raise
        self._jeter_le_worker()
        raise TimeoutError("le modèle de voix n'est pas prêt")

    def _jeter_le_worker(self):
        """Un démarrage raté ne doit laisser ni processus ni tuyaux derrière lui."""
        processus, self._proc = self._proc, None
        self._pret = False
        if processus is None:
            return
        try:
            processus.kill()
            processus.wait(timeout=5)
        except Exception:
            pass

    def etat(self):
        return {"pret": self._pret, "chargement": self._chargement,
                "erreur": self._derniere_erreur}

    def prechauffer(self):
        """Charge le modèle en tâche de fond pour que le premier clic soit rapide."""
        # Le drapeau se pose sous verrou AVANT de lancer le fil : sinon une rafale
        # de demandes lançait plusieurs workers (revue du 02/12/2026).
        with self._verrou:
            if self._pret or self._chargement:
                return
            self._chargement = True

        def travail():
            try:
                with self._verrou:
                    if not self._pret:
                        self._demarrer()
            except Exception as erreur:
                self._derniere_erreur = "%s: %s" % (type(erreur).__name__, str(erreur)[:200])
                self._proc = None
            finally:
                self._chargement = False
            # Une première synthèse muette : les noyaux CUDA se chargent une fois
            # pour toutes, et la vraie première phrase ne paie plus ce coût.
            if self._pret:
                try:
                    self.synthetiser("Bonjour.")
                except Exception:
                    pass

        threading.Thread(target=travail, daemon=True).start()

    def marquer_panne(self, message=""):
        """Un worker casse ne reste pas « pret » : sinon /api/parler repond 503
        jusqu au redemarrage du serveur (trouve par la revue du 27/10).

        Corrige le 02/12/2026 : la panne ne tuait pas l'enfant, ne remettait pas
        _proc a None (donc le worker mort etait reutilise), et le message partait
        dans un attribut que personne ne lit (_erreur au lieu de _derniere_erreur).
        """
        self._derniere_erreur = message or "panne du worker de voix"
        self._jeter_le_worker()

    def changer_voix(self):
        """La voix choisie s'applique tout de suite : on jette le worker, le prochain
        démarre avec l'autre voix. Le préchauffage est relancé en fond pour que la
        phrase suivante ne paie pas le chargement.
        """
        with self._verrou:
            self._jeter_le_worker()
        self.prechauffer()

    def synthetiser(self, texte):
        """Rend un WAV (octets) ou lève une erreur lisible."""
        texte = (texte or "").strip()
        if not texte:
            raise ValueError("texte vide")
        with self._verrou:
            # Un worker mort ne se réutilise pas : on le jette et on repart une fois.
            if self._proc is None or self._proc.poll() is not None:
                self._jeter_le_worker()
                self._demarrer()
            try:
                self._proc.stdin.write(json.dumps({"texte": texte[:1200]}, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
                fin = time.time() + SYNTHESE_MAX
                while time.time() < fin:
                    try:
                        reponse = self._lire(min(20, max(1, fin - time.time())))
                    except TimeoutError:
                        continue
                    if reponse.get("ok"):
                        chemin = reponse.get("chemin")
                        with open(chemin, "rb") as flux:
                            audio = flux.read()
                        try:
                            os.unlink(chemin)
                        except OSError:
                            pass
                        return audio
                    raise RuntimeError(reponse.get("erreur") or "la voix a échoué")
                raise TimeoutError("la synthèse a dépassé le temps permis")
            except Exception as erreur:
                # Un échec de communication veut dire worker mort ; une erreur
                # rapportée par le worker, elle, le laisse vivant.
                if self._proc is None or self._proc.poll() is not None:
                    self.marquer_panne("%s: %s" % (type(erreur).__name__, str(erreur)[:160]))
                raise


_instance = Parler()


def instance():
    return _instance


def prechauffer():
    _instance.prechauffer()


def changer_voix():
    """La voix choisie prend effet au prochain démarrage du worker."""
    _instance.changer_voix()
