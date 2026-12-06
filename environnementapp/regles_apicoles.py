"""
Règles apicoles du module Environnement.

Source unique des textes et seuils métier affichés dans les pages et
vérifiés par les tests.

- Niveau de risque (saisie de l'apiculteur).
- 5.12 : conditions météo favorables au vol (estimation indicative).
- 5.13 : alertes météo des 72 prochaines heures, prévisions sur les trois
  prochains jours complets et zones à surveiller (données enregistrées).

Les fonctions 5.12 / 5.13 sont pures : elles lisent les prévisions déjà
normalisées par meteo_service (aucun appel réseau supplémentaire).
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone as dj_timezone

from .meteo_service import WMO_WEATHER
from .models import RELEVE_ANCIEN_JOURS, NiveauRisque


# Niveau de risque : appréciation saisie par l'apiculteur.
# Il n'est jamais calculé automatiquement par l'application.
DEFINITIONS_RISQUE = {
    NiveauRisque.FAIBLE: "Aucune source de danger connue.",
    NiveauRisque.MOYEN: (
        "Source de danger possible à proximité (par exemple une culture "
        "susceptible d'être traitée ou une route fréquentée), sans exposition "
        "constatée."
    ),
    NiveauRisque.ELEVE: (
        "Exposition régulière ou probable (par exemple des traitements "
        "fréquents à proximité)."
    ),
    NiveauRisque.CRITIQUE: "Danger constaté (intoxication, mortalité).",
}

MENTION_RISQUE = (
    "Le niveau de risque est une appréciation de l'apiculteur : "
    "il n'est jamais calculé automatiquement."
)


def definitions_risque():
    """Liste ordonnée de (libellé affiché, définition) pour les 4 niveaux."""
    return [
        (libelle, DEFINITIONS_RISQUE[valeur])
        for valeur, libelle in NiveauRisque.choices
    ]


# ===========================================================================
# Outils communs (heures locales de la zone, renvoyées par Open-Meteo)
# ===========================================================================

UNE_HEURE = timedelta(hours=1)


def _heure(valeur):
    """
    Heure locale naïve « YYYY-MM-DDTHH:MM » (timezone=auto chez Open-Meteo).
    Retourne None si la valeur est absente ou illisible.
    """
    if not isinstance(valeur, str) or not valeur:
        return None
    try:
        moment = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    except ValueError:
        return None
    # Les heures Open-Meteo sont déjà locales à la zone : on les compare
    # entre elles sans conversion.
    return moment.replace(tzinfo=None)


def _jour(valeur):
    if not isinstance(valeur, str) or not valeur:
        return None
    try:
        return date.fromisoformat(valeur[:10])
    except ValueError:
        return None


def _iso(moment):
    return moment.isoformat(timespec="minutes")


def _nombre(valeur):
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    return valeur


def _code_meteo(ligne):
    """Code WMO entier d'une ligne horaire, ou None."""
    if not ligne:
        return None
    weather = ligne.get("weather")
    if not isinstance(weather, dict):
        return None
    code = weather.get("code")
    if isinstance(code, bool) or not isinstance(code, int):
        return None
    return code


def _lignes_par_heure(hourly):
    """{datetime locale: ligne} pour les lignes dont l'heure est lisible."""
    resultat = {}
    for ligne in hourly or []:
        if not isinstance(ligne, dict):
            continue
        moment = _heure(ligne.get("time"))
        if moment is not None:
            resultat[moment] = ligne
    return resultat


# ===========================================================================
# 5.12 — Conditions météo favorables au vol (estimation indicative)
# ===========================================================================

FAVORABLE = "favorable"
LIMITE = "limite"
DEFAVORABLE = "defavorable"
INDETERMINE = "indetermine"

ETATS_VOL = {
    FAVORABLE: "Conditions favorables",
    LIMITE: "Conditions limites",
    DEFAVORABLE: "Conditions défavorables",
    INDETERMINE: "Données insuffisantes",
}
ORDRE_ETATS = (FAVORABLE, LIMITE, DEFAVORABLE, INDETERMINE)

