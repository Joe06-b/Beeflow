"""P3 — Moteur Machine Learning : Isolation Forest par cellule climatique.

1. Données : série historique importée (P1), 15 années complètes.
2. Découpage CHRONOLOGIQUE : les ANNEES_EVALUATION dernières années ne
   servent jamais à l'apprentissage (ni au modèle, ni aux références
   saisonnières) ; elles servent uniquement à l'évaluation.
3. Références saisonnières (P2) et caractéristiques (variables.py) apprises
   sur les seules années d'apprentissage.
4. Isolation Forest (non supervisé) : apprend le comportement journalier
   habituel, multivarié, de la cellule. Score d'anomalie = −score_samples
   (plus il est élevé, plus le jour est atypique).
5. Seuils calibrés sur la distribution des scores d'apprentissage
   (centiles 99 / 99,7 / 99,9), pas sur une proportion d'anomalies supposée.
6. Évaluation sur les années indépendantes : taux de jours signalés,
   anomalies synthétiques injectées EN MÉMOIRE (jamais enregistrées),
   comparaison avec LOF, l'enveloppe elliptique et l'écart saisonnier
   univarié, stabilité selon la graine.
7. Enregistrement d'un modèle CANDIDAT (jamais adopté automatiquement) :
   snapshot des données d'apprentissage + SHA-256, fichier joblib + SHA-256,
   paramètres, graine, versions des bibliothèques, métriques, scores de
   contrôle pour vérifier la reproductibilité.
"""

import io
import platform
import zlib
from datetime import date

import joblib
import numpy as np
import scipy
import sklearn
from django.db import transaction
from scipy.stats import spearmanr
from sklearn.covariance import EllipticEnvelope
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score
from sklearn.neighbors import LocalOutlierFactor

from ...models import (
    ActionModele,
    DecisionModele,
    JournalModeleIA,
    ModeleIA,
    NatureSerie,
    SnapshotAltereError,
    TypeModeleIA,
    empreinte_octets,
    json_canonique,
)
from . import reference_saisonniere as ref
from . import variables as var
from .constantes import (
    ANNEES_APPRENTISSAGE_MIN,
    ANNEES_EVALUATION,
    CENTILE_A_VERIFIER,
    CENTILE_IMPORTANTE,
    CENTILE_INFORMATION,
    COMPLETUDE_MIN,
    GRAINE,
    MAX_SAMPLES,
    N_ARBRES,
    VARIABLES_JOUR,
)
from .ingestion_era5 import charger_jours

ALGORITHME = "isolation_forest"
VERSION_PRETRAITEMENT = "pre-us511-1.0"
FORMAT_SNAPSHOT = "jours-json-zlib-1"
GRILLE_SCORES = np.linspace(0, 100, 1001)
NB_INJECTIONS = 120
NB_CONTROLE = 20
# Critères INDICATIFS affichés à l'administrateur (aucune adoption automatique).
CRITERES_ADOPTION = {
    "rappel_injections_min": 0.80,
    "taux_signalement_max": 0.03,
    "stabilite_min": 0.95,
    "auc_min": 0.90,
}


class DonneesInsuffisantes(Exception):
    """Apprentissage refusé : pas assez de données exploitables."""

    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = details or {}


# ---------------------------------------------------------------------------
# Préparation
# ---------------------------------------------------------------------------

def preparer(jours):
    """Jours importés -> dates, tableaux (avec variables dérivées), années."""
    dates = list(jours["dates"])
    valeurs = ref.variables_derivees(ref.en_tableaux(jours))
    annees = np.array([d.year for d in dates])
    return dates, valeurs, annees


def decouper(annees):
    """Masques chronologiques (apprentissage, évaluation)."""
    toutes = sorted(set(annees.tolist()))
    evaluation = set(toutes[-ANNEES_EVALUATION:]) if len(toutes) > ANNEES_EVALUATION else set()
    masque_eval = np.isin(annees, list(evaluation))
    return ~masque_eval, masque_eval, sorted(set(toutes) - evaluation), sorted(evaluation)


