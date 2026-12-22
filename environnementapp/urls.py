from django.urls import path

from . import meteo_pages, meteo_views, views, views_anomalies, views_evaluation

app_name = "environnement"

urlpatterns = [
    path("meteo/", meteo_pages.fo_meteo, name="meteo"),
    path("api/meteo/zones/", meteo_views.api_liste_zones, name="api_zones_meteo"),
    path(
        "api/meteo/zones/<int:pk>/",
        meteo_views.api_meteo_zone,
        name="api_meteo_zone",
    ),
    path(
        "api/meteo/zones/<int:pk>/actualiser/",
        meteo_views.api_actualiser_meteo,
        name="api_actualiser_meteo",
    ),
    path("", views.liste_environnements, name="liste"),
    path("alertes/", views.fo_alertes, name="alertes"),
    path("evaluation/", views_evaluation.fo_evaluation, name="evaluation"),
    path("evaluation/recalculer/", views_evaluation.fo_recalculer, name="evaluation_recalculer"),
    # US 5.11 : anomalies environnementales (consultation)
    path("anomalies/", views_anomalies.fo_anomalies, name="anomalies"),
    path("anomalies/<int:pk>/", views_anomalies.fo_anomalie_detail, name="anomalie_detail"),
    path("ajouter/", views.ajouter_environnement, name="ajouter"),
    path("<int:pk>/", views.detail_environnement, name="detail"),
    path("<int:pk>/modifier/", views.modifier_environnement, name="modifier"),
    path("<int:pk>/supprimer/", views.supprimer_environnement, name="supprimer"),
]
