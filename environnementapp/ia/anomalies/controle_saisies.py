"""P7 — Contrôle des relevés saisis (famille « saisie »), SÉPARÉ du moteur ML.

Aucun modèle n'est appris sur les saisies : BeeFlow ne dispose pas d'un
historique suffisant (un relevé par zone, écrasé à chaque modification avant
l'US 5.11). Ce module applique des contrôles explicites et documentés :

1. Erreur certaine (gravité « importante ») : valeur qui viole une règle de
   validation existante de la zone (possible si la donnée a été écrite sans
   passer par les formulaires).
2. Valeur suspecte (« à vérifier ») : valeur physiquement possible mais
   exceptionnelle, ou incohérence entre deux champs du même relevé.
3. Situation inhabituelle mais plausible (« information ») : écart important
   avec la réanalyse ERA5-Land/ERA5 du même jour dans la cellule de la zone
   (le relevé est ponctuel et local, la réanalyse est une moyenne de maille).
4. Variation brusque par rapport au relevé précédent de la zone (historique
   ReleveZone, alimenté à chaque enregistrement depuis l'US 5.11).

Rien n'est jamais corrigé : les anomalies signalent seulement.
"""

from datetime import timedelta

from django.db import DatabaseError, transaction
from django.utils import timezone

from ...models import (
    TEMPERATURE_MAX,
    TEMPERATURE_MIN,
    AnomalieEnvironnementale,
    Environnement,
    EtatExecution,
    ExecutionDetection,
    FamilleAnomalie,
    GraviteAnomalie,
    MesureAnomalie,
    MethodeDetection,
    NatureSerie,
    OrigineReleve,
    ReleveZone,
    SourceObservation,
    TypeDonnees,
    TypeExecution,
)
from . import ingestion_era5 as ingestion
from .constantes import VERSION_PIPELINE

# Seuils INDICATIFS (documentés, affichés dans l'interface).
SUSPECT_TEMPERATURE_MAX = 50.0      # °C, rarement dépassé sous climat méditerranéen
SUSPECT_TEMPERATURE_MIN = -15.0
SUSPECT_HUMIDITE_MIN = 5.0          # % : air presque totalement sec, improbable
SUSPECT_PLUIE_MAX = 150.0           # mm pour un relevé
SUSPECT_VENT_MAX = 120.0            # km/h
PLUIE_AIR_SEC = (5.0, 30.0)         # pluie > 5 mm avec humidité < 30 %
CHALEUR_SATUREE = (35.0, 90.0)      # ≥ 35 °C avec humidité ≥ 90 %
ECART_TEMPERATURE_REANALYSE = 5.0   # °C hors de [min ; max] du jour
ECART_HUMIDITE_REANALYSE = 35.0     # points d'humidité
PLUIE_SANS_REANALYSE = (10.0, 1.0)  # relevé > 10 mm, réanalyse < 1 mm
VENT_REANALYSE = (1.5, 15.0)        # relevé > 1,5 × vent max + 15 km/h
VARIATION_TEMPERATURE = (20.0, 2)   # > 20 °C d'écart en 2 jours au plus
VARIATION_HUMIDITE = (60.0, 1)      # > 60 points en 1 jour au plus

CATEGORIES = {
    "erreur_certaine": ("Erreur certaine", GraviteAnomalie.IMPORTANTE),
    "valeur_suspecte": ("Valeur suspecte à vérifier", GraviteAnomalie.A_VERIFIER),
    "variation_brusque": ("Variation brusque à vérifier", GraviteAnomalie.A_VERIFIER),
    "inhabituelle_plausible": ("Situation inhabituelle mais plausible", GraviteAnomalie.INFORMATION),
}
RECOMMANDATION = ("Vérifier la saisie auprès de la personne qui a fait le relevé. "
                  "BeeFlow ne corrige jamais une saisie automatiquement.")


# ---------------------------------------------------------------------------
# Historique des relevés
# ---------------------------------------------------------------------------

def historiser(zone, origine):
    """Ajoute le relevé courant à l'historique s'il a changé. Sans effet (et
    sans erreur) si la table n'existe pas encore (migration non appliquée)."""
    try:
        with transaction.atomic():
            dernier = ReleveZone.objects.filter(zone=zone).order_by("-enregistre_le", "-id").first()
            if dernier is not None and dernier.identique_a(zone):
                return None
            releve = ReleveZone.depuis_zone(zone, origine)
            releve.save()
            return releve
    except DatabaseError:
        return None


