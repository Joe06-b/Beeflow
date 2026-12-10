from django.contrib import admin

from .models import HistoriqueStock, Stock


@admin.register(Stock)
class StockAdmin(admin.ModelAdmin):
    list_display = (
        "nom_stock", "type_stock", "emplacement",
        "quantite_actuelle", "capacite_max", "taux_remplissage", "statut",
    )
    list_filter = ("type_stock", "statut")
    search_fields = ("nom_stock", "emplacement")
    readonly_fields = ("quantite_actuelle", "taux_remplissage", "statut", "date_creation", "date_modification")
    filter_horizontal = ("responsables",)


@admin.register(HistoriqueStock)
class HistoriqueStockAdmin(admin.ModelAdmin):
    """Consultation seule : l'historique est rempli automatiquement."""
    list_display = ("stock", "date", "volume", "capacite", "taux_remplissage", "statut", "evenement")
    list_filter = ("evenement", "statut", "stock")
    date_hierarchy = "date"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False