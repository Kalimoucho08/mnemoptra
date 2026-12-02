"""Le moteur de voix Zonos : demarre quand Mnemoptra en a besoin, rendu quand il ne sert plus.

Zonos ne tourne plus en permanence. Le service systemd existe toujours, mais il n'est plus
lance au demarrage de la session (change le 22/11/2026 : 4,3 Go de VRAM pris sur une carte de
10 Go, alors que Clipart, ComfyUI et le reste en ont besoin).

Trois gestes, et deux seulement touchent a la machine :
  - demarrer()    : lance le service s'il est arrete, puis attend que /v2/health reponde ;
  - arreter()     : l'arrete et rend la VRAM ;
  - surveiller()  : en tache de fond, l'arrete apres N minutes sans synthese.

L'heure de la derniere synthese vit dans un fichier : le worker de voix et le serveur Mnemoptra
sont deux processus differents, et c'est le worker qui sait qu'il vient de parler.

Essai complet, sans lancer Mnemoptra :  ~/.venvs/voix/bin/python app/zonos.py --essai
"""
import os
import subprocess
import sys
import time
import urllib.request

SERVICE = os.environ.get("MNEMOPTRA_ZONOS_SERVICE", "zonos-local.service")
URL = (os.environ.get("ZONOS_SERVER") or "http://127.0.0.1:1920").rstrip("/")
TRACE = os.path.expanduser(os.environ.get("MNEMOPTRA_ZONOS_TRACE")
                           or "~/.local/share/mnemoptra/zonos-usage")
# Dix minutes sans parler : il repond encore vite a la phrase suivante d'une conversation,
# et il ne tient pas la carte toute la soiree pour rien.
INACTIVITE = float(os.environ.get("MNEMOPTRA_ZONOS_INACTIVITE", "600"))
PERIODE = float(os.environ.get("MNEMOPTRA_ZONOS_PERIODE", "30"))
CHARGEMENT_MAX = float(os.environ.get("MNEMOPTRA_ZONOS_CHARGEMENT", "150"))


def sante(delai=2.0):
    """Le serveur Zonos repond-il sur son port ? (c'est la seule preuve qui vaille)"""
    try:
        with urllib.request.urlopen(URL + "/v2/health", timeout=delai) as reponse:
            return 200 <= int(getattr(reponse, "status", 200)) < 300
    except Exception:
        return False


def marquer_usage():
    """Note l'instant ou la voix vient de servir (le surveillant le lit)."""
    try:
        dossier = os.path.dirname(TRACE)
        if dossier:
            os.makedirs(dossier, exist_ok=True)
        with open(TRACE, "w", encoding="utf-8") as flux:
            flux.write(str(int(time.time())))
    except OSError:
        pass


def dernier_usage():
    try:
        return os.stat(TRACE).st_mtime
    except OSError:
        return None


def _environnement():
    """Le bus de la session. Un programme lance hors du bureau (une session d'agent) ne
    l'a pas dans son environnement, et systemctl --user echouerait sans le dire."""
    env = dict(os.environ)
    if not env.get("XDG_RUNTIME_DIR"):
        candidat = "/run/user/%d" % os.getuid()
        if os.path.isdir(candidat):
            env["XDG_RUNTIME_DIR"] = candidat
    return env


def _systemctl(verbe, delai=30):
    try:
        sortie = subprocess.run(["systemctl", "--user", verbe, SERVICE],
                                capture_output=True, text=True, timeout=delai,
                                env=_environnement())
        return sortie.returncode == 0
    except Exception:
        return False


def actif():
    try:
        sortie = subprocess.run(["systemctl", "--user", "is-active", SERVICE],
                                capture_output=True, text=True, timeout=10,
                                env=_environnement())
        return sortie.stdout.strip() == "active"
    except Exception:
        return False


def demarrer(delai=None):
    """Lance le service s'il est arrete et attend qu'il reponde. True = la voix peut parler."""
    delai = CHARGEMENT_MAX if delai is None else delai
    if sante():
        marquer_usage()
        return True
    if not actif() and not _systemctl("start"):
        # « start » peut echouer sur un service deja en train de demarrer : on regarde
        # quand meme si le port finit par repondre.
        pass
    marquer_usage()
    fin = time.time() + delai
    while time.time() < fin:
        if sante(1.0):
            marquer_usage()
            return True
        time.sleep(0.5)
    return False


def arreter():
    """Rend la VRAM. True quand le service n'est plus actif."""
    if not actif():
        return True
    _systemctl("stop")
    return not actif()


def arreter_si_inactif(inactivite=None):
    """Coupe la voix si elle n'a pas servi depuis N secondes. True = on vient de la couper."""
    inactivite = INACTIVITE if inactivite is None else inactivite
    if not actif():
        return False
    dernier = dernier_usage()
    if dernier is None:
        # Lance par quelqu'un d'autre (a la main, un essai) : ce n'est pas a nous de le couper.
        return False
    if time.time() - dernier < inactivite:
        return False
    return arreter()


def surveiller(inactivite=None, periode=None):
    """Tache de fond : rend la VRAM des que Mnemoptra ne parle plus."""
    inactivite = INACTIVITE if inactivite is None else inactivite
    periode = PERIODE if periode is None else periode
    while True:
        try:
            arreter_si_inactif(inactivite)
        except Exception:
            pass
        time.sleep(max(5.0, periode))


def _essai():
    """Prouve les deux gestes sur la machine, sans Mnemoptra. Une seule charge du modele."""
    etapes = []

    def noter(nom, vrai, detail=""):
        etapes.append((nom, bool(vrai), detail))
        print("  %-46s %s %s" % (nom, "OK" if vrai else "ECHEC", detail))

    avant = actif()
    print("au depart : service actif=%s, port repond=%s" % (avant, sante()))
    origine = time.time()
    demarre = demarrer()
    secondes = time.time() - origine
    noter("demarrer() rend le service pret", demarre, "en %.1f s" % secondes)
    noter("le port repond apres demarrage", sante())

    marquer_usage()
    noter("usage frais : pas de coupure", arreter_si_inactif(inactivite=120) is False)
    noter("service toujours actif", actif())

    vieux = time.time() - 7200
    os.utime(TRACE, (vieux, vieux))
    coupe = arreter_si_inactif(inactivite=60)
    noter("usage vieux de 2 h : la voix est rendue", coupe)
    noter("service inactif apres coupure", not actif())
    noter("le port ne repond plus", not sante(1.0))

    ratees = [nom for nom, vrai, _ in etapes if not vrai]
    print("PASS" if not ratees else "ECHEC : " + ", ".join(ratees))
    return 0 if not ratees else 1


if __name__ == "__main__":
    if "--essai" in sys.argv:
        sys.exit(_essai())
    if "--couper-si-inactif" in sys.argv:
        # Appele par la minuterie systemd : si Mnemoptra a ete tue sans ranger, c'est ce
        # passage qui rend la carte (le surveillant vit dans le serveur, donc il meurt
        # avec lui).
        print("voix rendue" if arreter_si_inactif() else "rien a faire")
        sys.exit(0)
    print("usage : zonos.py --essai", file=sys.stderr)
    sys.exit(2)