# Combinaison : défavorable > indéterminé > limite > favorable.
PRIORITE_ETATS = {DEFAVORABLE: 3, INDETERMINE: 2, LIMITE: 1, FAVORABLE: 0}

TITRE_VOL = "Conditions météo favorables au vol, estimation indicative"
MENTION_VOL = (
    "Estimation indicative fondée sur les prévisions Open-Meteo et des seuils "
    "explicites. Elle ne garantit pas l'activité réelle des abeilles, qui "
    "dépend aussi de la colonie, des ressources et des conditions sur place."
)

STATUT_DOCUMENTE = "documenté (source secondaire)"
STATUT_INDICATIF = "indicatif"
SOURCE_UMAINE = (
    "University of Maine Extension, synthèse de Burrill & Dietz (1981) "
    "et Vicens & Bosch (2000)"
)
SOURCE_OPEN_METEO = "Open-Meteo (lever et coucher du soleil, code météo WMO)"
SOURCE_BEEFLOW = "Seuil retenu par BeeFlow"

# Température (°C, valeur instantanée à l'heure T).
TEMP_DEFAVORABLE_SOUS = 12.2
TEMP_FAVORABLE_DES = 15.5
TEMP_FAVORABLE_JUSQUA = 37.8

# Vent moyen (km/h, valeur instantanée à l'heure T).
VENT_LIMITE_DES = 12
VENT_DEFAVORABLE_AU_DELA = 24

# Codes WMO avec précipitations, dérivés de la table du service météo.
CATEGORIES_PRECIPITATION = frozenset({"drizzle", "rain", "snow", "storm"})
CODES_PRECIPITATION = frozenset(
    code
    for code, (_, categorie) in WMO_WEATHER.items()
    if categorie in CATEGORIES_PRECIPITATION
)

REGLES_VOL = [
    {
        "critere": "Jour ou nuit",
        "regle": (
            "Créneau de jour si lever ≤ début du créneau < coucher (heures "
            "Open-Meteo du même jour) ; la nuit est défavorable."
        ),
        "statut": STATUT_INDICATIF,
        "source": SOURCE_OPEN_METEO,
    },
    {
        "critere": "Température",
        "regle": (
            f"Défavorable sous {TEMP_DEFAVORABLE_SOUS} °C ; limite de "
            f"{TEMP_DEFAVORABLE_SOUS} à moins de {TEMP_FAVORABLE_DES} °C ou "
            f"au-dessus de {TEMP_FAVORABLE_JUSQUA} °C ; favorable de "
            f"{TEMP_FAVORABLE_DES} à {TEMP_FAVORABLE_JUSQUA} °C."
        ),
        "statut": STATUT_DOCUMENTE,
        "source": SOURCE_UMAINE,
    },
    {
        "critere": "Vent moyen",
        "regle": (
            f"Défavorable au-delà de {VENT_DEFAVORABLE_AU_DELA} km/h "
            f"(documenté) ; limite de {VENT_LIMITE_DES} à "
            f"{VENT_DEFAVORABLE_AU_DELA} km/h (indicatif) ; favorable sous "
            f"{VENT_LIMITE_DES} km/h."
        ),
        "statut": f"{STATUT_DOCUMENTE} / {STATUT_INDICATIF}",
        "source": SOURCE_UMAINE,
    },
    {
        "critere": "Précipitations",
        "regle": (
            "Défavorable si des précipitations sont prévues pendant le "
            "créneau (cumul > 0 mm ou code météo de bruine, pluie, neige "
            "ou orage)."
        ),
        "statut": STATUT_INDICATIF,
        "source": SOURCE_BEEFLOW,
    },
    {
        "critere": "Combinaison",
        "regle": (
            "Le critère le plus pénalisant l'emporte : défavorable, puis "
            "données insuffisantes, puis limite, puis favorable."
        ),
        "statut": STATUT_INDICATIF,
        "source": SOURCE_BEEFLOW,
    },
]


