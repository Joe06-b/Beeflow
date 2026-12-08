from django.urls import path

from . import views, views_butineuse, views_ia
from .preferences import changer_langue, traduire_urls

app_name = "suivi_sanitaire"

urlpatterns = [
    path("", views.liste_suivis, name="liste"),
    path("ajouter/", views.ajouter_suivi, name="ajouter"),
    path("alertes/", views.alertes_suivis, name="alertes"),
    path("alertes/compte/", views.alertes_compte, name="alertes_compte"),
    path("maladies/", views.atlas_maladies, name="atlas"),
    # Métier IA : diagnostic par photo + symptômes
    path("diagnostic-ia/", views_ia.diagnostic_ia, name="diagnostic_ia"),
    path("diagnostic-ia/<int:pk>/", views_ia.resultat_ia, name="resultat_ia"),
    # Butineuse, l'abeille assistante
    path("butineuse/", views_butineuse.butineuse_api, name="butineuse"),
    path("maladies/<slug:slug>/3d/", views.maladie_3d, name="maladie_3d"),
    path("maladies/<slug:slug>/evolution/", views.maladie_evolution, name="maladie_evolution"),
    path("<int:pk>/", views.detail_suivi, name="detail"),
    path("<int:pk>/modifier/", views.modifier_suivi, name="modifier"),
    path("<int:pk>/supprimer/", views.supprimer_suivi, name="supprimer"),
]

# Toutes les pages du module s'affichent dans la langue choisie (fr / en / ar)
urlpatterns = traduire_urls(urlpatterns) + [
    path("langue/", changer_langue, name="changer_langue"),
]
