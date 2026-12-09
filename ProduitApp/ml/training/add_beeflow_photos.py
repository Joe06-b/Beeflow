"""
Fine-tuning futur : ajoute des photos BeeFlow annotées (format YOLO) au dataset.

Les photos sont réparties Train / Validation / Test PAR IMAGE (graine fixe) et préfixées
« reel_beeflow_ » : elles sont donc sur-échantillonnées comme les photos réelles à
l'entraînement et comptées dans le jeu de test RÉEL lors de l'évaluation.
C'est la voie recommandée pour faire passer les classes « synthétiques » (pot, étiquette,
fissure, salissure...) au statut de classes validées sur photos réelles.

Usage :
    python add_beeflow_photos.py --src ../data/beeflow --out /chemin/dataset
    (src contient images/*.jpg|png et labels/*.txt de même nom)
"""
import argparse
import random
import shutil
from pathlib import Path

from classes import NOMS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    images = sorted(p for p in (args.src / "images").iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    paires = []
    for im in images:
        lab = args.src / "labels" / f"{im.stem}.txt"
        if not lab.exists():
            print("Ignorée (pas d'annotation) :", im.name)
            continue
        for ligne in lab.read_text().splitlines():
            if ligne.strip():
                cls, *coords = ligne.split()
                assert 0 <= int(cls) < len(NOMS) and len(coords) == 4, f"Annotation invalide : {lab}"
                assert all(0 <= float(v) <= 1 for v in coords), f"Coordonnées hors [0,1] : {lab}"
        paires.append((im, lab))
    random.Random(7).shuffle(paires)
    n = len(paires)
    coupes = {"train": paires[: int(n * .7)], "val": paires[int(n * .7): int(n * .85)], "test": paires[int(n * .85):]}
    for split, lot in coupes.items():
        for im, lab in lot:
            nom = f"reel_beeflow_{im.stem}"
            shutil.copy(im, args.out / "images" / split / f"{nom}{im.suffix.lower()}")
            shutil.copy(lab, args.out / "labels" / split / f"{nom}.txt")
        print(split, len(lot), "image(s)")


if __name__ == "__main__":
    main()
