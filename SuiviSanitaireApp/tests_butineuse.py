"""
Tests de Butineuse, l'abeille assistante.
    python manage.py test SuiviSanitaireApp.tests_butineuse
"""
import io
import shutil
import tempfile
from datetime import date, timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from rucheapp.models import Ruche

from .ia import butineuse, moteur
from .ia.generateur import SENSIBILITE
from .models import AnalyseIA, SuiviSanitaire

MEDIA_TEST = tempfile.mkdtemp(prefix="beeflow_butineuse_")


def _photo():
    tampon = io.BytesIO()
    Image.new("RGB", (160, 280), (200, 150, 60)).save(tampon, format="PNG")
    return SimpleUploadedFile("abeille.png", tampon.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=MEDIA_TEST)
class ButineuseTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TEST, ignore_errors=True)

    def setUp(self):
        if not moteur.modele2_disponible():
            self.skipTest("modèle 2 non installé")
        self.ruche = Ruche.objects.create(code_ruche="B-001", type_ruche="Dadant", race_abeilles="Apis mellifera",
                                          date_installation=date.today() - timedelta(days=500),
                                          presence_reine=True, nombre_abeilles=35000)
        self.url = reverse("suivi_sanitaire:butineuse")

    def dire(self, message):
        r = self.client.post(self.url, {"message": message})
        self.assertEqual(r.status_code, 200)
        return r.json()

    def test_accueil_et_menu(self):
        r = self.client.get(self.url).json()
        self.assertIn("Butineuse", r["messages"][0])
        self.assertEqual(len(r["boutons"]), 4)

    def test_questions_sur_les_maladies_viennent_de_l_atlas(self):
        r = self.dire("Comment traiter la nosémose ?")
        self.assertIn("Que faire contre nosémose", r["messages"][0])
        self.assertTrue(any("microscope" in m for m in r["messages"]))      # texte de l'atlas
        r = self.dire("c'est quoi le couvain plâtré")
        self.assertIn("Couvain plâtré", r["messages"][0])

    def test_ruches_a_surveiller(self):
        SuiviSanitaire.objects.create(ruche=self.ruche, date_suivi=date.today() - timedelta(days=20),
                                      etat_sante="Critique", niveau_risque="Eleve",
                                      date_prochain_controle=date.today() - timedelta(days=4))
        r = self.dire("Quelles ruches surveiller ?")
        texte = " ".join(r["messages"])
        self.assertIn("B-001", texte)
        self.assertIn("retard de 4 jours", texte)
        self.assertIn("dernier risque Élevé", texte)

    def test_diagnostic_guide_complet_loque_americaine(self):
        self.dire("ma ruche B-001 va mal")
        self.dire("photo:passer")
        signes = {"opercules_perces", "larves_filantes", "odeur_anormale", "couvain_mosaique", "larves_tordues"}
        for _ in range(butineuse.QUESTIONS_MAX):
            etat = self.client.session["butineuse"]["etat"]
            if not etat:
                break
            r = self.dire("rep:oui" if etat["question"] in signes else "rep:non")
        analyse = AnalyseIA.objects.get()
        self.assertEqual(analyse.ruche, self.ruche)
        self.assertEqual(analyse.maladie_predite, "loque-americaine")
        self.assertTrue(any("Créer le suivi" == l["label"] for l in r["liens"]))

    def test_questionnement_trouve_chaque_maladie(self):
        """Apiculteur simulé : répond « oui » aux signes typiques (sensibilité >= 0,5) de chaque maladie."""
        from .views_butineuse import StockageTemporaire

        justes = 0
        for maladie in SENSIBILITE:
            session = {}
            butineuse.repondre("diagnostic B-001", session, StockageTemporaire())
            butineuse.repondre("photo:passer", session, StockageTemporaire())
            while session.get("etat"):
                q = session["etat"]["question"]
                r = butineuse.repondre("rep:oui" if SENSIBILITE[maladie].get(q, 0) >= 0.5 else "rep:non",
                                       session, StockageTemporaire())
            justes += r["barres"][0]["label"] == butineuse._nom(maladie)
        self.assertGreaterEqual(justes, 8)          # 9 situations (8 maladies + aucune)

    def test_photo_pendant_le_diagnostic(self):
        resultat = {"statut": "analysee", "proba_varroa": 0.97, "seuil": 0.63, "varroa": True, "carte": None,
                    "message": "Varroa probablement présent sur l'abeille."}
        self.dire("diagnostic B-001")
        with mock.patch.object(moteur, "analyser_photo", return_value=resultat):
            r = self.client.post(self.url, {"photo": _photo()}).json()
            self.assertIn("97", r["messages"][0])
            etat = self.client.session["butineuse"]["etat"]
            self.assertEqual(etat["proba_varroa"], 0.97)
            self.assertTrue(etat["photo_tmp"])
            for _ in range(butineuse.QUESTIONS_MAX):
                if not self.client.session["butineuse"]["etat"]:
                    break
                self.dire("rep:non")
        analyse = AnalyseIA.objects.get()
        self.assertAlmostEqual(analyse.caracteristiques["proba_varroa"], 0.97, places=5)
        self.assertTrue(analyse.photo.name)

    def test_annuler(self):
        self.dire("diagnostic B-001")
        r = self.dire("annuler")
        self.assertIn("annulé", r["messages"][0])
        self.assertIsNone(self.client.session["butineuse"]["etat"])

    def test_widget_present_sur_les_pages_du_module(self):
        self.assertContains(self.client.get(reverse("suivi_sanitaire:liste")), 'id="butineuse"')
        self.assertContains(self.client.get(reverse("suivi_sanitaire:diagnostic_ia")), 'id="butineuse"')