def verifier_donnees(valeurs, masque_app, annees_app):
    """Refus explicite si les données d'apprentissage sont insuffisantes."""
    details = {"annees_apprentissage": len(annees_app), "completude": {}}
    for variable in VARIABLES_JOUR:
        serie = valeurs[variable][masque_app]
        details["completude"][variable] = round(float(np.mean(np.isfinite(serie))), 4) if serie.size else 0.0
    if len(annees_app) < ANNEES_APPRENTISSAGE_MIN:
        raise DonneesInsuffisantes(
            f"{len(annees_app)} année(s) d'apprentissage : au moins "
            f"{ANNEES_APPRENTISSAGE_MIN} sont nécessaires.", details)
    faibles = {v: c for v, c in details["completude"].items() if c < COMPLETUDE_MIN}
    if faibles:
        raise DonneesInsuffisantes(
            "Complétude insuffisante (minimum "
            f"{COMPLETUDE_MIN:.0%}) : " + ", ".join(f"{v} {c:.1%}" for v, c in faibles.items()),
            details)
    return details


# ---------------------------------------------------------------------------
# Scores et calibration
# ---------------------------------------------------------------------------

def nouveau_modele(graine=GRAINE, nb_exemples=None):
    taille = MAX_SAMPLES if nb_exemples is None else min(MAX_SAMPLES, nb_exemples)
    return IsolationForest(n_estimators=N_ARBRES, max_samples=taille,
                           contamination="auto", random_state=graine, n_jobs=1)


def scores(modele, X):
    """Score d'anomalie : plus il est élevé, plus le jour est atypique."""
    return -modele.score_samples(X)


def grille_scores(scores_apprentissage):
    return np.percentile(scores_apprentissage, GRILLE_SCORES)


def centile_score(grille, score):
    """Part (%) des jours d'apprentissage dont le score est inférieur."""
    if score <= grille[0]:
        return 0.0
    if score >= grille[-1]:
        return 100.0
    uniques, positions = np.unique(grille, return_index=True)
    return round(float(np.interp(score, uniques, GRILLE_SCORES[positions])), 2)


CENTILES_DEFAUT = (CENTILE_INFORMATION, CENTILE_A_VERIFIER, CENTILE_IMPORTANTE)


def seuils_depuis(grille, centiles=CENTILES_DEFAUT):
    def a(centile):
        return float(np.interp(centile, GRILLE_SCORES, grille))
    return {
        "information": a(centiles[0]),
        "a_verifier": a(centiles[1]),
        "importante": a(centiles[2]),
    }


# ---------------------------------------------------------------------------
# Évaluation sur les années indépendantes
# ---------------------------------------------------------------------------

def _injecter(valeurs, reference, dates, indices, type_injection):
    """Copie des valeurs brutes avec une anomalie SYNTHÉTIQUE aux indices
    donnés (en mémoire uniquement : jamais enregistrée)."""
    v = {k: np.array(valeurs[k], dtype=float, copy=True) for k in VARIABLES_JOUR}
    clim = ref.jours_climatologiques([dates[i] for i in indices])
    r = reference["variables"]
    for i, c in zip(indices, clim):
        k = int(c) - 1
        if type_injection == "vague_de_chaleur":
            for t in ("t_min", "t_max", "t_moy"):
                v[t][i] += 7.0
        elif type_injection == "froid_inhabituel":
            for t in ("t_min", "t_max", "t_moy"):
                v[t][i] -= 7.0
        elif type_injection == "pluie_extreme":
            v["precip"][i] = max(float(r["precip"]["grille"][k, 99]) * 1.5, 40.0)
        elif type_injection == "vent_violent":
            v["vent_max"][i] = float(r["vent_max"]["grille"][k, 99]) * 1.6
        elif type_injection == "combinaison_atypique":
            # Chaque variable reste sous 2,5 écarts robustes (invisible pour
            # un contrôle variable par variable), mais leur COMBINAISON
            # (chaud, humide et venté le même jour) est inhabituelle.
            v["t_max"][i] += 2.2 * max(float(r["t_max"]["mad"][k]), ref.PLANCHER_MAD["t_max"])
            v["t_moy"][i] += 1.5 * max(float(r["t_moy"]["mad"][k]), ref.PLANCHER_MAD["t_moy"])
            v["hr_moy"][i] = min(100.0, v["hr_moy"][i] + 2.2 * max(float(r["hr_moy"]["mad"][k]),
                                                                    ref.PLANCHER_MAD["hr_moy"]))
            v["vent_max"][i] += 2.2 * max(float(r["vent_max"]["mad"][k]), ref.PLANCHER_MAD["vent_max"])
    return ref.variables_derivees(v)


