"""Tests de la traduction (FR / EN / AR) du Suivi sanitaire."""
from django.test import TestCase
from django.utils import translation

from .maladies import anatomie_pour, evolution_pour, fiche_par_slug, nom_affiche, nom_canonique, trouver_maladie


class TraductionTests(TestCase):
    def test_fiche_traduite_mais_nom_francais_garde(self):
        with translation.override("en"):
            fiche = fiche_par_slug("loque-americaine")
        self.assertEqual(fiche["nom"], "American foulbrood")
        self.assertEqual(fiche["nom_fr"], "Loque américaine")
        self.assertTrue(fiche["symptomes"][0].startswith("Sunken"))

    def test_nom_saisi_en_anglais_ou_arabe_enregistre_en_francais(self):
        self.assertEqual(nom_canonique("American foulbrood"), "Loque américaine")
        self.assertEqual(nom_canonique("تعفن الحضنة الأمريكي"), "Loque américaine")
        self.assertEqual(nom_canonique("Maladie inconnue"), "Maladie inconnue")
        self.assertEqual(trouver_maladie("Small hive beetle")["slug"], "petit-coleoptere")

    def test_nom_affiche_dans_la_langue_active(self):
        with translation.override("ar"):
            self.assertEqual(nom_affiche("Varroase"), "داء الفاروا")
            self.assertEqual(nom_affiche("varroa sur 3 cadres"), "varroa sur 3 cadres")

    def test_anatomie_et_evolution_traduites(self):
        with translation.override("en"):
            self.assertEqual(anatomie_pour("varroase")["parties"]["ailes"]["nom"], "Wings")
            self.assertEqual(evolution_pour("varroase")["etapes"][-1]["titre"], "Collapse")
            self.assertEqual(evolution_pour("varroase")["cible"], "couvain")

    def test_pages_atlas_en_arabe(self):
        self.client.cookies["ss_langue"] = "ar"
        r = self.client.get("/suivis/maladies/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "تعفن الحضنة الأمريكي")
