"""
Inspecteur qualité IA BeeFlow : service d'inférence du modèle entraîné.

- Le modèle (ONNX, exporté depuis YOLO11n entraîné par ProduitApp/ml/training) est chargé
  UNE SEULE FOIS par processus, à la première analyse, puis réutilisé (thread-safe).
- Aucune ligne d'entraînement n'est exécutée ici.
- Dépendances d'exécution : onnxruntime, numpy, Pillow (pas de PyTorch en production).

Emplacement des poids : ProduitApp/ml/weights/beeflow_inspector.onnx
Métadonnées (classes, taille d'entrée, métriques) : ProduitApp/ml/weights/beeflow_inspector.json
"""
import json
import threading
from pathlib import Path

import numpy as np
from PIL import Image

DOSSIER_POIDS = Path(__file__).resolve().parent / "ml" / "weights"
FICHIER_MODELE = DOSSIER_POIDS / "beeflow_inspector.onnx"
FICHIER_META = DOSSIER_POIDS / "beeflow_inspector.json"

SEUIL_CONFIANCE_MIN = 0.20  # en dessous : ignoré ; entre 0.20 et le seuil de la classe : « incertain »
SEUIL_IOU = 0.5


class ModeleIndisponible(Exception):
    """Le modèle ou onnxruntime est absent / illisible."""


class Detecteur:
    def __init__(self, chemin_modele=FICHIER_MODELE, chemin_meta=FICHIER_META):
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise ModeleIndisponible("onnxruntime n'est pas installé (pip install onnxruntime).") from exc
        if not Path(chemin_modele).exists() or not Path(chemin_meta).exists():
            raise ModeleIndisponible(f"Poids du modèle introuvables dans {DOSSIER_POIDS}.")
        self.meta = json.loads(Path(chemin_meta).read_text(encoding="utf-8"))
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        try:
            self.session = ort.InferenceSession(str(chemin_modele), sess_options=options, providers=["CPUExecutionProvider"])
        except Exception as exc:  # fichier corrompu
            raise ModeleIndisponible(f"Le modèle ne peut pas être chargé : {exc}") from exc
        self.entree = self.session.get_inputs()[0].name
        self.taille = int(self.meta.get("imgsz", 480))
        self.classes = self.meta["classes"]

    # -- prétraitement : letterbox identique à l'entraînement ---------------
    def pretraiter(self, image: Image.Image):
        w, h = image.size
        echelle = min(self.taille / w, self.taille / h)
        nw, nh = int(round(w * echelle)), int(round(h * echelle))
        redim = image.resize((nw, nh), Image.BILINEAR)
        toile = Image.new("RGB", (self.taille, self.taille), (114, 114, 114))
        dx, dy = (self.taille - nw) // 2, (self.taille - nh) // 2
        toile.paste(redim, (dx, dy))
        tenseur = np.asarray(toile, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        return tenseur, echelle, dx, dy

    def predire(self, image: Image.Image, seuil=SEUIL_CONFIANCE_MIN):
        tenseur, echelle, dx, dy = self.pretraiter(image)
        sortie = self.session.run(None, {self.entree: tenseur})[0][0]  # (4 + nc, N)
        sortie = sortie.T
        boites, scores = sortie[:, :4], sortie[:, 4:]
        cls = scores.argmax(1)
        conf = scores.max(1)
        garde = conf >= seuil
        boites, cls, conf = boites[garde], cls[garde], conf[garde]
        if len(boites) == 0:
            return []
        xyxy = np.stack([boites[:, 0] - boites[:, 2] / 2, boites[:, 1] - boites[:, 3] / 2,
                         boites[:, 0] + boites[:, 2] / 2, boites[:, 1] + boites[:, 3] / 2], 1)
        xyxy[:, [0, 2]] = (xyxy[:, [0, 2]] - dx) / echelle
        xyxy[:, [1, 3]] = (xyxy[:, [1, 3]] - dy) / echelle
        w, h = image.size
        xyxy[:, [0, 2]] = xyxy[:, [0, 2]].clip(0, w)
        xyxy[:, [1, 3]] = xyxy[:, [1, 3]].clip(0, h)
        resultats = []
        for c in np.unique(cls):
            idx = np.where(cls == c)[0]
            for i in nms(xyxy[idx], conf[idx], SEUIL_IOU):
                j = idx[i]
                x0, y0, x1, y1 = xyxy[j].tolist()
                resultats.append({
                    "classe": self.classes[int(c)]["nom"], "confiance": float(conf[j]),
                    "boite": [x0 / w, y0 / h, x1 / w, y1 / h],  # coordonnées normalisées
                })
        return sorted(resultats, key=lambda r: -r["confiance"])


def nms(boites, scores, seuil):
    ordre = scores.argsort()[::-1]
    gardes = []
    aires = (boites[:, 2] - boites[:, 0]) * (boites[:, 3] - boites[:, 1])
    while ordre.size:
        i = ordre[0]
        gardes.append(int(i))
        xx0 = np.maximum(boites[i, 0], boites[ordre[1:], 0])
        yy0 = np.maximum(boites[i, 1], boites[ordre[1:], 1])
        xx1 = np.minimum(boites[i, 2], boites[ordre[1:], 2])
        yy1 = np.minimum(boites[i, 3], boites[ordre[1:], 3])
        inter = np.clip(xx1 - xx0, 0, None) * np.clip(yy1 - yy0, 0, None)
        iou = inter / (aires[i] + aires[ordre[1:]] - inter + 1e-9)
        ordre = ordre[1:][iou < seuil]
    return gardes


_detecteur = None
_verrou = threading.Lock()


def obtenir_detecteur():
    """Singleton : le modèle est chargé une seule fois par processus."""
    global _detecteur
    if _detecteur is None:
        with _verrou:
            if _detecteur is None:
                _detecteur = Detecteur()
    return _detecteur


def reinitialiser_detecteur():
    """Utilisé par les tests (et après remplacement des poids)."""
    global _detecteur
    with _verrou:
        _detecteur = None


def informations_modele():
    if not FICHIER_META.exists():
        return None
    try:
        return json.loads(FICHIER_META.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