TYPES_INJECTION = ("vague_de_chaleur", "froid_inhabituel", "pluie_extreme",
                   "vent_violent", "combinaison_atypique")


def _score_univarie(X):
    """Référence statistique : plus grand écart saisonnier absolu du jour."""
    return np.max(np.abs(X[:, :var.NB_BASE]), axis=1)


def _methodes(X_app, graine):
    """Modèles comparés, ajustés sur l'apprentissage. Retourne
    {nom: (fonction_score, scores_apprentissage)}."""
    foret = nouveau_modele(graine, X_app.shape[0]).fit(X_app)
    lof = LocalOutlierFactor(n_neighbors=35, novelty=True).fit(X_app)
    enveloppe = EllipticEnvelope(random_state=graine, contamination=0.01).fit(X_app)
    return {
        "isolation_forest": (lambda X: scores(foret, X), scores(foret, X_app), foret),
        "lof": (lambda X: -lof.score_samples(X), -lof.negative_outlier_factor_, None),
        "enveloppe_elliptique": (lambda X: -enveloppe.score_samples(X),
                                 -enveloppe.score_samples(X_app), None),
        "ecart_saisonnier_univarie": (_score_univarie, _score_univarie(X_app), None),
    }


def evaluer(dates, valeurs, reference, masque_eval, X_app, graine=GRAINE,
            centile_information=CENTILE_INFORMATION):
    """Métriques sur les années d'évaluation (jamais vues à l'apprentissage)."""
    X, valide = var.matrice(dates, valeurs, reference)
    lignes_eval = np.where(masque_eval & valide)[0]
    if lignes_eval.size < 200:
        return {"disponible": False, "raison": "Moins de 200 jours d'évaluation exploitables."}
    X_eval = X[lignes_eval]
    methodes = _methodes(X_app, graine)

    # Jours injectés : espacés d'au moins 5 jours (pas de chevauchement des
    # variables dérivées), choisis avec une graine fixée.
    generateur = np.random.default_rng(graine)
    candidats = lignes_eval[(lignes_eval >= 3)]
    candidats = candidats[::5]
    indices = np.sort(generateur.choice(candidats, size=min(NB_INJECTIONS, candidats.size),
                                        replace=False))

    resultats = {}
    for nom, (fonction, scores_app, _) in methodes.items():
        g = grille_scores(scores_app)
        seuil = float(np.interp(centile_information, GRILLE_SCORES, g))
        s_eval = fonction(X_eval)
        resultat = {
            "seuil": round(seuil, 6),
            "taux_signalement": round(float(np.mean(s_eval >= seuil)), 4),
            "rappel": {},
            "auc": {},
        }
        for type_injection in TYPES_INJECTION:
            v_inj = _injecter(valeurs, reference, dates, indices, type_injection)
            X_inj, valide_inj = var.matrice(dates, v_inj, reference)
            lignes = indices[valide_inj[indices]]
            s_inj = fonction(X_inj[lignes])
            resultat["rappel"][type_injection] = round(float(np.mean(s_inj >= seuil)), 4)
            etiquettes = np.r_[np.zeros(s_eval.size), np.ones(s_inj.size)]
            resultat["auc"][type_injection] = round(float(roc_auc_score(etiquettes, np.r_[s_eval, s_inj])), 4)
        resultat["rappel_moyen"] = round(float(np.mean(list(resultat["rappel"].values()))), 4)
        resultat["auc_moyenne"] = round(float(np.mean(list(resultat["auc"].values()))), 4)
        resultats[nom] = resultat

    # Stabilité de l'Isolation Forest selon la graine.
    principal = methodes["isolation_forest"][0](X_eval)
    seuil_principal = resultats["isolation_forest"]["seuil"]
    correlations, jaccards = [], []
    for decalage in (1, 2):
        autre = nouveau_modele(graine + decalage, X_app.shape[0]).fit(X_app)
        s_autre = scores(autre, X_eval)
        correlations.append(float(spearmanr(principal, s_autre).statistic))
        g_autre = grille_scores(scores(autre, X_app))
        seuil_autre = float(np.interp(centile_information, GRILLE_SCORES, g_autre))
        a, b = principal >= seuil_principal, s_autre >= seuil_autre
        union = np.sum(a | b)
        jaccards.append(float(np.sum(a & b) / union) if union else 1.0)

    foret = resultats["isolation_forest"]
    stabilite = round(min(correlations), 4)
    criteres = {
        "rappel_injections": foret["rappel_moyen"] >= CRITERES_ADOPTION["rappel_injections_min"],
        "taux_signalement": foret["taux_signalement"] <= CRITERES_ADOPTION["taux_signalement_max"],
        "stabilite": stabilite >= CRITERES_ADOPTION["stabilite_min"],
        "auc": foret["auc_moyenne"] >= CRITERES_ADOPTION["auc_min"],
    }
    return {
        "disponible": True,
        "jours_evaluation": int(lignes_eval.size),
        "jours_injectes_par_type": int(indices.size),
        "types_injection": list(TYPES_INJECTION),
        "methodes": resultats,
        "stabilite": {"spearman_min": stabilite,
                      "jaccard_min": round(min(jaccards), 4),
                      "graines": [graine, graine + 1, graine + 2]},
        "criteres": criteres,
        "seuils_criteres": CRITERES_ADOPTION,
        "recommandation": "adoption_possible" if all(criteres.values()) else "a_examiner",
        "avertissement": (
            "Anomalies synthétiques injectées en mémoire pour mesurer le comportement "
            "du modèle ; elles ne sont jamais enregistrées ni présentées comme observées."
        ),
    }


