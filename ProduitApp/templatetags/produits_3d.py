"""Balises de gabarit des fonctionnalités avancées (fiche 3D, galerie)."""
from django import template

register = template.Library()


@register.simple_tag
def nb_fiches_3d_validees():
    from ..models_3d import FicheProduit3D, StatutFiche
    return FicheProduit3D.objects.filter(statut=StatutFiche.VALIDEE).count()


@register.simple_tag
def fiche_3d_de(produit):
    """Fiche 3D du produit, ou None (évite l'exception de la relation inverse)."""
    from ..models_3d import FicheProduit3D
    return FicheProduit3D.objects.filter(produit=produit).first()


@register.filter
def nombre_court(valeur):
    """Nombre décimal sans zéros inutiles, virgule française : 0.002000 → « 0,002 », 70.000000 → « 70 »."""
    from decimal import Decimal, InvalidOperation
    try:
        d = Decimal(str(valeur))
    except (InvalidOperation, TypeError, ValueError):
        return valeur
    texte = format(d.normalize(), "f") if d != 0 else "0"
    if "." in texte:
        texte = texte.rstrip("0").rstrip(".")
    return texte.replace(".", ",")