def initialiser_historique():
    """Zones sans historique : leur relevé courant devient le premier."""
    crees = 0
    for zone in Environnement.objects.exclude(releves__isnull=False):
        if historiser(zone, OrigineReleve.INITIALISATION):
            crees += 1
    return crees


# ---------------------------------------------------------------------------
# Contrôles
# ---------------------------------------------------------------------------

def _signalement(categorie, regle, mesure, methode, champ, valeur, texte, reference=None):
    return {"categorie": categorie, "regle": regle, "mesure": mesure, "methode": methode,
            "champ": champ, "valeur": valeur, "texte": texte, "reference": reference or {}}


def controles_regles(zone):
    """Erreurs certaines, valeurs suspectes et incohérences entre champs."""
    s = []
    t, h, p, v = zone.temperature, zone.humidite, zone.precipitation, zone.vitesseVent
    R = MethodeDetection.REGLE
    if t is not None and not TEMPERATURE_MIN <= t <= TEMPERATURE_MAX:
        s.append(_signalement("erreur_certaine", "temperature_hors_bornes", MesureAnomalie.TEMPERATURE, R,
                              "temperature", t, f"Température {t} °C hors des bornes autorisées "
                              f"({TEMPERATURE_MIN} à {TEMPERATURE_MAX} °C).",
                              {"min": TEMPERATURE_MIN, "max": TEMPERATURE_MAX}))
    elif t is not None and not SUSPECT_TEMPERATURE_MIN <= t <= SUSPECT_TEMPERATURE_MAX:
        s.append(_signalement("valeur_suspecte", "temperature_exceptionnelle", MesureAnomalie.TEMPERATURE, R,
                              "temperature", t, f"Température {t} °C exceptionnelle (hors de "
                              f"{SUSPECT_TEMPERATURE_MIN} à {SUSPECT_TEMPERATURE_MAX} °C).",
                              {"min": SUSPECT_TEMPERATURE_MIN, "max": SUSPECT_TEMPERATURE_MAX}))
    if h is not None and not 0 <= h <= 100:
        s.append(_signalement("erreur_certaine", "humidite_hors_bornes", MesureAnomalie.HUMIDITE, R,
                              "humidite", h, f"Humidité {h} % hors des bornes (0 à 100 %).",
                              {"min": 0, "max": 100}))
    elif h is not None and h < SUSPECT_HUMIDITE_MIN:
        s.append(_signalement("valeur_suspecte", "humidite_quasi_nulle", MesureAnomalie.HUMIDITE, R,
                              "humidite", h, f"Humidité {h} % : air presque totalement sec, improbable.",
                              {"min": SUSPECT_HUMIDITE_MIN}))
    if p is not None and p < 0:
        s.append(_signalement("erreur_certaine", "pluie_negative", MesureAnomalie.PRECIPITATION, R,
                              "precipitation", p, f"Précipitations négatives ({p} mm)."))
    elif p is not None and p > SUSPECT_PLUIE_MAX:
        s.append(_signalement("valeur_suspecte", "pluie_exceptionnelle", MesureAnomalie.PRECIPITATION, R,
                              "precipitation", p, f"Précipitations de {p} mm : valeur exceptionnelle.",
                              {"max": SUSPECT_PLUIE_MAX}))
    if v is not None and v < 0:
        s.append(_signalement("erreur_certaine", "vent_negatif", MesureAnomalie.VENT, R,
                              "vitesseVent", v, f"Vitesse du vent négative ({v} km/h)."))
    elif v is not None and v > SUSPECT_VENT_MAX:
        s.append(_signalement("valeur_suspecte", "vent_exceptionnel", MesureAnomalie.VENT, R,
                              "vitesseVent", v, f"Vent de {v} km/h : valeur exceptionnelle.",
                              {"max": SUSPECT_VENT_MAX}))
    if zone.dateMesure and zone.dateMesure > timezone.now():
        s.append(_signalement("erreur_certaine", "date_future", MesureAnomalie.COMBINAISON, R,
                              "dateMesure", zone.dateMesure.isoformat(),
                              "Date de mesure dans le futur."))
    if p is not None and h is not None and p > PLUIE_AIR_SEC[0] and h < PLUIE_AIR_SEC[1]:
        s.append(_signalement("valeur_suspecte", "pluie_et_air_sec", MesureAnomalie.COMBINAISON, R,
                              "precipitation+humidite", {"precipitation": p, "humidite": h},
                              f"Incohérence entre champs : {p} mm de pluie avec seulement {h} % d'humidité.",
                              {"pluie_min": PLUIE_AIR_SEC[0], "humidite_max": PLUIE_AIR_SEC[1]}))
    if t is not None and h is not None and t >= CHALEUR_SATUREE[0] and h >= CHALEUR_SATUREE[1]:
        s.append(_signalement("valeur_suspecte", "chaleur_et_saturation", MesureAnomalie.COMBINAISON, R,
                              "temperature+humidite", {"temperature": t, "humidite": h},
                              f"Incohérence entre champs : {t} °C avec {h} % d'humidité.",
                              {"temperature_min": CHALEUR_SATUREE[0], "humidite_min": CHALEUR_SATUREE[1]}))
    return s


