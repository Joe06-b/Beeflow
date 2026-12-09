"""Tests des fonctionnalités avancées (fichier ajouté : tests.py d'origine n'est pas modifié)."""
import json
import tempfile
import unittest
from decimal import Decimal
from io import BytesIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse
from PIL import Image

try:  # tant que les 2 lignes d'activation ne sont pas ajoutées, ces tests sont ignorés (projet inchangé)
    reverse("produits_front:galerie_3d")
except NoReverseMatch:
    raise unittest.SkipTest("Fonctionnalités avancées non activées : voir ProduitApp/INSTALLATION_IA_3D.md")

from . import services_inference  # noqa: E402
from .models import Produit  # noqa: E402
from .models_3d import FicheProduit3D, StatutFiche  # noqa: E402
from .services_config3d import config_initiale, nettoyer_config  # noqa: E402
from .services_fiche import contraste, generer_proposition  # noqa: E402
from .services_inspection import construire_rapport, qualite_image  # noqa: E402


class BaseTest(TestCase):
    def setUp(self):
        self.p1 = Produit.objects.create(categorie_produit="miel", origine_florale="Thym", quantite="2.00", unite="kg", volume_stockage="0.004", prix="35.00", etat="disponible")
        self.p2 = Produit.objects.create(categorie_produit="pollen", origine_florale="Fleurs sauvages", quantite="0.00", unite="g", volume_stockage="0", prix="12.00", etat="rupture_stock")


def image_bytes(taille=(320, 240), couleur=None, fmt="JPEG"):
    if couleur is None:  # image texturée (contraste et netteté suffisants)
        im = Image.effect_noise(taille, 60).convert("RGB")
    else:
        im = Image.new("RGB", taille, couleur)
    buf = BytesIO()
    im.save(buf, fmt)
    return buf.getvalue()


def payload(action="brouillon", produit=None, fiche=None, config=None):
    p = {"categorie_produit": "miel", "origine_florale": "Thym", "quantite": "2.00", "unite": "kg", "prix": "35.00", "etat": "disponible"}
    p.update(produit or {})
    f = {"nom_commercial": "Miel de Thym"}
    f.update(fiche or {})
    return {"payload": json.dumps({"action": action, "produit": p, "fiche": f, "config": config or {}})}


class Config3DTests(BaseTest):
    def test_valeurs_invalides_rejetees_ou_bornees(self):
        cfg = nettoyer_config({"packaging": {"type": "<script>", "hauteur": 99, "transparence": "abc"},
                               "couleurs": {"principale": "red", "texte": "#a1b2c3"},
                               "etiquette": {"nom": "X" * 500 + "\x00", "afficher_prix": "oui"},
                               "inconnu": {"a": 1}})
        self.assertEqual(cfg["packaging"]["type"], "pot_classique")
        self.assertEqual(cfg["packaging"]["hauteur"], 1.4)
        self.assertEqual(cfg["packaging"]["transparence"], 0.85)
        self.assertEqual(cfg["couleurs"]["principale"], "#E9B949")
        self.assertEqual(cfg["couleurs"]["texte"], "#A1B2C3")
        self.assertEqual(len(cfg["etiquette"]["nom"]), 60)
        self.assertTrue(cfg["etiquette"]["afficher_prix"])
        self.assertNotIn("inconnu", cfg)

    def test_prereglage_par_categorie(self):
        self.assertEqual(config_initiale(self.p2)["packaging"]["contenu"], "pollen")


