"""
Tests du métier IA du Suivi sanitaire.
    python manage.py test SuiviSanitaireApp.tests_ia
"""
import io
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest import mock, skipUnless

import numpy as np
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from rucheapp.models import Ruche

from .ia import moteur
from .ia.catalogue import CARACTERISTIQUES, MALADIES_CLASSES, N_CARACTERISTIQUES, RISQUES_CLASSES, SYMPTOMES_CODES, vecteur
from .ia.contexte import contexte_ruche
from .ia.generateur import generer
from .ia.service import IAIndisponible, exemples_reels, lancer_analyse, valeurs_initiales_suivi
from .maladies import MALADIES
from .models import AnalyseIA, StatutPhoto, SuiviSanitaire

try:
    import onnx  # noqa: F401
    ONNX_DISPONIBLE = True
except ImportError:
    ONNX_DISPONIBLE = False

MEDIA_TEST = tempfile.mkdtemp(prefix="beeflow_media_test_")


def _image(taille=(200, 300), couleur=(180, 140, 60)):
    tampon = io.BytesIO()
    Image.new("RGB", taille, couleur).save(tampon, format="JPEG")
    return SimpleUploadedFile("abeille.jpg", tampon.getvalue(), content_type="image/jpeg")


def _modele_photo_factice(dossier):
    """Petit modèle ONNX de test : P(varroa) = luminosité moyenne de l'image."""
    from onnx import TensorProto, helper

    noeuds = [
        helper.make_node("ReduceMean", ["image"], ["m"], axes=[1, 2, 3], keepdims=0),
        helper.make_node("Unsqueeze", ["m", "un"], ["m1"]),
        helper.make_node("Sub", ["c1", "m1"], ["sain"]),
        helper.make_node("Concat", ["sain", "m1"], ["probabilites"], axis=1),
    ]
    graphe = helper.make_graph(
        noeuds, "test", [helper.make_tensor_value_info("image", TensorProto.FLOAT, ["n", 3, 224, 224])],
        [helper.make_tensor_value_info("probabilites", TensorProto.FLOAT, ["n", 2])],
        initializer=[helper.make_tensor("un", TensorProto.INT64, [1], [1]), helper.make_tensor("c1", TensorProto.FLOAT, [], [1.0])])
    modele = helper.make_model(graphe, opset_imports=[helper.make_opsetid("", 17)])
    (Path(dossier) / "varroa.onnx").write_bytes(modele.SerializeToString())
    (Path(dossier) / "varroa_meta.json").write_text('{"seuil": 0.5, "architecture": "test", "version_notebook": 2}', encoding="utf-8")


class CatalogueEtGenerateurTests(TestCase):
    def test_classes_alignees_sur_l_atlas(self):
        self.assertEqual(set(MALADIES_CLASSES) - {"aucune"}, {m["slug"] for m in MALADIES})
        self.assertEqual(RISQUES_CLASSES, ["Faible", "Moyen", "Eleve"])

    def test_vecteur_respecte_l_ordre_des_colonnes(self):
        ctx = {c: 0.0 for c in CARACTERISTIQUES if c not in SYMPTOMES_CODES}
        ctx["humidite"] = 77.0
        x = vecteur(["momies"], ctx)
        self.assertEqual(x.shape, (N_CARACTERISTIQUES,))
        self.assertEqual(x[CARACTERISTIQUES.index("momies")], 1.0)
        self.assertEqual(x[CARACTERISTIQUES.index("humidite")], 77.0)
        with self.assertRaises(ValueError):
            vecteur(["symptome_inconnu"], ctx)

    def test_generateur_reproductible_et_coherent(self):
        X1, ym1, yr1 = generer(400, graine=3)
        X2, ym2, yr2 = generer(400, graine=3)
        np.testing.assert_array_equal(X1, X2)
        self.assertEqual(list(ym1), list(ym2))
        self.assertTrue(set(ym1) <= set(MALADIES_CLASSES))
        self.assertTrue(set(yr1) <= set(RISQUES_CLASSES))
        # une ruche sans maladie n'est jamais à risque élevé
        self.assertNotIn("Eleve", set(yr1[ym1 == "aucune"]))


