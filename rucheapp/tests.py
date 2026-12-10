from datetime import date, timedelta
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.urls import reverse
from environnementapp.models import Environnement
from pypdf import PdfReader

from .capacite import CAPACITES_REFERENCE_PAR_TYPE, calculer_capacite_occupation
from .forms import PredictionRucheForm, RucheForm
from .ml.training import FEATURE_COLUMNS
from .models import ActionHistorique, EtatPredit, HistoriqueRuche, Ruche, TypeRuche


class RucheZoneForeignKeyTests(TestCase):
    def setUp(self):
        self.zone = Environnement.objects.create(
            nomZone="Zone test",
            latitude=36.8,
            longitude=10.2,
            surface=12,
            temperature=24,
            humidite=55,
        )

    def donnees_formulaire(self, id_zone):
        return {
            "code_ruche": "ZONE-001",
            "type_ruche": TypeRuche.DADANT,
            "race_abeilles": "Buckfast",
            "date_installation": date.today().isoformat(),
            "presence_reine": "on",
            "nombre_abeilles": 25_000,
            "etat_predit": EtatPredit.BON,
            "user": "",
            "idZone": id_zone,
        }

    def test_formulaire_propose_uniquement_les_zones_existantes(self):
        formulaire = RucheForm()

        self.assertEqual(formulaire.fields["idZone"].widget.input_type, "select")
        self.assertEqual(list(formulaire.fields["idZone"].queryset), [self.zone])
        self.assertIn(
            f"ID {self.zone.pk} — {self.zone.nomZone}",
            [libelle for _, libelle in formulaire.fields["idZone"].choices],
        )

    def test_page_ajout_affiche_la_liste_deroulante_des_zones(self):
        response = self.client.get(reverse("ruches:ajouter"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'select name="idZone"', html=False)
        self.assertContains(response, f'value="{self.zone.pk}"', html=False)
        self.assertContains(response, f"ID {self.zone.pk} — {self.zone.nomZone}")

    def test_formulaire_enregistre_la_zone_comme_cle_etrangere(self):
        formulaire = RucheForm(data=self.donnees_formulaire(str(self.zone.pk)))

        self.assertTrue(formulaire.is_valid(), formulaire.errors)
        ruche = formulaire.save()
        self.assertEqual(ruche.idZone, self.zone)
        self.assertEqual(ruche.idZone_id, self.zone.pk)

    def test_formulaire_refuse_un_identifiant_de_zone_inexistant(self):
        formulaire = RucheForm(data=self.donnees_formulaire("999999"))

        self.assertFalse(formulaire.is_valid())
        self.assertIn("idZone", formulaire.errors)

    def test_zone_rattachee_ne_peut_pas_etre_supprimee(self):
        Ruche.objects.create(
            code_ruche="ZONE-002",
            type_ruche=TypeRuche.DADANT,
            race_abeilles="Buckfast",
            date_installation=date.today(),
            presence_reine=True,
            nombre_abeilles=25_000,
            etat_predit=EtatPredit.BON,
            idZone=self.zone,
        )

        with self.assertRaises(ProtectedError):
            self.zone.delete()


class CapaciteRucheMetierTests(TestCase):
    def setUp(self):
        self.ruche = Ruche(
            code_ruche="CAP-001",
            type_ruche=TypeRuche.DADANT,
            race_abeilles="Buckfast",
            date_installation=date.today(),
            presence_reine=True,
            nombre_abeilles=30_000,
            etat_predit=EtatPredit.BON,
        )

    def test_tous_les_types_du_formulaire_possedent_un_seuil_operationnel(self):
        self.assertEqual(CAPACITES_REFERENCE_PAR_TYPE[TypeRuche.DADANT], 50_000)
        self.assertEqual(CAPACITES_REFERENCE_PAR_TYPE[TypeRuche.LANGSTROTH], 50_000)
        self.assertEqual(CAPACITES_REFERENCE_PAR_TYPE[TypeRuche.WARRE], 40_000)
        self.assertEqual(CAPACITES_REFERENCE_PAR_TYPE[TypeRuche.KENYANE], 30_000)
        self.assertEqual(CAPACITES_REFERENCE_PAR_TYPE[TypeRuche.TRADITIONNELLE], 30_000)
        self.assertEqual(CAPACITES_REFERENCE_PAR_TYPE[TypeRuche.AUTRE], 50_000)

    def test_regles_metier_couvrent_tous_les_seuils(self):
        cas = (
            (24_999, "Faiblement occupée", "is-low"),
            (25_000, "Occupation normale", "is-normal"),
            (39_999, "Occupation normale", "is-normal"),
            (40_000, "Presque pleine", "is-warning"),
            (49_999, "Presque pleine", "is-warning"),
            (50_000, "Capacité atteinte", "is-danger"),
            (50_001, "Capacité dépassée", "is-danger"),
        )

        for population, etat, classe_etat in cas:
            with self.subTest(population=population):
                self.ruche.nombre_abeilles = population
                resultat = calculer_capacite_occupation(self.ruche)
                self.assertEqual(resultat["etat"], etat)
                self.assertEqual(resultat["classe_etat"], classe_etat)

    def test_capacite_restante_ne_devient_jamais_negative(self):
        self.ruche.nombre_abeilles = 75_000
        resultat = calculer_capacite_occupation(self.ruche)

        self.assertEqual(resultat["capacite_restante"], 0)
        self.assertEqual(resultat["taux_occupation"], 150.0)
        self.assertTrue(resultat["avertissement"])

    def test_type_sans_reference_ne_declenche_aucune_division(self):
        self.ruche.type_ruche = "ModeleInconnu"
        resultat = calculer_capacite_occupation(self.ruche)

        self.assertFalse(resultat["disponible"])
        self.assertIsNone(resultat["taux_occupation"])
        self.assertIsNone(resultat["capacite_restante"])
        self.assertEqual(resultat["etat"], "Capacité non renseignée")


@override_settings(ROOT_URLCONF="rucheapp.test_urls")
class RucheCrudTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ruche = Ruche.objects.create(
            code_ruche="R-001",
            type_ruche="Dadant",
            race_abeilles="Buckfast",
            date_installation=date(2025, 5, 10),
            presence_reine=True,
            nombre_abeilles=45_000,
            etat_predit=EtatPredit.BON,
        )

    def test_liste_affiche_la_ruche(self):
        response = self.client.get(reverse("ruches:liste"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "R-001")
        self.assertContains(response, "Gestion des ruches")
        self.assertContains(response, "rch-state-bon")
        self.assertNotContains(response, "rch-kpis")
        self.assertNotContains(
            response,
            "Les actions ouvrent le détail, la modification ou la suppression.",
        )

    def test_couleurs_reine_et_etats_du_tableau(self):
        Ruche.objects.create(
            code_ruche="R-ROUGE",
            type_ruche="Dadant",
            race_abeilles="Italienne",
            date_installation=date.today(),
            presence_reine=False,
            nombre_abeilles=12_000,
            etat_predit=EtatPredit.RISQUE_ELEVE,
        )
        Ruche.objects.create(
            code_ruche="R-JAUNE",
            type_ruche="Warre",
            race_abeilles="Noire",
            date_installation=date.today(),
            presence_reine=True,
            nombre_abeilles=18_000,
            etat_predit=EtatPredit.A_SURVEILLER,
        )
        response = self.client.get(reverse("ruches:liste"))
        self.assertContains(response, "rch-state-risque")
        self.assertContains(response, "rch-state-surveillance")
        self.assertContains(response, 'badge is-bad', html=False)

    def test_recherche_et_filtre(self):
        response = self.client.get(reverse("ruches:liste"), {"q": "Buck", "etat": EtatPredit.BON})
        self.assertContains(response, "R-001")

        response = self.client.get(reverse("ruches:liste"), {"q": "introuvable"})
        self.assertNotContains(response, "R-001")

    def test_filtres_et_tris_fonctionnent_dans_le_front_et_le_back(self):
        Ruche.objects.create(
            code_ruche="R-002",
            type_ruche="Warre",
            race_abeilles="Noire",
            date_installation=date(2025, 6, 15),
            presence_reine=False,
            nombre_abeilles=20_000,
            etat_predit=EtatPredit.RISQUE_ELEVE,
        )
        Ruche.objects.create(
            code_ruche="R-003",
            type_ruche="Langstroth",
            race_abeilles="Italienne",
            date_installation=date(2025, 7, 20),
            presence_reine=True,
            nombre_abeilles=30_000,
            etat_predit=EtatPredit.A_SURVEILLER,
        )

        for route in ("ruches:liste", "ruches_front:liste"):
            par_type = self.client.get(reverse(route), {"type": "Warre"})
            self.assertContains(par_type, "R-002")
            self.assertNotContains(par_type, "R-001")
            self.assertEqual(par_type.context["filtres"]["type"], "Warre")

            par_etat = self.client.get(reverse(route), {"etat": EtatPredit.A_SURVEILLER})
            self.assertContains(par_etat, "R-003")
            self.assertNotContains(par_etat, "R-002")
            self.assertEqual(par_etat.context["filtres"]["etat"], EtatPredit.A_SURVEILLER)

            tries = self.client.get(reverse(route), {"tri": "population"})
            codes = [ruche.code_ruche for ruche in tries.context["ruches"]]
            self.assertEqual(codes, ["R-002", "R-003", "R-001"])

            filtre_combine = self.client.get(
                reverse(route),
                {"q": "Ital", "type": "Langstroth", "etat": EtatPredit.A_SURVEILLER},
            )
            self.assertContains(filtre_combine, "R-003")
            self.assertNotContains(filtre_combine, "R-001")

    def test_parametres_de_filtre_invalides_sont_ignores(self):
        for route in ("ruches:liste", "ruches_front:liste"):
            response = self.client.get(
                reverse(route),
                {"type": "inconnu", "etat": "inconnu", "tri": "inconnu"},
            )
            self.assertContains(response, "R-001")
            self.assertEqual(response.context["filtres"]["type"], "")
            self.assertEqual(response.context["filtres"]["etat"], "")
            self.assertEqual(response.context["filtres"]["tri"], "code")

    def test_detail_affiche_les_informations(self):
        response = self.client.get(reverse("ruches:detail", args=[self.ruche.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "45000", html=False)

    def test_creation_normalise_le_code(self):
        response = self.client.post(
            reverse("ruches:ajouter"),
            {
                "code_ruche": "r-002",
                "type_ruche": "Warre",
                "race_abeilles": "Noire",
                "date_installation": date.today().isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 30_000,
                "etat_predit": EtatPredit.A_SURVEILLER,
                "user": "",
                "idZone": "",
            },
        )
        self.assertRedirects(response, reverse("ruches:liste"))
        self.assertTrue(Ruche.objects.filter(code_ruche="R-002").exists())
        historique = HistoriqueRuche.objects.get(code_ruche="R-002")
        self.assertEqual(historique.action, ActionHistorique.AJOUT)
        self.assertEqual(historique.donnees["nombre_abeilles"], 30_000)

    def test_modification(self):
        response = self.client.post(
            reverse("ruches:modifier", args=[self.ruche.pk]),
            {
                "code_ruche": "R-001",
                "type_ruche": "Langstroth",
                "race_abeilles": "Buckfast",
                "date_installation": self.ruche.date_installation.isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 50_000,
                "etat_predit": EtatPredit.BON,
                "user": "",
                "idZone": "",
            },
        )
        self.assertRedirects(response, reverse("ruches:liste"))
        self.ruche.refresh_from_db()
        self.assertEqual(self.ruche.type_ruche, "Langstroth")
        historique = HistoriqueRuche.objects.get(
            code_ruche="R-001",
            action=ActionHistorique.MODIFICATION,
        )
        self.assertIn("type_ruche", historique.changements)
        self.assertEqual(historique.changements["type_ruche"]["avant"], "Dadant")
        self.assertEqual(historique.changements["type_ruche"]["apres"], "Langstroth")

    def test_code_ruche_est_verrouille_pendant_la_modification(self):
        formulaire = RucheForm(instance=self.ruche)
        self.assertTrue(formulaire.fields["code_ruche"].disabled)

        response = self.client.post(
            reverse("ruches:modifier", args=[self.ruche.pk]),
            {
                "code_ruche": "R-CODE-CHANGE",
                "type_ruche": "Dadant",
                "race_abeilles": "Buckfast",
                "date_installation": self.ruche.date_installation.isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 45_000,
                "etat_predit": EtatPredit.BON,
                "user": "",
                "idZone": "",
            },
        )
        self.assertRedirects(response, reverse("ruches:liste"))
        self.ruche.refresh_from_db()
        self.assertEqual(self.ruche.code_ruche, "R-001")

    def test_suppression_exige_un_post(self):
        response = self.client.get(reverse("ruches:supprimer", args=[self.ruche.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Ruche.objects.filter(pk=self.ruche.pk).exists())

        response = self.client.post(reverse("ruches:supprimer", args=[self.ruche.pk]))
        self.assertRedirects(response, reverse("ruches:liste"))
        self.assertFalse(Ruche.objects.filter(pk=self.ruche.pk).exists())
        historique = HistoriqueRuche.objects.get(
            code_ruche="R-001",
            action=ActionHistorique.SUPPRESSION,
        )
        self.assertIsNone(historique.ruche)
        self.assertEqual(historique.donnees["race_abeilles"], "Buckfast")

    def test_modification_sans_changement_ne_cree_pas_historique(self):
        response = self.client.post(
            reverse("ruches:modifier", args=[self.ruche.pk]),
            {
                "code_ruche": "R-001",
                "type_ruche": "Dadant",
                "race_abeilles": "Buckfast",
                "date_installation": self.ruche.date_installation.isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 45_000,
                "etat_predit": EtatPredit.BON,
                "user": "",
                "idZone": "",
            },
        )
        self.assertRedirects(response, reverse("ruches:liste"))
        self.assertFalse(HistoriqueRuche.objects.exists())

    def test_page_historique_filtre_par_ruche_et_action(self):
        HistoriqueRuche.enregistrer(
            self.ruche,
            ActionHistorique.AJOUT,
            apres=self.ruche.valeurs_historiques(),
            auteur="Apiculteur test",
        )
        response = self.client.get(
            reverse("ruches:historique"),
            {"q": "R-001", "action": ActionHistorique.AJOUT},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "R-001")
        self.assertContains(response, "Apiculteur test")
        self.assertContains(response, "La ruche a été ajoutée")
        self.assertContains(response, "data-ruches-filters", html=False)
        self.assertContains(response, "data-ruches-filter", html=False)

    def test_suppression_d_une_entree_historique_exige_un_post(self):
        entree = HistoriqueRuche.enregistrer(
            self.ruche,
            ActionHistorique.AJOUT,
            apres=self.ruche.valeurs_historiques(),
        )
        url = reverse("ruches:supprimer_historique", args=[entree.pk])

        confirmation = self.client.get(url)
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Supprimer cette entrée")
        self.assertTrue(HistoriqueRuche.objects.filter(pk=entree.pk).exists())

        suppression = self.client.post(url)
        self.assertRedirects(suppression, reverse("ruches:historique"))
        self.assertFalse(HistoriqueRuche.objects.filter(pk=entree.pk).exists())

    def test_statistiques_affichent_les_indicateurs(self):
        response = self.client.get(reverse("ruches:statistiques"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Statistiques")
        self.assertEqual(response.context["stats"]["total"], 1)
        self.assertEqual(response.context["stats"]["nb_bon"], 1)

    def test_page_prediction_affiche_le_quatrieme_onglet_et_les_champs(self):
        response = self.client.get(reverse("ruches:prediction"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "rucheapp/prediction.html")
        self.assertContains(response, "Prédiction IA")
        self.assertContains(response, 'class="rch-ai-class-grid"', html=False)
        self.assertContains(response, "Situation estimée stable")
        self.assertContains(response, 'name="type_ruche"', html=False)
        self.assertContains(response, 'name="race_abeilles"', html=False)
        self.assertContains(response, 'name="date_installation"', html=False)
        self.assertContains(response, 'name="presence_reine"', html=False)
        self.assertContains(response, 'name="nombre_abeilles"', html=False)
        self.assertNotContains(response, 'name="etat_predit"', html=False)
        self.assertNotContains(response, "Aide à la décision")

    def test_prediction_utilise_le_pipeline_exporte(self):
        response = self.client.post(
            reverse("ruches:prediction"),
            {
                "type_ruche": TypeRuche.DADANT,
                "race_abeilles": "Buckfast",
                "date_installation": date(2025, 5, 10).isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 35_000,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(response.context["resultat_prediction"]["etat"], EtatPredit.values)
        self.assertContains(response, "État prédit")
        self.assertContains(response, 'class="rch-confidence-ring"', html=False)
        self.assertContains(response, 'class="rch-probability-track"', count=3, html=False)
        self.assertContains(response, "Répartition des probabilités")
        self.assertNotContains(response, "<progress", html=False)

    def test_etat_predit_n_est_pas_une_variable_d_entree(self):
        self.assertNotIn("etat_predit", FEATURE_COLUMNS)
        self.assertNotIn("etat_ruche", FEATURE_COLUMNS)

    def test_formulaire_utilise_des_listes_de_choix(self):
        response = self.client.get(reverse("ruches:ajouter"))
        self.assertContains(response, '<select name="type_ruche"', html=False)
        self.assertContains(response, '<select name="race_abeilles"', html=False)
        self.assertContains(response, 'id="rch-validation-rules"', html=False)

    def test_frontoffice_liste_les_ruches_en_cartes(self):
        response = self.client.get(reverse("ruches_front:liste"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "R-001")
        self.assertContains(response, "Dadant")
        self.assertContains(response, 'class="rf-grid"', html=False)
        self.assertContains(response, "Voir les détails")
        self.assertContains(response, "rf-photo-dadant")
        self.assertContains(response, "Ruches affichées")
        self.assertNotContains(response, "data-hive-stage", html=False)
        self.assertContains(
            response,
            reverse("ruches_front:qr", args=[self.ruche.pk]),
        )
        self.assertContains(response, 'class="rf-scan-grid"', html=False)

    def test_qr_frontoffice_affiche_telecharge_et_pointe_vers_le_detail(self):
        with patch("rucheapp.views.adresse_ipv4_locale", return_value="192.168.1.25"):
            page_qr = self.client.get(
                reverse("ruches_front:qr", args=[self.ruche.pk]),
                HTTP_HOST="localhost:8000",
            )
        self.assertEqual(page_qr.status_code, 200)
        self.assertContains(page_qr, "Code QR de R-001")
        self.assertContains(page_qr, "Télécharger")
        self.assertContains(page_qr, "Enregistrer le QR code (PNG)")
        self.assertContains(page_qr, "Imprimer")
        self.assertContains(page_qr, "Générer une étiquette QR")
        self.assertNotContains(page_qr, "<dt>Type</dt>", html=False)
        self.assertNotContains(page_qr, "<dt>Population</dt>", html=False)
        self.assertEqual(
            page_qr.context["qr_target_url"],
            f"http://192.168.1.25:8000{reverse('ruches_front:scan_detail_token', args=[self.ruche.qr_token])}",
        )

        fiche_scan_stable = self.client.get(
            reverse("ruches_front:scan_detail_token", args=[self.ruche.qr_token])
        )
        self.assertEqual(fiche_scan_stable.status_code, 200)
        self.assertContains(fiche_scan_stable, "R-001")

        # L'ancien lien numerique reste valide pour les QR deja imprimes.
        fiche_scan = self.client.get(reverse("ruches_front:scan_detail", args=[self.ruche.pk]))
        self.assertEqual(fiche_scan.status_code, 200)
        self.assertContains(fiche_scan, "Informations de la ruche")
        self.assertContains(fiche_scan, "R-001")
        self.assertContains(fiche_scan, "Buckfast")
        self.assertContains(fiche_scan, "45000 abeilles")
        self.assertNotContains(fiche_scan, 'class="front-header"', html=False)
        self.assertNotContains(fiche_scan, 'class="front-footer"', html=False)

        with patch("rucheapp.views.adresse_ipv4_locale", return_value="192.168.1.25"):
            image_qr = self.client.get(
                reverse("ruches_front:qr_image", args=[self.ruche.pk]),
                HTTP_HOST="localhost:8000",
            )
        self.assertEqual(image_qr.status_code, 200)
        self.assertEqual(image_qr["Content-Type"], "image/png")
        self.assertTrue(image_qr.content.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn("inline", image_qr["Content-Disposition"])

        telechargement = self.client.get(
            reverse("ruches_front:qr_image", args=[self.ruche.pk]),
            {"download": "1"},
        )
        self.assertIn("attachment", telechargement["Content-Disposition"])
        self.assertIn("QR-R-001.png", telechargement["Content-Disposition"])

    @override_settings(BEEFLOW_QR_BASE_URL="https://ruches.beeflow.example")
    def test_qr_utilise_le_domaine_public_configure(self):
        page_qr = self.client.get(reverse("ruches_front:qr", args=[self.ruche.pk]))
        self.assertEqual(
            page_qr.context["qr_target_url"],
            "https://ruches.beeflow.example"
            + reverse("ruches_front:scan_detail_token", args=[self.ruche.qr_token]),
        )

    def test_frontoffice_kpis_suivent_les_etats_reels(self):
        Ruche.objects.create(
            code_ruche="R-RISQUE",
            type_ruche="Langstroth",
            race_abeilles="Italienne",
            date_installation=date.today(),
            presence_reine=True,
            nombre_abeilles=12_000,
            etat_predit=EtatPredit.RISQUE_ELEVE,
        )
        Ruche.objects.create(
            code_ruche="R-SURVEILLANCE",
            type_ruche="Warre",
            race_abeilles="Noire",
            date_installation=date.today(),
            presence_reine=True,
            nombre_abeilles=10_000,
            etat_predit=EtatPredit.A_SURVEILLER,
        )
        response = self.client.get(reverse("ruches_front:liste"))
        self.assertEqual(response.context["nb_bon"], 1)
        self.assertEqual(response.context["nb_surveillance"], 1)
        self.assertEqual(response.context["nb_risque"], 1)
        self.assertContains(response, "Risque élevé")

    def test_frontoffice_detail_est_une_page_complete(self):
        response = self.client.get(reverse("ruches_front:detail", args=[self.ruche.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "rucheapp/catalogue_detail.html")
        self.assertContains(response, "Détail de la colonie")
        self.assertContains(response, "R-001")
        self.assertContains(response, "45000")
        self.assertContains(response, "rf-photo-dadant")
        self.assertContains(response, "data-hive-3d")

    def test_export_pdf_par_type_et_par_etat(self):
        for regroupement in ("type", "etat"):
            response = self.client.get(
                reverse("ruches:exporter_pdf"),
                {"regroupement": regroupement},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertIn(f"ruches_par_{regroupement}", response["Content-Disposition"])
            self.assertTrue(response.content.startswith(b"%PDF"))
            lecteur = PdfReader(BytesIO(response.content))
            texte = "\n".join(page.extract_text() or "" for page in lecteur.pages)
            self.assertIn("BeeFlow", texte)
            self.assertIn("R-001", texte)


class RucheFormTests(TestCase):
    def test_refuse_une_date_future(self):
        form = RucheForm(
            data={
                "code_ruche": "R-100",
                "type_ruche": "Dadant",
                "race_abeilles": "Buckfast",
                "date_installation": (date.today() + timedelta(days=1)).isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 20_000,
                "etat_predit": EtatPredit.BON,
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("date_installation", form.errors)

    def test_refuse_un_code_invalide(self):
        form = RucheForm(
            data={
                "code_ruche": "Ruche 100",
                "type_ruche": "Dadant",
                "race_abeilles": "Buckfast",
                "date_installation": date.today().isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 20_000,
                "etat_predit": EtatPredit.BON,
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("code_ruche", form.errors)

    def test_population_estimee_est_limitee_a_une_plage_apicole_coherente(self):
        for population in (0, 100_001):
            with self.subTest(population=population):
                form = RucheForm(
                    data={
                        "code_ruche": f"R-{population}",
                        "type_ruche": TypeRuche.DADANT,
                        "race_abeilles": "Buckfast",
                        "date_installation": date.today().isoformat(),
                        "presence_reine": "on",
                        "nombre_abeilles": population,
                        "etat_predit": EtatPredit.BON,
                    }
                )
                self.assertFalse(form.is_valid())
                self.assertIn("nombre_abeilles", form.errors)

    def test_population_estimee_explique_qu_il_ne_s_agit_pas_des_cadres(self):
        form = RucheForm()

        self.assertEqual(form.fields["nombre_abeilles"].label, "Population estimée d'abeilles")
        self.assertIn("pas le nombre de cadres", form.fields["nombre_abeilles"].help_text)
        self.assertEqual(form.fields["nombre_abeilles"].widget.attrs["min"], 1)
        self.assertEqual(form.fields["nombre_abeilles"].widget.attrs["max"], 100_000)

    def test_formulaire_prediction_refuse_une_date_future(self):
        form = PredictionRucheForm(
            data={
                "type_ruche": TypeRuche.DADANT,
                "race_abeilles": "Buckfast",
                "date_installation": (date.today() + timedelta(days=1)).isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 30_000,
            }
        )

        self.assertFalse(form.is_valid())
        self.assertIn("date_installation", form.errors)


@override_settings(ROOT_URLCONF="BeeFlow.urls")
class RucheFrontCreateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.apiculteur = get_user_model().objects.create_user(
            username="api-front",
            email="api-front@beeflow.test",
            password="TestBeeFlow123!",
            sexe="femme",
            date_naissance=date(1990, 1, 1),
            role="apiculteur",
            telephone="+21612345678",
        )
        cls.autre_apiculteur = get_user_model().objects.create_user(
            username="autre-api",
            email="autre-api@beeflow.test",
            password="TestBeeFlow123!",
            sexe="homme",
            date_naissance=date(1991, 2, 2),
            role="apiculteur",
            telephone="+21687654321",
        )

    def setUp(self):
        self.client.force_login(self.apiculteur)

    def creer_ruche(self, code="FRONT-OWN", utilisateur=None):
        return Ruche.objects.create(
            code_ruche=code,
            type_ruche="Dadant",
            race_abeilles="Buckfast",
            date_installation=date.today(),
            presence_reine=True,
            nombre_abeilles=32_000,
            etat_predit=EtatPredit.BON,
            user=utilisateur or self.apiculteur,
        )

    def test_catalogue_affiche_mon_espace_et_le_bouton_ajouter(self):
        response = self.client.get(reverse("ruches_front:liste"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("espace"))
        self.assertContains(response, "Mon espace")
        self.assertContains(response, reverse("ruches_front:ajouter"))
        self.assertContains(response, "Ajouter une ruche")

    def test_formulaire_front_reprend_le_style_back_sans_choix_utilisateur(self):
        response = self.client.get(reverse("ruches_front:ajouter"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "css/ruche.css")
        self.assertContains(response, reverse("espace"))
        self.assertNotContains(response, 'name="user"', html=False)

    def test_ajout_front_apparait_dans_le_crud_back(self):
        response = self.client.post(
            reverse("ruches_front:ajouter"),
            {
                "code_ruche": "FRONT-001",
                "type_ruche": "Dadant",
                "race_abeilles": "Buckfast",
                "date_installation": date.today().isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 32_000,
                "etat_predit": EtatPredit.BON,
                "idZone": "",
                "user": 999999,
            },
        )
        self.assertRedirects(response, reverse("ruches_front:liste"))

        ruche = Ruche.objects.get(code_ruche="FRONT-001")
        self.assertEqual(ruche.user, self.apiculteur)

        tableau_crud = self.client.get(reverse("ruches:liste"))
        self.assertEqual(tableau_crud.status_code, 200)
        self.assertContains(tableau_crud, "FRONT-001")

    def test_catalogue_affiche_les_icones_modifier_et_supprimer_sur_toutes_les_ruches(self):
        ruche = self.creer_ruche()
        ruche_autre = self.creer_ruche("FRONT-AUTRE", self.autre_apiculteur)

        response = self.client.get(reverse("ruches_front:liste"))
        self.assertContains(response, reverse("ruches_front:modifier", args=[ruche.pk]))
        self.assertContains(response, reverse("ruches_front:supprimer", args=[ruche.pk]))
        self.assertContains(response, reverse("ruches_front:modifier", args=[ruche_autre.pk]))
        self.assertContains(response, reverse("ruches_front:supprimer", args=[ruche_autre.pk]))
        self.assertNotContains(response, "<span>Modifier</span>", html=False)
        self.assertNotContains(response, "<span>Supprimer</span>", html=False)
        self.assertContains(response, '<span class="sr-only">Modifier</span>', html=False)
        self.assertContains(response, '<span class="sr-only">Supprimer</span>', html=False)

    def test_detail_propose_la_page_independante_de_capacite(self):
        ruche = self.creer_ruche()
        url_capacite = reverse("ruches_front:capacite", args=[ruche.pk])

        detail = self.client.get(reverse("ruches_front:detail", args=[ruche.pk]))
        self.assertContains(detail, url_capacite)
        self.assertContains(detail, "Capacité")

        page_capacite = self.client.get(url_capacite)
        self.assertEqual(page_capacite.status_code, 200)
        self.assertTemplateUsed(page_capacite, "ruches/capacite.html")
        self.assertContains(page_capacite, "Suivi de l'occupation")
        self.assertContains(page_capacite, "Population actuelle")
        self.assertContains(page_capacite, "32000")
        self.assertContains(page_capacite, "50000")
        self.assertContains(page_capacite, "18000")
        self.assertContains(page_capacite, "64")
        self.assertContains(page_capacite, "Seuil de population estimé")
        self.assertContains(page_capacite, "Marge avant le seuil")
        self.assertNotContains(page_capacite, "places estimées")
        self.assertContains(page_capacite, "Occupation normale")
        self.assertContains(page_capacite, "Retour aux détails")
        self.assertContains(
            page_capacite,
            reverse("ruches_front:detail", args=[ruche.pk]),
        )

    @patch("rucheapp.views.generer_fiche_intelligente")
    def test_detail_genere_une_fiche_intelligente_avec_groq(self, generer):
        ruche = self.creer_ruche()
        generer.return_value = (
            "Portrait de la ruche\nColonie Dadant stable.\n\n"
            "Points d'attention\nSurveiller la population.\n\n"
            "Recommandations\nEffectuer une observation régulière."
        )
        url_fiche = reverse("ruches_front:fiche_intelligente", args=[ruche.pk])

        detail = self.client.get(reverse("ruches_front:detail", args=[ruche.pk]))
        self.assertContains(detail, url_fiche)
        self.assertContains(detail, "Fiche IA")
        self.assertContains(detail, "rucheapp/css/catalogue_detail.css")

        fiche_vide = self.client.get(url_fiche)
        self.assertEqual(fiche_vide.status_code, 200)
        self.assertTemplateUsed(fiche_vide, "rucheapp/fiche_intelligente.html")
        self.assertContains(fiche_vide, "Fiche prête à être générée")
        generer.assert_not_called()

        fiche_generee = self.client.post(url_fiche)
        self.assertEqual(fiche_generee.status_code, 200)
        self.assertTemplateUsed(fiche_generee, "rucheapp/fiche_intelligente.html")
        self.assertContains(fiche_generee, "Portrait de la ruche")
        self.assertContains(fiche_generee, "Générée avec LangChain et ChatGroq")
        self.assertContains(fiche_generee, 'class="rfi-section ', count=3, html=False)
        generer.assert_called_once_with(ruche)

    def test_page_capacite_fonctionne_aussi_pour_le_type_autre(self):
        ruche = self.creer_ruche()
        ruche.type_ruche = TypeRuche.AUTRE
        ruche.save(update_fields=["type_ruche"])

        response = self.client.get(reverse("ruches_front:capacite", args=[ruche.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "50000")
        self.assertContains(response, "18000")
        self.assertEqual(response.context["capacite"]["taux_occupation"], 64.0)
        self.assertNotContains(response, "Capacité non renseignée")

    def test_modification_front_met_a_jour_le_tableau_du_dashboard(self):
        ruche = self.creer_ruche()
        response = self.client.post(
            reverse("ruches_front:modifier", args=[ruche.pk]),
            {
                "code_ruche": "CODE-FORGE",
                "type_ruche": "Langstroth",
                "race_abeilles": "Italienne",
                "date_installation": date.today().isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 52_000,
                "etat_predit": EtatPredit.A_SURVEILLER,
                "idZone": "",
                "user": self.autre_apiculteur.pk,
            },
        )
        self.assertRedirects(response, reverse("ruches_front:liste"))

        ruche.refresh_from_db()
        self.assertEqual(ruche.code_ruche, "FRONT-OWN")
        self.assertEqual(ruche.type_ruche, "Langstroth")
        self.assertEqual(ruche.nombre_abeilles, 52_000)
        self.assertEqual(ruche.user, self.apiculteur)

        tableau_crud = self.client.get(reverse("ruches:liste"))
        self.assertContains(tableau_crud, "FRONT-OWN")
        self.assertContains(tableau_crud, "Langstroth")
        self.assertContains(tableau_crud, "52000")

    def test_suppression_front_retire_la_ruche_du_dashboard(self):
        ruche = self.creer_ruche()
        confirmation = self.client.get(
            reverse("ruches_front:supprimer", args=[ruche.pk])
        )
        self.assertEqual(confirmation.status_code, 200)
        self.assertContains(confirmation, "Supprimer définitivement")

        response = self.client.post(
            reverse("ruches_front:supprimer", args=[ruche.pk])
        )
        self.assertRedirects(response, reverse("ruches_front:liste"))
        self.assertFalse(Ruche.objects.filter(pk=ruche.pk).exists())

        tableau_crud = self.client.get(reverse("ruches:liste"))
        self.assertNotContains(tableau_crud, "FRONT-OWN")
        self.assertTrue(
            HistoriqueRuche.objects.filter(
                code_ruche="FRONT-OWN",
                action=ActionHistorique.SUPPRESSION,
                ruche__isnull=True,
            ).exists()
        )

    def test_un_apiculteur_peut_modifier_et_supprimer_les_autres_ruches(self):
        ruche_a_modifier = self.creer_ruche("FRONT-AUTRE", self.autre_apiculteur)
        modification = self.client.post(
            reverse("ruches_front:modifier", args=[ruche_a_modifier.pk]),
            {
                "code_ruche": "CODE-FORGE",
                "type_ruche": "Warre",
                "race_abeilles": "Noire",
                "date_installation": date.today().isoformat(),
                "presence_reine": "on",
                "nombre_abeilles": 41_000,
                "etat_predit": EtatPredit.A_SURVEILLER,
                "idZone": "",
            },
        )
        self.assertRedirects(modification, reverse("ruches_front:liste"))
        ruche_a_modifier.refresh_from_db()
        self.assertEqual(ruche_a_modifier.type_ruche, "Warre")
        self.assertEqual(ruche_a_modifier.user, self.autre_apiculteur)

        ruche_a_supprimer = self.creer_ruche("FRONT-SUPPR", self.autre_apiculteur)
        suppression = self.client.post(
            reverse("ruches_front:supprimer", args=[ruche_a_supprimer.pk])
        )
        self.assertRedirects(suppression, reverse("ruches_front:liste"))
        self.assertFalse(Ruche.objects.filter(pk=ruche_a_supprimer.pk).exists())