def _critere(cle, libelle, valeur, unite, etat, seuil, statut, source):
    return {
        "key": cle,
        "label": libelle,
        "value": valeur,
        "unit": unite,
        "state": etat,
        "threshold": seuil,
        "status": statut,
        "source": source,
    }


def evaluer_temperature(temperature):
    temperature = _nombre(temperature)
    if temperature is None:
        etat, seuil = INDETERMINE, "Température non prévue"
    elif temperature < TEMP_DEFAVORABLE_SOUS:
        etat, seuil = DEFAVORABLE, f"< {TEMP_DEFAVORABLE_SOUS} °C"
    elif temperature < TEMP_FAVORABLE_DES:
        etat, seuil = LIMITE, f"{TEMP_DEFAVORABLE_SOUS} à < {TEMP_FAVORABLE_DES} °C"
    elif temperature <= TEMP_FAVORABLE_JUSQUA:
        etat, seuil = FAVORABLE, f"{TEMP_FAVORABLE_DES} à {TEMP_FAVORABLE_JUSQUA} °C"
    else:
        etat, seuil = LIMITE, f"> {TEMP_FAVORABLE_JUSQUA} °C"
    return _critere(
        "temperature", "Température", temperature, "°C",
        etat, seuil, STATUT_DOCUMENTE, SOURCE_UMAINE,
    )


def evaluer_vent(vitesse):
    vitesse = _nombre(vitesse)
    statut = STATUT_DOCUMENTE
    if vitesse is None:
        etat, seuil = INDETERMINE, "Vent non prévu"
    elif vitesse > VENT_DEFAVORABLE_AU_DELA:
        etat, seuil = DEFAVORABLE, f"> {VENT_DEFAVORABLE_AU_DELA} km/h"
    elif vitesse >= VENT_LIMITE_DES:
        etat, seuil = LIMITE, f"{VENT_LIMITE_DES} à {VENT_DEFAVORABLE_AU_DELA} km/h"
        statut = STATUT_INDICATIF
    else:
        etat, seuil = FAVORABLE, f"< {VENT_LIMITE_DES} km/h"
    return _critere(
        "wind", "Vent moyen", vitesse, "km/h", etat, seuil, statut, SOURCE_UMAINE,
    )


def evaluer_precipitation(cumul, code):
    """
    cumul et code sont ceux de l'heure T+1h : chez Open-Meteo, la valeur
    horaire de T+1h couvre la période [T, T+1h).
    """
    cumul = _nombre(cumul)
    if (cumul is not None and cumul > 0) or code in CODES_PRECIPITATION:
        etat, seuil = DEFAVORABLE, "Précipitations prévues (> 0 mm ou code de précipitation)"
    elif cumul is not None and code is not None and code in WMO_WEATHER:
        etat, seuil = FAVORABLE, "0 mm et code sans précipitation"
    else:
        etat, seuil = INDETERMINE, "Précipitations non déterminées"
    return _critere(
        "precipitation", "Précipitations", cumul, "mm",
        etat, seuil, STATUT_INDICATIF, SOURCE_BEEFLOW,
    )


def evaluer_jour_nuit(debut, lever, coucher):
    if debut is None or lever is None or coucher is None:
        etat, seuil, valeur = INDETERMINE, "Lever ou coucher du soleil inconnu", None
    elif lever <= debut < coucher:
        etat, seuil, valeur = FAVORABLE, "Jour (lever ≤ début < coucher)", "jour"
    else:
        etat, seuil, valeur = DEFAVORABLE, "Nuit (avant le lever ou dès le coucher)", "nuit"
    return _critere(
        "daylight", "Jour ou nuit", valeur, "",
        etat, seuil, STATUT_INDICATIF, SOURCE_OPEN_METEO,
    )


