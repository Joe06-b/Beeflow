"""
Contrôle qualitatif sur de VRAIES photos (non annotées) : exécute le modèle ONNX exporté
avec exactement le code d'inférence de Django (services_inference.Detecteur) et produit
des images annotées + un résumé JSON. Ce n'est pas une métrique : c'est un contrôle visuel
de l'écart entre données synthétiques et photos réelles.

Usage :
    python check_real_photos.py --images /dossier/photos --out ../reports/photos_reelles
"""
import argparse
import importlib.util
import json
from pathlib import Path

from PIL import Image, ImageDraw

RACINE = Path(__file__).resolve().parents[2]  # ProduitApp/
spec = importlib.util.spec_from_file_location("inference", RACINE / "services_inference.py")
inference = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inference)

COULEURS = {True: (255, 90, 106), False: (56, 225, 255)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--weights", type=Path, default=RACINE / "ml" / "weights")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    det = inference.Detecteur(args.weights / "beeflow_inspector.onnx", args.weights / "beeflow_inspector.json")
    meta = {c["nom"]: c for c in det.meta["classes"]}
    resume = {}
    for f in sorted(args.images.iterdir()):
        try:
            im = Image.open(f).convert("RGB")
        except Exception:
            continue
        sorties = [d for d in det.predire(im) if d["confiance"] >= meta[d["classe"]]["seuil"]]
        dessin = ImageDraw.Draw(im)
        w, h = im.size
        for d in sorties:
            x0, y0, x1, y1 = d["boite"]
            c = COULEURS[meta[d["classe"]]["defaut"]]
            dessin.rectangle([x0 * w, y0 * h, x1 * w, y1 * h], outline=c, width=max(2, w // 250))
            dessin.text((x0 * w + 4, y0 * h + 2), f"{d['classe']} {d['confiance']:.2f}", fill=c)
        im.save(args.out / f"{f.stem}.jpg", quality=88)
        resume[f.name] = [(d["classe"], round(d["confiance"], 3)) for d in sorties]
        print(f.name, resume[f.name])
    (args.out / "resume.json").write_text(json.dumps(resume, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
