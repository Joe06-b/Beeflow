"""Formulaires du Studio de conception 3D (validation serveur des données envoyées en JSON)."""
from django import forms

from .models import Produit
from .models_3d import FicheProduit3D


class FicheTextesForm(forms.ModelForm):
    class Meta:
        model = FicheProduit3D
        fields = [
            "nom_commercial", "description_marketing", "description_sensorielle",
            "numero_lot", "date_recolte", "date_conditionnement", "date_peremption", "dates_confirmees",
            "duree_conservation", "conditions_conservation", "conseils_utilisation", "informations_complementaires",
        ]


class ProduitInfosForm(forms.ModelForm):
    """Informations du produit modifiables depuis le Studio : elles restent stockées dans Produit
    (une seule source de vérité) et passent par les mêmes règles que le CRUD (Produit.clean)."""

    class Meta:
        model = Produit
        fields = ["categorie_produit", "origine_florale", "quantite", "unite", "prix", "etat"]


class LogoForm(forms.Form):
    logo = forms.ImageField()

    def clean_logo(self):
        logo = self.cleaned_data["logo"]
        if logo.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Logo trop lourd (2 Mo maximum).")
        if getattr(logo, "image", None) is not None and logo.image.format not in ("PNG", "JPEG", "WEBP"):
            raise forms.ValidationError("Formats acceptés : PNG, JPG, WEBP.")
        return logo
