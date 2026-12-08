"""
Catalogue commun aux notebooks, au générateur, à l'entraînement et au serveur Django.
Toute modification de cette liste impose de RÉ-ENTRAÎNER le modèle 2 (l'ordre des colonnes compte).
Ce module n'importe pas Django.
"""
import math

import numpy as np

VERSION_CARACTERISTIQUES = 1

# ---------------------------------------------------------------------------
# Classes prédites
# ---------------------------------------------------------------------------
# Mêmes slugs que maladies.py (atlas). "aucune" = colonie sans maladie.
MALADIES_CLASSES = [
    "aucune",
    "varroase",
    "loque-americaine",
    "loque-europeenne",
    "nosemose",
    "couvain-platre",
    "ailes-deformees",
    "frelon-asiatique",
    "petit-coleoptere",
]

# Mêmes valeurs que models.NiveauRisque
RISQUES_CLASSES = ["Faible", "Moyen", "Eleve"]

# ---------------------------------------------------------------------------
# Symptômes observables (cases à cocher du formulaire de diagnostic)
# code -> (libellé court, aide)
# ---------------------------------------------------------------------------
SYMPTOMES = [
    ("acariens_visibles", "Acariens brun-rouge visibles", "Sur les abeilles, le lange ou dans les cellules ouvertes"),
    ("ailes_deformees", "Abeilles aux ailes déformées", "Ailes froissées, abdomen court"),
    ("couvain_mosaique", "Couvain en mosaïque", "Cellules vides au milieu du couvain operculé"),
    ("opercules_perces", "Opercules affaissés ou percés", "Opercules foncés, creusés, gras"),
    ("larves_filantes", "Larves filantes (test de l'allumette)", "La larve brune forme un fil quand on retire l'allumette"),
    ("odeur_anormale", "Odeur anormale dans la ruche", "Aigre, colle chaude ou orange pourrie"),
    ("larves_tordues", "Larves jaunâtres et tordues", "Dans les cellules ouvertes, larves mal enroulées"),
    ("traces_diarrhee", "Traces de diarrhée", "Taches brunes sur les cadres ou la planche d'envol"),
    ("abeilles_rampantes", "Abeilles qui rampent devant la ruche", "Incapables de voler, traînantes"),
    ("momies", "Larves momifiées (blanches/grises)", "Petites momies dures comme de la craie"),
    ("frelons_entree", "Frelons devant l'entrée", "Vol stationnaire, chasse des butineuses"),
    ("activite_faible", "Activité faible à l'entrée", "Peu d'entrées et sorties pour la saison"),
    ("coleopteres_cadres", "Coléoptères ou larves dans les cadres", "Petits insectes noirs, galeries dans les rayons"),
    ("miel_fermente", "Miel qui coule ou fermente", "Miel mousseux, odeur d'orange pourrie"),
    ("depopulation", "Population en baisse", "Moins de cadres couverts qu'au contrôle précédent"),
    ("reserves_faibles", "Réserves de miel/pollen faibles", "Peu de cellules de réserve"),
]
SYMPTOMES_CODES = [s[0] for s in SYMPTOMES]
SYMPTOMES_LABELS = {s[0]: s[1] for s in SYMPTOMES}

# ---------------------------------------------------------------------------
# Caractéristiques numériques (contexte de la ruche)
# ---------------------------------------------------------------------------
CONTEXTE = [
    # code, libellé pour l'explication
    ("photo_dispo", "Photo analysée"),
    ("proba_varroa", "Varroa détecté sur la photo"),
    ("presence_reine", "Présence de la reine"),
    ("force_colonie", "Taille de la colonie"),
    ("age_ruche", "Âge de la ruche"),
    ("mois_sin", "Saison"),
    ("mois_cos", "Saison"),
    ("env_dispo", "Mesures d'environnement disponibles"),
    ("temperature", "Température de la zone"),
    ("humidite", "Humidité de la zone"),
    ("nb_critiques_90j", "Suivis critiques récents"),
    ("controle_en_retard", "Contrôle en retard"),
    ("traitement_recent", "Traitement récent (60 jours)"),
]
CONTEXTE_CODES = [c[0] for c in CONTEXTE]

CARACTERISTIQUES = SYMPTOMES_CODES + CONTEXTE_CODES
LIBELLES = {**SYMPTOMES_LABELS, **dict(CONTEXTE)}
N_CARACTERISTIQUES = len(CARACTERISTIQUES)

# Valeurs « neutres » : remplacer une caractéristique par sa valeur neutre et regarder
# la variation de probabilité = explication locale (méthode par perturbation).
NEUTRE = {code: 0.0 for code in SYMPTOMES_CODES}
NEUTRE.update({
    "photo_dispo": 0.0, "proba_varroa": 0.0, "presence_reine": 1.0, "force_colonie": 0.8,
    "age_ruche": 2.0, "mois_sin": 0.0, "mois_cos": 0.0, "env_dispo": 0.0, "temperature": 20.0, "humidite": 60.0,
    "nb_critiques_90j": 0.0, "controle_en_retard": 0.0, "traitement_recent": 0.0,
})
# (la photo et la saison sont expliquées en bloc : 2 colonnes chacune)
_BLOCS = {"photo_dispo": ["photo_dispo", "proba_varroa"], "mois_sin": ["mois_sin", "mois_cos"],
          "env_dispo": ["env_dispo", "temperature", "humidite"]}
_DANS_UN_BLOC = {c for bloc in _BLOCS.values() for c in bloc}
GROUPES_EXPLICATION = [_BLOCS[c] if c in _BLOCS else [c] for c in CARACTERISTIQUES
                       if c in _BLOCS or c not in _DANS_UN_BLOC]
LIBELLES_GROUPES = {"photo_dispo": "Résultat de la photo", "mois_sin": "Saison", "env_dispo": "Météo de la zone"}

TEMPERATURE_DEFAUT = 20.0
HUMIDITE_DEFAUT = 60.0


def force_colonie(nombre_abeilles):
    """log10(nombre d'abeilles) ramené entre 0 (1 000 abeilles) et 1 (100 000 et plus)."""
    n = max(float(nombre_abeilles or 0), 1.0)
    return float(min(max((math.log10(n) - 3.0) / 2.0, 0.0), 1.0))


def saison(mois):
    angle = 2 * math.pi * (int(mois) - 1) / 12.0
    return math.sin(angle), math.cos(angle)


def vecteur(symptomes, contexte):
    """symptomes : itérable de codes cochés ; contexte : dict code -> valeur.
    Retourne un np.float32 de taille N_CARACTERISTIQUES, dans l'ordre de CARACTERISTIQUES."""
    coches = set(symptomes or [])
    inconnus = coches - set(SYMPTOMES_CODES)
    if inconnus:
        raise ValueError(f"Symptômes inconnus : {sorted(inconnus)}")
    valeurs = [1.0 if c in coches else 0.0 for c in SYMPTOMES_CODES]
    for code in CONTEXTE_CODES:
        if code not in contexte:
            raise ValueError(f"Caractéristique de contexte manquante : {code}")
        valeurs.append(float(contexte[code]))
    return np.asarray(valeurs, dtype=np.float32)
