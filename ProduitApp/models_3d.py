"""
Modèle complémentaire du Studio de conception 3D BeeFlow (fichier ajouté, models.py n'est pas modifié).

Django ne charge automatiquement que models.py : ce module doit être importé une fois depuis
ProduitApp/models.py (une ligne, voir INSTALLATION_IA_3D.md) pour que le modèle soit reconnu.
"""
from django.core.exceptions import ValidationError
from django.db import models

from .models import Produit


# ==========================================================================
# Studio de conception 3D BeeFlow : fiche produit personnalisée (facultative)
# Modèle complémentaire lié au produit : le modèle Produit n'est pas modifié.
# ==========================================================================
class StatutFiche(models.TextChoices):
    BROUILLON = "brouillon", "Brouillon"
    VALIDEE = "validee", "Validée"


class FicheProduit3D(models.Model):
    produit = models.OneToOneField(Produit, on_delete=models.CASCADE, related_name="fiche_3d")

    # Textes (propositions modifiables par l'utilisateur)
    nom_commercial = models.CharField(max_length=120, blank=True)
    description_marketing = models.TextField(max_length=1500, blank=True)
    description_sensorielle = models.TextField(max_length=1500, blank=True)

    # Traçabilité : uniquement saisie par l'utilisateur, jamais générée
    numero_lot = models.CharField(max_length=40, blank=True)
    date_recolte = models.DateField(null=True, blank=True)
    date_conditionnement = models.DateField(null=True, blank=True)
    date_peremption = models.DateField(null=True, blank=True)
    dates_confirmees = models.BooleanField(default=False)
    duree_conservation = models.CharField(max_length=80, blank=True)
    conditions_conservation = models.TextField(max_length=600, blank=True)
    conseils_utilisation = models.TextField(max_length=600, blank=True)
    informations_complementaires = models.TextField(max_length=1000, blank=True)

    # Configuration 3D (validée par services_config3d avant enregistrement)
    packaging = models.JSONField(default=dict, blank=True)
    couleurs = models.JSONField(default=dict, blank=True)
    etiquette = models.JSONField(default=dict, blank=True)
    scene = models.JSONField(default=dict, blank=True)
    mise_en_page = models.JSONField(default=dict, blank=True)

    logo = models.ImageField(upload_to="produits/fiches3d/logos/", blank=True)
    rendu = models.ImageField(upload_to="produits/fiches3d/rendus/", blank=True)

    statut = models.CharField(max_length=12, choices=StatutFiche.choices, default=StatutFiche.BROUILLON)
    valide_le = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Fiche produit 3D"
        verbose_name_plural = "Fiches produits 3D"
        ordering = ["-updated_at"]

    def __str__(self):
        return self.nom_commercial or f"Fiche 3D du produit #{self.produit_id}"

    @property
    def est_validee(self):
        return self.statut == StatutFiche.VALIDEE

    def clean(self):
        super().clean()
        erreurs = {}
        if self.date_recolte and self.date_conditionnement and self.date_conditionnement < self.date_recolte:
            erreurs["date_conditionnement"] = "La date de conditionnement ne peut pas précéder la date de récolte."
        if self.date_conditionnement and self.date_peremption and self.date_peremption <= self.date_conditionnement:
            erreurs["date_peremption"] = "La date de péremption doit être postérieure à la date de conditionnement."
        elif self.date_recolte and self.date_peremption and self.date_peremption <= self.date_recolte:
            erreurs["date_peremption"] = "La date de péremption doit être postérieure à la date de récolte."
        if self.statut == StatutFiche.VALIDEE:
            if not self.nom_commercial.strip():
                erreurs["nom_commercial"] = "Un nom commercial est requis pour valider la fiche."
            a_des_dates = any([self.date_recolte, self.date_conditionnement, self.date_peremption])
            if a_des_dates and not self.dates_confirmees:
                erreurs["dates_confirmees"] = "Confirmez les dates saisies avant de valider la fiche."
        if erreurs:
            raise ValidationError(erreurs)
