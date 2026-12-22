"""US 5.11 — P0 : tables de traçabilité et de gouvernance (migration 0004).

Toutes les données créées ici sont des données de TEST (base de test Django).
"""

from datetime import date, timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from .models import (
    ActionModele,
    AnomalieEnvironnementale,
    ClimatReference,
    DecisionAnomalie,
    DonneeProtegeeError,
    EtatExecution,
    ExecutionDetection,
    FamilleAnomalie,
    GraviteAnomalie,
    JournalModeleIA,
    MesureAnomalie,
    MethodeDetection,
    NatureSerie,
    OrigineReleve,
    ReleveZone,
    SerieClimatique,
    SourceClimat,
    SourceObservation,
    StatutAnomalie,
    TypeDonnees,
    TypeExecution,
    empreinte_octets,
)
from .test_ia_modeles import creer_modele_if, creer_zone


def creer_serie(**kw):
    valeurs = dict(
        nature=NatureSerie.RECENTE, source_principale=SourceClimat.ERA5_LAND,
        cle_cellule="era5_land_36.80_10.20", latitude_grille=36.8, longitude_grille=10.2,
        latitude_demandee=36.8, longitude_demandee=10.2,
        periode_debut=date(2026, 1, 1), periode_fin=date(2026, 3, 31),
        variables=["t_moy"], donnees=b"donnees-test", format_donnees="test",
    )
    valeurs.update(kw)
    return SerieClimatique.objects.create(**valeurs)


def creer_execution(modele=None, serie=None, **kw):
    valeurs = dict(
        type=TypeExecution.METEO_ML, etat=EtatExecution.TERMINEE,
        modele=modele, serie=serie, cle_cellule="era5_land_36.80_10.20",
        version_pipeline="test", donnee_de_test=True,
    )
    valeurs.update(kw)
    return ExecutionDetection.objects.create(**valeurs)


def creer_anomalie(zone, execution=None, **kw):
    valeurs = dict(
        zone=zone, famille=FamilleAnomalie.METEO, type_donnees=TypeDonnees.REANALYSE,
        source_observation=SourceObservation.ERA5_LAND, modele_meteo="era5_land",
        methode=MethodeDetection.ISOLATION_FOREST, mesure=MesureAnomalie.COMBINAISON,
        moment_concerne=timezone.now() - timedelta(days=10),
        gravite=GraviteAnomalie.A_VERIFIER, explication="Test.", execution=execution,
        donnee_de_test=True, score=0.7, centile=99.5,
        contributions={"t_max": 60.0, "humidite": 40.0},
    )
    valeurs.update(kw)
    return AnomalieEnvironnementale.objects.create(**valeurs)


