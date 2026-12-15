import json
from unittest.mock import patch
from django.test import TestCase, Client, RequestFactory
from django.urls import reverse
from UtilisateursApp.models import Utilisateur
from UtilisateursApp.ia.detector import load_ato_artifacts
from UtilisateursApp.ia.feature_extractor import build_login_context, extract_features


class ATOSecurityTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.factory = RequestFactory()
        self.password = "BeeFlowTest123!"
        self.user = Utilisateur.objects.create_user(
            username="apiculteur_test",
            email="api@beeflow.fr",
            password=self.password,
            sexe="homme",
            date_naissance="1995-05-10",
            role="apiculteur",
            statut="actif",
            telephone="0612345678",
            premiere_connexion=False,
            face_configured=True,
            face_encoding=json.dumps({"model": "ArcFace", "embedding": [0.1] * 512}),
        )

    def test_model_and_scaler_load_and_17_features_order(self):
        config, scaler, model = load_ato_artifacts()
        expected = [
            "is_first_login",
            "prev_login_count_log",
            "ip_changed",
            "is_new_ip",
            "country_changed",
            "is_new_country",
            "asn_changed",
            "is_new_asn",
            "is_new_device",
            "is_new_browser",
            "is_new_os",
            "hour_deviation",
            "time_since_last_login_log",
            "prev_failed_flag",
            "prev_failure_rate",
            "logins_last_1h_log",
            "logins_last_24h_log",
        ]
        self.assertEqual(config["features"], expected)
        self.assertEqual(scaler.n_features_in_, 17)
        req = self.factory.post("/comptes/login/", HTTP_USER_AGENT="Mozilla/5.0 Chrome/120.0")
        ctx = build_login_context(req)
        vec, _ = extract_features(self.user, ctx, config["features"])
        self.assertEqual(len(vec), 17)

    @patch("UtilisateursApp.views.evaluate_login")
    def test_normal_login_creates_session(self, mock_eval):
        mock_eval.return_value = {
            "score": -0.02,
            "threshold": 0.1335,
            "is_suspicious": False,
            "context": {"ip": "127.0.0.1", "country": "", "asn": "", "browser": "Chrome", "os": "Windows", "device": "Desktop", "hour": 12, "timestamp": 1700000000.0},
            "error": None,
        }
        resp = self.client.post(reverse("login"), {"username": self.user.username, "password": self.password})
        self.assertEqual(resp.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    @patch("UtilisateursApp.views.evaluate_login")
    def test_suspicious_login_requires_face_id_without_session(self, mock_eval):
        mock_eval.return_value = {
            "score": 0.25,
            "threshold": 0.1335,
            "is_suspicious": True,
            "context": {"ip": "10.0.0.9", "country": "", "asn": "", "browser": "Firefox", "os": "Linux", "device": "Desktop", "hour": 3, "timestamp": 1700000000.0},
            "error": None,
        }
        resp = self.client.post(reverse("login"), {"username": self.user.username, "password": self.password})
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.session.get("ato_pending_user_id"), self.user.pk)

        page = self.client.get(reverse("login"))
        self.assertTrue(page.context["ato_challenge"])

    @patch("UtilisateursApp.views.authenticate_face")
    @patch("UtilisateursApp.views.evaluate_login")
    def test_face_id_success_and_failure_during_ato_challenge(self, mock_eval, mock_face):
        mock_eval.return_value = {
            "score": 0.25,
            "threshold": 0.1335,
            "is_suspicious": True,
            "context": {"ip": "10.0.0.9", "country": "", "asn": "", "browser": "Firefox", "os": "Linux", "device": "Desktop", "hour": 3, "timestamp": 1700000000.0},
            "error": None,
        }
        self.client.post(reverse("login"), {"username": self.user.username, "password": self.password})

        mock_face.return_value = (None, 0.40, "Visage non reconnu.")
        fail_resp = self.client.post(
            reverse("login_face_api"),
            data=json.dumps({"image": "data:image/jpeg;base64,AAA"}),
            content_type="application/json",
        )
        self.assertFalse(fail_resp.json()["success"])
        self.assertNotIn("_auth_user_id", self.client.session)

        mock_face.return_value = (self.user, 0.85, "Authentification faciale réussie.")
        ok_resp = self.client.post(
            reverse("login_face_api"),
            data=json.dumps({"image": "data:image/jpeg;base64,AAA"}),
            content_type="application/json",
        )
        self.assertTrue(ok_resp.json()["success"])
        self.assertIn("_auth_user_id", self.client.session)
        self.assertIsNone(self.client.session.get("ato_pending_user_id"))

    def test_wrong_credentials_and_inactive_account(self):
        resp = self.client.post(reverse("login"), {"username": self.user.username, "password": "wrong"})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        self.user.statut = "inactif"
        self.user.save()
        resp2 = self.client.post(reverse("login"), {"username": self.user.username, "password": self.password})
        self.assertEqual(resp2.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    @patch("UtilisateursApp.views.evaluate_login")
    def test_premiere_connexion_redirect(self, mock_eval):
        mock_eval.return_value = {
            "score": -0.01,
            "threshold": 0.1335,
            "is_suspicious": False,
            "context": {"ip": "127.0.0.1", "country": "", "asn": "", "browser": "Chrome", "os": "Windows", "device": "Desktop", "hour": 12, "timestamp": 1700000000.0},
            "error": None,
        }
        self.user.premiere_connexion = True
        self.user.save()
        self.client.post(reverse("login"), {"username": self.user.username, "password": self.password})
        disp = self.client.get(reverse("dispatch_connexion"))
        self.assertRedirects(disp, reverse("premiere_connexion"))
