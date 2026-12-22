
"""
Vues FRONTOFFICE du module Gestion des Environnements.
Recherche, filtres et tri.
"""

from django.contrib import messages
from django.db import transaction
from django.db.models import ProtectedError, Sum
from django.shortcuts import get_object_or_404, redirect, render

from .forms import EnvironnementForm, RechercheEnvironnementForm
from .meteo_pages import _api_urls
from .ia.service_evaluation import derniere_evaluation, presenter
from .models import Environnement
from .regles_apicoles import contexte_regles_meteo, zones_a_surveiller
from .services import filtrer_environnements, ruches_par_zone


MESSAGE_VERIFICATION_IMPOSSIBLE = (
    "Vérification des ruches rattachées impossible : suppression annulée."
)


def _ruches_de_la_zone(zone):
    """(codes des ruches rattachées, vérification possible) pour une zone."""
    ruches, verifiable = ruches_par_zone([zone.pk])
    return ruches.get(zone.pk, []), verifiable


TEMPLATE_DIR = "frontoffice/environnementapp/"


# ---------------------------------------------------------------------------
# Liste des zones environnementales avec recherche, filtres et tri
# ---------------------------------------------------------------------------

def liste_environnements(request):
    form = RechercheEnvironnementForm(request.GET or None)

    if form.is_valid():
        donnees = form.cleaned_data
    else:
        donnees = {}

    zones = filtrer_environnements(donnees)

    # Statistiques globales : indépendantes des filtres
    toutes_les_zones = Environnement.objects.all()

    nb_total = toutes_les_zones.count()

    surface_totale = (
        toutes_les_zones.aggregate(total=Sum("surface"))["total"] or 0
    )

    nb_vegetations = (
        toutes_les_zones.values("typeVegetation").distinct().count()
    )

    # 5.13 C : zones à surveiller d'après les données enregistrées
    # (risque Élevé/Critique ou relevé de plus de 30 jours), sans appel météo.
    nb_zones_a_surveiller = len(zones_a_surveiller(toutes_les_zones))

    # Conservation des paramètres GET pour les liens de pagination
    params = request.GET.copy()
    params.pop("page", None)

    context = {
        "form": form,
        "zones": zones,
        "nb_total": nb_total,
        "nb_resultats": zones.count(),
        "surface_totale": round(surface_totale, 1),
        "nb_vegetations": nb_vegetations,
        "nb_zones_a_surveiller": nb_zones_a_surveiller,
        "params": params.urlencode(),
    }

    return render(
        request,
        TEMPLATE_DIR + "liste.html",
        context,
    )


# ---------------------------------------------------------------------------
# Alertes (5.13)
# ---------------------------------------------------------------------------

def fo_alertes(request):
    """
    Page des alertes. Le rendu serveur n'appelle jamais l'API météo :
    - zones à surveiller : calculées à partir des données enregistrées ;
    - alertes 72 h et prévisions 3 jours : chargées ensuite par le navigateur
      (meteo_alertes.js) via l'API météo existante, zone par zone.
    """
    zones = list(Environnement.objects.order_by("nomZone", "idZone"))
    return render(
        request,
        TEMPLATE_DIR + "alertes.html",
        {
            "zones": zones,
            "zones_a_surveiller": zones_a_surveiller(zones),
            "regles_vol": contexte_regles_meteo(),
            **_api_urls("environnement"),
        },
    )


# ---------------------------------------------------------------------------
# Détail d'une zone
# ---------------------------------------------------------------------------

def detail_environnement(request, pk):
    zone = get_object_or_404(Environnement, pk=pk)
    ruches, ruches_verifiables = _ruches_de_la_zone(zone)

    return render(
        request,
        TEMPLATE_DIR + "detail.html",
        {
            "zone": zone,
            "ruches": ruches,
            "ruches_verifiables": ruches_verifiables,
            "evaluation": presenter(derniere_evaluation(zone)),
        },
    )


# ---------------------------------------------------------------------------
# Ajouter une zone
# ---------------------------------------------------------------------------

def ajouter_environnement(request):
    if request.method == "POST":
        form = EnvironnementForm(request.POST)

        if form.is_valid():
            zone = form.save()

            messages.success(
                request,
                f"La zone n°{zone.idZone} a été ajoutée avec succès.",
            )

            return redirect("environnement:detail", pk=zone.pk)

        messages.error(
            request,
            "Le formulaire contient des erreurs. Veuillez les corriger.",
        )

    else:
        form = EnvironnementForm()

    return render(
        request,
        TEMPLATE_DIR + "form.html",
        {
            "form": form,
            "titre": "Ajouter une zone environnementale",
            "mode": "ajout",
        },
    )


# ---------------------------------------------------------------------------
# Modifier une zone
# ---------------------------------------------------------------------------

def modifier_environnement(request, pk):
    zone = get_object_or_404(Environnement, pk=pk)

    if request.method == "POST":
        form = EnvironnementForm(request.POST, instance=zone)

        if form.is_valid():
            form.save()

            messages.success(
                request,
                f"La zone n°{zone.idZone} a été modifiée avec succès.",
            )

            return redirect("environnement:detail", pk=zone.pk)

        messages.error(
            request,
            "Le formulaire contient des erreurs. Veuillez les corriger.",
        )

    else:
        form = EnvironnementForm(instance=zone)

    return render(
        request,
        TEMPLATE_DIR + "form.html",
        {
            "form": form,
            "zone": zone,
            "titre": f"Modifier {zone.nomZone}",
            "mode": "modification",
        },
    )


# ---------------------------------------------------------------------------
# Supprimer une zone
# ---------------------------------------------------------------------------

def supprimer_environnement(request, pk):
    zone = get_object_or_404(Environnement, pk=pk)

    if request.method == "POST":
        numero = zone.idZone
        # Vérification refaite côté serveur au moment de la suppression :
        # la page de confirmation n'est qu'un avertissement.
        try:
            with transaction.atomic():
                ruches, verifiable = _ruches_de_la_zone(zone)
                if verifiable and not ruches:
                    zone.delete()
        except ProtectedError:
            # Ruche rattachée entre la vérification et la suppression :
            # la clé étrangère PROTECT de rucheapp bloque la suppression.
            messages.error(
                request,
                f"La zone n°{numero} ne peut pas être supprimée : des ruches "
                "y ont été rattachées entre-temps.",
            )
            return redirect("environnement:detail", pk=zone.pk)

        if not verifiable:
            messages.error(request, MESSAGE_VERIFICATION_IMPOSSIBLE)
            return redirect("environnement:detail", pk=zone.pk)
        if ruches:
            messages.error(
                request,
                f"La zone n°{numero} ne peut pas être supprimée : "
                f"{len(ruches)} ruche(s) y sont rattachées ({', '.join(ruches)}).",
            )
            return redirect("environnement:detail", pk=zone.pk)

        messages.success(
            request,
            f"La zone n°{numero} a été supprimée.",
        )

        return redirect("environnement:liste")

    ruches, ruches_verifiables = _ruches_de_la_zone(zone)

    return render(
        request,
        TEMPLATE_DIR + "confirmer_suppression.html",
        {
            "zone": zone,
            "ruches": ruches,
            "ruches_verifiables": ruches_verifiables,
            "suppression_bloquee": bool(ruches) or not ruches_verifiables,
        },
    )