def _jour_reanalyse(zone, jour):
    """Valeurs de réanalyse du jour local `jour` dans la cellule de la zone."""
    for nature in (NatureSerie.RECENTE, NatureSerie.HISTORIQUE):
        for serie in ingestion.series_de_zone(zone, nature):
            if serie.periode_debut <= jour <= (serie.derniere_date_complete or serie.periode_debut):
                jours = ingestion.charger_jours(serie)
                i = jours["dates"].index(jour)
                return {v: jours["valeurs"][v][i] for v in jours["valeurs"]}, serie
    return None, None


def controles_reanalyse(zone):
    """Écarts avec la réanalyse du même jour (situation inhabituelle mais
    plausible : un relevé est local et ponctuel)."""
    if not zone.dateMesure:
        return [], "Pas de date de mesure."
    jour = timezone.localtime(zone.dateMesure).date()
    jour_r, serie = _jour_reanalyse(zone, jour)
    if jour_r is None:
        return [], ("Comparaison impossible : aucune réanalyse disponible pour ce jour "
                    "(cellule non importée ou délai de mise à disposition de 5 jours).")
    E = MethodeDetection.ECART_REANALYSE
    ref_commune = {"jour": jour.isoformat(), "cellule": serie.cle_cellule}
    s = []
    t, h, p, v = zone.temperature, zone.humidite, zone.precipitation, zone.vitesseVent
    if t is not None and jour_r.get("t_min") is not None and jour_r.get("t_max") is not None:
        if t < jour_r["t_min"] - ECART_TEMPERATURE_REANALYSE or t > jour_r["t_max"] + ECART_TEMPERATURE_REANALYSE:
            s.append(_signalement("inhabituelle_plausible", "ecart_temperature_reanalyse",
                                  MesureAnomalie.TEMPERATURE, E, "temperature", t,
                                  f"Température saisie {t} °C hors de l'intervalle de la réanalyse du jour "
                                  f"({jour_r['t_min']} à {jour_r['t_max']} °C, tolérance {ECART_TEMPERATURE_REANALYSE} °C).",
                                  {**ref_commune, "t_min": jour_r["t_min"], "t_max": jour_r["t_max"]}))
    if h is not None and jour_r.get("hr_moy") is not None and abs(h - jour_r["hr_moy"]) > ECART_HUMIDITE_REANALYSE:
        s.append(_signalement("inhabituelle_plausible", "ecart_humidite_reanalyse", MesureAnomalie.HUMIDITE, E,
                              "humidite", h, f"Humidité saisie {h} % très différente de la moyenne de la "
                              f"réanalyse du jour ({jour_r['hr_moy']} %).",
                              {**ref_commune, "hr_moy": jour_r["hr_moy"]}))
    if (p is not None and jour_r.get("precip") is not None
            and p > PLUIE_SANS_REANALYSE[0] and jour_r["precip"] < PLUIE_SANS_REANALYSE[1]):
        s.append(_signalement("inhabituelle_plausible", "pluie_sans_reanalyse", MesureAnomalie.PRECIPITATION, E,
                              "precipitation", p, f"Pluie saisie {p} mm alors que la réanalyse du jour "
                              f"indique {jour_r['precip']} mm.", {**ref_commune, "precip": jour_r["precip"]}))
    if (v is not None and jour_r.get("vent_max") is not None
            and v > VENT_REANALYSE[0] * jour_r["vent_max"] + VENT_REANALYSE[1]):
        s.append(_signalement("inhabituelle_plausible", "ecart_vent_reanalyse", MesureAnomalie.VENT, E,
                              "vitesseVent", v, f"Vent saisi {v} km/h bien au-dessus du vent maximal de la "
                              f"réanalyse du jour ({jour_r['vent_max']} km/h).",
                              {**ref_commune, "vent_max": jour_r["vent_max"]}))
    return s, ""


