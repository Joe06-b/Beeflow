
"""
Logique métier du module Environnement :
- Recherche par nom de zone.
- Filtres principaux : végétation, floraison et risque.
- Filtres avancés : plages numériques et période de mesure.
- Tri dynamique avec ordre logique des énumérations.
"""

import logging
import unicodedata

from django.apps import apps
from django.core.exceptions import FieldError
from django.db import DatabaseError, transaction
from django.db.models import Avg, Case, Count, IntegerField, Q, Sum, Value, When
from django.utils import timezone

from .models import (
    RELEVE_ANCIEN_JOURS,
    RELEVE_RECENT_JOURS,
    Environnement,
    NiveauFloraison,
    NiveauRisque,
    TypeVegetation,
)


logger = logging.getLogger(__name__)


# Ordre logique des niveaux de risque
ORDRE_RISQUE = [
    NiveauRisque.FAIBLE,
    NiveauRisque.MOYEN,
    NiveauRisque.ELEVE,
    NiveauRisque.CRITIQUE,
]

# Ordre logique des niveaux de floraison
ORDRE_FLORAISON = [
    NiveauFloraison.ABSENTE,
    NiveauFloraison.FAIBLE,
    NiveauFloraison.MOYENNE,
    NiveauFloraison.ABONDANTE,
]


def _ordre_enum(champ, valeurs, decroissant=False):
    """
    Construit un ordre personnalisé pour un champ énuméré.

    Exemple :
    Floraison : Absente -> Faible -> Moyenne -> Abondante
    Risque    : Faible -> Moyen -> Élevé -> Critique
    Les valeurs inconnues ou vides sont toujours placées en dernier.
    """

    rangs = range(len(valeurs) - 1, -1, -1) if decroissant else range(len(valeurs))
    expression = Case(
        *[
            When(**{champ: valeur}, then=Value(rang))
            for rang, valeur in zip(rangs, valeurs)
        ],
        default=Value(len(valeurs)),
        output_field=IntegerField(),
    )

    return expression.asc()


def normaliser_texte(texte):
    """Texte sans accents ni casse, espaces superflus retirés.

    Sert à la recherche et au tri alphabétique : sous SQLite, `icontains` et
    `order_by("nomZone")` ne traitent correctement ni les lettres accentuées
    (« É » / « é ») ni la casse pour le tri (« abeille » après « Zone »).
    """
    decompose = unicodedata.normalize("NFKD", texte or "")
    sans_accents = "".join(c for c in decompose if not unicodedata.combining(c))
    return " ".join(sans_accents.split()).casefold()


def _ordre_par_nom(zones):
    """Ordre alphabétique (sans accents ni casse) appliqué au queryset."""
    paires = sorted(
        zones.values_list("pk", "nomZone"),
        key=lambda paire: (normaliser_texte(paire[1]), paire[0]),
    )
    if not paires:
        return zones.order_by("idZone")
    rang = Case(
        *[When(pk=pk, then=Value(index)) for index, (pk, _) in enumerate(paires)],
        default=Value(len(paires)),
        output_field=IntegerField(),
    )
    return zones.order_by(rang.asc(), "idZone")


# Critères de tri disponibles (les tris par énumération ou par nom sont
# construits dans filtrer_environnements).
TRIS = {
    "date_desc": ["-dateMesure", "-idZone"],
    "date_asc": ["dateMesure", "idZone"],
    "surface_asc": ["surface", "idZone"],
    "surface_desc": ["-surface", "-idZone"],
}


