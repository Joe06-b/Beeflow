"""
Affiche la prévision de remplissage de chaque stock dans le terminal.
Usage : python manage.py prevoir_stocks
"""
from django.core.management.base import BaseCommand

from StocksApp.ia.prevision import prevoir_stock
from StocksApp.models import UNITE, Stock


class Command(BaseCommand):
    help = "Teste le modèle de prévision du remplissage sur tous les stocks."

    def handle(self, *args, **options):
        for stock in Stock.objects.order_by("nom_stock"):
            p = prevoir_stock(stock)
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n{stock.nom_stock}"))
            if not p["disponible"]:
                self.stdout.write(f"  {p['raison']}")
                continue
            self.stdout.write(
                f"  Tendance : {p['tendance']} ({p['pente_semaine']:+.4f} {UNITE}/semaine) | "
                f"R² = {p['r2']:.2f} | confiance {p['confiance']} | {p['nb_points']} mesures"
            )
            for e in p["echeances"]:
                if e["deja_atteint"]:
                    texte = "déjà atteint"
                elif e["jours"] is None:
                    texte = "pas dans les 6 prochains mois"
                else:
                    texte = f"dans {e['jours']} jours ({e['date']:%d/%m/%Y})"
                self.stdout.write(f"  - {e['libelle']} : {texte}")
            if p["alerte"]:
                self.stdout.write(self.style.WARNING(f"  ALERTE ANTICIPÉE : {p['alerte']}"))