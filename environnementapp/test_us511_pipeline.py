"""US 5.11 — P1 à P8 : pipeline complet de détection des anomalies.

CONTEXTE DE TEST : toutes les séries climatiques utilisées ici sont
SYNTHÉTIQUES, produites en mémoire par `FausseArchive` (aucun appel réseau),
et toutes les exécutions / anomalies créées portent donnee_de_test=True.
Elles ne sont jamais présentées comme des observations réelles.
"""

import math
from datetime import date, datetime, timedelta
from io import BytesIO
from unittest import mock
from urllib.error import HTTPError, URLError

import numpy as np
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .ia.anomalies import (
    controle_saisies,
    decisions,
    detection,
    explication as expl,
    ingestion_era5 as ingestion,
    modele_if,
    reference_saisonniere as ref,
    suivi,
    variables as var,
)
from .models import (
    ActionModele,
    AnomalieEnvironnementale,
    DecisionAnomalie,
    DecisionModele,
    Environnement,
    EtatExecution,
    ExecutionDetection,
    FamilleAnomalie,
    GraviteAnomalie,
    JournalModeleIA,
    MethodeDetection,
    ModeleIA,
    NatureSerie,
    ReleveZone,
    SerieClimatique,
    StatutAnomalie,
    TypeExecution,
)
from .test_ia_modeles import creer_zone
from .utils_tests import creer_utilisateur

LAT, LON = 36.8, 10.2
CLE = "era5_land_36.80_10.20"
VAGUE = (date(2023, 6, 10), date(2023, 6, 12))   # anomalie synthétique injectée


# ---------------------------------------------------------------------------
# Fausse API archive Open-Meteo (données synthétiques déterministes)
# ---------------------------------------------------------------------------

class FausseArchive:
    """Imite /v1/archive : ERA5-Land ne fournit ni pluie ni vent (comme
    l'API réelle pour cette cellule), ERA5 fournit tout."""

    GRILLE = {"era5_land": (36.800003, 10.199997, 10.0), "era5": (36.75, 10.25, 30.0)}

    def __init__(self, vague=None, unite_temperature="°C", trous=()):
        self.vague = vague
        self.unite_temperature = unite_temperature
        self.trous = set(trous)
        self.appels = []

    def _jour(self, jour):
        graine = jour.toordinal()
        alea = np.random.default_rng(graine)
        doy = jour.timetuple().tm_yday
        t = 18 + 8 * math.sin(2 * math.pi * (doy - 110) / 365.25) + alea.normal(0, 1.8)
        hr = 68 - 1.2 * (t - 18) + alea.normal(0, 6)
        pluie_jour = alea.random() < 0.18 + 0.12 * math.cos(2 * math.pi * (doy - 15) / 365.25)
        pluie = alea.exponential(0.4, 24) * (alea.random(24) < 0.4) if pluie_jour else np.zeros(24)
        vent = 10 + alea.gamma(2.0, 3.0)
        if self.vague and self.vague[0] <= jour <= self.vague[1]:
            t += 13
            hr -= 35
            vent += 25
        heures = np.arange(24)
        return {
            "temperature_2m": t + 5 * np.sin(2 * np.pi * (heures - 9) / 24),
            "relative_humidity_2m": np.clip(hr - 10 * np.sin(2 * np.pi * (heures - 9) / 24), 3, 100),
            "precipitation": pluie,
            "wind_speed_10m": np.clip(vent * (0.6 + 0.4 * np.sin(np.pi * heures / 24)) + alea.normal(0, 1, 24), 0, None),
        }

    def __call__(self, params):
        self.appels.append(dict(params))
        modele = params["models"]
        variables = params["hourly"].split(",")
        debut = date.fromisoformat(params["start_date"])
        fin = date.fromisoformat(params["end_date"])
        temps, horaire = [], {v: [] for v in variables}
        jour = debut
        while jour <= fin:
            donnees = self._jour(jour)
            for h in range(24):
                temps.append(f"{jour.isoformat()}T{h:02d}:00")
                for v in variables:
                    manquant = (modele == "era5_land" and v in ("precipitation", "wind_speed_10m")) \
                        or (jour, v) in self.trous
                    horaire[v].append(None if manquant else round(float(donnees[v][h]), 2))
            jour += timedelta(days=1)
        lat, lon, alt = self.GRILLE[modele]
        unites = {"temperature_2m": self.unite_temperature, "relative_humidity_2m": "%",
                  "precipitation": "mm", "wind_speed_10m": "km/h"}
        return {
            "latitude": lat, "longitude": lon, "elevation": alt,
            "timezone": "Africa/Tunis", "utc_offset_seconds": 3600,
            "hourly_units": {"time": "iso8601", **{v: unites[v] for v in variables}},
            "hourly": {"time": temps, **horaire},
        }


def importer(nature, debut, fin, archive=None):
    return ingestion.importer_serie(LAT, LON, nature, debut, fin, auteur="test",
                                    requete=archive or FausseArchive())


# ---------------------------------------------------------------------------
# P1 — Ingestion
# ---------------------------------------------------------------------------

