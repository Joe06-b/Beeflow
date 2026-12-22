"""
Carte « Alertes Environnement » du tableau de bord Back Office (US 5.10, phase C2).

Synthèse en lecture seule des alertes déjà calculées par le module
(5.13 C, regles_apicoles.zones_a_surveiller) : aucune nouvelle règle,
aucun seuil, aucun appel météo. Les alertes météo 72 h restent calculées
en direct, zone par zone, sur la page Alertes existante.
"""

from datetime import timedelta

from django import template
from django.urls import reverse
from django.utils import timezone

from ..models import RELEVE_ANCIEN_JOURS, Environnement, NiveauRisque
from ..regles_apicoles import zones_a_surveiller

register = template.Library()

MAX_PRIORITAIRES = 3
ORDRE_PRIORITE = {NiveauRisque.CRITIQUE: 0, NiveauRisque.ELEVE: 1}


def synthese_alertes(zones=None):
    """Compteurs et zones prioritaires, dérivés uniquement de zones_a_surveiller."""
    if zones is None:
        zones = list(Environnement.objects.order_by("nomZone", "idZone"))
    surveillees = zones_a_surveiller(zones)
    liste = reverse("environnement_bo:liste")
    # Relevé ancien : âge > RELEVE_ANCIEN_JOURS  <=>  date de mesure <= aujourd'hui - (seuil + 1).
    limite = timezone.localdate() - timedelta(days=RELEVE_ANCIEN_JOURS + 1)

    critiques = [z for z, _ in surveillees if z.niveauRisque == NiveauRisque.CRITIQUE]
    eleves = [z for z, _ in surveillees if z.niveauRisque == NiveauRisque.ELEVE]
    anciens = [z for z, _ in surveillees if z.releve_ancien]

    categories = [
        {
            "cle": "critique",
            "libelle": "Risque critique",
            "nombre": len(critiques),
            "url": f"{liste}?niveau_risque={NiveauRisque.CRITIQUE}",
            "prioritaire": True,
        },
        {
            "cle": "eleve",
            "libelle": "Risque élevé",
            "nombre": len(eleves),
            "url": f"{liste}?niveau_risque={NiveauRisque.ELEVE}",
            "prioritaire": False,
        },
        {
            "cle": "releve",
            "libelle": f"Relevé de plus de {RELEVE_ANCIEN_JOURS} jours",
            "nombre": len(anciens),
            "url": f"{liste}?date_fin={limite.isoformat()}&tri=date_asc",
            "prioritaire": False,
        },
    ]

    def priorite(element):
        zone, _ = element
        age = zone.anciennete_releve_jours or 0
        return (ORDRE_PRIORITE.get(zone.niveauRisque, 2), -age, zone.nomZone.lower(), zone.pk)

    prioritaires = [
        {
            "zone": zone,
            "raisons": raisons,
            "critique": zone.niveauRisque == NiveauRisque.CRITIQUE,
            "url": reverse("environnement_bo:detail", args=[zone.pk]),
        }
        for zone, raisons in sorted(surveillees, key=priorite)[:MAX_PRIORITAIRES]
    ]
    return {
        "nb_zones": len(zones),
        "nb_surveillees": len(surveillees),
        "categories": categories,
        "prioritaires": prioritaires,
        "autres": max(len(surveillees) - MAX_PRIORITAIRES, 0),
        "seuil_jours": RELEVE_ANCIEN_JOURS,
        "url_alertes": reverse("environnement:alertes") + "#zones-a-surveiller",
        "url_liste": liste,
    }


@register.inclusion_tag("backoffice/environnementapp/_carte_alertes.html")
def carte_alertes_environnement():
    return synthese_alertes()
