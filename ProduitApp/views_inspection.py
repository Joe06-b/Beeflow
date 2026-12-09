"""Vues du Inspecteur qualité IA BeeFlow (front office, module Produits)."""
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from .models import Produit
from .services_inference import ModeleIndisponible, informations_modele
from .services_inspection import ImageInvalide, inspecter

TEMPLATE_DIR = "frontoffice/produits/"


@require_GET
def inspecteur(request):
    produit = None
    pid = request.GET.get("produit", "")
    if pid.isdigit() and len(pid) < 18:
        produit = Produit.objects.filter(pk=int(pid)).first()
    meta = informations_modele()
    return render(request, TEMPLATE_DIR + "inspecteur_ia.html", {
        "produit": produit, "modele": meta, "modele_disponible": meta is not None,
    })


@require_POST
def analyser(request):
    fichier = request.FILES.get("image")
    if not fichier:
        return JsonResponse({"ok": False, "code": "image_manquante", "message": "Aucune photographie reçue."}, status=400)
    try:
        rapport = inspecter(fichier)
    except ImageInvalide as exc:
        return JsonResponse({"ok": False, "code": "image_invalide", "message": str(exc)}, status=400)
    except ModeleIndisponible as exc:
        return JsonResponse({"ok": False, "code": "modele_indisponible",
                             "message": "Le modèle d'inspection n'est pas disponible sur ce serveur.", "detail": str(exc)}, status=503)
    return JsonResponse({"ok": True, "rapport": rapport})
