"""Constantes partagées de l'US 5.11 (toutes documentées, aucune magique)."""

VERSION_PIPELINE = "us511-1.0"

# Réanalyse : délai réel de mise à disposition (constaté sur l'API archive
# Open-Meteo le 16/12/2026 : dernière heure disponible = J-5 à 00:00).
DELAI_REANALYSE_JOURS = 5

# Période historique : les 15 dernières années complètes disponibles.
ANNEES_HISTORIQUE = 15
# Découpage chronologique (sans fuite) : les N dernières années de la période
# historique ne servent jamais à l'apprentissage, uniquement à l'évaluation.
ANNEES_EVALUATION = 3
# Apprentissage refusé en dessous de ce nombre d'années exploitables.
ANNEES_APPRENTISSAGE_MIN = 8
# Part minimale de jours valides par variable sur la période d'apprentissage.
COMPLETUDE_MIN = 0.95

# Variables journalières (unités vérifiées à l'import).
VARIABLES_JOUR = ("t_min", "t_max", "t_moy", "hr_moy", "precip", "vent_max")
UNITES_JOUR = {
    "t_min": "°C", "t_max": "°C", "t_moy": "°C", "hr_moy": "%",
    "precip": "mm", "vent_max": "km/h",
}
LIBELLES_JOUR = {
    "t_min": "Température minimale",
    "t_max": "Température maximale",
    "t_moy": "Température moyenne",
    "hr_moy": "Humidité relative moyenne",
    "precip": "Précipitations",
    "vent_max": "Vent maximal",
}

# Fenêtre saisonnière : ± jours autour du jour de l'année (référence robuste).
DEMI_FENETRE_SAISON = 15
CENTILES_REFERENCE = (1, 5, 10, 25, 50, 75, 90, 95, 99)
# Facteur de cohérence de la MAD avec l'écart-type d'une loi normale.
FACTEUR_MAD = 1.4826

# Isolation Forest (valeurs documentées dans le modèle enregistré).
GRAINE = 511
N_ARBRES = 200
# Taille de l'échantillon de chaque arbre (choix mesuré : 256 -> rappel 0,5 ;
# 2048 -> rappel 0,88–0,90 sur les anomalies injectées ; ~2,6 Mo par modèle).
MAX_SAMPLES = 2048
# Seuils calibrés sur la distribution des scores d'apprentissage (centiles).
CENTILE_INFORMATION = 99.0
CENTILE_A_VERIFIER = 99.7
CENTILE_IMPORTANTE = 99.9

# Période analysée par défaut lors d'une détection (jours).
JOURS_DETECTION = 120
# Contexte des graphiques autour d'une anomalie (jours de part et d'autre).
JOURS_CONTEXTE = 15