# ---------------------------------------------------------------------------
# Snapshot, fichier et reproductibilité
# ---------------------------------------------------------------------------

def _snapshot(dates, jours_bruts, masque_app):
    """Données d'apprentissage brutes (jours importés), compressées."""
    lignes = np.where(masque_app)[0]
    contenu = {
        "dates": [dates[i].isoformat() for i in lignes],
        "valeurs": {v: [jours_bruts["valeurs"][v][i] for i in lignes] for v in VARIABLES_JOUR},
    }
    return zlib.compress(json_canonique(contenu), 9)


def lire_snapshot(modele_ia):
    modele_ia.exiger_snapshot_integre()
    import json
    contenu = json.loads(zlib.decompress(bytes(modele_ia.jeu_donnees_binaire)).decode("utf-8"))
    contenu["dates"] = [date.fromisoformat(d) for d in contenu["dates"]]
    return contenu


def _serialiser(paquet):
    tampon = io.BytesIO()
    joblib.dump(paquet, tampon, compress=3)
    return tampon.getvalue()


def charger(modele_ia):
    """Paquet du modèle (forêt, référence, grille de scores, seuils), après
    vérification de l'empreinte du fichier."""
    if modele_ia.fichier is None:
        modele_ia = ModeleIA.objects.get(pk=modele_ia.pk)
    if modele_ia.fichier is None:
        raise SnapshotAltereError("Fichier du modèle absent : reconstruction nécessaire.")
    if empreinte_octets(modele_ia.fichier) != modele_ia.empreinte_fichier:
        raise SnapshotAltereError("Le fichier du modèle ne correspond plus à son empreinte.")
    return joblib.load(io.BytesIO(bytes(modele_ia.fichier)))


