"""Évalue toutes les zones (US 5.10) : `python manage.py evaluer_zones`.

Aucun téléchargement ni appel réseau, sauf --groq (reformulation facultative).
"""

from django.core.management.base import BaseCommand

from environnementapp.ia.service_evaluation import evaluer_toutes_les_zones


class Command(BaseCommand):
    help = "Calcule l'évaluation experte des zones et l'ajoute à l'historique."

    def add_arguments(self, parser):
        parser.add_argument("--forcer", action="store_true",
                            help="Ajoute une évaluation même si les données n'ont pas changé.")
        parser.add_argument("--groq", action="store_true",
                            help="Reformule l'explication avec Groq si GROQ_API_KEY et GROQ_MODEL sont définis.")

    def handle(self, *args, **options):
        resume = evaluer_toutes_les_zones(forcer=options["forcer"], avec_groq=options["groq"])
        self.stdout.write(
            f"{resume['total']} zone(s) : {resume['creees']} évaluation(s) créée(s), "
            f"{resume['a_jour']} déjà à jour."
        )
