from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils.html import escape
from django.utils import timezone

from .forms import (
    EnvironnementForm,
    RechercheEnvironnementForm,
    StatistiquesEnvironnementForm,
)
from .models import Environnement, NiveauFloraison, NiveauRisque, TypeVegetation
from .services import calculer_statistiques_environnement, filtrer_environnements


def donnees_valides_zone(**overrides):
    donnees = {
        "nomZone": "Zone de test",
        "typeVegetation": TypeVegetation.PRAIRIE,
        "surface": 2.5,
        "latitude": 36.82,
        "longitude": 10.21,
        "temperature": 24.0,
        "humidite": 50.0,
        "precipitation": 0.0,
        "vitesseVent": 15.0,
        "niveauFloraison": NiveauFloraison.MOYENNE,
        "niveauRisque": NiveauRisque.FAIBLE,
        "dateMesure": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
    }
    donnees.update(overrides)
    return donnees


class EnvironnementModelTest(TestCase):
    """Tests unitaires du modèle Environnement."""

    def test_creation_environnement_valide(self):
        zone = Environnement.objects.create(
            nomZone="Rucher des Oliviers",
            latitude=36.8065,
            longitude=10.1815,
            typeVegetation=TypeVegetation.VERGER,
            surface=4.5,
            temperature=22.4,
            humidite=55.0,
            precipitation=0.0,
            vitesseVent=12.0,
            niveauFloraison=NiveauFloraison.ABONDANTE,
            dateMesure=timezone.now(),
        )
        self.assertIsNotNone(zone.idZone)
        self.assertEqual(zone.nomZone, "Rucher des Oliviers")
        self.assertEqual(zone.niveauRisque, NiveauRisque.FAIBLE)
        self.assertIsNone(zone.scoreQualite)
        self.assertIn("Rucher des Oliviers", str(zone))

    def test_validation_surface_negative_ou_nulle(self):
        zone = Environnement(
            nomZone="Zone Invalide",
            latitude=36.0,
            longitude=10.0,
            typeVegetation=TypeVegetation.PRAIRIE,
            surface=0.0,
            temperature=20.0,
            humidite=50.0,
            precipitation=0.0,
            vitesseVent=10.0,
            niveauFloraison=NiveauFloraison.MOYENNE,
            dateMesure=timezone.now(),
        )
        with self.assertRaises(ValidationError) as ctx:
            zone.full_clean()
        self.assertIn("surface", ctx.exception.message_dict)

    def test_validation_coordonnees_invalides(self):
        zone = Environnement(
            nomZone="Pôle Nord fictif",
            latitude=120.0,  # Invalide (> 90)
            longitude=-200.0,  # Invalide (< -180)
            typeVegetation=TypeVegetation.FORET,
            surface=10.0,
            temperature=-5.0,
            humidite=60.0,
            precipitation=5.0,
            vitesseVent=20.0,
            niveauFloraison=NiveauFloraison.ABSENTE,
            dateMesure=timezone.now(),
        )
        with self.assertRaises(ValidationError) as ctx:
            zone.full_clean()
        self.assertIn("latitude", ctx.exception.message_dict)
        self.assertIn("longitude", ctx.exception.message_dict)

    def test_validation_humidite_invalide(self):
        zone = Environnement(
            nomZone="Humidité impossible",
            latitude=35.0,
            longitude=9.0,
            typeVegetation=TypeVegetation.MAQUIS,
            surface=2.0,
            temperature=30.0,
            humidite=110.0,  # Invalide (> 100%)
            precipitation=0.0,
            vitesseVent=5.0,
            niveauFloraison=NiveauFloraison.FAIBLE,
            dateMesure=timezone.now(),
        )
        with self.assertRaises(ValidationError) as ctx:
            zone.full_clean()
        self.assertIn("humidite", ctx.exception.message_dict)

    def test_validation_date_future(self):
        zone = Environnement(
            nomZone="Mesure Future",
            latitude=35.0,
            longitude=9.0,
            typeVegetation=TypeVegetation.CULTURE,
            surface=2.0,
            temperature=20.0,
            humidite=50.0,
            precipitation=0.0,
            vitesseVent=5.0,
            niveauFloraison=NiveauFloraison.FAIBLE,
            dateMesure=timezone.now() + timedelta(days=2),  # Invalide (futur)
        )
        with self.assertRaises(ValidationError) as ctx:
            zone.full_clean()
        self.assertIn("dateMesure", ctx.exception.message_dict)


class EnvironnementFormTest(TestCase):
    """Tests du formulaire EnvironnementForm."""

    def test_formulaire_champs_exclus(self):
        form = EnvironnementForm()
        # scoreQualite reste exclu (évaluation automatique prévue en 5.10) ;
        # niveauRisque est saisi par l'apiculteur et obligatoire.
        self.assertNotIn("scoreQualite", form.fields)
        self.assertIn("niveauRisque", form.fields)
        self.assertTrue(form.fields["niveauRisque"].required)

    def test_formulaire_valide(self):
        donnees = {
            "nomZone": "Plaine Mellifère",
            "typeVegetation": TypeVegetation.PRAIRIE,
            "surface": 5.2,
            "latitude": 36.75,
            "longitude": 10.22,
            "temperature": 21.5,
            "humidite": 58.0,
            "precipitation": 2.0,
            "vitesseVent": 14.0,
            "niveauFloraison": NiveauFloraison.ABONDANTE,
            "niveauRisque": NiveauRisque.MOYEN,
            "dateMesure": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
        }
        form = EnvironnementForm(data=donnees)
        self.assertTrue(form.is_valid(), form.errors)

    def test_widget_date_mesure_utilise_le_format_datetime_local_html(self):
        mesure = timezone.make_aware(datetime(2026, 1, 2, 3, 4))
        form = EnvironnementForm(instance=Environnement(dateMesure=mesure))
        valeur_attendue = timezone.localtime(mesure).strftime("%Y-%m-%dT%H:%M")

        self.assertIn(f'value="{valeur_attendue}"', str(form["dateMesure"]))


@override_settings(DEBUG=True)
class EnvironnementCRUDTest(TestCase):
    """Tests des opérations CRUD du Backoffice."""

    def setUp(self):
        self.client = Client()
        self.zone1 = Environnement.objects.create(
            nomZone="Vallon des Fleurs",
            latitude=36.81,
            longitude=10.19,
            typeVegetation=TypeVegetation.PRAIRIE,
            surface=3.2,
            temperature=23.0,
            humidite=60.0,
            precipitation=0.0,
            vitesseVent=10.0,
            niveauFloraison=NiveauFloraison.ABONDANTE,
            dateMesure=timezone.now() - timedelta(hours=2),
        )

    def test_bo_liste_affiche_zones(self):
        url = reverse("environnement_bo:liste")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "backoffice/environnementapp/liste.html")
        self.assertContains(response, "Vallon des Fleurs")
        self.assertContains(response, "Prairie")

    def test_bo_detail_affiche_informations(self):
        url = reverse("environnement_bo:detail", kwargs={"pk": self.zone1.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "backoffice/environnementapp/detail.html")
        self.assertContains(response, "Vallon des Fleurs")
        self.assertContains(response, "Conditions météorologiques")
        self.assertContains(response, "23")

    def test_bo_ajouter_zone_succes(self):
        url = reverse("environnement_bo:ajouter")
        # GET
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "backoffice/environnementapp/form.html")
        self.assertTemplateUsed(response, "frontoffice/environnementapp/_form_sections.html")
        self.assertTemplateUsed(response, "frontoffice/environnementapp/_regles.html")
        self.assertContains(response, 'id="zone-form"')
        self.assertContains(response, 'name="dateMesure"')

        # POST
        nouvelle_zone = {
            "nomZone": "Colline aux Thyms",
            "typeVegetation": TypeVegetation.MAQUIS,
            "surface": 1.8,
            "latitude": 36.85,
            "longitude": 10.25,
            "temperature": 26.5,
            "humidite": 45.0,
            "precipitation": 0.0,
            "vitesseVent": 18.0,
            "niveauFloraison": NiveauFloraison.MOYENNE,
            "niveauRisque": NiveauRisque.ELEVE,
            "dateMesure": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
        }
        post_response = self.client.post(url, data=nouvelle_zone, follow=True)
        self.assertEqual(post_response.status_code, 200)
        created = Environnement.objects.get(nomZone="Colline aux Thyms")
        self.assertEqual(created.niveauRisque, NiveauRisque.ELEVE)
        self.assertContains(post_response, "Colline aux Thyms")
        self.assertContains(post_response, f"Zone #{created.idZone} ajoutée.")

    def test_bo_modifier_zone_succes(self):
        url = reverse("environnement_bo:modifier", kwargs={"pk": self.zone1.pk})
        # GET
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Vallon des Fleurs")

        # POST
        maj_zone = {
            "nomZone": "Vallon des Fleurs Modifié",
            "typeVegetation": TypeVegetation.FORET,
            "surface": 4.0,
            "latitude": 36.81,
            "longitude": 10.19,
            "temperature": 19.5,
            "humidite": 70.0,
            "precipitation": 5.0,
            "vitesseVent": 8.0,
            "niveauFloraison": NiveauFloraison.MOYENNE,
            "niveauRisque": NiveauRisque.MOYEN,
            "dateMesure": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
        }
        post_response = self.client.post(url, data=maj_zone, follow=True)
        self.assertEqual(post_response.status_code, 200)
        self.zone1.refresh_from_db()
        self.assertEqual(self.zone1.nomZone, "Vallon des Fleurs Modifié")
        self.assertEqual(self.zone1.typeVegetation, TypeVegetation.FORET)
        self.assertEqual(self.zone1.niveauRisque, NiveauRisque.MOYEN)
        self.assertContains(post_response, f"Zone #{self.zone1.idZone} modifiée.")

    def test_bo_supprimer_zone_succes(self):
        url = reverse("environnement_bo:supprimer", kwargs={"pk": self.zone1.pk})
        # GET : page de confirmation
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "backoffice/environnementapp/confirm_delete.html")
        self.assertContains(response, "Supprimer cette zone ?")

        # POST : suppression
        post_response = self.client.post(url, follow=True)
        self.assertEqual(post_response.status_code, 200)
        self.assertFalse(Environnement.objects.filter(pk=self.zone1.pk).exists())
        self.assertContains(post_response, "Aucune zone environnementale enregistrée")
        self.assertContains(post_response, f"Zone #{self.zone1.idZone} supprimée.")

    def test_bo_formulaire_signale_les_erreurs_de_validation(self):
        ajouter = self.client.post(
            reverse("environnement_bo:ajouter"),
            donnees_valides_zone(surface=0),
        )

        modifier = self.client.post(
            reverse("environnement_bo:modifier", kwargs={"pk": self.zone1.pk}),
            donnees_valides_zone(surface=0),
        )

        for response in (ajouter, modifier):
            with self.subTest(path=response.request["PATH_INFO"]):
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "La surface doit être strictement positive")
                self.assertContains(response, "Le formulaire contient des erreurs.")
                self.assertTrue(response.context["form"].is_bound)

    def test_bo_enregistrer_et_ajouter_revient_au_formulaire(self):
        response = self.client.post(
            reverse("environnement_bo:ajouter"),
            donnees_valides_zone(nomZone="Zone suivante", enregistrer_et_ajouter="1"),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.redirect_chain,
            [(reverse("environnement_bo:ajouter"), 302)],
        )
        created = Environnement.objects.get(nomZone="Zone suivante")
        self.assertContains(response, f"Zone #{created.idZone} ajoutée.")

    def test_bo_supprimer_selection_confirme_et_supprime_les_zones(self):
        second = creer_zone("Zone sélectionnée")
        url = reverse("environnement_bo:supprimer_selection")
        ids = [str(self.zone1.pk), str(second.pk)]

        confirmation = self.client.post(url, {"ids": ids})
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, self.zone1.nomZone)
        self.assertContains(confirmation, second.nomZone)

        resultat = self.client.post(
            url,
            {"ids": ids, "confirmer": "1"},
            follow=True,
        )
        self.assertEqual(resultat.status_code, 200)
        self.assertFalse(Environnement.objects.filter(pk__in=ids).exists())
        self.assertContains(resultat, "2 zone(s) supprimée(s).")