class AgregationTest(TestCase):

    def test_agregation_horaire_vers_journalier(self):
        temps = [f"2024-03-01T{h:02d}:00" for h in range(24)]
        horaire = {
            "temperature_2m": [10.0 + h for h in range(24)],
            "relative_humidity_2m": [50.0] * 24,
            "precipitation": [0.5] * 24,
            "wind_speed_10m": [5.0] * 23 + [40.0],
        }
        jours = ingestion.agreger_jours(temps, horaire, date(2024, 3, 1), date(2024, 3, 1))
        v = jours["valeurs"]
        self.assertEqual((v["t_min"][0], v["t_max"][0], v["t_moy"][0]), (10.0, 33.0, 21.5))
        self.assertEqual(v["precip"][0], 12.0)
        self.assertEqual(v["vent_max"][0], 40.0)
        self.assertEqual(v["hr_moy"][0], 50.0)

    def test_jour_incomplet_jamais_invente(self):
        temps = [f"2024-03-01T{h:02d}:00" for h in range(24)]
        horaire = {
            "temperature_2m": [12.0] * 19 + [None] * 5,          # 19 h < 20 h
            "relative_humidity_2m": [50.0] * 20 + [None] * 4,     # 20 h : suffisant
            "precipitation": [0.0] * 23 + [None],                 # cumul : 24 h exigées
            "wind_speed_10m": [float("nan")] * 24,
        }
        v = ingestion.agreger_jours(temps, horaire, date(2024, 3, 1), date(2024, 3, 2))["valeurs"]
        self.assertIsNone(v["t_moy"][0])
        self.assertEqual(v["hr_moy"][0], 50.0)
        self.assertIsNone(v["precip"][0])
        self.assertIsNone(v["vent_max"][0])
        self.assertEqual(len(v["t_moy"]), 2)    # jour absent de la réponse = manquant
        self.assertIsNone(v["t_moy"][1])

    def test_qualite_signale_les_trous(self):
        jours = {"dates": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"],
                 "valeurs": {v: [1.0, None, None, 1.0] if v == "precip" else [1.0] * 4
                             for v in ingestion.VARIABLES_JOUR}}
        q = ingestion.evaluer_qualite(jours)
        self.assertFalse(q["complete"])
        self.assertEqual(q["variables"]["precip"]["plus_long_trou_jours"], 2)
        self.assertEqual(q["variables"]["precip"]["completude"], 0.5)
        self.assertEqual(q["derniere_date_complete"], "2024-01-04")
        self.assertEqual(q["completude_min"], 0.5)


class PeriodesTest(TestCase):

    def test_quinze_dernieres_annees_completes_et_delai(self):
        self.assertEqual(ingestion.derniere_date_disponible(date(2026, 12, 16)), date(2026, 12, 10))
        self.assertEqual(ingestion.periode_historique(date(2026, 12, 16)),
                         (date(2011, 1, 1), date(2025, 12, 31)))
        # Début janvier : l'année précédente n'est pas encore complète.
        self.assertEqual(ingestion.periode_historique(date(2026, 1, 3)),
                         (date(2010, 1, 1), date(2024, 12, 31)))
        debut, fin = ingestion.periode_recente(date(2026, 12, 16))
        self.assertEqual((debut, fin), (date(2026, 1, 1), date(2026, 12, 10)))

    def test_annees_bissextiles_decoupage(self):
        tranches = list(ingestion._tranches(date(2023, 12, 30), date(2024, 12, 31)))
        self.assertEqual(tranches, [(date(2023, 12, 30), date(2023, 12, 31)),
                                    (date(2024, 1, 1), date(2024, 12, 31))])


class ReseauTest(TestCase):

    def _reponse(self):
        flux = mock.MagicMock()
        flux.__enter__.return_value.read.return_value = b'{"ok": true}'
        return flux

    def test_reprises_apres_erreurs_reseau(self):
        pauses = []
        with mock.patch.object(ingestion, "urlopen",
                               side_effect=[URLError("x"), TimeoutError(), self._reponse()]) as appel:
            self.assertEqual(ingestion._requete({"a": 1}, dormir=pauses.append), {"ok": True})
        self.assertEqual(appel.call_count, 3)
        self.assertEqual(len(pauses), 2)
        self.assertLess(pauses[0], pauses[1])           # attente croissante

    def test_echec_apres_toutes_les_reprises(self):
        with mock.patch.object(ingestion, "urlopen", side_effect=URLError("x")) as appel:
            with self.assertRaises(ingestion.ErreurImport):
                ingestion._requete({}, essais=3, dormir=lambda s: None)
        self.assertEqual(appel.call_count, 3)

    def test_requete_refusee_non_repetee(self):
        erreur = HTTPError("u", 400, "Bad", {}, BytesIO(b'{"reason": "Parameter invalid"}'))
        with mock.patch.object(ingestion, "urlopen", side_effect=erreur) as appel:
            with self.assertRaisesMessage(ingestion.ErreurImport, "HTTP 400"):
                ingestion._requete({}, dormir=lambda s: None)
        self.assertEqual(appel.call_count, 1)

    def test_429_et_5xx_repetes(self):
        erreurs = [HTTPError("u", 429, "Too many", {}, None), HTTPError("u", 503, "x", {}, None),
                   self._reponse()]
        with mock.patch.object(ingestion, "urlopen", side_effect=erreurs) as appel:
            ingestion._requete({}, dormir=lambda s: None)
        self.assertEqual(appel.call_count, 3)


