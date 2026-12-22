"""Historique des relevés (US 5.11, famille « saisie »).

Chaque création ou modification d'une zone ajoute son relevé à ReleveZone
s'il a changé. Aucune donnée de la zone n'est modifiée. Sans effet si la
table n'existe pas encore (migration 0004 non appliquée).
"""

from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Environnement, OrigineReleve


@receiver(post_save, sender=Environnement, dispatch_uid="environnement_historiser_releve")
def historiser_releve(sender, instance, created, raw=False, **kwargs):
    if raw:  # chargement de fixtures : rien à historiser
        return
    from .ia.anomalies.controle_saisies import historiser

    historiser(instance, OrigineReleve.CREATION if created else OrigineReleve.MODIFICATION)
