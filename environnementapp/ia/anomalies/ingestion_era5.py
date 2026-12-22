"""P1 — Import des séries historiques ERA5-Land / ERA5 (API archive Open-Meteo).

Constats vérifiés sur l'API réelle (16/12/2026, cellule 36,8 ; 10,2) :
- `models=era5_land` fournit température, humidité relative et point de
  rosée, mais renvoie des valeurs NULLES pour les précipitations et le vent ;
- `models=era5` fournit les quatre variables (maille 0,25°) ;
- les données sont disponibles jusqu'à J-5 (00:00).

Stratégie : ERA5-Land en priorité pour chaque variable, ERA5 en repli pour
les variables qu'ERA5-Land ne fournit pas. La source réelle de chaque
variable est enregistrée. Les heures sont agrégées en jours dans le fuseau
local de la cellule. Les jours incomplets restent MANQUANTS (jamais
complétés ni interpolés) et sont décrits dans `qualite`.

Aucun téléchargement inutile : une série déjà importée pour la même cellule,
la même nature et la même période est réutilisée.
"""

import json
import math
import time
import zlib
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.db import IntegrityError, transaction
from django.utils import timezone

from ...models import NatureSerie, SerieClimatique, SourceClimat, json_canonique
from .constantes import ANNEES_HISTORIQUE, DELAI_REANALYSE_JOURS, VARIABLES_JOUR

URL_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
DELAI_REQUETE_S = 60
ESSAIS = 4
PAUSE_INITIALE_S = 2.0
FORMAT_DONNEES = "jours-json-zlib-1"

# Variables horaires demandées et unité attendue (paramètres d'unité explicites).
UNITES_HORAIRES = {
    "temperature_2m": "°C",
    "relative_humidity_2m": "%",
    "precipitation": "mm",
    "wind_speed_10m": "km/h",
}
# Variable horaire -> variables journalières produites.
PRODUCTION = {
    "temperature_2m": ("t_min", "t_max", "t_moy"),
    "relative_humidity_2m": ("hr_moy",),
    "precipitation": ("precip",),
    "wind_speed_10m": ("vent_max",),
}
# Heures valides minimales pour qu'un jour soit exploitable. Un cumul de
# pluie n'est jamais calculé sur une journée incomplète.
HEURES_MIN = {
    "temperature_2m": 20,
    "relative_humidity_2m": 20,
    "precipitation": 24,
    "wind_speed_10m": 20,
}
MODELE_API = {SourceClimat.ERA5_LAND: "era5_land", SourceClimat.ERA5: "era5"}
PAS_GRILLE = {SourceClimat.ERA5_LAND: 0.1, SourceClimat.ERA5: 0.25}


class ErreurImport(Exception):
    """Import impossible (réseau, réponse invalide, unité inattendue...)."""


# ---------------------------------------------------------------------------
# Périodes
# ---------------------------------------------------------------------------

def derniere_date_disponible(aujourd_hui=None):
    """Dernier jour COMPLET attendu dans la réanalyse (délai réel de J-5)."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    return aujourd_hui - timedelta(days=DELAI_REANALYSE_JOURS + 1)


def periode_historique(aujourd_hui=None, annees=ANNEES_HISTORIQUE):
    """Les `annees` dernières années civiles complètes disponibles."""
    fin_dispo = derniere_date_disponible(aujourd_hui)
    derniere = fin_dispo.year if fin_dispo >= date(fin_dispo.year, 12, 31) else fin_dispo.year - 1
    return date(derniere - annees + 1, 1, 1), date(derniere, 12, 31)


def periode_recente(aujourd_hui=None, jours_min=120):
    """Après la période historique, jusqu'au dernier jour disponible (au
    moins `jours_min` jours pour disposer d'un contexte)."""
    _, fin_histo = periode_historique(aujourd_hui)
    fin = derniere_date_disponible(aujourd_hui)
    debut = min(fin_histo + timedelta(days=1), fin - timedelta(days=jours_min))
    return debut, fin


def _tranches(debut, fin):
    """Découpage par année civile (requêtes de taille raisonnable, reprise
    possible tranche par tranche)."""
    courant = debut
    while courant <= fin:
        fin_tranche = min(date(courant.year, 12, 31), fin)
        yield courant, fin_tranche
        courant = fin_tranche + timedelta(days=1)


# ---------------------------------------------------------------------------
# Réseau
# ---------------------------------------------------------------------------

