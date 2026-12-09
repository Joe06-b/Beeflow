# BeeFlow AI Quality Inspector · pipeline du modèle

Tout le code d'entraînement vit ici et **n'est jamais exécuté par Django**. Le site n'utilise que
`weights/beeflow_inspector.onnx` et `weights/beeflow_inspector.json`, via `onnxruntime`.

## Données

| Source | Rôle | Contenu | Licence |
|---|---|---|---|
| Kaggle **Product defects / jarlids** (`rrighart/jarlids`) | Classes réelles | 168 photos, 1 859 couvercles annotés (intacts / endommagés), vue de dessus | voir la page Kaggle |
| Photos d'exemple publiques OpenCV (`samples/data`) et imageio (`imageio-binaries`) | Négatifs réels et arrière-plans | 28 photos (fruits, bois, briques, bâtiments, tasse, objets) | licences des dépôts d'origine |
| `generate_synthetic.py` | Classes expérimentales | Pots vus de côté générés à partir des choix du formulaire Produit : catégories, origines, unités, prix | code du projet |

Aucun dataset Kaggle accessible ne contient de défauts de pots de miel ni d'étiquettes. Les classes
correspondantes sont donc **synthétiques et marquées comme telles** : le rapport ne les affiche jamais en
rouge (« défaut détecté »), seulement en orange (« à vérifier »).

## Classes (`training/classes.py`)

| Classe | Zone | Source |
|---|---|---|
| couvercle_intact, couvercle_endommage | Couvercle | **réelle** (Kaggle) |
| pot, etiquette | Pot / Étiquette | synthétique |
| etiquette_mal_positionnee, etiquette_dechiree, etiquette_pliee | Étiquette | synthétique |
| pot_fissure, pot_salissure | Pot | synthétique |
| couvercle_mal_aligne | Couvercle | synthétique |

Une étiquette **absente** n'est pas une classe. Elle est déduite à l'inférence (pot reconnu sans aucune
étiquette dans son cadre) et signalée comme une déduction.

## Pipeline reproductible

```bash
pip install -r ProduitApp/ml/requirements-training.txt
cd ProduitApp/ml/training
D=../data/dataset

# 1. Données réelles : vérification, nettoyage, conversion YOLO, découpage par image (graine 42)
python prepare_jarlids.py --src ../data/jarlids --out $D
# 1 bis. Négatifs réels, découpés par photo source (aucune fuite)
python telecharger_negatifs.py --out ../data/negatifs
python prepare_negatifs.py --src ../data/negatifs --out $D --par-photo 12
# 2. Données synthétiques (graines distinctes par ensemble ; fonds réels du même ensemble)
python generate_synthetic.py --out $D --n-train 900 --n-val 150 --n-test 150 --fonds ../data/negatifs
# (créer $D/data.yaml : voir l'exemple ci-dessous)
# 3. Entraînement : transfer learning depuis YOLO11n pré-entraîné COCO, puis fine-tuning
python train.py --data $D --weights yolo11n.pt --epochs 35 --imgsz 480
python train.py --data $D --weights runs/detect/runs/beeflow_inspector/weights/last.pt --epochs 18 --lr0 0.001 --patience 8 --name beeflow_inspector_ft
# 4. Évaluation : seuils choisis sur la validation ; métriques sur le test réel, le test synthétique et les négatifs réels
python evaluate.py --weights runs/detect/runs/beeflow_inspector_ft/weights/best.pt --data $D --out ../reports
# 5. Export ONNX, contrôle de parité PyTorch / ONNX, métadonnées et domaine réel
python export_onnx.py --weights runs/detect/runs/beeflow_inspector_ft/weights/best.pt --metrics ../reports/metriques.json --data $D --out ../weights
# 6. Contrôle visuel sur de vraies photos non annotées
python check_real_photos.py --images /dossier/photos --out ../reports/photos_reelles
```

Exemple de `data.yaml` :

```yaml
path: /chemin/absolu/vers/dataset
train: images/train
val: images/val
test: images/test
names: {0: couvercle_intact, 1: couvercle_endommage, 2: pot, 3: etiquette, 4: etiquette_mal_positionnee,
        5: etiquette_dechiree, 6: etiquette_pliee, 7: pot_fissure, 8: pot_salissure, 9: couvercle_mal_aligne}
```

## Améliorer le modèle avec des photos BeeFlow (fine-tuning recommandé)

1. Photographiez vos pots, de face et de dessus, conformes et défectueux.
2. Annotez-les au format YOLO avec les identifiants ci-dessus (par exemple avec Label Studio ou CVAT), en JPG.
3. Ajoutez-les au dataset : `python add_beeflow_photos.py --src ../data/beeflow --out $D`.
4. Relancez les étapes 3 à 5. Les photos BeeFlow sont comptées comme réelles : elles sont sur-échantillonnées
   et évaluées dans le test réel. Une fois validée sur des photos réelles annotées, une classe pourra
   passer de « synthetique » à « reel » dans `classes.py`.

## Poids

`weights/beeflow_inspector.onnx` (YOLO11n, environ 10 Mo) et `weights/beeflow_inspector.json` (classes, seuils,
domaine réel, métriques). En cas d'absence, l'interface et l'API répondent proprement « modèle indisponible »
(HTTP 503).

Licence : Ultralytics YOLO est distribué sous AGPL-3.0.