class ImportSerieTest(TestCase):

    def test_import_repli_era5_et_tracabilite(self):
        serie, cree = importer(NatureSerie.RECENTE, date(2024, 2, 1), date(2024, 3, 31))
        self.assertTrue(cree)
        self.assertEqual(serie.cle_cellule, CLE)
        self.assertEqual(serie.source_principale, "era5_land")
        # ERA5-Land ne fournit pas la pluie ni le vent : repli ERA5 documenté.
        self.assertEqual(serie.sources_variables["t_max"]["source"], "era5_land")
        self.assertEqual(serie.sources_variables["precip"]["source"], "era5")
        self.assertEqual(serie.sources_variables["vent_max"]["modele_api"], "era5")
        self.assertEqual(serie.unites["temperature_2m"], "°C")
        self.assertEqual(serie.fuseau, "Africa/Tunis")
        self.assertEqual(serie.nb_jours, 60)                    # 2024 bissextile
        self.assertTrue(serie.qualite["complete"])
        self.assertEqual(serie.derniere_date_complete, date(2024, 3, 31))
        self.assertTrue(serie.donnees_integres())
        jours = ingestion.charger_jours(serie)
        self.assertIn(date(2024, 2, 29), jours["dates"])

    def test_pas_de_double_import(self):
        importer(NatureSerie.RECENTE, date(2024, 1, 1), date(2024, 1, 31))
        archive = FausseArchive()
        serie, cree = importer(NatureSerie.RECENTE, date(2024, 1, 1), date(2024, 1, 31), archive)
        self.assertFalse(cree)
        self.assertEqual(SerieClimatique.objects.count(), 1)
        self.assertEqual(len(archive.appels), 2)               # seulement la sonde (1 jour × 2 modèles)
        self.assertTrue(all(a["start_date"] == a["end_date"] for a in archive.appels))

    def test_unite_inattendue_refusee(self):
        with self.assertRaisesMessage(ingestion.ErreurImport, "Unité inattendue"):
            importer(NatureSerie.RECENTE, date(2024, 1, 1), date(2024, 1, 31),
                     FausseArchive(unite_temperature="°F"))
        self.assertEqual(SerieClimatique.objects.count(), 0)

    def test_donnees_manquantes_declarees_jamais_comblees(self):
        trous = {(date(2024, 1, 31), "temperature_2m")}
        serie, _ = importer(NatureSerie.RECENTE, date(2024, 1, 1), date(2024, 1, 31),
                            FausseArchive(trous=trous))
        self.assertFalse(serie.qualite["complete"])
        self.assertEqual(serie.qualite["variables"]["t_max"]["jours_manquants"], 1)
        self.assertEqual(serie.derniere_date_complete, date(2024, 1, 30))
        self.assertIsNone(ingestion.charger_jours(serie)["valeurs"]["t_max"][-1])

    def test_serie_alteree_refusee(self):
        serie, _ = importer(NatureSerie.RECENTE, date(2024, 1, 1), date(2024, 1, 10))
        serie.donnees = b"altere"
        with self.assertRaisesMessage(ingestion.ErreurImport, "altérée"):
            ingestion.charger_jours(serie)

    def test_zone_rattachee_a_sa_cellule(self):
        importer(NatureSerie.HISTORIQUE, date(2024, 1, 1), date(2024, 1, 10))
        self.assertEqual(ingestion.cle_cellule_de_zone(creer_zone("Même point")), CLE)
        self.assertEqual(ingestion.cle_cellule_de_zone(creer_zone("Voisine", latitude=36.83, longitude=10.15)), CLE)
        self.assertIsNone(ingestion.cle_cellule_de_zone(creer_zone("Loin", latitude=35.0, longitude=9.0)))


# ---------------------------------------------------------------------------
# P2 — Références saisonnières
# ---------------------------------------------------------------------------