class ExecutionsEtUniciteTest(TestCase):

    def setUp(self):
        self.zone = creer_zone("Zone P0")
        self.modele = creer_modele_if()
        self.serie = creer_serie()

    def test_meme_anomalie_dans_deux_executions_sans_ecrasement(self):
        e1 = creer_execution(self.modele, self.serie)
        e2 = creer_execution(self.modele, self.serie)
        moment = timezone.now() - timedelta(days=5)
        a1 = creer_anomalie(self.zone, e1, moment_concerne=moment)
        a2 = creer_anomalie(self.zone, e2, moment_concerne=moment)
        self.assertNotEqual(a1.pk, a2.pk)
        self.assertEqual(AnomalieEnvironnementale.objects.count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            creer_anomalie(self.zone, e1, moment_concerne=moment)

    def test_detection_meteo_terminee_exige_modele_et_serie(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            creer_execution(None, None)
        creer_execution(None, None, etat=EtatExecution.DONNEES_INSUFFISANTES)
        creer_execution(None, None, type=TypeExecution.SAISIES)

    def test_centile_borne(self):
        e = creer_execution(self.modele, self.serie)
        with self.assertRaises(IntegrityError), transaction.atomic():
            creer_anomalie(self.zone, e, centile=101)

    def test_execution_et_serie_figees(self):
        e = creer_execution(self.modele, self.serie)
        for objet in (e, self.serie):
            with self.subTest(objet=objet._meta.model_name):
                with self.assertRaises(DonneeProtegeeError):
                    objet.save()
                with self.assertRaises(DonneeProtegeeError):
                    objet.delete()
                with self.assertRaises(DonneeProtegeeError):
                    type(objet).objects.all().delete()
                with self.assertRaises(DonneeProtegeeError):
                    type(objet).objects.all().update(cle_cellule="x")

    def test_execution_protegee_tant_qu_elle_a_des_anomalies(self):
        from django.db.models import ProtectedError
        e = creer_execution(self.modele, self.serie)
        creer_anomalie(self.zone, e)
        with self.assertRaises(ProtectedError):
            # Suppression du modèle IA impossible (protégé), et l'exécution
            # elle-même ne peut pas être retirée sous ses anomalies.
            from django.db.models.deletion import Collector
            Collector(using="default").collect([e])

    def test_empreinte_de_la_serie(self):
        self.assertEqual(self.serie.empreinte_donnees, empreinte_octets(b"donnees-test"))
        self.assertTrue(self.serie.donnees_integres())
        with self.assertRaises(IntegrityError), transaction.atomic():
            creer_serie()  # même cellule, même nature, même période


class AnomalieFigeeTest(TestCase):

    def setUp(self):
        self.zone = creer_zone("Zone figée")
        self.anomalie = creer_anomalie(self.zone, creer_execution(creer_modele_if(), creer_serie()))

    def test_seul_le_statut_peut_changer(self):
        self.anomalie.score = 0.1
        with self.assertRaises(DonneeProtegeeError):
            self.anomalie.save()
        with self.assertRaises(DonneeProtegeeError):
            self.anomalie.save(update_fields=["score"])
        with self.assertRaises(DonneeProtegeeError):
            AnomalieEnvironnementale.objects.update(explication="falsifiée")
        with self.assertRaises(DonneeProtegeeError):
            self.anomalie.delete()
        with self.assertRaises(DonneeProtegeeError):
            AnomalieEnvironnementale.objects.all().delete()
        AnomalieEnvironnementale.objects.filter(pk=self.anomalie.pk).update(
            statut=StatutAnomalie.CONFIRMEE)
        self.anomalie.refresh_from_db()
        self.assertEqual(self.anomalie.score, 0.7)
        self.assertEqual(self.anomalie.statut, StatutAnomalie.CONFIRMEE)

    def test_suppression_zone_et_reference_toujours_possibles(self):
        climat = ClimatReference.objects.create(
            source=SourceClimat.ERA5, latitude_grille=36.75, longitude_grille=10.25,
            periode_debut=date(2014, 1, 1), periode_fin=date(2023, 12, 31))
        zone = creer_zone("Zone cascade")
        a = creer_anomalie(zone, self.anomalie.execution, climat=climat)
        DecisionAnomalie.objects.create(anomalie=a, ancien_statut="nouvelle",
                                        nouveau_statut="confirmee", auteur="test")
        climat.delete()
        a.refresh_from_db()
        self.assertIsNone(a.climat)
        zone.delete()
        self.assertFalse(AnomalieEnvironnementale.objects.filter(pk=a.pk).exists())
        self.assertFalse(DecisionAnomalie.objects.filter(anomalie_id=a.pk).exists())


class DecisionsEtJournalTest(TestCase):

    def setUp(self):
        self.zone = creer_zone("Zone décision")
        self.modele = creer_modele_if()
        self.anomalie = creer_anomalie(self.zone, creer_execution(self.modele, creer_serie()))

    def decision(self, **kw):
        valeurs = dict(anomalie=self.anomalie, ancien_statut="nouvelle",
                       nouveau_statut="confirmee", auteur="admin")
        valeurs.update(kw)
        return DecisionAnomalie.objects.create(**valeurs)

    def test_contraintes_des_decisions(self):
        self.decision()
        for nom, kw in {
            "rejet sans commentaire": {"nouveau_statut": "artefact"},
            "statut inchangé": {"nouveau_statut": "nouvelle"},
            "auteur absent": {"auteur": ""},
            "statut inconnu": {"nouveau_statut": "supprimee"},
        }.items():
            with self.subTest(nom), self.assertRaises(IntegrityError), transaction.atomic():
                self.decision(**kw)
        self.decision(nouveau_statut="artefact", commentaire="Artefact de réanalyse.")

    def test_decision_figee(self):
        d = self.decision()
        with self.assertRaises(DonneeProtegeeError):
            d.save()
        with self.assertRaises(DonneeProtegeeError):
            d.delete()

    def test_journal_du_modele(self):
        JournalModeleIA.objects.create(modele=self.modele, action=ActionModele.CREATION,
                                       auteur="test")
        with self.assertRaises(IntegrityError), transaction.atomic():
            JournalModeleIA.objects.create(modele=self.modele, action=ActionModele.REJET,
                                           auteur="test")


class ReleveZoneTest(TestCase):

    def test_releve_copie_de_la_zone_et_comparaison(self):
        zone = creer_zone("Zone relevé", niveauFloraison="Moyenne")
        releve = ReleveZone.depuis_zone(zone, OrigineReleve.INITIALISATION)
        releve.save()
        self.assertEqual(releve.zone_uuid, zone.uuidZone)
        self.assertTrue(releve.identique_a(zone))
        zone.temperature = 31.0
        self.assertFalse(releve.identique_a(zone))
        with self.assertRaises(DonneeProtegeeError):
            releve.save()