def apprendre_depuis_jours(dates, jours_bruts, masque_app, graine=GRAINE):
    """Référence + forêt à partir des seuls jours d'apprentissage."""
    valeurs = ref.variables_derivees(ref.en_tableaux(jours_bruts))
    reference = ref.construire_reference(dates, valeurs, masque_app)
    X, valide = var.matrice(dates, valeurs, reference)
    lignes = np.where(masque_app & valide)[0]
    X_app = X[lignes]
    foret = nouveau_modele(graine, X_app.shape[0]).fit(X_app)
    return valeurs, reference, X_app, lignes, foret


def verifier_reproductibilite(modele_ia):
    """Réentraîne à partir du snapshot et compare les scores de contrôle."""
    contenu = lire_snapshot(modele_ia)
    dates = contenu["dates"]
    masque = np.ones(len(dates), dtype=bool)
    _, _, X_app, _, foret = apprendre_depuis_jours(dates, contenu, masque, modele_ia.random_state)
    controle = modele_ia.controle_scores or {}
    attendus = np.array(controle.get("scores", []))
    obtenus = scores(foret, X_app[controle.get("lignes", [])])
    ecart = float(np.max(np.abs(attendus - obtenus))) if attendus.size else None
    return {"identique": ecart is not None and ecart < 1e-9, "ecart_max": ecart}


# ---------------------------------------------------------------------------
# Entraînement complet d'un candidat
# ---------------------------------------------------------------------------

