"""
Orchestration des deux modèles pour Django : lancer une analyse, la convertir en suivi,
et reconstruire les exemples réels (suivis validés) pour le ré-entraînement.
"""
import io
import os

import numpy as np
from django.core.files.base import ContentFile
from django.utils.translation import gettext as _

from ..maladies import fiche_par_slug, trouver_maladie
from . import moteur
from .catalogue import CARACTERISTIQUES, SYMPTOMES_LABELS, vecteur
from .contexte import contexte_ruche

# Niveau de risque prédit -> état de santé proposé (respecte la règle du modèle :
# un état « Critique » ne peut pas avoir un risque « Faible »)
ETAT_POUR_RISQUE = {"Faible": "Bon", "Moyen": "Moyen", "Eleve": "Critique"}


class IAIndisponible(Exception):
    """Le modèle 2 n'est pas installé (fichiers .onnx absents)."""


def _sauver_image(champ, image, nom):
    tampon = io.BytesIO()
    image.save(tampon, format="PNG", optimize=True)
    champ.save(nom, ContentFile(tampon.getvalue()), save=False)


def lancer_analyse(ruche, symptomes, photo=None, observation=""):
    """Exécute le modèle 1 (si photo) puis le modèle 2, enregistre et retourne l'AnalyseIA."""
    from ..models import AnalyseIA, StatutPhoto

    if not moteur.modele2_disponible():
        raise IAIndisponible(_("Le modèle de diagnostic n'est pas installé (SuiviSanitaireApp/ia/modeles/)."))

    analyse = AnalyseIA(ruche=ruche, symptomes=list(symptomes), observation=observation or "")
    ctx = contexte_ruche(ruche)

    # ---------- Modèle 1 : photo ----------
    resultat_photo = None
    if photo:
        resultat_photo = moteur.analyser_photo(photo)
        analyse.statut_photo = resultat_photo["statut"]
        analyse.proba_varroa = resultat_photo["proba_varroa"]
        photo.seek(0)
        analyse.photo.save(os.path.basename(photo.name) or "photo.jpg", photo, save=False)
        if resultat_photo["carte"] is not None:
            _sauver_image(analyse.carte_zones, resultat_photo["carte"], "zones.png")
        if analyse.statut_photo in (StatutPhoto.ANALYSEE, StatutPhoto.INCERTAINE):
            ctx["photo_dispo"] = 1.0
            ctx["proba_varroa"] = float(analyse.proba_varroa)

    # ---------- Modèle 2 : maladie + risque ----------
    x = vecteur(analyse.symptomes, ctx)
    prediction = moteur.predire(x)
    analyse.caracteristiques = {c: float(v) for c, v in zip(CARACTERISTIQUES, x)}
    analyse.maladie_predite = prediction["maladie"]
    analyse.probas_maladies = prediction["probas_maladies"]
    analyse.risque_predit = prediction["risque"]
    analyse.probas_risque = prediction["probas_risque"]
    analyse.explication = {
        "maladie": moteur.expliquer(x, "maladie", prediction["maladie"]),
        "risque": moteur.expliquer(x, "risque", prediction["risque"]),
        "message_photo": resultat_photo["message"] if resultat_photo else "",
    }
    meta2 = moteur.meta("maladie")
    analyse.versions = {
        "modele2": meta2.get("date_entrainement", ""),
        "modele2_reels": meta2.get("n_reels", 0),
        "photo": moteur.meta("varroa").get("date_entrainement", "") if photo else "",
    }
    analyse.save()
    return analyse


def valeurs_initiales_suivi(analyse):
    """Pré-remplissage du formulaire de suivi à partir d'une analyse (l'apiculteur peut tout modifier)."""
    fiche = fiche_par_slug(analyse.maladie_predite) if analyse.maladie_predite != "aucune" else None
    symptomes = [_(SYMPTOMES_LABELS[s]) for s in analyse.symptomes if s in SYMPTOMES_LABELS]
    if analyse.photo_utilisee and analyse.proba_varroa is not None:
        symptomes.append(_("Photo analysée par l'IA : varroa %(p)s") % {"p": f"{analyse.proba_varroa:.0%}"})
    return {
        "ruche": analyse.ruche_id,
        "maladie_detectee": fiche["nom"] if fiche else "",
        "symptomes": "\n".join(symptomes),
        "observation": analyse.observation,
        "niveau_risque": analyse.risque_predit,
        "etat_sante": ETAT_POUR_RISQUE.get(analyse.risque_predit, "Bon"),
    }


def etiquettes_validees(analyse):
    """(maladie, risque) VALIDÉS par l'apiculteur dans le suivi lié, ou None si inutilisable."""
    suivi = analyse.suivi
    if suivi is None or not analyse.caracteristiques:
        return None
    if suivi.maladie_detectee.strip():
        fiche = trouver_maladie(suivi.maladie_detectee)
        if fiche is None:
            return None                     # maladie hors atlas : on ne sait pas l'étiqueter
        maladie = fiche["slug"]
    else:
        maladie = "aucune"
    return maladie, suivi.niveau_risque


def exemples_reels():
    """Vrais exemples étiquetés : X (n, 29), y_maladie, y_risque."""
    from ..models import AnalyseIA

    X, ym, yr = [], [], []
    for analyse in AnalyseIA.objects.filter(suivi__isnull=False).select_related("suivi"):
        etiquettes = etiquettes_validees(analyse)
        if etiquettes is None or any(c not in analyse.caracteristiques for c in CARACTERISTIQUES):
            continue
        X.append([analyse.caracteristiques[c] for c in CARACTERISTIQUES])
        ym.append(etiquettes[0])
        yr.append(etiquettes[1])
    return np.asarray(X, dtype=np.float32).reshape(-1, len(CARACTERISTIQUES)), np.asarray(ym, dtype=object), np.asarray(yr, dtype=object)


def accord(analyses):
    """Taux d'accord entre l'IA et la décision de l'apiculteur (analyses liées à un suivi)."""
    n = ok_m = ok_r = 0
    for a in analyses:
        etiquettes = etiquettes_validees(a)
        if etiquettes is None:
            continue
        n += 1
        ok_m += etiquettes[0] == a.maladie_predite
        ok_r += etiquettes[1] == a.risque_predit
    return {"n": n, "maladie": ok_m / n if n else None, "risque": ok_r / n if n else None}
