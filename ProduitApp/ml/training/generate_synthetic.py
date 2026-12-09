"""
Étape 2 du pipeline : génération de données SYNTHÉTIQUES annotées.

Pourquoi : aucun dataset Kaggle accessible ne couvre les défauts d'étiquette et de pot
de produits apicoles photographiés de face. Ce générateur produit des photos de pots
vus de côté, avec annotations exactes (format YOLO), en tirant ses paramètres du
formulaire Produit de BeeFlow : catégories (miel, pollen, propolis, gelée royale, cire),
origines florales, unités, quantités et prix affichés sur les étiquettes.

Défauts générés (zones BeeFlow) :
  - étiquette : mal positionnée (inclinée / décalée / tournée), déchirée-décollée, pliée,
                absente (aucune boîte « etiquette » sur un pot : déduit au moment de l'inférence) ;
  - pot       : fissure, salissure / coulure ;
  - couvercle : mal aligné, endommagé (bosse, rayures, rouille).

LIMITE ASSUMÉE : ces images sont procédurales. Les performances mesurées sur l'ensemble
de test synthétique NE garantissent PAS les performances sur de vraies photos. Le rapport
d'inspection en tient compte (résultats « à vérifier »).

Usage :
    python generate_synthetic.py --out /chemin/dataset --n-train 900 --n-val 150 --n-test 150
Chaque ensemble utilise une graine différente : aucune image n'est partagée.
"""
import argparse
import io
import json
import math
import random
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from classes import ID

W, H = 640, 480

# ---------------------------------------------------------------------------
# Données issues du formulaire Produit (ProduitApp/models.py)
# ---------------------------------------------------------------------------
CATEGORIES = ["miel", "pollen", "propolis", "gelee_royale", "cire"]
LIBELLES = {"miel": "MIEL", "pollen": "POLLEN", "propolis": "PROPOLIS",
            "gelee_royale": "GELÉE ROYALE", "cire": "CIRE"}
ORIGINES = ["Thym", "Romarin", "Eucalyptus", "Oranger", "Sidr", "Lavande", "Fleurs sauvages",
            "Châtaignier", "Acacia", "Montagne", "Jujubier", "Tilleul", "Bruyère"]
UNITES = ["g", "kg", "ml", "l", "unité"]
MARQUES = ["BeeFlow", "Rucher du Cap Bon", "Les Abeilles d'Or", "Miellerie Atlas", "Domaine Nahla"]

# Couleurs de contenu (RGB 0..1) par catégorie
CONTENU = {
    "miel": [(0.86, 0.55, 0.10), (0.75, 0.40, 0.05), (0.95, 0.72, 0.25), (0.55, 0.28, 0.05),
             (0.93, 0.82, 0.55)],  # dernier = miel cristallisé
    "pollen": [(0.95, 0.70, 0.15), (0.90, 0.55, 0.12)],
    "propolis": [(0.30, 0.17, 0.07), (0.42, 0.25, 0.10)],
    "gelee_royale": [(0.96, 0.92, 0.80), (0.93, 0.88, 0.72)],
    "cire": [(0.98, 0.85, 0.45), (0.92, 0.78, 0.40)],
}
METAUX = [(0.82, 0.68, 0.30), (0.80, 0.80, 0.82), (0.95, 0.95, 0.94), (0.55, 0.10, 0.12),
          (0.12, 0.12, 0.13), (0.15, 0.30, 0.18), (0.90, 0.75, 0.20)]
PALETTES_ETIQUETTE = [
    ((0.98, 0.95, 0.85), (0.55, 0.30, 0.05)), ((0.45, 0.07, 0.15), (0.98, 0.92, 0.80)),
    ((0.08, 0.10, 0.18), (0.95, 0.75, 0.25)), ((1.0, 1.0, 1.0), (0.15, 0.15, 0.15)),
    ((0.95, 0.78, 0.25), (0.25, 0.12, 0.02)), ((0.20, 0.35, 0.22), (0.97, 0.95, 0.88)),
    ((0.85, 0.92, 0.95), (0.10, 0.25, 0.45)),
]
POLICES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
           "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
           "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/georgiab.ttf", "C:/Windows/Fonts/arial.ttf"]
POLICES = [p for p in POLICES if Path(p).exists()]

PROBAS = {  # probabilités par pot
    "etiquette_absente": 0.12, "etiquette_mal_positionnee": 0.16, "etiquette_dechiree": 0.16,
    "etiquette_pliee": 0.14, "pot_fissure": 0.16, "pot_salissure": 0.16,
    "couvercle_mal_aligne": 0.14, "couvercle_endommage": 0.12,
}


