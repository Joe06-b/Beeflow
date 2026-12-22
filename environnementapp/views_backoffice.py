
"""
Vues du BACK OFFICE (administration) de la Gestion des Environnements.
Accès libre : le contrôle d'accès sera ajouté lors de l'intégration avec UtilisateursApp.
Recherche, filtres avancés, tri, pagination et export CSV.
"""

import csv
import io

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import ProtectedError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    EnvironnementForm,
    RechercheEnvironnementForm,
    StatistiquesEnvironnementForm,
)
from .ia.service_evaluation import derniere_evaluation, presenter
from .models import Environnement
from .services import (
    calculer_statistiques_environnement,
    filtrer_environnements,
    ruches_par_zone,
)
from .views import MESSAGE_VERIFICATION_IMPOSSIBLE


TEMPLATE_DIR = "backoffice/environnementapp/"
PAR_PAGE = 10


def _contexte(page_title, **extra):
    """Variables attendues par base_backoffice.html."""
    return {
        "page_title": page_title,
        "active_page": "environnement",
        **extra,
    }


def _filtres(request):
    """
    Récupère le formulaire de recherche et ses données validées.
    Les données retournées sont directement utilisables par le service.
    """
    form = RechercheEnvironnementForm(request.GET or None)

    donnees = form.cleaned_data if form.is_valid() else {}

    return form, donnees


# ---------------------------------------------------------------------------
# A. Liste des zones avec recherche, filtres et tri
# ---------------------------------------------------------------------------

def bo_liste(request):
    form, donnees = _filtres(request)

    zones = filtrer_environnements(donnees)

    # Pagination : 10 résultats par page
    paginator = Paginator(zones, PAR_PAGE)
    page = paginator.get_page(request.GET.get("page"))

    # Conserver tous les filtres dans les liens de pagination
    params = request.GET.copy()
    params.pop("page", None)

    return render(
        request,
        TEMPLATE_DIR + "liste.html",
        _contexte(
            "Gestion des environnements",
            form=form,
            page=page,
            nb_resultats=zones.count(),
            nb_total=Environnement.objects.count(),
            params=params.urlencode(),
        ),
    )


# ---------------------------------------------------------------------------
# B. Ajouter une zone
# ---------------------------------------------------------------------------

def bo_ajouter(request):
    form = EnvironnementForm(
        request.POST if request.method == "POST" else None
    )

    if request.method == "POST":
        if form.is_valid():
            zone = form.save()

            messages.success(request, f"Zone #{zone.idZone} ajoutée.")

            if "enregistrer_et_ajouter" in request.POST:
                return redirect("environnement_bo:ajouter")

            return redirect("environnement_bo:liste")

        messages.error(
            request,
            "Le formulaire contient des erreurs.",
        )

    return render(
        request,
        TEMPLATE_DIR + "form.html",
        _contexte(
            "Ajouter une zone environnementale",
            form=form,
            mode="ajout",
        ),
    )


# ---------------------------------------------------------------------------
# C. Consulter une zone
# ---------------------------------------------------------------------------

def bo_detail(request, pk):
    zone = get_object_or_404(Environnement, pk=pk)
    ruches, verifiable = ruches_par_zone([zone.pk])

    return render(
        request,
        TEMPLATE_DIR + "detail.html",
        _contexte(
            f"Zone : {zone.nomZone}",
            zone=zone,
            ruches=ruches.get(zone.pk, []),
            ruches_verifiables=verifiable,
            evaluation=presenter(derniere_evaluation(zone)),
        ),
    )


def _annoter_ruches(zones):
    """Ajoute à chaque zone la liste `ruches_rattachees` ; retourne verifiable."""
    zones = list(zones)
    ruches, verifiable = ruches_par_zone([z.pk for z in zones])
    for z in zones:
        z.ruches_rattachees = ruches.get(z.pk, [])
    return zones, verifiable


# ---------------------------------------------------------------------------
# D. Modifier une zone
# ---------------------------------------------------------------------------

