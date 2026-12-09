"""
Étape 1 du pipeline : dataset RÉEL Kaggle « Product defects / jarlids »
(https://www.kaggle.com/datasets/rrighart/jarlids).

- lit l'export VIA (jarlids_annots.csv) ;
- vérifie les annotations (forme, bornes, tailles, types connus) ;
- nettoie (boîtes recadrées dans l'image, boîtes dégénérées supprimées, doublons d'images exclus) ;
- convertit au format YOLO ;
- sépare Train / Validation / Test PAR IMAGE (aucune image partagée entre ensembles),
  avec une stratification sur la proportion de couvercles endommagés, graine fixe.

Usage :
    python prepare_jarlids.py --src /chemin/archive_jarlids --out /chemin/dataset
"""
import argparse
import csv
import hashlib
import json
import random
import shutil
from collections import Counter
from pathlib import Path

from PIL import Image

from classes import ID

TYPES = {"intact": ID["couvercle_intact"], "damaged": ID["couvercle_endommage"]}
SPLITS = {"train": 0.70, "val": 0.15, "test": 0.15}
GRAINE = 42
TAILLE_MIN = 8  # px : en dessous, une boîte est considérée comme dégénérée


def lire_annotations(csv_path):
    par_image, rejets = {}, Counter()
    with open(csv_path, newline="", encoding="utf-8") as f:
        for ligne in csv.DictReader(f):
            nom = ligne["filename"]
            par_image.setdefault(nom, [])
            try:
                forme = json.loads(ligne["region_shape_attributes"] or "{}")
                attrs = json.loads(ligne["region_attributes"] or "{}")
            except json.JSONDecodeError:
                rejets["json_invalide"] += 1
                continue
            if forme.get("name") != "rect":
                rejets["forme_non_rect"] += 1
                continue
            t = attrs.get("type")
            if t not in TYPES:
                rejets[f"type_inconnu:{t}"] += 1
                continue
            par_image[nom].append((TYPES[t], forme["x"], forme["y"], forme["width"], forme["height"]))
    return par_image, rejets


def nettoyer(boites, w, h, rejets):
    propres = []
    for cls, x, y, bw, bh in boites:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(w, x + bw), min(h, y + bh)
        if (x0, y0, x1, y1) != (x, y, x + bw, y + bh):
            rejets["boite_recadree"] += 1
        if x1 - x0 < TAILLE_MIN or y1 - y0 < TAILLE_MIN:
            rejets["boite_degeneree"] += 1
            continue
        propres.append((cls, (x0 + x1) / 2 / w, (y0 + y1) / 2 / h, (x1 - x0) / w, (y1 - y0) / h))
    return propres


def separer(noms, endommages, graine=GRAINE):
    """Split stratifié : images avec/sans couvercle endommagé réparties proportionnellement."""
    rng = random.Random(graine)
    groupes = {True: [], False: []}
    for n in sorted(noms):
        groupes[endommages[n] > 0].append(n)
    resultat = {k: [] for k in SPLITS}
    for liste in groupes.values():
        rng.shuffle(liste)
        n = len(liste)
        n_train = round(n * SPLITS["train"])
        n_val = round(n * SPLITS["val"])
        resultat["train"] += liste[:n_train]
        resultat["val"] += liste[n_train:n_train + n_val]
        resultat["test"] += liste[n_train + n_val:]
    return resultat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()

    par_image, rejets = lire_annotations(args.src / "jarlids_annots.csv")
    vus, endommages, donnees = {}, {}, {}
    for nom, boites in sorted(par_image.items()):
        chemin = args.src / nom
        if not chemin.exists():
            rejets["image_absente"] += 1
            continue
        contenu = chemin.read_bytes()
        empreinte = hashlib.md5(contenu).hexdigest()
        if empreinte in vus:  # doublon exact : on l'exclut pour éviter toute fuite entre ensembles
            rejets["image_dupliquee"] += 1
            continue
        vus[empreinte] = nom
        with Image.open(chemin) as im:
            im.verify()
        with Image.open(chemin) as im:
            w, h = im.size
        propres = nettoyer(boites, w, h, rejets)
        if not propres:
            rejets["image_sans_boite"] += 1
            continue
        donnees[nom] = propres
        endommages[nom] = sum(1 for b in propres if b[0] == ID["couvercle_endommage"])

    splits = separer(donnees.keys(), endommages)
    stats = {"rejets": dict(rejets), "splits": {}}
    for split, noms in splits.items():
        (args.out / "images" / split).mkdir(parents=True, exist_ok=True)
        (args.out / "labels" / split).mkdir(parents=True, exist_ok=True)
        compte = Counter()
        for nom in noms:
            cible = f"reel_{Path(nom).stem}"
            shutil.copy(args.src / nom, args.out / "images" / split / f"{cible}.jpg")
            with open(args.out / "labels" / split / f"{cible}.txt", "w") as f:
                for cls, cx, cy, bw, bh in donnees[nom]:
                    f.write(f"{cls} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}\n")
                    compte[cls] += 1
        stats["splits"][split] = {"images": len(noms), "boites_par_classe": dict(compte)}
    # Contrôle anti-fuite explicite
    ens = [set(v) for v in splits.values()]
    assert not (ens[0] & ens[1] or ens[0] & ens[2] or ens[1] & ens[2]), "Fuite entre ensembles !"
    (args.out / "stats_reel.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False))
    print(json.dumps(stats, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
