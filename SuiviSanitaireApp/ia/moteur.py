"""
MOTEUR D'INFÉRENCE (exécuté par Django) — onnxruntime + numpy + Pillow seulement.

    analyser_photo(fichier)          -> modèle 1 : probabilité de varroa + carte des zones décisives
    predire(vecteur)                 -> modèle 2 : maladie probable + niveau de risque
    expliquer(vecteur, tache, classe)-> pourquoi : effet de chaque indice sur la probabilité

Les modèles sont rechargés automatiquement quand leur fichier change (après `manage.py entrainer_ia`).
Ce module n'importe pas Django.
"""
import json
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from .catalogue import (CARACTERISTIQUES, GROUPES_EXPLICATION, LIBELLES, LIBELLES_GROUPES, MALADIES_CLASSES, NEUTRE,
                        N_CARACTERISTIQUES, RISQUES_CLASSES)

DOSSIER_MODELES = Path(__file__).resolve().parent / "modeles"

TAILLE_PHOTO = 224
COTE_MIN_PHOTO = 64          # en dessous : photo inexploitable
ZONE_INCERTITUDE = 0.12      # |P(varroa) - seuil| < 0.12 -> résultat « incertain »
OCCLUSION_PATCH = 56         # carte des zones décisives : carré gris glissé sur l'image
OCCLUSION_PAS = 28

_verrou = threading.Lock()
_cache = {}                  # nom -> (mtime, session onnxruntime, meta)


class ModeleAbsent(Exception):
    pass


def _charger(nom):
    """Session onnxruntime en cache, rechargée si le fichier .onnx a été remplacé."""
    chemin = DOSSIER_MODELES / f"{nom}.onnx"
    if not chemin.exists():
        raise ModeleAbsent(nom)
    mtime = chemin.stat().st_mtime
    with _verrou:
        en_cache = _cache.get(nom)
        if en_cache and en_cache[0] == mtime:
            return en_cache[1], en_cache[2]
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        session = ort.InferenceSession(str(chemin), sess_options=options, providers=["CPUExecutionProvider"])
        meta = {}
        fichier_meta = DOSSIER_MODELES / ("varroa_meta.json" if nom == "varroa" else "modele2_meta.json")
        if fichier_meta.exists():
            meta = json.loads(fichier_meta.read_text(encoding="utf-8"))
        _cache[nom] = (mtime, session, meta)
        return session, meta


def disponible(nom):
    return (DOSSIER_MODELES / f"{nom}.onnx").exists()


def photo_disponible():
    return disponible("varroa")


def modele2_disponible():
    return disponible("maladie") and disponible("risque")


def meta(nom):
    try:
        return _charger(nom)[1]
    except ModeleAbsent:
        return {}


def _probabilites(session, entrees):
    """Sortie 2D float de la session (le modèle sklearn exporte aussi une sortie 'label')."""
    sorties = session.run(None, entrees)
    for s in sorties:
        if getattr(s, "ndim", 0) == 2 and s.dtype.kind == "f":
            return s
    raise RuntimeError("Sortie de probabilités introuvable dans le modèle ONNX")


# ===========================================================================
# Modèle 1 : photo -> varroa
# ===========================================================================
MOYENNE_IMAGENET = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 3, 1, 1)
ECART_IMAGENET = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 3, 1, 1)


def _preparer(image):
    x = np.asarray(image.resize((TAILLE_PHOTO, TAILLE_PHOTO), Image.BILINEAR), dtype=np.float32) / 255.0
    return x.transpose(2, 0, 1)[None]          # (1, 3, 224, 224), pixels entre 0 et 1


def _entree_modele(x, infos):
    """Adapte les pixels (0-1) au modèle .onnx.
    Version 1 du notebook : le réseau a été entraîné sur des pixels BRUTS (0-1) mais l'export ajoute
    une normalisation ImageNet. On applique ici l'opération inverse pour que le réseau reçoive
    exactement ce qu'il a vu à l'entraînement : (x * écart + moyenne - moyenne) / écart = x.
    Version 2 (notebook corrigé) : la normalisation fait partie de l'entraînement, rien à compenser."""
    if int(infos.get("version_notebook", 1)) < 2:
        x = x * ECART_IMAGENET + MOYENNE_IMAGENET
    return x.astype(np.float32)