def bo_modifier(request, pk):
    zone = get_object_or_404(Environnement, pk=pk)

    form = EnvironnementForm(
        request.POST if request.method == "POST" else None,
        instance=zone,
    )

    if request.method == "POST":
        if form.is_valid():
            form.save()

            messages.success(request, f"Zone #{zone.idZone} modifiée.")

            return redirect("environnement_bo:liste")

        messages.error(
            request,
            "Le formulaire contient des erreurs.",
        )

    return render(
        request,
        TEMPLATE_DIR + "form.html",
        _contexte(
            f"Modifier la zone : {zone.nomZone}",
            form=form,
            zone=zone,
            mode="modification",
        ),
    )


# ---------------------------------------------------------------------------
# E. Supprimer une zone (unitaire)
# ---------------------------------------------------------------------------

def bo_supprimer(request, pk):
    zone = get_object_or_404(Environnement, pk=pk)

    if request.method == "POST":
        numero = zone.idZone

        # Vérification refaite côté serveur au moment de la suppression.
        try:
            with transaction.atomic():
                ruches, verifiable = ruches_par_zone([zone.pk])
                codes = ruches.get(zone.pk, [])
                if verifiable and not codes:
                    zone.delete()
        except ProtectedError:
            # Ruche rattachée entre la vérification et la suppression :
            # la clé étrangère PROTECT de rucheapp bloque la suppression.
            messages.error(
                request,
                f"Zone #{numero} non supprimée : des ruches y ont été "
                "rattachées entre-temps.",
            )
            return redirect("environnement_bo:detail", pk=zone.pk)

        if not verifiable:
            messages.error(request, MESSAGE_VERIFICATION_IMPOSSIBLE)
            return redirect("environnement_bo:detail", pk=zone.pk)
        if codes:
            messages.error(
                request,
                f"Zone #{numero} non supprimée : {len(codes)} ruche(s) "
                f"rattachée(s) ({', '.join(codes)}).",
            )
            return redirect("environnement_bo:detail", pk=zone.pk)

        messages.success(request, f"Zone #{numero} supprimée.")

        return redirect("environnement_bo:liste")

    zones, verifiable = _annoter_ruches([zone])

    return render(
        request,
        TEMPLATE_DIR + "confirm_delete.html",
        _contexte(
            "Supprimer une zone",
            zones=zones,
            ruches_verifiables=verifiable,
            nb_supprimables=(
                sum(1 for z in zones if not z.ruches_rattachees) if verifiable else 0
            ),
        ),
    )


# ---------------------------------------------------------------------------
# F. Supprimer plusieurs zones (sélection multiple)
# ---------------------------------------------------------------------------

@require_POST
def bo_supprimer_selection(request):
    ids = [
        i for i in request.POST.getlist("ids")
        if i.isdigit()
    ]

    if not ids:
        messages.warning(
            request,
            "Aucune zone sélectionnée.",
        )
        return redirect("environnement_bo:liste")

    zones = Environnement.objects.filter(pk__in=ids)

    if "confirmer" in request.POST:
        # Les zones et leurs ruches sont relues en base au moment de la
        # confirmation : rien ne dépend de la page affichée auparavant.
        try:
            with transaction.atomic():
                zones_relues, verifiable = _annoter_ruches(zones)
                libres = [z.pk for z in zones_relues if not z.ruches_rattachees]
                conservees = [z for z in zones_relues if z.ruches_rattachees]
                nb = 0
                if verifiable and libres:
                    _, detail = Environnement.objects.filter(pk__in=libres).delete()
                    nb = detail.get(Environnement._meta.label, 0)
        except ProtectedError:
            # Ruche rattachée entre la vérification et la suppression : la
            # clé étrangère PROTECT bloque l'opération groupée et la
            # transaction est annulée, donc aucune zone n'est supprimée.
            messages.warning(
                request,
                "Aucune zone supprimée : des ruches ont été rattachées "
                "entre-temps à une ou plusieurs zones de la sélection. "
                "Vérifiez la sélection puis réessayez.",
            )
            return redirect("environnement_bo:liste")

        if not verifiable:
            messages.error(request, MESSAGE_VERIFICATION_IMPOSSIBLE)
            return redirect("environnement_bo:liste")

        message = f"{nb} zone(s) supprimée(s)."
        if conservees:
            message += (
                f" {len(conservees)} zone(s) conservée(s) car des ruches y sont "
                "rattachées : "
                + ", ".join(f"#{z.idZone} {z.nomZone}" for z in conservees)
                + "."
            )
            messages.warning(request, message)
        else:
            messages.success(request, message)

        return redirect("environnement_bo:liste")

    zones, verifiable = _annoter_ruches(zones)

    return render(
        request,
        TEMPLATE_DIR + "confirm_delete.html",
        _contexte(
            "Supprimer des zones",
            zones=zones,
            multiple=True,
            ruches_verifiables=verifiable,
            nb_supprimables=(
                sum(1 for z in zones if not z.ruches_rattachees) if verifiable else 0
            ),
        ),
    )