def _requete(params, essais=ESSAIS, pause=PAUSE_INITIALE_S, dormir=time.sleep):
    """GET JSON avec reprises (erreurs réseau, 429 et 5xx). Une erreur 4xx
    (requête refusée) n'est pas répétée."""
    url = f"{URL_ARCHIVE}?{urlencode(params)}"
    derniere_erreur = None
    for essai in range(1, essais + 1):
        try:
            requete = Request(url, headers={"User-Agent": "BeeFlow-environnement/1.0"})
            with urlopen(requete, timeout=DELAI_REQUETE_S) as reponse:
                return json.loads(reponse.read().decode("utf-8"))
        except HTTPError as exc:
            if exc.code != 429 and exc.code < 500:
                try:
                    raison = json.loads(exc.read().decode("utf-8")).get("reason", "")
                except Exception:
                    raison = ""
                raise ErreurImport(f"Requête refusée par l'API archive (HTTP {exc.code}) {raison}".strip())
            derniere_erreur = f"HTTP {exc.code}"
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            derniere_erreur = type(exc).__name__
        if essai < essais:
            dormir(pause * 2 ** (essai - 1))
    raise ErreurImport(f"API archive injoignable après {essais} essais ({derniere_erreur}).")


def _parametres(latitude, longitude, debut, fin, source, variables):
    return {
        "latitude": f"{latitude:.4f}",
        "longitude": f"{longitude:.4f}",
        "start_date": debut.isoformat(),
        "end_date": fin.isoformat(),
        "hourly": ",".join(variables),
        "models": MODELE_API[source],
        "timezone": "auto",
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
    }


def _verifier_reponse(donnees, variables):
    """Contrôle de structure et des unités RÉELLEMENT renvoyées."""
    if not isinstance(donnees, dict) or "hourly" not in donnees:
        raise ErreurImport("Réponse de l'API archive sans bloc « hourly ».")
    horaire = donnees["hourly"]
    temps = horaire.get("time")
    if not isinstance(temps, list) or not temps:
        raise ErreurImport("Réponse de l'API archive sans horodatage.")
    unites = donnees.get("hourly_units") or {}
    for variable in variables:
        serie = horaire.get(variable)
        if not isinstance(serie, list) or len(serie) != len(temps):
            raise ErreurImport(f"Variable {variable} absente ou de longueur incohérente.")
        if unites.get(variable) != UNITES_HORAIRES[variable]:
            raise ErreurImport(
                f"Unité inattendue pour {variable} : {unites.get(variable)!r} "
                f"(attendu {UNITES_HORAIRES[variable]!r}). Import refusé."
            )
    for cle in ("latitude", "longitude"):
        if not isinstance(donnees.get(cle), (int, float)):
            raise ErreurImport("Coordonnées de la cellule absentes de la réponse.")


def _nombre(valeur):
    if valeur is None or isinstance(valeur, bool):
        return None
    try:
        nombre = float(valeur)
    except (TypeError, ValueError):
        return None
    return nombre if math.isfinite(nombre) else None


# ---------------------------------------------------------------------------
# Agrégation horaire -> journalière
# ---------------------------------------------------------------------------

def agreger_jours(temps, horaire, debut, fin):
    """Heures locales ("AAAA-MM-JJTHH:MM") -> valeurs journalières.

    Retourne {"dates": [...], "valeurs": {var_jour: [float|None]}}. Un jour
    n'a une valeur que si la variable horaire a au moins HEURES_MIN heures
    valides ce jour-là (24 pour un cumul de pluie)."""
    jours = []
    courant = debut
    while courant <= fin:
        jours.append(courant)
        courant += timedelta(days=1)
    index = {j.isoformat(): i for i, j in enumerate(jours)}
    paniers = {v: [[] for _ in jours] for v in horaire}
    for i, horodatage in enumerate(temps):
        position = index.get(str(horodatage)[:10])
        if position is None:
            continue
        for variable, serie in horaire.items():
            valeur = _nombre(serie[i])
            if valeur is not None:
                paniers[variable][position].append(valeur)

    valeurs = {v: [None] * len(jours) for v in VARIABLES_JOUR}
    for variable, listes in paniers.items():
        minimum = HEURES_MIN[variable]
        for position, heures in enumerate(listes):
            if len(heures) < minimum:
                continue
            if variable == "temperature_2m":
                valeurs["t_min"][position] = round(min(heures), 2)
                valeurs["t_max"][position] = round(max(heures), 2)
                valeurs["t_moy"][position] = round(sum(heures) / len(heures), 2)
            elif variable == "relative_humidity_2m":
                valeurs["hr_moy"][position] = round(sum(heures) / len(heures), 2)
            elif variable == "precipitation":
                valeurs["precip"][position] = round(sum(heures), 2)
            elif variable == "wind_speed_10m":
                valeurs["vent_max"][position] = round(max(heures), 2)
    return {"dates": [j.isoformat() for j in jours], "valeurs": valeurs}


