"""Résumé court et recommandations d'une évaluation de zone (US 5.10).

Présentation uniquement : le texte est construit EXCLUSIVEMENT à partir du
résultat enregistré (score, classe, critères, facteurs, complétude,
fiabilité, référence climatique). Rien n'est recalculé ni estimé, la formule
n'est pas utilisée ici. La génération est déterministe et sans appel réseau :
le résumé reste disponible même si Groq ou une API externe est indisponible.
"""

from ..models import ClasseEvaluation, NiveauFloraison, NiveauRisque, TypeVegetation
from .evaluation import (
    COMPLETUDE_MINIMALE, FRAICHEUR, PLAFOND_RISQUE_CRITIQUE, SEUIL_FACTEUR_DEFAVORABLE,
    SEUIL_FACTEUR_FAVORABLE, SURFACE_REFERENCE_HA,
)

POTENTIEL = {
    ClasseEvaluation.TRES_FAVORABLE: "un potentiel apicole très élevé",
    ClasseEvaluation.FAVORABLE: "un bon potentiel apicole",
    ClasseEvaluation.MOYENNE: "un potentiel apicole moyen",
    ClasseEvaluation.PEU_FAVORABLE: "un potentiel apicole faible",
}
# Formulations des critères (note >= seuil favorable / <= seuil défavorable du moteur).
ATOUTS = {
    "floraison": "une floraison favorable",
    "vegetation": "une végétation favorable aux abeilles",
    "surface": "une surface suffisante",
    "vol": "de bonnes conditions de vol",
    "extremes": "peu d'événements climatiques extrêmes",
    "risque": "un faible risque environnemental",
}
FREINS = {
    "floraison": "une floraison faible",
    "vegetation": "une végétation peu favorable aux abeilles",
    "surface": "une surface réduite",
    "vol": "des conditions de vol limitées",
    "extremes": "des événements climatiques extrêmes fréquents",
    "risque": "un risque environnemental élevé",
}
CRITERES_CLIMATIQUES = ("vol", "extremes")
MAX_ATOUTS, MAX_FREINS, MAX_RECOMMANDATIONS = 3, 2, 3


def _nombre(valeur, decimales=1):
    texte = f"{valeur:.{decimales}f}"
    return texte.replace(".", ",")


def _enumerer(elements):
    elements = list(elements)
    if len(elements) <= 1:
        return "".join(elements)
    return ", ".join(elements[:-1]) + " et " + elements[-1]


def _phrase(texte):
    return texte[:1].upper() + texte[1:]


def _par_impact(criteres, noms, favorable):
    """Critères triés par impact réel sur le score : points apportés
    (poids × note) pour un atout, points perdus (poids × (1 − note)) pour un frein."""
    def impact(nom):
        c = criteres[nom]
        note = (c.get("note_pct") or 0) / 100
        return c.get("poids", 0) * (note if favorable else 1 - note)
    return sorted(noms, key=lambda n: (-impact(n), n))


# ---------------------------------------------------------------------------
# Lecture de chaque critère : une phrase courte par critère
# ---------------------------------------------------------------------------
# La phrase décrit la valeur ENREGISTRÉE (critère du résultat) et sa note,
# lue avec les mêmes seuils que le moteur (favorable >= 0,7, défavorable
# <= 0,4). Rien n'est recalculé : ni la note, ni le score.

ETAT_FAVORABLE, ETAT_INTERMEDIAIRE, ETAT_DEFAVORABLE, ETAT_ABSENT = (
    "favorable", "intermediaire", "defavorable", "absent")

LECTURE_FLORAISON = {
    NiveauFloraison.ABONDANTE: "Floraison abondante : un bon potentiel de ressources florales pour les abeilles.",
    NiveauFloraison.MOYENNE: "Floraison moyenne : des ressources florales correctes, sans être abondantes.",
    NiveauFloraison.FAIBLE: "Floraison faible : peu de ressources florales disponibles pour les abeilles.",
    NiveauFloraison.ABSENTE: "Floraison absente : aucune ressource florale relevée sur la zone.",
}
LECTURE_VEGETATION = {
    ETAT_FAVORABLE: "un milieu favorable aux abeilles",
    ETAT_INTERMEDIAIRE: "un milieu moyennement favorable aux abeilles",
    ETAT_DEFAVORABLE: "un milieu peu favorable aux abeilles",
}
LECTURE_RISQUE = {
    NiveauRisque.FAIBLE: "Risque environnemental faible : aucune menace notable n'est signalée sur la zone.",
    NiveauRisque.MOYEN: "Risque environnemental moyen : une vigilance régulière est conseillée.",
    NiveauRisque.ELEVE: "Risque environnemental élevé : il pèse fortement sur l'évaluation de la zone.",
}