def entrainer(serie, auteur="", graine=GRAINE, journal=None, centiles=CENTILES_DEFAUT,
              origine=None):
    """Entraîne et enregistre un modèle CANDIDAT pour la cellule de `serie`.

    Lève DonneesInsuffisantes (rien n'est enregistré) si les données ne
    permettent pas un apprentissage honnête."""
    journal = journal or (lambda texte: None)
    if serie.nature != NatureSerie.HISTORIQUE:
        raise DonneesInsuffisantes("Un modèle s'entraîne uniquement sur une série historique.")
    jours = charger_jours(serie)
    dates, valeurs, annees = preparer(jours)
    masque_app, masque_eval, annees_app, annees_eval = decouper(annees)
    details = verifier_donnees(valeurs, masque_app, annees_app)
    journal(f"  apprentissage {annees_app[0]}–{annees_app[-1]}, évaluation "
            f"{annees_eval[0] if annees_eval else '—'}–{annees_eval[-1] if annees_eval else '—'}")

    _, reference, X_app, lignes_app, foret = apprendre_depuis_jours(
        dates, jours, masque_app, graine)
    if X_app.shape[0] < 365 * ANNEES_APPRENTISSAGE_MIN * COMPLETUDE_MIN:
        raise DonneesInsuffisantes(
            f"Seulement {X_app.shape[0]} jours complets d'apprentissage.", details)
    s_app = scores(foret, X_app)
    grille = grille_scores(s_app)
    seuils = seuils_depuis(grille, centiles)
    journal(f"  {X_app.shape[0]} jours d'apprentissage, seuil (centile {centiles[0]}) = {seuils['information']:.4f}")

    evaluation = evaluer(dates, valeurs, reference, masque_eval, X_app, graine,
                         centile_information=centiles[0])
    journal("  évaluation : " + (
        f"rappel {evaluation['methodes']['isolation_forest']['rappel_moyen']:.0%}, "
        f"taux de signalement {evaluation['methodes']['isolation_forest']['taux_signalement']:.1%}, "
        f"stabilité {evaluation['stabilite']['spearman_min']:.3f}"
        if evaluation.get("disponible") else evaluation.get("raison", "indisponible")))

    generateur = np.random.default_rng(graine)
    lignes_controle = sorted(generateur.choice(X_app.shape[0], size=min(NB_CONTROLE, X_app.shape[0]),
                                               replace=False).tolist())
    paquet = {
        "foret": foret,
        "reference": reference,
        "grille_scores": grille,
        "seuils": seuils,
        "caracteristiques": list(var.NOMS),
        "groupes": {k: list(v) for k, v in var.GROUPES.items()},
        "version_pretraitement": VERSION_PRETRAITEMENT,
    }
    jours_app = {"dates": dates, "valeurs": jours["valeurs"]}
    versions = {
        "python": platform.python_version(), "scikit-learn": sklearn.__version__,
        "numpy": np.__version__, "scipy": scipy.__version__, "joblib": joblib.__version__,
    }
    with transaction.atomic():
        version = (ModeleIA.objects.filter(type=TypeModeleIA.ISOLATION_FOREST,
                                           cle_cellule=serie.cle_cellule)
                   .order_by("-version").values_list("version", flat=True).first() or 0) + 1
        modele_ia = ModeleIA(
            type=TypeModeleIA.ISOLATION_FOREST, cle_cellule=serie.cle_cellule,
            version=version, actif=False, decision=DecisionModele.CANDIDAT,
            algorithme=ALGORITHME, version_algorithme=sklearn.__version__,
            version_pretraitement=VERSION_PRETRAITEMENT,
            variables=list(var.NOMS),
            parametres={
                "n_estimators": N_ARBRES, "max_samples": min(MAX_SAMPLES, int(X_app.shape[0])),
                "contamination": "auto (non utilisé : seuils calibrés)",
                "demi_fenetre_saison": ref.DEMI_FENETRE_SAISON,
                "centiles_seuils": list(centiles),
                "origine": origine or {"type": "entrainement"},
                "seuils_scores": {k: round(v, 6) for k, v in seuils.items()},
                "serie_uuid": str(serie.uuid),
                "serie_periode": [serie.periode_debut.isoformat(), serie.periode_fin.isoformat()],
                "annees_apprentissage": annees_app,
                "annees_evaluation": annees_eval,
                "completude_apprentissage": details["completude"],
                "groupes_explication": {k: list(v) for k, v in var.GROUPES.items()},
            },
            random_state=graine,
            versions_bibliotheques=versions,
            periode_debut=date(annees_app[0], 1, 1),
            periode_fin=date(annees_app[-1], 12, 31),
            sources_variables=serie.sources_variables,
            seuil=round(seuils["information"], 6),
            metriques={
                "jours_apprentissage": int(X_app.shape[0]),
                "evaluation": evaluation,
            },
            controle_scores={
                "lignes": lignes_controle,
                "scores": [float(s_app[i]) for i in lignes_controle],
            },
            jeu_donnees_binaire=_snapshot(dates, jours_app, masque_app),
            format_jeu_donnees=FORMAT_SNAPSHOT,
            nb_exemples=int(X_app.shape[0]),
            fichier=_serialiser(paquet),
            cree_par=auteur,
        )
        modele_ia.save()
        JournalModeleIA.objects.create(
            modele=modele_ia, action=ActionModele.CREATION, auteur=auteur or "système",
            commentaire=("Version recalibrée proposée ; adoption soumise à l'administrateur."
                         if origine else
                         "Modèle candidat entraîné ; adoption soumise à l'administrateur."),
            details={"recommandation": evaluation.get("recommandation")},
        )
    return modele_ia
