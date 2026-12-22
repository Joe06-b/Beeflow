"""Contrôle des relevés saisis (US 5.11, famille « saisie »), sans ML.

    python manage.py controler_saisies_environnement

Initialise l'historique des relevés si nécessaire, puis signale les erreurs
certaines, valeurs suspectes, variations brusques et écarts avec la
réanalyse. Aucune saisie n'est corrigée.
"""

from django.core.management.base import BaseCommand

from ...ia.anomalies import controle_saisies


class Command(BaseCommand):
    help = "Contrôle les relevés saisis des zones (règles explicites et écart avec la réanalyse)."

    def add_arguments(self, parser):
        parser.add_argument("--auteur", default="commande controler_saisies_environnement")

    def handle(self, *args, **options):
        execution = controle_saisies.controler_saisies(auteur=options["auteur"])
        self.stdout.write(f"{execution.get_etat_display()} — {execution.resume}")
