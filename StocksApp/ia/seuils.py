"""
Seuils intelligents : suggestion automatique des seuils d'alerte d'un stock.

Méthode « historique » (si le stock a au moins 2 semaines de mesures) :
  - on calcule la vitesse de chaque variation de volume (m³ par jour) dans l'historique ;
  - les sorties fortes (90e centile des baisses) donnent le SEUIL MINIMUM :
      seuil min = stock de sécurité pour tenir pendant le délai de réapprovisionnement (14 jours) ;
  - les entrées fortes (90e centile des hausses, ex. pleine récolte) donnent le SEUIL MAXIMUM :
      seuil max = capacité - place nécessaire pour absorber 14 jours d'entrées fortes.
Méthode « règles » (nouveau stock, pas assez d'historique) : pourcentages selon le type de produit.
Dans les deux cas, les seuils restent dans des bornes raisonnables (min 5-40 %, max 60-95 % de la capacité).
"""
from datetime import timedelta

import numpy as np
from django.utils import timezone

FENETRE_JOURS = 180
DELAI_REAPPRO_JOURS = 14
CENTILE = 90
MIN_POINTS = 8
MIN_ETENDUE_JOURS = 14
BORNES_MIN = (0.05, 0.40)
BORNES_MAX = (0.60, 0.95)

# (seuil min, seuil max) en part de la capacité, quand l'historique manque
RATIOS_PAR_TYPE = {
    "MIEL": (0.15, 0.85, "le miel se conserve longtemps, on garde une réserve moyenne"),
    "CIRE": (0.10, 0.90, "la cire est peu périssable et se stocke facilement"),
    "POLLEN": (0.20, 0.80, "le pollen est utilisé régulièrement, on garde une réserve plus large"),
    "PROPOLIS": (0.15, 0.85, "la propolis se conserve bien"),
    "GELEE_ROYALE": (0.25, 0.80, "la gelée royale est fragile : réserve haute mais on évite le sur-stockage"),
}
RATIOS_DEFAUT = (0.15, 0.85, "valeurs par défaut")


def _texte(nombre):
    return f"{nombre:.5f}".rstrip("0").rstrip(".").replace(".", ",")


def _vitesses(stock):
    """Vitesses de variation (m³/jour) entre deux mesures consécutives de l'historique."""
    debut = timezone.now() - timedelta(days=FENETRE_JOURS)
    points = list(stock.historique.filter(date__gte=debut).order_by("date").values_list("date", "volume"))
    if len(points) < MIN_POINTS or (points[-1][0] - points[0][0]).days < MIN_ETENDUE_JOURS:
        return None
    vitesses = []
    for (d1, v1), (d2, v2) in zip(points, points[1:]):
        jours = (d2 - d1).total_seconds() / 86400
        if jours > 0:
            vitesses.append(float(v2 - v1) / jours)
    return vitesses or None


def suggerer_seuils(capacite, stock=None, type_stock=None):
    """Retourne {ok, seuil_min, seuil_max, methode, explications} (ou {ok: False, erreur})."""
    try:
        capacite = float(capacite)
    except (TypeError, ValueError):
        capacite = 0
    if capacite <= 0:
        return {"ok": False, "erreur": "Saisissez d'abord une capacité maximale supérieure à 0."}

    vitesses = _vitesses(stock) if stock else None

    if vitesses:
        sorties = [-v for v in vitesses if v < 0]
        entrees = [v for v in vitesses if v > 0]
        sortie_forte = float(np.percentile(sorties, CENTILE)) if sorties else 0.0
        entree_forte = float(np.percentile(entrees, CENTILE)) if entrees else 0.0
        seuil_min = sortie_forte * DELAI_REAPPRO_JOURS
        seuil_max = capacite - entree_forte * DELAI_REAPPRO_JOURS
        methode = "historique"
        explications = [
            f"Analyse de {len(vitesses) + 1} mesures sur les {FENETRE_JOURS} derniers jours.",
            f"Sorties fortes : {_texte(sortie_forte)} m³/jour, soit {_texte(seuil_min)} m³ "
            f"pour couvrir {DELAI_REAPPRO_JOURS} jours de réapprovisionnement.",
            f"Entrées fortes (récolte) : {_texte(entree_forte)} m³/jour, soit "
            f"{_texte(entree_forte * DELAI_REAPPRO_JOURS)} m³ de place à garder libre.",
        ]
    else:
        ratio_min, ratio_max, raison = RATIOS_PAR_TYPE.get(type_stock or "", RATIOS_DEFAUT)
        seuil_min, seuil_max = capacite * ratio_min, capacite * ratio_max
        methode = "regles"
        explications = [
            "Pas assez d'historique pour ce stock : suggestion basée sur le type de produit.",
            f"{round(ratio_min * 100)} % / {round(ratio_max * 100)} % de la capacité : {raison}.",
        ]

    # Bornes de sécurité
    bas = min(max(seuil_min, capacite * BORNES_MIN[0]), capacite * BORNES_MIN[1])
    haut = min(max(seuil_max, capacite * BORNES_MAX[0]), capacite * BORNES_MAX[1])
    if (bas, haut) != (seuil_min, seuil_max):
        explications.append(
            f"Ajusté pour rester entre {round(BORNES_MIN[0] * 100)}-{round(BORNES_MIN[1] * 100)} % (min) "
            f"et {round(BORNES_MAX[0] * 100)}-{round(BORNES_MAX[1] * 100)} % (max) de la capacité."
        )

    bas = max(round(bas, 3), 0.001)
    haut = round(haut, 3)
    return {
        "ok": True,
        "seuil_min": bas,
        "seuil_max": haut,
        "methode": methode,
        "explications": explications,
    }