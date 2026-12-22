"""Moteur d'évaluation EXPERTE d'une zone (US 5.10).

Fonction pure : aucune requête en base, aucun appel réseau. Elle reçoit les
entrées d'une zone (relevé saisi + statistiques climatiques déjà stockées) et
renvoie un résultat entièrement déterministe et explicable.

Règles (conception validée) :
- score sur 100 = moyenne pondérée des notes (0 à 1) des critères DISPONIBLES ;
  une donnée manquante n'est jamais comptée comme une note nulle ;
- complétude = part des pondérations réellement évaluées ;
  complétude < 70 % => « Données insuffisantes », aucun score ;
- risque Critique => score plafonné à 39/100 ;
- fiabilité = complétude × fraîcheur du relevé (1 ; 0,7 ; 0,4) ;
- classes : >= 75 très favorable, 60–74 favorable, 40–59 moyenne, < 40 peu
  favorable.
"""

import math
from dataclasses import dataclass, field

from ..models import (
    ClasseEvaluation,
    NiveauFloraison,
    NiveauRisque,
    RELEVE_ANCIEN_JOURS,
    TypeVegetation,
)

VERSION_FORMULE = "expert-1.0"
VERSION_CRITERES = "crit-1.0"

# Pondérations expertes DÉFINITIVES (validées, total 100). Ne pas modifier
# sans nouvelle validation.
POIDS_EXPERTS = {
    "floraison": 25,
    "vegetation": 25,
    "surface": 20,
    "vol": 15,
    "extremes": 10,
    "risque": 5,
}
ORDRE_CRITERES = tuple(POIDS_EXPERTS)

LIBELLES = {
    "floraison": "Floraison",
    "vegetation": "Type de végétation",
    "surface": "Surface de la zone",
    "vol": "Conditions climatiques favorables au vol",
    "extremes": "Événements climatiques extrêmes",
    "risque": "Niveau de risque environnemental",
}

# Notes (0 à 1) par valeur saisie.
NOTES_FLORAISON = {
    NiveauFloraison.ABSENTE: 0.0,
    NiveauFloraison.FAIBLE: 0.35,
    NiveauFloraison.MOYENNE: 0.70,
    NiveauFloraison.ABONDANTE: 1.0,
}
# PROVISOIRE — notes indicatives, non validées scientifiquement (à confirmer
# par des sources apicoles ou par l'apprentissage des préférences).
NOTES_VEGETATION = {
    TypeVegetation.VERGER: 1.0,
    TypeVegetation.PRAIRIE: 0.9,
    TypeVegetation.MAQUIS: 0.85,
    TypeVegetation.FORET: 0.6,
    TypeVegetation.CULTURE: 0.5,
    TypeVegetation.AUTRE: 0.4,
}
NOTES_RISQUE = {
    NiveauRisque.FAIBLE: 1.0,
    NiveauRisque.MOYEN: 0.6,
    NiveauRisque.ELEVE: 0.25,
    NiveauRisque.CRITIQUE: 0.0,
}

SURFACE_REFERENCE_HA = 10.0        # surface donnant la note maximale
# PROVISOIRE — bornes de la part d'heures favorables au vol (à recalibrer).
VOL_PROPORTION_MIN = 0.20
VOL_PROPORTION_MAX = 0.60
# PROVISOIRE — formule linéaire 1 − (gel + chaleur) / 60 ; gel et chaleur
# comptent autant ; définitions exactes du gel et de la forte chaleur à fixer
# (elles dépendront de la commande de préparation des statistiques).
EXTREMES_JOURS_MAX = 60
PLAFOND_RISQUE_CRITIQUE = 39.0
COMPLETUDE_MINIMALE = 70.0
SEUILS_CLASSES = (
    (75.0, ClasseEvaluation.TRES_FAVORABLE),
    (60.0, ClasseEvaluation.FAVORABLE),
    (40.0, ClasseEvaluation.MOYENNE),
)
SEUIL_FACTEUR_FAVORABLE = 0.7
SEUIL_FACTEUR_DEFAVORABLE = 0.4
# PROVISOIRE — fraîcheur du relevé : (ancienneté maximale en jours, coefficient).
FRAICHEUR = ((RELEVE_ANCIEN_JOURS, 1.0), (90, 0.7))
FRAICHEUR_MINIMALE = 0.4


@dataclass
class ResultatEvaluation:
    score: float | None
    classe: str
    completude: float
    fiabilite: float
    coefficient_fraicheur: float
    plafond_applique: bool
    criteres: dict
    favorables: list = field(default_factory=list)
    defavorables: list = field(default_factory=list)
    manquants: list = field(default_factory=list)
    risques: list = field(default_factory=list)


