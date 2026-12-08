"""
GÉNÉRATEUR DE DONNÉES SYNTHÉTIQUES — modèle 2 (maladie probable + niveau de risque)

Pourquoi des données synthétiques ?
    Il n'existe pas de jeu de données public de fiches d'inspection apicole
    (symptômes observés -> maladie confirmée -> niveau de risque). On simule donc des visites
    à partir des connaissances de l'atlas (maladies.py), puis le modèle est ré-entraîné avec
    les vrais suivis validés par les apiculteurs au fur et à mesure (boucle de feedback).

Pourquoi ce n'est PAS circulaire (le modèle ne réapprend pas une règle) ?
    Simulation à VARIABLE CACHÉE :
      1. On tire la vraie situation de la ruche, invisible pour le modèle :
         maladie réelle + stade d'avancement (sévérité) + traitement éventuel.
         La probabilité de chaque maladie dépend de la saison et de l'humidité.
      2. À partir de cette situation cachée, on génère ce qu'un apiculteur OBSERVERAIT,
         avec du bruit : symptômes parfois absents (début de maladie), parfois oubliés,
         parfois présents à tort ; photo analysée avec les erreurs du modèle 1 ;
         population et reine qui dépendent de la sévérité.
      3. Les étiquettes (maladie, risque) sont calculées à partir de la situation CACHÉE,
         jamais à partir des observations.
    Le modèle doit donc déduire la cause à partir d'indices imparfaits.

Ce module n'importe pas Django (utilisable dans les notebooks).
"""
import numpy as np

from .catalogue import (CARACTERISTIQUES, HUMIDITE_DEFAUT, MALADIES_CLASSES, RISQUES_CLASSES,
                        SYMPTOMES_CODES, TEMPERATURE_DEFAUT)

# Gravité (1 à 5) et obligation de déclaration : reprises de l'atlas maladies.py
GRAVITE = {
    "aucune": 0, "varroase": 5, "loque-americaine": 5, "loque-europeenne": 3, "nosemose": 3,
    "couvain-platre": 2, "ailes-deformees": 4, "frelon-asiatique": 4, "petit-coleoptere": 4,
}
A_SIGNALER = {"loque-americaine", "loque-europeenne", "petit-coleoptere"}

# Part de la population perdue à sévérité maximale (cohérent avec EVOLUTION["degats"] de l'atlas)
DEGATS = {
    "aucune": 0.0, "varroase": 0.55, "loque-americaine": 0.6, "loque-europeenne": 0.35, "nosemose": 0.4,
    "couvain-platre": 0.2, "ailes-deformees": 0.5, "frelon-asiatique": 0.4, "petit-coleoptere": 0.45,
}

# Probabilité qu'un symptôme soit présent quand la maladie est AVANCÉE (sévérité = 1).
# Tout symptôme absent du tableau d'une maladie garde un faible taux de faux positifs.
SENSIBILITE = {
    "varroase": {"acariens_visibles": .75, "ailes_deformees": .45, "couvain_mosaique": .55, "opercules_perces": .25,
                 "abeilles_rampantes": .30, "depopulation": .50, "reserves_faibles": .20, "activite_faible": .25},
    "loque-americaine": {"couvain_mosaique": .80, "opercules_perces": .85, "larves_filantes": .80, "odeur_anormale": .70,
                         "larves_tordues": .15, "depopulation": .50, "activite_faible": .30},
    "loque-europeenne": {"couvain_mosaique": .65, "odeur_anormale": .55, "larves_tordues": .80, "depopulation": .40,
                         "activite_faible": .20},
    "nosemose": {"traces_diarrhee": .80, "abeilles_rampantes": .55, "depopulation": .60, "activite_faible": .45,
                 "reserves_faibles": .30},
    "couvain-platre": {"momies": .90, "couvain_mosaique": .40, "depopulation": .20},
    "ailes-deformees": {"ailes_deformees": .90, "abeilles_rampantes": .70, "acariens_visibles": .50,
                        "couvain_mosaique": .30, "depopulation": .55, "activite_faible": .30},
    "frelon-asiatique": {"frelons_entree": .90, "activite_faible": .70, "reserves_faibles": .60, "depopulation": .50},
    "petit-coleoptere": {"coleopteres_cadres": .85, "miel_fermente": .60, "odeur_anormale": .60, "couvain_mosaique": .30,
                         "depopulation": .40, "reserves_faibles": .40},
    "aucune": {},
}
FAUX_POSITIF = 0.03          # symptôme noté alors qu'il n'est pas lié à la maladie
OUBLI = 0.10                 # symptôme présent mais non noté par l'apiculteur
# Taux de faux positifs par symptôme : les signes généraux (faiblesse) sont souvent notés à tort,
# les signes TRÈS SPÉCIFIQUES presque jamais (une larve filante ou une momie ne s'invente pas).
FAUX_POSITIF_FAIBLESSE = {"depopulation": .08, "activite_faible": .10, "reserves_faibles": .10}
FAUX_POSITIF_SPECIFIQUE = {
    "larves_filantes": .004, "momies": .006, "coleopteres_cadres": .006, "frelons_entree": .015,
    "acariens_visibles": .015, "ailes_deformees": .015, "larves_tordues": .015, "miel_fermente": .015,
    "traces_diarrhee": .02, "opercules_perces": .02,
}


