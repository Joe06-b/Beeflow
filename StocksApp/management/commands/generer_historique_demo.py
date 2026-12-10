"""
Génère un historique de démonstration réaliste pour les stocks existants.

    python manage.py generer_historique_demo                 # 180 jours pour tous les stocks
    python manage.py generer_historique_demo --jours 365     # sur un an
    python manage.py generer_historique_demo --stock 3       # un seul stock (id)
    python manage.py generer_historique_demo --effacer       # supprime seulement les anciennes données de démo

Principe : on part du volume ACTUEL de chaque stock et on remonte le temps.
  - de mars à août (saison des récoltes), les stocks se remplissent ;
  - le reste de l'année, ils se vident peu à peu (ventes, conditionnement) ;
  - un peu d'aléatoire rend les courbes naturelles.
Le dernier point correspond exactement à l'état actuel du stock.
Seules les lignes « Donnée de démonstration » sont créées ou supprimées : l'historique réel et
les données des autres modules (produits, ruches…) ne sont jamais touchés.
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from StocksApp.models import HistoriqueStock, Stock

# Variation nette du volume par jour, en % de la capacité, selon le mois (1 = janvier)
TENDANCE_MENSUELLE = {
    1: -0.30, 2: -0.20, 3: 0.20, 4: 0.55, 5: 0.80, 6: 0.70,
    7: 0.45, 8: 0.25, 9: -0.25, 10: -0.35, 11: -0.40, 12: -0.35,
}
# Les stocks de miel bougent plus que ceux de gelée royale ou de propolis
INTENSITE_PAR_TYPE = {"MIEL": 1.0, "CIRE": 0.6, "POLLEN": 0.7, "PROPOLIS": 0.4, "GELEE_ROYALE": 0.3}


class Command(BaseCommand):
    help = "Génère un historique de démonstration (données simulées) pour les stocks."

    def add_arguments(self, parser):
        parser.add_argument("--jours", type=int, default=180, help="Nombre de jours d'historique (défaut : 180).")
        parser.add_argument("--pas", type=int, default=2, help="Un point tous les N jours (défaut : 2).")
        parser.add_argument("--stock", type=int, help="Id d'un seul stock à traiter.")
        parser.add_argument("--graine", type=int, default=42, help="Graine aléatoire (mêmes courbes à chaque fois).")
        parser.add_argument("--effacer", action="store_true", help="Supprimer seulement les données de démonstration.")

    def handle(self, *args, **options):
        stocks = Stock.objects.all()
        if options["stock"]:
            stocks = stocks.filter(pk=options["stock"])
            if not stocks.exists():
                raise CommandError(f"Aucun stock avec l'id {options['stock']}.")
        if not stocks.exists():
            raise CommandError("Aucun stock : créez d'abord au moins un stock.")

        demo = HistoriqueStock.objects.filter(stock__in=stocks, evenement=HistoriqueStock.Evenement.DEMO)
        nb_supprimes, _ = demo.delete()
        if options["effacer"]:
            self.stdout.write(self.style.SUCCESS(f"{nb_supprimes} ligne(s) de démonstration supprimée(s)."))
            return

        if options["jours"] < 7 or options["pas"] < 1:
            raise CommandError("Il faut au moins 7 jours et un pas d'au moins 1 jour.")

        alea = random.Random(options["graine"])
        maintenant = timezone.now()
        total = 0
        for stock in stocks:
            lignes = self._simuler(stock, options["jours"], options["pas"], maintenant, alea)
            HistoriqueStock.objects.bulk_create(lignes)
            total += len(lignes)
            self.stdout.write(f"  {stock.nom_stock} : {len(lignes)} points")

        self.stdout.write(self.style.SUCCESS(
            f"{total} point(s) de démonstration créés pour {stocks.count()} stock(s) "
            f"(sur {options['jours']} jours)."
        ))

    def _simuler(self, stock, jours, pas, maintenant, alea):
        capacite = Decimal(stock.capacite_max)
        intensite = INTENSITE_PAR_TYPE.get(stock.type_stock, 0.6)
        volume = Decimal(stock.quantite_actuelle)
        points = []

        # On remonte le temps depuis aujourd'hui : volume(t - pas) = volume(t) - variation sur la période
        for k in range(0, jours + 1, pas):
            date = maintenant - timedelta(days=k)
            if k > 0:
                tendance = TENDANCE_MENSUELLE[date.month] * intensite
                bruit = alea.gauss(0, 0.35) * intensite
                variation = capacite * Decimal(str((tendance + bruit) * pas / 100))
                volume = min(max(volume - variation, Decimal("0")), capacite)
            points.append((date, volume.quantize(Decimal("0.00001"))))

        lignes = []
        for date, v in reversed(points):     # du plus ancien au plus récent
            taux = min(v / capacite * 100, Decimal("100")).quantize(Decimal("0.01")) if capacite else Decimal("0")
            lignes.append(HistoriqueStock(
                stock=stock, date=date, volume=v, capacite=capacite, taux_remplissage=taux,
                statut=stock.statut_pour_volume(v), evenement=HistoriqueStock.Evenement.DEMO,
            ))
        return lignes