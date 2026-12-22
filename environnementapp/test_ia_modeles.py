"""Tests du socle de données IA (US 5.10 / 5.11) : modèles, contraintes,
protection des snapshots et migration 0002 (uuidZone).

Toutes les opérations ont lieu dans la base de test créée par Django.
"""

import uuid
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .forms import EnvironnementForm
from .models import (
    AnomalieEnvironnementale,
    ClasseEvaluation,
    ClimatReference,
    ComparaisonZones,
    DecisionModele,
    DonneeProtegeeError,
    Environnement,
    EvaluationZone,
    FamilleAnomalie,
    GraviteAnomalie,
    MesureAnomalie,
    MethodeDetection,
    ModeleIA,
    SnapshotAltereError,
    SourceClimat,
    SourceObservation,
    TypeDonnees,
    TypeModeleIA,
    empreinte_json,
    empreinte_octets,
)


def creer_zone(nom, **kw):
    valeurs = dict(
        nomZone=nom, latitude=36.8, longitude=10.2, surface=2.0,
        temperature=20.0, humidite=50.0, precipitation=0.0, vitesseVent=10.0,
        dateMesure=timezone.now() - timedelta(hours=1),
    )
    valeurs.update(kw)
    return Environnement.objects.create(**valeurs)


SNAPSHOT_PREFERENCES = {
    "format": "pref-json-1",
    "version_criteres": "crit-1.0",
    "ordre_criteres": ["floraison", "climat", "risque", "vegetation", "extremes", "surface"],
    "etats": {"e1": {"zone": "u1", "s": [1.0, 0.62, 0.6, 0.9, 0.97, 0.4]}},
    "jugements": [],
    "controles": [],
    "exclus": [],
}


def creer_modele_preferences(version=1, **kw):
    valeurs = dict(
        type=TypeModeleIA.PREFERENCES, version=version,
        algorithme="bradley_terry_contraint", version_algorithme="1.0",
        version_pretraitement="pre-1.0", variables=SNAPSHOT_PREFERENCES["ordre_criteres"],
        parametres={"lambda": 1.0}, random_state=42,
        versions_bibliotheques={"scikit-learn": "1.9.1"},
        jeu_donnees=SNAPSHOT_PREFERENCES, format_jeu_donnees="pref-json-1",
        nb_exemples=0,
    )
    valeurs.update(kw)
    modele = ModeleIA(**valeurs)
    modele.save()
    return modele


def creer_modele_if(version=1, fichier=b"joblib-test", **kw):
    valeurs = dict(
        type=TypeModeleIA.ISOLATION_FOREST, cle_cellule="36.75_10.25", version=version,
        algorithme="isolation_forest", version_algorithme="1.0",
        version_pretraitement="pre-1.0", variables=["temperature", "humidite"],
        parametres={"n_estimators": 100, "max_samples": 256}, random_state=42,
        jeu_donnees_binaire=b"snapshot-era5-int16", format_jeu_donnees="era5-int16-npz-1",
        nb_exemples=10, fichier=fichier,
    )
    valeurs.update(kw)
    modele = ModeleIA(**valeurs)
    modele.save()
    return modele


class UuidZoneTest(TestCase):

    def test_chaque_zone_recoit_un_uuid_distinct(self):
        a, b = creer_zone("Zone A"), creer_zone("Zone B")
        self.assertIsInstance(a.uuidZone, uuid.UUID)
        self.assertNotEqual(a.uuidZone, b.uuidZone)

    def test_uuid_absent_des_formulaires_et_id_zone_reste_cle_primaire(self):
        self.assertNotIn("uuidZone", EnvironnementForm().fields)
        self.assertEqual(Environnement._meta.pk.name, "idZone")

    def test_uuid_unique_en_base(self):
        a = creer_zone("Zone A")
        with self.assertRaises(IntegrityError), transaction.atomic():
            creer_zone("Zone B", uuidZone=a.uuidZone)


