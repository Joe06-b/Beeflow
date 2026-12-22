"""Lecture des références climatiques HISTORIQUES stockées (ERA5 / ERA5-Land).

Aucun appel réseau : seules les références déjà enregistrées dans
ClimatReference sont lues. Les prévisions Open-Meteo (meteo_service) ne sont
jamais utilisées ici : l'évaluation repose sur le climat passé, pas sur la
météo à venir.

Format attendu des statistiques (version « clim-1 », produites plus tard par
une commande de préparation, après validation) :

    statistiques_mensuelles = {
        "unites": {"vol": "heures_cumulees_par_mois"},
        "vol": {"01": {"heures_jour": h, "heures_favorables": h,
                       "heures_limites": h}, ..., "12": {...}}
    }
    statistiques_saisonnieres = {
        "unites": {"extremes": "jours_par_an"},
        "extremes": {"jours_gel_par_an": n, "jours_chaleur_par_an": n}
    }

Une référence n'est utilisée que si la zone se trouve dans sa cellule de grille,
si sa période est ordonnée, terminée et couvre au moins 10 ans, et si ses
unités sont déclarées (heures cumulées par mois ; jours par an, moyenne sur la
période). Une référence terminée depuis plus de 15 ans reste utilisable mais
est signalée comme ancienne.
"""

import math
from datetime import timedelta

from django.utils import timezone

from ..models import ClimatReference, SourceClimat

# Demi-pas de grille (degrés) : la zone doit être dans la cellule.
DEMI_PAS_GRILLE = {
    SourceClimat.ERA5: 0.125,       # maille 0,25°
    SourceClimat.ERA5_LAND: 0.05,   # maille 0,1°
}
# Ordre de préférence : la maille la plus fine d'abord.
PRIORITE_SOURCES = (SourceClimat.ERA5_LAND, SourceClimat.ERA5)
MOIS = tuple(f"{m:02d}" for m in range(1, 13))
RAYON_TERRE_KM = 6371.0
HEURES_MAX_MOIS = 31 * 24
JOURS_MAX_AN = 366
# Règles validées pour les références :
DUREE_MINIMALE_ANS = 10       # période couverte d'au moins 10 années
ANCIENNETE_MAX_ANS = 15       # terminée depuis 15 ans au plus = récente
# Unités déclarées obligatoirement dans les statistiques (format clim-1).
UNITE_VOL = "heures_cumulees_par_mois"
UNITE_EXTREMES = "jours_par_an"


def references_actives():
    """Références actives, chargées une seule fois pour toutes les zones."""
    return list(ClimatReference.objects.filter(active=True))


def _decaler_ans(jour, ans):
    try:
        return jour.replace(year=jour.year + ans)
    except ValueError:            # 29 février -> 28 février
        return jour.replace(year=jour.year + ans, day=28)


def duree_suffisante(reference):
    """La période couvre au moins DUREE_MINIMALE_ANS années complètes
    (bornes incluses : 2014-01-01 → 2023-12-31 = 10 ans)."""
    return reference.periode_fin >= _decaler_ans(
        reference.periode_debut, DUREE_MINIMALE_ANS
    ) - timedelta(days=1)


def reference_ancienne(reference, aujourd_hui=None):
    """Terminée depuis plus de ANCIENNETE_MAX_ANS ans : utilisable, mais signalée."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    return reference.periode_fin < _decaler_ans(aujourd_hui, -ANCIENNETE_MAX_ANS)


def periode_coherente(reference, aujourd_hui=None):
    """Période utilisable : ordonnée, terminée (une réanalyse décrit le passé)
    et couvrant au moins DUREE_MINIMALE_ANS années."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    return (
        reference.periode_debut is not None
        and reference.periode_fin is not None
        and reference.periode_debut < reference.periode_fin <= aujourd_hui
        and duree_suffisante(reference)
    )


