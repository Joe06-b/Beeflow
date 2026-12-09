"""
Inspecteur qualité IA BeeFlow : validation de l'image et construction du rapport.

Le rapport ne contient QUE ce que le modèle a réellement détecté (plus deux contrôles
explicites et signalés comme tels : qualité de l'image, étiquette absente déduite).
États globaux :
  - "conforme"         (vert)   : aucun défaut détecté dans les catégories connues
  - "a_verifier"       (orange) : anomalie à vérifier
  - "defaut"           (rouge)  : défaut détecté (classes apprises sur données réelles uniquement)
  - "incertain"        (orange) : détections trop faibles pour conclure
  - "non_exploitable"  (gris)   : image inutilisable ou aucun contenant reconnu
Ce rapport est indicatif et ne constitue pas une certification de sécurité alimentaire.
"""
from io import BytesIO

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

TAILLE_MAX_OCTETS = 8 * 1024 * 1024
DIMENSION_MIN = 96
DIMENSION_MAX = 8000
FORMATS_AUTORISES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")

AVERTISSEMENT = ("Analyse visuelle indicative réalisée par un modèle de Deep Learning. "
                 "Elle ne constitue pas une certification de sécurité alimentaire ni un contrôle qualité réglementaire.")

GRAVITE = {  # gravité estimée selon le type de défaut
    "couvercle_endommage": "elevee", "pot_fissure": "elevee", "couvercle_mal_aligne": "moyenne",
    "etiquette_mal_positionnee": "moyenne", "etiquette_dechiree": "moyenne", "etiquette_pliee": "faible",
    "pot_salissure": "faible", "etiquette_absente": "moyenne",
}
EXPLICATIONS = {
    "couvercle_endommage": ("Le couvercle présente des marques compatibles avec une déformation, une bosse ou des rayures.",
                            "Écarter le pot et vérifier l'étanchéité de la fermeture avant mise en vente."),
    "couvercle_mal_aligne": ("Le couvercle semble incliné ou décalé par rapport au col du pot.",
                             "Revisser le couvercle et contrôler que la fermeture est complète."),
    "pot_fissure": ("Des lignes compatibles avec une fissure du verre ont été repérées.",
                    "Inspecter le pot à la main sous une lumière rasante ; ne pas commercialiser en cas de doute."),
    "pot_salissure": ("Des traces, coulures ou poussières semblent présentes sur le contenant.",
                      "Nettoyer l'extérieur du pot avant étiquetage ou expédition."),
    "etiquette_mal_positionnee": ("L'étiquette paraît inclinée, décalée ou tournée.",
                                  "Repositionner l'étiquette, ou ajuster l'étiqueteuse."),
    "etiquette_dechiree": ("L'étiquette semble déchirée ou partiellement décollée.",
                           "Remplacer l'étiquette : les mentions obligatoires doivent rester lisibles."),
    "etiquette_pliee": ("Un pli ou un coin replié de l'étiquette a été repéré.",
                        "Lisser ou remplacer l'étiquette."),
    "etiquette_absente": ("Un pot a été reconnu sans qu'aucune étiquette ne soit détectée sur sa face visible.",
                          "Vérifier les autres faces du pot ; un produit mis en vente doit être étiqueté."),
}
LIBELLE_ZONE = {"pot": "Pot", "couvercle": "Couvercle", "etiquette": "Étiquette"}


class ImageInvalide(Exception):
    pass


def charger_image(fichier):
    """Valide (extension, taille, format réel, dimensions) et retourne une image RGB orientée."""
    nom = (getattr(fichier, "name", "") or "").lower()
    if not nom.endswith(EXTENSIONS):
        raise ImageInvalide("Format non pris en charge. Utilisez une photo JPG, PNG ou WEBP.")
    if fichier.size > TAILLE_MAX_OCTETS:
        raise ImageInvalide("Image trop lourde (8 Mo maximum).")
    contenu = fichier.read()
    try:
        with Image.open(BytesIO(contenu)) as test:
            test.verify()
        image = Image.open(BytesIO(contenu))
        if image.format not in FORMATS_AUTORISES:
            raise ImageInvalide("Le contenu du fichier n'est pas une image JPG, PNG ou WEBP valide.")
        image = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ImageInvalide("Le fichier est corrompu ou n'est pas une image.") from exc
    w, h = image.size
    if min(w, h) < DIMENSION_MIN:
        raise ImageInvalide(f"Image trop petite ({w}×{h}). Minimum : {DIMENSION_MIN} px de côté.")
    if max(w, h) > DIMENSION_MAX:
        raise ImageInvalide(f"Image trop grande ({w}×{h}). Maximum : {DIMENSION_MAX} px de côté.")
    return image