class EnvironnementFrontofficeCRUDTest(TestCase):
    """Tests des opérations CRUD du Frontoffice."""

    def setUp(self):
        self.client = Client()
        self.zone1 = Environnement.objects.create(
            nomZone="Vallon des Fleurs",
            latitude=36.81,
            longitude=10.19,
            typeVegetation=TypeVegetation.PRAIRIE,
            surface=3.2,
            temperature=23.0,
            humidite=60.0,
            precipitation=0.0,
            vitesseVent=10.0,
            niveauFloraison=NiveauFloraison.ABONDANTE,
            dateMesure=timezone.now() - timedelta(hours=2),
        )

    def test_fo_liste_affiche_zones(self):
        url = reverse("environnement:liste")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "frontoffice/environnementapp/liste.html")
        self.assertContains(response, "Vallon des Fleurs")
        self.assertContains(response, "Gestion des environnements")
        self.assertContains(response, "Prairie")

    def test_fo_detail_affiche_informations(self):
        url = reverse("environnement:detail", kwargs={"pk": self.zone1.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "frontoffice/environnementapp/detail.html")
        self.assertContains(response, "Vallon des Fleurs")
        self.assertContains(response, "Conditions météorologiques")

    def test_fo_ajouter_zone_succes(self):
        url = reverse("environnement:ajouter")
        # GET
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "frontoffice/environnementapp/form.html")
        for field in (
            "nomZone", "latitude", "longitude", "typeVegetation", "surface",
            "temperature", "humidite", "precipitation", "vitesseVent",
            "niveauFloraison", "niveauRisque", "dateMesure",
        ):
            self.assertContains(response, f'name="{field}"')

        # POST
        nouvelle_zone = {
            "nomZone": "Plaine du Sud",
            "typeVegetation": TypeVegetation.VERGER,
            "surface": 2.5,
            "latitude": 36.82,
            "longitude": 10.21,
            "temperature": 24.0,
            "humidite": 50.0,
            "precipitation": 0.0,
            "vitesseVent": 15.0,
            "niveauFloraison": NiveauFloraison.MOYENNE,
            "niveauRisque": NiveauRisque.FAIBLE,
            "dateMesure": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
        }
        post_response = self.client.post(url, data=nouvelle_zone, follow=True)
        self.assertEqual(post_response.status_code, 200)
        created = Environnement.objects.get(nomZone="Plaine du Sud")
        self.assertEqual(
            post_response.redirect_chain,
            [(reverse("environnement:detail", kwargs={"pk": created.pk}), 302)],
        )
        self.assertContains(post_response, f"La zone n°{created.idZone} a été ajoutée avec succès.")

    def test_fo_modifier_zone_succes(self):
        url = reverse("environnement:modifier", kwargs={"pk": self.zone1.pk})
        # GET
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "frontoffice/environnementapp/form.html")

        # POST
        maj_zone = {
            "nomZone": "Vallon Renouvelé",
            "typeVegetation": TypeVegetation.CULTURE,
            "surface": 5.0,
            "latitude": 36.81,
            "longitude": 10.19,
            "temperature": 22.0,
            "humidite": 55.0,
            "precipitation": 1.0,
            "vitesseVent": 11.0,
            "niveauFloraison": NiveauFloraison.ABONDANTE,
            "niveauRisque": NiveauRisque.CRITIQUE,
            "dateMesure": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
        }
        post_response = self.client.post(url, data=maj_zone, follow=True)
        self.assertEqual(post_response.status_code, 200)
        self.assertEqual(
            post_response.redirect_chain,
            [(reverse("environnement:detail", kwargs={"pk": self.zone1.pk}), 302)],
        )
        self.zone1.refresh_from_db()
        self.assertEqual(self.zone1.nomZone, "Vallon Renouvelé")
        self.assertEqual(self.zone1.niveauRisque, NiveauRisque.CRITIQUE)
        self.assertContains(post_response, f"La zone n°{self.zone1.idZone} a été modifiée avec succès.")

    def test_fo_supprimer_zone_succes(self):
        url = reverse("environnement:supprimer", kwargs={"pk": self.zone1.pk})
        # GET : confirmation
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "frontoffice/environnementapp/confirmer_suppression.html")
        self.assertContains(response, "Supprimer la zone « Vallon des Fleurs » ?")

        # POST : suppression
        post_response = self.client.post(url, follow=True)
        self.assertEqual(post_response.status_code, 200)
        self.assertEqual(
            post_response.redirect_chain,
            [(reverse("environnement:liste"), 302)],
        )
        self.assertFalse(Environnement.objects.filter(pk=self.zone1.pk).exists())
        self.assertContains(post_response, f"La zone n°{self.zone1.idZone} a été supprimée.")

    def test_fo_formulaire_signale_les_erreurs_de_validation(self):
        ajouter = self.client.post(
            reverse("environnement:ajouter"),
            donnees_valides_zone(surface=0),
        )

        modifier = self.client.post(
            reverse("environnement:modifier", kwargs={"pk": self.zone1.pk}),
            donnees_valides_zone(surface=0),
        )

        for response in (ajouter, modifier):
            with self.subTest(path=response.request["PATH_INFO"]):
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "La surface doit être strictement positive")
                self.assertContains(
                    response,
                    "Le formulaire contient des erreurs. Veuillez les corriger.",
                )
                self.assertTrue(response.context["form"].is_bound)