class GenerationFicheTests(BaseTest):
    def test_proposition_sans_invention(self):
        prop = generer_proposition(self.p1, 0)
        self.assertIn("Thym", prop["textes"]["nom_commercial"])
        texte = json.dumps([prop["textes"], prop["config"]], ensure_ascii=False).lower()
        for interdit in ("bio", "certifi", "guérit", "santé", "calorie", "2026", "lot "):
            self.assertNotIn(interdit, texte)

    def test_origine_absente_non_inventee(self):
        p = Produit.objects.create(categorie_produit="cire", quantite="1", unite="kg", volume_stockage="0.002", prix="9", etat="disponible")
        prop = generer_proposition(p, 0)
        self.assertNotIn("origine florale indiquée", prop["textes"]["description_marketing"].lower())
        self.assertTrue(any("origine florale" in s.lower() for s in prop["suggestions"]))

    def test_regeneration_variee_et_contraste(self):
        a, b = generer_proposition(self.p1, 1), generer_proposition(self.p1, 2)
        self.assertNotEqual(a["config"]["couleurs"], b["config"]["couleurs"])
        for prop in (a, b):
            c = prop["config"]["couleurs"]
            self.assertGreaterEqual(contraste(c["etiquette"], c["texte"]), 4.5)

    def test_endpoint_generer(self):
        r = self.client.post(reverse("produits_front:studio_generer", args=[self.p1.pk]), data=json.dumps({"variante": 3}), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertFalse(FicheProduit3D.objects.exists())  # une proposition n'enregistre rien

    def test_endpoint_generer_get_refuse(self):
        self.assertEqual(self.client.get(reverse("produits_front:studio_generer", args=[self.p1.pk])).status_code, 405)


class StudioTests(BaseTest):
    def test_page_studio_et_fiche_facultative(self):
        self.assertEqual(self.client.get(reverse("produits_front:studio_3d", args=[self.p1.pk])).status_code, 200)
        self.assertFalse(FicheProduit3D.objects.exists())

    def test_brouillon_puis_reprise(self):
        url = reverse("produits_front:studio_sauvegarder", args=[self.p1.pk])
        r = self.client.post(url, payload(config={"packaging": {"type": "pot_hexagonal"}}))
        self.assertEqual(r.status_code, 200, r.content)
        fiche = FicheProduit3D.objects.get(produit=self.p1)
        self.assertEqual(fiche.statut, StatutFiche.BROUILLON)
        self.assertEqual(fiche.packaging["type"], "pot_hexagonal")
        page = self.client.get(reverse("produits_front:studio_3d", args=[self.p1.pk]))
        self.assertContains(page, "pot_hexagonal")
        self.assertEqual(self.client.get(reverse("produits_front:detail", args=[self.p1.pk])).status_code, 200)

    def test_validation_exige_confirmation_des_dates(self):
        url = reverse("produits_front:studio_sauvegarder", args=[self.p1.pk])
        r = self.client.post(url, payload("valider", fiche={"date_recolte": "2026-06-01"}))
        self.assertEqual(r.status_code, 400)
        self.assertIn("dates_confirmees", r.json()["erreurs"])
        r = self.client.post(url, payload("valider", fiche={"date_recolte": "2026-06-01", "dates_confirmees": True}))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(FicheProduit3D.objects.get(produit=self.p1).statut, StatutFiche.VALIDEE)

    def test_dates_incoherentes_refusees(self):
        url = reverse("produits_front:studio_sauvegarder", args=[self.p1.pk])
        r = self.client.post(url, payload(fiche={"date_conditionnement": "2026-05-01", "date_recolte": "2026-06-01"}))
        self.assertEqual(r.status_code, 400)
        self.assertIn("date_conditionnement", r.json()["erreurs"])

    def test_regles_du_produit_respectees(self):
        url = reverse("produits_front:studio_sauvegarder", args=[self.p1.pk])
        r = self.client.post(url, payload(produit={"quantite": "0"}))
        self.assertEqual(r.status_code, 400)
        self.assertIn("etat", r.json()["erreurs"])
        self.p1.refresh_from_db()
        self.assertEqual(self.p1.quantite, Decimal("2.00"))

    def test_mise_a_jour_du_produit_depuis_le_studio(self):
        url = reverse("produits_front:studio_sauvegarder", args=[self.p1.pk])
        code = self.p1.code_barre
        self.assertEqual(self.client.post(url, payload(produit={"prix": "41.50"})).status_code, 200)
        self.p1.refresh_from_db()
        self.assertEqual(self.p1.prix, Decimal("41.50"))
        self.assertEqual(self.p1.code_barre, code)

    def test_rendu_3d_enregistre_et_valide(self):
        url = reverse("produits_front:studio_sauvegarder", args=[self.p1.pk])
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            faux = SimpleUploadedFile("rendu.jpg", b"pas une image", "image/jpeg")
            self.assertEqual(self.client.post(url, {**payload(), "rendu": faux}).status_code, 400)
            vrai = SimpleUploadedFile("rendu.jpg", image_bytes(), "image/jpeg")
            self.assertEqual(self.client.post(url, {**payload(), "rendu": vrai}).status_code, 200)
            self.assertTrue(FicheProduit3D.objects.get(produit=self.p1).rendu.name.endswith(".jpg"))

    def test_payload_invalide(self):
        url = reverse("produits_front:studio_sauvegarder", args=[self.p1.pk])
        self.assertEqual(self.client.post(url, {"payload": "{pas du json"}).status_code, 400)
        self.assertEqual(self.client.post(url, {"payload": json.dumps({"action": "pirater"})}).status_code, 400)

    def test_logo(self):
        url = reverse("produits_front:studio_logo", args=[self.p1.pk])
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            self.assertEqual(self.client.post(url, {"logo": SimpleUploadedFile("l.png", b"xx", "image/png")}).status_code, 400)
            r = self.client.post(url, {"logo": SimpleUploadedFile("l.png", image_bytes(fmt="PNG"), "image/png")})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(FicheProduit3D.objects.get(produit=self.p1).logo)

    def test_csrf_actif(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        r = client.post(reverse("produits_front:studio_sauvegarder", args=[self.p1.pk]), payload())
        self.assertEqual(r.status_code, 403)

    def test_suppressions(self):
        self.client.post(reverse("produits_front:studio_sauvegarder", args=[self.p1.pk]), payload())
        self.assertEqual(self.client.post(reverse("produits_front:studio_supprimer", args=[self.p1.pk])).status_code, 200)
        self.assertTrue(Produit.objects.filter(pk=self.p1.pk).exists())
        self.client.post(reverse("produits_front:studio_sauvegarder", args=[self.p1.pk]), payload())
        self.client.post(reverse("produits_front:supprimer", args=[self.p1.pk]))
        self.assertFalse(FicheProduit3D.objects.exists())  # suppression en cascade avec le produit


class GalerieTests(BaseTest):
    def setUp(self):
        super().setUp()
        cfg = config_initiale(self.p1)
        self.f1 = FicheProduit3D.objects.create(produit=self.p1, nom_commercial="Réserve Thym", statut=StatutFiche.VALIDEE, numero_lot="L-01", **{k: cfg[k] for k in cfg})
        self.f2 = FicheProduit3D.objects.create(produit=self.p2, nom_commercial="Pollen brouillon", statut=StatutFiche.BROUILLON)

    def test_seules_les_fiches_validees(self):
        r = self.client.get(reverse("produits_front:galerie_3d"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Réserve Thym")
        self.assertNotContains(r, "Pollen brouillon")

    def test_fiche_imprimable(self):
        r = self.client.get(reverse("produits_front:fiche_3d", args=[self.p1.pk]))
        self.assertContains(r, "Réserve Thym")
        self.assertContains(r, "L-01")
        self.assertEqual(self.client.get(reverse("produits_front:fiche_3d", args=[9999])).status_code, 404)

    @unittest.skipUnless(__import__("importlib").util.find_spec("docx"), "python-docx non installé")
    def test_export_word(self):
        import docx
        r = self.client.get(reverse("produits_front:galerie_export_word"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("wordprocessingml", r["Content-Type"])
        self.assertIn("attachment", r["Content-Disposition"])
        doc = docx.Document(BytesIO(r.content))
        titres = [p.text for p in doc.paragraphs if p.style.name == "Heading 2"]   # un titre par produit
        familles = [p.text for t in doc.tables for row in t.rows for c in row.cells for p in c.paragraphs if p.style.name == "Heading 1"]
        familles += [p.text for p in doc.paragraphs if p.style.name == "Heading 1"]
        self.assertIn("Réserve Thym", titres)
        self.assertIn("Miel", familles)
        self.assertIn("Grille tarifaire", familles)
        self.assertNotIn("Pollen brouillon", titres)
        self.assertIn("L-01", "".join(c.text for t in doc.tables for row in t.rows for c in row.cells))

    @unittest.skipUnless(__import__("importlib").util.find_spec("docx"), "python-docx non installé")
    def test_export_word_selection_et_filtre(self):
        import docx
        r = self.client.get(reverse("produits_front:galerie_export_word") + "?categorie=pollen")
        titres = [p.text for p in docx.Document(BytesIO(r.content)).paragraphs if p.style.name == "Heading 2"]
        self.assertNotIn("Réserve Thym", titres)
        r = self.client.get(reverse("produits_front:galerie_export_word") + f"?ids={self.p1.pk},abc")
        self.assertEqual(r.status_code, 200)

    def test_export_word_sans_python_docx(self):
        """Sans python-docx, le générateur intégré produit un .docx valide avec le même contenu."""
        import zipfile
        from unittest import mock

        from . import services_export_word
        # absent, ou installé mais cassé (ex. mauvais paquet « docx ») : l'export doit toujours aboutir
        for panne in (ImportError("absent"), RuntimeError("paquet docx incompatible")):
            with mock.patch.object(services_export_word, "_docx", side_effect=panne):
                r = self.client.get(reverse("produits_front:galerie_export_word"))
            self.assertEqual(r.status_code, 200)
            self.assertIn("wordprocessingml", r["Content-Type"])
            with zipfile.ZipFile(BytesIO(r.content)) as z:
                self.assertIn("word/document.xml", z.namelist())
                xml = z.read("word/document.xml").decode("utf-8")
            self.assertIn("Réserve Thym", xml)
            self.assertIn("L-01", xml)
            self.assertNotIn("Pollen brouillon", xml)


FAUX_META = {"classes": [
    {"id": 0, "nom": "couvercle_intact", "libelle": "Couvercle intact", "zone": "couvercle", "defaut": False, "source": "reel", "seuil": 0.4},
    {"id": 1, "nom": "couvercle_endommage", "libelle": "Couvercle endommagé", "zone": "couvercle", "defaut": True, "source": "reel", "seuil": 0.4},
    {"id": 2, "nom": "pot", "libelle": "Pot", "zone": "pot", "defaut": False, "source": "synthetique", "seuil": 0.4},
    {"id": 3, "nom": "etiquette", "libelle": "Étiquette", "zone": "etiquette", "defaut": False, "source": "synthetique", "seuil": 0.4},
    {"id": 7, "nom": "pot_fissure", "libelle": "Fissure", "zone": "pot", "defaut": True, "source": "synthetique", "seuil": 0.4},
]}
QUALITE_OK = {"exploitable": True, "problemes": [], "luminosite": 120, "contraste": 50, "nettete": 300}


def det(classe, conf, boite=(0.1, 0.1, 0.5, 0.9)):
    return {"classe": classe, "confiance": conf, "boite": list(boite)}


class RapportInspectionTests(TestCase):
    def test_defaut_reel_rouge(self):
        r = construire_rapport([det("couvercle_endommage", 0.9)], FAUX_META, QUALITE_OK, [640, 480])
        self.assertEqual(r["statut"], "defaut")
        self.assertEqual(r["anomalies"][0]["niveau"], "rouge")

    def test_classe_synthetique_jamais_rouge(self):
        r = construire_rapport([det("pot", 0.9), det("etiquette", 0.9, (0.2, 0.4, 0.4, 0.7)), det("pot_fissure", 0.95)], FAUX_META, QUALITE_OK, [640, 480])
        self.assertEqual(r["statut"], "a_verifier")
        self.assertTrue(all(a["niveau"] == "orange" for a in r["anomalies"]))

    def test_conforme(self):
        r = construire_rapport([det("pot", 0.9), det("etiquette", 0.8, (0.2, 0.4, 0.4, 0.7)), det("couvercle_intact", 0.9)], FAUX_META, QUALITE_OK, [640, 480])
        self.assertEqual(r["statut"], "conforme")
        self.assertIn("certification", r["avertissement"])

    def test_controle_de_domaine(self):
        meta = {**FAUX_META, "domaine_reel": {"aspect": [0.7, 1.4], "aire": [0.005, 0.06]}}
        # couvercle vu de dessus, cadre conforme au domaine réel -> défaut confirmé (rouge)
        r = construire_rapport([det("couvercle_endommage", 0.9, (0.1, 0.1, 0.25, 0.3))], meta, QUALITE_OK, [640, 480])
        self.assertEqual(r["anomalies"][0]["niveau"], "rouge")
        # cadre géant et vertical (pot entier vu de côté) -> hors domaine : jamais rouge
        r = construire_rapport([det("couvercle_endommage", 0.99, (0.2, 0.05, 0.6, 0.95))], meta, QUALITE_OK, [640, 480])
        self.assertEqual(r["anomalies"][0]["niveau"], "orange")
        self.assertEqual(r["anomalies"][0]["source"], "hors_domaine")
        self.assertNotEqual(r["statut"], "defaut")

    def test_classe_desactivee_ignoree(self):
        meta = {"classes": [dict(c, actif=(c["nom"] != "pot_fissure")) for c in FAUX_META["classes"]]}
        r = construire_rapport([det("pot", 0.9), det("etiquette", 0.9, (0.2, 0.4, 0.4, 0.7)), det("pot_fissure", 0.99)], meta, QUALITE_OK, [640, 480])
        self.assertEqual(r["statut"], "conforme")
        self.assertTrue(any("Fissure" in n for n in r["non_couverts"]))

    def test_etiquette_absente_deduite(self):
        r = construire_rapport([det("pot", 0.9)], FAUX_META, QUALITE_OK, [640, 480])
        self.assertEqual(r["anomalies"][0]["classe"], "etiquette_absente")
        self.assertEqual(r["anomalies"][0]["source"], "deduction")

    def test_incertain_et_non_exploitable(self):
        self.assertEqual(construire_rapport([det("couvercle_endommage", 0.3)], FAUX_META, QUALITE_OK, [1, 1])["statut"], "incertain")
        self.assertEqual(construire_rapport([], FAUX_META, QUALITE_OK, [1, 1])["statut"], "non_exploitable")
        mauvaise = {**QUALITE_OK, "exploitable": False, "problemes": ["image floue"]}
        self.assertEqual(construire_rapport([det("couvercle_endommage", 0.9)], FAUX_META, mauvaise, [1, 1])["statut"], "non_exploitable")

    def test_qualite_image(self):
        self.assertFalse(qualite_image(Image.new("RGB", (300, 300), (128, 128, 128)))["exploitable"])
        self.assertFalse(qualite_image(Image.new("RGB", (300, 300), (5, 5, 5)))["exploitable"])
        self.assertTrue(qualite_image(Image.open(BytesIO(image_bytes())))["exploitable"])
        flou = Image.open(BytesIO(image_bytes((300, 300)))).filter(__import__("PIL.ImageFilter", fromlist=["x"]).GaussianBlur(12))
        self.assertFalse(qualite_image(flou)["exploitable"])


class InspecteurVuesTests(TestCase):
    url = property(lambda self: reverse("produits_front:inspecteur_analyser"))

    def test_page(self):
        self.assertEqual(self.client.get(reverse("produits_front:inspecteur")).status_code, 200)
        self.assertEqual(self.client.get(reverse("produits_front:inspecteur") + "?produit=abc").status_code, 200)

    def test_images_invalides(self):
        self.assertEqual(self.client.post(self.url, {}).json()["code"], "image_manquante")
        cas = [SimpleUploadedFile("a.txt", b"texte", "text/plain"),
               SimpleUploadedFile("a.jpg", b"pas une image", "image/jpeg"),
               SimpleUploadedFile("a.jpg", image_bytes((40, 40)), "image/jpeg"),
               SimpleUploadedFile("a.gif", image_bytes(fmt="GIF"), "image/gif")]
        for f in cas:
            r = self.client.post(self.url, {"image": f})
            self.assertEqual(r.status_code, 400, f.name)
            self.assertEqual(r.json()["code"], "image_invalide")

    def test_image_trop_lourde(self):
        f = SimpleUploadedFile("a.jpg", image_bytes(), "image/jpeg")
        with mock.patch("ProduitApp.services_inspection.TAILLE_MAX_OCTETS", 100):
            self.assertEqual(self.client.post(self.url, {"image": f}).status_code, 400)

    def test_modele_indisponible(self):
        services_inference.reinitialiser_detecteur()
        with mock.patch.object(services_inference, "FICHIER_MODELE", services_inference.DOSSIER_POIDS / "absent.onnx"), \
                mock.patch.object(services_inference.Detecteur.__init__, "__defaults__", (services_inference.DOSSIER_POIDS / "absent.onnx", services_inference.FICHIER_META)):
            r = self.client.post(self.url, {"image": SimpleUploadedFile("a.jpg", image_bytes(), "image/jpeg")})
        services_inference.reinitialiser_detecteur()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["code"], "modele_indisponible")

    @unittest.skipUnless(services_inference.FICHIER_MODELE.exists() and __import__("importlib").util.find_spec("onnxruntime"), "modèle ou onnxruntime absent")
    def test_inference_reelle(self):
        services_inference.reinitialiser_detecteur()
        r = self.client.post(self.url, {"image": SimpleUploadedFile("a.jpg", image_bytes((640, 480)), "image/jpeg")})
        self.assertEqual(r.status_code, 200)
        rapport = r.json()["rapport"]
        self.assertIn(rapport["statut"], {"conforme", "a_verifier", "defaut", "incertain", "non_exploitable"})
        d1 = services_inference.obtenir_detecteur()
        self.assertIs(d1, services_inference.obtenir_detecteur())  # chargé une seule fois

    @unittest.skipUnless(services_inference.FICHIER_MODELE.exists() and __import__("importlib").util.find_spec("onnxruntime"), "modèle ou onnxruntime absent")
    def test_image_uniforme_non_exploitable(self):
        r = self.client.post(self.url, {"image": SimpleUploadedFile("a.png", image_bytes((400, 300), (128, 128, 128), "PNG"), "image/png")})
        self.assertEqual(r.json()["rapport"]["statut"], "non_exploitable")


class VolumeStockageTests(TestCase):
    """Le volume de stockage suit la quantité : non nul si quantité > 0, égal à 0 en rupture de stock."""
    def produit(self, **kw):
        donnees = dict(categorie_produit="miel", quantite="1.00", unite="kg", volume_stockage="0.002", prix="20.00", etat="disponible")
        donnees.update(kw)
        return Produit(**donnees)

    def test_regles(self):
        from django.core.exceptions import ValidationError
        self.produit().full_clean()                                                        # disponible, volume > 0
        self.produit(quantite="0", volume_stockage="0", etat="rupture_stock").full_clean()   # rupture : tout à 0
        for kw, attendu in (({"volume_stockage": "0"}, "ne doit pas être nul"),
                            ({"quantite": "0", "volume_stockage": "0.002", "etat": "rupture_stock"}, "rupture de stock doit avoir un volume"),
                            ({"quantite": "0", "volume_stockage": "0.002", "etat": "archive"}, "doit aussi être égal à 0")):
            with self.assertRaises(ValidationError) as ctx:
                self.produit(**kw).full_clean()
            self.assertIn(attendu, str(ctx.exception))
            self.assertIn("volume_stockage", ctx.exception.message_dict)


class SonsMessagesTests(BaseTest):
    """Les messages du front portent l'étiquette du son à jouer (produits_sons.js)."""
    def donnees(self, **kw):
        from decimal import Decimal
        from StocksApp.models import Stock
        stock = Stock.objects.first() or Stock.objects.create(nom_stock="Dépôt test", emplacement="Atelier", capacite_max=Decimal("100"),
                                                              seuil_alerte_min=Decimal("1"), seuil_alerte_max=Decimal("90"))
        d = {"stock": stock.pk, "categorie_produit": "miel", "origine_florale": "Thym", "quantite": "2.00", "unite": "kg",
             "volume_stockage": "0.004", "prix": "35.00", "etat": "disponible", "description_sensorielle": ""}
        d.update(kw)
        return d

    def tags(self, r):
        return [m.extra_tags for m in r.context["messages"]]

    def test_validation_archivage_erreur(self):
        url = reverse("produits_front:modifier", args=[self.p1.pk])
        r = self.client.post(url, self.donnees(), follow=True)
        self.assertIn("son-pr-valide", self.tags(r))
        r = self.client.post(url, self.donnees(etat="archive"), follow=True)
        self.assertIn("son-pr-archive", self.tags(r))
        r = self.client.post(url, self.donnees(volume_stockage="0"))          # volume nul avec quantité > 0
        self.assertIn("son-pr-erreur", self.tags(r))


class NombreCourtTests(unittest.TestCase):
    def test_nombre_court(self):
        from .templatetags.produits_3d import nombre_court
        from decimal import Decimal
        self.assertEqual(nombre_court(Decimal("0.002000")), "0,002")
        self.assertEqual(nombre_court(Decimal("70.000000")), "70")
        self.assertEqual(nombre_court(Decimal("0")), "0")


class IntegrationPagesProduitsTests(BaseTest):
    def test_boutons_et_panneau_dans_le_detail(self):
        r = self.client.get(reverse("produits_front:detail", args=[self.p1.pk]))
        self.assertContains(r, reverse("produits_front:studio_3d", args=[self.p1.pk]))
        self.assertContains(r, "Générer ma fiche 3D")
        self.assertContains(r, "Contrôle qualité IA")
        FicheProduit3D.objects.create(produit=self.p1, nom_commercial="Réserve Thym", statut=StatutFiche.VALIDEE)
        r = self.client.get(reverse("produits_front:detail", args=[self.p1.pk]))
        self.assertContains(r, "Réserve Thym")
        self.assertContains(r, "Voir dans la galerie")

    def test_liste_et_back_office(self):
        FicheProduit3D.objects.create(produit=self.p1, nom_commercial="Réserve Thym", statut=StatutFiche.VALIDEE)
        r = self.client.get(reverse("produits_front:liste"))
        self.assertContains(r, "Inspecteur qualité IA")
        self.assertContains(r, "Fiche 3D")
        self.assertContains(r, 'id="ps-dialog"')                       # fenêtre Statistiques
        # le back office ne présente pas les nouvelles fonctionnalités
        for page in (reverse("produits:liste"), reverse("produits:detail", args=[self.p1.pk])):
            contenu = self.client.get(page).content.decode()
            self.assertNotIn(reverse("produits_front:galerie_3d"), contenu)
            self.assertNotIn(reverse("produits_front:inspecteur"), contenu)

    def test_statistiques_front_et_back_office(self):
        d = self.client.get(reverse("produits_front:statistiques_donnees")).json()
        self.assertEqual(d["total"], 2)
        self.assertEqual(d["compteurs"]["disponibles"], 1)
        self.assertAlmostEqual(d["valeur_stock"], 70.0)                  # 2 kg × 35 TND (seul produit disponible)
        self.assertAlmostEqual(d["volume_total"], 0.004)
        self.assertEqual(d["top_valeur"][0]["id"], self.p1.pk)
        self.assertEqual(sorted(d["origines"]["labels"]), ["Fleurs sauvages", "Thym"])
        r = self.client.get(reverse("produits:statistiques"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Valeur du stock disponible par catégorie")
