"""
Studio de conception 3D BeeFlow : gestion des configurations 3D.

Toute configuration reçue du navigateur (ou proposée par le générateur) passe par
`nettoyer_config()` : clés inconnues supprimées, énumérations vérifiées, nombres bornés,
couleurs au format #RRGGBB, textes tronqués et débarrassés des caractères de contrôle.
Le même schéma est utilisé côté JavaScript (product_3d_builder.js).
"""
import copy
import re

COULEUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
CONTROLE_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

TYPES_CONTENANT = {
    "pot_classique": "Pot classique",
    "pot_hexagonal": "Pot hexagonal",
    "pot_droit": "Pot droit",
    "bocal_haut": "Bocal haut",
    "pot_trapu": "Pot trapu",
    "flacon": "Flacon compte-gouttes",
    "pot_opaque": "Pot opaque",
    "bloc_cire": "Pain de cire",
}
STYLES_COUVERCLE = {
    "vis_metal": "Capsule à vis métallique",
    "capsule_doree": "Capsule dorée striée",
    "bois": "Couvercle bois",
    "tissu_vichy": "Tissu vichy et ficelle",
    "compte_gouttes": "Compte-gouttes",
    "aucun": "Sans couvercle",
}
VERRES = {"clair": "Verre clair", "ambre": "Verre ambré", "givre": "Verre givré", "opaque": "Opaque"}
MATERIAUX = {"verre": "Verre", "pet": "PET recyclé", "ceramique": "Céramique", "kraft": "Papier kraft"}
CONTENUS = {
    "miel_liquide": "Miel liquide", "miel_cremeux": "Miel crémeux", "pollen": "Pelotes de pollen",
    "propolis": "Propolis", "gelee_royale": "Gelée royale", "cire": "Cire d'abeille",
}
POLICES = {
    "bricolage": "Bricolage Grotesque", "figtree": "Figtree", "serif": "Serif élégante",
    "mono": "Technique (mono)", "script": "Manuscrite",
}
STYLES_ETIQUETTE = {
    "classique": "Classique", "moderne": "Moderne", "premium": "Premium", "minimal": "Minimal", "vintage": "Vintage",
}
DECORATIONS = {
    "aucune": "Aucune", "alveoles": "Alvéoles", "abeille": "Abeille", "rubans": "Rubans", "dorure": "Liseré doré",
}
ECLAIRAGES = {"studio": "Studio", "chaud": "Chaud (miel)", "doux": "Doux"}
FONDS = {"cire": "Cire (clair)", "miel": "Miel", "propolis": "Propolis (brun)"}
MODELES_MISE_EN_PAGE = {"vitrine": "Vitrine", "technique": "Fiche technique", "editorial": "Éditorial"}

# Schéma : (type, contrainte, défaut)
SCHEMA = {
    "packaging": {
        "type": ("enum", TYPES_CONTENANT, "pot_classique"),
        "couvercle": ("enum", STYLES_COUVERCLE, "vis_metal"),
        "hauteur": ("float", (0.7, 1.4), 1.0),
        "largeur": ("float", (0.7, 1.4), 1.0),
        "verre": ("enum", VERRES, "clair"),
        "transparence": ("float", (0.0, 1.0), 0.85),
        "materiau": ("enum", MATERIAUX, "verre"),
        "contenu": ("enum", CONTENUS, "miel_liquide"),
        "remplissage": ("float", (0.3, 0.98), 0.86),
    },
    "couleurs": {
        "principale": ("color", None, "#E9B949"),   # miel (charte BeeFlow)
        "secondaire": ("color", None, "#654321"),   # brun
        "etiquette": ("color", None, "#2B1B0F"),    # propolis
        "texte": ("color", None, "#F4D27E"),        # miel clair
        "couvercle": ("color", None, "#C9A13B"),
        "contenu": ("color", None, "#D98A12"),
        "decor": ("color", None, "#E9B949"),
    },
    "etiquette": {
        "nom": ("str", 60, ""),
        "sous_titre": ("str", 80, ""),
        "police": ("enum", POLICES, "bricolage"),
        "taille_texte": ("float", (0.6, 1.6), 1.0),
        "position": ("float", (-0.3, 0.3), 0.0),
        "hauteur": ("float", (0.3, 0.8), 0.5),
        "largeur": ("float", (0.35, 1.0), 0.62),
        "style": ("enum", STYLES_ETIQUETTE, "premium"),
        "decoration": ("enum", DECORATIONS, "alveoles"),
        "afficher_prix": ("bool", None, True),
        "afficher_lot": ("bool", None, True),
        "afficher_dates": ("bool", None, True),
        "afficher_logo": ("bool", None, True),
    },
    "scene": {
        "rotation_auto": ("bool", None, True),
        "eclairage": ("enum", ECLAIRAGES, "studio"),
        "fond": ("enum", FONDS, "cire"),
        "camera": ("vec3", (-12.0, 12.0), [0.0, 1.4, 5.2]),
        "cible": ("vec3", (-5.0, 5.0), [0.0, 0.9, 0.0]),
    },
    "mise_en_page": {
        "modele": ("enum", MODELES_MISE_EN_PAGE, "vitrine"),
        "afficher_description": ("bool", None, True),
        "afficher_conservation": ("bool", None, True),
        "afficher_conseils": ("bool", None, True),
    },
}

