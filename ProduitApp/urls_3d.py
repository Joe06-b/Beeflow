"""
Routes des fonctionnalités avancées (fichier ajouté, urls.py n'est pas modifié).
Elles s'ajoutent au namespace « produits_front » via une ligne dans ProduitApp/urls.py
(voir INSTALLATION_IA_3D.md).
"""
from django.urls import path

from . import views_galerie, views_inspection, views_statistiques, views_studio

urlpatterns = [
    # Inspecteur qualité IA BeeFlow
    path("inspecteur-ia/", views_inspection.inspecteur, name="inspecteur"),
    path("inspecteur-ia/analyser/", views_inspection.analyser, name="inspecteur_analyser"),

    # Studio de conception 3D BeeFlow (fiche facultative, liée au produit)
    path("<int:pk>/studio-3d/", views_studio.studio, name="studio_3d"),
    path("<int:pk>/studio-3d/generer/", views_studio.generer, name="studio_generer"),
    path("<int:pk>/studio-3d/sauvegarder/", views_studio.sauvegarder, name="studio_sauvegarder"),
    path("<int:pk>/studio-3d/logo/", views_studio.televerser_logo, name="studio_logo"),
    path("<int:pk>/studio-3d/supprimer/", views_studio.supprimer_fiche, name="studio_supprimer"),

    # Galerie 3D des produits BeeFlow + fiche imprimable + export Word
    path("galerie-3d/", views_galerie.galerie, name="galerie_3d"),
    path("galerie-3d/export-word/", views_galerie.export_word, name="galerie_export_word"),
    path("<int:pk>/fiche-3d/", views_galerie.fiche_imprimable, name="fiche_3d"),

    # Fenêtre « Statistiques » de la liste des produits
    path("statistiques/donnees/", views_statistiques.donnees, name="statistiques_donnees"),
]