def filtrer_environnements(donnees=None):
    """
    Retourne les environnements filtrés et triés selon donnees
    (cleaned_data de RechercheEnvironnementForm).

    Recherche :
        q

    Filtres principaux :
        type_vegetation
        niveau_floraison
        niveau_risque

    Filtres avancés :
        surface_min / surface_max
        temperature_min / temperature_max
        humidite_min / humidite_max
        precipitation_min / precipitation_max
        vitesseVent_min / vitesseVent_max
        date_debut / date_fin

    Tri :
        date, nom, surface et ordre logique du risque.
    """

    donnees = donnees or {}

    zones = Environnement.objects.all()

    # --------------------------------------------------
    # 1. RECHERCHE TEXTUELLE
    # --------------------------------------------------

    # Recherche sans tenir compte des accents ni de la casse (voir
    # normaliser_texte) : comparaison faite en Python sur les noms.
    q = normaliser_texte(donnees.get("q"))

    if q:
        ids = [
            pk
            for pk, nom in zones.values_list("pk", "nomZone")
            if q in normaliser_texte(nom)
        ]
        zones = zones.filter(pk__in=ids)

    # --------------------------------------------------
    # 2. FILTRES PRINCIPAUX
    # --------------------------------------------------

    if donnees.get("type_vegetation"):
        zones = zones.filter(
            typeVegetation=donnees["type_vegetation"]
        )

    if donnees.get("niveau_floraison"):
        zones = zones.filter(
            niveauFloraison=donnees["niveau_floraison"]
        )

    if donnees.get("niveau_risque"):
        zones = zones.filter(
            niveauRisque=donnees["niveau_risque"]
        )

    # --------------------------------------------------
    # 3. FILTRES NUMÉRIQUES AVANCÉS
    # --------------------------------------------------

    filtres_numeriques = {
        "surface": ("surface_min", "surface_max"),
        "temperature": ("temperature_min", "temperature_max"),
        "humidite": ("humidite_min", "humidite_max"),
        "precipitation": (
            "precipitation_min",
            "precipitation_max",
        ),
        "vitesseVent": ("vitesseVent_min", "vitesseVent_max"),
    }

    for champ, (cle_min, cle_max) in filtres_numeriques.items():

        minimum = donnees.get(cle_min)
        maximum = donnees.get(cle_max)

        if minimum is not None:
            zones = zones.filter(
                **{f"{champ}__gte": minimum}
            )

        if maximum is not None:
            zones = zones.filter(
                **{f"{champ}__lte": maximum}
            )

    # --------------------------------------------------
    # 4. FILTRE PAR PÉRIODE
    # --------------------------------------------------

    date_debut = donnees.get("date_debut")
    date_fin = donnees.get("date_fin")

    if date_debut:
        zones = zones.filter(
            dateMesure__date__gte=date_debut
        )

    if date_fin:
        zones = zones.filter(
            dateMesure__date__lte=date_fin
        )

    # --------------------------------------------------
    # 5. TRI
    # --------------------------------------------------

    tri = donnees.get("tri") or "date_desc"

    if tri == "risque_asc":
        zones = zones.order_by(
            _ordre_enum("niveauRisque", ORDRE_RISQUE),
            "-dateMesure",
            "-idZone",
        )

    elif tri == "risque_desc":
        zones = zones.order_by(
            _ordre_enum("niveauRisque", ORDRE_RISQUE, decroissant=True),
            "-dateMesure",
            "-idZone",
        )

    elif tri == "floraison_desc":
        zones = zones.order_by(
            _ordre_enum("niveauFloraison", ORDRE_FLORAISON, decroissant=True),
            "-dateMesure",
            "-idZone",
        )

    elif tri == "nom_asc":
        zones = _ordre_par_nom(zones)

    else:
        ordre = TRIS.get(tri, TRIS["date_desc"])
        zones = zones.order_by(*ordre)

    return zones


def _repartition_statistique(zones, champ, choix):
    """Retourne les effectifs dans l'ordre métier des choix du modèle."""
    comptes = dict(
        zones.order_by()
        .values(champ)
        .annotate(nombre=Count("idZone"))
        .values_list(champ, "nombre")
    )
    repartition = [
        {"label": libelle, "nombre": comptes.get(valeur, 0)}
        for valeur, libelle in choix
    ]
    non_renseigne = comptes.get("", 0) + comptes.get(None, 0)
    if non_renseigne:
        repartition.append({"label": "Non renseigné", "nombre": non_renseigne})
    return repartition