def _carte_zones(session, infos, x, p_ref, image_affichage):
    """Carte d'occlusion : on masque tour à tour chaque zone de l'image ; plus la probabilité
    de varroa chute quand une zone est masquée, plus cette zone a compté dans la décision.
    Méthode indépendante du modèle (fonctionne avec n'importe quel .onnx)."""
    positions = list(range(0, TAILLE_PHOTO - OCCLUSION_PATCH + 1, OCCLUSION_PAS))
    lot, coords = [], []
    for y0 in positions:
        for x0 in positions:
            xm = x[0].copy()
            xm[:, y0:y0 + OCCLUSION_PATCH, x0:x0 + OCCLUSION_PATCH] = 0.5
            lot.append(xm)
            coords.append((y0, x0))
    probas = np.concatenate([_probabilites(session, {"image": _entree_modele(np.stack(lot[i:i + 16]), infos)})[:, 1]
                             for i in range(0, len(lot), 16)])
    chaleur = np.zeros((TAILLE_PHOTO, TAILLE_PHOTO), dtype=np.float32)
    compte = np.zeros_like(chaleur)
    for (y0, x0), p in zip(coords, probas):
        chaleur[y0:y0 + OCCLUSION_PATCH, x0:x0 + OCCLUSION_PATCH] += max(p_ref - float(p), 0.0)
        compte[y0:y0 + OCCLUSION_PATCH, x0:x0 + OCCLUSION_PATCH] += 1
    chaleur /= np.maximum(compte, 1)
    if chaleur.max() <= 1e-6:
        return None
    chaleur /= chaleur.max()
    masque = Image.fromarray((chaleur * 255).astype(np.uint8)).resize(image_affichage.size, Image.BILINEAR)
    masque = masque.filter(ImageFilter.GaussianBlur(radius=max(image_affichage.size) / 30))   # lissage des blocs
    alpha = np.asarray(masque, dtype=np.float32) / 255.0
    base = np.asarray(image_affichage, dtype=np.float32)
    rouge = np.array([214, 64, 40], dtype=np.float32)
    fondu = base * (1 - 0.6 * alpha[..., None]) + rouge * (0.6 * alpha[..., None])
    return Image.fromarray(fondu.clip(0, 255).astype(np.uint8))


def analyser_photo(fichier, avec_carte=True):
    """fichier : chemin, objet fichier ou PIL.Image.
    Retourne {statut, proba_varroa, seuil, varroa, carte (PIL.Image|None), message}.
    statut : 'analysee' | 'incertaine' | 'non_exploitable' | 'modele_absent'."""
    try:
        session, infos = _charger("varroa")
    except ModeleAbsent:
        return {"statut": "modele_absent", "proba_varroa": None, "carte": None,
                "message": "Le modèle photo n'est pas encore installé (voir notebooks/1_varroa_photo.ipynb)."}
    try:
        image = fichier if isinstance(fichier, Image.Image) else Image.open(fichier)
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception:
        return {"statut": "non_exploitable", "proba_varroa": None, "carte": None,
                "message": "Le fichier n'a pas pu être lu comme une image."}
    if min(image.size) < COTE_MIN_PHOTO:
        return {"statut": "non_exploitable", "proba_varroa": None, "carte": None,
                "message": f"Photo trop petite ({image.size[0]}×{image.size[1]} px). Prenez une photo rapprochée d'une abeille."}

    seuil = float(infos.get("seuil", 0.5))
    x = _preparer(image)
    p = float(_probabilites(session, {"image": _entree_modele(x, infos)})[0, 1])
    statut = "incertaine" if abs(p - seuil) < ZONE_INCERTITUDE else "analysee"
    carte = None
    if avec_carte and p >= seuil:      # la carte n'a de sens que si du varroa est détecté
        affichage = image.copy()
        affichage.thumbnail((480, 480))
        carte = _carte_zones(session, infos, x, p, affichage)
    message = ("Résultat incertain : reprenez une photo plus nette et rapprochée d'une seule abeille."
               if statut == "incertaine" else
               ("Varroa probablement présent sur l'abeille." if p >= seuil else "Pas de varroa visible sur l'abeille."))
    return {"statut": statut, "proba_varroa": p, "seuil": seuil, "varroa": p >= seuil, "carte": carte, "message": message}