def combiner_etats(etats):
    etats = list(etats)
    if not etats:
        return INDETERMINE
    return max(etats, key=lambda etat: PRIORITE_ETATS[etat])


def _soleil_par_jour(daily):
    resultat = {}
    for ligne in daily or []:
        if not isinstance(ligne, dict):
            continue
        jour = _jour(ligne.get("time"))
        if jour is not None:
            resultat[jour] = (_heure(ligne.get("sunrise")), _heure(ligne.get("sunset")))
    return resultat


def evaluer_creneaux(hourly, daily):
    """
    Un créneau [T, T+1h) par heure horaire T :
    - température et vent : valeurs instantanées à T ;
    - précipitations et code de précipitation : valeurs de T+1h ;
    - jour ou nuit : lever et coucher du soleil de la date de T.
    """
    lignes = _lignes_par_heure(hourly)
    soleil = _soleil_par_jour(daily)
    creneaux = []
    for debut in sorted(lignes):
        ligne = lignes[debut]
        suivante = lignes.get(debut + UNE_HEURE)
        lever, coucher = soleil.get(debut.date(), (None, None))
        criteres = [
            evaluer_jour_nuit(debut, lever, coucher),
            evaluer_temperature(ligne.get("temperature_c")),
            evaluer_vent(ligne.get("wind_speed_kmh")),
            evaluer_precipitation(
                suivante.get("precipitation_mm") if suivante else None,
                _code_meteo(suivante),
            ),
        ]
        etat = combiner_etats(c["state"] for c in criteres)
        creneaux.append({
            "start": _iso(debut),
            "end": _iso(debut + UNE_HEURE),
            "date": debut.date().isoformat(),
            "state": etat,
            "label": ETATS_VOL[etat],
            "criteria": criteres,
        })
    return creneaux


def synthese_par_jour(creneaux):
    """
    Par date : nombre de créneaux par état et plus longue plage favorable
    (créneaux favorables consécutifs à 1 h d'écart ; égalité : la plus tôt ;
    aucune plage ne se prolonge après minuit). Pas d'étiquette globale.
    """
    jours = {}
    for creneau in creneaux:
        jours.setdefault(creneau["date"], []).append(creneau)

    synthese = []
    for jour, liste in jours.items():
        comptes = {etat: 0 for etat in ORDRE_ETATS}
        meilleure = None
        courante = None
        precedent = None
        for creneau in liste:
            comptes[creneau["state"]] += 1
            debut = _heure(creneau["start"])
            if creneau["state"] == FAVORABLE:
                if courante and precedent is not None and debut - precedent == UNE_HEURE:
                    courante["fin"] = debut + UNE_HEURE
                    courante["heures"] += 1
                else:
                    courante = {"debut": debut, "fin": debut + UNE_HEURE, "heures": 1}
                if meilleure is None or courante["heures"] > meilleure["heures"]:
                    meilleure = dict(courante)
            else:
                courante = None
            precedent = debut
        synthese.append({
            "date": jour,
            "counts": comptes,
            "best_window": (
                {
                    "start": _iso(meilleure["debut"]),
                    "end": _iso(meilleure["fin"]),
                    "hours": meilleure["heures"],
                }
                if meilleure
                else None
            ),
        })
    return synthese


def conditions_de_vol(previsions):
    """Bloc JSON « flight_conditions » ajouté à la réponse météo."""
    creneaux = evaluer_creneaux(previsions.get("hourly"), previsions.get("daily"))
    return {
        "title": TITRE_VOL,
        "notice": MENTION_VOL,
        "states": ETATS_VOL,
        "rules": REGLES_VOL,
        "slots": creneaux,
        "days": synthese_par_jour(creneaux),
    }


# ===========================================================================
# 5.13 A — Alertes météo des 72 prochaines heures
# ===========================================================================

FENETRE_ALERTES = timedelta(hours=72)