def controles_variation(zone):
    """Variation brusque par rapport au relevé précédent (si l'historique existe)."""
    if not zone.dateMesure:
        return []
    precedents = (ReleveZone.objects.filter(zone=zone, dateMesure__lt=zone.dateMesure)
                  .order_by("-dateMesure"))
    precedent = precedents.first()
    if precedent is None:
        return []
    ecart_jours = (zone.dateMesure - precedent.dateMesure) / timedelta(days=1)
    s = []
    R = MethodeDetection.REGLE
    if (zone.temperature is not None and precedent.temperature is not None
            and ecart_jours <= VARIATION_TEMPERATURE[1]
            and abs(zone.temperature - precedent.temperature) > VARIATION_TEMPERATURE[0]):
        s.append(_signalement("variation_brusque", "variation_temperature", MesureAnomalie.TEMPERATURE, R,
                              "temperature", zone.temperature,
                              f"Température passée de {precedent.temperature} à {zone.temperature} °C "
                              f"en {ecart_jours:.1f} jour(s).",
                              {"precedent": precedent.temperature, "releve_precedent": precedent.pk}))
    if (zone.humidite is not None and precedent.humidite is not None
            and ecart_jours <= VARIATION_HUMIDITE[1]
            and abs(zone.humidite - precedent.humidite) > VARIATION_HUMIDITE[0]):
        s.append(_signalement("variation_brusque", "variation_humidite", MesureAnomalie.HUMIDITE, R,
                              "humidite", zone.humidite,
                              f"Humidité passée de {precedent.humidite} à {zone.humidite} % "
                              f"en {ecart_jours:.1f} jour(s).",
                              {"precedent": precedent.humidite, "releve_precedent": precedent.pk}))
    return s


def controler_saisies(auteur="", zones=None, donnee_de_test=False):
    """Une exécution de contrôle sur les relevés courants des zones."""
    initialises = initialiser_historique()
    zones = list(zones if zones is not None else Environnement.objects.order_by("pk"))
    a_creer, deja, sans_reanalyse = [], 0, 0
    maintenant = timezone.now()
    for zone in zones:
        signalements = controles_regles(zone) + controles_variation(zone)
        ecarts, raison = controles_reanalyse(zone)
        signalements += ecarts
        if raison:
            sans_reanalyse += 1
        moment = zone.dateMesure or maintenant
        for s in signalements:
            if AnomalieEnvironnementale.objects.filter(
                    zone=zone, famille=FamilleAnomalie.SAISIE, moment_concerne=moment,
                    methode=s["methode"], mesure=s["mesure"], valeurs__regle=s["regle"]).exists():
                deja += 1
                continue
            libelle, gravite = CATEGORIES[s["categorie"]]
            a_creer.append(dict(
                zone=zone, famille=FamilleAnomalie.SAISIE, type_donnees=TypeDonnees.RELEVE,
                source_observation=SourceObservation.SAISIE_BEEFLOW, methode=s["methode"],
                mesure=s["mesure"], moment_concerne=moment, gravite=gravite,
                valeurs={"categorie": s["categorie"], "categorie_libelle": libelle,
                         "regle": s["regle"], "champ": s["champ"], "valeur_saisie": s["valeur"],
                         "reference": s["reference"]},
                bornes=s["reference"], explication=f"{libelle} : {s['texte']}",
                recommandation=RECOMMANDATION, donnee_de_test=donnee_de_test,
            ))
    with transaction.atomic():
        execution = ExecutionDetection.objects.create(
            type=TypeExecution.SAISIES, etat=EtatExecution.TERMINEE,
            version_pipeline=VERSION_PIPELINE, lancee_par=auteur, donnee_de_test=donnee_de_test,
            resume={"zones_controlees": len(zones), "anomalies_creees": len(a_creer),
                    "deja_connues": deja, "historique_initialise": initialises,
                    "zones_sans_reanalyse_du_jour": sans_reanalyse},
            message=("Aucune anomalie de saisie." if not a_creer and not deja else ""),
        )
        for valeurs in a_creer:
            AnomalieEnvironnementale.objects.create(execution=execution, **valeurs)
    return execution