# ===========================================================================
# Modèle 2 : maladie probable + niveau de risque
# ===========================================================================
def _classes(infos, tache, defaut):
    return infos.get("taches", {}).get(tache, {}).get("classes_onnx") or sorted(defaut)


def _probas(tache, X):
    session, infos = _charger(tache)
    classes = _classes(infos, tache, MALADIES_CLASSES if tache == "maladie" else RISQUES_CLASSES)
    return classes, _probabilites(session, {"X": np.atleast_2d(X).astype(np.float32)})


def predire(x):
    """x : vecteur (N_CARACTERISTIQUES,) construit par catalogue.vecteur()."""
    x = np.asarray(x, dtype=np.float32).reshape(1, N_CARACTERISTIQUES)
    cm, pm = _probas("maladie", x)
    cr, pr = _probas("risque", x)
    probas_maladies = {c: float(p) for c, p in zip(cm, pm[0])}
    probas_risque = {c: float(p) for c, p in zip(cr, pr[0])}
    return {
        "probas_maladies": dict(sorted(probas_maladies.items(), key=lambda kv: -kv[1])),
        "maladie": max(probas_maladies, key=probas_maladies.get),
        "probas_risque": {c: probas_risque.get(c, 0.0) for c in RISQUES_CLASSES},
        "risque": max(probas_risque, key=probas_risque.get),
    }


def _logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def expliquer(x, tache, classe, seuil=0.10, maximum=5):
    """Explication locale par perturbation : chaque indice (ou bloc d'indices) est remis à sa valeur
    neutre et on mesure la variation de la probabilité de `classe`, en log-odds (échelle qui reste
    sensible même quand la probabilité est proche de 100 %).
    effet > 0 : l'indice pousse VERS la classe ; effet < 0 : il pousse contre.
    part : poids relatif de l'indice parmi ceux qui poussent vers la classe (somme = 100 %)."""
    x = np.asarray(x, dtype=np.float32).reshape(N_CARACTERISTIQUES)
    idx = {c: i for i, c in enumerate(CARACTERISTIQUES)}
    lot, groupes = [x], []
    for groupe in GROUPES_EXPLICATION:
        xp = x.copy()
        for c in groupe:
            xp[idx[c]] = NEUTRE[c]
        if np.allclose(xp, x):
            continue                                   # indice déjà neutre : il n'apporte rien
        lot.append(xp)
        groupes.append(groupe)
    classes, P = _probas(tache, np.stack(lot))
    j = classes.index(classe)
    L = _logit(P[:, j])
    effets = []
    for k, groupe in enumerate(groupes, start=1):
        effet = float(L[0] - L[k])
        if abs(effet) >= seuil:
            effets.append({"codes": groupe, "libelle": LIBELLES_GROUPES.get(groupe[0], LIBELLES[groupe[0]]),
                           "effet": effet, "valeurs": {c: float(x[idx[c]]) for c in groupe}})
    pour = sorted([e for e in effets if e["effet"] > 0], key=lambda e: -e["effet"])[:maximum]
    contre = sorted([e for e in effets if e["effet"] < 0], key=lambda e: e["effet"])[:3]
    for liste in (pour, contre):
        total = sum(abs(e["effet"]) for e in liste) or 1.0
        for e in liste:
            e["part"] = abs(e["effet"]) / total
    return {"pour": pour, "contre": contre}
