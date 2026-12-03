from datetime import date
from functools import lru_cache
from pathlib import Path

import joblib

from rucheapp.models import EtatPredit

from .training import MODEL_PATH


class ModelePredictionIndisponible(RuntimeError):
    pass


@lru_cache(maxsize=1)
def charger_modele(chemin_modele=MODEL_PATH):
    chemin_modele = Path(chemin_modele)
    if not chemin_modele.exists():
        raise ModelePredictionIndisponible(
            "Le modele IA est absent. Lancez : py -3.14 manage.py entrainer_modele_ruches"
        )
    try:
        return joblib.load(chemin_modele)
    except Exception as erreur:
        raise ModelePredictionIndisponible(
            "Le modele IA ne peut pas etre charge. Reentrainez-le avec la commande dediee."
        ) from erreur


def predire_etat_ruche(
    *,
    type_ruche,
    race_abeilles,
    date_installation,
    presence_reine,
    nombre_abeilles,
    chemin_modele=MODEL_PATH,
):
    """Applique exactement les transformations apprises puis la Random Forest."""
    if isinstance(date_installation, str):
        date_installation = date.fromisoformat(date_installation)
    anciennete_jours = max((date.today() - date_installation).days, 0)
    entree = [[
        type_ruche,
        race_abeilles,
        int(bool(presence_reine)),
        int(nombre_abeilles),
        anciennete_jours,
    ]]
    pipeline = charger_modele(chemin_modele)
    etat = str(pipeline.predict(entree)[0])
    probabilites_brutes = pipeline.predict_proba(entree)[0]
    probabilites_par_classe = {
        str(classe): round(float(probabilite) * 100, 1)
        for classe, probabilite in zip(pipeline.classes_, probabilites_brutes)
    }
    libelles = dict(EtatPredit.choices)
    probabilites = [
        {
            "valeur": valeur,
            "label": libelles[valeur],
            "pourcentage": probabilites_par_classe.get(valeur, 0.0),
        }
        for valeur in EtatPredit.values
    ]
    classes_css = {
        EtatPredit.BON: "rch-state-bon",
        EtatPredit.A_SURVEILLER: "rch-state-surveillance",
        EtatPredit.RISQUE_ELEVE: "rch-state-risque",
    }
    return {
        "etat": etat,
        "label": libelles[etat],
        "classe_css": classes_css[etat],
        "confiance": probabilites_par_classe[etat],
        "probabilites": probabilites,
        "anciennete_jours": anciennete_jours,
    }