def evaluer_qualite(jours):
    """Complétude, trous (jours consécutifs manquants) et dernier jour où
    toutes les variables sont présentes. Rien n'est caché."""
    dates = jours["dates"]
    qualite = {"nb_jours": len(dates), "variables": {}}
    derniere_complete = None
    for position in range(len(dates) - 1, -1, -1):
        if all(jours["valeurs"][v][position] is not None for v in VARIABLES_JOUR):
            derniere_complete = dates[position]
            break
    for variable in VARIABLES_JOUR:
        serie = jours["valeurs"][variable]
        trous, debut_trou = [], None
        for position, valeur in enumerate(serie + [0.0]):
            if valeur is None and debut_trou is None:
                debut_trou = position
            elif valeur is not None and debut_trou is not None:
                trous.append((dates[debut_trou], dates[position - 1], position - debut_trou))
                debut_trou = None
        manquants = sum(1 for v in serie if v is None)
        qualite["variables"][variable] = {
            "jours_valides": len(serie) - manquants,
            "jours_manquants": manquants,
            "completude": round((len(serie) - manquants) / len(serie), 4) if serie else 0.0,
            "nb_trous": len(trous),
            "plus_long_trou_jours": max((t[2] for t in trous), default=0),
            "trous": [{"debut": d, "fin": f, "jours": n} for d, f, n in trous[:20]],
        }
    qualite["completude_min"] = min(
        (q["completude"] for q in qualite["variables"].values()), default=0.0)
    qualite["complete"] = all(q["jours_manquants"] == 0 for q in qualite["variables"].values())
    qualite["derniere_date_complete"] = derniere_complete
    return qualite


def encoder(jours):
    return zlib.compress(json_canonique(jours), 9)


def decoder(octets):
    return json.loads(zlib.decompress(bytes(octets)).decode("utf-8"))


# ---------------------------------------------------------------------------
# Cellules
# ---------------------------------------------------------------------------

def cle_cellule(source, latitude, longitude):
    return f"{source}_{latitude:.2f}_{longitude:.2f}"


def sonder_cellules(latitude, longitude, requete=_requete):
    """Requête minimale (1 jour) pour connaître la cellule réellement utilisée
    par chaque modèle et les variables que chacun fournit."""
    jour = derniere_date_disponible() - timedelta(days=7)
    resultat = {}
    for source in (SourceClimat.ERA5_LAND, SourceClimat.ERA5):
        donnees = requete(_parametres(latitude, longitude, jour, jour, source, UNITES_HORAIRES))
        _verifier_reponse(donnees, UNITES_HORAIRES)
        fournies = [v for v in UNITES_HORAIRES
                    if any(_nombre(x) is not None for x in donnees["hourly"][v])]
        resultat[source] = {
            "latitude": round(donnees["latitude"], 4),
            "longitude": round(donnees["longitude"], 4),
            "altitude": donnees.get("elevation"),
            "variables": fournies,
        }
    return resultat


def repartir_sources(sonde):
    """Variable horaire -> source : ERA5-Land si elle la fournit, sinon ERA5."""
    repartition = {}
    for variable in UNITES_HORAIRES:
        if variable in sonde[SourceClimat.ERA5_LAND]["variables"]:
            repartition[variable] = SourceClimat.ERA5_LAND
        elif variable in sonde[SourceClimat.ERA5]["variables"]:
            repartition[variable] = SourceClimat.ERA5
        else:
            raise ErreurImport(f"Aucune réanalyse ne fournit {variable} pour cette cellule.")
    return repartition


def source_principale(repartition):
    """La cellule est identifiée par la source de la température."""
    return repartition["temperature_2m"]


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def serie_existante(cle, nature, debut, fin):
    return SerieClimatique.objects.filter(
        cle_cellule=cle, nature=nature, periode_debut=debut, periode_fin=fin
    ).first()


