"""P4 — Détection des anomalies météorologiques (modèle adopté par cellule).

Pour une cellule disposant d'un modèle ADOPTÉ et actif :
1. série récente (import ou réutilisation) ; la réanalyse s'arrête à J-6 :
   aucune détection « en temps réel » n'est prétendue ;
2. caractéristiques calculées avec la référence saisonnière DU MODÈLE ;
3. score, centile parmi les jours d'apprentissage, seuils calibrés ;
4. jours atypiques consécutifs regroupés en épisodes ;
5. contributions et explication pour le jour le plus atypique de l'épisode ;
6. enregistrement dans une NOUVELLE exécution : un épisode déjà signalé par
   le même modèle avec les mêmes bornes n'est pas recréé (doublon), un
   épisode qui en prolonge un autre y est relié. Rien n'est écrasé.

Les anomalies ne modifient ni les évaluations de l'US 5.10, ni les alertes
météo 72 h, ni la carte C2 : ce sont des situations inhabituelles.
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from django.db import transaction
from django.utils import timezone

from ...models import (
    AnomalieEnvironnementale,
    DecisionModele,
    Environnement,
    EtatExecution,
    ExecutionDetection,
    FamilleAnomalie,
    GraviteAnomalie,
    MethodeDetection,
    ModeleIA,
    NatureSerie,
    SerieClimatique,
    SourceObservation,
    TypeDonnees,
    TypeExecution,
    TypeModeleIA,
)
from . import explication as expl
from . import ingestion_era5 as ingestion
from . import modele_if
from . import reference_saisonniere as ref
from . import variables as var
from .constantes import JOURS_CONTEXTE, JOURS_DETECTION, VERSION_PIPELINE

RECOMMANDATION = (
    "Situation inhabituelle à examiner : comparer avec les observations du rucher "
    "pendant cette période. Elle n'est pas nécessairement dangereuse."
)
VARIABLES_CONTEXTE = ("t_max", "t_min", "hr_moy", "precip", "vent_max")


def modele_actif(cle):
    return (ModeleIA.objects.filter(type=TypeModeleIA.ISOLATION_FOREST, cle_cellule=cle,
                                    actif=True, decision=DecisionModele.ADOPTE)
            .defer("jeu_donnees_binaire").first())


def zones_de_cellule(cle):
    return [z for z in Environnement.objects.order_by("pk")
            if ingestion.cle_cellule_de_zone(z) == cle]


def cellules_connues():
    return sorted(set(SerieClimatique.objects.filter(nature=NatureSerie.HISTORIQUE)
                      .values_list("cle_cellule", flat=True)))


def gravite(score, seuils):
    if score >= seuils["importante"]:
        return GraviteAnomalie.IMPORTANTE
    if score >= seuils["a_verifier"]:
        return GraviteAnomalie.A_VERIFIER
    return GraviteAnomalie.INFORMATION


def episodes(dates, signales):
    """Jours signalés consécutifs (dates qui se suivent) -> [(début, fin)]."""
    groupes, debut = [], None
    for i, signale in enumerate(signales):
        suite = signale and debut is not None and (dates[i] - dates[i - 1]).days == 1
        if debut is not None and not suite:
            groupes.append((debut, i - 1))
            debut = None
        if signale and debut is None:
            debut = i
    if debut is not None:
        groupes.append((debut, len(dates) - 1))
    return groupes


def _fusionner(series_jours):
    """Concatène des séries journalières (historique puis récente) sans
    doublon de date ; la plus récente l'emporte."""
    par_date = {}
    for jours in series_jours:
        for i, d in enumerate(jours["dates"]):
            par_date[d] = {v: jours["valeurs"][v][i] for v in jours["valeurs"]}
    dates = sorted(par_date)
    return {"dates": dates,
            "valeurs": {v: [par_date[d][v] for d in dates] for v in next(iter(par_date.values()))}}


def _serie_recente(cle, historique, importer, requete, journal):
    if importer:
        debut, fin = ingestion.periode_recente()
        try:
            serie, _ = ingestion.importer_serie(
                historique.latitude_demandee, historique.longitude_demandee,
                NatureSerie.RECENTE, debut, fin, requete=requete, journal=journal)
            return serie
        except ingestion.ErreurImport as exc:
            journal(f"  import récent impossible ({exc}) : dernière série récente utilisée.")
    return (SerieClimatique.objects.filter(cle_cellule=cle, nature=NatureSerie.RECENTE)
            .order_by("-periode_fin", "-importee_le").first())


def _moment(jour, fuseau, fin=False):
    zone = ZoneInfo(fuseau) if fuseau else timezone.get_default_timezone()
    return datetime.combine(jour, time(23, 59, 59) if fin else time(0, 0), tzinfo=zone)