def _fini(valeur, minimum=None):
    """Nombre fini (et >= minimum le cas échéant), sinon None : une valeur non
    numérique, infinie ou hors domaine est traitée comme MANQUANTE, jamais 0."""
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    if not math.isfinite(valeur) or (minimum is not None and valeur < minimum):
        return None
    return float(valeur)


def _borner(valeur, minimum=0.0, maximum=1.0):
    return max(minimum, min(maximum, valeur))


def _critere(nom, note, valeur, detail, motif_absence=None):
    disponible = note is not None
    poids = POIDS_EXPERTS[nom]
    return {
        "libelle": LIBELLES[nom],
        "poids": poids,
        "disponible": disponible,
        "valeur": valeur,
        "note": round(note, 4) if disponible else None,
        "contribution": round(poids * note, 4) if disponible else None,
        "detail": detail,
        "motif_absence": None if disponible else motif_absence,
    }


def noter_criteres(entrees):
    """Note (0 à 1) de chaque critère, ou None s'il ne peut pas être évalué."""
    criteres = {}

    floraison = entrees.get("niveauFloraison")
    criteres["floraison"] = _critere(
        "floraison", NOTES_FLORAISON.get(floraison), floraison,
        f"Floraison « {NiveauFloraison(floraison).label} »" if floraison in NOTES_FLORAISON else "",
        "Niveau de floraison non renseigné ou inconnu.",
    )

    vegetation = entrees.get("typeVegetation")
    criteres["vegetation"] = _critere(
        "vegetation", NOTES_VEGETATION.get(vegetation), vegetation,
        f"Végétation de type « {TypeVegetation(vegetation).label} »"
        if vegetation in NOTES_VEGETATION else "",
        "Type de végétation non renseigné ou inconnu.",
    )

    surface = entrees.get("surface")
    surface_valide = _fini(surface) is not None and surface > 0
    criteres["surface"] = _critere(
        "surface",
        _borner(surface / SURFACE_REFERENCE_HA) if surface_valide else None,
        surface,
        f"Surface de {surface:.1f} ha (note maximale à partir de "
        f"{SURFACE_REFERENCE_HA:.0f} ha)" if surface_valide else "",
        "Surface non renseignée ou invalide.",
    )

    vol = entrees.get("vol")
    p = _fini((vol or {}).get("proportion"), minimum=0)
    if p is not None and p <= 1:
        note_vol = _borner(
            (p - VOL_PROPORTION_MIN) / (VOL_PROPORTION_MAX - VOL_PROPORTION_MIN)
        )
        detail_vol = (
            f"{p * 100:.0f} % des heures de jour favorables au vol "
            f"(réanalyse {vol.get('source_libelle', '')}, {vol.get('periode', '')})"
        )
    else:
        note_vol, p, detail_vol = None, None, ""
    criteres["vol"] = _critere(
        "vol", note_vol, p, detail_vol,
        "Aucune référence climatique historique exploitable pour cette zone.",
    )

    extremes = entrees.get("extremes")
    jours = _fini((extremes or {}).get("jours_par_an"), minimum=0)
    if jours is not None:
        note_ext = _borner(1 - jours / EXTREMES_JOURS_MAX)
        detail_ext = (
            f"{jours:.1f} jours de gel ou de forte chaleur par an "
            f"(réanalyse {extremes.get('source_libelle', '')}, {extremes.get('periode', '')})"
        )
    else:
        note_ext, jours, detail_ext = None, None, ""
    criteres["extremes"] = _critere(
        "extremes", note_ext, jours, detail_ext,
        "Aucune référence climatique historique exploitable pour cette zone.",
    )

    risque = entrees.get("niveauRisque") or None
    criteres["risque"] = _critere(
        "risque", NOTES_RISQUE.get(risque), risque,
        f"Risque « {NiveauRisque(risque).label} »" if risque in NOTES_RISQUE else "",
        "Niveau de risque non renseigné.",
    )
    return criteres


def classer(score):
    if score is None:
        return ClasseEvaluation.DONNEES_INSUFFISANTES
    for seuil, classe in SEUILS_CLASSES:
        if score >= seuil:
            return classe
    return ClasseEvaluation.PEU_FAVORABLE


def coefficient_fraicheur(age_jours):
    """1 si relevé <= 30 j, 0,7 jusqu'à 90 j, 0,4 au-delà ou si inconnu."""
    if age_jours is None:
        return FRAICHEUR_MINIMALE
    for maximum, coefficient in FRAICHEUR:
        if age_jours <= maximum:
            return coefficient
    return FRAICHEUR_MINIMALE


