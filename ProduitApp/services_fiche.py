"""
Studio de conception 3D BeeFlow : génération intelligente de la proposition de fiche.

Moteur LOCAL (aucune API externe) combinant :
  - des règles de rédaction par catégorie (nom commercial, accroche, mise en forme) ;
  - l'analyse colorimétrique de la photo du produit (palette dominante, contraste WCAG) ;
  - des préréglages de packaging par catégorie.

Garanties : la proposition n'invente JAMAIS d'origine, de certification, de propriété
médicale, de valeur nutritionnelle, de date ni d'information de traçabilité. Elle ne
reformule que les données déjà saisies dans le produit. Le résultat passe ensuite par
services_config3d.nettoyer_config() et reste entièrement modifiable.
"""
import colorsys
import random
import re

from PIL import Image

from .services_config3d import PRESETS_CATEGORIE, nettoyer_config

VOYELLES = "aeiouyhâàéèêëîïôöûüAEIOUYHÂÀÉÈÊËÎÏÔÖÛÜ"

ACCROCHES = {
    "miel": [
        "Un miel présenté avec soin, pensé pour être offert comme pour être savouré.",
        "Une présentation lumineuse qui laisse parler la couleur du miel.",
        "Un pot élégant, conçu pour mettre en valeur la texture du miel.",
    ],
    "pollen": [
        "Des pelotes de pollen présentées dans un contenant qui révèle leurs nuances.",
        "Une présentation qui met en avant les couleurs naturelles du pollen.",
    ],
    "propolis": [
        "Un flacon sobre et précis, à l'image du soin apporté au produit.",
        "Une présentation compacte et raffinée pour la propolis.",
    ],
    "gelee_royale": [
        "Un écrin protecteur qui souligne le caractère précieux de la gelée royale.",
        "Une présentation délicate, sobre et haut de gamme.",
    ],
    "cire": [
        "Une cire d'abeille présentée dans un emballage naturel et authentique.",
        "Un format brut et élégant qui valorise la matière.",
    ],
}
PREFIXES_NOM = ["", "Cuvée", "Réserve", "Éclat", "Sélection", "Signature"]

PALETTES = [  # nom, principale, secondaire, etiquette, texte, decor : déclinaisons de la charte BeeFlow
    ("propolis", "#E9B949", "#654321", "#2B1B0F", "#F4D27E", "#E9B949"),
    ("cire", "#855C0B", "#E9B949", "#FFF9ED", "#2E2219", "#E9B949"),
    ("miel", "#654321", "#2B1B0F", "#E9B949", "#2B1B0F", "#654321"),
    ("brun", "#E9B949", "#F4D27E", "#654321", "#FFF9ED", "#F4D27E"),
    ("papier", "#8A5A2B", "#E9B949", "#F7F2E7", "#654321", "#C98E1A"),
]
STYLES = [("premium", "alveoles", "bricolage"), ("moderne", "dorure", "figtree"), ("minimal", "aucune", "figtree"),
          ("vintage", "rubans", "serif"), ("classique", "abeille", "serif")]


def _de(mot):
    return f"d'{mot}" if mot and mot[0] in VOYELLES else f"de {mot}"


def nom_commercial(produit, variante=0):
    base = produit.get_categorie_produit_display()
    origine = (produit.origine_florale or "").strip()
    if not origine:
        return base if variante % 2 == 0 else f"{base} · Sélection BeeFlow"
    prefixe = PREFIXES_NOM[variante % len(PREFIXES_NOM)]
    if prefixe:
        return f"{prefixe} {origine}"
    return f"{base} {_de(origine)}"


def reformuler_sensoriel(texte):
    """Reformulation strictement structurelle : aucune note sensorielle n'est ajoutée."""
    texte = (texte or "").strip()
    if not texte:
        return ""
    morceaux = [m.strip(" .;-") for m in re.split(r"[,.;\n]+| et ", texte) if m.strip(" .;-")]
    morceaux = [m[0].lower() + m[1:] if len(m) > 1 and not m[:2].isupper() else m for m in morceaux]
    if len(morceaux) == 1:
        return f"Profil sensoriel : {morceaux[0]}."
    return "Profil sensoriel : " + ", ".join(morceaux[:-1]) + f" et {morceaux[-1]}."


def description_marketing(produit, variante=0):
    rng = random.Random(f"{produit.pk}-{variante}")
    phrases = [rng.choice(ACCROCHES.get(produit.categorie_produit, ACCROCHES["miel"]))]
    if produit.origine_florale:
        phrases.append(f"Origine florale indiquée : {produit.origine_florale}.")
    unite = "unité(s)" if produit.unite == "unite" else produit.unite
    phrases.append(f"Format : {produit.quantite.normalize():f} {unite}.")
    return " ".join(phrases)