class ReferenceSaisonniereTest(TestCase):

    @classmethod
    def setUpTestData(cls):
        archive = FausseArchive()
        dates = [date(2011, 1, 1) + timedelta(days=i) for i in range(365 * 9 + 2)]
        cls.dates = dates
        jours = {"dates": dates, "valeurs": {v: [] for v in ingestion.VARIABLES_JOUR}}
        for d in dates:
            h = archive._jour(d)
            t = h["temperature_2m"]
            for v, x in (("t_min", t.min()), ("t_max", t.max()), ("t_moy", t.mean()),
                         ("hr_moy", h["relative_humidity_2m"].mean()), ("precip", h["precipitation"].sum()),
                         ("vent_max", h["wind_speed_10m"].max())):
                jours["valeurs"][v].append(float(x))
        cls.valeurs = ref.variables_derivees(ref.en_tableaux(jours))
        cls.reference = ref.construire_reference(dates, cls.valeurs, np.ones(len(dates), dtype=bool))

    def test_29_fevrier_rattache_au_28(self):
        self.assertEqual(ref.jour_climatologique(date(2024, 2, 29)), ref.jour_climatologique(date(2023, 2, 28)))
        self.assertEqual(ref.jour_climatologique(date(2024, 12, 31)), 365)
        self.assertEqual(ref.jour_climatologique(date(2023, 12, 31)), 365)

    def test_mediane_mad_et_centiles_coherents(self):
        juillet, janvier = ref.jour_climatologique(date(2023, 7, 20)), ref.jour_climatologique(date(2023, 1, 20))
        n_juillet = ref.normale(self.reference, "t_moy", juillet)
        n_janvier = ref.normale(self.reference, "t_moy", janvier)
        self.assertGreater(n_juillet["mediane"], n_janvier["mediane"] + 10)
        self.assertLess(n_juillet["p10"], n_juillet["mediane"])
        self.assertLess(n_juillet["mediane"], n_juillet["p90"])
        mad = float(self.reference["variables"]["t_moy"]["mad"][juillet - 1])
        self.assertTrue(0.5 < mad < 5)                         # σ synthétique ≈ 1,8 °C

    def test_ecart_robuste_et_rang(self):
        clim = ref.jour_climatologique(date(2023, 7, 20))
        mediane = ref.normale(self.reference, "t_max", clim)["mediane"]
        self.assertAlmostEqual(ref.ecart_robuste(self.reference, "t_max", clim, mediane), 0, delta=0.1)
        self.assertGreater(ref.ecart_robuste(self.reference, "t_max", clim, mediane + 10), 3)
        self.assertEqual(ref.rang_centile(self.reference, "t_max", clim, mediane + 40), 100.0)
        self.assertAlmostEqual(ref.rang_centile(self.reference, "t_max", clim, mediane), 50, delta=5)
        self.assertIsNone(ref.rang_centile(self.reference, "t_max", clim, None))

    def test_pluie_asymetrique(self):
        clim = ref.jour_climatologique(date(2023, 7, 20))
        seche = float(self.reference["variables"]["precip"]["part_seche"][clim - 1])
        self.assertGreater(seche, 0.4)
        self.assertEqual(ref.rang_centile(self.reference, "precip", clim, 0.0), round(100 * seche / 2, 2))
        self.assertGreater(ref.rang_centile(self.reference, "precip", clim, 30.0), 100 * seche)
        self.assertNotIn("precip", ref.VARIABLES_SYMETRIQUES)

    def test_caracteristiques(self):
        X, valide = var.matrice(self.dates, self.valeurs, self.reference)
        self.assertEqual(X.shape, (len(self.dates), len(var.NOMS)))
        self.assertTrue(np.all(np.abs(X[valide]) <= 8 + 1e-9))
        self.assertLess(abs(float(np.median(X[valide, var.NOMS.index("z_t_moy")]))), 0.3)
        neutre = var.neutraliser(X[:5], "t_max")
        self.assertEqual(neutre.shape, X[:5].shape)


# ---------------------------------------------------------------------------
# P3 / P4 / P5 / P8 — modèle, détection, décisions, suivi
# ---------------------------------------------------------------------------

