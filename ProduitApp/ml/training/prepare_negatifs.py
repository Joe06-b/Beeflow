"""
Étape 1 bis : exemples NÉGATIFS réels (photos sans pot, couvercle ni étiquette).

Pourquoi : un premier entraînement a montré un raccourci d'apprentissage. Les seules photos
réelles vues par le modèle étant des couvercles (Kaggle jarlids), il associait « aspect
photographique » à « couvercle », et signalait à tort des couvercles endommagés sur des
photos réelles de pots vus de côté. Des photos réelles sans ces objets, annotées vides,
cassent ce raccourci.

Source : images d'exemple publiques des dépôts GitHub OpenCV (samples/data) et imageio
(imageio-binaries) : fruits, bois, briques, bâtiments, tasse, horloge, objets divers.
Séparation Train / Validation / Test PAR PHOTO SOURCE (aucune fuite), puis recadrages
aléatoires (échelle, miroir, couleur) pour diversifier.

Usage :
    python prepare_negatifs.py --src /dossier/photos --out /chemin/dataset --par-photo 12
"""
import argparse
import json
import random
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps

W, H = 640, 480


def recadrage(im, rng):
    w, h = im.size
    echelle = rng.uniform(.45, 1.0)
    cw, ch = int(w * echelle), int(h * echelle)
    if cw / ch > W / H:
        cw = int(ch * W / H)
    else:
        ch = int(cw * H / W)
    x, y = rng.randint(0, max(0, w - cw)), rng.randint(0, max(0, h - ch))
    out = im.crop((x, y, x + cw, y + ch)).resize((W, H), Image.BILINEAR)
    if rng.random() < .5:
        out = ImageOps.mirror(out)
    out = ImageEnhance.Color(out).enhance(rng.uniform(.7, 1.3))
    return ImageEnhance.Brightness(out).enhance(rng.uniform(.75, 1.2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--par-photo", type=int, default=12)
    args = ap.parse_args()
    photos = sorted(p for p in args.src.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    rng = random.Random(11)
    rng.shuffle(photos)
    n = len(photos)
    splits = {"train": photos[: int(n * .72)], "val": photos[int(n * .72): int(n * .86)], "test": photos[int(n * .86):]}
    stats = {}
    for split, lot in splits.items():
        (args.out / "images" / split).mkdir(parents=True, exist_ok=True)
        (args.out / "labels" / split).mkdir(parents=True, exist_ok=True)
        k = 0
        for p in lot:
            im = Image.open(p).convert("RGB")
            if im.height > 4 * im.width:  # cubemap imageio : on garde une face
                im = im.crop((0, 0, im.width, im.width))
            for _ in range(args.par_photo):
                nom = f"neg_{split}_{k:04d}"
                recadrage(im, rng).save(args.out / "images" / split / f"{nom}.jpg", quality=90)
                (args.out / "labels" / split / f"{nom}.txt").write_text("")  # image négative : aucune boîte
                k += 1
        stats[split] = {"photos_sources": [p.name for p in lot], "images": k}
    (args.out / "stats_negatifs.json").write_text(json.dumps(stats, indent=2))
    print(json.dumps({s: v["images"] for s, v in stats.items()}))


if __name__ == "__main__":
    main()
