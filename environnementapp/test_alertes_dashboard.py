"""Tests de la carte « Alertes Environnement » du tableau de bord (US 5.10, phase C2)."""

from datetime import timedelta

from django.template import Context, Template
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Environnement, NiveauFloraison, NiveauRisque, TypeVegetation
from .regles_apicoles import zones_a_surveiller
from .templatetags.environnement_alertes import synthese_alertes


def creer_zone(nom, risque=None, jours=0):
    zone = Environnement.objects.create(
        nomZone=nom, latitude=36.8, longitude=10.18,
        typeVegetation=TypeVegetation.VERGER, surface=4.0, temperature=22.0,
        humidite=55.0, precipitation=0.0, vitesseVent=10.0,
        niveauFloraison=NiveauFloraison.ABONDANTE, dateMesure=timezone.now(),
    )
    champs = {"dateMesure": timezone.now() - timedelta(days=jours)}
    if risque:
        champs["niveauRisque"] = risque
    Environnement.objects.filter(pk=zone.pk).update(**champs)
    return Environnement.objects.get(pk=zone.pk)


def rendre_carte():
    return Template("{% load environnement_alertes %}{% carte_alertes_environnement %}").render(Context({}))


class SyntheseAlertesTest(TestCase):
    def setUp(self):
        self.critique = creer_zone("Zone Critique", NiveauRisque.CRITIQUE)
        self.eleve = creer_zone("Zone Élevée", NiveauRisque.ELEVE, jours=45)
        self.ancienne = creer_zone("Zone Ancienne", NiveauRisque.FAIBLE, jours=40)
        self.limite = creer_zone("Zone Limite", NiveauRisque.MOYEN, jours=30)
        self.calme = creer_zone("Zone Calme", NiveauRisque.FAIBLE)

    def test_compteurs_identiques_a_zones_a_surveiller(self):
        s = synthese_alertes()
        reference = zones_a_surveiller(list(Environnement.objects.all()))
        self.assertEqual(s["nb_zones"], 5)
        self.assertEqual(s["nb_surveillees"], len(reference))
        self.assertEqual(s["nb_surveillees"], 3)
        nombres = {c["cle"]: c["nombre"] for c in s["categories"]}
        self.assertEqual(nombres, {"critique": 1, "eleve": 1, "releve": 2})

    def test_aucune_nouvelle_categorie(self):
        self.assertEqual([c["cle"] for c in synthese_alertes()["categories"]], ["critique", "eleve", "releve"])

    def test_priorite_critique_en_premier(self):
        noms = [p["zone"].nomZone for p in synthese_alertes()["prioritaires"]]
        self.assertEqual(noms, ["Zone Critique", "Zone Élevée", "Zone Ancienne"])

    def test_liens_filtres_retrouvent_les_zones(self):
        s = synthese_alertes()
        for c in s["categories"]:
            r = self.client.get(c["url"])
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.context["nb_resultats"], c["nombre"], c["cle"])
        r = self.client.get(next(c["url"] for c in s["categories"] if c["cle"] == "releve"))
        noms = {z.nomZone for z in r.context["page"]}
        self.assertEqual(noms, {"Zone Élevée", "Zone Ancienne"})
        self.assertNotIn("Zone Limite", noms)

    def test_rendu_carte(self):
        html = rendre_carte()
        self.assertIn("data-env-carte-alertes", html)
        self.assertIn("Alertes Environnement", html)
        self.assertIn("Attention prioritaire", html)
        self.assertIn(reverse("environnement:alertes") + "#zones-a-surveiller", html)
        self.assertIn(f"?niveau_risque={NiveauRisque.CRITIQUE}", html)
        self.assertIn(reverse("environnement_bo:detail", args=[self.critique.pk]), html)
        self.assertNotIn("Zone Calme", html)

    def test_lecture_seule(self):
        avant = list(Environnement.objects.order_by("pk").values())
        rendre_carte()
        self.assertEqual(list(Environnement.objects.order_by("pk").values()), avant)


class EtatsVidesAlertesTest(TestCase):
    def test_aucune_zone(self):
        html = rendre_carte()
        self.assertIn('data-alertes-etat="aucune-zone"', html)
        self.assertNotIn("env-alertes-compteurs", html)

    def test_aucune_alerte(self):
        creer_zone("Zone Calme", NiveauRisque.FAIBLE)
        html = rendre_carte()
        self.assertIn('data-alertes-etat="aucune-alerte"', html)
        self.assertIn("Aucune zone à surveiller", html)

    def test_compteur_nul_sans_lien(self):
        creer_zone("Zone Critique", NiveauRisque.CRITIQUE)
        html = rendre_carte()
        self.assertNotIn(f"?niveau_risque={NiveauRisque.ELEVE}", html)
        self.assertIn("Aucune zone", html)

    def test_plus_de_trois_zones(self):
        for i in range(5):
            creer_zone(f"Zone {i}", NiveauRisque.ELEVE)
        s = synthese_alertes()
        self.assertEqual(len(s["prioritaires"]), 3)
        self.assertEqual(s["autres"], 2)
        self.assertIn("et 2 autres zones à surveiller", rendre_carte())


class TableauDeBordTest(TestCase):
    def test_carte_integree_au_tableau_de_bord(self):
        creer_zone("Zone Critique", NiveauRisque.CRITIQUE)
        r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "data-env-carte-alertes", count=1)
        self.assertContains(r, "Zone Critique")
        # Le reste du tableau de bord est inchangé.
        self.assertContains(r, "Bienvenue sur BeeFlow")
        self.assertContains(r, "Alertes récentes")