class PreparationPhotoTests(TestCase):
    """Le réseau doit recevoir exactement ce qu'il a vu à l'entraînement."""

    def test_notebook_v1_normalisation_compensee(self):
        x = np.random.default_rng(0).random((2, 3, 224, 224), dtype=np.float32)
        entree = moteur._entree_modele(x, {})                       # meta sans version = notebook v1
        # le .onnx v1 calcule (entree - moyenne) / écart : on doit retrouver les pixels bruts
        np.testing.assert_allclose((entree - moteur.MOYENNE_IMAGENET) / moteur.ECART_IMAGENET, x, atol=1e-5)

    def test_notebook_v2_sans_compensation(self):
        x = np.random.default_rng(1).random((1, 3, 224, 224), dtype=np.float32)
        np.testing.assert_array_equal(moteur._entree_modele(x, {"version_notebook": 2}), x)


class ModeleDiagnosticTests(TestCase):
    """Utilise les modèles ONNX livrés dans ia/modeles/."""

    def setUp(self):
        if not moteur.modele2_disponible():
            self.skipTest("modèle 2 non installé")

    def _ctx(self, **k):
        ctx = {"photo_dispo": 0, "proba_varroa": 0, "presence_reine": 1, "force_colonie": 0.8, "age_ruche": 2,
               "mois_sin": 0.5, "mois_cos": -0.87, "env_dispo": 1, "temperature": 27, "humidite": 55,
               "nb_critiques_90j": 0, "controle_en_retard": 0, "traitement_recent": 0}
        ctx.update(k)
        return ctx

    def test_probabilites_valides(self):
        r = moteur.predire(vecteur([], self._ctx()))
        self.assertAlmostEqual(sum(r["probas_maladies"].values()), 1.0, places=4)
        self.assertAlmostEqual(sum(r["probas_risque"].values()), 1.0, places=4)
        self.assertEqual(set(r["probas_risque"]), set(RISQUES_CLASSES))

    def test_cas_typiques(self):
        sain = moteur.predire(vecteur([], self._ctx(photo_dispo=1, proba_varroa=0.03)))
        self.assertEqual(sain["maladie"], "aucune")
        self.assertEqual(sain["risque"], "Faible")
        loque = moteur.predire(vecteur(["opercules_perces", "larves_filantes", "odeur_anormale", "couvain_mosaique"],
                                       self._ctx(presence_reine=0, force_colonie=0.45)))
        self.assertEqual(loque["maladie"], "loque-americaine")
        self.assertEqual(loque["risque"], "Eleve")
        momies = moteur.predire(vecteur(["momies"], self._ctx(humidite=85)))
        self.assertEqual(momies["maladie"], "couvain-platre")

    def test_explication_designe_les_bons_indices(self):
        x = vecteur(["opercules_perces", "larves_filantes"], self._ctx())
        r = moteur.predire(x)
        e = moteur.expliquer(x, "maladie", r["maladie"])
        codes = {c for i in e["pour"] for c in i["codes"]}
        self.assertTrue({"opercules_perces", "larves_filantes"} & codes)
        self.assertAlmostEqual(sum(i["part"] for i in e["pour"]), 1.0, places=5)


