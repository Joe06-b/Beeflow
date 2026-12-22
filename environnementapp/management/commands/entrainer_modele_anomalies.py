"""Entraîne un modèle Isolation Forest CANDIDAT par cellule climatique.

    python manage.py entrainer_modele_anomalies
    python manage.py entrainer_modele_anomalies --cellule era5_land_36.80_10.20

Aucun modèle n'est adopté ici : l'adoption est une décision explicite de
l'administrateur (back-office). Données insuffisantes => entraînement refusé.
"""

from django.core.management.base import BaseCommand, CommandError

from ...ia.anomalies import modele_if
from ...models import NatureSerie, SerieClimatique


class Command(BaseCommand):
    help = "Entraîne et évalue un modèle Isolation Forest candidat par cellule."

    def add_arguments(self, parser):
        parser.add_argument("--cellule", action="append", default=[])
        parser.add_argument("--auteur", default="commande entrainer_modele_anomalies")

    def handle(self, *args, **options):
        series = SerieClimatique.objects.filter(nature=NatureSerie.HISTORIQUE).defer("donnees")
        if options["cellule"]:
            series = series.filter(cle_cellule__in=options["cellule"])
        par_cellule = {}
        for serie in series.order_by("cle_cellule", "-periode_fin", "-importee_le"):
            par_cellule.setdefault(serie.cle_cellule, serie)
        if not par_cellule:
            raise CommandError("Aucune série historique : lancer d'abord importer_series_climat.")
        for cle, serie in par_cellule.items():
            self.stdout.write(f"Cellule {cle} ({serie.periode_debut} → {serie.periode_fin})")
            serie = SerieClimatique.objects.get(pk=serie.pk)
            try:
                modele = modele_if.entrainer(serie, auteur=options["auteur"], journal=self.stdout.write)
            except modele_if.DonneesInsuffisantes as exc:
                self.stderr.write(f"  REFUSÉ : {exc}")
                continue
            evaluation = modele.metriques.get("evaluation", {})
            self.stdout.write(
                f"  candidat v{modele.version} enregistré "
                f"(recommandation indicative : {evaluation.get('recommandation', '—')}) ; "
                "adoption à décider dans le back-office."
            )
