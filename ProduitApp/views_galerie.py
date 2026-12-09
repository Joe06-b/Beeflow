"""Vues de la Galerie 3D des produits BeeFlow, de la fiche imprimable et de l'export Word."""
import logging

from django.contrib import messages
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import Produit
from .models_3d import FicheProduit3D, StatutFiche
from .services_config3d import config_depuis_fiche
from .services_export_word import generer_catalogue

TEMPLATE_DIR = "frontoffice/produits/"
CATEGORIES = list(Produit._meta.get_field("categorie_produit").choices)


def _date(d):
    return d.strftime("%d/%m/%Y") if d else ""


def fiches_validees(params=None):
    qs = FicheProduit3D.objects.filter(statut=StatutFiche.VALIDEE).select_related("produit").order_by("produit__categorie_produit", "nom_commercial")
    params = params or {}
    categorie = params.get("categorie", "")
    if categorie in dict(CATEGORIES):
        qs = qs.filter(produit__categorie_produit=categorie)
    q = (params.get("q") or "").strip()[:80]
    if q:
        qs = qs.filter(Q(nom_commercial__icontains=q) | Q(produit__origine_florale__icontains=q) | Q(numero_lot__icontains=q))
    return qs


def donnees_galerie(fiche):
    p = fiche.produit
    return {
        "id": p.pk, "nom": fiche.nom_commercial or str(p), "categorie": p.categorie_produit,
        "categorie_libelle": p.get_categorie_produit_display(), "origine": p.origine_florale,
        "description": fiche.description_marketing, "description_sensorielle": fiche.description_sensorielle,
        "prix": str(p.prix), "quantite": f"{p.quantite.normalize():f}", "unite": "unité(s)" if p.unite == "unite" else p.unite,
        "lot": fiche.numero_lot, "date_recolte": _date(fiche.date_recolte),
        "date_conditionnement": _date(fiche.date_conditionnement), "date_peremption": _date(fiche.date_peremption),
        "duree_conservation": fiche.duree_conservation, "conservation": fiche.conditions_conservation,
        "config": config_depuis_fiche(fiche), "logo_url": fiche.logo.url if fiche.logo else "",
        "rendu_url": fiche.rendu.url if fiche.rendu else "",
        "urls": {"fiche": reverse("produits_front:fiche_3d", args=[p.pk]),
                 "studio": reverse("produits_front:studio_3d", args=[p.pk])},
    }


@require_GET
def galerie(request):
    fiches = list(fiches_validees())
    return render(request, TEMPLATE_DIR + "galerie_3d.html", {
        "fiches": fiches, "categories": CATEGORIES,
        "galerie_data": {"produits": [donnees_galerie(f) for f in fiches],
                         "categories": CATEGORIES,
                         "urls": {"export": reverse("produits_front:galerie_export_word")}},
    })


@require_GET
def fiche_imprimable(request, pk):
    fiche = get_object_or_404(FicheProduit3D.objects.select_related("produit"), produit_id=pk)
    return render(request, TEMPLATE_DIR + "fiche_3d_imprimable.html", {"fiche": fiche, "produit": fiche.produit})


@require_GET
def export_word(request):
    fiches = fiches_validees(request.GET)
    ids = [i for i in request.GET.get("ids", "").split(",") if i.isdigit() and len(i) < 18][:500]
    if ids:
        fiches = fiches.filter(produit_id__in=[int(i) for i in ids])
    try:
        fichier = generer_catalogue(fiches)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("Échec de l'export Word du catalogue")
        messages.error(request, "Le catalogue Word n'a pas pu être généré. Réessayez ; si le problème continue, consultez le terminal du serveur.")
        return redirect("produits_front:galerie_3d")
    nom = f"catalogue-beeflow-{timezone.localdate().strftime('%Y%m%d')}.docx"
    reponse = HttpResponse(fichier.getvalue(), content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    reponse["Content-Disposition"] = f'attachment; filename="{nom}"'
    return reponse
