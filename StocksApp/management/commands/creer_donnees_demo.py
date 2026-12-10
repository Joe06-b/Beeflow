"""
Crée des données de démonstration dans la base LOCALE (aucun code des autres modules n'est modifié) :
  - 2 comptes de test : admin_stock et resp_stock (mot de passe : Stock2026x)
  - 5 stocks dans des états différents
  - quelques produits affectés à ces stocks (seulement si la base n'a encore aucun produit)

    python manage.py creer_donnees_demo
"""
from datetime import date
from decimal import Decimal as D

from django.core.management.base import BaseCommand

from StocksApp.models import Stock

STOCKS = [
    # nom, type, emplacement, capacité (m³), seuil min, seuil max
    ("Chambre miel A", "MIEL", "Miellerie - chambre 1", "2", "0.2", "1.8"),
    ("Cuve miel B", "MIEL", "Miellerie - cuverie", "1.5", "0.15", "1.35"),
    ("Etagère cire", "CIRE", "Atelier - étagère 2", "0.5", "0.05", "0.45"),
    ("Réserve pollen", "POLLEN", "Chambre froide", "0.3", "0.03", "0.27"),
    ("Frigo gelée royale", "GELEE_ROYALE", "Laboratoire", "0.05", "0.005", "0.045"),
]

PRODUITS = [
    # stock, catégorie, origine florale, quantité, unité, volume (m³), prix
    ("Chambre miel A", "miel", "Lavande", "900", "kg", "0.65", "35"),
    ("Chambre miel A", "miel", "Thym", "400", "kg", "0.29", "40"),
    ("Cuve miel B", "miel", "Toutes fleurs", "1600", "kg", "1.2", "28"),
    ("Etagère cire", "cire", "", "20", "kg", "0.03", "15"),
    ("Réserve pollen", "pollen", "Romarin", "90", "kg", "0.16", "60"),
    ("Frigo gelée royale", "gelee_royale", "", "500", "g", "0.0006", "900"),
]


class Command(BaseCommand):
    help = "Crée des comptes, des stocks et des produits de démonstration (base locale)."

    def handle(self, *args, **options):
        self._comptes()
        self._stocks()
        self._produits()
        self.stdout.write("")
        for s in Stock.objects.all():
            self.stdout.write(
                f"  {s.nom_stock} -> {s.quantite_actuelle} m³ / {s.capacite_max} | "
                f"{s.taux_remplissage} % | {s.get_statut_display()}"
            )
        self.stdout.write(self.style.SUCCESS("Données de démonstration prêtes."))

    def _comptes(self):
        try:
            from UtilisateursApp.models import Admin, Responsable
        except ImportError:
            self.stdout.write(self.style.WARNING("Module Utilisateurs introuvable : comptes non créés."))
            return
        communs = dict(sexe="femme", date_naissance=date(2000, 1, 1), premiere_connexion=False)
        if not Admin.objects.filter(username="admin_stock").exists():
            a = Admin(username="admin_stock", email="admin.stock@test.tn", telephone="+21650000001",
                      is_staff=True, is_superuser=True, **communs)
            a.set_password("Stock2026x")
            a.save()
            self.stdout.write("Compte admin_stock créé.")
        if not Responsable.objects.filter(username="resp_stock").exists():
            r = Responsable(username="resp_stock", email="resp.stock@test.tn", telephone="+21650000002", **communs)
            r.set_password("Stock2026x")
            r.save()
            self.stdout.write("Compte resp_stock créé.")

    def _stocks(self):
        for nom, type_stock, emplacement, cap, smin, smax in STOCKS:
            _, cree = Stock.objects.get_or_create(
                nom_stock=nom,
                defaults=dict(type_stock=type_stock, emplacement=emplacement, capacite_max=D(cap),
                              seuil_alerte_min=D(smin), seuil_alerte_max=D(smax)),
            )
            if cree:
                self.stdout.write(f"Stock « {nom} » créé.")

    def _produits(self):
        try:
            from ProduitApp.models import Produit
        except ImportError:
            self.stdout.write(self.style.WARNING("Module Produits introuvable : produits non créés."))
            return
        if Produit.objects.exists():
            self.stdout.write("Des produits existent déjà : aucun produit de démo ajouté.")
            return
        for nom, cat, origine, q, unite, volume, prix in PRODUITS:
            Produit(stock=Stock.objects.get(nom_stock=nom), categorie_produit=cat, origine_florale=origine,
                    quantite=D(q), unite=unite, volume_stockage=D(volume), prix=D(prix)).save()
        self.stdout.write(f"{len(PRODUITS)} produits de démonstration créés.")
        