class PipelineTest(TestCase):
    """Historique synthétique 2011–2022 (9 années d'apprentissage, 3
    d'évaluation), série récente 2023-01-01 → 2023-06-30 contenant une vague
    de chaleur sèche et venteuse injectée du 10 au 12 juin 2023."""

    @classmethod
    def setUpTestData(cls):
        cls.zone = creer_zone("Zone synthétique")
        cls.autre_zone = creer_zone("Zone hors cellule", latitude=33.0, longitude=8.0)
        cls.historique, _ = importer(NatureSerie.HISTORIQUE, date(2011, 1, 1), date(2022, 12, 31))
        cls.recente, _ = importer(NatureSerie.RECENTE, date(2023, 1, 1), date(2023, 6, 30),
                                  FausseArchive(vague=VAGUE))
        cls.modele = modele_if.entrainer(cls.historique, auteur="test")
        cls.admin = creer_utilisateur("admin_us511", "Mdp-test-511", is_staff=True)

    def adopter(self):
        return decisions.adopter_modele(self.modele, self.admin, "Test")

    def detecter(self):
        return detection.detecter_cellule(CLE, auteur="test", importer=False, donnee_de_test=True)

    # --- P3 ---------------------------------------------------------------

    def test_candidat_jamais_adopte_automatiquement(self):
        self.assertEqual(self.modele.decision, DecisionModele.CANDIDAT)
        self.assertFalse(self.modele.actif)
        self.assertTrue(JournalModeleIA.objects.filter(modele=self.modele, action=ActionModele.CREATION).exists())

    def test_decoupage_chronologique(self):
        p = self.modele.parametres
        self.assertEqual(p["annees_evaluation"], [2020, 2021, 2022])
        self.assertEqual(p["annees_apprentissage"][-1], 2019)
        self.assertEqual(self.modele.periode_fin, date(2019, 12, 31))
        dates = modele_if.lire_snapshot(self.modele)["dates"]
        self.assertLessEqual(max(dates), date(2019, 12, 31))

    def test_tracabilite_snapshot_fichier_versions(self):
        m = ModeleIA.objects.get(pk=self.modele.pk)
        self.assertTrue(m.snapshot_integre())
        self.assertEqual(len(m.empreinte_fichier), 64)
        self.assertEqual(m.random_state, modele_if.GRAINE)
        for cle in ("python", "scikit-learn", "numpy", "scipy", "joblib"):
            self.assertIn(cle, m.versions_bibliotheques)
        self.assertEqual(m.parametres["n_estimators"], modele_if.N_ARBRES)
        s = m.parametres["seuils_scores"]
        self.assertLess(s["information"], s["a_verifier"])
        self.assertLess(s["a_verifier"], s["importante"])

    def test_reproductibilite_depuis_snapshot(self):
        resultat = modele_if.verifier_reproductibilite(ModeleIA.objects.get(pk=self.modele.pk))
        self.assertTrue(resultat["identique"], resultat)

    def test_fichier_altere_refuse(self):
        m = ModeleIA.objects.get(pk=self.modele.pk)
        m.fichier = b"altere"
        with self.assertRaises(Exception):
            modele_if.charger(m)

    def test_evaluation_independante_et_comparaison(self):
        ev = self.modele.metriques["evaluation"]
        self.assertTrue(ev["disponible"])
        self.assertEqual(set(ev["methodes"]),
                         {"isolation_forest", "lof", "enveloppe_elliptique", "ecart_saisonnier_univarie"})
        foret = ev["methodes"]["isolation_forest"]
        self.assertEqual(set(foret["rappel"]), set(ev["types_injection"]))
        self.assertLess(foret["taux_signalement"], 0.05)
        self.assertGreater(foret["rappel"]["vague_de_chaleur"], 0.5)
        self.assertIn(ev["recommandation"], ("adoption_possible", "a_examiner"))
        self.assertIn("jamais enregistrées", ev["avertissement"])

    def test_refus_si_donnees_insuffisantes(self):
        courte, _ = importer(NatureSerie.HISTORIQUE, date(2018, 1, 1), date(2022, 12, 31))
        avant = ModeleIA.objects.count()
        with self.assertRaises(modele_if.DonneesInsuffisantes):
            modele_if.entrainer(courte, auteur="test")
        self.assertEqual(ModeleIA.objects.count(), avant)
        with self.assertRaises(modele_if.DonneesInsuffisantes):
            modele_if.entrainer(self.recente, auteur="test")

    def test_centile_et_seuils(self):
        grille = np.linspace(0.3, 0.7, len(modele_if.GRILLE_SCORES))
        self.assertEqual(modele_if.centile_score(grille, 0.1), 0.0)
        self.assertEqual(modele_if.centile_score(grille, 0.9), 100.0)
        s = modele_if.seuils_depuis(grille, (99.0, 99.7, 99.9))
        self.assertEqual(detection.gravite(s["importante"], s), GraviteAnomalie.IMPORTANTE)
        self.assertEqual(detection.gravite(s["a_verifier"], s), GraviteAnomalie.A_VERIFIER)
        self.assertEqual(detection.gravite(s["information"], s), GraviteAnomalie.INFORMATION)

    # --- P4 ---------------------------------------------------------------

    def test_aucune_detection_sans_modele_adopte(self):
        execution = self.detecter()
        self.assertEqual(execution.etat, EtatExecution.DONNEES_INSUFFISANTES)
        self.assertIn("Aucun modèle adopté", execution.message)
        self.assertEqual(AnomalieEnvironnementale.objects.count(), 0)

    def test_detection_de_la_vague_injectee(self):
        self.adopter()
        execution = self.detecter()
        self.assertEqual(execution.etat, EtatExecution.TERMINEE)
        self.assertEqual(execution.resume["derniere_date_disponible"], "2023-06-30")
        self.assertEqual(execution.resume["zones"], [self.zone.pk])      # zone hors cellule ignorée
        vague = [a for a in AnomalieEnvironnementale.objects.filter(execution=execution)
                 if a.valeurs["debut_local"] <= VAGUE[1].isoformat()
                 and a.valeurs["fin_locale"] >= VAGUE[0].isoformat()]
        self.assertEqual(len(vague), 1, [a.valeurs["debut_local"] for a in
                                         AnomalieEnvironnementale.objects.all()])
        a = vague[0]
        self.assertTrue(a.donnee_de_test)
        self.assertEqual(a.zone, self.zone)
        self.assertEqual(a.famille, FamilleAnomalie.METEO)
        self.assertEqual(a.methode, MethodeDetection.ISOLATION_FOREST)
        self.assertEqual(a.statut, StatutAnomalie.NOUVELLE)
        self.assertEqual(a.modele_id, self.modele.pk)
        self.assertGreaterEqual(a.score, a.bornes["seuils_scores"]["information"])
        self.assertTrue(0 <= a.centile <= 100)
        self.assertAlmostEqual(sum(a.contributions.values()), 100, delta=1)
        t_max = a.valeurs["variables"]["t_max"]
        self.assertGreater(t_max["observee"], t_max["p90"])         # vague de chaleur visible
        # Moment : minuit local du premier jour (fuseau de la série).
        self.assertEqual(timezone.localtime(a.moment_concerne).date().isoformat(), a.valeurs["debut_local"])
        self.assertEqual(a.valeurs["sources_variables"]["precip"]["source"], "era5")

    def test_explication_fidele_et_prudente(self):
        self.adopter()
        self.detecter()
        for a in AnomalieEnvironnementale.objects.all():
            texte = a.explication
            self.assertEqual(a.valeurs["source_explication"], "automatique")
            self.assertIn("pas nécessairement dangereuse", texte)
            self.assertIn("Isolation Forest v1", texte)
            self.assertIn(f"{a.score:.3f}".replace(".", ","), texte)
            self.assertNotRegex(texte.replace("pas nécessairement dangereuse", ""), r"(?i)danger|alerte")
            self.assertTrue(a.recommandation)

    def test_pas_de_doublon(self):
        self.adopter()
        premiere = self.detecter()
        n = AnomalieEnvironnementale.objects.count()
        self.assertGreater(n, 0)
        seconde = self.detecter()
        self.assertEqual(AnomalieEnvironnementale.objects.count(), n)
        self.assertEqual(seconde.resume["anomalies_creees"], 0)
        self.assertEqual(seconde.resume["deja_connues"], premiere.resume["anomalies_creees"])

    def test_groq_indisponible_sans_effet(self):
        self.adopter()
        with mock.patch.object(expl.explication_llm, "groq_configure", return_value=False):
            execution = detection.detecter_cellule(CLE, importer=False, groq=True, donnee_de_test=True)
        self.assertEqual(execution.etat, EtatExecution.TERMINEE)
        self.assertTrue(all(a.valeurs["source_explication"] == "automatique"
                            for a in execution.anomalies.all()))

    def test_detection_sans_effet_sur_les_alertes(self):
        """Les alertes de danger (US 5.10) sont calculées sans les anomalies."""
        from . import regles_apicoles
        zones = list(Environnement.objects.all())
        avant = repr(regles_apicoles.zones_a_surveiller(zones))
        self.adopter()
        self.detecter()
        self.assertEqual(repr(regles_apicoles.zones_a_surveiller(list(Environnement.objects.all()))), avant)

    # --- P5 : décisions et gouvernance -------------------------------------

    def test_decisions_tracees(self):
        self.adopter()
        self.detecter()
        a = AnomalieEnvironnementale.objects.first()
        with self.assertRaisesMessage(decisions.DecisionRefusee, "commentaire"):
            decisions.changer_statut(a, StatutAnomalie.ARTEFACT, self.admin, "")
        decisions.changer_statut(a, StatutAnomalie.CONFIRMEE, self.admin, "Vu sur le terrain")
        with self.assertRaises(decisions.DecisionRefusee):
            decisions.changer_statut(a, StatutAnomalie.CONFIRMEE, self.admin)
        decisions.changer_statut(a, StatutAnomalie.TRAITEE, self.admin)
        historique = list(DecisionAnomalie.objects.filter(anomalie=a).order_by("decidee_le", "pk"))
        self.assertEqual([(d.ancien_statut, d.nouveau_statut) for d in historique],
                         [("nouvelle", "confirmee"), ("confirmee", "traitee")])
        self.assertEqual(historique[0].auteur, "admin_us511")
        self.assertEqual(historique[0].commentaire, "Vu sur le terrain")
        a.refresh_from_db()
        self.assertEqual(a.statut, StatutAnomalie.TRAITEE)

    def test_gouvernance_des_versions(self):
        with self.assertRaisesMessage(decisions.DecisionRefusee, "commentaire"):
            decisions.rejeter_modele(self.modele, self.admin, " ")
        self.adopter()
        self.assertEqual(detection.modele_actif(CLE).pk, self.modele.pk)
        with self.assertRaises(decisions.DecisionRefusee):
            decisions.adopter_modele(self.modele, self.admin)          # déjà adopté
        decisions.desactiver_modele(self.modele, self.admin, "Pause")
        self.assertIsNone(detection.modele_actif(CLE))
        actions = list(JournalModeleIA.objects.filter(modele=self.modele).values_list("action", flat=True))
        self.assertEqual(sorted(actions), sorted([ActionModele.CREATION, ActionModele.ADOPTION,
                                                  ActionModele.DESACTIVATION]))

    # --- P8 : suivi et recalibrage -----------------------------------------

    def test_suivi_et_recalibrage_propose_jamais_applique(self):
        self.adopter()
        self.detecter()
        anomalies = list(AnomalieEnvironnementale.objects.filter(modele=self.modele))
        ind = suivi.indicateurs(self.modele)
        self.assertEqual(ind["anomalies"], len(anomalies))
        self.assertIsNone(ind["precision_observee"])
        self.assertEqual(suivi.proposition(self.modele, ind)["type"], "aucune")
        # Simulation de décisions humaines (test) : trop d'artefacts.
        with mock.patch.object(suivi, "DECISIONS_MIN", 1):
            decisions.changer_statut(anomalies[0], StatutAnomalie.ARTEFACT, self.admin, "Faux positif (test)")
            ind = suivi.indicateurs(self.modele)
            self.assertEqual(ind["taux_faux_positifs"], 1.0)
            self.assertEqual(suivi.proposition(self.modele, ind)["type"], "relever_seuil")
        self.assertEqual(ModeleIA.objects.get(pk=self.modele.pk).seuil, self.modele.seuil)

        nouveau = suivi.creer_version_recalibree(self.modele, "admin_us511")
        self.assertEqual(nouveau.version, 2)
        self.assertEqual(nouveau.decision, DecisionModele.CANDIDAT)
        self.assertFalse(nouveau.actif)
        self.assertEqual(nouveau.parametres["centiles_seuils"][0], suivi.CENTILE_RECALIBRE)
        self.assertGreater(nouveau.seuil, self.modele.seuil)
        self.assertEqual(detection.modele_actif(CLE).pk, self.modele.pk)  # v1 reste active
        self.assertTrue(JournalModeleIA.objects.filter(modele=self.modele,
                                                       action=ActionModele.RECALIBRAGE).exists())

    # --- P5 / P6 : interfaces ----------------------------------------------

    def test_interfaces_fo_bo(self):
        self.adopter()
        self.detecter()
        a = AnomalieEnvironnementale.objects.first()
        client = self.client
        for url in (reverse("environnement:anomalies"),
                    reverse("environnement:anomalies") + f"?zone={self.zone.pk}&gravite=importante",
                    reverse("environnement:anomalie_detail", args=[a.pk])):
            reponse = client.get(url)
            self.assertEqual(reponse.status_code, 200, url)
            contenu = reponse.content.decode()
            self.assertEqual(contenu.count("data-env-racine>"), 1)
            self.assertIn("pas nécessairement dangereuse", contenu)
        detail = client.get(reverse("environnement:anomalie_detail", args=[a.pk])).content.decode()
        self.assertIn("ano-donnees-graphiques", detail)
        self.assertIn("Isolation Forest", detail)

        client.force_login(self.admin)
        for url in (reverse("environnement_bo:anomalies"),
                    reverse("environnement_bo:anomalies") + "?statut=nouvelle&famille=meteo&q=synth",
                    reverse("environnement_bo:anomalie_detail", args=[a.pk]),
                    reverse("environnement_bo:anomalies_modeles"),
                    reverse("environnement_bo:anomalies_modele_detail", args=[self.modele.pk])):
            reponse = client.get(url)
            self.assertEqual(reponse.status_code, 200, url)
            self.assertEqual(reponse.content.decode().count("data-env-racine>"), 1, url)

    def test_artefacts_masques_en_front_office(self):
        self.adopter()
        self.detecter()
        a = AnomalieEnvironnementale.objects.first()
        decisions.changer_statut(a, StatutAnomalie.ARTEFACT, self.admin, "Artefact (test)")
        self.assertEqual(self.client.get(reverse("environnement:anomalie_detail", args=[a.pk])).status_code, 404)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("environnement_bo:anomalie_detail", args=[a.pk])).status_code, 200)

    def test_permissions_ecriture(self):
        self.adopter()
        self.detecter()
        a = AnomalieEnvironnementale.objects.first()
        url = reverse("environnement_bo:anomalie_decision", args=[a.pk])
        donnees = {"statut": StatutAnomalie.CONFIRMEE, "commentaire": "x"}
        self.assertEqual(self.client.post(url, donnees).status_code, 302)        # visiteur → connexion
        apiculteur = creer_utilisateur("apiculteur_us511", "Mdp-test-511")
        self.client.force_login(apiculteur)
        self.assertEqual(self.client.post(url, donnees).status_code, 403)
        self.assertEqual(self.client.post(reverse("environnement_bo:anomalies_modele_action",
                                                  args=[self.modele.pk]), {"action": "desactiver"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("environnement_bo:anomalies_detecter")).status_code, 403)
        self.assertEqual(DecisionAnomalie.objects.count(), 0)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)                  # POST uniquement
        self.client.post(url, {"statut": StatutAnomalie.ARTEFACT, "commentaire": ""})
        self.assertEqual(DecisionAnomalie.objects.count(), 0)                    # rejet sans commentaire refusé
        self.client.post(url, donnees)
        self.assertEqual(DecisionAnomalie.objects.get().auteur, "admin_us511")

    def test_action_modele_en_back_office(self):
        self.client.force_login(self.admin)
        url = reverse("environnement_bo:anomalies_modele_action", args=[self.modele.pk])
        self.client.post(url, {"action": "rejeter", "commentaire": ""})
        self.assertEqual(ModeleIA.objects.get(pk=self.modele.pk).decision, DecisionModele.CANDIDAT)
        self.client.post(url, {"action": "adopter", "commentaire": "Évaluation examinée"})
        m = ModeleIA.objects.get(pk=self.modele.pk)
        self.assertTrue(m.actif)
        self.assertEqual(m.decision, DecisionModele.ADOPTE)