def calculer_statistiques_environnement(filtres=None):
    """Calcule les KPI et les séries graphiques à partir des zones filtrées."""
    filtres = filtres or {}
    zones = Environnement.objects.all()

    for cle, champ in (
        ("type_vegetation", "typeVegetation"),
        ("niveau_floraison", "niveauFloraison"),
        ("niveau_risque", "niveauRisque"),
    ):
        if filtres.get(cle):
            zones = zones.filter(**{champ: filtres[cle]})

    if filtres.get("date_debut"):
        zones = zones.filter(dateMesure__date__gte=filtres["date_debut"])
    if filtres.get("date_fin"):
        zones = zones.filter(dateMesure__date__lte=filtres["date_fin"])

    totaux = zones.aggregate(
        nombre=Count("idZone"),
        surface=Sum("surface"),
        temperature=Avg("temperature"),
        humidite=Avg("humidite"),
        precipitation=Avg("precipitation"),
        types_vegetation=Count(
            "typeVegetation",
            distinct=True,
            filter=~Q(typeVegetation=""),
        ),
    )

    repartitions = {
        "vegetation": _repartition_statistique(
            zones, "typeVegetation", TypeVegetation.choices
        ),
        "floraison": _repartition_statistique(
            zones, "niveauFloraison", NiveauFloraison.choices
        ),
        "risque": _repartition_statistique(
            zones, "niveauRisque", NiveauRisque.choices
        ),
    }

    # Chaque zone ne conserve qu'un seul relevé (le dernier) : il n'existe pas
    # d'historique permettant de tracer une évolution. On présente donc
    # l'ancienneté des derniers relevés, calculée à partir de dateMesure.
    aujourd_hui = timezone.localdate()
    anciennete = [0, 0, 0]
    dates = []
    for date_mesure in zones.order_by().values_list("dateMesure", flat=True):
        if date_mesure is None:
            continue
        jour = timezone.localtime(date_mesure).date()
        dates.append(jour)
        age = (aujourd_hui - jour).days
        if age <= RELEVE_RECENT_JOURS:
            anciennete[0] += 1
        elif age <= RELEVE_ANCIEN_JOURS:
            anciennete[1] += 1
        else:
            anciennete[2] += 1

    surfaces_floraison = dict(
        zones.order_by()
        .values("niveauFloraison")
        .annotate(total=Sum("surface"))
        .values_list("niveauFloraison", "total")
    )

    statistiques = {
        "total": totaux["nombre"] or 0,
        "surface_totale": (
            round(totaux["surface"], 2) if totaux["surface"] is not None else None
        ),
        "temperature_moyenne": (
            round(totaux["temperature"], 1)
            if totaux["temperature"] is not None
            else None
        ),
        "humidite_moyenne": (
            round(totaux["humidite"], 1)
            if totaux["humidite"] is not None
            else None
        ),
        "precipitation_moyenne": (
            round(totaux["precipitation"], 1)
            if totaux["precipitation"] is not None
            else None
        ),
        "types_vegetation": totaux["types_vegetation"] or 0,
        # Période réellement couverte par les relevés pris en compte.
        "releve_le_plus_ancien": min(dates) if dates else None,
        "releve_le_plus_recent": max(dates) if dates else None,
    }
    graphiques = {
        cle: {
            "labels": [ligne["label"] for ligne in lignes],
            "data": [ligne["nombre"] for ligne in lignes],
        }
        for cle, lignes in repartitions.items()
    }
    # Surface (ha) par niveau de floraison, dans l'ordre des libellés.
    graphiques["floraison"]["surfaces"] = [
        round(surfaces_floraison.get(valeur) or 0, 2)
        for valeur, _ in NiveauFloraison.choices
    ]
    if len(graphiques["floraison"]["labels"]) > len(NiveauFloraison.choices):
        non_renseigne = (surfaces_floraison.get("") or 0) + (
            surfaces_floraison.get(None) or 0
        )
        graphiques["floraison"]["surfaces"].append(round(non_renseigne, 2))
    graphiques["anciennete"] = {
        "labels": [
            f"{RELEVE_RECENT_JOURS} jours ou moins",
            f"{RELEVE_RECENT_JOURS + 1} à {RELEVE_ANCIEN_JOURS} jours",
            f"Plus de {RELEVE_ANCIEN_JOURS} jours",
        ],
        "data": anciennete,
    }

    return statistiques, graphiques


# ---------------------------------------------------------------------------
# Ruches rattachées à une zone (lecture seule du module rucheapp)
# ---------------------------------------------------------------------------

def _modele_ruche():
    """Modèle Ruche obtenu sans import direct (lève LookupError s'il est absent)."""
    return apps.get_model("rucheapp", "Ruche")


def ruches_par_zone(ids):
    """
    Retourne (ruches, verifiable) pour les zones dont les identifiants sont
    donnés : `ruches` associe chaque idZone à la liste des codes de ruches
    rattachées ; `verifiable` vaut False si la vérification est impossible
    (application rucheapp absente, champ idZone introuvable, table absente).
    Dans ce cas, l'appelant doit REFUSER toute suppression.

    Lecture seule : aucune donnée de rucheapp n'est modifiée. Le modèle est
    obtenu par apps.get_model pour ne pas importer rucheapp directement.

    Ruche.idZone est une clé étrangère vers Environnement avec
    on_delete=PROTECT (rucheapp, migration 0006) : Django refuse lui-même la
    suppression d'une zone qui a des ruches (ProtectedError), y compris si une
    ruche est rattachée entre cette vérification et la suppression. Cette
    vérification préalable reste utile pour afficher un message clair, avec
    les codes des ruches, avant toute tentative de suppression.
    """
    ids = [int(i) for i in ids]
    ruches = {i: [] for i in ids}
    if not ids:
        return ruches, True
    try:
        Ruche = _modele_ruche()
        # Point de sauvegarde : une erreur SQL ne doit pas casser la
        # transaction englobante éventuelle.
        with transaction.atomic():
            lignes = list(
                Ruche.objects.filter(idZone__in=ids)
                .order_by("code_ruche")
                .values_list("idZone", "code_ruche")
            )
    except (LookupError, FieldError, DatabaseError) as exc:
        logger.warning("Vérification des ruches rattachées impossible : %s", exc)
        return ruches, False
    for id_zone, code in lignes:
        ruches.setdefault(id_zone, []).append(code)
    return ruches, True