class ModeleIAProtectionTest(TestCase):

    def test_empreinte_calculee_a_la_creation(self):
        modele = creer_modele_preferences()
        self.assertEqual(modele.empreinte_donnees, empreinte_json(SNAPSHOT_PREFERENCES))
        self.assertTrue(modele.snapshot_integre())
        modele.exiger_snapshot_integre()

    def test_empreinte_fournie_incorrecte_refusee(self):
        with self.assertRaises(SnapshotAltereError):
            creer_modele_preferences(empreinte_donnees="0" * 64)

    def test_champs_figes_non_modifiables_par_save(self):
        modele = creer_modele_preferences()
        modele.jeu_donnees = {"falsifie": True}
        modele.parametres = {"lambda": 99}
        modele.save()  # n'écrit que les champs autorisés
        relu = ModeleIA.objects.get(pk=modele.pk)
        self.assertEqual(relu.jeu_donnees, SNAPSHOT_PREFERENCES)
        self.assertEqual(relu.parametres, {"lambda": 1.0})
        with self.assertRaises(DonneeProtegeeError):
            modele.save(update_fields=["jeu_donnees"])

    def test_champs_autorises_modifiables(self):
        modele = creer_modele_preferences()
        modele.decision = DecisionModele.ADOPTE
        modele.actif = True
        modele.save()
        relu = ModeleIA.objects.get(pk=modele.pk)
        self.assertTrue(relu.actif)
        self.assertEqual(relu.decision, DecisionModele.ADOPTE)

    def test_update_bulk_et_suppression_refuses(self):
        modele = creer_modele_preferences()
        with self.assertRaises(DonneeProtegeeError):
            ModeleIA.objects.filter(pk=modele.pk).update(jeu_donnees={"x": 1})
        with self.assertRaises(DonneeProtegeeError):
            ModeleIA.objects.bulk_update([modele], ["parametres"])
        with self.assertRaises(DonneeProtegeeError):
            ModeleIA.objects.bulk_create([ModeleIA()])
        with self.assertRaises(DonneeProtegeeError):
            ModeleIA.objects.filter(pk=modele.pk).delete()
        with self.assertRaises(DonneeProtegeeError):
            modele.delete()
        self.assertEqual(
            ModeleIA.objects.filter(pk=modele.pk).update(decision=DecisionModele.REJETE), 1
        )

    def test_modification_directe_en_base_detectee(self):
        modele = creer_modele_preferences()
        with connection.cursor() as curseur:
            curseur.execute(
                "UPDATE environnement_modele_ia SET jeu_donnees = %s WHERE id = %s",
                ['{"falsifie": true}', modele.pk],
            )
        relu = ModeleIA.objects.get(pk=modele.pk)
        self.assertFalse(relu.snapshot_integre())
        with self.assertRaises(SnapshotAltereError):
            relu.exiger_snapshot_integre()

    def test_binaires_charges_a_la_demande(self):
        creer_modele_if()
        relu = ModeleIA.objects.get()
        self.assertEqual(relu.get_deferred_fields(), {"jeu_donnees_binaire", "fichier"})
        self.assertEqual(bytes(relu.jeu_donnees_binaire), b"snapshot-era5-int16")

    def test_purge_du_fichier_conserve_le_snapshot(self):
        modele = creer_modele_if()
        self.assertEqual(modele.empreinte_fichier, empreinte_octets(b"joblib-test"))
        self.assertEqual(modele.taille_octets, len(b"joblib-test"))

        modele.fichier = None
        modele.save(update_fields=["fichier"])
        relu = ModeleIA.objects.get(pk=modele.pk)
        self.assertIsNone(relu.fichier)
        self.assertEqual(relu.empreinte_fichier, "")
        self.assertIsNone(relu.taille_octets)
        self.assertTrue(relu.snapshot_integre())

    def test_contraintes_de_coherence(self):
        cas = {
            "préférences hors portée globale":
                lambda: creer_modele_preferences(cle_cellule="36.75_10.25"),
            "actif sans être adopté":
                lambda: creer_modele_preferences(actif=True),
            "Isolation Forest actif sans fichier":
                lambda: creer_modele_if(fichier=None, actif=True,
                                        decision=DecisionModele.ADOPTE),
        }
        for nom, creer in cas.items():
            with self.subTest(nom), self.assertRaises(IntegrityError), transaction.atomic():
                creer()

    def test_un_seul_modele_actif_par_type_et_cellule(self):
        creer_modele_preferences(version=1, actif=True, decision=DecisionModele.ADOPTE)
        with self.assertRaises(IntegrityError), transaction.atomic():
            creer_modele_preferences(version=2, actif=True, decision=DecisionModele.ADOPTE)