SEUIL_GEL = 0
SEUIL_CHALEUR = 35
SEUIL_RAFALES = 60
SEUIL_FORTE_PLUIE = 20
CODES_ORAGE = frozenset({95, 96, 99})

ALERTE_OK = "ok"
ALERTE_INCOMPLETE = "incomplete"
ALERTE_INDETERMINEE = "undetermined"

TITRE_ALERTES = "Alertes météo des 72 prochaines heures"

TYPES_ALERTES = {
    "frost": {
        "label": "Gel",
        "threshold": f"Température < {SEUIL_GEL} °C",
        "status": STATUT_INDICATIF,
    },
    "heat": {
        "label": "Chaleur à surveiller",
        "threshold": (
            f"Température ≥ {SEUIL_CHALEUR} °C (seuil indicatif de "
            "surveillance, pas une limite biologique)"
        ),
        "status": STATUT_INDICATIF,
    },
    "storm": {
        "label": "Orage",
        "threshold": "Code météo Open-Meteo 95, 96 ou 99",
        "status": "code Open-Meteo",
    },
    "gusts": {
        "label": "Rafales fortes",
        "threshold": f"Rafales ≥ {SEUIL_RAFALES} km/h",
        "status": STATUT_INDICATIF,
    },
    "heavy_rain": {
        "label": "Forte pluie",
        "threshold": f"Cumul journalier ≥ {SEUIL_FORTE_PLUIE} mm",
        "status": STATUT_INDICATIF,
    },
}

LIBELLES_VARIABLES = {
    "temperature_c": "Température",
    "precipitation_mm": "Précipitations",
    "wind_gusts_kmh": "Rafales",
    "weather": "Code météo",
}


def heure_de_reference(previsions, maintenant=None):
    """
    Référence R = current.time (heure locale de la zone). À défaut,
    l'heure actuelle convertie dans le fuseau de la zone. None si impossible.
    """
    current = previsions.get("current") or {}
    reference = _heure(current.get("time")) if isinstance(current, dict) else None
    if reference is not None:
        return reference
    fuseau = previsions.get("timezone")
    if not isinstance(fuseau, str) or not fuseau:
        return None
    try:
        zone = ZoneInfo(fuseau)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    maintenant = maintenant or dj_timezone.now()
    return maintenant.astimezone(zone).replace(tzinfo=None, second=0, microsecond=0)


def _heures_pleines(debut_exclu, fin_inclus):
    """Heures pleines H avec debut_exclu < H ≤ fin_inclus."""
    heure = debut_exclu.replace(minute=0, second=0, microsecond=0) + UNE_HEURE
    while heure <= fin_inclus:
        yield heure
        heure += UNE_HEURE


def _valeur(ligne, variable):
    if not ligne:
        return None
    if variable == "weather":
        return _code_meteo(ligne)
    return _nombre(ligne.get(variable))


def _alerte(type_alerte, jour, moment, valeur, unite, periode):
    definition = TYPES_ALERTES[type_alerte]
    return {
        "type": type_alerte,
        "label": definition["label"],
        "date": jour.isoformat(),
        "time": _iso(moment),
        "value": valeur,
        "unit": unite,
        "threshold": definition["threshold"],
        "status": definition["status"],
        "period": periode,
    }


def _garder_extreme(alertes, cle, candidat, plus_grand):
    actuel = alertes.get(cle)
    if actuel is None:
        alertes[cle] = candidat
        return
    if plus_grand and candidat["value"] > actuel["value"]:
        alertes[cle] = candidat
    elif not plus_grand and candidat["value"] < actuel["value"]:
        alertes[cle] = candidat


