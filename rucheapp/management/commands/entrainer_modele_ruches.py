from django.core.management.base import BaseCommand, CommandError

from rucheapp.ml.dataset import DATASET_PATH, generer_dataset_synthetique
from rucheapp.ml.training import METRICS_PATH, MODEL_PATH, entrainer_et_exporter


class Command(BaseCommand):
    help = "Genere le CSV synthetique, entraine la Random Forest et exporte le pipeline .pkl."

    def add_arguments(self, parser):
        parser.add_argument("--taille", type=int, default=1_800)
        parser.add_argument("--graine", type=int, default=42)

    def handle(self, *args, **options):
        try:
            generer_dataset_synthetique(
                chemin=DATASET_PATH,
                taille=options["taille"],
                graine=options["graine"],
            )
            metriques = entrainer_et_exporter(
                chemin_csv=DATASET_PATH,
                chemin_modele=MODEL_PATH,
                chemin_metriques=METRICS_PATH,
                graine=options["graine"],
            )
        except (OSError, ValueError) as erreur:
            raise CommandError(str(erreur)) from erreur

        self.stdout.write(self.style.SUCCESS(f"CSV genere : {DATASET_PATH}"))
        self.stdout.write(self.style.SUCCESS(f"Modele exporte : {MODEL_PATH}"))
        self.stdout.write(self.style.SUCCESS(f"Metriques : {METRICS_PATH}"))
        self.stdout.write(
            self.style.SUCCESS(
                "Balanced accuracy : "
                f"{metriques['balanced_accuracy']:.2%} sur {metriques['nombre_lignes']} lignes"
            )
        )