# ---------------------------------------------------------------------------
# Couleurs
# ---------------------------------------------------------------------------
def _hex(rgb):
    return "#{:02X}{:02X}{:02X}".format(*[int(max(0, min(255, c))) for c in rgb])


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _luminance(h):
    def canal(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(h)
    return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b)


def contraste(a, b):
    la, lb = sorted([_luminance(a), _luminance(b)], reverse=True)
    return (la + 0.05) / (lb + 0.05)


def texte_lisible(fond, prefere):
    if contraste(fond, prefere) >= 4.5:
        return prefere
    return max(["#FFF9ED", "#2B1B0F", "#F4D27E"], key=lambda c: contraste(fond, c))


def palette_photo(produit, n=6):
    """Couleurs dominantes de la photo (None si pas de photo lisible)."""
    if not produit.photo_produit:
        return None
    try:
        with produit.photo_produit.open("rb") as f, Image.open(f) as im:
            im = im.convert("RGB")
            im.thumbnail((160, 160))
            q = im.quantize(colors=n, method=Image.Quantize.MEDIANCUT)
            pal = q.getpalette()[: n * 3]
            comptes = sorted(q.getcolors(), reverse=True)
            return [_hex(pal[i * 3:i * 3 + 3]) for _, i in comptes]
    except Exception:  # photo illisible / format non supporté : on ignore simplement
        return None


def couleurs_proposees(produit, variante=0):
    couleurs = list(palette_photo(produit) or [])
    if couleurs and variante % (len(PALETTES) + 1) == 0:
        def sat(h):
            return colorsys.rgb_to_hsv(*[c / 255 for c in _rgb(h)])[1]
        principale = max(couleurs, key=sat)
        sombre = min(couleurs, key=_luminance)
        etiquette = sombre if _luminance(sombre) < 0.08 else "#2B1B0F"
        return {
            "principale": principale, "secondaire": sombre, "etiquette": etiquette,
            "texte": texte_lisible(etiquette, principale), "decor": "#E9B949", "source": "photo",
        }
    nom, p, s, e, t, d = PALETTES[(variante - (1 if couleurs else 0)) % len(PALETTES)]
    return {"principale": p, "secondaire": s, "etiquette": e, "texte": texte_lisible(e, t), "decor": d, "source": nom}


# ---------------------------------------------------------------------------
# Proposition complète
# ---------------------------------------------------------------------------
def generer_proposition(produit, variante=0, config_actuelle=None):
    variante = int(variante) % 1000
    preset = PRESETS_CATEGORIE.get(produit.categorie_produit, {})
    couleurs = couleurs_proposees(produit, variante)
    source_palette = couleurs.pop("source")
    style, deco, police = STYLES[variante % len(STYLES)]
    nom = nom_commercial(produit, variante)
    brut = {
        "packaging": dict(preset.get("packaging", {})),
        "couleurs": {**preset.get("couleurs", {}), **couleurs},
        "etiquette": {
            "nom": nom, "sous_titre": produit.get_categorie_produit_display(),
            "style": style, "decoration": deco, "police": police,
        },
        "mise_en_page": {"modele": ["vitrine", "editorial", "technique"][variante % 3]},
    }
    # Le packaging et la scène actuels sont conservés si l'utilisateur les a déjà réglés
    config = nettoyer_config(brut, base=config_actuelle)
    if config_actuelle:
        config["packaging"] = config_actuelle["packaging"]
        config["scene"] = config_actuelle["scene"]
        config["etiquette"]["taille_texte"] = config_actuelle["etiquette"]["taille_texte"]
        config["etiquette"]["position"] = config_actuelle["etiquette"]["position"]
    suggestions = [
        f"Palette issue de {'la photo du produit' if source_palette == 'photo' else 'la gamme ' + source_palette.replace('_', ' ')} ; contraste texte/étiquette vérifié (≥ 4,5:1).",
        f"Style d'étiquette « {style} » avec la décoration « {deco} ».",
    ]
    if not produit.description_sensorielle:
        suggestions.append("Ajoutez une description sensorielle au produit pour enrichir la fiche.")
    if not produit.origine_florale:
        suggestions.append("L'origine florale n'est pas renseignée : elle n'apparaîtra pas sur l'étiquette.")
    suggestions.append("Renseignez vous-même le numéro de lot et les dates : ils ne sont jamais proposés automatiquement.")
    return {
        "textes": {
            "nom_commercial": nom,
            "description_marketing": description_marketing(produit, variante),
            "description_sensorielle": reformuler_sensoriel(produit.description_sensorielle),
        },
        "config": config,
        "suggestions": suggestions,
        "variante": variante,
    }