def alertes_72h(previsions, maintenant=None):
    """
    Fenêtre [R, E] avec E = R + 72 h :
    - valeurs instantanées (température) : R < T ≤ E ;
    - valeurs de l'heure précédente (précipitations, rafales, code
      d'orage) : T − 1 h ≥ R et T ≤ E, rattachées au jour de T − 1 h.
    Une alerte par type et par jour (valeur la plus marquante).
    """
    reference = heure_de_reference(previsions, maintenant)
    lignes = _lignes_par_heure(previsions.get("hourly"))
    if reference is None or not lignes:
        return {
            "title": TITRE_ALERTES,
            "status": ALERTE_INDETERMINEE,
            "reference_time": _iso(reference) if reference else None,
            "window_end": _iso(reference + FENETRE_ALERTES) if reference else None,
            "items": [],
            "missing": [],
        }

    fin = reference + FENETRE_ALERTES
    alertes = {}
    manquants = {}
    pluie_par_jour = {}

    def manque(variable, moment):
        manquants.setdefault(variable, []).append(_iso(moment))

    # Valeurs instantanées : température.
    for moment in _heures_pleines(reference, fin):
        temperature = _valeur(lignes.get(moment), "temperature_c")
        if temperature is None:
            manque("temperature_c", moment)
            continue
        periode = f"Valeur prévue à {moment:%H:%M}"
        if temperature < SEUIL_GEL:
            _garder_extreme(
                alertes, ("frost", moment.date()),
                _alerte("frost", moment.date(), moment, temperature, "°C", periode),
                plus_grand=False,
            )
        if temperature >= SEUIL_CHALEUR:
            _garder_extreme(
                alertes, ("heat", moment.date()),
                _alerte("heat", moment.date(), moment, temperature, "°C", periode),
                plus_grand=True,
            )

    # Valeurs de l'heure précédente : T − 1 h ≥ R et T ≤ E.
    for moment in _heures_pleines(reference + UNE_HEURE - timedelta(microseconds=1), fin):
        debut = moment - UNE_HEURE
        if debut < reference:
            continue
        jour = debut.date()
        ligne = lignes.get(moment)
        periode = f"De {debut:%H:%M} à {moment:%H:%M}"

        pluie = _valeur(ligne, "precipitation_mm")
        cumul = pluie_par_jour.setdefault(
            jour,
            {"total": 0, "manquant": False, "debut": debut, "fin": moment, "atteint": None},
        )
        cumul["fin"] = moment
        if pluie is None:
            cumul["manquant"] = True
            manque("precipitation_mm", moment)
        else:
            cumul["total"] += pluie
            if cumul["atteint"] is None and round(cumul["total"], 2) >= SEUIL_FORTE_PLUIE:
                cumul["atteint"] = moment

        rafales = _valeur(ligne, "wind_gusts_kmh")
        if rafales is None:
            manque("wind_gusts_kmh", moment)
        elif rafales >= SEUIL_RAFALES:
            _garder_extreme(
                alertes, ("gusts", jour),
                _alerte("gusts", jour, moment, rafales, "km/h", periode),
                plus_grand=True,
            )

        code = _valeur(ligne, "weather")
        if code is None:
            manque("weather", moment)
        elif code in CODES_ORAGE and ("storm", jour) not in alertes:
            alertes[("storm", jour)] = _alerte(
                "storm", jour, moment, code, "", periode
            )

    jours_incomplets = []
    for jour, cumul in pluie_par_jour.items():
        total = round(cumul["total"], 2)
        if total >= SEUIL_FORTE_PLUIE:
            alertes[("heavy_rain", jour)] = _alerte(
                "heavy_rain", jour, cumul["atteint"], total, "mm",
                f"Cumul du {cumul['debut']:%d/%m %H:%M} au {cumul['fin']:%d/%m %H:%M}",
            )
        elif cumul["manquant"]:
            jours_incomplets.append(jour.isoformat())

    ordre_types = list(TYPES_ALERTES)
    items = sorted(
        alertes.values(),
        key=lambda a: (a["date"], ordre_types.index(a["type"]), a["time"]),
    )
    missing = [
        {
            "variable": variable,
            "label": LIBELLES_VARIABLES[variable],
            "hours": len(heures),
            "first": heures[0],
        }
        for variable, heures in manquants.items()
    ]
    if jours_incomplets:
        missing.append({
            "variable": "heavy_rain",
            "label": "Cumul de pluie (données incomplètes)",
            "hours": None,
            "first": None,
            "dates": jours_incomplets,
        })
    return {
        "title": TITRE_ALERTES,
        "status": ALERTE_INCOMPLETE if missing else ALERTE_OK,
        "reference_time": _iso(reference),
        "window_end": _iso(fin),
        "items": items,
        "missing": missing,
    }


