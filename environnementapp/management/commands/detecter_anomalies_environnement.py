"""Détection des anomalies météorologiques (modèles ADOPTÉS uniquement).

    python manage.py detecter_anomalies_environnement
    python manage.py detecter_anomalies_environnement --cellule era5_land_36.80_10.20 --sans-import

Chaque lancement crée une nouvelle exécution ; les anciennes sont conservées.
"""

from django.core.management.base import BaseCommand

from ...ia.anomalies import detection


class Command(BaseCommand):
    help = "Détecte les anomalies météorologiques récentes avec les modèles adoptés."

    def add_arguments(self, parser):
        parser.add_argument("--cellule", action="append", default=[])
        parser.add_argument("--sans-import", action="store_true",
                            help="Ne pas importer de données récentes (dernière série connue).")
        parser.add_argument("--groq", action="store_true",
                            help="Reformulation Groq facultative (vérifiée).")
        parser.add_argument("--auteur", default="commande detecter_anomalies_environnement")

    def handle(self, *args, **options):
        cellules = options["cellule"] or detection.cellules_connues()
        for cle in cellules:
            execution = detection.detecter_cellule(
                cle, auteur=options["auteur"], importer=not options["sans_import"],
                groq=options["groq"], journal=self.stdout.write)
            self.stdout.write(f"{cle} : {execution.get_etat_display()}"
                              + (f" — {execution.message}" if execution.message else "")
                              + (f" — {execution.resume}" if execution.resume else ""))
