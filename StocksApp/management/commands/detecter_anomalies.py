"""
Affiche les anomalies détectées dans l'historique de chaque stock.
Usage : python manage.py detecter_anomalies
"""
from django.core.management.base import BaseCommand

from StocksApp.ia.anomalies import detecter_anomalies
from StocksApp.models import UNITE, Stock


class Command(BaseCommand):
    help = "Teste le modèle de détection d'anomalies (Isolation Forest) sur tous les stocks."

    def handle(self, *args, **options):
        for stock in Stock.objects.order_by("nom_stock"):
            r = detecter_anomalies(stock)
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n{stock.nom_stock}"))
            if not r["disponible"]:
                self.stdout.write(f"  {r['raison']}")
                continue
            if not r["anomalies"]:
                self.stdout.write(f"  Aucune anomalie sur {r['nb_mouvements']} mouvements.")
                continue
            for a in r["anomalies"]:
                self.stdout.write(self.style.WARNING(
                    f"  {a['date']:%d/%m/%Y} : {a['libelle']} {a['variation']:+.4f} {UNITE} "
                    f"({a['part_capacite']} % de la capacité, gravité {a['gravite']}) : {a['explication']}"
                ))