def distance_km(lat1, lon1, lat2, lon2):
    """Distance orthodromique (formule de haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * RAYON_TERRE_KM * math.asin(math.sqrt(a))


def zone_dans_cellule(reference, latitude, longitude):
    demi_pas = DEMI_PAS_GRILLE.get(reference.source)
    if demi_pas is None or latitude is None or longitude is None:
        return False
    return (
        abs(latitude - reference.latitude_grille) <= demi_pas
        and abs(longitude - reference.longitude_grille) <= demi_pas
    )


def _nombre_valide(valeur, maximum):
    """Nombre fini, positif ou nul et plausible ; sinon None (donnée rejetée)."""
    if isinstance(valeur, bool):
        return None
    try:
        nombre = float(valeur)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(nombre) or nombre < 0 or nombre > maximum:
        return None
    return nombre


def proportion_vol(reference):
    """Part des heures de jour favorables au vol (limites comptées pour moitié)
    sur les 12 mois, ou None si la statistique est absente, incomplète ou
    incohérente (valeur négative, non numérique, favorables + limites > jour).

    Unité : heures cumulées sur le mois (au plus 31 × 24 = 744 h)."""
    statistiques = reference.statistiques_mensuelles or {}
    if (statistiques.get("unites") or {}).get("vol") != UNITE_VOL:
        return None               # unité absente ou différente : donnée refusée
    vol = statistiques.get("vol") or {}
    if not isinstance(vol, dict):
        return None
    jour = favorables = limites = 0.0
    for mois in MOIS:
        valeurs = vol.get(mois)
        if not isinstance(valeurs, dict):
            return None
        h_jour = _nombre_valide(valeurs.get("heures_jour"), HEURES_MAX_MOIS)
        h_fav = _nombre_valide(valeurs.get("heures_favorables"), HEURES_MAX_MOIS)
        h_lim = _nombre_valide(valeurs.get("heures_limites"), HEURES_MAX_MOIS)
        if h_jour is None or h_fav is None or h_lim is None:
            return None
        if h_fav + h_lim > h_jour + 1e-9:
            return None
        jour += h_jour
        favorables += h_fav
        limites += h_lim
    if jour <= 0:
        return None
    return (favorables + 0.5 * limites) / jour


def jours_extremes(reference):
    """Jours de gel + jours de forte chaleur par an, ou None si absent ou
    incohérent (négatif, non numérique, plus de 366 jours)."""
    statistiques = reference.statistiques_saisonnieres or {}
    if (statistiques.get("unites") or {}).get("extremes") != UNITE_EXTREMES:
        return None               # unité absente ou différente : donnée refusée
    extremes = statistiques.get("extremes") or {}
    if not isinstance(extremes, dict):
        return None
    gel = _nombre_valide(extremes.get("jours_gel_par_an"), JOURS_MAX_AN)
    chaleur = _nombre_valide(extremes.get("jours_chaleur_par_an"), JOURS_MAX_AN)
    if gel is None or chaleur is None:
        return None
    return gel + chaleur


def _description(reference, zone):
    return {
        "reference_id": reference.pk,
        "source": reference.source,
        "source_libelle": SourceClimat(reference.source).label.replace("Réanalyse ", ""),
        "cellule": [reference.latitude_grille, reference.longitude_grille],
        "altitude_cellule": reference.altitude_grille,
        "distance_km": round(
            distance_km(zone.latitude, zone.longitude,
                        reference.latitude_grille, reference.longitude_grille), 1
        ),
        "periode": f"{reference.periode_debut:%Y}–{reference.periode_fin:%Y}",
        "periode_debut": reference.periode_debut.isoformat(),
        "periode_fin": reference.periode_fin.isoformat(),
        "ancienne": reference_ancienne(reference),
        # La zone n'a pas d'altitude enregistrée : l'écart ne peut pas être évalué.
        "ecart_altitude": None,
    }


def donnees_climatiques(zone, references):
    """Statistiques climatiques utilisables pour la zone.

    Retourne {"vol": dict|None, "extremes": dict|None, "reference": ref|None}.
    Chaque critère peut provenir d'une source différente (ERA5-Land ne fournit
    pas toujours précipitations et vent) ; la référence principale est celle
    du critère « vol », sinon celle du critère « extremes ».
    """
    candidates = [
        r for r in references
        if periode_coherente(r) and zone_dans_cellule(r, zone.latitude, zone.longitude)
    ]
    # Ordre déterministe : source la plus fine, puis cellule la plus proche
    # (une zone sur la limite de deux cellules), puis la plus ancienne en base.
    candidates.sort(key=lambda r: (
        PRIORITE_SOURCES.index(r.source) if r.source in PRIORITE_SOURCES
        else len(PRIORITE_SOURCES),
        distance_km(zone.latitude, zone.longitude, r.latitude_grille, r.longitude_grille),
        r.pk,
    ))
    vol = extremes = ref_vol = ref_extremes = None
    for reference in candidates:
        if vol is None:
            p = proportion_vol(reference)
            if p is not None:
                vol = {**_description(reference, zone), "proportion": round(p, 4)}
                ref_vol = reference
        if extremes is None:
            n = jours_extremes(reference)
            if n is not None:
                extremes = {**_description(reference, zone), "jours_par_an": round(n, 2)}
                ref_extremes = reference
    return {"vol": vol, "extremes": extremes, "reference": ref_vol or ref_extremes}
