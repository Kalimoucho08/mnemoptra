"""Le son qui part avant la fin : une seule prise pour toute la réponse.

Pourquoi une seule prise (mesuré le 21/11/2026, compétence zonos-moteur-local §5) :
une demande par phrase fait sauter la brillance de 352 Hz au raccord entre deux
phrases, contre 14 Hz du début à la fin d'une prise unique. C'est ce qu'il entend
comme « la voix change de ton ». Donc : une seule prise par réponse, et c'est le son
qui arrive en avance — pas la voix qui se recoupe.

Deux façons de servir la même prise :
  - fichier(texte)  : tout le WAV d'un coup (le chemin d'avant, gardé pour le repli) ;
  - flux(texte)     : le son au fur et à mesure, en PCM flottant (le chemin neuf).

Mesuré le 02/12/2026 sur « Je me souviens de ce repas… » : 1 046 640 octets en 0,71 s,
premier paquet à 0,29 s, moitié du son à 0,59 s, crête 0,515. 261 660 échantillons
pour 5,93 s de parole : c'est du 44 100 Hz, un canal, flottant 32 bits.

Les réglages de la voix vivent ici et nulle part ailleurs : le worker s'en sert, la
route du serveur s'en sert, et les deux ne peuvent donc pas diverger.
"""
import array
import json
import os
import sys
import time
import urllib.error
import urllib.request

import zonos   # démarre le service Zonos à la demande, et note qu'il vient de servir

SERVEUR = (os.environ.get("ZONOS_SERVER") or "http://127.0.0.1:1920").rstrip("/")
SESSION = os.environ.get("ZONOS_SESSION") or "miroir-voix"
# Gaspard, la voix d'homme française (id de GET /v2/speakers).
VOIX = os.environ.get("ZONOS_VOIX", "default_517319c805b927e9")
LANGUE = os.environ.get("ZONOS_LANGUE", "fr_fr")
ACCENT = os.environ.get("ZONOS_ACCENT", "")
ACCENT_FORCE = float(os.environ.get("ZONOS_ACCENT_FORCE", "1.4"))
GRAINE = int(os.environ.get("ZONOS_GRAINE", "0"))   # même tirage à chaque prise : même couleur
DELAI = float(os.environ.get("ZONOS_DELAI", "180"))
ARCHIVE = os.environ.get("ZONOS_ARCHIVE") or os.path.expanduser(
    "~/.local/share/mnemoptra/essai-voix-zonos/ecoutes")

# 44 100 Hz, un canal, flottant 32 bits : ce que le moteur rend en format « pcm ».
ECHANTILLONS = 44100
CANAUX = 1
OCTETS_PAR_ECHANTILLON = 4
PAQUET = 16384

# Réglages par défaut de la voix locale (retenus le 21/11/2026) : les mêmes que ceux
# de la page Zyphra, pour que Mnemoptra parle pareil sans variable d'environnement.
# Chacun se surcharge par ZONOS_CONTROLES (un JSON complet).
CONTROLES_DEFAUT = {
    "identity.gender": -0.75, "identity.age": 1.0,
    "pitch.pitch": 0.0, "pitch.pitch_range": -0.5,
    "accents_l1.fra": 1.4,
    "texture.deep": 5.6, "texture.shrill": 2.3, "texture.raspy": 4.2,
    "texture.soft": 2.9, "texture.husky": 0.7, "texture.authoritative": 6.0,
    "room.clean": 2.2,
    "delivery.loud": 0.4, "delivery.tempo": 0.4, "delivery.conversational": 2.0,
    "disfluency.disfluent": -4.5, "expressive.expressive": -3.5,
    "mood.valence": 1.7, "mood.arousal": 1.1,
}
CONTROLES = json.loads(os.environ.get("ZONOS_CONTROLES") or "null") or CONTROLES_DEFAUT


def corps(texte, pcm):
    """La demande exacte que le moteur reçoit. Une seule définition, deux formats."""
    demande = {
        "text": texte,
        "language": LANGUE,
        "stream": bool(pcm),
        "format": "pcm" if pcm else "wav",
        "speaker_mode": "embedding",
        "seed": GRAINE,
        "max_tokens": 2000,
    }
    if VOIX:
        demande["speaker_embedding_id"] = VOIX
    if ACCENT:
        demande["accent"] = ACCENT
        demande["accent_strength"] = ACCENT_FORCE
    if CONTROLES:
        demande["controls"] = CONTROLES
    return demande


def vers_seize(octets):
    """Flottant 32 bits -> entier 16 bits, pour garder une copie qu'on peut réécouter."""
    echantillons = array.array("f")
    echantillons.frombytes(octets[:len(octets) - len(octets) % OCTETS_PAR_ECHANTILLON])
    if sys.byteorder == "big":
        echantillons.byteswap()
    court = array.array("h", (max(-32768, min(32767, int(x * 32767))) for x in echantillons))
    if sys.byteorder == "big":
        court.byteswap()
    return court.tobytes()


def archiver(octets):
    """Une copie de ce que le moteur a réellement dit, pour pouvoir le réécouter."""
    if not ARCHIVE or not octets:
        return None
    try:
        import wave
        os.makedirs(ARCHIVE, exist_ok=True)
        nom = time.strftime("%Y%m%d-%H%M%S") + "-%03d.wav" % int(time.time() * 1000 % 1000)
        chemin = os.path.join(ARCHIVE, nom)
        with wave.open(chemin, "wb") as sortie:
            sortie.setnchannels(CANAUX)
            sortie.setsampwidth(2)
            sortie.setframerate(ECHANTILLONS)
            sortie.writeframes(vers_seize(octets))
        return chemin
    except (OSError, ImportError):
        return None


def _demander(texte, pcm):
    zonos.demarrer()          # sans effet si le service veille déjà
    zonos.marquer_usage()
    corps_ = corps(texte, pcm)
    donnees = json.dumps(corps_, ensure_ascii=False).encode("utf-8")
    requete = urllib.request.Request(
        SERVEUR + "/v2/generate", data=donnees,
        headers={"Content-Type": "application/json", "X-TTS-Session-ID": SESSION})
    return urllib.request.urlopen(requete, timeout=DELAI)


def fichier(texte):
    """Toute la prise en WAV (le chemin d'avant)."""
    with _demander(texte, pcm=False) as reponse:
        audio = reponse.read()
    if len(audio) < 1000:
        raise RuntimeError("réponse trop courte (%d octets)" % len(audio))
    archiver(vers_flottant_depuis_wav(audio))
    return audio


def vers_flottant_depuis_wav(audio):
    """Le PCM d'un WAV 16 bits, remis en flottant : une seule forme à archiver."""
    if len(audio) <= 44:
        return b""
    court = array.array("h")
    corps_ = audio[44:len(audio) - (len(audio) - 44) % 2]
    court.frombytes(corps_)
    if sys.byteorder == "big":
        court.byteswap()
    return array.array("f", (x / 32767.0 for x in court)).tobytes()


def flux(texte):
    """Le son au fur et à mesure : chaque morceau est rendu dès qu'il arrive."""
    morceaux = []
    with _demander(texte, pcm=True) as reponse:
        while True:
            bout = reponse.read(PAQUET)
            if not bout:
                break
            morceaux.append(bout)
            yield bout
    if morceaux:
        archiver(b"".join(morceaux))