class EpisodesTest(TestCase):

    def test_jours_consecutifs_regroupes(self):
        d = [date(2023, 6, 1) + timedelta(days=i) for i in range(8)]
        signales = [False, True, True, False, True, False, True, True]
        self.assertEqual(detection.episodes(d, signales), [(1, 2), (4, 4), (6, 7)])

    def test_trou_de_date_coupe_l_episode(self):
        d = [date(2023, 6, 1), date(2023, 6, 2), date(2023, 6, 5)]
        self.assertEqual(detection.episodes(d, [True, True, True]), [(0, 1), (2, 2)])


class ReformulationTest(TestCase):

    ORIGINAL = ("Le 10/06/2023, la combinaison des conditions météorologiques est inhabituelle pour la "
                "saison. Score d'anomalie : 0,712, supérieur à 99,9 % des jours de la période "
                "d'apprentissage (2011–2019) du modèle Isolation Forest v1. "
                "Une anomalie est une situation inhabituelle, pas nécessairement dangereuse.")

    def test_reformulation_fidele_acceptee(self):
        propose = ("Le 10/06/2023, la météo était inhabituelle pour la saison (score 0,712, plus élevé "
                   "que 99,9 % des jours de 2011–2019, modèle v1). C'est inhabituel, pas nécessairement dangereux.")
        self.assertTrue(expl.reformulation_fidele(self.ORIGINAL, propose))

    def test_nombre_ajoute_ou_danger_refuse(self):
        self.assertFalse(expl.reformulation_fidele(
            self.ORIGINAL, "Score 0,712 avec 45 °C : inhabituel, pas nécessairement dangereux."))
        self.assertFalse(expl.reformulation_fidele(
            self.ORIGINAL, "Score 0,712 : situation inhabituelle et dangereuse pour les ruches."))
        self.assertFalse(expl.reformulation_fidele(self.ORIGINAL, "Rien d'inhabituel."))

    def test_centile_jamais_arrondi_a_100(self):
        self.assertEqual(expl.centile_tronque(99.99), 99.9)
        self.assertEqual(expl.mesure_dominante({g: 0 for g in var.GROUPES} | {next(iter(var.GROUPES)): 100}),
                         expl.MESURE_GROUPE[next(iter(var.GROUPES))])