def police(rng, taille):
    taille = max(6, int(taille))
    if POLICES:
        return ImageFont.truetype(rng.choice(POLICES), taille)
    return ImageFont.load_default(size=taille)


def jitter(c, rng, a=0.06):
    return tuple(float(np.clip(v + rng.uniform(-a, a), 0, 1)) for v in c)


# ---------------------------------------------------------------------------
# Arrière-plans
# ---------------------------------------------------------------------------
FONDS_REELS = []   # rempli par --fonds : photos réelles utilisées comme arrière-plans


def fond(rng, nrng):
    if FONDS_REELS and rng.random() < .5:
        photo = rng.choice(FONDS_REELS)
        w, h = photo.size
        ech = rng.uniform(.5, 1.0)
        cw, ch = int(w * ech), int(min(h, w * ech * H / W))
        x, y = rng.randint(0, max(0, w - cw)), rng.randint(0, max(0, h - ch))
        crop = photo.crop((x, y, x + cw, y + ch)).resize((W, H), Image.BILINEAR)
        crop = crop.filter(ImageFilter.GaussianBlur(rng.uniform(0, 3.5)))  # profondeur de champ
        img = np.asarray(crop, dtype=np.float32) / 255.0
        return img.copy(), int(H * rng.uniform(.55, .9))
    img = np.zeros((H, W, 3), np.float32)
    y_table = int(H * rng.uniform(0.55, 0.9))
    mode = rng.choice(["mur_table", "studio", "bois", "uni"])
    yy = np.linspace(0, 1, H)[:, None, None]
    if mode == "studio":
        c1, c2 = np.array(jitter((0.92, 0.92, 0.92), rng, 0.08)), np.array(jitter((0.6, 0.6, 0.62), rng, 0.15))
        img[:] = c1 * (1 - yy) + c2 * yy
    elif mode == "uni":
        img[:] = np.array([rng.uniform(0.2, 0.95) for _ in range(3)])
    else:
        mur = np.array([rng.uniform(0.5, 0.97) for _ in range(3)])
        img[:y_table] = mur * (0.85 + 0.15 * yy[:y_table])
        bois = np.array(rng.choice([(0.55, 0.36, 0.20), (0.72, 0.55, 0.36), (0.35, 0.22, 0.12),
                                    (0.85, 0.80, 0.72), (0.25, 0.25, 0.27)]))
        n = H - y_table
        stries = nrng.normal(0, 1, (n, W // 4 + 1)).astype(np.float32)
        stries = np.array(Image.fromarray(stries).resize((W, n), Image.BILINEAR))
        img[y_table:] = bois * (0.9 + 0.08 * stries[..., None])
        if mode == "bois":
            img[:y_table] = bois * 1.1
    img += nrng.normal(0, 0.015, img.shape).astype(np.float32)
    return np.clip(img, 0, 1), y_table


# ---------------------------------------------------------------------------
# Étiquette plane (sera enroulée sur le cylindre)
# ---------------------------------------------------------------------------
def etiquette_plane(rng, lw, lh, categorie):
    fond_c, texte_c = rng.choice(PALETTES_ETIQUETTE)
    fond_c, texte_c = jitter(fond_c, rng, 0.04), jitter(texte_c, rng, 0.04)
    im = Image.new("RGBA", (lw, lh), tuple(int(v * 255) for v in fond_c) + (255,))
    d = ImageDraw.Draw(im)
    tc = tuple(int(v * 255) for v in texte_c) + (255,)
    # bandeaux / décor
    if rng.random() < 0.6:
        bh = max(2, int(lh * rng.uniform(0.06, 0.14)))
        d.rectangle([0, 0, lw, bh], fill=tc)
        d.rectangle([0, lh - bh, lw, lh], fill=tc)
    if rng.random() < 0.5:
        d.rectangle([3, 3, lw - 4, lh - 4], outline=tc, width=max(1, lh // 60))
    cx = lw // 2
    # logo hexagonal
    if rng.random() < 0.7:
        r = lh * rng.uniform(0.09, 0.15)
        cy = lh * 0.27
        pts = [(cx + r * math.cos(math.pi / 3 * k + math.pi / 6), cy + r * math.sin(math.pi / 3 * k + math.pi / 6)) for k in range(6)]
        d.polygon(pts, outline=tc, width=max(1, int(r / 6)))
    lignes = [
        (rng.choice(MARQUES), 0.08),
        (LIBELLES[categorie], 0.16),
        (rng.choice(ORIGINES) if categorie in ("miel", "pollen") or rng.random() < 0.4 else "", 0.10),
        (f"{rng.choice([125, 250, 300, 500, 750, 1])} {rng.choice(UNITES)}  ·  {rng.uniform(8, 95):.2f} TND", 0.07),
    ]
    y = lh * 0.42
    for texte, taille in lignes:
        if not texte:
            continue
        f = police(rng, lh * taille)
        tw = d.textlength(texte, font=f)
        if tw > lw * 0.9:
            f = police(rng, lh * taille * lw * 0.9 / tw)
            tw = d.textlength(texte, font=f)
        d.text((cx - tw / 2, y), texte, font=f, fill=tc)
        y += lh * taille * 1.25
    return np.asarray(im).astype(np.float32) / 255.0


def dechirer(rng, lab, tag):
    """Trou / déchirure à bord irrégulier depuis un bord de l'étiquette (+ fibres claires)."""
    lh, lw = lab.shape[:2]
    masque = Image.new("L", (lw, lh), 0)
    d = ImageDraw.Draw(masque)
    bord = rng.choice(["haut", "bas", "gauche", "droite", "milieu"])
    taille = rng.uniform(0.25, 0.5)
    if bord == "milieu":
        cx, cy = rng.uniform(0.3, 0.7) * lw, rng.uniform(0.3, 0.7) * lh
        rx, ry = taille * lw * 0.4, taille * lh * 0.6
    else:
        cx = {"gauche": 0, "droite": lw}.get(bord, rng.uniform(0.2, 0.8) * lw)
        cy = {"haut": 0, "bas": lh}.get(bord, rng.uniform(0.2, 0.8) * lh)
        rx, ry = taille * lw * 0.45, taille * lh * 0.9
    pts = []
    for k in range(28):
        a = 2 * math.pi * k / 28
        f = rng.uniform(0.55, 1.15)
        pts.append((cx + rx * f * math.cos(a), cy + ry * f * math.sin(a)))
    d.polygon(pts, fill=255)
    m = np.asarray(masque) > 0
    fibres = np.asarray(masque.filter(ImageFilter.MaxFilter(5))) > 0
    bordure = fibres & ~m
    lab[m, 3] = 0
    lab[bordure, :3] = 0.97 * lab[bordure, :3] * 0.2 + 0.8 * 0.97  # papier clair arraché
    tag[fibres] = 2
    return m.any()


def plier(rng, lab, tag):
    """Coin replié : le coin d'origine disparaît, son symétrique montre le dos du papier."""
    lh, lw = lab.shape[:2]
    coin = rng.choice([(0, 0), (lw, 0), (0, lh), (lw, lh)])
    a, b = rng.uniform(0.25, 0.5) * lw, rng.uniform(0.3, 0.7) * lh
    p1 = (abs(coin[0] - a), coin[1])
    p2 = (coin[0], abs(coin[1] - b))
    yy, xx = np.mgrid[0:lh, 0:lw]
    # côté de la ligne de pli où se trouve le coin
    def cote(x, y):
        return (p2[0] - p1[0]) * (y - p1[1]) - (p2[1] - p1[1]) * (x - p1[0])
    s_coin = np.sign(cote(*coin))
    zone = np.sign(cote(xx, yy)) == s_coin
    # symétrique de chaque pixel par rapport à la droite p1p2
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    n2 = dx * dx + dy * dy
    t = ((xx - p1[0]) * dx + (yy - p1[1]) * dy) / n2
    px, py = p1[0] + t * dx, p1[1] + t * dy
    sx, sy = 2 * px - xx, 2 * py - yy
    # pixels dont le symétrique est dans le coin -> rabat visible (dos du papier)
    sxi, syi = np.clip(sx.astype(int), 0, lw - 1), np.clip(sy.astype(int), 0, lh - 1)
    rabat = (~zone) & zone[syi, sxi] & (sx >= 0) & (sx < lw) & (sy >= 0) & (sy < lh)
    lab[zone, 3] = 0
    dos = np.array(jitter((0.93, 0.92, 0.88), rng, 0.04))
    dist = np.abs(cote(xx, yy)) / math.sqrt(n2)
    ombre = np.clip(dist / (0.15 * max(lw, lh)), 0, 1)
    lab[rabat, :3] = dos * (0.78 + 0.22 * ombre[rabat])[:, None]
    lab[rabat, 3] = 1
    tag[zone | rabat] = 3
    return True


# ---------------------------------------------------------------------------
# Couvercle (patch RGBA rendu à part, éventuellement tourné)
# ---------------------------------------------------------------------------
def couvercle(rng, nrng, lw, lh, endommage):
    e = max(4, int(lw * rng.uniform(0.10, 0.22)))  # hauteur de l'ellipse du dessus
    tissu = rng.random() < 0.18
    jupe = int(lh * 0.5) if tissu else 0
    ph = e + lh + e // 2 + jupe + 2
    patch = np.zeros((ph, lw, 4), np.float32)
    xx = np.arange(lw)
    u = (xx - (lw - 1) / 2) / ((lw - 1) / 2)
    s = np.sqrt(np.clip(1 - u ** 2, 0, 1))
    theta = np.arcsin(np.clip(u, -1, 1))
    metal = np.array(jitter(rng.choice(METAUX), rng, 0.05))
    stries = 1 + 0.06 * np.sin(theta * rng.choice([30, 48, 70])) * (rng.random() < 0.7)
    yy = np.arange(ph)[:, None]
    haut_front = e / 2 + (e / 2) * s
    cyl = (yy >= haut_front) & (yy < haut_front + lh + jupe * 0.0)
    dessus = (yy >= e / 2 - (e / 2) * s) & (yy < haut_front)
    ombrage = (0.45 + 0.55 * np.cos(theta)) * stries
    spec = 0.6 * np.exp(-((u + 0.45) / 0.10) ** 2)
    col_cyl = metal * ombrage[:, None] + spec[:, None]
    col_dessus = metal * 1.12 + 0.05
    if tissu:  # couvre-pot en vichy (rouge/blanc ou vert/blanc)
        c1 = np.array(rng.choice([(0.70, 0.08, 0.10), (0.15, 0.45, 0.20), (0.15, 0.25, 0.55)]))
        car = max(3, lw // 12)
        damier = (((xx // car) % 2)[None, :] + ((np.arange(ph) // car) % 2)[:, None]) % 2
        tex = np.where(damier[..., None] == 1, c1, np.array([0.95, 0.94, 0.92]))
        bord_jupe = haut_front + lh + jupe * (0.6 + 0.4 * np.abs(np.sin(xx / max(3, lw / 9) * math.pi)))
        cyl = (yy >= haut_front) & (yy < bord_jupe)
        img_cyl = tex * (0.5 + 0.5 * np.cos(theta))[None, :, None]
        patch[..., :3] = np.where(cyl[..., None], img_cyl, patch[..., :3])
        patch[..., :3] = np.where(dessus[..., None], tex * 1.05, patch[..., :3])
    else:
        patch[..., :3] = np.where(cyl[..., None], np.broadcast_to(col_cyl, (ph, lw, 3)), patch[..., :3])
        r = np.sqrt(u[None, :] ** 2 + ((yy - e / 2) / (e / 2 + 1e-6)) ** 2)
        dessus_c = col_dessus * (1 - 0.15 * r[..., None]) + 0.12 * (np.abs(r - 0.82) < 0.06)[..., None]
        patch[..., :3] = np.where(dessus[..., None], dessus_c, patch[..., :3])
    patch[..., 3] = (cyl | dessus).astype(np.float32)
    if endommage:
        hh, ww = np.mgrid[0:ph, 0:lw]
        for _ in range(rng.randint(1, 3)):
            kind = rng.choice(["bosse", "rayures", "rouille"])
            cx, cy = rng.uniform(0.2, 0.8) * lw, rng.uniform(0.25, 0.85) * ph
            if kind == "bosse":
                rx, ry = rng.uniform(0.08, 0.22) * lw, rng.uniform(0.15, 0.35) * ph
                dd = ((ww - cx) / rx) ** 2 + ((hh - cy) / ry) ** 2
                bosse = np.clip(1 - dd, 0, 1)
                patch[..., :3] *= (1 - 0.55 * bosse)[..., None]
                arc = np.clip(1 - np.abs(dd - 1) * 4, 0, 1) * (ww < cx)
                patch[..., :3] += 0.35 * arc[..., None]
            elif kind == "rayures":
                im = Image.new("L", (lw, ph), 0)
                d = ImageDraw.Draw(im)
                for _ in range(rng.randint(3, 8)):
                    x0, y0 = rng.uniform(0, lw), rng.uniform(0, ph)
                    d.line([x0, y0, x0 + rng.uniform(-0.4, 0.4) * lw, y0 + rng.uniform(-0.3, 0.3) * ph], fill=255, width=1)
                m = np.asarray(im)[..., None] / 255.0
                patch[..., :3] = patch[..., :3] * (1 - 0.6 * m) + 0.95 * 0.6 * m
            else:
                bruit = nrng.random((ph, lw))
                dd = ((ww - cx) / (0.15 * lw)) ** 2 + ((hh - cy) / (0.3 * ph)) ** 2
                rouille = (bruit > 0.55) & (dd < 1)
                patch[rouille, :3] = np.array([0.45, 0.22, 0.08]) * rng.uniform(0.7, 1.1)
    patch[..., :3] = np.clip(patch[..., :3], 0, 1)
    return patch


# ---------------------------------------------------------------------------
# Un pot complet
# ---------------------------------------------------------------------------
def dessiner_pot(img, rng, nrng, cx, base, R, defauts, categorie, annots):
    corps_h = int(R * 2 * rng.uniform(0.9, 1.6))
    forme = rng.choice(["droit", "droit", "bombe", "evase", "hexa"])
    Rn = R * rng.uniform(0.72, 0.92)  # col
    epaule = rng.uniform(0.08, 0.2)
    col_h = max(3, int(R * 0.12))
    top = base - corps_h
    ys = np.arange(top, base)
    t = (ys - top) / corps_h
    r = np.full_like(t, R, dtype=np.float32)
    if forme == "bombe":
        r = R * (0.9 + 0.1 * np.sin(np.pi * t))
    elif forme == "evase":
        r = R * (0.9 + 0.1 * t)
    sh = t < epaule
    r[sh] = Rn + (r[sh] - Rn) * np.sin(np.pi / 2 * t[sh] / epaule)
    fond_arr = t > 0.96
    r[fond_arr] *= np.sqrt(np.clip(1 - ((t[fond_arr] - 0.96) / 0.04) ** 2, 0.2, 1))

    x0, x1 = int(cx - R - 2), int(cx + R + 2)
    if x0 < 0 or x1 >= W or top - R < 0:
        return False
    X = np.arange(x0, x1)[None, :]
    Y = ys[:, None]
    u = (X - cx) / r[:, None]
    dedans = np.abs(u) <= 1
    theta = np.arcsin(np.clip(u, -1, 1))
    cosu = np.cos(theta)
    if forme == "hexa":
        cosu = np.cos(np.round(theta / (np.pi / 3)) * (np.pi / 3)) * 0.85 + 0.15 * cosu

    # ombre portée
    om = Image.new("L", (W, H), 0)
    ImageDraw.Draw(om).ellipse([cx - R * 1.3, base - R * 0.18, cx + R * 1.5, base + R * 0.18], fill=int(255 * rng.uniform(0.3, 0.6)))
    om = np.asarray(om.filter(ImageFilter.GaussianBlur(R * 0.15))) / 255.0
    img *= (1 - om[..., None])

    region = img[top:base, x0:x1]
    fond_local = region.copy()
    niveau = rng.uniform(0.05, 0.3) if categorie != "cire" else rng.uniform(0.1, 0.4)
    plein = (t[:, None] > niveau) & dedans
    vide = (t[:, None] <= niveau) & dedans
    base_c = np.array(jitter(rng.choice(CONTENU[categorie]), rng, 0.05))
    tex = 1.0
    if categorie in ("pollen", "cire"):
        grains = nrng.random((corps_h, x1 - x0))
        tex = (0.8 + 0.35 * (grains > 0.5) * grains)[..., None]
    contenu = base_c * (0.45 + 0.6 * cosu[..., None]) * tex
    contenu = contenu * (1 - 0.25 * t[:, None, None])
    region[plein] = contenu[plein]
    verre = fond_local * 0.85 + np.array([0.06, 0.07, 0.07])
    region[vide] = verre[vide]
    # bord de verre + reflets
    bord = (np.abs(u) > 0.9) & dedans
    region[bord] = region[bord] * 0.7 + 0.25
    spec = 0.55 * np.exp(-((u + 0.55) / 0.07) ** 2) + 0.2 * np.exp(-((u - 0.62) / 0.04) ** 2)
    region += (spec * dedans)[..., None]
    region[(t[:, None] > 0.96) & dedans] *= 0.75

    # col (filetage)
    col_top = top - col_h
    region_col = img[col_top:top, int(cx - Rn):int(cx + Rn)]
    if region_col.size:
        uc = (np.arange(region_col.shape[1]) - Rn) / Rn
        region_col[:] = region_col * 0.8 + 0.1 + 0.25 * np.exp(-((uc + 0.5) / 0.1) ** 2)[None, :, None]
        region_col[::3] *= 0.85

    # --- étiquette ---
    etiq_box = None
    if "etiquette_absente" not in defauts:
        ly0 = top + int(corps_h * rng.uniform(0.25, 0.4))
        ly1 = base - int(corps_h * rng.uniform(0.08, 0.2))
        T = rng.uniform(0.9, 1.45)
        lw = max(20, int(2 * T * R))
        lh = max(16, ly1 - ly0)
        lab = etiquette_plane(rng, lw, lh, categorie)
        tag = np.ones(lab.shape[:2], np.uint8)
        pente, decalage_az, decalage_y = 0.0, 0.0, 0
        mal = "etiquette_mal_positionnee" in defauts
        if mal:
            choix = rng.choice(["incline", "incline", "tourne", "vertical"])
            if choix == "incline":
                pente = rng.choice([-1, 1]) * rng.uniform(0.12, 0.35)
            elif choix == "tourne":
                decalage_az = rng.choice([-1, 1]) * rng.uniform(0.45, 0.8)
            else:
                decalage_y = int(rng.choice([-1, 1]) * corps_h * rng.uniform(0.12, 0.2))
                pente = rng.uniform(-0.08, 0.08)
        if "etiquette_dechiree" in defauts:
            dechirer(rng, lab, tag)
        if "etiquette_pliee" in defauts:
            plier(rng, lab, tag)
        s = (theta - decalage_az + T) / (2 * T)
        ly = Y - (ly0 + decalage_y) - pente * (theta - decalage_az) * R
        ok = dedans & (s >= 0) & (s < 1) & (ly >= 0) & (ly < lh)
        lx = np.clip((s * lw).astype(int), 0, lw - 1)
        lyi = np.clip(ly.astype(int), 0, lh - 1)
        echant = lab[lyi, lx]
        tags = np.where(ok, tag[lyi, lx], 0)
        alpha = echant[..., 3] * ok
        coul = echant[..., :3] * (0.55 + 0.5 * cosu[..., None]) + 0.35 * spec[..., None]
        region[:] = region * (1 - alpha[..., None]) + coul * alpha[..., None]
        yy_, xx_ = np.nonzero(alpha > 0.5)
        if len(yy_) > 30:
            etiq_box = (x0 + xx_.min(), top + yy_.min(), x0 + xx_.max(), top + yy_.max())
            annots.append((ID["etiquette_mal_positionnee"] if mal else ID["etiquette"], *etiq_box))
        for code, nom in ((2, "etiquette_dechiree"), (3, "etiquette_pliee")):
            yy_, xx_ = np.nonzero(tags == code)
            if len(yy_) > 20:
                annots.append((ID[nom], x0 + xx_.min(), top + yy_.min(), x0 + xx_.max(), top + yy_.max()))

    # --- fissure ---
    if "pot_fissure" in defauts:
        calque = Image.new("L", (x1 - x0, corps_h), 0)
        d = ImageDraw.Draw(calque)
        px, py = rng.uniform(0.25, 0.75) * (x1 - x0), rng.uniform(0.15, 0.85) * corps_h
        ang = rng.uniform(0, 2 * math.pi)
        for _ in range(rng.randint(1, 3)):
            x, y, a = px, py, ang + rng.uniform(-1, 1)
            for _ in range(rng.randint(6, 18)):
                a += rng.uniform(-0.6, 0.6)
                pas = rng.uniform(3, 9) * R / 80
                nx, ny = x + pas * math.cos(a), y + pas * math.sin(a)
                d.line([x, y, nx, ny], fill=255, width=rng.choice([1, 1, 2]))
                x, y = nx, ny
        m = (np.asarray(calque) / 255.0) * dedans
        clair = np.roll(m, 1, axis=1)
        region[:] = region * (1 - 0.6 * m[..., None]) + 0.05 * m[..., None]
        region[:] = region * (1 - 0.7 * clair[..., None]) + 0.95 * 0.7 * clair[..., None]
        yy_, xx_ = np.nonzero((m + clair) > 0.3)
        if len(yy_) > 8:
            annots.append((ID["pot_fissure"], x0 + xx_.min() - 2, top + yy_.min() - 2, x0 + xx_.max() + 2, top + yy_.max() + 2))

    # --- salissure / coulure ---
    if "pot_salissure" in defauts:
        calque = Image.new("L", (x1 - x0, corps_h), 0)
        d = ImageDraw.Draw(calque)
        kind = rng.choice(["coulure", "taches", "poussiere"])
        if kind == "coulure":
            x = rng.uniform(0.2, 0.8) * (x1 - x0)
            longueur = rng.uniform(0.25, 0.7) * corps_h
            largeur = rng.uniform(0.04, 0.09) * R * 2
            d.line([x, 0, x + rng.uniform(-3, 3), longueur], fill=230, width=int(largeur))
            d.ellipse([x - largeur * 0.8, longueur - largeur * 0.8, x + largeur * 0.8, longueur + largeur * 0.8], fill=230)
            couleur = np.array(jitter((0.72, 0.42, 0.06), rng, 0.08))
        elif kind == "taches":
            cx_, cy_ = rng.uniform(0.25, 0.75) * (x1 - x0), rng.uniform(0.2, 0.8) * corps_h
            for _ in range(rng.randint(3, 7)):
                rr = rng.uniform(0.05, 0.14) * R * 2
                ox, oy = rng.uniform(-1, 1) * rr * 1.5, rng.uniform(-1, 1) * rr * 1.5
                d.ellipse([cx_ + ox - rr, cy_ + oy - rr, cx_ + ox + rr, cy_ + oy + rr], fill=int(rng.uniform(120, 200)))
            calque = calque.filter(ImageFilter.GaussianBlur(2))
            couleur = np.array(jitter(rng.choice([(0.45, 0.40, 0.35), (0.30, 0.22, 0.12), (0.6, 0.6, 0.6)]), rng, 0.05))
        else:
            cx_, cy_ = rng.uniform(0.25, 0.75) * (x1 - x0), rng.uniform(0.2, 0.8) * corps_h
            for _ in range(rng.randint(25, 60)):
                ox, oy = nrng.normal(0, R * 0.25), nrng.normal(0, R * 0.25)
                rr = rng.uniform(0.6, 2.2)
                d.ellipse([cx_ + ox - rr, cy_ + oy - rr, cx_ + ox + rr, cy_ + oy + rr], fill=220)
            couleur = np.array(jitter((0.25, 0.22, 0.18), rng, 0.05))
        m = (np.asarray(calque) / 255.0) * dedans
        region[:] = region * (1 - m[..., None]) + couleur * (0.8 + 0.3 * cosu[..., None]) * m[..., None]
        yy_, xx_ = np.nonzero(m > 0.25)
        if len(yy_) > 8:
            annots.append((ID["pot_salissure"], x0 + xx_.min() - 1, top + yy_.min() - 1, x0 + xx_.max() + 1, top + yy_.max() + 1))

    # --- couvercle ---
    lid_w = int(Rn * 2 * rng.uniform(1.04, 1.16))
    lid_h = max(6, int(R * rng.uniform(0.3, 0.6)))
    endommage = "couvercle_endommage" in defauts
    patch = couvercle(rng, nrng, lid_w, lid_h, endommage)
    pil = Image.fromarray((np.clip(patch, 0, 1) * 255).astype(np.uint8), "RGBA")
    mal_aligne = "couvercle_mal_aligne" in defauts
    dx, dy = 0, 0
    if mal_aligne:
        pil = pil.rotate(rng.choice([-1, 1]) * rng.uniform(7, 20), resample=Image.BICUBIC, expand=True)
        dx = int(rng.uniform(-0.15, 0.15) * R)
        dy = -int(rng.uniform(0.05, 0.2) * lid_h)
    pw, ph = pil.size
    e_lid = int(lid_w * 0.16)
    px = int(cx - pw / 2) + dx
    py = col_top - ph + e_lid + int(col_h * 0.8) + dy
    fond_pil = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
    fond_pil.alpha_composite if False else None
    base_rgba = fond_pil.convert("RGBA")
    base_rgba.alpha_composite(pil, (max(0, px), max(0, py)), (max(0, -px), max(0, -py)))
    img[:] = np.asarray(base_rgba.convert("RGB")).astype(np.float32) / 255.0
    a = np.asarray(pil)[..., 3]
    yy_, xx_ = np.nonzero(a > 128)
    lid_box = (px + xx_.min(), py + yy_.min(), px + xx_.max(), py + yy_.max())
    cls_lid = ID["couvercle_mal_aligne"] if mal_aligne else (ID["couvercle_endommage"] if endommage else ID["couvercle_intact"])
    annots.append((cls_lid, *lid_box))
    annots.append((ID["pot"], min(x0, lid_box[0]), min(lid_box[1], col_top), max(x1, lid_box[2]), base))
    return True


def post_traitement(img, rng, nrng):
    # éclairage, température de couleur, bruit capteur, flou, compression JPEG
    gx = np.linspace(-1, 1, W)[None, :, None] * rng.uniform(-0.15, 0.15)
    gy = np.linspace(-1, 1, H)[:, None, None] * rng.uniform(-0.15, 0.15)
    img = img * (1 + gx + gy) * np.array([rng.uniform(0.9, 1.1) for _ in range(3)])
    img = img * rng.uniform(0.75, 1.2)
    img += nrng.normal(0, rng.uniform(0.005, 0.03), img.shape)
    pil = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
    if rng.random() < 0.5:
        pil = pil.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 1.4)))
    buf = io.BytesIO()
    pil.save(buf, "JPEG", quality=rng.randint(55, 95))
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def generer_image(graine):
    rng = random.Random(graine)
    nrng = np.random.default_rng(graine)
    img, y_table = fond(rng, nrng)
    annots, defauts_tires = [], Counter()
    if rng.random() < 0.05:  # image négative (aucun pot)
        return post_traitement(img, rng, nrng), annots, defauts_tires
    n = rng.choice([1, 1, 1, 2, 2, 3])
    largeur_dispo = W / n
    for i in range(n):
        R = rng.uniform(0.18, 0.36) * largeur_dispo if n > 1 else rng.uniform(45, 115)
        cx = largeur_dispo * (i + 0.5) + rng.uniform(-0.1, 0.1) * largeur_dispo
        base = min(H - 5, int(y_table + rng.uniform(0.02, 0.1) * H)) if n > 1 else int(rng.uniform(0.72, 0.97) * H)
        defauts = {k for k, p in PROBAS.items() if rng.random() < p}
        if "etiquette_absente" in defauts:
            defauts -= {"etiquette_mal_positionnee", "etiquette_dechiree", "etiquette_pliee"}
        if "couvercle_mal_aligne" in defauts:
            defauts.discard("couvercle_endommage")
        if dessiner_pot(img, rng, nrng, cx, base, R, defauts, rng.choice(CATEGORIES), annots):
            defauts_tires.update(defauts)
    return post_traitement(img, rng, nrng), annots, defauts_tires


def ecrire(out, split, idx, image, annots):
    nom = f"synth_{split}_{idx:05d}"
    (out / "images" / split).mkdir(parents=True, exist_ok=True)
    (out / "labels" / split).mkdir(parents=True, exist_ok=True)
    image.save(out / "images" / split / f"{nom}.jpg", quality=92)
    with open(out / "labels" / split / f"{nom}.txt", "w") as f:
        for cls, a, b, c, d in annots:
            a, c = max(0, a), min(W - 1, c)
            b, d = max(0, b), min(H - 1, d)
            if c - a < 3 or d - b < 3:
                continue
            f.write(f"{cls} {(a + c) / 2 / W:.6f} {(b + d) / 2 / H:.6f} {(c - a) / W:.6f} {(d - b) / H:.6f}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--n-train", type=int, default=900)
    ap.add_argument("--n-val", type=int, default=150)
    ap.add_argument("--n-test", type=int, default=150)
    ap.add_argument("--fonds", type=Path, help="dossier de photos réelles (arrière-plans), réparti par ensemble")
    args = ap.parse_args()
    fonds_par_split = {"train": [], "val": [], "test": []}
    if args.fonds:
        stats_neg = json.loads((args.out / "stats_negatifs.json").read_text())
        for split in fonds_par_split:  # mêmes photos sources que les négatifs du même ensemble : pas de fuite
            for nom in stats_neg[split]["photos_sources"]:
                im = Image.open(args.fonds / nom).convert("RGB")
                if im.height > 4 * im.width:
                    im = im.crop((0, 0, im.width, im.width))
                fonds_par_split[split].append(im)
    graines = {"train": 1_000_000, "val": 2_000_000, "test": 3_000_000}
    stats = {}
    for split, n in (("train", args.n_train), ("val", args.n_val), ("test", args.n_test)):
        FONDS_REELS[:] = fonds_par_split[split]
        compte = Counter()
        for i in range(n):
            image, annots, _ = generer_image(graines[split] + i)
            ecrire(args.out, split, i, image, annots)
            compte.update(a[0] for a in annots)
        stats[split] = {"images": n, "boites_par_classe": {str(k): v for k, v in sorted(compte.items())}}
        print(split, stats[split], flush=True)
    (args.out / "stats_synthetique.json").write_text(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