def _contexte(dates, valeurs, reference, i_debut, i_fin, scores_par_date, seuil):
    """Données des graphiques : ±JOURS_CONTEXTE jours autour de l'épisode."""
    a = max(0, i_debut - JOURS_CONTEXTE)
    b = min(len(dates) - 1, i_fin + JOURS_CONTEXTE)
    contexte = {"dates": [], "seuil": round(seuil, 6), "scores": [], "variables": {}}
    for variable in VARIABLES_CONTEXTE:
        contexte["variables"][variable] = {"observee": [], "mediane": [], "p10": [], "p90": []}
    for i in range(a, b + 1):
        d = dates[i]
        contexte["dates"].append(d.isoformat())
        s = scores_par_date.get(d)
        contexte["scores"].append(None if s is None else round(s, 4))
        clim = ref.jour_climatologique(d)
        for variable in VARIABLES_CONTEXTE:
            x = valeurs[variable][i]
            normale = ref.normale(reference, variable, clim)
            bloc = contexte["variables"][variable]
            bloc["observee"].append(None if not np.isfinite(x) else round(float(x), 2))
            bloc["mediane"].append(normale["mediane"])
            bloc["p10"].append(normale["p10"])
            bloc["p90"].append(normale["p90"])
    return contexte


def detecter_cellule(cle, auteur="", importer=True, groq=False, jours=JOURS_DETECTION,
                     requete=None, journal=None, donnee_de_test=False):
    """Une exécution de détection pour la cellule `cle`. Retourne l'exécution."""
    journal = journal or (lambda texte: None)
    requete = requete or ingestion._requete
    parametres = {"jours_analyses_demandes": jours, "groq": bool(groq), "importer": bool(importer)}
    commun = dict(type=TypeExecution.METEO_ML, cle_cellule=cle, version_pipeline=VERSION_PIPELINE,
                  parametres=parametres, lancee_par=auteur, donnee_de_test=donnee_de_test)

    modele = modele_actif(cle)
    historique = (SerieClimatique.objects.filter(cle_cellule=cle, nature=NatureSerie.HISTORIQUE)
                  .order_by("-periode_fin").first())
    if modele is None or historique is None:
        return ExecutionDetection.objects.create(
            etat=EtatExecution.DONNEES_INSUFFISANTES, modele=modele,
            message=("Aucun modèle adopté pour cette cellule : la détection n'est pas possible."
                     if historique else "Aucune série historique importée pour cette cellule."),
            **commun)
    recente = _serie_recente(cle, historique, importer, requete, journal)
    if recente is None or recente.derniere_date_complete is None:
        return ExecutionDetection.objects.create(
            etat=EtatExecution.DONNEES_INSUFFISANTES, modele=modele,
            message="Aucune donnée récente de réanalyse disponible.", **commun)

    paquet = modele_if.charger(modele)
    reference, foret, seuils, grille = (paquet["reference"], paquet["foret"],
                                        paquet["seuils"], paquet["grille_scores"])
    jours_tous = _fusionner([ingestion.charger_jours(historique), ingestion.charger_jours(recente)])
    dates = jours_tous["dates"]
    valeurs = ref.variables_derivees(ref.en_tableaux(jours_tous))
    fin = recente.derniere_date_complete
    debut = fin - timedelta(days=jours - 1)
    fenetre = np.array([debut <= d <= fin for d in dates])
    X, valide = var.matrice(dates, valeurs, reference)
    lignes = np.where(fenetre & valide)[0]
    insuffisants = int(np.sum(fenetre & ~valide))
    if lignes.size == 0:
        return ExecutionDetection.objects.create(
            etat=EtatExecution.DONNEES_INSUFFISANTES, modele=modele, serie=recente,
            periode_debut=debut, periode_fin=fin,
            message="Aucun jour complet dans la période analysée.", **commun)

    s = modele_if.scores(foret, X[lignes])
    scores_par_date = {dates[i]: float(v) for i, v in zip(lignes, s)}
    signales = np.zeros(len(dates), dtype=bool)
    signales[lignes[s >= seuils["information"]]] = True
    groupes = episodes(dates, signales)
    zones = zones_de_cellule(cle)
    annees = modele.parametres.get("annees_apprentissage") or [modele.periode_debut.year, modele.periode_fin.year]
    fuseau = recente.fuseau
    sources = recente.sources_variables
    repli = sorted({v["source"] for v in sources.values()} - {recente.source_principale})
    modele_meteo = recente.source_principale + (f" + repli {', '.join(repli)}" if repli else "")

    a_creer, deja_connues = [], 0
    for i_debut, i_fin in groupes:
        indices = range(i_debut, i_fin + 1)
        pic = max(indices, key=lambda i: scores_par_date.get(dates[i], -1))
        score_pic = scores_par_date[dates[pic]]
        centile = modele_if.centile_score(grille, score_pic)
        parts, methode_parts = expl.contributions(foret, X[pic])
        valeurs_pic = {v: valeurs[v][pic] for v in valeurs}
        details = expl.details_variables(reference, dates[pic], valeurs_pic)
        texte = expl.texte_automatique(dates[i_debut], dates[i_fin], score_pic, centile,
                                       annees, parts, details, modele.version, jour_pic=dates[pic])
        reformule = expl.reformuler(texte) if groq else None
        moment = _moment(dates[i_debut], fuseau)
        fin_periode = _moment(dates[i_fin], fuseau, fin=True)
        commun_anomalie = {
            "famille": FamilleAnomalie.METEO, "type_donnees": TypeDonnees.REANALYSE,
            "source_observation": (SourceObservation.ERA5_LAND
                                   if recente.source_principale == "era5_land" else SourceObservation.ERA5),
            "modele_meteo": modele_meteo,
            "methode": MethodeDetection.ISOLATION_FOREST,
            "mesure": expl.mesure_dominante(parts),
            "moment_concerne": moment, "fin_periode": fin_periode,
            "valeurs": {
                "cellule": cle,
                "jours": [{"date": dates[i].isoformat(),
                           "score": round(scores_par_date[dates[i]], 4) if dates[i] in scores_par_date else None,
                           "centile": modele_if.centile_score(grille, scores_par_date[dates[i]])
                           if dates[i] in scores_par_date else None} for i in indices],
                "jour_pic": dates[pic].isoformat(),
                "debut_local": dates[i_debut].isoformat(),
                "fin_locale": dates[i_fin].isoformat(),
                "fuseau": fuseau,
                "variables": details,
                "methode_contributions": methode_parts,
                "sources_variables": sources,
                "explication_automatique": texte,
                "source_explication": "groq" if reformule else "automatique",
                "contexte": _contexte(dates, valeurs, reference, i_debut, i_fin,
                                      scores_par_date, seuils["information"]),
                "annees_apprentissage": [annees[0], annees[-1]],
            },
            "bornes": {"seuils_scores": {k: round(v, 6) for k, v in seuils.items()},
                       "centiles_seuils": modele.parametres.get("centiles_seuils")},
            "score": round(score_pic, 6), "centile": centile,
            "gravite": gravite(score_pic, seuils),
            "explication": reformule or texte, "recommandation": RECOMMANDATION,
            "contributions": parts, "modele": modele, "donnee_de_test": donnee_de_test,
        }
        for zone in zones:
            existantes = AnomalieEnvironnementale.objects.filter(
                zone=zone, modele=modele, methode=MethodeDetection.ISOLATION_FOREST,
                famille=FamilleAnomalie.METEO)
            if existantes.filter(moment_concerne=moment, fin_periode=fin_periode).exists():
                deja_connues += 1
                continue
            precedente = (existantes.filter(moment_concerne__lte=fin_periode,
                                            fin_periode__gte=moment)
                          .order_by("-detectee_le").first())
            a_creer.append(dict(zone=zone, anomalie_precedente=precedente, **commun_anomalie))

    with transaction.atomic():
        execution = ExecutionDetection.objects.create(
            etat=EtatExecution.TERMINEE, modele=modele, serie=recente,
            periode_debut=debut, periode_fin=fin,
            resume={
                "jours_analyses": int(lignes.size),
                "jours_insuffisants": insuffisants,
                "jours_signales": int(np.sum(signales)),
                "episodes": len(groupes),
                "zones": [z.pk for z in zones],
                "anomalies_creees": len(a_creer),
                "deja_connues": deja_connues,
                "derniere_date_disponible": fin.isoformat(),
            },
            message=("Aucun jour atypique sur la période analysée." if not groupes else ""),
            **commun)
        for valeurs_anomalie in a_creer:
            AnomalieEnvironnementale.objects.create(execution=execution, **valeurs_anomalie)
    journal(f"  {cle} : {len(groupes)} épisode(s), {len(a_creer)} anomalie(s) créée(s), "
            f"{deja_connues} déjà connue(s).")
    return execution


def detecter_tout(auteur="", importer=True, groq=False, journal=None, requete=None):
    """Une exécution par cellule connue (y compris « données insuffisantes »)."""
    return [detecter_cellule(cle, auteur=auteur, importer=importer, groq=groq,
                             journal=journal, requete=requete)
            for cle in cellules_connues()]
