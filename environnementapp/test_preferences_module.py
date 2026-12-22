"""Tests de la phase D (US 5.10) : thème clair/sombre et langue FR/AR propres au module."""

import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Environnement, NiveauFloraison, TypeVegetation

RACINE = Path(settings.BASE_DIR)
STATIQUE = RACINE / "static"
GABARITS = RACINE / "templates"


def lire(chemin):
    return chemin.read_text(encoding="utf-8")


class PagesDuModuleTest(TestCase):
    """Chaque page du module porte la racine [data-env-racine] et la barre de préférences."""

    @classmethod
    def setUpTestData(cls):
        cls.zone = Environnement.objects.create(
            nomZone="Zone Préférences", latitude=36.8, longitude=10.18,
            typeVegetation=TypeVegetation.VERGER, surface=4.0, temperature=22.0, humidite=55.0,
            precipitation=0.0, vitesseVent=10.0, niveauFloraison=NiveauFloraison.ABONDANTE,
            dateMesure=timezone.now(),
        )

    def urls(self):
        pk = self.zone.pk
        return [
            reverse("environnement:liste"), reverse("environnement:alertes"), reverse("environnement:evaluation"),
            reverse("environnement:meteo"), reverse("environnement:detail", args=[pk]),
            reverse("environnement_bo:liste"), reverse("environnement_bo:detail", args=[pk]),
            reverse("environnement_bo:statistiques"), reverse("environnement_bo:evaluation"),
            reverse("environnement_bo:comparer"), reverse("environnement_bo:meteo"),
            reverse("environnement_bo:meteo_detail", args=[pk]), reverse("environnement_bo:ajouter"),
            reverse("environnement_bo:supprimer", args=[pk]),
        ]

    def test_racine_et_preferences_sur_chaque_page(self):
        for url in self.urls():
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                html = r.content.decode()
                self.assertEqual(html.count("data-env-racine>"), 1)
                self.assertIn("data-env-preferences", html)
                self.assertIn('data-env-choix-theme="sombre"', html)
                self.assertIn('data-env-choix-langue="ar"', html)
                self.assertIn("js/environnement/preferences.js", html)
                self.assertIn("js/environnement/traductions_ar.js", html)
                self.assertIn("css/environnement_theme.css", html)

    def test_en_tete_et_pied_globaux_hors_racine(self):
        html = self.client.get(reverse("environnement_bo:liste")).content.decode()
        debut = html.index("data-env-racine")
        # L'en-tête global précède la racine, le pied de page global la suit : ils ne sont ni traduits ni thématisés.
        # Le projet peut fixer la langue de <html> (« fr » ou « fr-fr ») : le
        # module, lui, ne la modifie jamais (sa langue reste sur sa racine).
        self.assertLess(html.index('class="main"'), debut)
        self.assertLess(html.index('class="topbar"'), debut)
        self.assertGreater(html.rindex('class="back-footer"'), debut)
        self.assertGreater(html.rindex("BeeFlow, administration"), debut)
        self.assertNotIn('dir="rtl"', html)
        self.assertRegex(html, r'<html lang="fr(-fr)?">')
        self.assertEqual(html.count("<html"), 1)
        self.assertEqual(html.count('class="back-footer"'), 1)

    def test_application_precoce_sans_flash(self):
        html = self.client.get(reverse("environnement:evaluation")).content.decode()
        self.assertIn('localStorage.getItem("beeflow_env_theme")', html)
        self.assertIn('localStorage.getItem("beeflow_env_langue")', html)
        self.assertIn("env-traduction-attente", html)

    def test_noms_de_zone_exclus_de_la_traduction(self):
        html = self.client.get(reverse("environnement:evaluation")).content.decode()
        self.assertNotIn("<text class=\"env-eval-nom\" font-size", html)
        js = lire(STATIQUE / "js/environnement/evaluation.js")
        self.assertGreaterEqual(js.count('setAttribute("data-env-sans-traduction"'), 2)


class FichiersPreferencesTest(TestCase):
    def test_moteur_sans_dependance(self):
        js = lire(STATIQUE / "js/environnement/preferences.js")
        for attendu in ("beeflow_env_theme", "beeflow_env_langue", "MutationObserver", "data-env-sans-traduction",
                        "window.EnvPreferences", "env:theme", 'setAttribute("dir"'):
            self.assertIn(attendu, js)
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("fetch(", js)

    def test_dictionnaire_couvre_les_termes_metier(self):
        js = lire(STATIQUE / "js/environnement/traductions_ar.js")
        for terme in ("Très favorable", "Peu favorable", "Données insuffisantes", "Non évaluée", "Complétude",
                      "Fiabilité", "Alertes Environnement", "Risque critique", "Attention prioritaire",
                      "Rechercher une zone", "Comprendre la méthode d'évaluation", "Confirmer le recalcul"):
            self.assertIn(f'"{terme}"', js, terme)
        self.assertIn("Cette zone présente", js)
        self.assertIn("décembre", js)

    def test_theme_limite_au_module(self):
        css = lire(STATIQUE / "css/environnement_theme.css")
        sans_commentaires = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        for regle in re.findall(r"([^{}]+)\{", sans_commentaires):
            for selecteur in regle.split(","):
                s = selecteur.strip()
                if not s or s.startswith("@") or s in ("from", "to"):
                    continue
                with self.subTest(selecteur=s):
                    self.assertTrue(s.startswith((".env-", "[data-env-racine]", "[data-env-theme", ".env-plan-infobulle")), s)

    def test_contrastes_sombre_jetons(self):
        css = lire(STATIQUE / "css/environnement_theme.css")
        self.assertIn("--ink: #F2EADF", css)
        self.assertIn("color-scheme: dark", css)
        self.assertIn("prefers-reduced-motion", lire(STATIQUE / "css/environnement.css"))


class GraphiquesStatistiquesTest(TestCase):
    def test_graphiques_traduits_et_thematises(self):
        html = self.client.get(reverse("environnement_bo:statistiques")).content.decode()
        self.assertIn('document.addEventListener("DOMContentLoaded"', html)
        self.assertIn("P.t(s)", html)
        self.assertIn('document.addEventListener("env:theme"', html)
