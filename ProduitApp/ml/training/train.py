"""
Étape 3 du pipeline : entraînement (transfer learning / fine-tuning).

Architecture : YOLO11n (Ultralytics) pré-entraîné sur COCO, ré-entraîné sur les 10 classes
BeeFlow. Une seule architecture de détection pour les trois zones (pot, couvercle,
étiquette) : elle localise les défauts, ce qui permet de dessiner de VRAIS cadres.

Les images réelles (118 en entraînement) sont sur-échantillonnées (x3) pour ne pas être
noyées dans les 900 images synthétiques. Augmentations : HSV, translation, échelle,
retournement horizontal, mosaïque (désactivée sur les dernières époques).

Usage :
    python train.py --data /chemin/dataset --weights yolo11n.pt --epochs 40 --imgsz 480
    (fine-tuning depuis un point de contrôle : --weights runs/.../last.pt --lr0 0.001)
L'entraînement ne doit JAMAIS être lancé depuis Django.
"""
import argparse
from pathlib import Path

import torch
from ultralytics import YOLO


def liste_entrainement(data_dir: Path, facteur_reel: int) -> Path:
    images = sorted((data_dir / "images" / "train").glob("*.jpg"))
    lignes = []
    for im in images:
        lignes += [str(im)] * (facteur_reel if im.name.startswith("reel_") else 1)
    cible = data_dir / "train_surechantillonne.txt"
    cible.write_text("\n".join(lignes) + "\n")
    return cible


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--weights", default="yolo11n.pt")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--imgsz", type=int, default=480)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--facteur-reel", type=int, default=3)
    ap.add_argument("--project", default="runs")
    ap.add_argument("--name", default="beeflow_inspector")
    ap.add_argument("--fraction", type=float, default=1.0)
    ap.add_argument("--lr0", type=float, default=0.002)
    ap.add_argument("--patience", type=int, default=15)
    args = ap.parse_args()

    torch.set_num_threads(max(1, torch.get_num_threads()))
    train_txt = liste_entrainement(args.data, args.facteur_reel)
    yaml_src = (args.data / "data.yaml").read_text()
    yaml_train = args.data / "data_train.yaml"
    yaml_train.write_text(yaml_src.replace("train: images/train", f"train: {train_txt}"))

    model = YOLO(args.weights)
    model.train(
        data=str(yaml_train), epochs=args.epochs, imgsz=args.imgsz, batch=args.batch,
        device="cpu", workers=2, seed=42, deterministic=True, patience=args.patience,
        project=args.project, name=args.name, exist_ok=True, fraction=args.fraction,
        optimizer="AdamW", lr0=args.lr0, cos_lr=True, close_mosaic=8,
        hsv_h=0.015, hsv_s=0.5, hsv_v=0.35, degrees=3.0, translate=0.1, scale=0.4,
        fliplr=0.5, mosaic=1.0, mixup=0.0, plots=True, verbose=True,
    )


if __name__ == "__main__":
    main()