def faux_positif(symptome):
    return FAUX_POSITIF_FAIBLESSE.get(symptome, FAUX_POSITIF_SPECIFIQUE.get(symptome, FAUX_POSITIF))

# Fréquence de base des situations (avant effet de la saison)
PRIOR = {
    "aucune": .40, "varroase": .14, "loque-americaine": .04, "loque-europeenne": .06, "nosemose": .08,
    "couvain-platre": .07, "ailes-deformees": .07, "frelon-asiatique": .08, "petit-coleoptere": .06,
}


def _prior_saisonnier(mois, temperature, humidite):
    w = dict(PRIOR)
    printemps = mois in (3, 4, 5)
    fin_ete = mois in (8, 9, 10)
    hiver = mois in (12, 1, 2)
    if fin_ete:
        w["varroase"] *= 1.8
        w["ailes-deformees"] *= 1.6
    if mois in (7, 8, 9, 10):
        w["frelon-asiatique"] *= 2.5
    else:
        w["frelon-asiatique"] *= 0.2
    if printemps:
        for m in ("couvain-platre", "loque-europeenne", "nosemose"):
            w[m] *= 1.8
    if hiver:
        w["nosemose"] *= 1.3
    if humidite > 70:
        for m in ("couvain-platre", "nosemose"):
            w[m] *= 1.6
    if temperature > 25:
        w["petit-coleoptere"] *= 1.8
    p = np.array([w[m] for m in MALADIES_CLASSES], dtype=float)
    return p / p.sum()


def _climat(rng, mois):
    # Climat méditerranéen (Tunisie) : ~11 °C en janvier, ~30 °C en août
    temperature = 20.5 - 9.5 * np.cos(2 * np.pi * (mois - 1.5) / 12) + rng.normal(0, 3.5)
    humidite = 62 + 12 * np.cos(2 * np.pi * (mois - 1) / 12) + rng.normal(0, 10)
    return float(np.clip(temperature, -5, 45)), float(np.clip(humidite, 15, 100))