def importer_serie(latitude, longitude, nature, debut, fin, auteur="",
                   requete=_requete, journal=None):
    """Importe (ou réutilise) la série d'une cellule. Retourne (serie, cree).

    `journal(texte)` reçoit l'avancement (commande de gestion)."""
    journal = journal or (lambda texte: None)
    sonde = sonder_cellules(latitude, longitude, requete=requete)
    repartition = repartir_sources(sonde)
    principale = source_principale(repartition)
    grille = sonde[principale]
    cle = cle_cellule(principale, grille["latitude"], grille["longitude"])

    existante = serie_existante(cle, nature, debut, fin)
    if existante:
        journal(f"  série déjà importée ({cle}, {debut} → {fin}) : réutilisée, aucun téléchargement.")
        return existante, False

    temps_total, horaire_total = [], {v: [] for v in UNITES_HORAIRES}
    coordonnees = {}
    for debut_t, fin_t in _tranches(debut, fin):
        temps_tranche = None
        for source in (SourceClimat.ERA5_LAND, SourceClimat.ERA5):
            variables = [v for v, s in repartition.items() if s == source]
            if not variables:
                continue
            donnees = requete(_parametres(latitude, longitude, debut_t, fin_t, source, variables))
            _verifier_reponse(donnees, variables)
            position = (round(donnees["latitude"], 4), round(donnees["longitude"], 4))
            if coordonnees.setdefault(source, position) != position:
                raise ErreurImport(f"La cellule {source} a changé entre deux requêtes.")
            if temps_tranche is None:
                temps_tranche = donnees["hourly"]["time"]
            elif donnees["hourly"]["time"] != temps_tranche:
                raise ErreurImport("Horodatages différents entre ERA5-Land et ERA5.")
            for variable in variables:
                horaire_total[variable].extend(donnees["hourly"][variable])
            fuseau = donnees.get("timezone", "")
            decalage = donnees.get("utc_offset_seconds", 0)
        temps_total.extend(temps_tranche)
        journal(f"  {debut_t.year} : {len(temps_tranche)} heures reçues.")

    jours = agreger_jours(temps_total, horaire_total, debut, fin)
    qualite = evaluer_qualite(jours)
    derniere = qualite["derniere_date_complete"]
    sources_variables = {}
    for horaire, produites in PRODUCTION.items():
        source = repartition[horaire]
        for variable in produites:
            sources_variables[variable] = {
                "source": source,
                "modele_api": MODELE_API[source],
                "variable_horaire": horaire,
                "latitude": coordonnees[source][0],
                "longitude": coordonnees[source][1],
            }
    serie = SerieClimatique(
        nature=nature, source_principale=principale, cle_cellule=cle,
        latitude_grille=grille["latitude"], longitude_grille=grille["longitude"],
        altitude_grille=grille["altitude"],
        latitude_demandee=round(latitude, 6), longitude_demandee=round(longitude, 6),
        sources_variables=sources_variables,
        unites={**UNITES_HORAIRES},
        fuseau=fuseau, decalage_utc_secondes=int(decalage or 0),
        periode_debut=debut, periode_fin=fin,
        derniere_date_complete=date.fromisoformat(derniere) if derniere else None,
        variables=list(VARIABLES_JOUR), donnees=encoder(jours),
        format_donnees=FORMAT_DONNEES, nb_jours=len(jours["dates"]),
        qualite=qualite,
        parametres_requete={
            "url": URL_ARCHIVE, "variables_horaires": list(UNITES_HORAIRES),
            "repartition": {v: MODELE_API[s] for v, s in repartition.items()},
            "timezone": "auto", "unites": "celsius / kmh / mm",
            "heures_min_par_jour": HEURES_MIN, "tranches": "année civile",
        },
        importee_par=auteur,
    )
    try:
        with transaction.atomic():
            serie.save()
    except IntegrityError:
        # Importée entre-temps par un autre processus : on garde la première.
        return serie_existante(cle, nature, debut, fin), False
    return serie, True


def charger_jours(serie):
    """Données journalières d'une série, après vérification de l'empreinte."""
    if not serie.donnees_integres():
        raise ErreurImport(f"Série {serie.uuid} altérée (empreinte SHA-256 différente).")
    jours = decoder(serie.donnees)
    jours["dates"] = [date.fromisoformat(d) for d in jours["dates"]]
    return jours


# ---------------------------------------------------------------------------
# Correspondance zone -> cellule (sans réseau)
# ---------------------------------------------------------------------------

def series_de_zone(zone, nature=None):
    """Séries dont la cellule contient la zone : coordonnées demandées
    identiques, sinon point de grille le plus proche dans la tolérance de la
    maille (l'API choisit le point de grille le plus proche)."""
    if zone.latitude is None or zone.longitude is None:
        return []
    series = SerieClimatique.objects.all()
    if nature:
        series = series.filter(nature=nature)
    candidates = []
    for serie in series.defer("donnees"):
        exacte = (abs(serie.latitude_demandee - zone.latitude) < 1e-6
                  and abs(serie.longitude_demandee - zone.longitude) < 1e-6)
        pas = PAS_GRILLE.get(serie.source_principale, 0.25)
        dlat = abs(serie.latitude_grille - zone.latitude)
        dlon = abs(serie.longitude_grille - zone.longitude)
        if exacte or (dlat <= pas and dlon <= pas):
            candidates.append((0 if exacte else 1, dlat * dlat + dlon * dlon, serie))
    candidates.sort(key=lambda c: (c[0], c[1], -c[2].periode_fin.toordinal()))
    return [c[2] for c in candidates]


def cle_cellule_de_zone(zone):
    series = series_de_zone(zone, NatureSerie.HISTORIQUE)
    return series[0].cle_cellule if series else None
