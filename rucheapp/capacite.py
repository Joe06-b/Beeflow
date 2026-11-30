"""Règles métier de suivi de l'occupation des ruches.

Ces seuils opérationnels sont des valeurs d'aide à la décision, pas des
capacités physiques exactes. Ils restent centralisés pour pouvoir être ajustés
avec un apiculteur référent sans modifier les vues ni les templates.
"""

from .models import TypeRuche


CAPACITES_REFERENCE_PAR_TYPE = {
    TypeRuche.DADANT: 50_000,
    TypeRuche.LANGSTROTH: 50_000,
    TypeRuche.WARRE: 40_000,
    TypeRuche.KENYANE: 30_000,
    TypeRuche.TRADITIONNELLE: 30_000,
    # Seuil général appliqué quand l'apiculteur choisit le type « Autre ».
    TypeRuche.AUTRE: 50_000,
}


def calculer_capacite_occupation(ruche):
    """Construit les indicateurs de capacité sans modifier la ruche."""
    population = max(ruche.nombre_abeilles or 0, 0)
    capacite_reference = CAPACITES_REFERENCE_PAR_TYPE.get(ruche.type_ruche)

    if not isinstance(capacite_reference, (int, float)) or capacite_reference <= 0:
        return {
            "disponible": False,
            "population": population,
            "capacite_reference": None,
            "capacite_restante": None,
            "taux_occupation": None,
            "progression": 0,
            "angle_jauge": 0,
            "etat": "Capacité non renseignée",
            "classe_etat": "is-unavailable",
            "avertissement": "",
            "recommandation": (
                "Aucun seuil automatique fiable n'est défini pour ce type de ruche. "
                "Contrôlez les cadres ou rayons occupés et faites valider un seuil "
                "adapté aux dimensions réelles par l'apiculteur."
            ),
        }

    taux = population / capacite_reference * 100
    taux_arrondi = round(taux, 1)
    progression = min(max(round(taux), 0), 100)

    if taux < 50:
        etat = "Faiblement occupée"
        classe_etat = "is-low"
        avertissement = ""
        recommandation = (
            "La colonie reste sous le seuil de référence. Surveillez sa croissance "
            "et confirmez l'espace disponible en inspectant les cadres occupés."
        )
    elif taux < 80:
        etat = "Occupation normale"
        classe_etat = "is-normal"
        avertissement = ""
        recommandation = (
            "Le niveau d'occupation estimé est équilibré. Poursuivez le suivi de la "
            "population et des cadres couverts d'abeilles."
        )
    elif taux < 100:
        etat = "Presque pleine"
        classe_etat = "is-warning"
        avertissement = ""
        recommandation = (
            "La colonie approche du seuil de référence. Inspectez les cadres, préparez "
            "si nécessaire une hausse et surveillez les signes d'essaimage."
        )
    elif population == capacite_reference:
        etat = "Capacité atteinte"
        classe_etat = "is-danger"
        avertissement = (
            "La population a atteint le seuil de référence estimé pour cette ruche."
        )
        recommandation = (
            "Ajoutez rapidement de l'espace disponible et contrôlez les signes "
            "d'essaimage avant toute nouvelle croissance."
        )
    else:
        etat = "Capacité dépassée"
        classe_etat = "is-danger"
        avertissement = (
            "La population dépasse le seuil de référence estimé pour cette ruche."
        )
        recommandation = (
            "Intervenez rapidement : agrandissez la ruche ou répartissez la colonie, "
            "puis vérifiez son état et le risque d'essaimage."
        )

    return {
        "disponible": True,
        "population": population,
        "capacite_reference": int(capacite_reference),
        "capacite_restante": max(int(capacite_reference - population), 0),
        "taux_occupation": taux_arrondi,
        "progression": progression,
        "angle_jauge": round(progression * 3.6),
        "etat": etat,
        "classe_etat": classe_etat,
        "avertissement": avertissement,
        "recommandation": recommandation,
    }