def evaluer(entrees):
    """Évalue une zone à partir de ses entrées (dict). Résultat déterministe."""
    criteres = noter_criteres(entrees)
    poids_total = sum(POIDS_EXPERTS.values())
    disponibles = [c for c in criteres.values() if c["disponible"]]
    poids_disponibles = sum(c["poids"] for c in disponibles)
    completude = round(100.0 * poids_disponibles / poids_total, 1)

    plafond = False
    if completude < COMPLETUDE_MINIMALE or not poids_disponibles:
        score = None
    else:
        score = 100.0 * sum(c["poids"] * c["note"] for c in disponibles) / poids_disponibles
        if entrees.get("niveauRisque") == NiveauRisque.CRITIQUE and score > PLAFOND_RISQUE_CRITIQUE:
            score = PLAFOND_RISQUE_CRITIQUE
            plafond = True
        score = round(score, 1)

    fraicheur = coefficient_fraicheur(entrees.get("age_releve_jours"))
    fiabilite = round(completude * fraicheur, 1)

    favorables = [n for n, c in criteres.items()
                  if c["disponible"] and c["note"] >= SEUIL_FACTEUR_FAVORABLE]
    defavorables = [n for n, c in criteres.items()
                    if c["disponible"] and c["note"] <= SEUIL_FACTEUR_DEFAVORABLE]
    manquants = [n for n, c in criteres.items() if not c["disponible"]]

    risques = []
    if score is None:
        risques.append(
            f"Données insuffisantes : seulement {completude:.0f} % des critères "
            f"évalués (minimum {COMPLETUDE_MINIMALE:.0f} %)."
        )
    if plafond:
        risques.append(
            f"Risque environnemental critique : score plafonné à "
            f"{PLAFOND_RISQUE_CRITIQUE:.0f}/100."
        )
    age = entrees.get("age_releve_jours")
    if age is None:
        risques.append("Date du relevé inconnue : fiabilité réduite.")
    elif age > RELEVE_ANCIEN_JOURS:
        risques.append(f"Relevé ancien ({age} jours) : fiabilité réduite.")
    anciennes = {
        (entrees.get(n) or {}).get("periode")
        for n in ("vol", "extremes")
        if criteres[n]["disponible"] and (entrees.get(n) or {}).get("ancienne")
    }
    for periode in sorted(p for p in anciennes if p):
        risques.append(
            f"Référence climatique ancienne (période {periode}, terminée depuis "
            f"plus de 15 ans) : le climat actuel peut avoir changé."
        )
    if any(criteres[n]["disponible"] for n in ("vol", "extremes")):
        risques.append(
            "Les critères climatiques proviennent d'une réanalyse régionale "
            "(maille de plusieurs kilomètres) : ils ne décrivent pas le "
            "microclimat exact de la zone."
        )

    return ResultatEvaluation(
        score=score,
        classe=classer(score),
        completude=completude,
        fiabilite=fiabilite,
        coefficient_fraicheur=fraicheur,
        plafond_applique=plafond,
        criteres=criteres,
        favorables=favorables,
        defavorables=defavorables,
        manquants=manquants,
        risques=risques,
    )


def _nombre(valeur, decimales=1):
    return f"{valeur:.{decimales}f}".replace(".", ",")


def expliquer(resultat):
    """Explication déterministe en français, fondée uniquement sur le résultat."""
    c = resultat.criteres
    classe = ClasseEvaluation(resultat.classe).label
    if resultat.score is None:
        phrases = [
            f"Évaluation impossible : données insuffisantes "
            f"({_nombre(resultat.completude, 0)} % des critères évalués)."
        ]
    else:
        phrases = [f"Score de {_nombre(resultat.score)}/100 : zone « {classe.lower()} »."]
        part = (
            "tous les critères" if not resultat.manquants
            else f"{_nombre(resultat.completude, 0)} % des pondérations"
        )
        phrases.append(f"Le score est calculé sur {part}.")
    if resultat.favorables:
        phrases.append(
            "Points forts : "
            + " ; ".join(f"{c[n]['detail']} ({_nombre(c[n]['note'] * 100, 0)} %)"
                         for n in resultat.favorables) + "."
        )
    if resultat.defavorables:
        phrases.append(
            "Points faibles : "
            + " ; ".join(f"{c[n]['detail']} ({_nombre(c[n]['note'] * 100, 0)} %)"
                         for n in resultat.defavorables) + "."
        )
    if resultat.manquants:
        phrases.append(
            "Critères non évalués : "
            + " ; ".join(f"{c[n]['libelle'].lower()} ({c[n]['motif_absence'].rstrip('.')})"
                         for n in resultat.manquants) + "."
        )
    phrases.extend(resultat.risques)
    phrases.append(
        f"Fiabilité : {_nombre(resultat.fiabilite, 0)} % "
        f"(complétude {_nombre(resultat.completude, 0)} % × fraîcheur du relevé "
        f"{_nombre(resultat.coefficient_fraicheur)})."
    )
    return " ".join(phrases)
