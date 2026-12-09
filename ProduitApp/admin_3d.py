"""Administration de la fiche 3D (facultatif : voir INSTALLATION_IA_3D.md, section 6)."""
from django.contrib import admin

from .models_3d import FicheProduit3D


@admin.register(FicheProduit3D)
class FicheProduit3DAdmin(admin.ModelAdmin):
    list_display = ("produit", "nom_commercial", "statut", "numero_lot", "updated_at")
    list_filter = ("statut", "produit__categorie_produit")
    search_fields = ("nom_commercial", "numero_lot", "produit__code_barre")
    readonly_fields = ("created_at", "updated_at", "valide_le")