# Préréglages par catégorie du modèle Produit
PRESETS_CATEGORIE = {
    "miel": {"packaging": {"type": "pot_hexagonal", "couvercle": "capsule_doree", "contenu": "miel_liquide", "materiau": "verre"},
             "couleurs": {"contenu": "#D98A12", "couvercle": "#C9A13B"}},
    "pollen": {"packaging": {"type": "pot_trapu", "couvercle": "vis_metal", "contenu": "pollen", "materiau": "verre", "remplissage": 0.8},
               "couleurs": {"contenu": "#F0A81E", "couvercle": "#654321"}},
    "propolis": {"packaging": {"type": "flacon", "couvercle": "compte_gouttes", "contenu": "propolis", "verre": "ambre", "materiau": "verre"},
                 "couleurs": {"contenu": "#4A2A10", "couvercle": "#2B1B0F"}},
    "gelee_royale": {"packaging": {"type": "pot_opaque", "couvercle": "vis_metal", "contenu": "gelee_royale", "verre": "opaque", "materiau": "verre", "transparence": 0.1},
                     "couleurs": {"contenu": "#F3EBD3", "couvercle": "#E8E8EA"}},
    "cire": {"packaging": {"type": "bloc_cire", "couvercle": "aucun", "contenu": "cire", "materiau": "kraft"},
             "couleurs": {"contenu": "#F2C94C", "couvercle": "#B88A4A"}},
}


def config_par_defaut():
    return {section: {k: copy.deepcopy(v[2]) for k, v in champs.items()} for section, champs in SCHEMA.items()}


def _texte(valeur, longueur):
    if not isinstance(valeur, str):
        return None
    return CONTROLE_RE.sub("", valeur).strip()[:longueur]


def _valeur(spec, valeur):
    genre, contrainte, _ = spec
    if genre == "enum":
        return valeur if isinstance(valeur, str) and valeur in contrainte else None
    if genre == "float":
        if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
            try:
                valeur = float(valeur)
            except (TypeError, ValueError):
                return None
        if valeur != valeur:  # NaN
            return None
        return round(min(max(float(valeur), contrainte[0]), contrainte[1]), 4)
    if genre == "color":
        return valeur.upper() if isinstance(valeur, str) and COULEUR_RE.match(valeur) else None
    if genre == "bool":
        return valeur if isinstance(valeur, bool) else None
    if genre == "str":
        return _texte(valeur, contrainte)
    if genre == "vec3":
        if not isinstance(valeur, (list, tuple)) or len(valeur) != 3:
            return None
        out = []
        for v in valeur:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
                return None
            out.append(round(min(max(float(v), contrainte[0]), contrainte[1]), 3))
        return out
    return None


def nettoyer_config(brute, base=None):
    """Retourne une configuration complète et sûre. `base` fournit les valeurs de repli."""
    resultat = copy.deepcopy(base) if base else config_par_defaut()
    for section, champs in SCHEMA.items():
        resultat.setdefault(section, {})
        # la base elle-même est re-validée
        for cle, spec in champs.items():
            v = _valeur(spec, resultat[section].get(cle))
            resultat[section][cle] = v if v is not None else copy.deepcopy(spec[2])
        resultat[section] = {k: resultat[section][k] for k in champs}
        source = brute.get(section) if isinstance(brute, dict) else None
        if not isinstance(source, dict):
            continue
        for cle, spec in champs.items():
            if cle in source:
                v = _valeur(spec, source[cle])
                if v is not None:
                    resultat[section][cle] = v
    return resultat


def config_initiale(produit):
    """Configuration de départ : défauts + préréglage de la catégorie du produit."""
    preset = PRESETS_CATEGORIE.get(produit.categorie_produit, {})
    return nettoyer_config(preset)


def config_depuis_fiche(fiche):
    return nettoyer_config({s: getattr(fiche, s) or {} for s in SCHEMA}, base=config_initiale(fiche.produit))


def options_interface():
    """Listes de choix exposées au JavaScript (libellés français)."""
    return {
        "types": TYPES_CONTENANT, "couvercles": STYLES_COUVERCLE, "verres": VERRES, "materiaux": MATERIAUX,
        "contenus": CONTENUS, "polices": POLICES, "styles": STYLES_ETIQUETTE, "decorations": DECORATIONS,
        "eclairages": ECLAIRAGES, "fonds": FONDS, "modeles": MODELES_MISE_EN_PAGE,
    }