# ---------------------------------------------------------------------------
# G. Statistiques environnementales
# ---------------------------------------------------------------------------

def bo_statistiques(request):
    form = StatistiquesEnvironnementForm(request.GET or None)
    valide = form.is_valid()
    filtres = form.cleaned_data if valide else {}
    stats, graphiques = calculer_statistiques_environnement(filtres)

    return render(
        request,
        TEMPLATE_DIR + "statistiques.html",
        _contexte(
            "Statistiques environnementales",
            form=form,
            stats=stats,
            graphiques=graphiques,
            filtres_invalides=form.is_bound and not valide,
        ),
    )


# ---------------------------------------------------------------------------
# H. Export CSV
# Toutes les lignes correspondant aux filtres actifs, sans pagination.
# ---------------------------------------------------------------------------

def bo_export_csv(request):
    form, donnees = _filtres(request)

    # Ne pas exporter toutes les données si les critères sont invalides.
    if form.is_bound and not form.is_valid():
        messages.error(
            request,
            "Certains critères de recherche sont invalides. "
            "Veuillez les corriger avant l'export.",
        )
        return redirect("environnement_bo:liste")

    # Le service applique exactement les mêmes filtres et le même tri
    # que la liste du Backoffice.
    zones = filtrer_environnements(donnees)

    tampon = io.StringIO()

    writer = csv.writer(
        tampon,
        delimiter=";",
        lineterminator="\r\n",
    )

    writer.writerow([
        "ID",
        "Nom de la zone",
        "Type de végétation",
        "Surface (ha)",
        "Latitude",
        "Longitude",
        "Température (°C)",
        "Humidité (%)",
        "Précipitations (mm)",
        "Vitesse vent (km/h)",
        "Niveau floraison",
        "Date mesure",
        "Niveau risque",
        "Score qualité",
    ])

    # Pas de pagination : export de tous les résultats filtrés.
    for z in zones.iterator():
        writer.writerow([
            z.idZone,
            z.nomZone,
            z.get_typeVegetation_display(),
            z.surface,
            z.latitude,
            z.longitude,
            z.temperature,
            z.humidite,
            z.precipitation,
            z.vitesseVent,
            z.get_niveauFloraison_display(),
            (
                timezone.localtime(z.dateMesure).strftime("%d/%m/%Y %H:%M")
                if z.dateMesure
                else ""
            ),
            z.get_niveauRisque_display(),
            "" if z.scoreQualite is None else z.scoreQualite,
        ])

    nom = f"environnements_{timezone.localdate():%Y%m%d}.csv"

    response = HttpResponse(
        tampon.getvalue().encode("utf-8-sig"),
        content_type="text/csv; charset=utf-8",
    )

    response["Content-Disposition"] = (
        f'attachment; filename="{nom}"'
    )

    return response
