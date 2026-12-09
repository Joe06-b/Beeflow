"""Données de la fenêtre « Statistiques » du front office (mêmes chiffres que la page du back office)."""
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .services import statistiques_produits


@require_GET
def donnees(request):
    return JsonResponse(statistiques_produits())
