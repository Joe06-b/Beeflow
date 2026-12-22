"""P2 — Références statistiques saisonnières robustes.

Socle statistique et explicatif du moteur IA (pas le moteur de décision) :
- jour climatologique 1..365 (le 29 février est rattaché au 28 février) ;
- fenêtre circulaire de ± DEMI_FENETRE_SAISON jours autour de chaque jour,
  sur les seules années d'apprentissage (aucune fuite vers l'évaluation) ;
- médiane, MAD (× 1,4826), centiles et grille de quantiles à 1 % ;
- écart robuste z = (x − médiane) / max(MAD, plancher) ;
- variables asymétriques (pluie) : rang centile saisonnier avec traitement
  explicite des jours secs, puis score normal Φ⁻¹(rang) — jamais de z-score
  sur une pluie.
"""

from datetime import date

import numpy as np
from scipy.stats import norm

from .constantes import DEMI_FENETRE_SAISON, FACTEUR_MAD

# Variables de référence (base + dérivées) et leur nature statistique.
VARIABLES_SYMETRIQUES = ("t_min", "t_max", "t_moy", "hr_moy", "vent_max",
                         "amplitude", "delta_t")
VARIABLES_ASYMETRIQUES = ("precip", "precip_3j")
VARIABLES_REFERENCE = VARIABLES_SYMETRIQUES + VARIABLES_ASYMETRIQUES
# Plancher de dispersion (unités de la variable) : évite des écarts infinis
# quand la saison est très régulière. Valeurs documentées.
PLANCHER_MAD = {"t_min": 0.5, "t_max": 0.5, "t_moy": 0.5, "hr_moy": 2.0,
                "vent_max": 1.0, "amplitude": 0.5, "delta_t": 0.5}
# Pluie : en dessous de ce cumul journalier, le jour est considéré sec.
SEUIL_JOUR_SEC_MM = 0.1
RANG_BORNE = 0.0005           # rang borné dans ]0, 1[ avant Φ⁻¹
GRILLE = np.linspace(0, 100, 101)


def jour_climatologique(jour):
    """1..365 ; le 29 février compte comme le 28 février."""
    if jour.month == 2 and jour.day == 29:
        jour = jour.replace(day=28)
    return (date(2001, jour.month, jour.day) - date(2001, 1, 1)).days + 1


def jours_climatologiques(dates):
    return np.array([jour_climatologique(d) for d in dates], dtype=np.int16)


def distance_circulaire(a, b):
    d = np.abs(a - b) % 365
    return np.minimum(d, 365 - d)


def variables_derivees(valeurs):
    """Ajoute amplitude, variation de la température moyenne d'un jour à
    l'autre et cumul de pluie sur 3 jours (NaN si un jour manque)."""
    v = {k: np.asarray(x, dtype=float) for k, x in valeurs.items()}
    v["amplitude"] = v["t_max"] - v["t_min"]
    delta = np.full_like(v["t_moy"], np.nan)
    delta[1:] = v["t_moy"][1:] - v["t_moy"][:-1]
    v["delta_t"] = delta
    cumul = np.full_like(v["precip"], np.nan)
    cumul[2:] = v["precip"][2:] + v["precip"][1:-1] + v["precip"][:-2]
    v["precip_3j"] = cumul
    return v


def en_tableaux(jours):
    """{"dates", "valeurs"} (listes, None) -> tableaux numpy (NaN)."""
    return {k: np.array([np.nan if x is None else x for x in s], dtype=float)
            for k, s in jours["valeurs"].items()}


def construire_reference(dates, valeurs, masque_apprentissage):
    """Référence saisonnière de chaque variable, calculée UNIQUEMENT sur les
    jours où `masque_apprentissage` est vrai.

    Retourne {"demi_fenetre": n, "variables": {variable: {
        "mediane": (365,), "mad": (365,), "n": (365,), "part_seche": (365,),
        "grille": (365, 101) quantiles 0..100 %}}} en tableaux numpy float32
    (NaN quand la fenêtre ne contient aucune valeur)."""
    clim = jours_climatologiques(dates)
    reference = {"demi_fenetre": DEMI_FENETRE_SAISON, "variables": {}}
    fenetres = [distance_circulaire(clim, k) <= DEMI_FENETRE_SAISON for k in range(1, 366)]
    for variable in VARIABLES_REFERENCE:
        serie = valeurs[variable]
        valide = masque_apprentissage & np.isfinite(serie)
        mediane = np.full(365, np.nan, dtype=np.float32)
        mad = np.full(365, np.nan, dtype=np.float32)
        part_seche = np.full(365, np.nan, dtype=np.float32)
        grille = np.full((365, GRILLE.size), np.nan, dtype=np.float32)
        effectif = np.zeros(365, dtype=np.int32)
        for i, fenetre in enumerate(fenetres):
            x = serie[fenetre & valide]
            effectif[i] = x.size
            if x.size == 0:
                continue
            m = float(np.median(x))
            mediane[i] = m
            mad[i] = float(np.median(np.abs(x - m)) * FACTEUR_MAD)
            grille[i] = np.percentile(x, GRILLE)
            if variable in VARIABLES_ASYMETRIQUES:
                part_seche[i] = float(np.mean(x < SEUIL_JOUR_SEC_MM))
        reference["variables"][variable] = {
            "mediane": mediane, "mad": mad, "n": effectif,
            "grille": grille, "part_seche": part_seche,
        }
    return reference


