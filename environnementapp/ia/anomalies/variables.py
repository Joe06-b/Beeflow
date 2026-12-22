"""P3 — Variables du modèle (construction des caractéristiques).

Chaque jour est décrit par ses ÉCARTS à la normale saisonnière (référence
P2 apprise sur les seules années d'apprentissage) : le modèle apprend les
combinaisons habituelles d'écarts et peut isoler des combinaisons qu'aucune
règle ne décrit (par exemple chaud, humide et venté le même jour).

Choix validés par mesure (3 cellules réelles, années d'évaluation
indépendantes, anomalies injectées en mémoire) :
- pas de dimension « saison » (sin/cos) : les écarts sont déjà relatifs à la
  saison, et ces dimensions diluaient les coupes aléatoires des arbres ;
- deux caractéristiques d'intensité (plus grand écart absolu, norme
  quadratique moyenne des écarts) : sans elles, un extrême sur une seule
  variable (vent violent) était mal isolé (rappel 0,06 -> 0,82–0,91) ;
- pluie : rang saisonnier transformé en score normal, prolongé au-delà du
  maximum saisonnier par log2(valeur / maximum), sinon les pluies extrêmes
  saturaient au niveau des fortes pluies ordinaires.

Toutes les caractéristiques valent 0 pour un jour « normal » : c'est la
valeur neutre utilisée par l'explication par ablation (P4).
"""

import numpy as np

from . import reference_saisonniere as ref

BORNE_Z = 8.0

# (caractéristique, variable de référence, transformation)
CARACTERISTIQUES = (
    ("z_t_min", "t_min", "z"),
    ("z_t_max", "t_max", "z"),
    ("z_t_moy", "t_moy", "z"),
    ("z_amplitude", "amplitude", "z"),
    ("z_delta_t", "delta_t", "z"),
    ("z_hr", "hr_moy", "z"),
    ("z_vent", "vent_max", "z"),
    ("n_precip", "precip", "rang"),
    ("n_precip_3j", "precip_3j", "rang"),
)
INTENSITE = ("ampleur_max", "norme_ecarts")
NB_BASE = len(CARACTERISTIQUES)
NOMS = tuple(c[0] for c in CARACTERISTIQUES) + INTENSITE

# Groupes expliqués à l'utilisateur (ablation groupe par groupe). Les
# caractéristiques d'intensité sont recalculées après neutralisation.
GROUPES = {
    "t_max": ("z_t_max",),
    "t_min": ("z_t_min",),
    "t_moy": ("z_t_moy",),
    "amplitude": ("z_amplitude",),
    "delta_t": ("z_delta_t",),
    "hr_moy": ("z_hr",),
    "precip": ("n_precip", "n_precip_3j"),
    "vent_max": ("z_vent",),
}
LIBELLES_GROUPES = {
    "t_max": "Température maximale",
    "t_min": "Température minimale",
    "t_moy": "Température moyenne",
    "amplitude": "Amplitude thermique",
    "delta_t": "Variation de température",
    "hr_moy": "Humidité relative",
    "precip": "Précipitations",
    "vent_max": "Vent maximal",
}
UNITES_GROUPES = {
    "t_max": "°C", "t_min": "°C", "t_moy": "°C", "amplitude": "°C",
    "delta_t": "°C", "hr_moy": "%", "precip": "mm", "vent_max": "km/h",
}
# Variable de référence affichée pour chaque groupe.
VARIABLE_GROUPE = {
    "t_max": "t_max", "t_min": "t_min", "t_moy": "t_moy", "amplitude": "amplitude",
    "delta_t": "delta_t", "hr_moy": "hr_moy", "precip": "precip", "vent_max": "vent_max",
}
INDEX = {nom: i for i, nom in enumerate(NOMS)}


def _intensite(base):
    return np.column_stack([np.max(np.abs(base), axis=1),
                            np.sqrt(np.mean(base ** 2, axis=1))])


def matrice(dates, valeurs, reference):
    """Caractéristiques de chaque jour.

    `valeurs` : tableaux journaliers AVEC les variables dérivées
    (reference_saisonniere.variables_derivees). Retourne (X, valide) ; les
    lignes incomplètes (une variable manquante) ne sont pas exploitables et
    ne sont jamais complétées."""
    clim = ref.jours_climatologiques(dates)
    colonnes = []
    for _, variable, transformation in CARACTERISTIQUES:
        x = np.asarray(valeurs[variable], dtype=float)
        if transformation == "z":
            colonne = ref.ecarts_robustes(reference, variable, clim, x)
        else:
            colonne = np.array([
                np.nan if (r := ref.rang_centile(reference, variable, int(c), float(v))) is None
                else ref.score_normal(r)
                for c, v in zip(clim, x)
            ])
            # Prolongement au-delà du maximum saisonnier observé.
            maximum = np.maximum(
                np.nan_to_num(reference["variables"][variable]["grille"][clim - 1, 100].astype(float)),
                ref.SEUIL_JOUR_SEC_MM)
            with np.errstate(divide="ignore", invalid="ignore"):
                prolongement = np.where(x > maximum, np.log2(x / maximum), 0.0)
            colonne = colonne + np.nan_to_num(prolongement)
        colonnes.append(np.clip(colonne, -BORNE_Z, BORNE_Z))
    base = np.column_stack(colonnes).astype(float)
    X = np.column_stack([base, _intensite(base)])
    valide = np.all(np.isfinite(X), axis=1)
    return X, valide


def neutraliser(X, groupe):
    """Copie de X où le groupe vaut sa valeur neutre (0 = jour normal) ;
    les caractéristiques d'intensité sont recalculées."""
    copie = np.array(X, dtype=float, copy=True)
    for nom in GROUPES[groupe]:
        copie[:, INDEX[nom]] = 0.0
    copie[:, NB_BASE:] = _intensite(copie[:, :NB_BASE])
    return copie