def _etat(note):
    if note is None:
        return ETAT_ABSENT
    if note >= SEUIL_FACTEUR_FAVORABLE:
        return ETAT_FAVORABLE
    if note <= SEUIL_FACTEUR_DEFAVORABLE:
        return ETAT_DEFAVORABLE
    return ETAT_INTERMEDIAIRE


def _nombre_court(valeur):
    """8 → « 8 », 7.5 → « 7,5 » (une décimale au plus, virgule française)."""
    texte = _nombre(valeur)
    return texte[:-2] if texte.endswith(",0") else texte


def _libelle_choix(choix, valeur):
    try:
        return choix(valeur).label
    except ValueError:
        return str(valeur)


def _phrase_critere(nom, critere, etat, evaluation):
    valeur = critere.get("valeur")
    if nom == "floraison":
        return LECTURE_FLORAISON.get(valeur) or critere.get("detail", "")
    if nom == "vegetation":
        return (f"Végétation de type « {_libelle_choix(TypeVegetation, valeur)} » : "
                f"{LECTURE_VEGETATION[etat]}.")
    if nom == "surface":
        surface = f"Surface de {_nombre_court(valeur)} ha"
        reference = _nombre_court(SURFACE_REFERENCE_HA)
        if valeur >= SURFACE_REFERENCE_HA:
            return f"{surface} : suffisante pour obtenir la note maximale (à partir de {reference} ha)."
        if etat == ETAT_FAVORABLE:
            return f"{surface} : une surface confortable, proche de la référence de {reference} ha."
        if etat == ETAT_INTERMEDIAIRE:
            return f"{surface} : une surface moyenne au regard de la référence de {reference} ha."
        return f"{surface} : une surface réduite au regard de la référence de {reference} ha."
    if nom == "vol":
        # Même arrondi que le détail du moteur (pourcentage entier).
        part = f"{valeur * 100:.0f} % des heures de jour permettent le vol des abeilles"
        return {
            ETAT_FAVORABLE: f"Conditions de vol favorables : {part}.",
            ETAT_INTERMEDIAIRE: f"Conditions de vol moyennes : {part}.",
            ETAT_DEFAVORABLE: f"Conditions de vol limitées : seulement {part}.",
        }[etat]
    if nom == "extremes":
        jours = f"{_nombre_court(valeur)} jour(s) de gel ou de forte chaleur par an"
        return {
            ETAT_FAVORABLE: f"Peu d'événements climatiques extrêmes : {jours}.",
            ETAT_INTERMEDIAIRE: f"Événements climatiques extrêmes modérés : {jours}.",
            ETAT_DEFAVORABLE: f"Événements climatiques extrêmes fréquents : {jours}, un stress important pour les colonies.",
        }[etat]
    if nom == "risque":
        if valeur == NiveauRisque.CRITIQUE:
            plafond = _nombre(PLAFOND_RISQUE_CRITIQUE, 0)
            if evaluation.get("plafond_critique"):
                return (f"Risque critique : le score final est plafonné à {plafond}/100 "
                        f"conformément à la règle métier.")
            return (f"Risque critique : la règle métier plafonne le score à {plafond}/100 ; "
                    f"ici, le score était déjà inférieur à ce plafond.")
        return LECTURE_RISQUE.get(valeur) or critere.get("detail", "")
    return critere.get("detail", "")


def lire_criteres(evaluation):
    """[{"nom", "libelle", "etat", "phrase", "prudence"}] dans l'ordre des critères.

    `prudence` signale une référence climatique ancienne pour un critère
    climatique (phrase complémentaire, None sinon).
    """
    climats = evaluation.get("climat_criteres") or {}
    periodes_signalees = set()   # une même référence ancienne n'est signalée qu'une fois
    lectures = []
    for critere in evaluation["criteres"]:
        nom = critere["nom"]
        disponible = critere.get("disponible") and critere.get("note") is not None
        etat = _etat(critere.get("note")) if disponible else ETAT_ABSENT
        if not disponible:
            motif = critere.get("motif_absence") or "Donnée non disponible."
            phrase = f"{critere['libelle']} : non pris en compte. {motif}"
        else:
            phrase = _phrase_critere(nom, critere, etat, evaluation)
        prudence = None
        climat = climats.get(nom) or {}
        if (disponible and nom in CRITERES_CLIMATIQUES and climat.get("ancienne")
                and climat.get("periode") not in periodes_signalees):
            periodes_signalees.add(climat.get("periode"))
            prudence = (f"Données climatiques anciennes ({climat.get('periode')}) : "
                        f"à interpréter avec prudence.")
        lectures.append({"nom": nom, "libelle": critere["libelle"], "etat": etat,
                         "phrase": phrase, "prudence": prudence})
    return lectures