# ===========================================================================
# 5.13 B — Prévisions sur les trois prochains jours complets
# ===========================================================================

TITRE_TROIS_JOURS = "Prévisions sur les trois prochains jours complets"

JOUR_AVEC_FAVORABLE = "avec_favorable"
JOUR_SANS_FAVORABLE = "sans_favorable"
JOUR_INCERTAIN = "incertain"

LIBELLES_JOURS = {
    JOUR_AVEC_FAVORABLE: "Au moins un créneau favorable",
    JOUR_SANS_FAVORABLE: "Aucun créneau favorable",
    JOUR_INCERTAIN: "Données incomplètes",
}

# Hypothèse documentée : une journée complète compte 24 créneaux horaires.
# Elle vaut pour les zones du fuseau Africa/Tunis, sans changement d'heure
# saisonnier. Elle n'est PAS universelle : pour une zone d'un fuseau avec
# heure d'été, une journée de 23 ou 25 heures serait classée
# « Données incomplètes » (jamais « Aucun créneau favorable »).
CRENEAUX_PAR_JOUR = 24

# Statut global : « Signalement », « Incertain », « Rien à signaler ».
TROIS_JOURS_DECLENCHE = "triggered"
TROIS_JOURS_NON_DECLENCHE = "not_triggered"
TROIS_JOURS_INCERTAIN = "uncertain"
TROIS_JOURS_INDETERMINE = "undetermined"

LIBELLES_TROIS_JOURS = {
    TROIS_JOURS_DECLENCHE: "Signalement",
    TROIS_JOURS_INCERTAIN: "Incertain",
    TROIS_JOURS_NON_DECLENCHE: "Rien à signaler",
    TROIS_JOURS_INDETERMINE: "Non déterminé",
}

MESSAGE_TROIS_JOURS = (
    "Au moins une des trois prochaines journées complètes ne comporte aucun "
    "créneau favorable au vol."
)


def previsions_3_jours(previsions, creneaux=None, maintenant=None):
    """
    J+1, J+2 et J+3 (J = date de la référence R, toujours exclue), chaque
    journée étant évaluée indépendamment :
    - « avec_favorable » : au moins un créneau favorable ;
    - « sans_favorable » : 24 créneaux présents (hypothèse Africa/Tunis, voir
      CRENEAUX_PAR_JOUR), aucun favorable ni indéterminé (limite ≠ favorable) ;
    - « incertain » : données insuffisantes pour conclure.
    Statut global : signalement si au moins une journée est « sans_favorable »,
    sinon incertain si au moins une journée est « incertain », sinon rien à
    signaler.
    """
    reference = heure_de_reference(previsions, maintenant)
    if reference is None:
        return {
            "title": TITRE_TROIS_JOURS,
            "status": TROIS_JOURS_INDETERMINE,
            "label": LIBELLES_TROIS_JOURS[TROIS_JOURS_INDETERMINE],
            "message": None,
            "reported_days": [],
            "days": [],
        }
    if creneaux is None:
        creneaux = evaluer_creneaux(previsions.get("hourly"), previsions.get("daily"))

    par_jour = {}
    for creneau in creneaux:
        par_jour.setdefault(creneau["date"], []).append(creneau)

    jours = []
    for decalage in (1, 2, 3):
        jour = (reference.date() + timedelta(days=decalage)).isoformat()
        liste = par_jour.get(jour, [])
        etats = [c["state"] for c in liste]
        comptes = {etat: etats.count(etat) for etat in ORDRE_ETATS}
        heures = {c["start"] for c in liste}
        if comptes[FAVORABLE]:
            etat_jour = JOUR_AVEC_FAVORABLE
        elif len(heures) == CRENEAUX_PAR_JOUR and not comptes[INDETERMINE]:
            etat_jour = JOUR_SANS_FAVORABLE
        else:
            etat_jour = JOUR_INCERTAIN
        jours.append({
            "date": jour,
            "state": etat_jour,
            "label": LIBELLES_JOURS[etat_jour],
            "slots": len(heures),
            "counts": comptes,
        })

    signales = [j["date"] for j in jours if j["state"] == JOUR_SANS_FAVORABLE]
    if signales:
        statut = TROIS_JOURS_DECLENCHE
    elif any(j["state"] == JOUR_INCERTAIN for j in jours):
        statut = TROIS_JOURS_INCERTAIN
    else:
        statut = TROIS_JOURS_NON_DECLENCHE
    return {
        "title": TITRE_TROIS_JOURS,
        "status": statut,
        "label": LIBELLES_TROIS_JOURS[statut],
        "message": MESSAGE_TROIS_JOURS if signales else None,
        "reported_days": signales,
        "days": jours,
    }