@override_settings(MEDIA_ROOT=MEDIA_TEST)
class IntegrationDjangoTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TEST, ignore_errors=True)

    def setUp(self):
        if not moteur.modele2_disponible():
            self.skipTest("modèle 2 non installé")
        self.ruche = Ruche.objects.create(code_ruche="T-001", type_ruche="Dadant", race_abeilles="Apis mellifera",
                                          date_installation=date.today() - timedelta(days=400),
                                          presence_reine=True, nombre_abeilles=30000)

    def test_contexte_lit_la_ruche_et_l_historique(self):
        SuiviSanitaire.objects.create(ruche=self.ruche, date_suivi=date.today() - timedelta(days=10),
                                      etat_sante="Critique", niveau_risque="Eleve",
                                      date_prochain_controle=date.today() - timedelta(days=2))
        ctx = contexte_ruche(self.ruche)
        self.assertEqual(ctx["presence_reine"], 1.0)
        self.assertEqual(ctx["nb_critiques_90j"], 1.0)
        self.assertEqual(ctx["controle_en_retard"], 1.0)
        self.assertAlmostEqual(ctx["age_ruche"], 400 / 365.25, places=2)
        self.assertEqual(ctx["env_dispo"], 0.0)      # pas de zone renseignée -> valeurs moyennes

    def test_parcours_complet_diagnostic_puis_suivi(self):
        r = self.client.post(reverse("suivi_sanitaire:diagnostic_ia"),
                             {"ruche": self.ruche.pk, "symptomes": ["momies"], "observation": "Printemps humide"})
        analyse = AnalyseIA.objects.get()
        self.assertRedirects(r, reverse("suivi_sanitaire:resultat_ia", args=[analyse.pk]))
        self.assertEqual(analyse.statut_photo, StatutPhoto.ABSENTE)
        self.assertEqual(len(analyse.caracteristiques), N_CARACTERISTIQUES)
        self.assertEqual(self.client.get(r["Location"]).status_code, 200)

        # Pré-remplissage du suivi
        r = self.client.get(reverse("suivi_sanitaire:ajouter") + f"?analyse={analyse.pk}")
        self.assertContains(r, "Pré-rempli par le diagnostic IA")
        initial = valeurs_initiales_suivi(analyse)
        self.assertEqual(initial["niveau_risque"], analyse.risque_predit)

        # L'apiculteur corrige puis enregistre : l'analyse est liée au suivi (étiquette réelle)
        r = self.client.post(reverse("suivi_sanitaire:ajouter"), {
            "analyse_ia": analyse.pk, "ruche": self.ruche.pk, "date_suivi": date.today().isoformat(),
            "etat_sante": "Moyen", "niveau_risque": "Moyen", "maladie_detectee": "Couvain plâtré",
            "symptomes": "momies", "observation": "", "type_traitement": "", "dose": "",
            "date_traitement": "", "date_prochain_controle": "",
        })
        analyse.refresh_from_db()
        self.assertIsNotNone(analyse.suivi)
        X, ym, yr = exemples_reels()
        self.assertEqual(X.shape, (1, N_CARACTERISTIQUES))
        self.assertEqual((ym[0], yr[0]), ("couvain-platre", "Moyen"))
        self.assertContains(self.client.get(reverse("suivi_sanitaire:detail", args=[analyse.suivi_id])), "Diagnostic IA d'origine")
        self.assertContains(self.client.get(reverse("suivi_sanitaire_bo:analyses_ia")), "Accord apiculteur")

    def test_photo_sans_modele_photo(self):
        absent = {"statut": "modele_absent", "proba_varroa": None, "carte": None, "message": ""}
        with mock.patch.object(moteur, "analyser_photo", return_value=absent):
            analyse = lancer_analyse(self.ruche, [], photo=_image())
        self.assertEqual(analyse.statut_photo, StatutPhoto.MODELE_ABSENT)
        self.assertEqual(analyse.caracteristiques["photo_dispo"], 0.0)
        self.assertTrue(analyse.photo.name)            # la photo est gardée pour plus tard

    @skipUnless(ONNX_DISPONIBLE, "paquet onnx nécessaire pour fabriquer le modèle photo de test")
    def test_photo_analysee_avec_carte_des_zones(self):
        dossier = tempfile.mkdtemp()
        try:
            for f in ("maladie.onnx", "risque.onnx", "modele2_meta.json"):
                shutil.copy(moteur.DOSSIER_MODELES / f, dossier)
            _modele_photo_factice(dossier)
            with mock.patch.object(moteur, "DOSSIER_MODELES", Path(dossier)):
                moteur._cache.clear()
                photo = _image(couleur=(250, 250, 250))           # image claire -> P(varroa) élevée
                analyse = lancer_analyse(self.ruche, [], photo=photo)
                petite = moteur.analyser_photo(Image.new("RGB", (20, 20)))
            self.assertEqual(analyse.statut_photo, StatutPhoto.ANALYSEE)
            self.assertGreater(analyse.proba_varroa, 0.9)
            self.assertEqual(analyse.caracteristiques["photo_dispo"], 1.0)
        finally:
            moteur._cache.clear()
            shutil.rmtree(dossier, ignore_errors=True)
        self.assertEqual(petite["statut"], "non_exploitable")

    def test_modele_absent_message_clair(self):
        with mock.patch.object(moteur, "modele2_disponible", return_value=False):
            with self.assertRaises(IAIndisponible):
                lancer_analyse(self.ruche, [])
            r = self.client.post(reverse("suivi_sanitaire:diagnostic_ia"), {"ruche": self.ruche.pk})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(AnalyseIA.objects.count(), 0)