class ComparaisonZonesTest(TestCase):

    def setUp(self):
        z1, z2 = creer_zone("Zone 1"), creer_zone("Zone 2")
        self.a, self.b = sorted([z1, z2], key=lambda z: z.uuidZone)
        self.session = uuid.uuid4()

    def comparaison(self, **kw):
        valeurs = dict(
            zone_a=self.a, zone_b=self.b,
            zone_a_uuid=self.a.uuidZone, zone_b_uuid=self.b.uuidZone,
            zone_a_ref=self.a.pk, zone_b_ref=self.b.pk,
            zone_a_nom=self.a.nomZone, zone_b_nom=self.b.nomZone,
            zone_a_latitude=36.8, zone_a_longitude=10.2,
            zone_b_latitude=36.8, zone_b_longitude=10.2,
            criteres_a={"floraison": 1.0}, criteres_b={"floraison": 0.35},
            version_criteres="crit-1.0", choix="a", juge="J1", session=self.session,
        )
        valeurs.update(kw)
        objet = ComparaisonZones(**valeurs)
        objet.save()
        return objet

    def test_ordre_fixe_des_zones(self):
        with self.assertRaises(ValidationError):
            self.comparaison(zone_a_uuid=self.b.uuidZone, zone_b_uuid=self.a.uuidZone)

    def test_meme_paire_reposee_en_controle_sans_violer_l_unicite(self):
        initial = self.comparaison()
        controle = self.comparaison(est_controle=True, controle_de=initial,
                                    affichage_inverse=True, choix="b")
        self.assertEqual(list(initial.controles.all()), [controle])
        # Un second jugement INITIAL de la même paire dans la même session est refusé.
        with self.assertRaises(ValidationError):
            self.comparaison()
        # Un second contrôle du même jugement initial aussi.
        with self.assertRaises(ValidationError):
            self.comparaison(est_controle=True, controle_de=initial)

    def test_controle_incoherent_refuse(self):
        initial = self.comparaison()
        for nom, kw in {
            "autre juge": {"juge": "J2"},
            "autre session": {"session": uuid.uuid4()},
            "sans jugement initial": {"controle_de": None},
        }.items():
            valeurs = {"est_controle": True, "controle_de": initial, **kw}
            with self.subTest(nom), self.assertRaises(ValidationError):
                self.comparaison(**valeurs)

    def test_comparaisons_immuables(self):
        initial = self.comparaison()
        initial.choix = "b"
        with self.assertRaises(DonneeProtegeeError):
            initial.save()
        with self.assertRaises(DonneeProtegeeError):
            ComparaisonZones.objects.update(choix="b")
        with self.assertRaises(DonneeProtegeeError):
            ComparaisonZones.objects.all().delete()
        with self.assertRaises(DonneeProtegeeError):
            initial.delete()

    def test_comparaison_conservee_apres_suppression_d_une_zone(self):
        initial = self.comparaison()
        uuid_a, nom_a = self.a.uuidZone, self.a.nomZone
        self.a.delete()
        relu = ComparaisonZones.objects.get(pk=initial.pk)
        self.assertIsNone(relu.zone_a)
        self.assertEqual(relu.zone_b, self.b)
        self.assertEqual(relu.zone_a_uuid, uuid_a)
        self.assertEqual(relu.zone_a_nom, nom_a)
        self.assertEqual(relu.criteres_a, {"floraison": 1.0})