class ValidationZoneLot1Test(TestCase):
    """Lot 1 : niveau de risque obligatoire, température plausible, nom unique."""

    URLS_AJOUT = ("environnement:ajouter", "environnement_bo:ajouter")
    URLS_MODIF = ("environnement:modifier", "environnement_bo:modifier")
    URLS_DETAIL = ("environnement:detail", "environnement_bo:detail")

    def setUp(self):
        self.client = Client()
        self.zone = Environnement.objects.create(
            nomZone="Étang du Moulin",
            latitude=36.8,
            longitude=10.2,
            typeVegetation=TypeVegetation.PRAIRIE,
            surface=2.0,
            temperature=20.0,
            humidite=50.0,
            precipitation=0.0,
            vitesseVent=10.0,
            niveauFloraison=NiveauFloraison.MOYENNE,
            niveauRisque=NiveauRisque.MOYEN,
            dateMesure=timezone.now() - timedelta(hours=1),
        )

    @staticmethod
    def zone_non_enregistree(**kw):
        valeurs = dict(
            nomZone="Nouvelle zone",
            latitude=36.8,
            longitude=10.2,
            typeVegetation=TypeVegetation.PRAIRIE,
            surface=2.0,
            temperature=20.0,
            humidite=50.0,
            precipitation=0.0,
            vitesseVent=10.0,
            niveauFloraison=NiveauFloraison.MOYENNE,
            niveauRisque=NiveauRisque.FAIBLE,
            dateMesure=timezone.now() - timedelta(hours=1),
        )
        valeurs.update(kw)
        return Environnement(**valeurs)

    # ----- A. Niveau de risque -----

    def test_creation_aucun_risque_preselectionne_fo_et_bo(self):
        for nom_url in self.URLS_AJOUT:
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["form"]["niveauRisque"].value(), "")
                self.assertContains(response, "Sélectionner un niveau de risque")
                self.assertNotRegex(
                    response.content.decode(),
                    r'value="(Faible|Moyen|Eleve|Critique)"\s+selected',
                )

    def test_envoi_sans_risque_refuse_fo_et_bo(self):
        for nom_url in self.URLS_AJOUT:
            with self.subTest(url=nom_url):
                response = self.client.post(
                    reverse(nom_url),
                    donnees_valides_zone(nomZone="Zone sans risque", niveauRisque=""),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Sélectionnez un niveau de risque.")
                self.assertFalse(
                    Environnement.objects.filter(nomZone="Zone sans risque").exists()
                )

    def test_modification_avec_risque_vide_refusee_fo_et_bo(self):
        for nom_url in self.URLS_MODIF:
            with self.subTest(url=nom_url):
                response = self.client.post(
                    reverse(nom_url, kwargs={"pk": self.zone.pk}),
                    donnees_valides_zone(nomZone="Étang du Moulin", niveauRisque=""),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Sélectionnez un niveau de risque.")
                self.zone.refresh_from_db()
                self.assertEqual(self.zone.niveauRisque, NiveauRisque.MOYEN)

    def test_quatre_niveaux_acceptes_et_valeur_inconnue_refusee(self):
        for i, (valeur, _) in enumerate(NiveauRisque.choices):
            with self.subTest(niveau=valeur):
                form = EnvironnementForm(
                    data=donnees_valides_zone(nomZone=f"Zone {i}", niveauRisque=valeur)
                )
                self.assertTrue(form.is_valid(), form.errors)
        form = EnvironnementForm(data=donnees_valides_zone(niveauRisque="Inconnu"))
        self.assertFalse(form.is_valid())
        self.assertIn("niveauRisque", form.errors)

    def test_full_clean_refuse_un_risque_vide(self):
        zone = self.zone_non_enregistree(niveauRisque="")
        with self.assertRaises(ValidationError) as ctx:
            zone.full_clean()
        self.assertIn("niveauRisque", ctx.exception.message_dict)

    def test_modification_conserve_le_niveau_enregistre(self):
        for nom_url in self.URLS_MODIF:
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url, kwargs={"pk": self.zone.pk}))
                self.assertEqual(
                    response.context["form"]["niveauRisque"].value(), NiveauRisque.MOYEN
                )
                self.assertRegex(response.content.decode(), r'value="Moyen"\s+selected')

    def test_avertissement_anciennes_zones_seulement_en_modification(self):
        for nom_url in self.URLS_AJOUT:
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url))
                self.assertNotContains(response, "data-avertissement-risque")
        for nom_url in self.URLS_MODIF:
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url, kwargs={"pk": self.zone.pk}))
                self.assertContains(response, "data-avertissement-risque")
                self.assertContains(response, "elle a reçu « Faible » par défaut")

    def test_regles_affichent_les_quatre_definitions_et_la_mention(self):
        from django.utils.html import escape

        from .regles_apicoles import DEFINITIONS_RISQUE, MENTION_RISQUE

        for nom_url in self.URLS_AJOUT:
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url))
                self.assertContains(response, "data-definition-risque", count=4)
                self.assertContains(response, escape(MENTION_RISQUE))
                self.assertContains(response, "jamais calculé automatiquement")
                for definition in DEFINITIONS_RISQUE.values():
                    self.assertContains(response, escape(definition))

    def test_fiche_avec_risque_vide_affiche_non_renseigne(self):
        zone = Environnement.objects.create(
            nomZone="Zone ancienne", latitude=36.8, longitude=10.2, surface=1.0,
            temperature=20.0, humidite=50.0, niveauRisque="",
        )
        for nom_url in self.URLS_DETAIL:
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url, kwargs={"pk": zone.pk}))
                self.assertContains(response, "Non renseigné", count=2)

    # ----- B. Température -----

    def test_temperature_bornes_incluses_acceptees(self):
        for i, valeur in enumerate((-30, -30.0, 60, 60.0)):
            with self.subTest(temperature=valeur):
                self.zone_non_enregistree(nomZone=f"Borne {i}", temperature=valeur).full_clean()

    def test_temperature_hors_bornes_refusee(self):
        for valeur in (-30.1, 60.1, -100, 150):
            with self.subTest(temperature=valeur):
                with self.assertRaises(ValidationError) as ctx:
                    self.zone_non_enregistree(temperature=valeur).full_clean()
                self.assertIn("temperature", ctx.exception.message_dict)

    def test_temperature_hors_bornes_refusee_par_les_formulaires_fo_et_bo(self):
        for nom_url in self.URLS_AJOUT:
            with self.subTest(url=nom_url):
                response = self.client.post(
                    reverse(nom_url),
                    donnees_valides_zone(nomZone="Zone brûlante", temperature=61),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(
                    response, "La température doit être comprise entre -30 °C et 60 °C"
                )
                self.assertFalse(Environnement.objects.filter(nomZone="Zone brûlante").exists())

    def test_champ_temperature_porte_les_bornes_html(self):
        rendu = str(EnvironnementForm()["temperature"])
        self.assertIn('min="-30"', rendu)
        self.assertIn('max="60"', rendu)

    # ----- C. Nom unique -----

    def test_nom_en_double_refuse_sans_tenir_compte_de_la_casse(self):
        for nom in ("Étang du Moulin", "étang du moulin", "ÉTANG DU MOULIN",
                    "  Étang   du Moulin  "):
            with self.subTest(nom=nom):
                with self.assertRaises(ValidationError) as ctx:
                    self.zone_non_enregistree(nomZone=nom).full_clean()
                self.assertIn("nomZone", ctx.exception.message_dict)

    def test_nom_different_accepte(self):
        # Un accent différent donne un nom différent (seule la casse est ignorée).
        for nom in ("Étang du Moulin Nord", "Etang du Moulin"):
            with self.subTest(nom=nom):
                self.zone_non_enregistree(nomZone=nom).full_clean()

    def test_une_zone_peut_garder_ou_changer_la_casse_de_son_propre_nom(self):
        self.zone.full_clean()
        self.zone.nomZone = "ÉTANG DU MOULIN"
        self.zone.full_clean()

    def test_espaces_en_debut_et_fin_retires(self):
        zone = self.zone_non_enregistree(nomZone="  Zone propre  ")
        zone.full_clean()
        self.assertEqual(zone.nomZone, "Zone propre")

    def test_nom_en_double_refuse_par_les_formulaires_fo_et_bo(self):
        for nom_url in self.URLS_AJOUT:
            with self.subTest(url=nom_url):
                response = self.client.post(
                    reverse(nom_url), donnees_valides_zone(nomZone="étang du MOULIN")
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Une zone porte déjà ce nom")
                self.assertEqual(Environnement.objects.count(), 1)

    def test_renommer_vers_le_nom_d_une_autre_zone_refuse_fo_et_bo(self):
        autre = self.zone_non_enregistree(nomZone="Colline Sud")
        autre.save()
        for nom_url in self.URLS_MODIF:
            with self.subTest(url=nom_url):
                response = self.client.post(
                    reverse(nom_url, kwargs={"pk": autre.pk}),
                    donnees_valides_zone(nomZone="ÉTANG du moulin"),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Une zone porte déjà ce nom")
                autre.refresh_from_db()
                self.assertEqual(autre.nomZone, "Colline Sud")


class FonctionnalitesClassiquesLot2Test(TestCase):
    """Lot 2 : fiches, recherche et tris, météo, statistiques, suppression protégée."""

    def setUp(self):
        self.client = Client()
        self.zone = creer_zone(
            "Étang du Moulin", TypeVegetation.PRAIRIE, NiveauRisque.CRITIQUE,
            niveauFloraison=NiveauFloraison.ABSENTE,
            dateMesure=timezone.now() - timedelta(hours=3),
        )

    @staticmethod
    def creer_ruche(code, zone):
        from django.apps import apps

        Ruche = apps.get_model("rucheapp", "Ruche")
        return Ruche.objects.create(
            code_ruche=code, type_ruche="Dadant", race_abeilles="Noire",
            date_installation=date(2026, 1, 1), nombre_abeilles=1000,
            idZone=zone.pk,
        )

    # ----- A. Fiches et listes -----

    def test_classes_de_badge_selon_risque_et_floraison(self):
        attendus_risque = {
            NiveauRisque.FAIBLE: "is-good", NiveauRisque.MOYEN: "is-warn",
            NiveauRisque.ELEVE: "is-bad", NiveauRisque.CRITIQUE: "is-bad", "": "is-neutral",
        }
        for valeur, classe in attendus_risque.items():
            with self.subTest(risque=valeur):
                self.assertEqual(Environnement(niveauRisque=valeur).risque_css, classe)
        attendus_floraison = {
            NiveauFloraison.ABONDANTE: "is-good", NiveauFloraison.MOYENNE: "is-good",
            NiveauFloraison.FAIBLE: "is-warn", NiveauFloraison.ABSENTE: "is-bad",
        }
        for valeur, classe in attendus_floraison.items():
            with self.subTest(floraison=valeur):
                self.assertEqual(Environnement(niveauFloraison=valeur).floraison_css, classe)

    def test_fiches_fo_et_bo_badges_colores_releve_et_lien_meteo(self):
        liens = {
            "environnement:detail": f'{reverse("environnement:meteo")}?zone={self.zone.pk}',
            "environnement_bo:detail": reverse(
                "environnement_bo:meteo_detail", kwargs={"pk": self.zone.pk}
            ),
        }
        for nom_url, lien in liens.items():
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url, kwargs={"pk": self.zone.pk}))
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "lvl-")
                self.assertContains(response, 'class="badge is-bad"', count=4)
                self.assertContains(response, "Conditions météorologiques relevées")
                self.assertContains(response, "Dernier relevé enregistré le")
                self.assertContains(response, "pas la météo actuelle")
                self.assertContains(response, f'href="{lien}"')

    def test_badge_releve_ancien_au_dela_de_30_jours(self):
        recent = creer_zone("Zone 30 jours", dateMesure=timezone.now() - timedelta(days=30))
        ancien = creer_zone("Zone 31 jours", dateMesure=timezone.now() - timedelta(days=31))
        self.assertFalse(recent.releve_ancien)
        self.assertTrue(ancien.releve_ancien)

        for nom_url in ("environnement:liste", "environnement_bo:liste"):
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url))
                self.assertContains(response, "Relevé ancien", count=1)
        for nom_url in ("environnement:detail", "environnement_bo:detail"):
            with self.subTest(url=nom_url):
                self.assertContains(
                    self.client.get(reverse(nom_url, kwargs={"pk": ancien.pk})),
                    "Relevé ancien",
                )
                self.assertNotContains(
                    self.client.get(reverse(nom_url, kwargs={"pk": recent.pk})),
                    "Relevé ancien",
                )

    def test_liste_fo_colonne_risque_et_dernier_releve(self):
        response = self.client.get(reverse("environnement:liste"))
        self.assertContains(response, "<th>Risque</th>")
        self.assertContains(response, "<th>Dernier relevé</th>")
        self.assertNotContains(response, "<th>Météo</th>")
        self.assertNotContains(response, "lvl-")
        self.assertContains(response, "Critique")
        response_bo = self.client.get(reverse("environnement_bo:liste"))
        self.assertContains(response_bo, "<th>Dernier relevé</th>")
        self.assertNotContains(response_bo, "lvl-")

    # ----- B. Recherche et tris -----

    def test_recherche_ignore_accents_et_casse(self):
        for q in ("etang", "ÉTANG", "étang du moulin", "MOULIN", "  etang   du  "):
            with self.subTest(q=q):
                self.assertEqual(list(filtrer_environnements({"q": q})), [self.zone])
        self.assertEqual(list(filtrer_environnements({"q": "inexistant"})), [])
        response = self.client.get(reverse("environnement:liste"), {"q": "etang"})
        self.assertContains(response, "Étang du Moulin")
        self.assertEqual(response.context["nb_resultats"], 1)

    def test_tri_par_nom_ignore_accents_et_casse(self):
        zone_b = creer_zone("Zone B")
        abeilles = creer_zone("abeilles")
        self.assertEqual(
            list(filtrer_environnements({"tri": "nom_asc"})),
            [abeilles, self.zone, zone_b],
        )

    def test_tris_risque_et_floraison_decroissants(self):
        moyen = creer_zone("Zone moyenne", risque=NiveauRisque.MOYEN,
                           niveauFloraison=NiveauFloraison.ABONDANTE)
        faible = creer_zone("Zone faible", risque=NiveauRisque.FAIBLE,
                            niveauFloraison=NiveauFloraison.FAIBLE)
        sans_risque = creer_zone("Zone sans risque", risque="")
        self.assertEqual(
            list(filtrer_environnements({"tri": "risque_desc"})),
            [self.zone, moyen, faible, sans_risque],
        )
        # sans_risque a la floraison par défaut (Moyenne).
        self.assertEqual(
            list(filtrer_environnements({"tri": "floraison_desc"})),
            [moyen, sans_risque, faible, self.zone],
        )

    def test_pagination_bo_dix_par_page_et_conservation_de_la_recherche(self):
        for n in range(12):
            creer_zone(f"Rucher {n:02d}")
        page1 = self.client.get(reverse("environnement_bo:liste"), {"q": "rucher"})
        self.assertEqual(len(page1.context["page"]), 10)
        self.assertEqual(page1.context["page"].paginator.count, 12)
        self.assertRegex(page1.content.decode(), r'href="\?q=rucher(?:&amp;|&)page=2"')
        page2 = self.client.get(reverse("environnement_bo:liste"), {"q": "rucher", "page": 2})
        self.assertEqual(len(page2.context["page"]), 2)

    # ----- C. Météo -----

    @patch("environnementapp.meteo_service.urlopen")
    def test_pages_meteo_rendues_sans_appel_reseau(self, urlopen_mock):
        for url in (
            reverse("environnement:meteo"),
            f'{reverse("environnement:meteo")}?zone={self.zone.pk}',
            reverse("environnement_bo:meteo"),
            reverse("environnement_bo:meteo_detail", kwargs={"pk": self.zone.pk}),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        urlopen_mock.assert_not_called()

    # ----- D. Statistiques -----

    def test_statistiques_uniquement_dans_le_backoffice(self):
        from django.urls import NoReverseMatch

        with self.assertRaises(NoReverseMatch):
            reverse("environnement:statistiques")
        url_bo = reverse("environnement_bo:statistiques")
        self.assertNotContains(self.client.get(reverse("environnement:liste")), url_bo)
        self.assertEqual(self.client.get(url_bo).status_code, 200)

    # ----- E. Suppression protégée -----

    def test_fiches_affichent_les_ruches_rattachees(self):
        self.creer_ruche("R-002", self.zone)
        self.creer_ruche("R-001", self.zone)
        for nom_url in ("environnement:detail", "environnement_bo:detail"):
            with self.subTest(url=nom_url):
                response = self.client.get(reverse(nom_url, kwargs={"pk": self.zone.pk}))
                self.assertContains(response, "data-ruches-zone")
                self.assertContains(response, "R-001, R-002")
        libre = creer_zone("Zone libre")
        response = self.client.get(reverse("environnement:detail", kwargs={"pk": libre.pk}))
        self.assertContains(response, "Aucune ruche rattachée à cette zone.")

    def test_suppression_individuelle_fo_et_bo_bloquee_meme_par_post_direct(self):
        self.creer_ruche("R-010", self.zone)
        for nom_url in ("environnement:supprimer", "environnement_bo:supprimer"):
            with self.subTest(url=nom_url):
                url = reverse(nom_url, kwargs={"pk": self.zone.pk})
                page = self.client.get(url)
                self.assertContains(page, "data-suppression-bloquee")
                self.assertContains(page, "R-010")
                self.assertContains(page, "disabled")
                # POST direct, sans passer par la page de confirmation.
                response = self.client.post(url, follow=True)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(Environnement.objects.filter(pk=self.zone.pk).exists())
                self.assertContains(response, "R-010")

    def test_suppression_multiple_ne_supprime_que_les_zones_sans_ruche(self):
        libre = creer_zone("Zone libre")
        self.creer_ruche("R-020", self.zone)
        url = reverse("environnement_bo:supprimer_selection")
        ids = [str(self.zone.pk), str(libre.pk)]

        apercu = self.client.post(url, {"ids": ids})
        self.assertContains(apercu, "Supprimer 1 zone ?")
        self.assertContains(apercu, "Conservée")

        resultat = self.client.post(url, {"ids": ids, "confirmer": "1"}, follow=True)
        self.assertTrue(Environnement.objects.filter(pk=self.zone.pk).exists())
        self.assertFalse(Environnement.objects.filter(pk=libre.pk).exists())
        self.assertContains(resultat, "1 zone(s) supprimée(s).")
        self.assertContains(resultat, "1 zone(s) conservée(s)")

    def test_ruche_rattachee_entre_apercu_et_confirmation_bloque_la_suppression(self):
        url = reverse("environnement_bo:supprimer_selection")
        ids = [str(self.zone.pk)]
        apercu = self.client.post(url, {"ids": ids})
        self.assertNotContains(apercu, "data-suppression-bloquee")

        self.creer_ruche("R-030", self.zone)
        self.client.post(url, {"ids": ids, "confirmer": "1"})
        self.assertTrue(Environnement.objects.filter(pk=self.zone.pk).exists())

        self.client.get(reverse("environnement:supprimer", kwargs={"pk": self.zone.pk}))
        self.client.post(reverse("environnement:supprimer", kwargs={"pk": self.zone.pk}))
        self.assertTrue(Environnement.objects.filter(pk=self.zone.pk).exists())

    def test_verification_impossible_refuse_toutes_les_suppressions(self):
        from django.core.exceptions import FieldError
        from django.db import DatabaseError

        from .services import ruches_par_zone

        for erreur in (LookupError("rucheapp absente"), FieldError("idZone"),
                       DatabaseError("table absente")):
            with self.subTest(erreur=type(erreur).__name__), patch(
                "environnementapp.services._modele_ruche", side_effect=erreur
            ):
                self.assertEqual(ruches_par_zone([self.zone.pk]), ({self.zone.pk: []}, False))

                page = self.client.get(reverse("environnement:supprimer", kwargs={"pk": self.zone.pk}))
                self.assertContains(page, "ne peut pas être vérifiée")
                for url, donnees in (
                    (reverse("environnement:supprimer", kwargs={"pk": self.zone.pk}), {}),
                    (reverse("environnement_bo:supprimer", kwargs={"pk": self.zone.pk}), {}),
                    (reverse("environnement_bo:supprimer_selection"),
                     {"ids": [str(self.zone.pk)], "confirmer": "1"}),
                ):
                    response = self.client.post(url, donnees, follow=True)
                    self.assertContains(response, "Vérification des ruches rattachées impossible")
                    self.assertTrue(Environnement.objects.filter(pk=self.zone.pk).exists())

    def test_ruche_rattachee_entre_verification_et_suppression_individuelle(self):
        # La vérification préalable ne voit aucune ruche (course simulée),
        # mais une ruche est réellement rattachée : la clé étrangère PROTECT
        # déclenche ProtectedError, que la vue doit transformer en message.
        self.creer_ruche("R-040", self.zone)
        aucune_ruche = ({self.zone.pk: []}, True)
        for module, nom_url, message in (
            ("views", "environnement:supprimer",
             f"La zone n°{self.zone.idZone} ne peut pas être supprimée : des ruches "
             "y ont été rattachées entre-temps."),
            ("views_backoffice", "environnement_bo:supprimer",
             f"Zone #{self.zone.idZone} non supprimée : des ruches y ont été "
             "rattachées entre-temps."),
        ):
            with self.subTest(url=nom_url), patch(
                f"environnementapp.{module}.ruches_par_zone", return_value=aucune_ruche
            ):
                url = reverse(nom_url, kwargs={"pk": self.zone.pk})
                response = self.client.post(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn(str(self.zone.pk), response.url)
                page = self.client.get(response.url)
                self.assertContains(page, escape(message))
                self.assertTrue(Environnement.objects.filter(pk=self.zone.pk).exists())

    def test_ruche_rattachee_entre_verification_et_suppression_multiple(self):
        # Aucune zone de la sélection ne doit être supprimée, pas même la zone
        # réellement libre : l'opération groupée est annulée en bloc.
        libre = creer_zone("Zone libre")
        self.creer_ruche("R-050", self.zone)
        aucune_ruche = ({self.zone.pk: [], libre.pk: []}, True)
        with patch(
            "environnementapp.views_backoffice.ruches_par_zone", return_value=aucune_ruche
        ):
            response = self.client.post(
                reverse("environnement_bo:supprimer_selection"),
                {"ids": [str(self.zone.pk), str(libre.pk)], "confirmer": "1"},
                follow=True,
            )
        self.assertRedirects(response, reverse("environnement_bo:liste"))
        self.assertContains(
            response,
            escape(
                "Aucune zone supprimée : des ruches ont été rattachées entre-temps "
                "à une ou plusieurs zones de la sélection."
            ),
        )
        self.assertTrue(Environnement.objects.filter(pk=self.zone.pk).exists())
        self.assertTrue(Environnement.objects.filter(pk=libre.pk).exists())

    def test_zone_sans_ruche_reste_supprimable(self):
        libre = creer_zone("Zone libre")
        page = self.client.get(reverse("environnement:supprimer", kwargs={"pk": libre.pk}))
        self.assertNotContains(page, "data-suppression-bloquee")
        self.client.post(reverse("environnement:supprimer", kwargs={"pk": libre.pk}))
        self.assertFalse(Environnement.objects.filter(pk=libre.pk).exists())


class SuppressionAdminProtegeeTest(TestCase):
    """Protection de la suppression des zones dans l'administration Django."""

    def setUp(self):
        from .utils_tests import creer_utilisateur

        # Super-utilisateur créé uniquement dans la base de test.
        self.admin = creer_utilisateur(
            "admin_env_test", "MotDePasse-Test-123", is_staff=True, is_superuser=True
        )
        self.client = Client()
        self.client.force_login(self.admin)
        self.avec_ruche = creer_zone("Zone avec ruche")
        self.libre = creer_zone("Zone libre")
        FonctionnalitesClassiquesLot2Test.creer_ruche("R-ADM-1", self.avec_ruche)
        self.url_liste = reverse("admin:environnementapp_environnement_changelist")

    def url_suppression(self, zone):
        return reverse("admin:environnementapp_environnement_delete", args=[zone.pk])

    def url_modification(self, zone):
        return reverse("admin:environnementapp_environnement_change", args=[zone.pk])

    @staticmethod
    def message(texte):
        from django.utils.html import escape

        return escape(texte)

    def action_groupee(self, zones, confirmer=False):
        donnees = {
            "action": "delete_selected",
            "_selected_action": [str(z.pk) for z in zones],
        }
        if confirmer:
            donnees["post"] = "yes"
        return self.client.post(self.url_liste, donnees, follow=True)

    def existe(self, zone):
        return Environnement.objects.filter(pk=zone.pk).exists()

    # 1. Suppression individuelle d'une zone avec ruches : refus à l'affichage.
    def test_suppression_individuelle_refusee_a_l_affichage(self):
        from .admin import MESSAGE_ZONE_AVEC_RUCHES

        response = self.client.get(self.url_suppression(self.avec_ruche), follow=True)
        self.assertEqual(
            response.redirect_chain, [(self.url_modification(self.avec_ruche), 302)]
        )
        self.assertContains(response, self.message(MESSAGE_ZONE_AVEC_RUCHES))
        self.assertTrue(self.existe(self.avec_ruche))

    # 2. Suppression individuelle par POST direct : refus.
    def test_suppression_individuelle_refusee_par_post_direct(self):
        from .admin import MESSAGE_ZONE_AVEC_RUCHES

        response = self.client.post(
            self.url_suppression(self.avec_ruche), {"post": "yes"}, follow=True
        )
        self.assertContains(response, self.message(MESSAGE_ZONE_AVEC_RUCHES))
        self.assertTrue(self.existe(self.avec_ruche))

    # 3. Suppression individuelle d'une zone sans ruche : fonctionnement normal.
    def test_suppression_individuelle_d_une_zone_sans_ruche(self):
        page = self.client.get(self.url_suppression(self.libre))
        self.assertEqual(page.status_code, 200)
        self.assertTemplateUsed(page, "admin/delete_confirmation.html")

        response = self.client.post(self.url_suppression(self.libre), {"post": "yes"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.existe(self.libre))

    # 4. Sélection mélangée : seules les zones sans ruche sont proposées.
    def test_selection_melangee_ne_propose_que_les_zones_sans_ruche(self):
        from .admin import MESSAGE_ZONE_AVEC_RUCHES

        response = self.action_groupee([self.avec_ruche, self.libre])
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/delete_selected_confirmation.html")
        self.assertEqual(
            [z.pk for z in response.context["queryset"]], [self.libre.pk]
        )
        self.assertContains(response, self.message(MESSAGE_ZONE_AVEC_RUCHES))
        self.assertContains(response, "Zone(s) conservée(s)")

        resultat = self.action_groupee([self.avec_ruche, self.libre], confirmer=True)
        self.assertEqual(resultat.status_code, 200)
        self.assertFalse(self.existe(self.libre))
        self.assertTrue(self.existe(self.avec_ruche))

    # 5. Nouvelle vérification lors de la validation de la suppression multiple.
    def test_validation_multiple_reverifie_les_ruches(self):
        autre_libre = creer_zone("Autre zone libre")
        apercu = self.action_groupee([self.libre, autre_libre])
        self.assertEqual(
            sorted(z.pk for z in apercu.context["queryset"]),
            sorted([self.libre.pk, autre_libre.pk]),
        )

        # Une ruche est rattachée entre la confirmation et sa validation.
        FonctionnalitesClassiquesLot2Test.creer_ruche("R-ADM-2", self.libre)
        self.action_groupee([self.libre, autre_libre], confirmer=True)
        self.assertTrue(self.existe(self.libre))
        self.assertFalse(self.existe(autre_libre))

    # 6. Vérification impossible : aucune suppression.
    def test_verification_impossible_aucune_suppression(self):
        from .admin import MESSAGE_VERIFICATION_IMPOSSIBLE

        with patch(
            "environnementapp.services._modele_ruche",
            side_effect=LookupError("rucheapp absente"),
        ):
            for requete in (
                lambda: self.client.get(self.url_suppression(self.libre), follow=True),
                lambda: self.client.post(
                    self.url_suppression(self.libre), {"post": "yes"}, follow=True
                ),
                lambda: self.action_groupee([self.libre]),
                lambda: self.action_groupee([self.libre], confirmer=True),
            ):
                response = requete()
                self.assertContains(response, self.message(MESSAGE_VERIFICATION_IMPOSSIBLE))
                self.assertTemplateNotUsed(response, "admin/delete_selected_confirmation.html")
                self.assertTemplateNotUsed(response, "admin/delete_confirmation.html")
        self.assertTrue(self.existe(self.libre))
        self.assertTrue(self.existe(self.avec_ruche))

    # 7. Toutes les zones sélectionnées ont des ruches : aucune suppression.
    def test_toutes_les_zones_avec_ruches_aucune_suppression(self):
        from .admin import MESSAGE_ZONE_AVEC_RUCHES

        seconde = creer_zone("Seconde zone avec ruche")
        FonctionnalitesClassiquesLot2Test.creer_ruche("R-ADM-3", seconde)
        for confirmer in (False, True):
            with self.subTest(confirmer=confirmer):
                response = self.action_groupee([self.avec_ruche, seconde], confirmer)
                self.assertEqual(response.redirect_chain, [(self.url_liste, 302)])
                self.assertTemplateNotUsed(response, "admin/delete_selected_confirmation.html")
                self.assertContains(response, self.message(MESSAGE_ZONE_AVEC_RUCHES))
        self.assertTrue(self.existe(self.avec_ruche))
        self.assertTrue(self.existe(seconde))

    # Défense en profondeur : derniers contrôles juste avant la suppression.
    def test_derniers_controles_delete_model_et_delete_queryset(self):
        from django.contrib import admin as django_admin
        from django.core.exceptions import PermissionDenied
        from django.test import RequestFactory

        modele_admin = django_admin.site._registry[Environnement]
        requete = RequestFactory().post("/")
        requete.user = self.admin

        with self.assertRaises(PermissionDenied):
            modele_admin.delete_model(requete, self.avec_ruche)
        self.assertTrue(self.existe(self.avec_ruche))

        modele_admin.delete_queryset(
            requete, Environnement.objects.filter(pk__in=[self.avec_ruche.pk, self.libre.pk])
        )
        self.assertTrue(self.existe(self.avec_ruche))
        self.assertFalse(self.existe(self.libre))


# ---------------------------------------------------------------------------
# Lots 3 et 4 : prévisions synthétiques déjà normalisées (format meteo_service)
# ---------------------------------------------------------------------------

DEBUT_SERIE = datetime(2026, 12, 7, 0, 0)


def ligne_horaire(moment, temperature=20, vent=5, pluie=0, code=0, rafales=10):
    return {
        "time": moment.strftime("%Y-%m-%dT%H:%M"),
        "temperature_c": temperature,
        "wind_speed_kmh": vent,
        "precipitation_mm": pluie,
        "wind_gusts_kmh": rafales,
        "weather": {"code": code, "description": None, "category": "test"},
    }


def previsions_synthetiques(
    heures=4 * 24 + 1, debut=DEBUT_SERIE, current="2026-12-07T14:15",
    lever="06:00", coucher="20:00", **valeurs
):
    hourly = [
        ligne_horaire(debut + timedelta(hours=i), **valeurs) for i in range(heures)
    ]
    jours = sorted({(debut + timedelta(hours=i)).date() for i in range(heures)})
    daily = [
        {
            "time": jour.isoformat(),
            "sunrise": f"{jour.isoformat()}T{lever}" if lever else None,
            "sunset": f"{jour.isoformat()}T{coucher}" if coucher else None,
        }
        for jour in jours
    ]
    return {
        "timezone": "Africa/Tunis",
        "current": {"time": current},
        "hourly": hourly,
        "daily": daily,
    }


def modifier_heure(previsions, heure, **champs):
    for ligne in previsions["hourly"]:
        if ligne["time"] == heure:
            for champ, valeur in champs.items():
                if champ == "code":
                    ligne["weather"] = {"code": valeur, "description": None, "category": "test"}
                else:
                    ligne[champ] = valeur
            return ligne
    raise AssertionError(f"Heure absente : {heure}")


def creneau(creneaux, debut):
    return next(c for c in creneaux if c["start"] == debut)


def critere(creneau_trouve, cle):
    return next(c for c in creneau_trouve["criteria"] if c["key"] == cle)


class ConditionsVolLot3Test(TestCase):
    """Lot 3 (5.12) : conditions météo favorables au vol, estimation indicative."""

    def test_seuils_de_temperature(self):
        from . import regles_apicoles as r

        attendus = {
            12.1: r.DEFAVORABLE, 12.2: r.LIMITE, 15.4: r.LIMITE, 15.5: r.FAVORABLE,
            37.8: r.FAVORABLE, 37.9: r.LIMITE, None: r.INDETERMINE,
        }
        for valeur, etat in attendus.items():
            with self.subTest(temperature=valeur):
                resultat = r.evaluer_temperature(valeur)
                self.assertEqual(resultat["state"], etat)
                self.assertEqual(resultat["status"], r.STATUT_DOCUMENTE)
                self.assertIn("University of Maine", resultat["source"])

    def test_seuils_de_vent(self):
        from . import regles_apicoles as r

        attendus = {
            11.9: r.FAVORABLE, 12: r.LIMITE, 24: r.LIMITE, 24.1: r.DEFAVORABLE,
            None: r.INDETERMINE,
        }
        for valeur, etat in attendus.items():
            with self.subTest(vent=valeur):
                self.assertEqual(r.evaluer_vent(valeur)["state"], etat)
        self.assertEqual(r.evaluer_vent(12)["status"], r.STATUT_INDICATIF)
        self.assertEqual(r.evaluer_vent(30)["status"], r.STATUT_DOCUMENTE)

    def test_precipitations_cumul_et_codes(self):
        from . import regles_apicoles as r

        self.assertEqual(
            r.CODES_PRECIPITATION,
            {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73, 75, 77,
             80, 81, 82, 85, 86, 95, 96, 99},
        )
        self.assertEqual(r.evaluer_precipitation(0, 0)["state"], r.FAVORABLE)
        self.assertEqual(r.evaluer_precipitation(0, 3)["state"], r.FAVORABLE)
        self.assertEqual(r.evaluer_precipitation(0.1, 0)["state"], r.DEFAVORABLE)
        for code in sorted(r.CODES_PRECIPITATION):
            with self.subTest(code=code):
                self.assertEqual(r.evaluer_precipitation(0, code)["state"], r.DEFAVORABLE)
        for cumul, code in ((None, 0), (0, None), (0, 42)):
            with self.subTest(cumul=cumul, code=code):
                self.assertEqual(r.evaluer_precipitation(cumul, code)["state"], r.INDETERMINE)

    def test_jour_et_nuit_selon_lever_et_coucher(self):
        from . import regles_apicoles as r

        lever = datetime(2026, 12, 8, 6, 42)
        coucher = datetime(2026, 12, 8, 17, 10)
        cas = {
            datetime(2026, 12, 8, 6, 0): r.DEFAVORABLE,
            datetime(2026, 12, 8, 6, 42): r.FAVORABLE,
            datetime(2026, 12, 8, 7, 0): r.FAVORABLE,
            datetime(2026, 12, 8, 17, 0): r.FAVORABLE,
            datetime(2026, 12, 8, 17, 10): r.DEFAVORABLE,
        }
        for debut, etat in cas.items():
            with self.subTest(debut=debut):
                self.assertEqual(r.evaluer_jour_nuit(debut, lever, coucher)["state"], etat)
        self.assertEqual(r.evaluer_jour_nuit(lever, None, coucher)["state"], r.INDETERMINE)

        creneaux = r.evaluer_creneaux(
            **{k: v for k, v in previsions_synthetiques(heures=30, lever="06:42").items()
               if k in ("hourly", "daily")}
        )
        self.assertEqual(creneau(creneaux, "2026-12-07T06:00")["state"], r.DEFAVORABLE)
        self.assertEqual(creneau(creneaux, "2026-12-07T07:00")["state"], r.FAVORABLE)

        sans_soleil = previsions_synthetiques(heures=30, lever=None)
        creneaux = r.evaluer_creneaux(sans_soleil["hourly"], sans_soleil["daily"])
        self.assertEqual(creneau(creneaux, "2026-12-07T10:00")["state"], r.INDETERMINE)

    def test_creneau_utilise_les_precipitations_de_t_plus_une_heure(self):
        from . import regles_apicoles as r

        previsions = previsions_synthetiques(heures=30)
        modifier_heure(previsions, "2026-12-07T10:00", precipitation_mm=3.0, code=63)
        modifier_heure(previsions, "2026-12-07T11:00", precipitation_mm=1.2, code=61)
        creneaux = r.evaluer_creneaux(previsions["hourly"], previsions["daily"])

        # [09:00, 10:00) lit la valeur de 10:00 ; [10:00, 11:00) celle de 11:00.
        self.assertEqual(creneau(creneaux, "2026-12-07T09:00")["state"], r.DEFAVORABLE)
        dix = creneau(creneaux, "2026-12-07T10:00")
        self.assertEqual(critere(dix, "precipitation")["value"], 1.2)
        self.assertEqual(dix["state"], r.DEFAVORABLE)
        self.assertEqual(creneau(creneaux, "2026-12-07T11:00")["state"], r.FAVORABLE)
        self.assertEqual(creneau(creneaux, "2026-12-07T08:00")["state"], r.FAVORABLE)

        # Dernier créneau de la série : pas de valeur à T+1h, donc indéterminé.
        dernier = creneaux[-1]
        self.assertEqual(critere(dernier, "precipitation")["state"], r.INDETERMINE)

    def test_combinaison_des_criteres(self):
        from . import regles_apicoles as r

        self.assertEqual(r.combiner_etats([r.FAVORABLE, r.LIMITE]), r.LIMITE)
        self.assertEqual(r.combiner_etats([r.LIMITE, r.INDETERMINE]), r.INDETERMINE)
        self.assertEqual(
            r.combiner_etats([r.INDETERMINE, r.DEFAVORABLE, r.FAVORABLE]), r.DEFAVORABLE
        )
        self.assertEqual(r.combiner_etats([r.FAVORABLE] * 4), r.FAVORABLE)

    def test_chaque_creneau_expose_ses_criteres(self):
        from . import regles_apicoles as r

        previsions = previsions_synthetiques(heures=30)
        creneaux = r.evaluer_creneaux(previsions["hourly"], previsions["daily"])
        un = creneau(creneaux, "2026-12-07T10:00")
        self.assertEqual(un["end"], "2026-12-07T11:00")
        self.assertEqual(
            [c["key"] for c in un["criteria"]],
            ["daylight", "temperature", "wind", "precipitation"],
        )
        for c in un["criteria"]:
            for cle in ("value", "threshold", "state", "status", "source"):
                self.assertIn(cle, c)
        self.assertEqual(un["label"], "Conditions favorables")

    def test_plus_longue_plage_favorable(self):
        from . import regles_apicoles as r

        previsions = previsions_synthetiques(heures=30)
        # Favorable de 06:00 à 20:00 ; on coupe à 08:00 (F F I F F ...).
        modifier_heure(previsions, "2026-12-07T08:00", temperature_c=None)
        modifier_heure(previsions, "2026-12-07T12:00", temperature_c=5)
        creneaux = r.evaluer_creneaux(previsions["hourly"], previsions["daily"])
        jour = next(j for j in r.synthese_par_jour(creneaux) if j["date"] == "2026-12-07")
        self.assertEqual(
            jour["best_window"],
            {"start": "2026-12-07T13:00", "end": "2026-12-07T20:00", "hours": 7},
        )
        self.assertEqual(jour["counts"]["indetermine"], 1)
        self.assertNotIn("state", jour)

        # Égalité : la plage la plus tôt est retenue.
        previsions = previsions_synthetiques(heures=30)
        modifier_heure(previsions, "2026-12-07T08:00", temperature_c=None)
        modifier_heure(previsions, "2026-12-07T10:00", temperature_c=5)
        modifier_heure(previsions, "2026-12-07T13:00", temperature_c=5)
        modifier_heure(previsions, "2026-12-07T16:00", temperature_c=5)
        modifier_heure(previsions, "2026-12-07T18:00", temperature_c=5)
        creneaux = r.evaluer_creneaux(previsions["hourly"], previsions["daily"])
        jour = r.synthese_par_jour(creneaux)[0]
        self.assertEqual(jour["best_window"]["start"], "2026-12-07T06:00")
        self.assertEqual(jour["best_window"]["hours"], 2)

    def test_plage_coupee_par_un_trou_et_a_minuit(self):
        from . import regles_apicoles as r

        previsions = previsions_synthetiques(heures=30, lever="00:00", coucher="23:59")
        previsions["hourly"] = [
            ligne for ligne in previsions["hourly"] if ligne["time"] != "2026-12-07T05:00"
        ]
        creneaux = r.evaluer_creneaux(previsions["hourly"], previsions["daily"])
        synthese = {j["date"]: j for j in r.synthese_par_jour(creneaux)}
        premier = synthese["2026-12-07"]["best_window"]
        self.assertEqual(premier["start"], "2026-12-07T06:00")
        self.assertEqual(premier["end"], "2026-12-08T00:00")
        self.assertEqual(premier["hours"], 18)
        self.assertEqual(synthese["2026-12-08"]["best_window"]["start"], "2026-12-08T00:00")

    def test_aucune_plage_sans_creneau_favorable(self):
        from . import regles_apicoles as r

        previsions = previsions_synthetiques(heures=30, temperature=5)
        creneaux = r.evaluer_creneaux(previsions["hourly"], previsions["daily"])
        self.assertIsNone(r.synthese_par_jour(creneaux)[0]["best_window"])

    def test_bloc_flight_conditions_et_mention(self):
        from . import regles_apicoles as r

        bloc = r.conditions_de_vol(previsions_synthetiques(heures=30))
        self.assertEqual(bloc["title"], "Conditions météo favorables au vol, estimation indicative")
        self.assertIn("ne garantit pas l'activité réelle des abeilles", bloc["notice"])
        self.assertEqual(
            set(bloc["states"].values()),
            {"Conditions favorables", "Conditions limites",
             "Conditions défavorables", "Données insuffisantes"},
        )
        self.assertEqual(len(bloc["slots"]), 30)
        vide = r.conditions_de_vol({"hourly": [], "daily": []})
        self.assertEqual(vide["slots"], [])
        self.assertEqual(vide["days"], [])


class AlertesMeteoLot4Test(TestCase):
    """Lot 4 (5.13) : alertes 72 h, prévisions 3 jours, zones à surveiller, page."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.client = Client()

    @staticmethod
    def alertes(previsions):
        from .regles_apicoles import alertes_72h

        return alertes_72h(previsions)

    def types(self, previsions):
        return [(a["type"], a["date"], a["time"]) for a in self.alertes(previsions)["items"]]

    # ----- A. Fenêtre de 72 h -----

    def test_reference_et_fin_de_fenetre(self):
        resultat = self.alertes(previsions_synthetiques())
        self.assertEqual(resultat["status"], "ok")
        self.assertEqual(resultat["reference_time"], "2026-12-07T14:15")
        self.assertEqual(resultat["window_end"], "2026-12-10T14:15")
        self.assertEqual(resultat["items"], [])
        self.assertEqual(resultat["missing"], [])

    def test_valeurs_cumulees_de_l_heure_precedente_dans_la_fenetre(self):
        cas = {
            "wind_gusts_kmh": (70, "gusts"),
            "code": (95, "storm"),
            "precipitation_mm": (25, "heavy_rain"),
        }
        for champ, (valeur, type_alerte) in cas.items():
            with self.subTest(champ=champ, heure="15:00 exclue"):
                previsions = previsions_synthetiques()
                modifier_heure(previsions, "2026-12-07T15:00", **{champ: valeur})
                self.assertNotIn(type_alerte, [t for t, _, _ in self.types(previsions)])
            with self.subTest(champ=champ, heure="16:00 incluse"):
                previsions = previsions_synthetiques()
                modifier_heure(previsions, "2026-12-07T16:00", **{champ: valeur})
                self.assertIn(
                    (type_alerte, "2026-12-07", "2026-12-07T16:00"), self.types(previsions)
                )
            with self.subTest(champ=champ, heure="fin de fenêtre"):
                previsions = previsions_synthetiques()
                modifier_heure(previsions, "2026-12-10T14:00", **{champ: valeur})
                self.assertIn(type_alerte, [t for t, _, _ in self.types(previsions)])
                previsions = previsions_synthetiques()
                modifier_heure(previsions, "2026-12-10T15:00", **{champ: valeur})
                self.assertNotIn(type_alerte, [t for t, _, _ in self.types(previsions)])

    def test_temperature_instantanee_dans_la_fenetre(self):
        previsions = previsions_synthetiques()
        modifier_heure(previsions, "2026-12-07T14:00", temperature_c=-3)
        self.assertEqual(self.types(previsions), [])
        modifier_heure(previsions, "2026-12-07T15:00", temperature_c=-2)
        self.assertEqual(self.types(previsions), [("frost", "2026-12-07", "2026-12-07T15:00")])

    def test_seuils_gel_et_chaleur(self):
        cas = {-0.1: ["frost"], 0: [], 34.9: [], 35: ["heat"]}
        for temperature, attendus in cas.items():
            with self.subTest(temperature=temperature):
                previsions = previsions_synthetiques()
                modifier_heure(previsions, "2026-12-08T12:00", temperature_c=temperature)
                self.assertEqual([t for t, _, _ in self.types(previsions)], attendus)
        previsions = previsions_synthetiques()
        modifier_heure(previsions, "2026-12-08T12:00", temperature_c=36)
        chaleur = self.alertes(previsions)["items"][0]
        self.assertEqual(chaleur["label"], "Chaleur à surveiller")
        self.assertIn("seuil indicatif de surveillance", chaleur["threshold"])
        self.assertIn("pas une limite biologique", chaleur["threshold"])

    def test_orage_selon_le_code_entier_uniquement(self):
        for code in (95, 96, 99):
            with self.subTest(code=code):
                previsions = previsions_synthetiques()
                modifier_heure(previsions, "2026-12-08T12:00", code=code)
                alerte = self.alertes(previsions)["items"][0]
                self.assertEqual((alerte["type"], alerte["value"]), ("storm", code))
                self.assertEqual(alerte["period"], "De 11:00 à 12:00")
        for code in (94, 3):
            with self.subTest(code=code):
                previsions = previsions_synthetiques()
                ligne = modifier_heure(previsions, "2026-12-08T12:00", code=code)
                ligne["weather"]["category"] = "storm"
                self.assertEqual(self.types(previsions), [])
        previsions = previsions_synthetiques()
        modifier_heure(previsions, "2026-12-08T12:00", code=None)
        resultat = self.alertes(previsions)
        self.assertEqual(resultat["items"], [])
        self.assertEqual(resultat["status"], "incomplete")

    def test_une_alerte_par_type_et_par_jour(self):
        previsions = previsions_synthetiques()
        modifier_heure(previsions, "2026-12-08T10:00", wind_gusts_kmh=60)
        modifier_heure(previsions, "2026-12-08T15:00", wind_gusts_kmh=75)
        modifier_heure(previsions, "2026-12-09T15:00", wind_gusts_kmh=61)
        items = [a for a in self.alertes(previsions)["items"] if a["type"] == "gusts"]
        self.assertEqual(len(items), 2)
        self.assertEqual((items[0]["date"], items[0]["value"]), ("2026-12-08", 75))
        self.assertEqual(items[0]["time"], "2026-12-08T15:00")
        self.assertEqual(items[1]["date"], "2026-12-09")

    def test_forte_pluie_cumul_journalier(self):
        for seconde, attendu in ((9.9, []), (10, ["heavy_rain"])):
            with self.subTest(total=10 + seconde):
                previsions = previsions_synthetiques()
                modifier_heure(previsions, "2026-12-08T10:00", precipitation_mm=10)
                modifier_heure(previsions, "2026-12-08T11:00", precipitation_mm=seconde)
                self.assertEqual([t for t, _, _ in self.types(previsions)], attendu)

    def test_pluie_de_minuit_comptee_dans_la_veille(self):
        previsions = previsions_synthetiques()
        modifier_heure(previsions, "2026-12-08T23:00", precipitation_mm=10)
        modifier_heure(previsions, "2026-12-09T00:00", precipitation_mm=10)
        items = self.alertes(previsions)["items"]
        self.assertEqual([(a["type"], a["date"], a["value"]) for a in items],
                         [("heavy_rain", "2026-12-08", 20)])

    def test_pluie_incomplete_signalee(self):
        previsions = previsions_synthetiques()
        modifier_heure(previsions, "2026-12-09T05:00", precipitation_mm=None)
        resultat = self.alertes(previsions)
        self.assertEqual(resultat["status"], "incomplete")
        pluie = next(m for m in resultat["missing"] if m["variable"] == "heavy_rain")
        self.assertEqual(pluie["dates"], ["2026-12-09"])

    def test_reference_de_repli_et_indetermine(self):
        from .regles_apicoles import alertes_72h, heure_de_reference

        previsions = previsions_synthetiques(current=None)
        maintenant = datetime(2026, 12, 7, 13, 15, tzinfo=dt_timezone.utc)
        self.assertEqual(heure_de_reference(previsions, maintenant), datetime(2026, 12, 7, 14, 15))
        self.assertEqual(alertes_72h(previsions, maintenant)["reference_time"], "2026-12-07T14:15")

        previsions["timezone"] = "Fuseau/Inconnu"
        self.assertEqual(alertes_72h(previsions, maintenant)["status"], "undetermined")
        vide = previsions_synthetiques(heures=0)
        self.assertEqual(self.alertes(vide)["status"], "undetermined")

    # ----- B. Prévisions sur les trois prochains jours complets -----

    def trois_jours(self, previsions):
        from .regles_apicoles import previsions_3_jours

        return previsions_3_jours(previsions)

    def test_trois_jours_sans_favorable_declenche(self):
        resultat = self.trois_jours(previsions_synthetiques(temperature=5))
        self.assertEqual([j["date"] for j in resultat["days"]],
                         ["2026-12-08", "2026-12-09", "2026-12-10"])
        self.assertEqual({j["state"] for j in resultat["days"]}, {"sans_favorable"})
        self.assertEqual(resultat["status"], "triggered")
        self.assertEqual(resultat["label"], "Signalement")
        self.assertEqual(resultat["title"], "Prévisions sur les trois prochains jours complets")
        self.assertEqual(resultat["reported_days"], ["2026-12-08", "2026-12-09", "2026-12-10"])
        self.assertEqual(
            {j["label"] for j in resultat["days"]}, {"Aucun créneau favorable"}
        )
        self.assertIn("aucun créneau favorable", resultat["message"])

    def test_jour_j_exclu_et_limite_non_favorable(self):
        previsions = previsions_synthetiques(temperature=13)  # limite le jour
        modifier_heure(previsions, "2026-12-07T15:00", temperature_c=20)
        self.assertEqual(self.trois_jours(previsions)["status"], "triggered")

    def test_rien_a_signaler_si_chaque_journee_a_un_creneau_favorable(self):
        previsions = previsions_synthetiques(temperature=5)
        for jour in ("2026-12-08", "2026-12-09", "2026-12-10"):
            modifier_heure(previsions, f"{jour}T12:00", temperature_c=20)
        resultat = self.trois_jours(previsions)
        self.assertEqual(resultat["status"], "not_triggered")
        self.assertEqual(resultat["label"], "Rien à signaler")
        self.assertEqual({j["state"] for j in resultat["days"]}, {"avec_favorable"})
        self.assertEqual(
            {j["label"] for j in resultat["days"]}, {"Au moins un créneau favorable"}
        )
        self.assertEqual(resultat["reported_days"], [])
        self.assertIsNone(resultat["message"])

    def test_une_seule_journee_sans_creneau_favorable_est_signalee(self):
        previsions = previsions_synthetiques(temperature=5)
        modifier_heure(previsions, "2026-12-08T12:00", temperature_c=20)
        modifier_heure(previsions, "2026-12-10T12:00", temperature_c=20)
        resultat = self.trois_jours(previsions)
        self.assertEqual(
            [j["state"] for j in resultat["days"]],
            ["avec_favorable", "sans_favorable", "avec_favorable"],
        )
        self.assertEqual(resultat["status"], "triggered")
        self.assertEqual(resultat["label"], "Signalement")
        self.assertEqual(resultat["reported_days"], ["2026-12-09"])

        # Le signalement l'emporte aussi sur une autre journée incomplète.
        previsions["hourly"] = [
            l for l in previsions["hourly"] if l["time"] != "2026-12-10T03:00"
        ]
        resultat = self.trois_jours(previsions)
        self.assertEqual(resultat["days"][2]["state"], "avec_favorable")
        modifier_heure(previsions, "2026-12-10T12:00", temperature_c=5)
        resultat = self.trois_jours(previsions)
        self.assertEqual(resultat["days"][2]["state"], "incertain")
        self.assertEqual(resultat["status"], "triggered")
        self.assertEqual(resultat["reported_days"], ["2026-12-09"])

    def test_jour_incomplet_ou_indetermine_est_incertain(self):
        previsions = previsions_synthetiques(temperature=5)
        modifier_heure(previsions, "2026-12-08T12:00", temperature_c=20)
        modifier_heure(previsions, "2026-12-09T12:00", temperature_c=20)
        previsions["hourly"] = [
            l for l in previsions["hourly"] if l["time"] != "2026-12-10T03:00"
        ]
        resultat = self.trois_jours(previsions)
        self.assertEqual(resultat["days"][2]["state"], "incertain")
        self.assertEqual(resultat["days"][2]["label"], "Données incomplètes")
        self.assertEqual(resultat["days"][2]["slots"], 23)
        self.assertEqual(resultat["status"], "uncertain")
        self.assertEqual(resultat["label"], "Incertain")
        self.assertEqual(resultat["reported_days"], [])

        previsions = previsions_synthetiques(temperature=5, heures=3 * 24 + 24)
        previsions["hourly"] = previsions["hourly"][:-1]  # 10/12 23:00 sans T+1h
        self.assertEqual(self.trois_jours(previsions)["days"][2]["state"], "incertain")

    # ----- C. Zones à surveiller -----

    def test_zones_a_surveiller_donnees_enregistrees(self):
        from .regles_apicoles import zones_a_surveiller

        eleve = creer_zone("Zone élevée", risque=NiveauRisque.ELEVE)
        critique = creer_zone("Zone critique", risque=NiveauRisque.CRITIQUE)
        creer_zone("Zone moyenne", risque=NiveauRisque.MOYEN)
        creer_zone("Zone 30 jours", dateMesure=timezone.now() - timedelta(days=30))
        ancienne = creer_zone("Zone 31 jours", dateMesure=timezone.now() - timedelta(days=31))
        resultat = dict(zones_a_surveiller(Environnement.objects.order_by("idZone")))
        self.assertEqual(set(resultat), {eleve, critique, ancienne})
        self.assertIn("Relevé de plus de 30 jours (31 jours)", resultat[ancienne])

    # ----- Intégration : API, pages -----

    @patch("environnementapp.meteo_service.urlopen")
    def test_api_meteo_ajoute_les_blocs_sans_appel_supplementaire(self, urlopen_mock):
        from .test_meteo import mock_urlopen

        urlopen_mock.side_effect = mock_urlopen
        zone = creer_zone("Zone API")
        for nom in ("environnement:api_meteo_zone", "environnement_bo:api_meteo_zone"):
            with self.subTest(url=nom):
                payload = self.client.get(reverse(nom, kwargs={"pk": zone.pk})).json()
                self.assertEqual(payload["status"], "available")
                self.assertIn("hourly", payload)
                self.assertEqual(
                    payload["flight_conditions"]["title"],
                    "Conditions météo favorables au vol, estimation indicative",
                )
                self.assertEqual(payload["weather_alerts_72h"]["reference_time"], "2026-11-21T04:00")
                self.assertIn(payload["forecast_3_days"]["status"], {"uncertain", "undetermined"})
        self.assertEqual(urlopen_mock.call_count, 1)

    @patch("environnementapp.meteo_service.urlopen")
    def test_page_alertes_sans_appel_reseau(self, urlopen_mock):
        critique = creer_zone("Zone critique", risque=NiveauRisque.CRITIQUE)
        calme = creer_zone("Zone calme")
        response = self.client.get(reverse("environnement:alertes"))
        self.assertEqual(response.status_code, 200)
        urlopen_mock.assert_not_called()
        self.assertTemplateUsed(response, "frontoffice/environnementapp/alertes.html")
        for texte in (
            "Zones avec alerte (72 h)", "Zones à surveiller", "Météo indisponible",
            "Alertes météo des 72 prochaines heures",
            "Prévisions sur les trois prochains jours complets",
            "Zones à surveiller (données enregistrées)",
            "js/meteo/meteo_alertes.js",
        ):
            self.assertContains(response, texte)
        self.assertContains(response, f'data-zone-a-surveiller="{critique.pk}"')
        self.assertNotContains(response, f'data-zone-a-surveiller="{calme.pk}"')
        self.assertContains(response, f'data-zone-row="{calme.pk}"', count=2)
        self.assertNotContains(response, "ss-alert-block")

    @patch("environnementapp.meteo_service.urlopen")
    def test_page_alertes_presente_chacune_des_trois_journees(self, urlopen_mock):
        creer_zone("Zone calme")
        response = self.client.get(reverse("environnement:alertes"))
        urlopen_mock.assert_not_called()
        for texte in (
            "<th>Demain</th>", "<th>Après-demain</th>", "<th>Dans 3 jours</th>",
            "<th>Synthèse</th>", 'data-cell="jour-1"', 'data-cell="jour-2"',
            'data-cell="jour-3"', "une seule journée sans créneau favorable suffit",
        ):
            self.assertContains(response, texte)
        self.assertNotContains(response, "trois-jours-detail")
        # Hypothèse des 24 créneaux documentée, sans prétention d'universalité.
        self.assertContains(response, "Africa/Tunis, sans changement d")
        self.assertContains(response, escape("serait classée « Données incomplètes »"))

    def test_liste_bouton_alertes_et_zones_a_surveiller(self):
        creer_zone("Zone calme")
        response = self.client.get(reverse("environnement:liste"))
        self.assertContains(response, f'href="{reverse("environnement:alertes")}"')
        self.assertNotContains(response, "data-zones-a-surveiller")

        creer_zone("Zone critique", risque=NiveauRisque.CRITIQUE)
        response = self.client.get(reverse("environnement:liste"))
        self.assertContains(response, "1 zone à surveiller")
        creer_zone("Zone ancienne", dateMesure=timezone.now() - timedelta(days=31))
        response = self.client.get(reverse("environnement:liste"))
        self.assertContains(response, "2 zones à surveiller")

    @patch("environnementapp.meteo_service.urlopen")
    def test_pages_meteo_affichent_les_blocs_5_12_et_5_13(self, urlopen_mock):
        zone = creer_zone("Zone météo")
        for url in (
            reverse("environnement:meteo"),
            reverse("environnement_bo:meteo_detail", kwargs={"pk": zone.pk}),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                for marqueur in (
                    "data-flight-panel", "data-alerts-body", "data-three-days-body",
                    "data-regles-activite", "Conditions météo favorables au vol, estimation indicative",
                    "Alertes météo des 72 prochaines heures",
                    "Prévisions sur les trois prochains jours complets",
                ):
                    self.assertContains(response, marqueur)
                self.assertContains(response, escape("ne garantit pas l'activité réelle des abeilles"))
        urlopen_mock.assert_not_called()


class IntegriteAutresModulesTest(TestCase):
    """Vérifie que les autres modules et routes restent 100% fonctionnels."""

    def setUp(self):
        self.client = Client()

    def test_accueil_accessible(self):
        response = self.client.get(reverse("accueil"))
        self.assertEqual(response.status_code, 200)

    def test_espace_accessible(self):
        response = self.client.get(reverse("espace"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("environnement:liste"))
        self.assertContains(response, 'href="/environnements/"')

    def test_dashboard_accessible(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)


def creer_zone(nom, veg=TypeVegetation.PRAIRIE, risque=NiveauRisque.FAIBLE, **kw):
    valeurs = dict(
        nomZone=nom, latitude=36.8, longitude=10.2, typeVegetation=veg, surface=2.0,
        temperature=20.0, humidite=50.0, precipitation=0.0, vitesseVent=10.0,
        niveauFloraison=NiveauFloraison.MOYENNE, niveauRisque=risque,
        dateMesure=timezone.now() - timedelta(hours=1),
    )
    valeurs.update(kw)
    return Environnement.objects.create(**valeurs)


@override_settings(DEBUG=True)
class EnvironnementRechercheFiltresTest(TestCase):
    """Recherche, filtres avancés et tris de la liste des environnements."""

    def setUp(self):
        maintenant = timezone.now()
        self.za = creer_zone("Forêt des Cèdres", TypeVegetation.FORET, NiveauRisque.FAIBLE,
                             dateMesure=maintenant - timedelta(days=5), surface=1.0)
        self.zb = creer_zone("Prairie des Abeilles", TypeVegetation.PRAIRIE, NiveauRisque.MOYEN,
                             dateMesure=maintenant - timedelta(days=2), surface=2.0)
        self.zc = creer_zone("Maquis du Soleil", TypeVegetation.MAQUIS, NiveauRisque.ELEVE,
                             dateMesure=maintenant - timedelta(hours=1), surface=3.0)

    def test_formulaire_conserve_les_filtres_et_limite_les_tris_essentiels(self):
        form = RechercheEnvironnementForm()
        self.assertTrue({
            "q", "type_vegetation", "niveau_floraison", "niveau_risque",
            *RechercheEnvironnementForm.FILTRES_AVANCES,
        }.issubset(form.fields))
        self.assertEqual(
            [value for value, _ in form.fields["tri"].choices],
            ["date_desc", "date_asc", "nom_asc", "surface_asc", "surface_desc",
             "risque_asc", "risque_desc", "floraison_desc"],
        )

    def test_sans_critere_tout_est_retourne_trie_par_date_decroissante(self):
        self.assertEqual(list(filtrer_environnements({})), [self.zc, self.zb, self.za])
        self.assertEqual(list(filtrer_environnements(None)), [self.zc, self.zb, self.za])

    def test_recherche_par_nom(self):
        self.assertEqual(list(filtrer_environnements({"q": "Cèdres"})), [self.za])
        self.assertEqual(list(filtrer_environnements({"q": "prairie"})), [self.zb])
        self.assertEqual(filtrer_environnements({"q": "Inexistant"}).count(), 0)

    def test_filtre_vegetation(self):
        self.assertEqual(list(filtrer_environnements({"type_vegetation": TypeVegetation.FORET})), [self.za])

    def test_filtre_risque(self):
        self.assertEqual(list(filtrer_environnements({"niveau_risque": NiveauRisque.ELEVE})), [self.zc])

    def test_filtre_floraison(self):
        self.zb.niveauFloraison = NiveauFloraison.ABONDANTE
        self.zb.save(update_fields=["niveauFloraison"])
        self.assertEqual(
            list(filtrer_environnements({"niveau_floraison": NiveauFloraison.ABONDANTE})),
            [self.zb],
        )

    def test_filtres_avances_individuels_et_combines(self):
        date_mesure = timezone.now() - timedelta(days=100)
        zone = creer_zone(
            "Cèdre avancé",
            TypeVegetation.FORET,
            NiveauRisque.CRITIQUE,
            surface=8.5,
            temperature=-3.2,
            humidite=35.5,
            precipitation=4.3,
            vitesseVent=14.2,
            niveauFloraison=NiveauFloraison.ABSENTE,
            dateMesure=date_mesure,
        )
        filtres_individuels = [
            {"surface_min": 8.5, "surface_max": 8.5},
            {"temperature_min": -3.2, "temperature_max": -3.2},
            {"humidite_min": 35.5, "humidite_max": 35.5},
            {"precipitation_min": 4.3, "precipitation_max": 4.3},
            {"vitesseVent_min": 14.2, "vitesseVent_max": 14.2},
            {
                "date_debut": date_mesure.date(),
                "date_fin": date_mesure.date(),
            },
        ]
        for filtres in filtres_individuels:
            with self.subTest(filtres=filtres):
                self.assertEqual(list(filtrer_environnements(filtres)), [zone])

        filtres_combines = {
            "q": "Cèdre",
            "type_vegetation": TypeVegetation.FORET,
            "niveau_floraison": NiveauFloraison.ABSENTE,
            "niveau_risque": NiveauRisque.CRITIQUE,
            "surface_min": 8.5,
            "temperature_max": -3.2,
            "humidite_min": 35.5,
            "precipitation_min": 4.3,
            "vitesseVent_max": 14.2,
            "date_debut": date_mesure.date(),
            "date_fin": date_mesure.date(),
        }
        self.assertEqual(list(filtrer_environnements(filtres_combines)), [zone])

    def test_chaque_tri_essentiel(self):
        tris_attendus = {
            "date_desc": [self.zc, self.zb, self.za],
            "date_asc": [self.za, self.zb, self.zc],
            "nom_asc": [self.za, self.zc, self.zb],
            "surface_asc": [self.za, self.zb, self.zc],
            "surface_desc": [self.zc, self.zb, self.za],
            "risque_asc": [self.za, self.zb, self.zc],
            "risque_desc": [self.zc, self.zb, self.za],
            # Même floraison partout : départage par date décroissante.
            "floraison_desc": [self.zc, self.zb, self.za],
        }
        for tri, attendus in tris_attendus.items():
            with self.subTest(tri=tri):
                self.assertEqual(list(filtrer_environnements({"tri": tri})), attendus)

    def test_filtres_combines(self):
        res = filtrer_environnements({"q": "des", "type_vegetation": TypeVegetation.PRAIRIE,
                                      "niveau_risque": NiveauRisque.MOYEN})
        self.assertEqual(list(res), [self.zb])
        res = filtrer_environnements({"q": "des", "niveau_risque": NiveauRisque.ELEVE})
        self.assertEqual(res.count(), 0)

    def test_vue_bo_recherche_et_filtres(self):
        response = self.client.get(reverse("environnement_bo:liste"), {"q": "Cèdres", "type_vegetation": "Foret"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Forêt des Cèdres")
        self.assertNotContains(response, "Prairie des Abeilles")

    def test_vue_fo_recherche_et_filtres(self):
        response = self.client.get(reverse("environnement:liste"), {"niveau_risque": "Moyen"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Prairie des Abeilles")
        self.assertNotContains(response, "Maquis du Soleil")

    def test_vue_fo_filtre_invalide_ne_plante_pas(self):
        response = self.client.get(reverse("environnement:liste"), {"type_vegetation": "N'importe quoi"})
        self.assertEqual(response.status_code, 200)

    def test_pages_exposent_les_filtres_et_ouvrent_les_filtres_avances_actifs(self):
        for nom in ("environnement:liste", "environnement_bo:liste"):
            response = self.client.get(reverse(nom), {"surface_min": "0"})
            html = response.content.decode()
            self.assertEqual(response.status_code, 200)
            for champ in (
                "niveau_floraison",
                "niveau_risque",
                "surface_min",
                "temperature_min",
                "humidite_min",
                "precipitation_min",
                "vitesseVent_min",
                "date_debut",
                "name=\"tri\"",
            ):
                self.assertIn(champ, html)
            self.assertIn('<details class="env-advanced" open>', html)

    def test_vues_frontoffice_et_backoffice_combinent_les_filtres(self):
        date_mesure = timezone.now() - timedelta(days=100)
        zone = creer_zone(
            "Cèdre filtré",
            TypeVegetation.FORET,
            NiveauRisque.CRITIQUE,
            surface=8.5,
            temperature=-3.2,
            humidite=35.5,
            precipitation=4.3,
            vitesseVent=14.2,
            niveauFloraison=NiveauFloraison.ABSENTE,
            dateMesure=date_mesure,
        )
        params = {
            "q": "Cèdre",
            "type_vegetation": TypeVegetation.FORET,
            "niveau_floraison": NiveauFloraison.ABSENTE,
            "niveau_risque": NiveauRisque.CRITIQUE,
            "surface_min": "8.5",
            "temperature_max": "-3.2",
            "humidite_min": "35.5",
            "precipitation_min": "4.3",
            "vitesseVent_max": "14.2",
            "date_debut": date_mesure.date().isoformat(),
            "date_fin": date_mesure.date().isoformat(),
        }
        for route in ("environnement:liste", "environnement_bo:liste"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route), params)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, zone.nomZone)
                self.assertNotContains(response, "Forêt des Cèdres")


@override_settings(DEBUG=True)
class EnvironnementExportCSVTest(TestCase):
    """L'export CSV doit contenir toutes les lignes filtrées, pas seulement la page affichée."""

    URL = "environnement_bo:export_csv"

    def lignes(self, response):
        texte = response.content.decode("utf-8-sig")
        return [l for l in texte.split("\r\n") if l]

    def test_base_vide_en_tete_seul(self):
        response = self.client.get(reverse(self.URL))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.lignes(response)), 1)
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        self.assertIn("attachment", response["Content-Disposition"])

    def test_export_toutes_les_lignes_au_dela_d_une_page(self):
        for n in range(25):  # PAR_PAGE = 10 -> 3 pages
            creer_zone(f"Zone {n:02d}")
        lignes = self.lignes(self.client.get(reverse(self.URL), {"page": "2"}))
        self.assertEqual(len(lignes), 1 + 25)

    def test_export_respecte_les_filtres(self):
        for n in range(12):
            creer_zone(f"Verger {n}", TypeVegetation.VERGER, NiveauRisque.ELEVE)
        for n in range(5):
            creer_zone(f"Foret {n}", TypeVegetation.FORET, NiveauRisque.FAIBLE)
        r = self.client.get(reverse(self.URL), {"type_vegetation": "Verger", "niveau_risque": "Eleve"})
        self.assertEqual(len(self.lignes(r)), 1 + 12)
        r = self.client.get(reverse(self.URL), {"q": "foret"})
        self.assertEqual(len(self.lignes(r)), 1 + 5)
        r = self.client.get(reverse(self.URL), {"q": "zzz"})
        self.assertEqual(len(self.lignes(r)), 1)

    def test_export_respecte_filtres_avances_combines_sur_toutes_les_pages(self):
        date_mesure = timezone.now() - timedelta(days=100)
        attendues = [
            creer_zone(
                f"Cèdre {n}",
                TypeVegetation.FORET,
                NiveauRisque.CRITIQUE,
                surface=8.5,
                temperature=-3.2,
                humidite=35.5,
                precipitation=4.3,
                vitesseVent=14.2,
                niveauFloraison=NiveauFloraison.ABSENTE,
                dateMesure=date_mesure,
            )
            for n in range(12)
        ]
        creer_zone(
            "Cèdre exclu",
            TypeVegetation.FORET,
            NiveauRisque.FAIBLE,
            surface=8.5,
            temperature=-3.2,
            humidite=35.5,
            precipitation=4.3,
            vitesseVent=14.2,
            niveauFloraison=NiveauFloraison.ABSENTE,
            dateMesure=date_mesure,
        )
        params = {
            "q": "Cèdre",
            "type_vegetation": TypeVegetation.FORET,
            "niveau_floraison": NiveauFloraison.ABSENTE,
            "niveau_risque": NiveauRisque.CRITIQUE,
            "surface_min": "8.5",
            "surface_max": "8.5",
            "temperature_min": "-3.2",
            "temperature_max": "-3.2",
            "humidite_min": "35.5",
            "humidite_max": "35.5",
            "precipitation_min": "4.3",
            "precipitation_max": "4.3",
            "vitesseVent_min": "14.2",
            "vitesseVent_max": "14.2",
            "date_debut": date_mesure.date().isoformat(),
            "date_fin": date_mesure.date().isoformat(),
            "page": "2",
        }

        response = self.client.get(reverse(self.URL), params)
        lignes = self.lignes(response)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(lignes), 1 + len(attendues))
        for zone in attendues:
            self.assertTrue(any(f";{zone.nomZone};" in ligne for ligne in lignes[1:]))

    def test_pagination_conserve_les_filtres_et_ignore_le_numero_de_page_dans_les_params(self):
        for n in range(25):
            creer_zone(f"Prairie {n:02d}", TypeVegetation.PRAIRIE)

        response = self.client.get(
            reverse("environnement_bo:liste"),
            {"type_vegetation": TypeVegetation.PRAIRIE, "page": "2"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page"].number, 2)
        self.assertEqual(
            response.context["params"],
            f"type_vegetation={TypeVegetation.PRAIRIE}",
        )
        self.assertRegex(
            response.content.decode(),
            r'href="\?type_vegetation=Prairie(?:&amp;|&)page=1"',
        )

    def test_export_avec_formulaire_complet_vide_comme_le_navigateur(self):
        creer_zone("Zone é")
        r = self.client.get(reverse(self.URL) + "?q=&type_vegetation=&niveau_risque=")
        self.assertEqual(len(self.lignes(r)), 2)

    def test_contenu_des_colonnes(self):
        z = creer_zone("Rucher é;test", TypeVegetation.VERGER, NiveauRisque.ELEVE, scoreQualite=0.0)
        lignes = self.lignes(self.client.get(reverse(self.URL)))
        self.assertEqual(
            lignes[0],
            "ID;Nom de la zone;Type de végétation;Surface (ha);Latitude;Longitude;"
            "Température (°C);Humidité (%);Précipitations (mm);Vitesse vent (km/h);"
            "Niveau floraison;Date mesure;Niveau risque;Score qualité",
        )
        ligne = lignes[1]
        self.assertTrue(ligne.startswith(f"{z.idZone};"))
        self.assertIn('"Rucher é;test"', ligne)   # le point-virgule est bien protégé
        self.assertIn(";Verger;", ligne)
        self.assertIn(";Élevé;0.0", ligne)        # un score de 0 n'est plus affiché vide


@override_settings(DEBUG=True)
class EnvironnementStatistiquesTest(TestCase):
    """Calculs et affichage des statistiques filtrées du Backoffice."""

    def setUp(self):
        self.jour_un = timezone.make_aware(datetime(2026, 1, 10, 10, 0))
        self.jour_deux = timezone.make_aware(datetime(2026, 1, 11, 10, 0))
        self.zone_foret = creer_zone(
            "Forêt statistique",
            TypeVegetation.FORET,
            NiveauRisque.FAIBLE,
            surface=1.0,
            temperature=20.0,
            humidite=40.0,
            precipitation=0.0,
            niveauFloraison=NiveauFloraison.ABSENTE,
            dateMesure=self.jour_un,
        )
        self.zone_prairie = creer_zone(
            "Prairie statistique",
            TypeVegetation.PRAIRIE,
            NiveauRisque.MOYEN,
            surface=3.0,
            temperature=30.0,
            humidite=60.0,
            precipitation=4.0,
            niveauFloraison=NiveauFloraison.FAIBLE,
            dateMesure=self.jour_un + timedelta(hours=2),
        )
        self.zone_verger = creer_zone(
            "Verger statistique",
            TypeVegetation.VERGER,
            NiveauRisque.ELEVE,
            surface=6.0,
            temperature=10.0,
            humidite=80.0,
            precipitation=2.0,
            niveauFloraison=NiveauFloraison.ABONDANTE,
            dateMesure=self.jour_deux,
        )

    def test_formulaire_valide_les_cinq_filtres_et_l_intervalle(self):
        form = StatistiquesEnvironnementForm(data={
            "type_vegetation": TypeVegetation.FORET,
            "niveau_floraison": NiveauFloraison.ABSENTE,
            "niveau_risque": NiveauRisque.FAIBLE,
            "date_debut": "2026-01-10",
            "date_fin": "2026-01-11",
        })
        self.assertTrue(form.is_valid(), form.errors)

        intervalle_inverse = StatistiquesEnvironnementForm(data={
            "date_debut": "2026-01-11",
            "date_fin": "2026-01-10",
        })
        self.assertFalse(intervalle_inverse.is_valid())
        self.assertIn("date_fin", intervalle_inverse.errors)

    def test_kpi_et_repartitions_sont_calcules_depuis_les_zones(self):
        stats, graphiques = calculer_statistiques_environnement()

        self.assertEqual(stats, {
            "total": 3,
            "surface_totale": 10.0,
            "temperature_moyenne": 20.0,
            "humidite_moyenne": 60.0,
            "precipitation_moyenne": 2.0,
            "types_vegetation": 3,
            "releve_le_plus_ancien": date(2026, 1, 10),
            "releve_le_plus_recent": date(2026, 1, 11),
        })
        self.assertEqual(graphiques["floraison"]["surfaces"], [1.0, 3.0, 0, 6.0])
        self.assertEqual(graphiques["vegetation"]["data"], [1, 1, 0, 1, 0, 0])
        self.assertEqual(
            graphiques["floraison"]["labels"],
            [label for _, label in NiveauFloraison.choices],
        )
        self.assertEqual(graphiques["floraison"]["data"], [1, 1, 0, 1])
        self.assertEqual(
            graphiques["risque"]["labels"],
            [label for _, label in NiveauRisque.choices],
        )
        self.assertEqual(graphiques["risque"]["data"], [1, 1, 1, 0])

    def test_le_graphique_evolution_trompeur_est_remplace_par_l_anciennete(self):
        _, graphiques = calculer_statistiques_environnement()

        self.assertNotIn("evolution", graphiques)
        self.assertEqual(
            graphiques["anciennete"]["labels"],
            ["7 jours ou moins", "8 à 30 jours", "Plus de 30 jours"],
        )
        # Les trois relevés datent de janvier 2026 : plus de 30 jours.
        self.assertEqual(graphiques["anciennete"]["data"], [0, 0, 3])

    def test_filtres_statistiques_individuels(self):
        cas = [
            ({"type_vegetation": TypeVegetation.FORET}, 1),
            ({"niveau_floraison": NiveauFloraison.FAIBLE}, 1),
            ({"niveau_risque": NiveauRisque.MOYEN}, 1),
            ({"date_debut": self.jour_deux.date()}, 1),
            ({"date_fin": self.jour_un.date()}, 2),
        ]
        for filtres, total_attendu in cas:
            with self.subTest(filtres=filtres):
                stats, _ = calculer_statistiques_environnement(filtres)
                self.assertEqual(stats["total"], total_attendu)

    def test_filtres_combines_actualisent_tous_les_kpi_et_graphiques(self):
        filtres = {
            "type_vegetation": TypeVegetation.FORET,
            "niveau_floraison": NiveauFloraison.ABSENTE,
            "niveau_risque": NiveauRisque.FAIBLE,
            "date_debut": self.jour_un.date(),
            "date_fin": self.jour_un.date(),
        }
        stats, graphiques = calculer_statistiques_environnement(filtres)

        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["surface_totale"], 1.0)
        self.assertEqual(stats["temperature_moyenne"], 20.0)
        self.assertEqual(stats["humidite_moyenne"], 40.0)
        self.assertEqual(stats["precipitation_moyenne"], 0.0)
        self.assertEqual(stats["types_vegetation"], 1)
        self.assertEqual(graphiques["vegetation"]["data"], [1, 0, 0, 0, 0, 0])
        self.assertEqual(graphiques["floraison"]["data"], [1, 0, 0, 0])
        self.assertEqual(graphiques["risque"]["data"], [1, 0, 0, 0])
        self.assertEqual(graphiques["anciennete"]["data"], [0, 0, 1])

    def test_vue_affiche_six_kpi_quatre_graphiques_et_onglet_actif(self):
        response = self.client.get(reverse("environnement_bo:statistiques"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "backoffice/environnementapp/statistiques.html",
        )
        html = response.content.decode()
        self.assertEqual(html.count('<div class="kpi">'), 6)
        self.assertEqual(html.count('class="panel env-stat-chart"'), 4)
        self.assertEqual(html.count("<canvas "), 4)
        self.assertContains(
            response,
            'aria-current="page"',
        )
        self.assertContains(response, "Statistiques")

    def test_vue_conserve_les_filtres_et_affiche_l_anciennete_et_la_periode(self):
        response = self.client.get(
            reverse("environnement_bo:statistiques"),
            {
                "type_vegetation": TypeVegetation.FORET,
                "date_debut": "2026-01-10",
                "date_fin": "2026-01-10",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["stats"]["total"], 1)
        self.assertEqual(
            response.context["form"]["type_vegetation"].value(),
            TypeVegetation.FORET,
        )
        self.assertContains(response, 'id="chart-anciennete"')
        self.assertNotContains(response, "chart-evolution")
        self.assertContains(response, "10/01/2026 au 10/01/2026")
        self.assertContains(response, "Température moyenne des derniers relevés")
        self.assertEqual(response.content.decode().count("<canvas "), 4)

    def test_base_vide_affiche_six_kpi_quatre_emplacements_et_aucune_moyenne_fausse(self):
        Environnement.objects.all().delete()
        stats, graphiques = calculer_statistiques_environnement()
        response = self.client.get(reverse("environnement_bo:statistiques"))

        self.assertEqual(stats["total"], 0)
        self.assertIsNone(stats["surface_totale"])
        self.assertIsNone(stats["temperature_moyenne"])
        self.assertIsNone(stats["humidite_moyenne"])
        self.assertIsNone(stats["precipitation_moyenne"])
        self.assertIsNone(stats["releve_le_plus_ancien"])
        self.assertEqual(graphiques["anciennete"]["data"], [0, 0, 0])
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertEqual(html.count('<div class="kpi">'), 6)
        self.assertEqual(html.count('class="panel env-stat-chart"'), 4)
        self.assertIn("Aucune zone ne correspond", html)
        self.assertNotIn("{{ stats.", html)
        self.assertNotIn("{% else", html)
        self.assertNotIn("{% endif", html)