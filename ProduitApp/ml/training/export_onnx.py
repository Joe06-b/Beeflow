"""
Étape 5 du pipeline : export ONNX + métadonnées pour Django.

- exporte best.pt en ONNX (opset 12, entrée fixe 1x3xIMGSZxIMGSZ, sans NMS intégrée) ;
- vérifie la parité PyTorch / ONNX Runtime sur quelques images de test ;
- écrit ProduitApp/ml/weights/beeflow_inspector.onnx et beeflow_inspector.json
  (classes, zones, sources, seuils de décision issus de la validation, métriques de test).

Usage :
    python export_onnx.py --weights runs/.../best.pt --metrics ../reports/metriques.json \
                          --data /chemin/dataset --out ../weights
"""
import argparse
import json
import shutil
from datetime import date
from pathlib import Path

import numpy as np

from classes import CLASSES

RESUME_DATASET = (
    "Entraîné sur 118 photos réelles du dataset Kaggle « Product defects / jarlids » (couvercles intacts / endommagés, "
    "annotés par cadres) et 900 images synthétiques générées à partir des catégories du formulaire Produit "
    "(pot, étiquette et défauts associés). Les classes « couvercle intact / endommagé » sont apprises sur photos réelles ; "
    "les autres classes sont expérimentales tant qu'elles ne sont pas affinées avec des photos BeeFlow annotées."
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", required=True)
    ap.add_argument("--metrics", required=True, type=Path)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--imgsz", type=int, default=480)
    args = ap.parse_args()

    from ultralytics import YOLO
    model = YOLO(args.weights)
    chemin = Path(model.export(format="onnx", imgsz=args.imgsz, opset=12, simplify=True, dynamic=False, device="cpu"))
    args.out.mkdir(parents=True, exist_ok=True)
    cible = args.out / "beeflow_inspector.onnx"
    shutil.copy(chemin, cible)

    # Parité PyTorch / ONNX Runtime
    import onnxruntime as ort
    from PIL import Image
    sess = ort.InferenceSession(str(cible), providers=["CPUExecutionProvider"])
    ecarts = []
    for img in sorted((args.data / "images" / "test").glob("*.jpg"))[:6]:
        im = Image.open(img).convert("RGB").resize((args.imgsz, args.imgsz))
        x = np.asarray(im, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        onnx_out = sess.run(None, {sess.get_inputs()[0].name: x})[0]
        import torch
        with torch.no_grad():
            pt_out = model.model.float().eval()(torch.from_numpy(x))[0].numpy()
        ecarts.append(float(np.abs(onnx_out - pt_out).max()))
    print("Écart max PyTorch/ONNX :", max(ecarts))

    # Domaine des classes réelles : statistiques des cadres « couvercle » des photos Kaggle d'entraînement
    aspects, aires = [], []
    for lab in (args.data / "labels" / "train").glob("reel_*.txt"):
        for ligne in lab.read_text().splitlines():
            if ligne.strip():
                _, _, _, bw, bh = map(float, ligne.split())
                aspects.append((bw * 640) / (bh * 480))
                aires.append(bw * bh)
    domaine = {"aspect": [round(float(np.percentile(aspects, 1)), 3), round(float(np.percentile(aspects, 99)), 3)],
               "aire": [round(float(np.percentile(aires, 1)), 4), round(float(np.percentile(aires, 99)), 4)],
               "source": "percentiles 1-99 des cadres couvercle du jeu d'entraînement réel"}
    print("Domaine réel :", domaine)

    metriques = json.loads(args.metrics.read_text(encoding="utf-8"))
    # Une classe dont le F1 de test est < 0,5 est désactivée : ses détections ne sont jamais rapportées.
    f1_test = {}
    for jeu in metriques["jeux"]:
        for c in jeu["classes"]:
            f1_test.setdefault(c["nom"], c["f1"])  # le jeu réel (évalué en premier) est prioritaire
    meta = {
        "version": f"beeflow-inspector-{date.today().isoformat()}",
        "architecture": f"YOLO11n (Ultralytics) · détection d'objets · {len(CLASSES)} classes · entrée {args.imgsz}×{args.imgsz} · ONNX",
        "imgsz": args.imgsz,
        "classes": [
            {"id": c[0], "nom": c[1], "libelle": c[2], "zone": c[3], "defaut": c[4], "source": c[5],
             "seuil": metriques["seuils"].get(c[1], 0.4), "f1_test": f1_test.get(c[1]),
             "actif": f1_test.get(c[1], 0) >= 0.5}
            for c in CLASSES
        ],
        "dataset": {
            "resume": RESUME_DATASET,
            "reel": "https://www.kaggle.com/datasets/rrighart/jarlids",
            "synthetique": "ProduitApp/ml/training/generate_synthetic.py",
        },
        "metriques": metriques,
        "domaine_reel": domaine,
        "parite_onnx_max": max(ecarts),
    }
    (args.out / "beeflow_inspector.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Écrit :", cible, args.out / "beeflow_inspector.json")


if __name__ == "__main__":
    main()