def generer(n=20000, graine=42, avec_cachees=False):
    """Retourne (X, y_maladie, y_risque) ; X : np.float32 (n, N_CARACTERISTIQUES) dans l'ordre de CARACTERISTIQUES.
    y_maladie / y_risque : tableaux de chaînes (slugs de MALADIES_CLASSES / valeurs de RISQUES_CLASSES).
    avec_cachees=True ajoute un dict des variables cachées (sévérité…) pour l'analyse dans le notebook."""
    rng = np.random.default_rng(graine)
    idx = {c: i for i, c in enumerate(CARACTERISTIQUES)}
    X = np.zeros((n, len(CARACTERISTIQUES)), dtype=np.float32)
    y_maladie = np.empty(n, dtype=object)
    y_risque = np.empty(n, dtype=object)
    cachees = {"severite": np.zeros(n), "score_risque": np.zeros(n)}

    for k in range(n):
        # ---------- 1. Situation réelle (cachée) ----------
        mois = int(rng.integers(1, 13))
        temperature, humidite = _climat(rng, mois)
        maladie = MALADIES_CLASSES[rng.choice(len(MALADIES_CLASSES), p=_prior_saisonnier(mois, temperature, humidite))]
        severite = 0.0 if maladie == "aucune" else float(rng.beta(2.4, 2.0))
        traitement_recent = rng.random() < (0.35 if maladie != "aucune" else 0.12)
        if traitement_recent and maladie != "aucune":
            severite *= rng.uniform(0.4, 0.8)                     # le traitement freine la maladie
        age_ruche = float(np.clip(rng.gamma(2.0, 1.3), 0, 12))
        reine = rng.random() > (0.04 + 0.25 * severite * (maladie != "aucune"))
        saisonnier = 0.55 + 0.45 * np.sin(np.pi * (mois - 2) / 8) if 2 <= mois <= 10 else 0.45
        population = 50000 * saisonnier * rng.lognormal(0, 0.55) * (1 - DEGATS[maladie] * severite * 1.1)
        population *= 0.55 if not reine else 1.0
        population = max(population, 800)

        # ---------- 2. Observations bruitées ----------
        effet = min(1.0, 0.35 + 0.85 * severite)                    # un début de maladie se voit peu
        for s in SYMPTOMES_CODES:
            p = SENSIBILITE[maladie].get(s, 0.0) * effet * (1 - OUBLI)
            p = max(p, faux_positif(s))
            if s in ("depopulation", "activite_faible") and population < 12000:
                p = max(p, 0.55)
            X[k, idx[s]] = rng.random() < p

        photo = rng.random() < 0.65
        if photo:
            varroa_reel = maladie == "varroase" or (maladie == "ailes-deformees" and rng.random() < 0.7)
            if varroa_reel and rng.random() < 0.60 + 0.35 * severite:  # acarien visible sur l'abeille photographiée
                pv = rng.beta(8, 2)
            elif rng.random() < 0.04:                                  # erreur du modèle photo (précision test ≈ 0,89)
                pv = rng.beta(3, 3)
            else:
                pv = rng.beta(1.2, 12)
            X[k, idx["proba_varroa"]] = pv
        X[k, idx["photo_dispo"]] = float(photo)
        X[k, idx["presence_reine"]] = float(reine)
        X[k, idx["force_colonie"]] = np.clip((np.log10(population) - 3) / 2, 0, 1)
        X[k, idx["age_ruche"]] = age_ruche
        X[k, idx["mois_sin"]] = np.sin(2 * np.pi * (mois - 1) / 12)
        X[k, idx["mois_cos"]] = np.cos(2 * np.pi * (mois - 1) / 12)
        env = rng.random() < 0.75
        X[k, idx["env_dispo"]] = float(env)
        X[k, idx["temperature"]] = temperature if env else TEMPERATURE_DEFAUT
        X[k, idx["humidite"]] = humidite if env else HUMIDITE_DEFAUT
        chronique = maladie != "aucune" and rng.random() < 0.3 + 0.5 * severite
        X[k, idx["nb_critiques_90j"]] = min(rng.poisson(1.2 if chronique else 0.15), 5)
        X[k, idx["controle_en_retard"]] = rng.random() < (0.25 if maladie != "aucune" else 0.12)
        X[k, idx["traitement_recent"]] = float(traitement_recent)

        # ---------- 3. Étiquettes calculées sur la situation CACHÉE ----------
        score = (0.78 * GRAVITE[maladie] / 5 * severite
                 + 0.22 * (not reine)
                 + 0.20 * max(0.0, 0.42 - X[k, idx["force_colonie"]]) / 0.42
                 + 0.06 * X[k, idx["controle_en_retard"]]
                 + rng.normal(0, 0.04))
        if maladie in A_SIGNALER and severite > 0.15:
            score = max(score, 0.40)                               # maladie à déclarer : jamais « faible »
        risque = "Faible" if score < 0.22 else ("Moyen" if score < 0.45 else "Eleve")
        y_maladie[k] = maladie
        y_risque[k] = risque
        cachees["severite"][k] = severite
        cachees["score_risque"][k] = score

    assert set(y_risque) <= set(RISQUES_CLASSES)
    if avec_cachees:
        return X, y_maladie, y_risque, cachees
    return X, y_maladie, y_risque
