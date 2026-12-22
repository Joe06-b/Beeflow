"""P8 — Suivi des modèles et propositions de recalibrage.

Indicateurs calculés à partir des décisions humaines (jamais d'étiquette
inventée) :
- précision observée = (confirmées + traitées) / anomalies décidées ;
- taux de faux positifs observé = artefacts / anomalies décidées ;
- taux de jours signalés en production comparé à celui de l'évaluation
  (dérive possible des conditions climatiques).

Les propositions de recalibrage sont des SUGGESTIONS : une nouvelle version
candidate n'est créée que sur action explicite de l'administrateur, et elle
doit ensuite être adoptée explicitement. Aucun réentraînement automatique.
"""

from datetime import timedelta

from django.db.models import Count

from ...models import (
    ActionModele,
    AnomalieEnvironnementale,
    DecisionAnomalie,
    EtatExecution,
    FamilleAnomalie,
    JournalModeleIA,
    ModeleIA,
    SerieClimatique,
    StatutAnomalie,
)
from . import modele_if

DECISIONS_MIN = 10            # décisions nécessaires avant toute proposition
TAUX_FAUX_POSITIFS_MAX = 0.40
JOURS_OBSERVES_MIN = 365      # jours distincts analysés avant de parler de dérive
FACTEUR_DERIVE = 3.0          # signalement en production > 3 × évaluation
CENTILE_RECALIBRE = 99.5      # seuil « information » proposé si trop de faux positifs
STATUTS_DECIDES = (StatutAnomalie.CONFIRMEE, StatutAnomalie.TRAITEE,
                   StatutAnomalie.ARTEFACT, StatutAnomalie.NON_VERIFIABLE)


def indicateurs(modele):
    anomalies = AnomalieEnvironnementale.objects.filter(modele=modele)
    par_statut = dict(anomalies.values_list("statut").annotate(n=Count("id")))
    total = sum(par_statut.values())
    confirmees = par_statut.get(StatutAnomalie.CONFIRMEE, 0) + par_statut.get(StatutAnomalie.TRAITEE, 0)
    artefacts = par_statut.get(StatutAnomalie.ARTEFACT, 0)
    tranchees = confirmees + artefacts
    executions = modele.executions.filter(etat=EtatExecution.TERMINEE)
    # Jours DISTINCTS : les exécutions successives se recouvrent (fenêtre
    # glissante) et ne doivent pas compter deux fois les mêmes jours.
    analyses = set()
    for debut, fin in executions.exclude(periode_debut=None).values_list("periode_debut", "periode_fin"):
        analyses.update(debut + timedelta(days=i) for i in range((fin - debut).days + 1))
    signales = {j["date"] for valeurs in anomalies.filter(famille=FamilleAnomalie.METEO)
                .values_list("valeurs", flat=True) for j in (valeurs or {}).get("jours", [])}
    jours_analyses, jours_signales = len(analyses), len(signales)
    evaluation = (modele.metriques or {}).get("evaluation", {})
    taux_eval = evaluation.get("methodes", {}).get("isolation_forest", {}).get("taux_signalement")
    par_gravite = {}
    for gravite, statut, n in anomalies.values_list("gravite", "statut").annotate(n=Count("id")):
        par_gravite.setdefault(gravite, {})[statut] = n
    return {
        "anomalies": total,
        "par_statut": par_statut,
        "par_gravite": par_gravite,
        "decidees": sum(par_statut.get(s, 0) for s in STATUTS_DECIDES),
        "en_attente": par_statut.get(StatutAnomalie.NOUVELLE, 0),
        "precision_observee": round(confirmees / tranchees, 4) if tranchees else None,
        "taux_faux_positifs": round(artefacts / tranchees, 4) if tranchees else None,
        "executions": executions.count(),
        "jours_analyses": jours_analyses,
        "jours_signales": jours_signales,
        "taux_signalement_production": round(jours_signales / jours_analyses, 4) if jours_analyses else None,
        "taux_signalement_evaluation": taux_eval,
        "decisions": DecisionAnomalie.objects.filter(anomalie__modele=modele).count(),
    }


