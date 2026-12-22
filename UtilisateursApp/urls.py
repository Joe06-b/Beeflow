
from django.urls import path
from . import views
from SuiviSanitaireApp.preferences import traduire_urls

app_name = 'utilisateurs'

urlpatterns = [
    path('', views.UtilisateurListView.as_view(), name='liste'),
    path('statistiques/', views.UtilisateurStatistiquesView.as_view(), name='statistiques'),
    path('historique/', views.UtilisateurHistoriqueView.as_view(), name='historique'),
    path('historique/<int:pk>/supprimer/', views.HistoriqueUtilisateurDeleteView.as_view(), name='supprimer_historique'),
    path('securite/', views.SecuriteDashboardView.as_view(), name='securite'),
    path('securite/<int:pk>/', views.SecuriteDetailView.as_view(), name='securite_detail'),
    path('securite/<int:pk>/autoriser/', views.securite_autoriser_view, name='securite_autoriser'),
    path('securite/<int:pk>/bloquer/', views.securite_basculer_blocage_appareil_view, name='securite_bloquer_appareil'),
    path('securite/<int:pk>/supprimer/', views.securite_supprimer_view, name='securite_supprimer'),
    path('export-csv/', views.utilisateur_export_csv, name='export_csv'),
    path('ajouter/', views.UtilisateurCreateView.as_view(), name='ajouter'),
    path('<int:pk>/', views.UtilisateurDetailView.as_view(), name='detail'),
    path('<int:pk>/modifier/', views.UtilisateurUpdateView.as_view(), name='modifier'),
    path('<int:pk>/supprimer/', views.UtilisateurDeleteView.as_view(), name='supprimer'),
    path('modifier-mon-compte/',views.ModifierMonCompteView.as_view(),name='modifier_mon_compte'),
    path('supprimer-mon-compte/',views.SupprimerMonCompteView.as_view(),name='supprimer_mon_compte'),
]

urlpatterns = traduire_urls(urlpatterns)