def resumer(evaluation, a_jour=True):
    """{"texte", "points_forts", "limites", "manques", "recommandations",
    "criteres"} ou None (`criteres` : voir lire_criteres).

    `evaluation` : dictionnaire de service_evaluation.presenter().
    """
    if evaluation is None:
        return None
    criteres = {c["nom"]: c for c in evaluation["criteres"]}
    favorables = [n for n in evaluation.get("noms_favorables", []) if n in criteres]
    defavorables = [n for n in evaluation.get("noms_defavorables", []) if n in criteres]
    manquants = [n for n in evaluation.get("noms_manquants", []) if n in criteres]
    atouts = _par_impact(criteres, favorables, True)[:MAX_ATOUTS]
    freins = _par_impact(criteres, defavorables, False)[:MAX_FREINS]
    score, completude = evaluation["score"], evaluation["completude"]
    climat = evaluation.get("climat") or {}
    coefficient = evaluation.get("coefficient_fraicheur")

    phrases = []
    if score is None:
        phrases.append(
            f"Les données disponibles ne suffisent pas pour noter cette zone : "
            f"{_nombre(completude, 0)} % des critères (en poids) sont renseignés, "
            f"il en faut au moins {_nombre(COMPLETUDE_MINIMALE, 0)} %."
        )
    else:
        debut = (f"Cette zone présente {POTENTIEL[evaluation['classe']]} "
                 f"({_nombre(score)}/100)")
        if atouts:
            # Classe peu favorable : les atouts n'expliquent pas le résultat.
            lien = " malgré " if evaluation["classe"] == ClasseEvaluation.PEU_FAVORABLE else " grâce à "
            debut += lien + _enumerer(ATOUTS[n] for n in atouts)
        phrases.append(debut + ".")
        if evaluation.get("plafond_critique"):
            phrases.append(
                f"Un risque environnemental critique plafonne en effet son score "
                f"à {_nombre(PLAFOND_RISQUE_CRITIQUE, 0)}/100, conformément à la règle métier."
            )
        elif freins:
            phrases.append("Son score est limité par " + _enumerer(FREINS[n] for n in freins) + ".")

    remarques = []
    if score is not None and evaluation.get("partielle"):
        remarques.append(
            f"l'évaluation reste partielle ({_nombre(completude, 0)} % des critères), "
            + _enumerer(criteres[n]["libelle"].lower() for n in manquants)
            + (" non disponibles" if len(manquants) > 1 else " non disponible")
        )
    if climat.get("ancienne"):
        remarques.append(f"la référence climatique est ancienne ({climat.get('periode')})")
    releve_ancien = coefficient is not None and coefficient < 1
    if releve_ancien:
        # Coefficients du moteur : 1 jusqu'à 30 jours, 0,7 jusqu'à 90 jours, 0,4 au-delà ou sans date.
        (jours_1, _), (jours_2, coefficient_2) = FRAICHEUR
        if coefficient >= coefficient_2:
            remarques.append(f"le relevé de terrain date de plus de {jours_1} jours")
        else:
            remarques.append(f"le relevé de terrain date de plus de {jours_2} jours ou n'est pas daté")
    if remarques:
        phrases.append(_phrase("À noter : " + " ; ".join(remarques) + "."))

    recommandations = []
    if not a_jour:
        recommandations.append("Les données de la zone ont changé depuis le calcul : relancer l'évaluation.")
    if any(n in CRITERES_CLIMATIQUES for n in manquants):
        recommandations.append("Ajouter une référence climatique historique (au moins 10 ans) couvrant la zone.")
    for n in manquants:
        if n not in CRITERES_CLIMATIQUES:
            recommandations.append(f"Renseigner « {criteres[n]['libelle'].lower()} » dans la fiche de la zone.")
    if releve_ancien:
        recommandations.append("Effectuer un nouveau relevé de terrain pour rétablir la fiabilité.")
    if climat.get("ancienne"):
        recommandations.append("Utiliser une référence climatique plus récente.")
    if evaluation.get("plafond_critique"):
        recommandations.append("Vérifier le risque environnemental critique avant toute installation de ruches.")
    if not recommandations and score is not None:
        classe = evaluation["classe"]
        if classe in (ClasseEvaluation.TRES_FAVORABLE, ClasseEvaluation.FAVORABLE):
            recommandations.append("Zone à privilégier pour installer ou maintenir des ruches.")
        elif classe == ClasseEvaluation.MOYENNE:
            recommandations.append(
                "Zone utilisable avec un suivi régulier"
                + (f", en surveillant {_enumerer(FREINS[n] for n in freins)}." if freins else "."))
        else:
            recommandations.append("Zone peu adaptée en l'état : privilégier les zones mieux classées.")

    return {
        "texte": " ".join(phrases),
        "points_forts": [criteres[n]["libelle"] for n in atouts],
        "limites": [criteres[n]["libelle"] for n in freins],
        "manques": [criteres[n]["libelle"] for n in manquants],
        "recommandations": recommandations[:MAX_RECOMMANDATIONS],
        "criteres": lire_criteres(evaluation),
    }