def blocs_meteo_metier(previsions, maintenant=None):
    """Clés ajoutées à la réponse de l'API météo (5.12 et 5.13 A/B)."""
    vol = conditions_de_vol(previsions)
    return {
        "flight_conditions": vol,
        "weather_alerts_72h": alertes_72h(previsions, maintenant),
        "forecast_3_days": previsions_3_jours(previsions, vol["slots"], maintenant),
    }


def contexte_regles_meteo():
    """Textes des règles 5.12 / 5.13 pour les gabarits (panneau « Règles »)."""
    return {
        "titre": TITRE_VOL,
        "mention": MENTION_VOL,
        "criteres": REGLES_VOL,
        "alertes": list(TYPES_ALERTES.values()),
        "fenetre": (
            "Fenêtre des alertes : de l'heure de référence de la zone (dernière "
            "observation Open-Meteo) jusqu'à 72 h plus tard. Les cumuls "
            "(précipitations, rafales, orage) portent sur l'heure écoulée et "
            "ne sont retenus que s'ils commencent dans la fenêtre."
        ),
        "trois_jours": (
            "Prévisions sur les trois prochains jours complets : chaque journée "
            "est évaluée séparément et signalée si elle ne comporte aucun "
            "créneau favorable, avec des données complètes (un créneau limite "
            "n'est pas favorable). Hypothèse : une journée complète compte 24 "
            "créneaux horaires, ce qui vaut pour le fuseau Africa/Tunis, sans "
            "changement d'heure saisonnier ; ailleurs, une journée de 23 ou 25 "
            "heures serait classée « Données incomplètes »."
        ),
    }


# ===========================================================================
# 5.13 C — Zones à surveiller (données enregistrées, aucun appel météo)
# ===========================================================================

RISQUES_A_SURVEILLER = (NiveauRisque.ELEVE, NiveauRisque.CRITIQUE)
TITRE_ZONES_A_SURVEILLER = "Zones à surveiller (données enregistrées)"


def raisons_surveillance(zone):
    raisons = []
    if zone.niveauRisque in RISQUES_A_SURVEILLER:
        raisons.append(f"Risque {zone.get_niveauRisque_display().lower()}")
    if zone.releve_ancien:
        raisons.append(
            f"Relevé de plus de {RELEVE_ANCIEN_JOURS} jours "
            f"({zone.anciennete_releve_jours} jours)"
        )
    return raisons


def zones_a_surveiller(zones):
    """[(zone, raisons)] pour les zones à risque Élevé/Critique ou au relevé ancien."""
    resultat = []
    for zone in zones:
        raisons = raisons_surveillance(zone)
        if raisons:
            resultat.append((zone, raisons))
    return resultat
