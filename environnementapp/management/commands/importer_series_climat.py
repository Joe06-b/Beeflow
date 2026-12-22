"""Prépare les données climatiques de l'US 5.11 (API archive Open-Meteo).

    python manage.py importer_series_climat                  # toutes les zones
    python manage.py importer_series_climat --zone 3 --zone 5
    python manage.py importer_series_climat --nature recente

Une série déjà importée (même cellule, même nature, même période) est
réutilisée : aucune donnée n'est téléchargée deux fois. Les zones d'une même
cellule partagent la même série.
"""

from django.core.management.base import BaseCommand, CommandError

from ...ia.anomalies import ingestion_era5 as ingestion
from ...models import Environnement, NatureSerie


class Command(BaseCommand):
    help = "Importe les séries ERA5-Land / ERA5 (historique et récente) des cellules des zones."

    def add_arguments(self, parser):
        parser.add_argument("--zone", action="append", type=int, default=[],
                            help="Identifiant de zone (répétable). Par défaut : toutes.")
        parser.add_argument("--nature", choices=["historique", "recente", "toutes"],
                            default="toutes")
        parser.add_argument("--auteur", default="commande importer_series_climat")

    def handle(self, *args, **options):
        zones = Environnement.objects.order_by("pk")
        if options["zone"]:
            zones = zones.filter(pk__in=options["zone"])
        if not zones.exists():
            raise CommandError("Aucune zone à traiter.")
        natures = {
            "historique": [NatureSerie.HISTORIQUE],
            "recente": [NatureSerie.RECENTE],
            "toutes": [NatureSerie.HISTORIQUE, NatureSerie.RECENTE],
        }[options["nature"]]
        periodes = {
            NatureSerie.HISTORIQUE: ingestion.periode_historique(),
            NatureSerie.RECENTE: ingestion.periode_recente(),
        }
        deja_traitees = {}
        erreurs = 0
        for zone in zones:
            for nature in natures:
                debut, fin = periodes[nature]
                # Zone dans une cellule déjà importée pendant cette exécution.
                connue = next((s for s in ingestion.series_de_zone(zone, nature)
                               if s.periode_debut == debut and s.periode_fin == fin), None)
                if connue:
                    self.stdout.write(f"Zone {zone.pk} · {nature} : cellule {connue.cle_cellule} déjà importée.")
                    continue
                self.stdout.write(f"Zone {zone.pk} ({zone.latitude}, {zone.longitude}) · {nature} · {debut} → {fin}")
                try:
                    serie, cree = ingestion.importer_serie(
                        zone.latitude, zone.longitude, nature, debut, fin,
                        auteur=options["auteur"], journal=self.stdout.write,
                    )
                except ingestion.ErreurImport as exc:
                    erreurs += 1
                    self.stderr.write(f"  ÉCHEC : {exc}")
                    continue
                q = serie.qualite
                deja_traitees[serie.cle_cellule] = serie
                self.stdout.write(
                    f"  {'importée' if cree else 'réutilisée'} : {serie.cle_cellule}, "
                    f"{serie.nb_jours} jours, complétude minimale {q['completude_min']:.1%}, "
                    f"dernier jour complet {q['derniere_date_complete']}"
                )
                for variable, details in q["variables"].items():
                    if details["jours_manquants"]:
                        self.stdout.write(
                            f"    {variable} : {details['jours_manquants']} jour(s) manquant(s), "
                            f"{details['nb_trous']} trou(s), plus long {details['plus_long_trou_jours']} j"
                        )
        if erreurs:
            raise CommandError(f"{erreurs} import(s) en échec (voir ci-dessus).")