def centile_reference(reference, variable, jour_clim, centile):
    """Valeur du centile `centile` (0..100, entier) de la saison, ou None."""
    v = reference["variables"][variable]["grille"][jour_clim - 1, int(centile)]
    return None if np.isnan(v) else round(float(v), 2)


def rang_centile(reference, variable, jour_clim, valeur):
    """Rang centile saisonnier (0..100) d'une valeur, ou None.

    Pluie : un jour sec reçoit le rang médian des jours secs (part_seche/2) ;
    un jour pluvieux est placé parmi les jours pluvieux de la saison."""
    if valeur is None or not np.isfinite(valeur):
        return None
    ref = reference["variables"][variable]
    grille = ref["grille"][jour_clim - 1].astype(float)
    if np.isnan(grille[0]):
        return None
    if variable in VARIABLES_ASYMETRIQUES:
        seche = float(ref["part_seche"][jour_clim - 1])
        if valeur < SEUIL_JOUR_SEC_MM:
            return round(100 * seche / 2, 2)
        pluie = grille[grille >= SEUIL_JOUR_SEC_MM]
        if pluie.size == 0:
            return 100.0
        rang_pluie = float(np.searchsorted(pluie, valeur, side="right")) / pluie.size
        # Les quantiles pluvieux de la grille couvrent ]part_seche, 1].
        return round(100 * min(1.0, seche + (1 - seche) * rang_pluie), 2)
    if valeur <= grille[0]:
        return 0.0
    if valeur >= grille[-1]:
        return 100.0
    # Grille croissante (ex aequo possibles) : interpolation sur les valeurs uniques.
    uniques, positions = np.unique(grille, return_index=True)
    if uniques.size < 2:
        return 50.0
    return round(float(np.interp(valeur, uniques, GRILLE[positions])), 2)


def ecarts_robustes(reference, variable, clim, valeurs):
    """z robustes vectorisés (variables symétriques) ; NaN si inconnu."""
    ref = reference["variables"][variable]
    m = ref["mediane"][clim - 1].astype(float)
    mad = np.maximum(np.nan_to_num(ref["mad"][clim - 1].astype(float), nan=0.0),
                     PLANCHER_MAD[variable])
    return (np.asarray(valeurs, dtype=float) - m) / mad


def ecart_robuste(reference, variable, jour_clim, valeur):
    """z robuste d'une valeur (variables symétriques), ou None."""
    if valeur is None or not np.isfinite(valeur):
        return None
    z = ecarts_robustes(reference, variable, np.array([jour_clim]), [valeur])[0]
    return None if not np.isfinite(z) else float(z)


def score_normal(rang):
    """Rang centile (0..100) -> écart normal Φ⁻¹, borné (variables asymétriques)."""
    if rang is None:
        return None
    p = min(max(rang / 100.0, RANG_BORNE), 1 - RANG_BORNE)
    return float(norm.ppf(p))


def normale(reference, variable, jour_clim):
    """Médiane, MAD et centiles saisonniers d'un jour (affichage, explication)."""
    ref = reference["variables"][variable]
    i = jour_clim - 1
    mediane = ref["mediane"][i]
    mad = ref["mad"][i]
    return {
        "mediane": None if np.isnan(mediane) else round(float(mediane), 2),
        "mad": None if np.isnan(mad) else round(float(mad), 2),
        "p1": centile_reference(reference, variable, jour_clim, 1),
        "p10": centile_reference(reference, variable, jour_clim, 10),
        "p90": centile_reference(reference, variable, jour_clim, 90),
        "p99": centile_reference(reference, variable, jour_clim, 99),
        "effectif": int(ref["n"][i]),
    }