def qualite_image(image):
    """Contrôles objectifs de qualité (luminosité, contraste, netteté) sur une version réduite."""
    petit = image.convert("L")
    petit.thumbnail((512, 512))
    g = np.asarray(petit, dtype=np.float32)
    lum, ecart = float(g.mean()), float(g.std())
    lap = g[1:-1, 1:-1] * -4 + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
    nettete = float(lap.var())
    problemes, avertissements = [], []   # problèmes : bloquants ; avertissements : analyse conservée
    if lum < 30:
        problemes.append("image trop sombre")
    if lum > 240:
        problemes.append("image surexposée")
    if ecart < 12:
        problemes.append("contraste insuffisant")
    if nettete < 6:
        problemes.append("image floue")
    elif nettete < 15:  # gros plans d'objets lisses : netteté mesurée faible mais image exploitable
        avertissements.append("netteté faible : résultat à confirmer")
    return {"luminosite": round(lum, 1), "contraste": round(ecart, 1), "nettete": round(nettete, 1),
            "problemes": problemes, "avertissements": avertissements, "exploitable": not problemes}


def _iou_contenu(petite, grande):
    """Part de la boîte `petite` contenue dans `grande`."""
    x0, y0 = max(petite[0], grande[0]), max(petite[1], grande[1])
    x1, y1 = min(petite[2], grande[2]), min(petite[3], grande[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    aire = max(1e-9, (petite[2] - petite[0]) * (petite[3] - petite[1]))
    return inter / aire


def dans_domaine_reel(boite, dimensions, domaine):
    """Le cadre ressemble-t-il aux couvercles réels appris (vus de dessus) ?
    Bornes issues des percentiles 1-99 du jeu d'entraînement réel, avec 15 % de tolérance."""
    if not domaine:
        return True
    w, h = dimensions
    bw, bh = (boite[2] - boite[0]) * w, (boite[3] - boite[1]) * h
    if bw <= 0 or bh <= 0:
        return False
    aspect, aire = bw / bh, (boite[2] - boite[0]) * (boite[3] - boite[1])
    (a0, a1), (s0, s1) = domaine["aspect"], domaine["aire"]
    return a0 / 1.15 <= aspect <= a1 * 1.15 and s0 / 1.15 <= aire <= s1 * 1.15


def construire_rapport(detections, meta, qualite, dimensions):
    classes = {c["nom"]: c for c in meta["classes"]}
    domaine = meta.get("domaine_reel")
    anomalies, elements, incertaines = [], [], []

    for d in detections:
        c = classes.get(d["classe"])
        if not c or not c.get("actif", True):  # classe désactivée (performance de test insuffisante)
            continue
        hors_domaine = c["source"] == "reel" and not dans_domaine_reel(d["boite"], dimensions, domaine)
        if hors_domaine:  # la garantie « appris sur photos réelles » ne s'applique plus
            c = {**c, "source": "hors_domaine"}
        seuil = float(c.get("seuil", 0.4))
        entree = {
            "classe": c["nom"], "libelle": c["libelle"], "zone": c["zone"], "zone_libelle": LIBELLE_ZONE[c["zone"]],
            "confiance": round(d["confiance"], 3), "boite": [round(v, 4) for v in d["boite"]],
            "source": c["source"], "seuil": seuil,
        }
        if d["confiance"] < seuil:
            if c["defaut"]:
                incertaines.append(entree)
            continue
        if not c["defaut"]:
            elements.append(entree)
            continue
        explication, recommandation = EXPLICATIONS[c["nom"]]
        # Seules les classes apprises sur photos réelles peuvent produire un « défaut » (rouge).
        niveau = "rouge" if (c["source"] == "reel" and d["confiance"] >= max(seuil, 0.5)) else "orange"
        if c["source"] == "hors_domaine":
            explication += (" (Cadre hors du domaine appris sur photos réelles, couvercles vus de dessus : "
                            "résultat à confirmer visuellement.)")
        elif c["source"] != "reel":
            explication += " (Catégorie apprise sur données synthétiques : résultat à confirmer visuellement.)"
        anomalies.append({**entree, "gravite": GRAVITE[c["nom"]], "niveau": niveau,
                          "explication": explication, "recommandation": recommandation})

    # Étiquette absente : déduite (pot reconnu sans aucune étiquette dans sa boîte)
    pots = [e for e in elements if e["classe"] == "pot"]
    etiquettes = [e["boite"] for e in elements + anomalies + incertaines if e["zone"] == "etiquette"]
    for p in pots:
        if p["confiance"] >= 0.5 and not any(_iou_contenu(b, p["boite"]) > 0.5 for b in etiquettes):
            explication, recommandation = EXPLICATIONS["etiquette_absente"]
            anomalies.append({
                "classe": "etiquette_absente", "libelle": "Étiquette absente ou non visible", "zone": "etiquette",
                "zone_libelle": "Étiquette", "confiance": p["confiance"], "boite": p["boite"], "source": "deduction",
                "gravite": GRAVITE["etiquette_absente"], "niveau": "orange",
                "explication": explication + " (Déduction : aucune boîte « étiquette » dans la zone du pot.)",
                "recommandation": recommandation,
            })

    contenants = [e for e in elements + anomalies if e["classe"] in ("pot", "couvercle_intact", "couvercle_endommage", "couvercle_mal_aligne")]
    zones = {z: ("inspectee" if any(e["zone"] == z for e in elements + anomalies) else "non_visible")
             for z in ("pot", "couvercle", "etiquette")}

    if not qualite["exploitable"]:
        statut, titre = "non_exploitable", "Image non exploitable"
        resume = "La photo ne permet pas une analyse fiable : " + ", ".join(qualite["problemes"]) + "."
    elif not contenants and not anomalies:
        if incertaines:
            statut, titre = "incertain", "Résultat incertain"
            resume = "Des indices faibles ont été relevés mais aucun contenant n'est reconnu avec assez de confiance."
        else:
            statut, titre = "non_exploitable", "Aucun contenant reconnu"
            resume = "Le modèle ne reconnaît ni pot ni couvercle. Photographiez le produit de face ou de dessus, bien cadré."
    elif any(a["niveau"] == "rouge" for a in anomalies):
        statut, titre = "defaut", "Défaut détecté"
        resume = f"{len(anomalies)} anomalie{'s' if len(anomalies) > 1 else ''} relevée{'s' if len(anomalies) > 1 else ''}, dont au moins un défaut confirmé par le modèle."
    elif anomalies:
        statut, titre = "a_verifier", "Anomalie à vérifier"
        resume = f"{len(anomalies)} anomalie{'s' if len(anomalies) > 1 else ''} à vérifier visuellement."
    elif incertaines:
        statut, titre = "incertain", "Résultat incertain"
        resume = "Aucun défaut franc, mais des indices sous le seuil de décision ont été relevés."
    else:
        statut, titre = "conforme", "Aucun défaut détecté"
        resume = "Aucun défaut détecté dans les catégories connues du modèle."

    non_couverts = [f"{c['libelle']} (performance insuffisante sur le jeu de test : classe désactivée)"
                    for c in meta["classes"] if not c.get("actif", True)]
    non_couverts += ["Défauts d'impression de l'étiquette (non appris par le modèle)",
                     "Faces du pot non visibles sur la photo"]
    return {
        "statut": statut, "titre": titre, "resume": resume,
        "anomalies": sorted(anomalies, key=lambda a: (a["niveau"] != "rouge", -a["confiance"])),
        "elements": elements, "incertaines": incertaines, "zones": zones, "qualite": qualite,
        "dimensions": dimensions, "non_couverts": non_couverts, "avertissement": AVERTISSEMENT,
        "modele": {"version": meta.get("version"), "architecture": meta.get("architecture"),
                   "dataset": meta.get("dataset", {}).get("resume")},
    }


def inspecter(fichier):
    """Point d'entrée : fichier téléversé -> rapport (dict). Peut lever ImageInvalide / ModeleIndisponible."""
    from .services_inference import obtenir_detecteur

    image = charger_image(fichier)
    qualite = qualite_image(image)
    detecteur = obtenir_detecteur()
    detections = detecteur.predire(image) if qualite["exploitable"] else []
    return construire_rapport(detections, detecteur.meta, qualite, list(image.size))
