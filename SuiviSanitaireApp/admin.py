from django.contrib import admin

from .models import AnalyseIA, SuiviSanitaire


@admin.register(SuiviSanitaire)
class SuiviSanitaireAdmin(admin.ModelAdmin):
    list_display = ("id_suivi", "ruche", "date_suivi", "etat_sante", "niveau_risque", "maladie_detectee", "date_prochain_controle")
    list_filter = ("etat_sante", "niveau_risque", "ruche")
    search_fields = ("maladie_detectee", "symptomes", "observation", "type_traitement", "ruche__code_ruche")
    list_select_related = ("ruche",)
    date_hierarchy = "date_suivi"



@admin.register(AnalyseIA)
class AnalyseIAAdmin(admin.ModelAdmin):
    list_display = ("id_analyse", "ruche", "date_analyse", "statut_photo", "proba_varroa", "maladie_predite", "risque_predit", "suivi")
    list_filter = ("risque_predit", "statut_photo", "maladie_predite")
    search_fields = ("ruche__code_ruche", "maladie_predite", "observation")
    list_select_related = ("ruche", "suivi")
    readonly_fields = ("date_analyse",)
