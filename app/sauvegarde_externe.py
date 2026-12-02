#!/usr/bin/env python3
"""Copie l'état hors Git de Mnemoptra sur un autre disque que celui qui le fait vivre.

Couvre ce qui ne peut pas être reconstruit : les conversations, la trace des
relectures, la notation, les rapports de relecture. Écrit d'abord un fichier
.part, relit l'archive pour la prouver, puis la renomme — jamais d'archive
finale à moitié écrite. Ne supprime que ses propres archives, en gardant les
--garder plus récentes.

    python3 app/sauvegarde-externe.py --motif "après la soirée"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import unicodedata
import zipfile
from datetime import datetime
from pathlib import Path

ETAT = Path(os.environ.get("MNEMOPTRA_ETAT", Path.home() / ".local/share/mnemoptra"))
# « modeles » : 818 Mo de moteurs téléchargeables (parakeet, silero), reconstruits
# par un simple téléchargement. Les zipper à chaque lancement coûtait une minute de
# processeur et faisait échouer le scénario de sauvegarde (revue du 02/12/2026).
EXCLUS = {"sauvegardes", "modeles"}
DEST_DEFAUT = Path.home() / "mnemoptra-sauvegardes"
DEST = Path(os.environ.get("MNEMOPTRA_SAUVEGARDE") or DEST_DEFAUT)
GARDER = 30


def _motif_propre(motif: str) -> str:
    """Un motif tient dans un nom de fichier : sans accents ni espaces."""
    simple = unicodedata.normalize("NFKD", motif or "").encode("ascii", "ignore").decode()
    propre = re.sub(r"[^A-Za-z0-9]+", "-", simple).strip("-").lower()
    return propre[:40]


def fichiers(racine: Path) -> list[Path]:
    out = []
    for p in sorted(racine.rglob("*")):
        if not p.is_file():
            continue
        if p.relative_to(racine).parts[0] in EXCLUS:
            continue
        out.append(p)
    return out


def sauver(dest: Path, motif: str = "", garder: int = GARDER) -> dict:
    if not ETAT.is_dir():
        raise SystemExit(f"état introuvable : {ETAT}")
    if not dest.parent.is_dir():
        raise SystemExit(f"disque absent : {dest.parent}")
    dest.mkdir(parents=True, exist_ok=True)

    liste = fichiers(ETAT)
    if not liste:
        raise SystemExit("rien à sauvegarder")

    # À la seconde : deux sauvegardes dans la même minute écrasaient le même fichier
    # (constaté le 07/11/2026, deux serveurs éteints dans la même minute).
    horodate = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    motif = _motif_propre(motif)
    nom = f"mnemoptra-etat-{horodate}" + (f"-{motif}" if motif else "") + ".zip"
    final = dest / nom
    part = dest / (nom + ".part")

    octets = 0
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in liste:
            z.write(f, f.relative_to(ETAT).as_posix())
            octets += f.stat().st_size

    # Preuve : l'archive se relit et contient tous les fichiers annoncés.
    with zipfile.ZipFile(part) as z:
        dedans = [i for i in z.infolist() if not i.is_dir()]
        mauvais = z.testzip()
    if mauvais is not None or len(dedans) != len(liste):
        part.unlink(missing_ok=True)
        raise SystemExit(f"archive refusée : {len(dedans)} entrées pour {len(liste)} fichiers (cassé : {mauvais})")

    os.replace(part, final)

    # Ménage : uniquement nos archives, les plus anciennes d'abord.
    archives = sorted(dest.glob("mnemoptra-etat-*.zip"))
    for vieille in archives[:-garder]:
        vieille.unlink()

    return {
        "archive": str(final),
        "fichiers": len(liste),
        "octets_source": octets,
        "octets_zip": final.stat().st_size,
        "gardees": len(archives[-garder:]),
        "supprimees": max(0, len(archives) - garder),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--vers", default=str(DEST))
    ap.add_argument("--motif", default="")
    ap.add_argument("--garder", type=int, default=GARDER)
    a = ap.parse_args()
    debut = time.time()
    r = sauver(Path(a.vers), a.motif, a.garder)
    r["secondes"] = round(time.time() - debut, 2)
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
