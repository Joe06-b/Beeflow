"""
Étape 4 du pipeline : évaluation du modèle entraîné.

- Les seuils de décision par classe sont choisis sur l'ensemble de VALIDATION (F1 maximal),
  jamais sur l'ensemble de test (pas de fuite).
- Les métriques sont mesurées sur l'ensemble de TEST, séparément :
    * test réel        : images Kaggle « jarlids » jamais vues à l'entraînement
    * test synthétique : images générées avec une graine différente de l'entraînement
- Sorties : reports/metriques.json, matrices de confusion (PNG), courbes PR.

Usage :
    python evaluate.py --weights runs/.../best.pt --data /chemin/dataset --out ../reports
"""
import argparse
import json
import shutil
from pathlib import Path

import numpy as np
from ultralytics import YOLO

from classes import CLASSES


def sous_ensemble(data_dir: Path, split: str, prefixe: str) -> Path:
    images = sorted(str(p) for p in (data_dir / "images" / split).glob(f"{prefixe}*.jpg"))
    liste = data_dir / f"{split}_{prefixe.strip('_')}.txt"
    liste.write_text("\n".join(images) + "\n")
    yaml_src = (data_dir / "data.yaml").read_text()
    cible = data_dir / f"data_{split}_{prefixe.strip('_')}.yaml"
    cible.write_text(yaml_src.replace(f"{split}: images/{split}", f"{split}: {liste}"))
    return cible, len(images)


def resume(metrics, classes_presentes):
    b = metrics.box
    lignes = []
    for k, c in enumerate(b.ap_class_index):
        c = int(c)
        if c not in classes_presentes:
            continue
        p, r = float(b.p[k]), float(b.r[k])
        lignes.append({
            "id": c, "nom": CLASSES[c][1], "libelle": CLASSES[c][2], "source": CLASSES[c][5],
            "precision": round(p, 4), "rappel": round(r, 4), "f1": round(2 * p * r / (p + r + 1e-9), 4),
            "map50": round(float(b.ap50[k]), 4), "map50_95": round(float(b.ap[k]), 4),
        })
    mp, mr = float(b.mp), float(b.mr)
    return lignes, {"precision": round(mp, 4), "rappel": round(mr, 4), "f1": round(2 * mp * mr / (mp + mr + 1e-9), 4),
                    "map50": round(float(b.map50), 4), "map50_95": round(float(b.map), 4)}


def classes_annotees(data_dir, split, prefixe):
    presentes = set()
    for f in (data_dir / "labels" / split).glob(f"{prefixe}*.txt"):
        for ligne in f.read_text().splitlines():
            if ligne.strip():
                presentes.add(int(ligne.split()[0]))
    return presentes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", required=True)
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--imgsz", type=int, default=480)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    model = YOLO(args.weights)

    # 1) Seuils par classe choisis sur la validation complète
    val = model.val(data=str(args.data / "data.yaml"), split="val", imgsz=args.imgsz, conf=0.001, iou=0.6,
                    device="cpu", plots=False, verbose=False, project=str(args.out / "_runs"), name="val", exist_ok=True)
    px = np.linspace(0, 1, 1000)
    seuils = {}
    for k, c in enumerate(val.box.ap_class_index):
        f1 = val.box.f1_curve[k]
        seuils[CLASSES[int(c)][1]] = round(float(np.clip(px[int(f1.argmax())], 0.25, 0.85)), 3)

    # 2) Tests séparés : réel / synthétique
    jeux = []
    for prefixe, nom, description in (
        ("reel_", "Test réel (Kaggle jarlids)", "Photographies réelles de couvercles jamais vues à l'entraînement."),
        ("synth_", "Test synthétique", "Images générées (graine distincte) : ne reflète PAS la performance sur photos réelles."),
    ):
        yaml_jeu, n = sous_ensemble(args.data, "test", prefixe)
        presentes = classes_annotees(args.data, "test", prefixe)
        m = model.val(data=str(yaml_jeu), split="test", imgsz=args.imgsz, conf=0.001, iou=0.6, device="cpu",
                      plots=True, verbose=False, project=str(args.out / "_runs"), name=f"test_{prefixe.strip('_')}", exist_ok=True)
        lignes, glob = resume(m, presentes)
        for nom_png in ("confusion_matrix.png", "confusion_matrix_normalized.png", "BoxPR_curve.png"):
            src = Path(m.save_dir) / nom_png
            if src.exists():
                shutil.copy(src, args.out / f"{prefixe.strip('_')}_{nom_png}")
        jeux.append({"nom": nom, "description": description, "images": n, "classes": lignes, "global": glob})

    # 3) Spécificité sur photos réelles négatives (jamais vues) : part d'images où le modèle « voit » quelque chose
    negatifs = sorted((args.data / "images" / "test").glob("neg_*.jpg"))
    fp_images, fp_classes = 0, {}
    for img in negatifs:
        r = model.predict(str(img), imgsz=args.imgsz, conf=0.2, device="cpu", verbose=False)[0]
        retenues = [CLASSES[int(c)][1] for c, s in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist()) if s >= seuils.get(CLASSES[int(c)][1], .4)]
        if retenues:
            fp_images += 1
            for nom in retenues:
                fp_classes[nom] = fp_classes.get(nom, 0) + 1
    specificite = {"images": len(negatifs), "images_avec_fausse_detection": fp_images,
                   "taux_faux_positifs": round(fp_images / max(1, len(negatifs)), 4), "par_classe": fp_classes,
                   "description": "Photos réelles sans pot ni couvercle (recadrages de photos sources jamais vues à l'entraînement)."}

    sortie = {"seuils": seuils, "jeux": jeux, "negatifs_reels": specificite}
    (args.out / "metriques.json").write_text(json.dumps(sortie, indent=2, ensure_ascii=False))
    shutil.rmtree(args.out / "_runs", ignore_errors=True)
    print(json.dumps(sortie, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