# ---------------------------------------------------------------------------
# P7 — Contrôle des relevés saisis (règles, jamais de ML, jamais de correction)
# ---------------------------------------------------------------------------

class ControleSaisiesTest(TestCase):

    def test_regles_et_incoherences(self):
        zone = creer_zone("Saisie douteuse", temperature=55.0, humidite=20.0, precipitation=12.0)
        execution = controle_saisies.controler_saisies(auteur="test", donnee_de_test=True)
        self.assertEqual(execution.type, TypeExecution.SAISIES)
        anomalies = AnomalieEnvironnementale.objects.filter(zone=zone, famille=FamilleAnomalie.SAISIE)
        regles = set(a.valeurs["regle"] for a in anomalies)
        self.assertIn("temperature_exceptionnelle", regles)
        self.assertIn("pluie_et_air_sec", regles)
        self.assertTrue(all(a.methode != MethodeDetection.ISOLATION_FOREST for a in anomalies))
        self.assertIsNone(anomalies.first().modele)
        zone.refresh_from_db()
        self.assertEqual((zone.temperature, zone.humidite, zone.precipitation), (55.0, 20.0, 12.0))
        # Pas de doublon.
        deuxieme = controle_saisies.controler_saisies(auteur="test", donnee_de_test=True)
        self.assertEqual(deuxieme.resume["anomalies_creees"], 0)

    def test_releve_normal_sans_signalement(self):
        creer_zone("Saisie normale")
        execution = controle_saisies.controler_saisies(donnee_de_test=True)
        self.assertEqual(execution.resume["anomalies_creees"], 0)
        self.assertEqual(execution.resume["zones_sans_reanalyse_du_jour"], 1)

    def test_historique_et_variation_brusque(self):
        zone = creer_zone("Variation", temperature=12.0)
        self.assertEqual(ReleveZone.objects.filter(zone=zone).count(), 1)
        zone.temperature = 38.0
        zone.dateMesure = timezone.now()
        zone.save()
        self.assertEqual(ReleveZone.objects.filter(zone=zone).count(), 2)
        regles = [s["regle"] for s in controle_saisies.controles_variation(zone)]
        self.assertIn("variation_temperature", regles)

    def test_comparaison_reanalyse_du_jour(self):
        importer(NatureSerie.RECENTE, date(2024, 7, 1), date(2024, 7, 10))
        moment = timezone.make_aware(datetime(2024, 7, 5, 12, 0))
        zone = creer_zone("Écart réanalyse", temperature=5.0, dateMesure=moment)
        ecarts, raison = controle_saisies.controles_reanalyse(zone)
        self.assertEqual(raison, "")
        self.assertIn("ecart_temperature_reanalyse", [s["regle"] for s in ecarts])


class CommandesTest(TestCase):

    def test_commande_detection_sans_cellule(self):
        sortie = BytesIO()
        call_command("detecter_anomalies_environnement", "--sans-import",
                     stdout=mock.MagicMock(write=lambda s: sortie.write(s.encode())))
        self.assertEqual(ExecutionDetection.objects.count(), 0)

    def test_pages_vides(self):
        reponse = self.client.get(reverse("environnement:anomalies"))
        self.assertContains(reponse, "Aucune anomalie")
        self.assertContains(reponse, "pas nécessairement dangereuse")
        zone = creer_zone("Sans cellule")
        reponse = self.client.get(reverse("environnement:anomalies") + f"?zone={zone.pk}")
        self.assertContains(reponse, "Données insuffisantes")
        detail = self.client.get(reverse("environnement:detail", args=[zone.pk]))
        self.assertContains(detail, "data-lien-anomalies-zone")
