"""
Ajoute quelques mouvements anormaux dans l'historique de DÉMONSTRATION,
pour montrer la détection d'anomalies (seules les lignes DEMO sont modifiées).

Usage :
  python manage.py injecter_anomalies_demo              # 2 anomalies par stock
  python manage.py injecter_anomalies_demo --nombre 1
Pour revenir à un historique sans anomalies :
  python manage.py generer_historique_demo --effacer
"""
import random
from decimal import Decimal

from django.core.management.base import BaseCommand

from StocksApp.models import UNITE, HistoriqueStock, Stock, formater


class Command(BaseCommand):
    help = "Injecte des anomalies (baisses brutales ponctuelles) dans l'historique de démonstration."

    def add_arguments(self, parser):
        parser.add_argument("--nombre", type=int, default=2, help="Anomalies par stock (défaut : 2).")
        parser.add_argument("--graine", type=int, default=7, help="Graine aléatoire (résultat reproductible).")

    def handle(self, *args, **options):
        hasard = random.Random(options["graine"])
        total = 0
        for stock in Stock.objects.order_by("nom_stock"):
            lignes = list(stock.historique.filter(evenement=HistoriqueStock.Evenement.DEMO).order_by("date"))
            candidates = lignes[5:-5]            # ni au tout début, ni sur les derniers jours
            if len(candidates) < options["nombre"]:
                self.stdout.write(self.style.WARNING(f"{stock.nom_stock} : pas assez d'historique de démo."))
                continue
            for ligne in hasard.sample(candidates, options["nombre"]):
                perte = stock.capacite_max * Decimal(str(round(hasard.uniform(0.15, 0.30), 3)))
                ligne.volume = max(ligne.volume - perte, Decimal("0"))
                ligne.taux_remplissage = (ligne.volume / ligne.capacite * 100).quantize(Decimal("0.01")) if ligne.capacite else 0
                ligne.statut = stock.statut_pour_volume(ligne.volume)
                ligne.save(update_fields=["volume", "taux_remplissage", "statut"])
                total += 1
                self.stdout.write(f"  {stock.nom_stock} : baisse de {formater(perte)} {UNITE} le {ligne.date:%d/%m/%Y}")
        self.stdout.write(self.style.SUCCESS(f"{total} anomalie(s) injectée(s)."))