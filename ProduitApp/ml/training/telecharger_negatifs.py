"""
Télécharge les photos d'exemple publiques utilisées comme négatifs réels / arrière-plans
(dépôts GitHub OpenCV samples/data et imageio-binaries).

Usage : python telecharger_negatifs.py --out ../data/negatifs
"""
import argparse
import urllib.request
from pathlib import Path

OPENCV = ['HappyFish.jpg', 'aloeL.jpg', 'apple.jpg', 'baboon.jpg', 'blox.jpg', 'board.jpg', 'box_in_scene.png', 'building.jpg', 'butterfly.jpg', 'fruits.jpg', 'graf1.png', 'home.jpg', 'notes.png', 'orange.jpg', 'pic1.png', 'pic2.png', 'pic3.png', 'pic4.png', 'pic5.png', 'pic6.png', 'rubberwhale1.png', 'smarties.png']
IMAGEIO = ['bricks.jpg', 'clock.png', 'coffee.png', 'meadow_cube.jpg', 'wikkie.png', 'wood.jpg']
BASE_OPENCV = "https://raw.githubusercontent.com/opencv/opencv/4.x/samples/data/"
BASE_IMAGEIO = "https://raw.githubusercontent.com/imageio/imageio-binaries/master/images/"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for prefixe, base, noms in (("ocv_", BASE_OPENCV, OPENCV), ("iio_", BASE_IMAGEIO, IMAGEIO)):
        for nom in noms:
            cible = args.out / (prefixe + nom)
            if not cible.exists():
                urllib.request.urlretrieve(base + nom, cible)
                print("ok", cible.name)


if __name__ == "__main__":
    main()