def proposition(modele, ind=None):
    """Proposition argumentée (ou aucune) ; rien n'est appliqué."""
    ind = ind or indicateurs(modele)
    raisons = []
    actuel = (modele.parametres or {}).get("centiles_seuils", [99.0])[0]
    if (ind["precision_observee"] is not None
            and ind["decidees"] >= DECISIONS_MIN
            and (ind["taux_faux_positifs"] or 0) >= TAUX_FAUX_POSITIFS_MAX
            and actuel < CENTILE_RECALIBRE):
        raisons.append(
            f"{ind['taux_faux_positifs']:.0%} des anomalies tranchées ont été rejetées "
            f"(artefacts) : relever le seuil d'information du centile {actuel} au "
            f"centile {CENTILE_RECALIBRE}.")
        return {"type": "relever_seuil", "centile_information": CENTILE_RECALIBRE, "raisons": raisons}
    prod, ev = ind["taux_signalement_production"], ind["taux_signalement_evaluation"]
    if prod is not None and ev and ind["jours_analyses"] >= JOURS_OBSERVES_MIN and prod > FACTEUR_DERIVE * ev:
        raisons.append(
            f"Taux de jours signalés en production ({prod:.1%}) plus de {FACTEUR_DERIVE:g} fois "
            f"supérieur à celui de l'évaluation ({ev:.1%}) : dérive possible ; un nouvel "
            "apprentissage sur une période plus récente est à envisager (importer une "
            "nouvelle série historique puis entraîner un candidat).")
        return {"type": "derive", "raisons": raisons}
    if ind["decidees"] < DECISIONS_MIN:
        raisons.append(f"{ind['decidees']} décision(s) humaine(s) : au moins {DECISIONS_MIN} "
                       "sont nécessaires avant toute proposition.")
    if ind["jours_analyses"] < JOURS_OBSERVES_MIN:
        raisons.append(f"{ind['jours_analyses']} jour(s) distinct(s) analysé(s) : au moins "
                       f"{JOURS_OBSERVES_MIN} sont nécessaires pour juger une dérive.")
    if not raisons:
        raisons.append("Indicateurs observés conformes : aucun recalibrage proposé.")
    return {"type": "aucune", "raisons": raisons}


def creer_version_recalibree(modele, auteur, centile_information=CENTILE_RECALIBRE):
    """Nouvelle version CANDIDATE (mêmes données et même graine : la forêt est
    identique, seuls les seuils changent), réévaluée sur les mêmes années."""
    uuid_serie = (modele.parametres or {}).get("serie_uuid")
    serie = SerieClimatique.objects.filter(uuid=uuid_serie).first()
    if serie is None:
        raise modele_if.DonneesInsuffisantes("Série historique d'origine introuvable.")
    ecart = max(0.1, (100 - centile_information) / 3)
    centiles = (centile_information,
                round(min(99.95, centile_information + ecart), 2),
                round(min(99.98, centile_information + 2 * ecart), 2))
    nouveau = modele_if.entrainer(
        serie, auteur=auteur, graine=modele.random_state or modele_if.GRAINE, centiles=centiles,
        origine={"type": "recalibrage", "recalibrage_de": str(modele.uuid),
                 "version_origine": modele.version, "centile_information": centile_information})
    JournalModeleIA.objects.create(
        modele=modele, action=ActionModele.RECALIBRAGE, auteur=auteur,
        commentaire=f"Version recalibrée v{nouveau.version} proposée (centile {centile_information}).",
        details={"nouvelle_version": nouveau.version, "nouveau_uuid": str(nouveau.uuid)})
    return nouveau


def tableau_modeles():
    """Tous les modèles d'anomalies avec leurs indicateurs (back-office)."""
    lignes = []
    for modele in (ModeleIA.objects.filter(type="isolation_forest")
                   .defer("jeu_donnees_binaire", "fichier").order_by("cle_cellule", "-version")):
        ind = indicateurs(modele)
        lignes.append({"modele": modele, "indicateurs": ind, "proposition": proposition(modele, ind)})
    return lignes