class EvaluationEtAnomalieTest(TestCase):

    def setUp(self):
        self.zone = creer_zone("Zone évaluée")
        self.climat = ClimatReference.objects.create(
            source=SourceClimat.ERA5, latitude_grille=36.75, longitude_grille=10.25,
            periode_debut=date(2016, 1, 1), periode_fin=date(2023, 12, 31), active=True,
        )
        self.moment = timezone.now() - timedelta(days=10)

    def evaluation(self, **kw):
        valeurs = dict(zone=self.zone, climat=self.climat, score=72.5,
                       classe=ClasseEvaluation.FAVORABLE, fiabilite=90, completude=100,
                       version_formule="f-1.0")
        valeurs.update(kw)
        return EvaluationZone.objects.create(**valeurs)

    def anomalie(self, **kw):
        valeurs = dict(
            zone=self.zone, famille=FamilleAnomalie.METEO,
            type_donnees=TypeDonnees.REANALYSE, source_observation=SourceObservation.ERA5,
            modele_meteo="era5", methode=MethodeDetection.ZSCORE,
            mesure=MesureAnomalie.TEMPERATURE,
            moment_concerne=self.moment,
            gravite=GraviteAnomalie.INFORMATION, explication="Température inhabituelle.",
        )
        valeurs.update(kw)
        return AnomalieEnvironnementale.objects.create(**valeurs)

    def test_contraintes_de_l_evaluation(self):
        self.evaluation(score=None, classe=ClasseEvaluation.DONNEES_INSUFFISANTES)
        for nom, kw in {
            "score > 100": {"score": 120},
            "fiabilité < 0": {"fiabilite": -1},
            "sans score mais classe favorable": {"score": None},
        }.items():
            with self.subTest(nom), self.assertRaises(IntegrityError), transaction.atomic():
                self.evaluation(**kw)

    def test_contraintes_de_l_anomalie(self):
        self.anomalie()
        futur = timezone.now() + timedelta(days=2)
        for nom, kw in {
            "saisie avec source ERA5": {"famille": FamilleAnomalie.SAISIE},
            "réanalyse présentée comme prévision":
                {"type_donnees": TypeDonnees.PREVISION,
                 "date_emission_prevision": timezone.now()},
            "prévision sans date d'émission":
                {"type_donnees": TypeDonnees.PREVISION,
                 "source_observation": SourceObservation.OPEN_METEO_PREVISION},
            "réanalyse dans le futur": {"moment_concerne": futur},
            "doublon": {},
        }.items():
            with self.subTest(nom), self.assertRaises(IntegrityError), transaction.atomic():
                self.anomalie(**kw)

    def test_previsions_distinctes_par_date_d_emission(self):
        moment = timezone.now() + timedelta(days=1)
        for heures in (0, 6):
            self.anomalie(type_donnees=TypeDonnees.PREVISION,
                          source_observation=SourceObservation.OPEN_METEO_PREVISION,
                          modele_meteo="best_match", moment_concerne=moment,
                          date_emission_prevision=timezone.now() - timedelta(hours=heures))
        self.assertEqual(AnomalieEnvironnementale.objects.count(), 2)

    def test_suppression_zone_et_reference_climatique(self):
        evaluation = self.evaluation()
        anomalie = self.anomalie(climat=self.climat)
        # Ancienne référence supprimée (cas exceptionnel) : les résultats restent.
        self.climat.delete()
        evaluation.refresh_from_db()
        anomalie.refresh_from_db()
        self.assertIsNone(evaluation.climat)
        self.assertIsNone(anomalie.climat)
        # Zone supprimée : ses évaluations et anomalies partent avec elle.
        self.zone.delete()
        self.assertFalse(EvaluationZone.objects.exists())
        self.assertFalse(AnomalieEnvironnementale.objects.exists())

    def test_une_seule_reference_active_par_cellule(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ClimatReference.objects.create(
                source=SourceClimat.ERA5, latitude_grille=36.75, longitude_grille=10.25,
                periode_debut=date(2017, 1, 1), periode_fin=date(2024, 12, 31), active=True,
            )
        ClimatReference.objects.create(
            source=SourceClimat.ERA5, latitude_grille=36.75, longitude_grille=10.25,
            periode_debut=date(2017, 1, 1), periode_fin=date(2024, 12, 31), active=False,
        )
        self.assertEqual(ClimatReference.objects.count(), 2)


class AdministrationLectureSeuleTest(TestCase):

    def setUp(self):
        from .utils_tests import creer_utilisateur

        self.admin = creer_utilisateur(
            "admin_ia_test", "MotDePasse-Test-123", is_staff=True, is_superuser=True
        )
        self.client = Client()
        self.client.force_login(self.admin)

    def test_modeles_ia_consultables_mais_non_modifiables(self):
        modele = creer_modele_preferences()
        for nom in ("climatreference", "modeleia", "comparaisonzones",
                    "evaluationzone", "anomalieenvironnementale"):
            with self.subTest(nom):
                liste = self.client.get(reverse(f"admin:environnementapp_{nom}_changelist"))
                self.assertEqual(liste.status_code, 200)
                self.assertEqual(
                    self.client.get(reverse(f"admin:environnementapp_{nom}_add")).status_code,
                    403,
                )
        url = reverse("admin:environnementapp_modeleia_change", args=[modele.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"cle_cellule": "falsifie"})
        self.assertEqual(ModeleIA.objects.get(pk=modele.pk).cle_cellule, "global")
        suppression = reverse("admin:environnementapp_modeleia_delete", args=[modele.pk])
        self.assertEqual(self.client.post(suppression, {"post": "yes"}).status_code, 403)
        self.assertTrue(ModeleIA.objects.filter(pk=modele.pk).exists())


class MigrationUuidZoneTest(TransactionTestCase):
    """La migration 0002 donne un UUID distinct à chaque zone EXISTANTE.

    Exécutée dans la base de test : retour à 0001, création de zones sans
    UUID, application de 0002, puis retour à l'état final.
    """

    avant = [("environnementapp", "0001_initial")]
    apres = [("environnementapp", "0002_environnement_uuidzone")]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_uuid_distincts_pour_les_zones_existantes(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.avant)
        anciens = executor.loader.project_state(self.avant).apps
        Ancien = anciens.get_model("environnementapp", "Environnement")
        for i in range(5):
            Ancien.objects.create(
                nomZone=f"Zone {i}", latitude=36.8, longitude=10.2, surface=1.0,
                temperature=20.0, humidite=50.0,
            )
        ids_avant = sorted(Ancien.objects.values_list("pk", flat=True))

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.apres)
        nouveaux = executor.loader.project_state(self.apres).apps
        Nouveau = nouveaux.get_model("environnementapp", "Environnement")
        lignes = list(Nouveau.objects.values_list("pk", "uuidZone"))

        self.assertEqual(sorted(pk for pk, _ in lignes), ids_avant)
        uuids = [u for _, u in lignes]
        self.assertTrue(all(u is not None for u in uuids))
        self.assertEqual(len(set(uuids)), len(uuids))
