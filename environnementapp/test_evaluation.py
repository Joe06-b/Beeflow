"""Tests de l'US 5.10 : évaluation automatique des zones.

Calcul (moteur pur), références climatiques, historique, comparaisons,
explication Groq (simulée, aucun appel réseau) et interface.
"""

import io
import json
import logging
import random
from itertools import combinations
from datetime import date, timedelta
from unittest import mock

from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from .ia import climat as climat_service
from .ia import explication_llm
from .ia import preferences as pref
from .ia.evaluation import (
    POIDS_EXPERTS,
    classer,
    coefficient_fraicheur,
    evaluer,
    expliquer,
    noter_criteres,
)
from .ia.service_evaluation import (
    dernieres_evaluations,
    evaluer_toutes_les_zones,
    evaluer_zone,
    plan_des_zones,
    tableau_evaluations,
)
from .models import (
    ChoixComparaison,
    ClasseEvaluation,
    ClimatReference,
    ComparaisonZones,
    Environnement,
    EvaluationZone,
    ModeleIA,
    NiveauFloraison,
    NiveauRisque,
    Ponderation,
    SourceClimat,
    SourceExplication,
    TypeVegetation,
)
from .test_ia_modeles import creer_zone


def vol_complet(favorables=6.0, limites=2.0, jour=12.0):
    return {f"{m:02d}": {"heures_jour": jour, "heures_favorables": favorables,
                         "heures_limites": limites} for m in range(1, 13)}


def creer_climat(source=SourceClimat.ERA5, lat=36.75, lon=10.25, vol=None, extremes=None, **kw):
    valeurs = dict(
        source=source, latitude_grille=lat, longitude_grille=lon,
        periode_debut=date(2014, 1, 1), periode_fin=date(2023, 12, 31), active=True,
        statistiques_mensuelles=(
            {"unites": {"vol": climat_service.UNITE_VOL}, "vol": vol} if vol is not None else {}
        ),
        statistiques_saisonnieres=(
            {"unites": {"extremes": climat_service.UNITE_EXTREMES}, "extremes": extremes}
            if extremes is not None else {}
        ),
    )
    valeurs.update(kw)
    return ClimatReference.objects.create(**valeurs)


def client_connecte(nom="apiculteur_eval"):
    """Client connecté avec un utilisateur ORDINAIRE (ni personnel ni admin) :
    la politique « write » exige une connexion, pas un rôle."""
    from .utils_tests import creer_utilisateur

    client = Client()
    client.force_login(creer_utilisateur(nom, "MotDePasse-Test-123"))
    return client


def client_admin(nom="admin_eval"):
    """Client connecté avec un ADMINISTRATEUR (role « admin ») : seul profil
    autorisé à écrire (calcul, recalcul forcé, Groq, comparaisons)."""
    from .utils_tests import creer_utilisateur

    client = Client()
    client.force_login(creer_utilisateur(nom, "MotDePasse-Test-123", is_staff=True))
    return client


def entrees(**kw):
    """Entrées complètes : floraison 1, végétation 1, surface 1, vol 1, extrêmes 1, risque 1."""
    valeurs = {
        "niveauFloraison": NiveauFloraison.ABONDANTE,
        "typeVegetation": TypeVegetation.VERGER,
        "surface": 12.0,
        "vol": {"proportion": 0.60, "source_libelle": "ERA5", "periode": "2014–2023"},
        "extremes": {"jours_par_an": 0.0, "source_libelle": "ERA5", "periode": "2014–2023"},
        "niveauRisque": NiveauRisque.FAIBLE,
        "age_releve_jours": 1,
    }
    valeurs.update(kw)
    return valeurs


# ---------------------------------------------------------------------------
# 1. Moteur de calcul (aucune base de données)
# ---------------------------------------------------------------------------

class MoteurEvaluationTest(SimpleTestCase):

    def test_poids_conformes_et_total_100(self):
        self.assertEqual(POIDS_EXPERTS, {"floraison": 25, "vegetation": 25, "surface": 20,
                                         "vol": 15, "extremes": 10, "risque": 5})
        self.assertEqual(sum(POIDS_EXPERTS.values()), 100)

    def test_score_maximal_toutes_donnees(self):
        r = evaluer(entrees())
        self.assertEqual(r.score, 100.0)
        self.assertEqual(r.classe, ClasseEvaluation.TRES_FAVORABLE)
        self.assertEqual(r.completude, 100.0)
        self.assertEqual(r.fiabilite, 100.0)
        self.assertEqual(r.manquants, [])

    def test_moyenne_ponderee(self):
        # Floraison Moyenne (0,7) et végétation Culture (0,5), le reste à 1.
        r = evaluer(entrees(niveauFloraison=NiveauFloraison.MOYENNE,
                            typeVegetation=TypeVegetation.CULTURE))
        self.assertEqual(r.score, round(100 * (25 * .7 + 25 * .5 + 20 + 15 + 10 + 5) / 100, 1))
        self.assertEqual(r.score, 80.0)

    def test_surface_et_vol_et_extremes_bornes(self):
        c = noter_criteres(entrees(surface=5.0,
                                   vol={"proportion": 0.40},
                                   extremes={"jours_par_an": 90}))
        self.assertAlmostEqual(c["surface"]["note"], 0.5)
        self.assertAlmostEqual(c["vol"]["note"], 0.5)
        self.assertEqual(c["extremes"]["note"], 0.0)
        c = noter_criteres(entrees(vol={"proportion": 0.05}))
        self.assertEqual(c["vol"]["note"], 0.0)

    def test_donnee_manquante_jamais_comptee_comme_zero(self):
        # Sans climat : 75 % des poids, les critères disponibles valent 1 → 100.
        r = evaluer(entrees(vol=None, extremes=None))
        self.assertEqual(r.score, 100.0)
        self.assertEqual(r.completude, 75.0)
        self.assertEqual(r.manquants, ["vol", "extremes"])
        self.assertIsNone(r.criteres["vol"]["note"])
        self.assertIsNone(r.criteres["vol"]["contribution"])
        self.assertTrue(r.criteres["vol"]["motif_absence"])

    def test_surface_nulle_ou_negative_traitee_comme_manquante(self):
        for surface in (None, 0, -3):
            with self.subTest(surface=surface):
                r = evaluer(entrees(surface=surface))
                self.assertIn("surface", r.manquants)

    def test_donnees_insuffisantes_sans_score(self):
        r = evaluer(entrees(vol=None, extremes=None, surface=None))
        self.assertEqual(r.completude, 55.0)
        self.assertIsNone(r.score)
        self.assertEqual(r.classe, ClasseEvaluation.DONNEES_INSUFFISANTES)
        self.assertTrue(any("insuffisantes" in x for x in r.risques))

    def test_risque_critique_plafonne_a_39(self):
        r = evaluer(entrees(niveauRisque=NiveauRisque.CRITIQUE))
        self.assertEqual(r.score, 39.0)
        self.assertTrue(r.plafond_applique)
        self.assertEqual(r.classe, ClasseEvaluation.PEU_FAVORABLE)
        # Un score déjà inférieur n'est pas modifié.
        r = evaluer(entrees(niveauRisque=NiveauRisque.CRITIQUE,
                            niveauFloraison=NiveauFloraison.ABSENTE,
                            typeVegetation=TypeVegetation.AUTRE, surface=1.0,
                            vol={"proportion": 0.2}, extremes={"jours_par_an": 60}))
        self.assertLess(r.score, 39)
        self.assertFalse(r.plafond_applique)

    def test_risque_non_renseigne_n_est_pas_critique(self):
        r = evaluer(entrees(niveauRisque=""))
        self.assertIn("risque", r.manquants)
        self.assertEqual(r.score, 100.0)

    def test_classification_aux_bornes(self):
        attendu = {
            75: ClasseEvaluation.TRES_FAVORABLE, 74.9: ClasseEvaluation.FAVORABLE,
            60: ClasseEvaluation.FAVORABLE, 59.9: ClasseEvaluation.MOYENNE,
            40: ClasseEvaluation.MOYENNE, 39.9: ClasseEvaluation.PEU_FAVORABLE,
            0: ClasseEvaluation.PEU_FAVORABLE, None: ClasseEvaluation.DONNEES_INSUFFISANTES,
        }
        for score, classe in attendu.items():
            with self.subTest(score=score):
                self.assertEqual(classer(score), classe)

    def test_fiabilite_distincte_du_score(self):
        self.assertEqual(coefficient_fraicheur(30), 1.0)
        self.assertEqual(coefficient_fraicheur(31), 0.7)
        self.assertEqual(coefficient_fraicheur(91), 0.4)
        self.assertEqual(coefficient_fraicheur(None), 0.4)
        recent, ancien = evaluer(entrees()), evaluer(entrees(age_releve_jours=120))
        self.assertEqual(recent.score, ancien.score)
        self.assertEqual(ancien.fiabilite, 40.0)

    def test_facteurs_favorables_et_defavorables(self):
        r = evaluer(entrees(niveauFloraison=NiveauFloraison.FAIBLE,
                            typeVegetation=TypeVegetation.FORET))
        self.assertIn("floraison", r.defavorables)
        self.assertNotIn("vegetation", r.favorables + r.defavorables)  # 0,6 : neutre
        self.assertIn("surface", r.favorables)

    def test_reproductible_et_explication_fidele(self):
        a, b = evaluer(entrees()), evaluer(entrees())
        self.assertEqual(a, b)
        texte = expliquer(evaluer(entrees(vol=None, extremes=None)))
        self.assertIn("Critères non évalués", texte)
        self.assertEqual(texte, expliquer(evaluer(entrees(vol=None, extremes=None))))


# ---------------------------------------------------------------------------
# 2. Références climatiques historiques
# ---------------------------------------------------------------------------

class ReferencesClimatiquesTest(TestCase):

    def setUp(self):
        self.zone = creer_zone("Zone climat", latitude=36.80, longitude=10.20)

    def test_sans_reference(self):
        d = climat_service.donnees_climatiques(self.zone, climat_service.references_actives())
        self.assertEqual(d, {"vol": None, "extremes": None, "reference": None})

    def test_reference_de_la_cellule_et_priorite_era5_land(self):
        era5 = creer_climat(vol=vol_complet(), extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 8})
        land = creer_climat(source=SourceClimat.ERA5_LAND, lat=36.8, lon=10.2,
                            vol=vol_complet(favorables=7.2, limites=0))
        d = climat_service.donnees_climatiques(self.zone, climat_service.references_actives())
        self.assertEqual(d["reference"], land)
        self.assertAlmostEqual(d["vol"]["proportion"], 0.6)
        # ERA5-Land n'a pas les extrêmes : ils viennent d'ERA5.
        self.assertEqual(d["extremes"]["reference_id"], era5.pk)
        self.assertEqual(d["extremes"]["jours_par_an"], 10.0)
        self.assertIsNotNone(d["vol"]["distance_km"])
        self.assertIsNone(d["vol"]["ecart_altitude"])

    def test_reference_hors_cellule_ou_inactive_ignoree(self):
        creer_climat(lat=37.5, lon=11.0, vol=vol_complet())
        creer_climat(lat=36.75, lon=10.25, vol=vol_complet(), active=False,
                     periode_debut=date(2000, 1, 1))
        d = climat_service.donnees_climatiques(self.zone, climat_service.references_actives())
        self.assertIsNone(d["vol"])

    def test_statistiques_incompletes_ignorees(self):
        vol = vol_complet()
        del vol["07"]
        creer_climat(vol=vol, extremes={"jours_gel_par_an": "?"})
        d = climat_service.donnees_climatiques(self.zone, climat_service.references_actives())
        self.assertIsNone(d["vol"])
        self.assertIsNone(d["extremes"])

    def test_aucun_appel_reseau_pendant_le_calcul(self):
        creer_climat(vol=vol_complet())
        with mock.patch("urllib.request.urlopen") as urlopen, \
                mock.patch("environnementapp.ia.explication_llm.urlopen") as urlopen_llm:
            evaluer_toutes_les_zones()
        urlopen.assert_not_called()
        urlopen_llm.assert_not_called()


# ---------------------------------------------------------------------------
# 3. Historique et scoreQualite
# ---------------------------------------------------------------------------

def zone_complete(nom="Zone complète", **kw):
    valeurs = dict(niveauFloraison=NiveauFloraison.ABONDANTE,
                   typeVegetation=TypeVegetation.PRAIRIE, surface=10.0,
                   niveauRisque=NiveauRisque.FAIBLE)
    valeurs.update(kw)
    return creer_zone(nom, **valeurs)


class HistoriqueEvaluationTest(TestCase):

    def test_evaluation_enregistree_avec_tracabilite(self):
        zone = zone_complete()
        climat = creer_climat(vol=vol_complet(), extremes={"jours_gel_par_an": 3, "jours_chaleur_par_an": 3})
        evaluation, creee = evaluer_zone(zone)
        self.assertTrue(creee)
        self.assertEqual(evaluation.climat, climat)
        self.assertIsNone(evaluation.modele)
        self.assertEqual(evaluation.ponderation, Ponderation.EXPERTE)
        self.assertEqual(evaluation.version_formule, "expert-1.0")
        self.assertEqual(evaluation.poids_utilises["poids"], POIDS_EXPERTS)
        self.assertEqual(set(evaluation.criteres), set(POIDS_EXPERTS))
        self.assertIn("empreinte_entrees", evaluation.facteurs)
        self.assertEqual(evaluation.source_explication, SourceExplication.AUTOMATIQUE)
        self.assertTrue(evaluation.explication)
        zone.refresh_from_db()
        self.assertEqual(zone.scoreQualite, evaluation.score)

    def test_sans_climat_completude_reduite(self):
        evaluation, _ = evaluer_zone(zone_complete())
        self.assertEqual(evaluation.completude, 75.0)
        self.assertIsNone(evaluation.climat)
        self.assertIsNotNone(evaluation.score)

    def test_donnees_inchangees_pas_de_nouvelle_ligne(self):
        zone = zone_complete()
        premiere, _ = evaluer_zone(zone)
        meme, creee = evaluer_zone(zone)
        self.assertFalse(creee)
        self.assertEqual(meme.pk, premiere.pk)
        self.assertEqual(EvaluationZone.objects.filter(zone=zone).count(), 1)

    def test_historique_conserve_apres_modification(self):
        zone = zone_complete()
        premiere, _ = evaluer_zone(zone)
        zone.niveauFloraison = NiveauFloraison.FAIBLE
        zone.save()
        seconde, creee = evaluer_zone(zone)
        self.assertTrue(creee)
        self.assertEqual(EvaluationZone.objects.filter(zone=zone).count(), 2)
        premiere.refresh_from_db()
        self.assertGreater(premiere.score, seconde.score)
        self.assertEqual(dernieres_evaluations([zone])[zone.pk].pk, seconde.pk)

    def test_forcer_ajoute_une_ligne(self):
        zone = zone_complete()
        evaluer_zone(zone)
        _, creee = evaluer_zone(zone, forcer=True)
        self.assertTrue(creee)
        self.assertEqual(EvaluationZone.objects.filter(zone=zone).count(), 2)

    def test_donnees_insuffisantes_score_qualite_vide(self):
        zone = creer_zone("Zone incomplète", typeVegetation=TypeVegetation.PRAIRIE,
                          niveauFloraison=NiveauFloraison.MOYENNE, surface=0.0)
        Environnement.objects.filter(pk=zone.pk).update(scoreQualite=55.0)
        evaluation, _ = evaluer_zone(zone)
        self.assertIsNone(evaluation.score)
        self.assertEqual(evaluation.classe, ClasseEvaluation.DONNEES_INSUFFISANTES)
        zone.refresh_from_db()
        self.assertIsNone(zone.scoreQualite)

    def test_evaluer_toutes_les_zones_sans_n_plus_1(self):
        for i in range(4):
            zone_complete(f"Zone {i}")
        evaluer_toutes_les_zones()
        zones = list(Environnement.objects.all())
        with self.assertNumQueries(2):
            dernieres = dernieres_evaluations(zones)
        self.assertEqual(len(dernieres), 4)
        self.assertEqual(evaluer_toutes_les_zones(), {"total": 4, "creees": 0, "a_jour": 4})

    def test_commande_evaluer_zones(self):
        zone_complete()
        sortie = io.StringIO()
        call_command("evaluer_zones", stdout=sortie)
        self.assertIn("1 évaluation(s) créée(s)", sortie.getvalue())

    def test_plan_positions_relatives_sans_invention(self):
        a = creer_zone("Ouest", latitude=36.8, longitude=10.0)
        b = creer_zone("Est", latitude=36.8, longitude=10.5)
        positions = plan_des_zones([a, b])
        self.assertLess(positions[a.pk][0], positions[b.pk][0])
        self.assertEqual(positions[a.pk][1], positions[b.pk][1])
        lignes = tableau_evaluations()
        self.assertEqual({l["zone"].pk for l in lignes}, {a.pk, b.pk})
        self.assertTrue(all(l["evaluation"] is None for l in lignes))


# ---------------------------------------------------------------------------
# 4. Comparaisons et préparation de l'apprentissage
# ---------------------------------------------------------------------------

class ComparaisonsTest(TestCase):

    def setUp(self):
        self.zones = [zone_complete(f"Zone {i}", surface=2.0 + i) for i in range(4)]
        self.session = pref.session_comparaison({}, nouvelle=True)

    def test_ordre_canonique_et_choix_traduit(self):
        a, b = sorted(self.zones[:2], key=lambda z: z.uuidZone)
        # Le juge voit b à gauche et choisit la gauche (donc b).
        j = pref.enregistrer_jugement(b, a, "gauche", "J-test", self.session)
        self.assertEqual(j.zone_a_uuid, a.uuidZone)
        self.assertEqual(j.choix, ChoixComparaison.B)
        self.assertTrue(j.affichage_inverse)
        self.assertEqual(set(j.criteres_a), {"notes", "valeurs"})
        self.assertEqual(j.criteres_b["valeurs"]["surface"], b.surface)

    def test_controles_exclus_de_l_entrainement(self):
        initial = pref.enregistrer_jugement(self.zones[0], self.zones[1], "gauche", "J-test", self.session)
        pref.enregistrer_jugement(self.zones[1], self.zones[0], "droite", "J-test", self.session,
                                  controle_de=initial)
        retenus, _ = pref.jugements_entrainement()
        self.assertEqual([j.pk for j in retenus], [initial.pk])
        coherence = pref.coherence_juges()
        self.assertEqual((coherence["accords"], coherence["controles"]), (1, 1))

    def test_controle_propose_apres_cinq_jugements(self):
        aleatoire = random.Random(1)
        for _ in range(5):
            paire = pref.prochaine_paire("J-test", self.session, aleatoire=aleatoire)
            self.assertIsNone(paire["controle_de"])
            zones = Environnement.objects.in_bulk([paire["gauche"], paire["droite"]])
            pref.enregistrer_jugement(zones[paire["gauche"]], zones[paire["droite"]],
                                      "gauche", "J-test", self.session)
        paire = pref.prochaine_paire("J-test", self.session, aleatoire=aleatoire)
        self.assertIsNotNone(paire["controle_de"])
        initial = ComparaisonZones.objects.get(uuid=paire["controle_de"])
        # Affiché à l'inverse de la présentation initiale.
        gauche_initiale = initial.zone_b_id if initial.affichage_inverse else initial.zone_a_id
        self.assertEqual(paire["droite"], gauche_initiale)

    def test_jugement_conserve_apres_suppression_de_zone(self):
        j = pref.enregistrer_jugement(self.zones[0], self.zones[1], "equivalent", "J-test", self.session)
        nom = self.zones[0].nomZone
        self.zones[0].delete()
        j.refresh_from_db()
        self.assertIsNone(j.zone_a_id if j.zone_a_nom == nom else j.zone_b_id)
        self.assertEqual(ComparaisonZones.objects.count(), 1)

    def test_apprentissage_insuffisant_expert_reste_actif(self):
        pref.enregistrer_jugement(self.zones[0], self.zones[1], "gauche", "J-test", self.session)
        etat = pref.etat_apprentissage()
        self.assertFalse(etat["donnees_suffisantes"])
        self.assertEqual(etat["methode_active"], "experte")
        resultat = pref.entrainer_preferences()
        self.assertFalse(resultat["entraine"])
        self.assertEqual(resultat["motif"], "donnees_insuffisantes")
        self.assertEqual(ModeleIA.objects.count(), 0)

    def test_snapshot_sans_donnees_personnelles(self):
        pref.enregistrer_jugement(self.zones[0], self.zones[1], "gauche", "J-secret", self.session)
        snapshot = pref.construire_snapshot_preferences()
        texte = json.dumps(snapshot, ensure_ascii=False)
        self.assertEqual(snapshot["format"], "pref-json-2")
        self.assertEqual(snapshot["jugements"][0]["juge"], "J1")
        self.assertNotIn("J-secret", texte)
        for zone in self.zones[:2]:
            self.assertNotIn(zone.nomZone, texte)
            self.assertNotIn(str(zone.latitude), texte)


# ---------------------------------------------------------------------------
# 5. Explication Groq (facultative, simulée)
# ---------------------------------------------------------------------------

class ReponseSimulee(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def reponse_groq(texte):
    return ReponseSimulee(json.dumps({"choices": [{"message": {"content": texte}}]}).encode())


CLES_GROQ = {"GROQ_API_KEY": "cle-de-test-secrete", "GROQ_MODEL": "modele-test"}


class ExplicationGroqTest(SimpleTestCase):
    explication = "Score de 72,5/100 : zone « favorable ». Fiabilité : 90 %."

    def test_sans_configuration_aucun_appel(self):
        with mock.patch.dict("os.environ", {}, clear=True), \
                mock.patch("environnementapp.ia.explication_llm.urlopen") as urlopen:
            self.assertIsNone(explication_llm.reformuler(self.explication))
        urlopen.assert_not_called()

    def test_reformulation_fidele_acceptee(self):
        with mock.patch.dict("os.environ", CLES_GROQ), \
                mock.patch("environnementapp.ia.explication_llm.urlopen",
                           return_value=reponse_groq("Zone favorable : 72,5/100, fiabilité 90 %.")):
            self.assertEqual(explication_llm.reformuler(self.explication),
                             "Zone favorable : 72,5/100, fiabilité 90 %.")

    def test_nombre_invente_rejete_et_cle_jamais_journalisee(self):
        with mock.patch.dict("os.environ", CLES_GROQ), \
                mock.patch("environnementapp.ia.explication_llm.urlopen",
                           return_value=reponse_groq("Zone favorable : 95/100.")), \
                self.assertLogs("environnementapp.ia.explication_llm", logging.WARNING) as logs:
            self.assertIsNone(explication_llm.reformuler(self.explication))
        self.assertNotIn("cle-de-test-secrete", "\n".join(logs.output))

    def test_erreur_reseau_repli(self):
        from urllib.error import URLError
        with mock.patch.dict("os.environ", CLES_GROQ), \
                mock.patch("environnementapp.ia.explication_llm.urlopen",
                           side_effect=URLError("cle-de-test-secrete")), \
                self.assertLogs("environnementapp.ia.explication_llm", logging.WARNING) as logs:
            self.assertIsNone(explication_llm.reformuler(self.explication))
        self.assertNotIn("cle-de-test-secrete", "\n".join(logs.output))


class ScoreIndependantDeGroqTest(TestCase):

    def test_score_identique_avec_ou_sans_groq(self):
        zone = zone_complete()
        sans, _ = evaluer_zone(zone)
        with mock.patch.dict("os.environ", CLES_GROQ), \
                mock.patch("environnementapp.ia.explication_llm.urlopen",
                           return_value=reponse_groq(
                               f"Zone très favorable, avec un score de {sans.score:.1f}/100."
                               .replace(".", ",", 1))):
            avec, _ = evaluer_zone(zone, forcer=True, avec_groq=True)
        self.assertEqual(sans.score, avec.score)
        self.assertEqual(avec.source_explication, SourceExplication.GROQ)
        self.assertEqual(sans.source_explication, SourceExplication.AUTOMATIQUE)


# ---------------------------------------------------------------------------
# 6. Interface
# ---------------------------------------------------------------------------

class InterfaceEvaluationTest(TestCase):

    def setUp(self):
        self.client = client_admin()
        self.bonne = zone_complete("Verger du Cap", typeVegetation=TypeVegetation.VERGER)
        self.incomplete = creer_zone("Zone sans données", surface=0.0)

    def test_page_fo_avant_calcul(self):
        r = self.client.get(reverse("environnement:evaluation"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Verger du Cap")
        self.assertContains(r, "Non évaluée")
        self.assertContains(r, "sans fond de carte")
        self.assertContains(r, 'id="env-points-plan"')

    def test_recalcul_fo_puis_affichage(self):
        r = self.client.post(reverse("environnement:evaluation_recalculer"), follow=True)
        self.assertContains(r, "2 nouvelle(s) évaluation(s)")
        self.assertContains(r, "Très favorable")
        self.assertContains(r, "Données insuffisantes")
        self.assertContains(r, "Facteurs favorables")
        self.assertContains(r, "Données manquantes")
        self.assertContains(r, "Aucune référence climatique historique")

    def test_recalcul_refuse_en_get(self):
        r = self.client.get(reverse("environnement:evaluation_recalculer"))
        self.assertEqual(r.status_code, 405)
        self.assertEqual(EvaluationZone.objects.count(), 0)

    def test_fiche_zone_affiche_derniere_evaluation(self):
        evaluation, _ = evaluer_zone(self.bonne)
        for nom in ("environnement:detail", "environnement_bo:detail"):
            with self.subTest(nom):
                r = self.client.get(reverse(nom, args=[self.bonne.pk]))
                self.assertContains(r, f"{evaluation.score:.1f}/100".replace(".", ","))
                self.assertContains(r, "Très favorable")
                self.assertNotContains(r, "fonctionnalité prévue ultérieurement")
        r = self.client.get(reverse("environnement:detail", args=[self.incomplete.pk]))
        self.assertContains(r, "Pas encore évaluée")

    def test_page_bo_et_onglet(self):
        r = self.client.get(reverse("environnement_bo:evaluation"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Méthode active : pondération experte")
        self.assertContains(r, reverse("environnement_bo:comparer"))
        r = self.client.get(reverse("environnement_bo:liste"))
        self.assertContains(r, reverse("environnement_bo:evaluation"))

    def test_bo_recalcul_force(self):
        self.client.post(reverse("environnement_bo:evaluation_recalculer"))
        self.client.post(reverse("environnement_bo:evaluation_recalculer"), {"forcer": "1"})
        self.assertEqual(EvaluationZone.objects.count(), 4)

    def test_comparer_enregistre_un_jugement(self):
        r = self.client.get(reverse("environnement_bo:comparer"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "est plus favorable")
        paire = {"gauche": r.context["gauche"].pk, "droite": r.context["droite"].pk}
        r = self.client.post(reverse("environnement_bo:comparer"),
                             {"choix": "equivalent", **paire}, follow=True)
        self.assertContains(r, "Jugement enregistré")
        j = ComparaisonZones.objects.get()
        self.assertEqual(j.choix, ChoixComparaison.EQUIVALENT)
        self.assertTrue(j.juge.startswith("J-"))
        # Une seule paire possible avec deux zones : plus rien à comparer.
        r = self.client.get(reverse("environnement_bo:comparer"))
        self.assertContains(r, "Aucune nouvelle paire")

    def test_comparer_choix_invalide(self):
        self.client.get(reverse("environnement_bo:comparer"))
        r = self.client.post(reverse("environnement_bo:comparer"), {"choix": "les deux"}, follow=True)
        self.assertContains(r, "choix invalide")
        self.assertEqual(ComparaisonZones.objects.count(), 0)


# ---------------------------------------------------------------------------
# 7. Consolidation : cas limites, sécurité, apprentissage
# ---------------------------------------------------------------------------

from django.core.exceptions import ValidationError  # noqa: E402

from .models import DonneeProtegeeError, TypeModeleIA  # noqa: E402
from .test_ia_modeles import creer_modele_preferences  # noqa: E402


class CasLimitesCalculTest(SimpleTestCase):

    def test_completude_exactement_70_donne_un_score(self):
        # Floraison 25 + végétation 25 + surface 20 = 70 %.
        r = evaluer(entrees(vol=None, extremes=None, niveauRisque=None))
        self.assertEqual(r.completude, 70.0)
        self.assertEqual(r.score, 100.0)

    def test_completude_juste_sous_70_sans_score(self):
        # Floraison 25 + végétation 25 + vol 15 = 65 % (palier immédiatement inférieur).
        r = evaluer(entrees(surface=None, extremes=None, niveauRisque=None))
        self.assertEqual(r.completude, 65.0)
        self.assertIsNone(r.score)
        self.assertEqual(r.classe, ClasseEvaluation.DONNEES_INSUFFISANTES)

    def test_critique_avec_criteres_partiels(self):
        r = evaluer(entrees(vol=None, extremes=None, niveauRisque=NiveauRisque.CRITIQUE))
        self.assertEqual(r.completude, 75.0)
        self.assertEqual(r.score, 39.0)
        self.assertTrue(r.plafond_applique)

    def test_critique_sous_70_reste_sans_score(self):
        r = evaluer(entrees(vol=None, extremes=None, surface=None,
                            niveauRisque=NiveauRisque.CRITIQUE))
        self.assertIsNone(r.score)
        self.assertFalse(r.plafond_applique)

    def test_valeurs_non_finies_ou_hors_domaine_manquantes(self):
        for cle, valeur in (("surface", float("nan")), ("surface", float("inf")),
                            ("surface", True),
                            ("vol", {"proportion": float("nan")}),
                            ("vol", {"proportion": -0.1}), ("vol", {"proportion": 1.5}),
                            ("extremes", {"jours_par_an": -2}),
                            ("extremes", {"jours_par_an": float("inf")})):
            with self.subTest(cle=cle, valeur=valeur):
                r = evaluer(entrees(**{cle: valeur}))
                self.assertIn(cle, r.manquants)
                self.assertIsNotNone(r.score)

    def test_partiel_moins_fiable_que_complet(self):
        complet = evaluer(entrees())
        partiel = evaluer(entrees(vol=None, extremes=None))
        self.assertEqual(complet.score, partiel.score)   # score renormalisé
        self.assertLess(partiel.completude, complet.completude)
        self.assertLess(partiel.fiabilite, complet.fiabilite)
        self.assertIn("75 % des pondérations", expliquer(partiel))

    def test_classe_coherente_avec_score_affiche(self):
        # 74,96 est arrondi à 75,0 : la classe suit le score affiché.
        self.assertEqual(classer(round(74.96, 1)), ClasseEvaluation.TRES_FAVORABLE)
        r = evaluer(entrees(niveauFloraison=NiveauFloraison.MOYENNE))
        self.assertEqual(r.classe, classer(r.score))


class CasLimitesClimatTest(TestCase):

    def setUp(self):
        self.zone = zone_complete("Zone climat", latitude=36.80, longitude=10.20)

    def references(self):
        return climat_service.references_actives()

    def test_une_seule_reference_complete(self):
        creer_climat(vol=vol_complet(), extremes={"jours_gel_par_an": 1, "jours_chaleur_par_an": 5})
        evaluation, _ = evaluer_zone(self.zone)
        self.assertEqual(evaluation.completude, 100.0)
        self.assertFalse(presenter_partielle(evaluation))

    def test_une_seule_reference_sans_extremes(self):
        creer_climat(vol=vol_complet())
        evaluation, _ = evaluer_zone(self.zone)
        self.assertEqual(evaluation.completude, 90.0)
        self.assertIn("extremes", evaluation.facteurs["manquants"])

    def test_periode_non_terminee_ignoree(self):
        demain = timezone.localdate() + timedelta(days=1)
        creer_climat(vol=vol_complet(), periode_fin=demain)
        self.assertIsNone(climat_service.donnees_climatiques(self.zone, self.references())["vol"])

    def test_reference_ancienne_utilisee_et_periode_affichee(self):
        # Aucune règle de « péremption » n'est appliquée (décision à valider) :
        # la période est enregistrée pour rester visible.
        creer_climat(vol=vol_complet(), periode_debut=date(1981, 1, 1), periode_fin=date(1990, 12, 31))
        d = climat_service.donnees_climatiques(self.zone, self.references())
        self.assertEqual(d["vol"]["periode"], "1981–1990")

    def test_statistiques_incoherentes_rejetees(self):
        cas = {
            "negatif": vol_complet(favorables=-1),
            "favorables_plus_limites_superieures_au_jour": vol_complet(favorables=10, limites=5, jour=12),
            "nan": vol_complet(favorables=float("nan")),
            "booleen": {**vol_complet(), "03": {"heures_jour": True, "heures_favorables": 0,
                                                 "heures_limites": 0}},
            "trop_grand": vol_complet(jour=800, favorables=10, limites=0),
        }
        for nom, vol in cas.items():
            with self.subTest(nom):
                # Objet non enregistré : la base refuse déjà NaN dans un JSON.
                ref = ClimatReference(statistiques_mensuelles={
                    "unites": {"vol": climat_service.UNITE_VOL}, "vol": vol})
                self.assertIsNone(climat_service.proportion_vol(ref))
        for extremes in ({"jours_gel_par_an": -1, "jours_chaleur_par_an": 2},
                         {"jours_gel_par_an": 400, "jours_chaleur_par_an": 0},
                         {"jours_gel_par_an": "3", "jours_chaleur_par_an": None}):
            ref = ClimatReference(statistiques_saisonnieres={
                "unites": {"extremes": climat_service.UNITE_EXTREMES}, "extremes": extremes})
            self.assertIsNone(climat_service.jours_extremes(ref))

    def test_zone_sur_limite_de_deux_cellules_choix_deterministe(self):
        # Zone à 36.80 / 10.20 ; deux cellules ERA5 dont elle touche la limite.
        loin = creer_climat(lat=36.925, lon=10.20, vol=vol_complet(favorables=3))
        proche = creer_climat(lat=36.70, lon=10.20, vol=vol_complet(favorables=7))
        self.assertTrue(climat_service.zone_dans_cellule(loin, 36.80, 10.20))
        d = climat_service.donnees_climatiques(self.zone, self.references())
        self.assertEqual(d["reference"], proche)

    def test_hors_cellule_era5_land_mais_dans_era5(self):
        creer_climat(source=SourceClimat.ERA5_LAND, lat=36.95, lon=10.20, vol=vol_complet(favorables=7))
        era5 = creer_climat(vol=vol_complet())
        self.assertEqual(climat_service.donnees_climatiques(self.zone, self.references())["reference"], era5)


def presenter_partielle(evaluation):
    from .ia.service_evaluation import presenter
    return presenter(evaluation)["partielle"]


class SecuriteRoutesTest(TestCase):

    def setUp(self):
        self.client = Client()
        self.zones = [zone_complete("Zone A"), zone_complete("Zone B", surface=3.0)]

    def test_actions_d_ecriture_refusees_en_get(self):
        for nom in ("environnement:evaluation_recalculer", "environnement_bo:evaluation_recalculer"):
            with self.subTest(nom):
                self.assertEqual(self.client.get(reverse(nom)).status_code, 405)
        self.assertEqual(EvaluationZone.objects.count(), 0)

    def test_pages_en_lecture_n_ecrivent_rien(self):
        for nom in ("environnement:evaluation", "environnement_bo:evaluation",
                    "environnement_bo:comparer"):
            self.assertEqual(self.client.get(reverse(nom)).status_code, 200)
        self.assertEqual(EvaluationZone.objects.count(), 0)
        self.assertEqual(ComparaisonZones.objects.count(), 0)
        self.assertTrue(all(z.scoreQualite is None for z in Environnement.objects.all()))

    def test_csrf_obligatoire(self):
        # Même connecté, un envoi sans jeton CSRF est refusé.
        from .utils_tests import creer_utilisateur
        client = Client(enforce_csrf_checks=True)
        client.force_login(creer_utilisateur("csrf_eval", "MotDePasse-Test-123", is_staff=True))
        for nom in ("environnement:evaluation_recalculer", "environnement_bo:evaluation_recalculer"):
            self.assertEqual(client.post(reverse(nom)).status_code, 403)
        client.get(reverse("environnement_bo:comparer"))
        self.assertEqual(client.post(reverse("environnement_bo:comparer"),
                                     {"choix": "gauche"}).status_code, 403)
        self.assertEqual(EvaluationZone.objects.count(), 0)
        self.assertEqual(ComparaisonZones.objects.count(), 0)

    def test_front_office_ignore_forcer_et_groq(self):
        self.client = client_admin()
        self.client.post(reverse("environnement:evaluation_recalculer"))
        with mock.patch.dict("os.environ", CLES_GROQ), \
                mock.patch("environnementapp.ia.explication_llm.urlopen") as urlopen:
            self.client.post(reverse("environnement:evaluation_recalculer"),
                             {"forcer": "1", "groq": "1"})
        urlopen.assert_not_called()
        self.assertEqual(EvaluationZone.objects.count(), 2)


class ComparaisonsConsolidationTest(TestCase):

    def setUp(self):
        self.client = client_admin()
        self.zones = [zone_complete(f"Zone {i}", surface=2.0 + i) for i in range(3)]

    def paire_affichee(self):
        r = self.client.get(reverse("environnement_bo:comparer"))
        return {"gauche": r.context["gauche"].pk, "droite": r.context["droite"].pk}

    def test_choix_sur_une_paire_qui_n_est_plus_en_cours_refuse(self):
        paire = self.paire_affichee()
        autre = {"gauche": paire["droite"], "droite": paire["gauche"]}  # onglet périmé
        r = self.client.post(reverse("environnement_bo:comparer"),
                             {"choix": "gauche", **autre}, follow=True)
        self.assertContains(r, "plus celle en cours")
        self.assertEqual(ComparaisonZones.objects.count(), 0)

    def test_double_envoi_un_seul_jugement(self):
        paire = self.paire_affichee()
        self.client.post(reverse("environnement_bo:comparer"), {"choix": "gauche", **paire},
                         follow=True)
        r = self.client.post(reverse("environnement_bo:comparer"), {"choix": "gauche", **paire},
                             follow=True)
        self.assertEqual(ComparaisonZones.objects.count(), 1)
        self.assertNotContains(r, "Jugement enregistré")

    def test_meme_paire_deux_fois_dans_une_serie_refusee(self):
        session = pref.session_comparaison({}, nouvelle=True)
        pref.enregistrer_jugement(self.zones[0], self.zones[1], "gauche", "J-x", session)
        with self.assertRaises(ValidationError):
            pref.enregistrer_jugement(self.zones[1], self.zones[0], "gauche", "J-x", session)
        self.assertEqual(ComparaisonZones.objects.count(), 1)

    def test_repetition_dans_une_nouvelle_serie_garde_le_plus_recent(self):
        s1 = pref.session_comparaison({}, nouvelle=True)
        s2 = pref.session_comparaison({}, nouvelle=True)
        ancien = pref.enregistrer_jugement(self.zones[0], self.zones[1], "gauche", "J-x", s1)
        recent = pref.enregistrer_jugement(self.zones[1], self.zones[0], "gauche", "J-x", s2)
        retenus, exclus = pref.jugements_entrainement()
        self.assertEqual([j.pk for j in retenus], [recent.pk])
        self.assertEqual([j.pk for j in exclus], [ancien.pk])
        snapshot = pref.construire_snapshot_preferences()
        self.assertEqual(snapshot["exclus"][0]["uuid"], str(ancien.uuid))

    def test_comparaisons_immuables(self):
        j = pref.enregistrer_jugement(self.zones[0], self.zones[1], "gauche", "J-x",
                                      pref.session_comparaison({}, nouvelle=True))
        choix_initial = j.choix
        with self.assertRaises(DonneeProtegeeError):
            ComparaisonZones.objects.update(choix=ChoixComparaison.B)
        with self.assertRaises(DonneeProtegeeError):
            ComparaisonZones.objects.all().delete()
        with self.assertRaises(DonneeProtegeeError):
            j.delete()
        j.choix = ChoixComparaison.EQUIVALENT
        with self.assertRaises(DonneeProtegeeError):
            j.save()
        self.assertEqual(ComparaisonZones.objects.get(pk=j.pk).choix, choix_initial)


class ApprentissageDesactiveTest(TestCase):

    def test_donnees_suffisantes_mais_aucun_entrainement(self):
        construire_jugements(nb_zones=8, juges=("J-1", "J-2"), nb_par_juge=15,
                             controles=6, accords=6)
        etat = pref.etat_apprentissage()
        self.assertTrue(etat["donnees_suffisantes"], etat["manques"])
        resultat = pref.entrainer_preferences()
        self.assertFalse(resultat["entraine"])
        self.assertEqual(resultat["motif"], "algorithme_non_active")
        self.assertEqual(ModeleIA.objects.count(), 0)
        self.assertEqual(etat["methode_active"], "experte")

    def test_modele_appris_actif_jamais_utilise(self):
        creer_modele_preferences(actif=True, decision="adopte")
        evaluation, _ = evaluer_zone(zone_complete())
        self.assertIsNone(evaluation.modele)
        self.assertEqual(evaluation.ponderation, Ponderation.EXPERTE)
        self.assertEqual(evaluation.poids_utilises["poids"], POIDS_EXPERTS)
        self.assertEqual(ModeleIA.objects.filter(type=TypeModeleIA.PREFERENCES).count(), 1)


class AffichagePartielTest(TestCase):

    def test_evaluation_partielle_signalee(self):
        zone = zone_complete("Zone partielle")
        evaluer_zone(zone)
        r = Client().get(reverse("environnement:evaluation"))
        self.assertContains(r, "Évaluation partielle : 75 % des critères")
        self.assertContains(r, "is-partielle")
        r = Client().get(reverse("environnement:detail", args=[zone.pk]))
        self.assertContains(r, "score calculé sur 75 % des critères")


# ---------------------------------------------------------------------------
# 8. Finalisation : politique « write », seuils, export, climat, Groq
# ---------------------------------------------------------------------------

def construire_jugements(nb_zones=8, juges=("J-1", "J-2"), nb_par_juge=15,
                         controles=6, accords=6):
    """Jugements initiaux « équivalent » ; les `accords` premiers contrôles
    redonnent « équivalent », les suivants un choix différent (désaccord)."""
    zones = [zone_complete(f"Zone J{i}", surface=1.0 + i) for i in range(nb_zones)]
    paires = list(combinations(zones, 2))
    initiaux = []
    for k, juge in enumerate(juges):
        session = pref.session_comparaison({}, nouvelle=True)
        for i in range(nb_par_juge):
            a, b = paires[(k * 7 + i) % len(paires)]
            initiaux.append((pref.enregistrer_jugement(a, b, "equivalent", juge, session),
                             a, b, juge, session))
    for n, (initial, a, b, juge, session) in enumerate(initiaux[:controles]):
        pref.enregistrer_jugement(b, a, "equivalent" if n < accords else "gauche",
                                  juge, session, controle_de=initial)
    return zones


class PolitiqueEcritureTest(TestCase):

    def setUp(self):
        self.zones = [zone_complete("Zone P1"), zone_complete("Zone P2", surface=4.0)]

    def test_anonyme_ne_peut_pas_calculer(self):
        client = Client()
        for nom, page in (("environnement:evaluation_recalculer", "environnement:evaluation"),
                          ("environnement_bo:evaluation_recalculer", "environnement_bo:evaluation")):
            with self.subTest(nom), mock.patch.dict("os.environ", CLES_GROQ), \
                    mock.patch("environnementapp.ia.explication_llm.urlopen") as urlopen:
                r = client.post(reverse(nom), {"forcer": "1", "groq": "1"})
                self.assertEqual(r.status_code, 302)
                self.assertTrue(r.url.startswith(reverse("login")))
                self.assertTrue(r.url.endswith("next=" + reverse(page)))
                urlopen.assert_not_called()
        self.assertEqual(EvaluationZone.objects.count(), 0)
        self.assertTrue(all(z.scoreQualite is None for z in Environnement.objects.all()))

    def test_anonyme_ne_peut_pas_juger(self):
        client = Client()
        r = client.get(reverse("environnement_bo:comparer"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "réservées aux administrateurs")
        self.assertNotContains(r, "Se connecter pour calculer")
        self.assertNotContains(r, "data-connexion-requise")
        self.assertNotContains(r, "est plus favorable")
        self.assertNotIn(pref.CLE_EN_COURS, client.session)
        for donnees in ({"choix": "gauche", "gauche": self.zones[0].pk, "droite": self.zones[1].pk},
                        {"action": "nouvelle_serie"}):
            r = client.post(reverse("environnement_bo:comparer"), donnees)
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r.url.startswith(reverse("login")))
        self.assertEqual(ComparaisonZones.objects.count(), 0)

    def test_consultation_accessible_sans_connexion(self):
        client = Client()
        for url in (reverse("environnement:evaluation"), reverse("environnement_bo:evaluation"),
                    reverse("environnement:detail", args=[self.zones[0].pk]),
                    reverse("environnement_bo:detail", args=[self.zones[0].pk]),
                    reverse("environnement:liste"), reverse("environnement_bo:liste")):
            with self.subTest(url):
                self.assertEqual(client.get(url).status_code, 200)
        for url in (reverse("environnement:evaluation"), reverse("environnement_bo:evaluation")):
            r = client.get(url)
            self.assertNotContains(r, "Se connecter pour calculer")
            self.assertNotContains(r, "data-connexion-requise")
            self.assertNotContains(r, "data-recalculer")

    def test_utilisateur_ordinaire_refuse_403(self):
        client = client_connecte("apiculteur_ordinaire")
        for nom in ("environnement:evaluation_recalculer", "environnement_bo:evaluation_recalculer"):
            with self.subTest(nom), mock.patch.dict("os.environ", CLES_GROQ), \
                    mock.patch("environnementapp.ia.explication_llm.urlopen") as urlopen:
                r = client.post(reverse(nom), {"forcer": "1", "groq": "1"})
                self.assertEqual(r.status_code, 403)
                urlopen.assert_not_called()
        r = client.get(reverse("environnement_bo:evaluation"))
        self.assertNotContains(r, "data-recalculer")
        self.assertNotContains(r, "Se connecter pour calculer")
        self.assertNotContains(r, "data-connexion-requise")
        r = client.get(reverse("environnement_bo:comparer"))
        self.assertContains(r, "réservées aux administrateurs")
        self.assertNotIn(pref.CLE_EN_COURS, client.session)
        r = client.post(reverse("environnement_bo:comparer"),
                        {"choix": "gauche", "gauche": self.zones[0].pk, "droite": self.zones[1].pk})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(EvaluationZone.objects.count(), 0)
        self.assertEqual(ComparaisonZones.objects.count(), 0)

    def test_administrateur_autorise(self):
        client = client_admin("admin_autorise")
        r = client.get(reverse("environnement_bo:evaluation"))
        self.assertContains(r, "data-recalculer")
        self.assertNotContains(r, "Se connecter pour calculer")
        self.assertNotContains(r, "data-connexion-requise")
        # Aucun bouton de calcul dans le front-office, même pour un administrateur.
        self.assertNotContains(client.get(reverse("environnement:evaluation")), "data-recalculer")
        client.post(reverse("environnement:evaluation_recalculer"))
        self.assertEqual(EvaluationZone.objects.count(), 2)
        client.post(reverse("environnement_bo:evaluation_recalculer"), {"forcer": "1"})
        self.assertEqual(EvaluationZone.objects.count(), 4)
        r = client.get(reverse("environnement_bo:comparer"))
        paire = {"gauche": r.context["gauche"].pk, "droite": r.context["droite"].pk}
        client.post(reverse("environnement_bo:comparer"), {"choix": "droite", **paire})
        self.assertEqual(ComparaisonZones.objects.count(), 1)

    def test_pseudonyme_stable_par_utilisateur_et_non_identifiant(self):
        from .utils_tests import creer_utilisateur
        u1 = creer_utilisateur("juge_un", "MotDePasse-Test-123")
        u2 = creer_utilisateur("juge_deux", "MotDePasse-Test-123")
        p1, p1_bis, p2 = (pref.pseudonyme_juge({}, u1), pref.pseudonyme_juge({}, u1),
                          pref.pseudonyme_juge({}, u2))
        self.assertEqual(p1, p1_bis)
        self.assertNotEqual(p1, p2)
        self.assertNotIn("juge_un", p1)
        self.assertNotEqual(p1, f"J-{u1.pk}")


class SeuilsApprentissageTest(TestCase):

    def verifier_bloque(self, condition):
        etat = pref.etat_apprentissage()
        self.assertFalse(etat["donnees_suffisantes"])
        echecs = [c["nom"] for c in etat["conditions"] if not c["ok"]]
        self.assertEqual(echecs, [condition] if isinstance(condition, str) else condition)
        resultat = pref.entrainer_preferences()
        self.assertFalse(resultat["entraine"])
        self.assertEqual(resultat["motif"], "donnees_insuffisantes")
        self.assertEqual(ModeleIA.objects.count(), 0)
        return etat

    def test_seuils_valides(self):
        self.assertEqual(pref.MIN_JUGEMENTS_ENTRAINEMENT, 30)
        self.assertEqual(pref.MIN_ZONES_DISTINCTES, 8)
        self.assertEqual(pref.MIN_JUGES_DISTINCTS, 2)
        self.assertEqual(pref.MIN_TAUX_ACCORD, 0.70)
        self.assertEqual(pref.MIN_CONTROLES, 6)

    def test_30_jugements_suffisent_29_non(self):
        zones = construire_jugements(juges=("J-1", "J-2"), nb_par_juge=15)
        self.assertTrue(pref.etat_apprentissage()["donnees_suffisantes"])
        self.assertEqual(len(zones), 8)

    def test_jugements_insuffisants(self):
        construire_jugements(nb_par_juge=14)          # 28 jugements
        self.verifier_bloque("jugements")

    def test_29_jugements_bloques(self):
        zones = [zone_complete(f"Zone K{i}", surface=1.0 + i) for i in range(8)]
        paires = list(combinations(zones, 2))
        s1, s2 = (pref.session_comparaison({}, nouvelle=True) for _ in range(2))
        initiaux = [pref.enregistrer_jugement(a, b, "equivalent", "J-1", s1) for a, b in paires[:15]]
        initiaux += [pref.enregistrer_jugement(a, b, "equivalent", "J-2", s2) for a, b in paires[7:21]]
        for j in initiaux[:6]:
            pref.enregistrer_jugement(j.zone_b, j.zone_a, "equivalent", j.juge, j.session,
                                      controle_de=j)
        self.assertEqual(pref.etat_apprentissage()["jugements"], 29)
        self.verifier_bloque("jugements")

    def test_zones_insuffisantes(self):
        construire_jugements(nb_zones=7)              # 21 paires, 7 zones
        self.verifier_bloque("zones")

    def test_un_seul_juge(self):
        construire_jugements(nb_zones=9, juges=("J-seul",), nb_par_juge=30)
        self.verifier_bloque("juges")

    def test_accord_insuffisant(self):
        construire_jugements(controles=6, accords=4)  # 66,7 %
        etat = self.verifier_bloque("accord")
        self.assertAlmostEqual(etat["taux_accord"], 4 / 6)

    def test_accord_exactement_70_suffit(self):
        construire_jugements(controles=10, accords=7)
        self.assertTrue(pref.etat_apprentissage()["donnees_suffisantes"])
        self.assertEqual(ModeleIA.objects.count(), 0)

    def test_controles_insuffisants_meme_avec_accord_parfait(self):
        construire_jugements(controles=5, accords=5)
        self.verifier_bloque(["controles", "accord"])

    def test_aucun_controle_taux_non_mesurable(self):
        construire_jugements(controles=0, accords=0)
        etat = self.verifier_bloque(["controles", "accord"])
        self.assertIsNone(etat["taux_accord"])
        self.assertIsNone(etat["intervalle_accord_95"])

    def test_controles_exclus_du_decompte(self):
        construire_jugements(controles=6, accords=6)
        etat = pref.etat_apprentissage()
        self.assertEqual(etat["jugements"], 30)
        self.assertEqual(etat["controles"], 6)

    def test_intervalle_wilson(self):
        bas, haut = pref.intervalle_wilson(7, 10)
        self.assertLess(bas, 0.7)
        self.assertGreater(haut, 0.7)
        self.assertEqual(pref.intervalle_wilson(0, 0), None)


class ExportAnonymiseTest(TestCase):

    def test_export_sans_session_ni_heure_ni_identite(self):
        zones = construire_jugements(controles=6, accords=6)
        jugements = list(ComparaisonZones.objects.all())
        snapshot = pref.construire_snapshot_preferences()
        texte = json.dumps(snapshot, ensure_ascii=False)
        self.assertEqual(snapshot["format"], "pref-json-2")
        self.assertEqual(len(snapshot["jugements"]), 30)
        self.assertEqual(len(snapshot["controles"]), 6)
        for j in snapshot["jugements"]:
            self.assertNotIn("session", j)
            self.assertNotIn("cree_le", j)
            self.assertRegex(j["date"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertIn(j["juge"], ("J1", "J2"))
        for j in jugements:
            self.assertNotIn(str(j.session), texte)
            self.assertNotIn(j.juge, texte)
            self.assertNotIn(j.cree_le.isoformat(), texte)
        for zone in zones:
            self.assertNotIn(zone.nomZone, texte)
        self.assertEqual(set(snapshot), {"format", "version_criteres", "ordre_criteres",
                                         "regle_selection", "validation", "jugements",
                                         "controles", "exclus", "etats"})


class ReferencesFinalisationTest(TestCase):

    def setUp(self):
        self.zone = zone_complete("Zone réf", latitude=36.80, longitude=10.20)

    def donnees(self):
        return climat_service.donnees_climatiques(self.zone, climat_service.references_actives())

    def test_duree_minimale_10_ans(self):
        creer_climat(vol=vol_complet(), periode_debut=date(2015, 1, 1),
                     periode_fin=date(2023, 12, 31))                     # 9 ans
        self.assertIsNone(self.donnees()["vol"])
        ClimatReference.objects.update(active=False)
        creer_climat(vol=vol_complet(), periode_debut=date(2014, 1, 1),
                     periode_fin=date(2023, 12, 31), lat=36.80, lon=10.20)  # 10 ans
        self.assertIsNotNone(self.donnees()["vol"])

    def test_reference_recente_non_signalee(self):
        creer_climat(vol=vol_complet(), periode_debut=date(2014, 1, 1), periode_fin=date(2023, 12, 31))
        self.assertFalse(self.donnees()["vol"]["ancienne"])

    def test_reference_ancienne_utilisee_et_signalee(self):
        creer_climat(vol=vol_complet(), extremes={"jours_gel_par_an": 1, "jours_chaleur_par_an": 1},
                     periode_debut=date(1991, 1, 1), periode_fin=date(2000, 12, 31))
        evaluation, _ = evaluer_zone(self.zone)
        self.assertEqual(evaluation.completude, 100.0)
        self.assertTrue(evaluation.facteurs["entrees"]["vol"]["ancienne"])
        self.assertTrue(any("Référence climatique ancienne (période 1991–2000" in r
                            for r in evaluation.risques))
        self.assertIn("Référence climatique ancienne", evaluation.explication)
        r = Client().get(reverse("environnement:evaluation"))
        self.assertContains(r, "data-reference-ancienne")

    def test_limite_des_15_ans(self):
        aujourd_hui = date(2026, 12, 15)
        ref = ClimatReference(periode_debut=date(2001, 1, 1), periode_fin=date(2011, 12, 15))
        self.assertFalse(climat_service.reference_ancienne(ref, aujourd_hui))
        ref.periode_fin = date(2011, 12, 14)
        self.assertTrue(climat_service.reference_ancienne(ref, aujourd_hui))

    def test_unites_obligatoires(self):
        vol = vol_complet()
        for unites in (None, {}, {"vol": "heures_par_jour"}):
            stats = {"vol": vol} if unites is None else {"unites": unites, "vol": vol}
            self.assertIsNone(climat_service.proportion_vol(ClimatReference(statistiques_mensuelles=stats)))
        self.assertIsNotNone(climat_service.proportion_vol(ClimatReference(
            statistiques_mensuelles={"unites": {"vol": "heures_cumulees_par_mois"}, "vol": vol})))
        ext = {"jours_gel_par_an": 2, "jours_chaleur_par_an": 3}
        self.assertIsNone(climat_service.jours_extremes(ClimatReference(
            statistiques_saisonnieres={"unites": {"extremes": "jours_par_mois"}, "extremes": ext})))
        self.assertEqual(climat_service.jours_extremes(ClimatReference(
            statistiques_saisonnieres={"unites": {"extremes": "jours_par_an"}, "extremes": ext})), 5)


class GroqFaitsConservesTest(SimpleTestCase):
    original = ("Score de 39,0/100 : zone « peu favorable ». "
                "Risque environnemental critique : score plafonné à 39/100.")

    def test_faits_conserves(self):
        ok = "Zone peu favorable (39,0/100) : le score est plafonné à 39/100 à cause du risque."
        self.assertTrue(explication_llm.texte_fidele(self.original, ok))

    def test_classe_modifiee_rejetee(self):
        self.assertFalse(explication_llm.texte_fidele(
            self.original, "Zone favorable (39,0/100), score plafonné à 39/100."))

    def test_score_omis_rejete(self):
        self.assertFalse(explication_llm.texte_fidele(
            self.original, "Zone peu favorable, score plafonné à cause du risque."))

    def test_plafond_omis_rejete(self):
        self.assertFalse(explication_llm.texte_fidele(
            self.original, "Zone peu favorable avec 39,0/100 et un risque important."))


class FormuleConserveeTest(SimpleTestCase):

    def test_ponderations_et_version_inchangees(self):
        from .ia.evaluation import VERSION_FORMULE
        self.assertEqual(VERSION_FORMULE, "expert-1.0")
        self.assertEqual(list(POIDS_EXPERTS.items()), [
            ("floraison", 25), ("vegetation", 25), ("surface", 20),
            ("vol", 15), ("extremes", 10), ("risque", 5)])

    def test_valeurs_de_reference(self):
        # (0,6×25 + 0,7×25 + 1×20 + 0,6×5) / 75 × 100 = 74,0
        r = evaluer({"niveauFloraison": NiveauFloraison.MOYENNE,
                     "typeVegetation": TypeVegetation.FORET, "surface": 12.0,
                     "niveauRisque": NiveauRisque.MOYEN, "age_releve_jours": 9})
        self.assertEqual((r.score, r.classe, r.completude, r.fiabilite),
                         (74.0, ClasseEvaluation.FAVORABLE, 75.0, 75.0))


class ConsultationLibreFrontOfficeTest(TestCase):
    """Le front-office montre tout en lecture seule, sans aucune connexion."""

    def setUp(self):
        self.complete = zone_complete("Verger Public", typeVegetation=TypeVegetation.VERGER)
        self.partielle = zone_complete("Maquis Public", typeVegetation=TypeVegetation.MAQUIS,
                                       niveauFloraison=NiveauFloraison.FAIBLE)
        self.sans = creer_zone("Zone Publique Non Évaluée", surface=0.0)
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3},
                     source=SourceClimat.ERA5_LAND)
        Environnement.objects.filter(pk=self.partielle.pk).update(latitude=35.0, longitude=9.0)
        self.partielle.refresh_from_db()
        self.eval_complete, _ = evaluer_zone(self.complete)
        self.eval_partielle, _ = evaluer_zone(self.partielle)

    def test_visiteur_voit_carte_classement_et_details(self):
        client = Client()
        r = client.get(reverse("environnement:evaluation"))
        self.assertEqual(r.status_code, 200)
        # Carte schématique et ses points.
        self.assertContains(r, "data-plan-zones")
        self.assertContains(r, 'id="env-points-plan"')
        self.assertContains(r, f'data-zone="{self.complete.pk}"')
        # Classement, scores, classes, complétude, fiabilité.
        self.assertContains(r, "Classement des zones")
        self.assertContains(r, f"{self.eval_complete.score:.1f}".replace(".", ","))
        self.assertContains(r, self.eval_complete.get_classe_display())
        self.assertContains(r, "Fiabilité")
        self.assertContains(r, "Complétude")
        # Évaluation partielle, facteurs, explications, risques, détails.
        self.assertContains(r, "Évaluation partielle")
        self.assertContains(r, "Facteurs favorables")
        self.assertContains(r, "Facteurs défavorables")
        self.assertContains(r, "Critères et explication")
        self.assertContains(r, "env-eval-risques")
        self.assertContains(r, "Pas encore évaluée")
        # Aucune demande de connexion, aucun bouton d'écriture.
        self.assertNotContains(r, "Se connecter pour calculer")
        self.assertNotContains(r, "data-connexion-requise")
        self.assertNotContains(r, "data-recalculer")
        self.assertNotContains(r, reverse("environnement:evaluation_recalculer"))

    def test_consultation_ne_declenche_aucune_ecriture(self):
        avant = (EvaluationZone.objects.count(), ComparaisonZones.objects.count(),
                 list(Environnement.objects.order_by("pk").values_list("scoreQualite", flat=True)))
        client = Client()
        for url in (reverse("environnement:evaluation"),
                    reverse("environnement:detail", args=[self.complete.pk]),
                    reverse("environnement:detail", args=[self.sans.pk])):
            self.assertEqual(client.get(url).status_code, 200)
        apres = (EvaluationZone.objects.count(), ComparaisonZones.objects.count(),
                 list(Environnement.objects.order_by("pk").values_list("scoreQualite", flat=True)))
        self.assertEqual(avant, apres)

    def test_visiteur_ne_peut_pas_calculer_par_post(self):
        avant = EvaluationZone.objects.count()
        r = Client().post(reverse("environnement:evaluation_recalculer"))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.url.startswith(reverse("login")))
        r = client_connecte("visiteur_inscrit").post(reverse("environnement:evaluation_recalculer"))
        self.assertEqual(r.status_code, 403)
        self.assertEqual(EvaluationZone.objects.count(), avant)

    def test_csrf_toujours_exige(self):
        from .utils_tests import creer_utilisateur
        client = Client(enforce_csrf_checks=True)
        client.force_login(creer_utilisateur("admin_csrf_fo", "MotDePasse-Test-123", is_staff=True))
        avant = EvaluationZone.objects.count()
        self.assertEqual(client.post(reverse("environnement:evaluation_recalculer")).status_code, 403)
        self.assertEqual(client.post(reverse("environnement_bo:evaluation_recalculer")).status_code, 403)
        self.assertEqual(EvaluationZone.objects.count(), avant)


# ---------------------------------------------------------------------------
# 9. Carte : rendu SVG, libellés, légende et données d'interaction
# ---------------------------------------------------------------------------

import re  # noqa: E402

from .ia.service_evaluation import (  # noqa: E402
    HAUTEUR_MIN_PLAN, HAUTEUR_PLAN, LARGEUR_PLAN, MAX_LIGNES_NOM, RAYON_FORME,
    TOLERANCE_ECHELLE, cadrage_plan, composer_plan, echelle_plan, ecarter_formes,
    largeur_disponible, largeur_texte, rayon_plan, snapshot_plan, texte_hexagone,
)

NOMBRE_SVG = r"-?\d+(?:\.\d+)?"


class CarteZonesTest(TestCase):

    def setUp(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3},
                     source=SourceClimat.ERA5_LAND)
        # Noms longs et zones proches : cas qui produisaient lettres isolées et chevauchements.
        self.complete = zone_complete("Prairie Référence Incomplète du Plateau",
                                      latitude=36.80, longitude=10.20)
        self.proche = zone_complete("Friche du Banc d'Essai Voisine", latitude=36.81,
                                    longitude=10.21, niveauFloraison=NiveauFloraison.ABSENTE,
                                    typeVegetation=TypeVegetation.AUTRE, surface=1.0,
                                    niveauRisque=NiveauRisque.ELEVE)
        self.partielle = zone_complete("Maquis Hors Grille", latitude=35.80, longitude=10.60,
                                       typeVegetation=TypeVegetation.MAQUIS)
        self.non_evaluee = zone_complete("Champ Jamais Calculé", latitude=36.20, longitude=9.90)
        for zone in (self.complete, self.proche, self.partielle):
            evaluer_zone(zone)
        self.html = Client().get(reverse("environnement:evaluation")).content.decode()
        self.svg = re.search(r"<svg viewBox.*?</svg>", self.html, re.S).group(0)

    def test_coordonnees_svg_sans_virgule_decimale(self):
        # Cause du bug : « 407,7 » (format français) est invalide en SVG.
        largeur, hauteur = map(int, re.search(r'viewBox="0 0 (\d+) (\d+)"', self.svg).groups())
        self.assertEqual(largeur, LARGEUR_PLAN)
        self.assertTrue(HAUTEUR_MIN_PLAN <= hauteur <= HAUTEUR_PLAN)
        for attribut in ("x", "y"):
            for valeur in re.findall(rf'<text[^>]* {attribut}="([^"]*)"', self.svg):
                self.assertRegex(valeur, rf"^{NOMBRE_SVG}$")
        for points in re.findall(r'<polygon[^>]* points="([^"]*)"', self.svg):
            sommets = points.split(" ")
            self.assertEqual(len(sommets), 6)
            for sommet in sommets:
                self.assertRegex(sommet, rf"^{NOMBRE_SVG},{NOMBRE_SVG}$")
                x, y = map(float, sommet.split(","))
                self.assertTrue(0 <= x <= largeur and 0 <= y <= hauteur)

    def test_une_forme_coloree_par_zone(self):
        attendu = {
            self.complete.pk: "env-classe-tres-favorable",
            self.non_evaluee.pk: "env-classe-non-evaluee",
        }
        formes = re.findall(r'<g class="env-eval-point ([^"]*)"\s+data-zone="(\d+)"', self.svg)
        self.assertEqual(len(formes), 4)
        self.assertEqual(self.svg.count('class="env-eval-forme"'), 4)
        classes = {int(z): c for c, z in formes}
        for pk, css in attendu.items():
            self.assertIn(css, classes[pk])
        self.assertIn("is-partielle", classes[self.partielle.pk])
        self.assertNotIn("is-partielle", classes[self.complete.pk])
        self.assertIn('tabindex="0"', self.svg)
        self.assertIn('role="button"', self.svg)

    def test_noms_complets_et_lisibles(self):
        import html as html_module
        for zone in (self.complete, self.proche, self.partielle, self.non_evaluee):
            groupe = re.search(rf'data-zone="{zone.pk}".*?</g>\s*</g>', self.svg, re.S).group(0)
            # Nom complet dans l'étiquette accessible ; dans l'hexagone, il est coupé en
            # 3 lignes au plus et, s'il est trop long, abrégé de façon signalée.
            self.assertIn(f'aria-label="{zone.nomZone}'.replace("'", "&#x27;"), groupe)
            lignes = [html_module.unescape(t) for t in re.findall(r"<tspan[^>]*>([^<]*)</tspan>", groupe)]
            texte = " ".join(lignes)
            if "data-nom-abrege" in groupe:
                self.assertTrue(texte.endswith("…"))
                self.assertTrue(zone.nomZone.startswith(texte[:-1].rstrip()))
            else:
                self.assertEqual(texte, zone.nomZone)

    def test_legende_couvre_toutes_les_couleurs_du_plan(self):
        legende = re.search(r"data-legende-plan>(.*?)</ul>", self.html, re.S).group(1)
        classes_legende = set(re.findall(r"env-classe-[a-z-]+", legende))
        classes_plan = set(re.findall(r"env-classe-[a-z-]+", self.svg))
        self.assertTrue(classes_plan <= classes_legende, classes_plan - classes_legende)
        self.assertIn("env-pastille-partielle", legende)
        # Chaque classe de la légende a une couleur définie dans la feuille de style.
        from django.contrib.staticfiles import finders
        css = open(finders.find("css/environnement.css"), encoding="utf-8").read()
        for classe in classes_legende:
            self.assertRegex(css, rf"\.{classe} \{{ --env-classe:")

    def test_donnees_du_panneau_apres_clic(self):
        donnees = json.loads(re.search(
            r'<script id="env-points-plan" type="application/json">(.*?)</script>',
            self.html, re.S).group(1))
        par_id = {d["id"]: d for d in donnees}
        e = par_id[self.complete.pk]["evaluation"]
        for cle in ("score", "classe", "completude", "fiabilite", "favorables",
                    "defavorables", "manquants", "criteres"):
            self.assertIn(cle, e)
        self.assertEqual(par_id[self.complete.pk]["nom"], self.complete.nomZone)
        self.assertIsNone(par_id[self.non_evaluee.pk]["evaluation"])
        self.assertTrue(par_id[self.partielle.pk]["partielle"])
        self.assertTrue(e["favorables"])
        self.assertTrue(par_id[self.proche.pk]["evaluation"]["defavorables"])

    def test_panneau_non_vide_avant_selection(self):
        fiche = re.search(r"data-fiche-zone>(.*?)</aside>", self.html, re.S).group(1)
        self.assertIn("4 zone(s) sur le plan, dont 3 évaluée(s)", fiche)
        self.assertIn("Cliquez sur une zone", fiche)

    def test_script_d_interaction_present(self):
        from django.contrib.staticfiles import finders
        self.assertIn("js/environnement/evaluation.js", self.html)
        js = open(finders.find("js/environnement/evaluation.js"), encoding="utf-8").read()
        for attendu in ('getElementById("env-points-plan")', '"click"', '"keydown"',
                        "Fiabilité", "complétude", "Facteurs favorables",
                        "Facteurs défavorables", "is-selected", "textContent"):
            self.assertIn(attendu, js)
        self.assertNotIn("innerHTML", js)   # aucune injection de HTML


class TexteHexagoneTest(SimpleTestCase):
    """Nom (et score) DANS l'hexagone : jamais de texte qui déborde."""

    NOMS = ["Prairie Référence Incomplète", "Verger Zone Critique", "Lisière du Bois Test",
            "Friche du Banc d'Essai", "Zone", "Superlongnomsansespacesquinetientpasdutout",
            "Très très long nom de zone apicole avec beaucoup de mots pour tester l'abréviation"]

    def verifier(self, nom, a_un_score, rayon=RAYON_FORME):
        t = texte_hexagone(nom, a_un_score, rayon)
        self.assertTrue(1 <= len(t["lignes"]) <= MAX_LIGNES_NOM)
        for texte, dy in t["lignes"]:
            self.assertTrue(texte)
            self.assertLessEqual(largeur_texte(texte, t["taille_nom"]),
                                 largeur_disponible(dy, t["taille_nom"], rayon) + 1e-6, (nom, texte))
        return t

    def test_tous_les_noms_tiennent(self):
        for rayon in (RAYON_FORME, 44, 36):
            for nom in self.NOMS:
                for a_un_score in (True, False):
                    self.verifier(nom, a_un_score, rayon)

    def test_nom_complet_coupe_sur_plusieurs_lignes(self):
        t = self.verifier("Prairie Référence Incomplète", True)
        self.assertTrue(t["complet"])
        self.assertEqual(" ".join(l for l, _ in t["lignes"]), "Prairie Référence Incomplète")
        self.assertEqual(len(t["lignes"]), 3)
        self.assertEqual([l for l, _ in self.verifier("Zone", False)["lignes"]], ["Zone"])

    def test_nom_trop_long_abrege(self):
        for nom in self.NOMS[-2:]:
            t = self.verifier(nom, True)
            self.assertFalse(t["complet"])
            self.assertTrue(t["lignes"][-1][0].endswith("…"))

    def test_rayon_selon_nombre_de_zones(self):
        self.assertEqual(rayon_plan(1), RAYON_FORME)
        self.assertEqual(rayon_plan(12), RAYON_FORME)
        self.assertLess(rayon_plan(13), RAYON_FORME)
        self.assertLessEqual(rayon_plan(100), rayon_plan(24))


# ---------------------------------------------------------------------------
# 10. Plan intelligent : indicateurs, synthèse, états, écartement, échelle
# ---------------------------------------------------------------------------

import math  # noqa: E402
from types import SimpleNamespace  # noqa: E402


def _page_plan(client=None, nom="environnement:evaluation"):
    html = (client or Client()).get(reverse(nom)).content.decode()
    svg = re.search(r"<svg viewBox.*?</svg>", html, re.S).group(0)
    donnees = json.loads(re.search(
        r'<script id="env-points-plan" type="application/json">(.*?)</script>',
        html, re.S).group(1))
    return html, svg, {d["id"]: d for d in donnees}


class PlanIntelligentTest(TestCase):

    def test_aucun_score_affiche_sans_evaluation(self):
        zone_complete("Alpha", latitude=36.8, longitude=10.2)
        zone_complete("Beta", latitude=36.5, longitude=10.6)
        html, svg, donnees = _page_plan()
        self.assertEqual(EvaluationZone.objects.count(), 0)
        # Aucun score inventé : pas de texte de score, étiquette « Non évaluée ».
        self.assertNotIn('class="env-eval-score"', svg)
        self.assertEqual(len(re.findall(r'<g class="env-eval-classe"[^>]*>.*?>Non évaluée</text>', svg, re.S)), 2)
        self.assertEqual(svg.count('class="env-eval-point env-classe-non-evaluee"'), 2)
        self.assertNotIn("/100", svg)
        kpis = re.search(r"data-indicateurs-plan>(.*?)</dl>", html, re.S).group(1)
        self.assertIn("<strong>0/2</strong>", kpis)
        self.assertIn("aucune zone notée", kpis)
        self.assertNotIn("data-selectionner-zone", html)
        self.assertNotIn("data-meilleures-zones", html)
        self.assertIn("Aucune zone notée pour l'instant.", html)
        self.assertTrue(all(d["evaluation"] is None for d in donnees.values()))
        self.assertNotIn("MAQUETTE", html.upper().replace("MAQUIS", ""))

    def test_etats_indicateurs_et_classement_compact(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3},
                     source=SourceClimat.ERA5_LAND)
        bonne = zone_complete("Très bonne", latitude=36.80, longitude=10.20)
        partielle = zone_complete("Partielle", latitude=35.80, longitude=10.60,
                                  typeVegetation=TypeVegetation.MAQUIS)
        faible = zone_complete("Faible", latitude=36.40, longitude=9.90,
                               niveauFloraison=NiveauFloraison.ABSENTE,
                               typeVegetation=TypeVegetation.AUTRE, surface=1.0,
                               niveauRisque=NiveauRisque.ELEVE)
        insuffisante = creer_zone("Insuffisante", latitude=36.2, longitude=10.4, surface=0.0)
        jamais = zone_complete("Jamais calculée", latitude=36.0, longitude=10.9)
        for zone in (bonne, partielle, faible, insuffisante):
            evaluer_zone(zone)
        html, svg, donnees = _page_plan()

        evaluations = {e.zone_id: e for e in EvaluationZone.objects.all()}
        notees = sorted((e for e in evaluations.values() if e.score is not None),
                        key=lambda e: -e.score)
        self.assertIsNone(evaluations[insuffisante.pk].score)

        # Texte de chaque hexagone = résultat enregistré, jamais estimé.
        for zone in (bonne, partielle, faible, insuffisante, jamais):
            e = evaluations.get(zone.pk)
            attendu = None if e is None or e.score is None else f"{e.score:.1f}".replace(".", ",")
            self.assertEqual(donnees[zone.pk]["svg"]["score"], attendu)
            css = "non-evaluee" if e is None else donnees[zone.pk]["evaluation"]["css"]
            self.assertRegex(svg, rf'class="env-eval-point env-classe-{css}[^"]*"\s+data-zone="{zone.pk}"')
        self.assertEqual(donnees[insuffisante.pk]["css"], "insuffisante")
        self.assertEqual(donnees[jamais.pk]["css"], "non-evaluee")
        self.assertTrue(donnees[partielle.pk]["partielle"])
        self.assertEqual(donnees[bonne.pk]["surface"], bonne.surface)

        plan = composer_plan(tableau_evaluations(), "environnement:detail")
        ind = plan["indicateurs"]
        self.assertEqual((ind["nb_zones"], ind["nb_evaluees"], ind["nb_notees"]), (5, 4, 3))
        self.assertEqual(ind["nb_non_evaluees"], 1)
        moyenne = round(sum(e.score for e in notees) / len(notees), 1)
        self.assertEqual(ind["score_moyen"], moyenne)
        self.assertEqual(ind["nb_partielles"], sum(
            1 for e in notees if e.completude < 100))
        self.assertEqual(ind["meilleure"]["id"], notees[0].zone_id)
        self.assertEqual([m["id"] for m in plan["meilleures"]], [e.zone_id for e in notees[:3]])
        self.assertEqual(sum(r["nombre"] for r in plan["repartition"]), 5)
        self.assertIn({"css": "non-evaluee", "libelle": "Non évaluée", "nombre": 1}, plan["repartition"])

        kpis = re.search(r"data-indicateurs-plan>(.*?)</dl>", html, re.S).group(1)
        self.assertIn("<strong>4/5</strong>", kpis)
        self.assertIn(f"<strong>{moyenne:.1f}</strong>".replace(".", ","), kpis)
        self.assertIn(f'data-selectionner-zone="{notees[0].zone_id}"', kpis)
        top = re.search(r"data-meilleures-zones>(.*?)</ol>", html, re.S).group(1)
        self.assertEqual(top.count("<li>"), 3)
        self.assertEqual([int(i) for i in re.findall(r'data-selectionner-zone="(\d+)"', top)],
                         [e.zone_id for e in notees[:3]])
        self.assertNotIn(f'data-selectionner-zone="{insuffisante.pk}"', html)
        self.assertNotIn(f'data-selectionner-zone="{jamais.pk}"', html)

    def test_taille_fixe_et_position_reelle_conservee(self):
        a = creer_zone("Grande", latitude=36.80, longitude=10.20, surface=50.0)
        b = creer_zone("Petite", latitude=36.801, longitude=10.201, surface=0.5)
        c = creer_zone("Lointaine", latitude=36.0, longitude=11.0, surface=3.0)
        html, svg, donnees = _page_plan()
        rayons = set()
        for points in re.findall(r'class="env-eval-forme" points="([^"]*)"', svg):
            sommets = [tuple(map(float, s.split(","))) for s in points.split(" ")]
            rayons.add(round(math.dist(sommets[0], sommets[3]) / 2))
        self.assertEqual(rayons, {RAYON_FORME})   # la surface ne change pas la taille
        positions = plan_des_zones([a, b, c])
        for zone in (a, b, c):
            self.assertEqual((donnees[zone.pk]["x"], donnees[zone.pk]["y"]), positions[zone.pk])
        for zone in (a, b):    # se chevaucheraient : écartées, position réelle marquée
            d = donnees[zone.pk]
            self.assertTrue(d["svg"]["deplace"])
            self.assertIn(f'cx="{d["svg"]["ax"]}" cy="{d["svg"]["ay"]}" r="3" data-position-reelle="{zone.pk}"', svg)
            self.assertIn(f'data-lien-zone="{zone.pk}"', svg)
        self.assertFalse(donnees[c.pk]["svg"]["deplace"])
        self.assertNotIn(f'data-position-reelle="{c.pk}"', svg)
        centres = [(float(d["svg"]["cx"]), float(d["svg"]["cy"])) for d in donnees.values()]
        for p, q in combinations(centres, 2):
            self.assertGreaterEqual(math.dist(p, q), 2 * RAYON_FORME)
        self.assertIn("légèrement écarté(s)", html)

    def test_echelle_affichee_seulement_si_fiable(self):
        creer_zone("Ouest", latitude=36.8, longitude=10.0)
        creer_zone("Est", latitude=36.5, longitude=10.5)
        html, svg, _ = _page_plan()
        self.assertIn("data-echelle-plan", svg)
        self.assertNotIn("data-echelle-masquee", html)
        creer_zone("Voisine", latitude=36.8005, longitude=10.0005)
        html, svg, _ = _page_plan()
        self.assertNotIn("data-echelle-plan", svg)
        self.assertIn("data-echelle-masquee", html)

    def test_nom_score_et_classe_dans_chaque_hexagone(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3})
        noms = ["Prairie Référence Incomplète", "Verger Zone Critique", "Lisière du Bois Test",
                "Verger des Essais", "Champ d'Essai Ancien", "Friche du Banc d'Essai"]
        coords = [(37.0, 9.75), (36.78, 10.18), (36.82, 10.22), (36.80, 10.20), (36.50, 10.70), (36.55, 10.80)]
        zones = [zone_complete(nom, latitude=lat, longitude=lon) for nom, (lat, lon) in zip(noms, coords)]
        evaluer_zone(zones[3])                        # une seule zone évaluée
        _, svg, donnees = _page_plan()
        largeur, hauteur = map(int, re.search(r'viewBox="0 0 (\d+) (\d+)"', svg).groups())
        for zone in zones:
            d = donnees[zone.pk]
            groupe = re.search(rf'data-zone="{zone.pk}".*?</g>\s*</g>', svg, re.S).group(0)
            import html as html_module
            lignes = [html_module.unescape(t) for t in re.findall(r"<tspan[^>]*>([^<]*)</tspan>", groupe)]
            self.assertEqual(" ".join(lignes), zone.nomZone)          # nom complet, coupé en lignes
            self.assertTrue(1 <= len(lignes) <= MAX_LIGNES_NOM)
            classe = re.search(r'<g class="env-eval-classe".*?<text[^>]*>([^<]*)</text>', groupe, re.S).group(1)
            if zone is zones[3]:
                self.assertIn(f'>{d["svg"]["score"]}</text>', groupe)
                self.assertEqual(classe, "Très favorable")
            else:
                self.assertNotIn("env-eval-score", groupe)
                self.assertEqual(classe, "Non évaluée")
            # Hexagone et étiquette de classe dans le cadre du plan.
            cx, cy = float(d["svg"]["cx"]), float(d["svg"]["cy"])
            self.assertTrue(RAYON_FORME <= cx <= largeur - RAYON_FORME)
            self.assertTrue(RAYON_FORME <= cy and float(d["svg"]["classe_y"]) + float(d["svg"]["classe_h"]) <= hauteur)

    def test_legende_filtres_et_back_office(self):
        zone_complete("Alpha", latitude=36.8, longitude=10.2)
        html, _, _ = _page_plan()
        legende = re.search(r"data-legende-plan>(.*?)</ul>", html, re.S).group(1)
        filtres = re.findall(r'aria-pressed="true" data-filtre-classe="([a-z-]+)"', legende)
        self.assertEqual(filtres, ["tres-favorable", "favorable", "moyenne", "peu-favorable",
                                   "insuffisante", "non-evaluee"])
        self.assertIn("env-pastille-partielle", legende)
        self.assertIn("env-pastille-reelle", legende)
        html_bo, svg_bo, _ = _page_plan(client_admin(), "environnement_bo:evaluation")
        self.assertIn("data-indicateurs-plan", html_bo)
        self.assertIn("data-legende-plan", html_bo)
        self.assertIn('class="env-eval-forme"', svg_bo)

    def test_script_clavier_infobulle_filtres_sans_injection(self):
        from django.contrib.staticfiles import finders
        js = open(finders.find("js/environnement/evaluation.js"), encoding="utf-8").read()
        for attendu in ("ArrowRight", "ArrowLeft", "Escape", "data-filtre-classe", "aria-pressed",
                        "data-selectionner-zone", "data-infobulle-plan", "is-estompe",
                        "Surface déclarée", "Complétude", "Non évaluée"):
            self.assertIn(attendu, js)
        for interdit in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(interdit, js)
        css = open(finders.find("css/environnement.css"), encoding="utf-8").read()
        self.assertIn("prefers-reduced-motion", css)


class CadragePlanTest(SimpleTestCase):

    def zone(self, pk, lat, lon):
        return SimpleNamespace(pk=pk, latitude=lat, longitude=lon)

    def test_hauteur_adaptee_et_proportions_conservees(self):
        c = cadrage_plan([self.zone(1, 36.0, 10.0), self.zone(2, 36.0, 11.0), self.zone(3, 36.1, 10.5)])
        self.assertTrue(HAUTEUR_MIN_PLAN <= c["hauteur"] < HAUTEUR_PLAN)
        p = c["positions"]
        echelle_x = (p[2][0] - p[1][0]) / math.cos(math.radians(36.1 / 3 + 72 / 3))
        echelle_y = (p[1][1] - p[3][1]) / 0.1
        self.assertAlmostEqual(echelle_x, echelle_y, delta=echelle_x * 0.02)
        self.assertEqual(p[1][1], p[2][1])
        for x, y in p.values():
            self.assertTrue(0 <= x <= LARGEUR_PLAN and 0 <= y <= c["hauteur"])

    def test_point_unique_centre_sans_echelle(self):
        c = cadrage_plan([self.zone(1, 36.0, 10.0)])
        self.assertIsNone(c["km_par_unite"])
        self.assertEqual(c["positions"][1], (LARGEUR_PLAN / 2, c["hauteur"] / 2))
        self.assertFalse(echelle_plan(c, 0)["affichee"])

    def test_zone_sans_coordonnees_ignoree(self):
        c = cadrage_plan([self.zone(1, None, 10.0), self.zone(2, 36.0, 10.0)])
        self.assertEqual(set(c["positions"]), {2})


class EcartementFormesTest(SimpleTestCase):

    def verifier(self, resultat, largeur, hauteur):
        for a, b in combinations(resultat.values(), 2):
            self.assertGreaterEqual(math.dist(a, b), 2 * RAYON_FORME)
        for x, y in resultat.values():
            self.assertTrue(RAYON_FORME <= x <= largeur - RAYON_FORME)
            self.assertTrue(RAYON_FORME <= y <= hauteur - RAYON_FORME)

    def test_zones_confondues_separees_et_deterministes(self):
        pts = [{"id": i, "x": 360, "y": 200} for i in range(5)]
        resultat = ecarter_formes(pts, 720, 400)
        self.verifier(resultat, 720, 400)
        self.assertEqual(resultat, ecarter_formes(list(reversed(pts)), 720, 400))

    def test_coin_encombre(self):
        pts = [{"id": i, "x": 20, "y": 20 + i} for i in range(4)]
        self.verifier(ecarter_formes(pts, 720, 300), 720, 300)

    def test_zones_eloignees_inchangees(self):
        pts = [{"id": 1, "x": 100, "y": 100}, {"id": 2, "x": 400, "y": 250}]
        self.assertEqual(ecarter_formes(pts, 720, 400), {1: (100, 100), 2: (400, 250)})


class EchellePlanTest(SimpleTestCase):

    def cadrage(self, km_par_unite=0.5, etendue_lat=1.0):
        return {"km_par_unite": km_par_unite, "etendue_lat": etendue_lat, "positions": {}, "hauteur": 400}

    def test_longueur_coherente_avec_la_projection(self):
        e = echelle_plan(self.cadrage(0.5), 0)
        self.assertTrue(e["affichee"])
        self.assertAlmostEqual(float(e["longueur"]) * 0.5, e["km"], delta=0.05)
        self.assertEqual(e["libelle"], "50 km")
        self.assertEqual(echelle_plan(self.cadrage(0.004), 0)["libelle"], "0,5 km")

    def test_masquee_si_hexagones_trop_ecartes(self):
        self.assertTrue(echelle_plan(self.cadrage(), TOLERANCE_ECHELLE)["affichee"])
        e = echelle_plan(self.cadrage(), TOLERANCE_ECHELLE + 0.1)
        self.assertFalse(e["affichee"])
        self.assertIn("écartés", e["motif"])

    def test_masquee_si_etendue_trop_grande(self):
        e = echelle_plan(self.cadrage(etendue_lat=6.0), 0)
        self.assertFalse(e["affichee"])
        self.assertIn("latitude", e["motif"])


# ---------------------------------------------------------------------------
# 11. Front-office : section « Méthode de calcul » retirée de l'affichage
# ---------------------------------------------------------------------------

class MethodeMasqueeFrontOfficeTest(TestCase):

    MARQUEURS = ("Méthode de calcul", 'id="titre-methode"', "data-parametres-provisoires",
                 "Paramètres provisoires, à valider", "ERA5-Land en priorité",
                 "moyenne pondérée des critères disponibles", "Une donnée manquante n'est jamais comptée")

    def setUp(self):
        self.zone = zone_complete("Verger Méthode", latitude=36.8, longitude=10.2)

    def test_section_absente_du_front_office(self):
        html = Client().get(reverse("environnement:evaluation")).content.decode()
        for marqueur in self.MARQUEURS:
            self.assertNotIn(marqueur, html)
        # Le reste de la page est conservé.
        for conserve in ("data-indicateurs-plan", "data-plan-zones", "data-fiche-zone",
                         "data-legende-plan", 'id="titre-classement"', 'id="env-points-plan"'):
            self.assertIn(conserve, html)
        # Aucun commentaire de gabarit affiché en clair.
        for fuite in ("{#", "#}", "{%", "masquer_methode"):
            self.assertNotIn(fuite, html)
        # Aucun panneau vide laissé à la place de la section.
        self.assertNotRegex(html, r'<section class="panel"[^>]*>\s*</section>')

    def test_back_office_inchange(self):
        html = client_admin().get(reverse("environnement_bo:evaluation")).content.decode()
        for marqueur in ("Méthode de calcul", "data-parametres-provisoires", "ERA5-Land en priorité"):
            self.assertIn(marqueur, html)

    def test_calcul_et_ponderations_inchanges(self):
        self.assertEqual(POIDS_EXPERTS, {"floraison": 25, "vegetation": 25, "surface": 20,
                                         "vol": 15, "extremes": 10, "risque": 5})
        r = client_admin().post(reverse("environnement_bo:evaluation_recalculer"), follow=True)
        self.assertContains(r, "1 nouvelle(s) évaluation(s)")
        evaluation = EvaluationZone.objects.get(zone=self.zone)
        from .ia.service_evaluation import entrees_zone
        attendu = evaluer(entrees_zone(self.zone, climat_service.references_actives())[0])
        self.assertEqual(evaluation.score, attendu.score)
        self.assertEqual(evaluation.classe, attendu.classe)
        html = Client().get(reverse("environnement:evaluation")).content.decode()
        self.assertIn(f"{evaluation.score:.1f}".replace(".", ","), html)
        self.assertNotIn("Méthode de calcul", html)


# ---------------------------------------------------------------------------
# 12. Phase A : résumé déterministe, filtres explicites, sections repliables
# ---------------------------------------------------------------------------

from .ia.resume_zone import resumer  # noqa: E402
from .ia.service_evaluation import presenter  # noqa: E402


class ResumeZoneTest(TestCase):
    """Le résumé est construit uniquement à partir du résultat enregistré."""

    def setUp(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3},
                     source=SourceClimat.ERA5_LAND)

    def resume(self, zone, a_jour=True):
        evaluation, _ = evaluer_zone(zone)
        e = presenter(evaluation)
        return e, resumer(e, a_jour)

    def test_zone_tres_favorable(self):
        e, r = self.resume(zone_complete("Bonne", latitude=36.80, longitude=10.20))
        self.assertIn(f"({e['score']:.1f}/100)".replace(".", ","), r["texte"])
        self.assertIn("potentiel apicole très élevé", r["texte"])
        self.assertTrue(set(r["points_forts"]) <= set(e["favorables"]))
        self.assertLessEqual(len(r["points_forts"]), 3)
        self.assertEqual(r["limites"], [])
        self.assertEqual(r["manques"], [])
        self.assertEqual(r["recommandations"], ["Zone à privilégier pour installer ou maintenir des ruches."])

    def test_zone_partielle_signale_les_manques(self):
        e, r = self.resume(zone_complete("Partielle", latitude=35.80, longitude=10.60))
        self.assertTrue(e["partielle"])
        self.assertIn(f"partielle ({e['completude']:.0f} % des critères)", r["texte"])
        self.assertEqual(r["manques"], e["manquants"])
        for libelle in e["manquants"]:
            self.assertIn(libelle.lower(), r["texte"])
        self.assertIn("Ajouter une référence climatique historique (au moins 10 ans) couvrant la zone.",
                      r["recommandations"])

    def test_risque_critique_plafond(self):
        e, r = self.resume(zone_complete("Critique", latitude=36.80, longitude=10.20,
                                         niveauRisque=NiveauRisque.CRITIQUE))
        self.assertTrue(e["plafond_critique"])
        self.assertIn("plafonne en effet son score à 39/100", r["texte"])
        self.assertIn(" malgré ", r["texte"])
        self.assertNotIn("grâce à", r["texte"])
        self.assertIn("Vérifier le risque environnemental critique avant toute installation de ruches.",
                      r["recommandations"])

    def test_donnees_insuffisantes(self):
        e, r = self.resume(creer_zone("Vide", surface=0.0, latitude=35.0, longitude=9.0))
        self.assertIsNone(e["score"])
        self.assertTrue(r["texte"].startswith("Les données disponibles ne suffisent pas pour noter cette zone"))
        self.assertNotIn("/100", r["texte"])

    def test_releve_ancien_et_calcul_perime(self):
        zone = zone_complete("Ancienne", latitude=36.80, longitude=10.20,
                             dateMesure=timezone.now() - timedelta(days=45))
        e, r = self.resume(zone, a_jour=False)
        self.assertEqual(e["coefficient_fraicheur"], 0.7)
        self.assertIn("le relevé de terrain date de plus de 30 jours", r["texte"])
        self.assertIn("Effectuer un nouveau relevé de terrain pour rétablir la fiabilité.", r["recommandations"])
        self.assertEqual(r["recommandations"][0],
                         "Les données de la zone ont changé depuis le calcul : relancer l'évaluation.")

    def test_deterministe_sans_reseau_et_sans_zone(self):
        zone = zone_complete("Stable", latitude=36.80, longitude=10.20)
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("réseau interdit")):
            premier = self.resume(zone)[1]
            self.assertEqual(premier, resumer(presenter(derniere_evaluation_test(zone))))
        self.assertIsNone(resumer(None))


def derniere_evaluation_test(zone):
    return EvaluationZone.objects.filter(zone=zone).order_by("-calculee_le", "-id").first()


class PlanPhaseATest(TestCase):

    def setUp(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3},
                     source=SourceClimat.ERA5_LAND)
        self.bonne = zone_complete("Bonne", latitude=36.80, longitude=10.20)
        self.voisine = zone_complete("Voisine", latitude=36.801, longitude=10.201)
        self.jamais = zone_complete("Jamais", latitude=36.2, longitude=10.6)
        evaluer_zone(self.bonne)
        evaluer_zone(self.voisine)

    def test_legende_avec_nombres_et_classes_vides_desactivees(self):
        html, _, _ = _page_plan()
        legende = re.search(r"data-legende-plan>(.*?)</ul>", html, re.S).group(1)
        boutons = dict(re.findall(
            r'data-filtre-classe="([a-z-]+)"[^>]*>.*?env-plan-filtre-nombre">(\d+)<', legende, re.S))
        self.assertEqual(boutons, {"tres-favorable": "2", "favorable": "0", "moyenne": "0",
                                   "peu-favorable": "0", "insuffisante": "0", "non-evaluee": "1"})
        self.assertRegex(legende, r'data-filtre-classe="favorable" disabled')
        self.assertNotRegex(legende, r'data-filtre-classe="tres-favorable" disabled')
        self.assertIn("data-etat-filtre", html)
        self.assertRegex(html, r"data-tout-afficher hidden>Tout afficher<")
        # La légende précède le plan pour que le filtre actif soit visible tout de suite.
        self.assertLess(html.index("data-legende-plan"), html.index("data-plan-zones"))

    def test_comprendre_la_carte_repliable(self):
        html, _, _ = _page_plan()
        self.assertIn("Carte indicative — positions géographiques relatives.", html)
        bloc = re.search(r"<details class=\"env-plan-comprendre\" data-comprendre-carte>(.*?)</details>",
                         html, re.S).group(1)
        self.assertIn("<summary>Comprendre la carte</summary>", bloc)
        for attendu in ("latitude et de la longitude", "ne représente ni le contour réel",
                        "légèrement écarté(s)", "position réelle", "data-echelle-masquee"):
            self.assertIn(attendu, bloc)

    def test_toutes_les_zones_et_resume_dans_les_donnees(self):
        html, _, donnees = _page_plan()
        liste = re.search(r"data-toutes-zones>(.*?)</details>", html, re.S).group(1)
        self.assertEqual({int(i) for i in re.findall(r'data-ouvrir-zone="(\d+)"', liste)},
                         {self.bonne.pk, self.voisine.pk, self.jamais.pk})
        self.assertIn("non évaluée", liste)
        self.assertIn("Voir le classement complet dans le tableau", html)
        r = donnees[self.bonne.pk]["evaluation"]["resume"]
        self.assertEqual(r, resumer(presenter(derniere_evaluation_test(self.bonne)), True))
        criteres = donnees[self.bonne.pk]["evaluation"]["criteres"]
        self.assertEqual(len(criteres), 6)
        self.assertTrue(all(c["detail"] for c in criteres if c["note"] is not None))
        self.assertIsNone(donnees[self.jamais.pk]["evaluation"])

    def test_script_phase_a(self):
        from django.contrib.staticfiles import finders
        js = open(finders.find("js/environnement/evaluation.js"), encoding="utf-8").read()
        for attendu in ("Voir le détail de l'analyse", "Recommandations", "data-tout-afficher",
                        "data-ouvrir-zone", "Filtre actif", "is-estompe", "scrollIntoView",
                        "Critères et pondérations", "Limites de l'évaluation"):
            self.assertIn(attendu, js)
        self.assertNotIn("innerHTML", js)


class AnimationNeMasquePasLesFiltresTest(SimpleTestCase):
    """Régression : une animation « both » imposait opacity: 1 après l'apparition,
    rendant l'estompage des filtres invisible (« rien ne change » au clic)."""

    def test_apparition_sans_etat_final_persistant(self):
        from django.contrib.staticfiles import finders
        css = open(finders.find("css/environnement.css"), encoding="utf-8").read()
        regle = re.search(r"\.env-eval-point \{[^}]*animation: env-apparition[^;]*;", css).group(0)
        self.assertIn("backwards", regle)
        self.assertNotRegex(regle, r"\b(both|forwards)\b")
        self.assertRegex(css, r"\.env-eval-point\.is-estompe \{ opacity: \.12; pointer-events: none; \}")


# ---------------------------------------------------------------------------
# 13. Phase B : back-office allégé, lecture de chaque critère
# ---------------------------------------------------------------------------

from .ia.resume_zone import lire_criteres  # noqa: E402


def _bloc(html, debut, fin="</details>"):
    """Texte compris entre `debut` et la première balise `fin` qui suit."""
    i = html.index(debut)
    return html[i:html.index(fin, i)]


class LectureCriteresTest(TestCase):
    """Une phrase par critère, issue des valeurs ENREGISTRÉES (aucun recalcul)."""

    def setUp(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3},
                     source=SourceClimat.ERA5_LAND)

    def lectures(self, zone):
        evaluation, _ = evaluer_zone(zone)
        e = presenter(evaluation)
        return evaluation, e, {l["nom"]: l for l in resumer(e)["criteres"]}

    def test_zone_complete_six_phrases(self):
        evaluation, e, l = self.lectures(zone_complete("Complète", latitude=36.80, longitude=10.20))
        self.assertEqual(list(l), ["floraison", "vegetation", "surface", "vol", "extremes", "risque"])
        self.assertEqual(l["floraison"]["phrase"],
                         "Floraison abondante : un bon potentiel de ressources florales pour les abeilles.")
        self.assertEqual(l["vegetation"]["phrase"],
                         "Végétation de type « Prairie » : un milieu favorable aux abeilles.")
        self.assertEqual(l["surface"]["phrase"],
                         "Surface de 10 ha : suffisante pour obtenir la note maximale (à partir de 10 ha).")
        self.assertEqual(l["vol"]["phrase"],
                         "Conditions de vol favorables : 58 % des heures de jour permettent le vol des abeilles.")
        self.assertEqual(l["extremes"]["phrase"],
                         "Peu d'événements climatiques extrêmes : 5 jour(s) de gel ou de forte chaleur par an.")
        self.assertTrue(l["risque"]["phrase"].startswith("Risque environnemental faible"))
        self.assertTrue(all(x["etat"] == "favorable" for x in l.values()))
        self.assertTrue(all(x["prudence"] is None for x in l.values()))

    def test_etats_intermediaires_et_defavorables(self):
        _, _, l = self.lectures(zone_complete(
            "Moyenne", latitude=36.80, longitude=10.20, niveauFloraison=NiveauFloraison.FAIBLE,
            typeVegetation=TypeVegetation.FORET, surface=5.0, niveauRisque=NiveauRisque.ELEVE))
        self.assertEqual(l["floraison"]["etat"], "defavorable")
        self.assertTrue(l["floraison"]["phrase"].startswith("Floraison faible"))
        self.assertEqual(l["vegetation"]["etat"], "intermediaire")
        self.assertIn("moyennement favorable", l["vegetation"]["phrase"])
        self.assertEqual(l["surface"]["etat"], "intermediaire")
        self.assertEqual(l["surface"]["phrase"],
                         "Surface de 5 ha : une surface moyenne au regard de la référence de 10 ha.")
        self.assertEqual(l["risque"]["etat"], "defavorable")
        self.assertTrue(l["risque"]["phrase"].startswith("Risque environnemental élevé"))
        _, _, l = self.lectures(zone_complete("Petite", latitude=36.80, longitude=10.20, surface=2.5))
        self.assertEqual(l["surface"]["phrase"],
                         "Surface de 2,5 ha : une surface réduite au regard de la référence de 10 ha.")

    def test_zone_partielle_criteres_absents_avec_motif(self):
        evaluation, e, l = self.lectures(zone_complete("Sans climat", latitude=35.0, longitude=9.0))
        self.assertTrue(e["partielle"])
        for nom in ("vol", "extremes"):
            self.assertEqual(l[nom]["etat"], "absent")
            self.assertIn("non pris en compte", l[nom]["phrase"])
            self.assertIn("Aucune référence climatique historique exploitable", l[nom]["phrase"])
        self.assertEqual(l["floraison"]["etat"], "favorable")

    def test_donnees_climatiques_anciennes_prudence(self):
        ClimatReference.objects.all().delete()
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3},
                     periode_debut=date(1981, 1, 1), periode_fin=date(1990, 12, 31))
        _, e, l = self.lectures(zone_complete("Ancienne", latitude=36.80, longitude=10.20))
        self.assertTrue(e["climat"]["ancienne"])
        # Même référence ancienne pour les deux critères climatiques : signalée une seule fois.
        self.assertEqual(l["vol"]["prudence"], "Données climatiques anciennes (1981–1990) : à interpréter avec prudence.")
        self.assertIsNone(l["extremes"]["prudence"])
        self.assertIsNone(l["floraison"]["prudence"])

    def test_risque_critique_plafonne_ou_deja_inferieur(self):
        _, e, l = self.lectures(zone_complete("Critique", latitude=36.80, longitude=10.20,
                                              niveauRisque=NiveauRisque.CRITIQUE))
        self.assertTrue(e["plafond_critique"])
        self.assertEqual(l["risque"]["phrase"],
                         "Risque critique : le score final est plafonné à 39/100 conformément à la règle métier.")
        _, e, l = self.lectures(creer_zone(
            "Critique basse", latitude=35.0, longitude=9.0, niveauFloraison=NiveauFloraison.ABSENTE,
            typeVegetation=TypeVegetation.AUTRE, surface=1.0, niveauRisque=NiveauRisque.CRITIQUE))
        self.assertFalse(e["plafond_critique"])
        self.assertLess(e["score"], 39)
        self.assertIn("le score était déjà inférieur à ce plafond", l["risque"]["phrase"])

    def test_zone_sans_score(self):
        _, e, l = self.lectures(creer_zone("Vide", surface=0.0, latitude=35.0, longitude=9.0))
        self.assertIsNone(e["score"])
        self.assertEqual(len(l), 6)
        self.assertEqual(l["surface"]["etat"], "absent")
        self.assertIn("Surface non renseignée ou invalide.", l["surface"]["phrase"])

    def test_aucun_recalcul_ni_modification(self):
        zone = zone_complete("Stable", latitude=36.80, longitude=10.20, niveauRisque=NiveauRisque.CRITIQUE)
        evaluation, e, _ = self.lectures(zone)
        avant = (evaluation.score, evaluation.classe, evaluation.fiabilite, evaluation.completude)
        nb = EvaluationZone.objects.count()
        client = client_admin("admin_lecture")
        for _ in range(2):
            lire_criteres(e)
            resumer(e)
            tableau_evaluations()
            client.get(reverse("environnement_bo:evaluation"))
        evaluation.refresh_from_db()
        self.assertEqual((evaluation.score, evaluation.classe, evaluation.fiabilite, evaluation.completude), avant)
        self.assertEqual(EvaluationZone.objects.count(), nb)
        self.assertEqual(e["score"], avant[0])


class BackOfficeAllegeTest(TestCase):

    def setUp(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3},
                     source=SourceClimat.ERA5_LAND)
        self.zone = zone_complete("Verger BO", latitude=36.80, longitude=10.20)
        self.partielle = zone_complete("Partielle BO", latitude=35.0, longitude=9.0)
        evaluer_zone(self.zone)
        evaluer_zone(self.partielle)
        self.admin = client_admin("admin_bo_allege")
        self.html = self.admin.get(reverse("environnement_bo:evaluation")).content.decode()

    def test_methode_repliee_par_defaut(self):
        self.assertRegex(self.html, r'<details class="env-methode" data-methode-evaluation>\s*'
                                    r"<summary>Comprendre la méthode d'évaluation</summary>")
        bloc = _bloc(self.html, "data-methode-evaluation", "</details>")
        for regle in ("Méthode de calcul", "data-parametres-provisoires", "ERA5-Land en priorité",
                      "plafonne le score à 39", "Paramètres provisoires, à valider"):
            self.assertIn(regle, bloc)

    def test_details_calcul_replies_et_complets(self):
        self.assertRegex(self.html, r'<details class="env-calcul-details" data-details-calcul>\s*'
                                    r"<summary>Détails du calcul et de l'apprentissage</summary>")
        bloc = _bloc(self.html, "data-details-calcul", "</details>")
        for attendu in ("zone(s) évaluée(s) sur 2", "à calculer ou à recalculer",
                        "Chaque calcul ajoute une ligne à l'historique", "Méthode active : pondération experte.",
                        "Données insuffisantes pour entraîner un modèle", "Cohérence des juges"):
            self.assertIn(attendu, bloc)
        conditions = re.findall(r'data-condition="([a-z]+)"', bloc)
        self.assertEqual(conditions, ["jugements", "zones", "juges", "controles", "accord"])
        for libelle in ("Jugements utilisables", "Zones distinctes", "Juges distincts",
                        "Contrôles de cohérence", "Accord aux contrôles", "non mesurable"):
            self.assertIn(libelle, bloc)

    def test_actions_principales_visibles(self):
        actions = _bloc(self.html, 'class="panel env-eval-actions"', "data-details-calcul")
        for attendu in ("Calculer les évaluations", "Comparer des zones", 'name="forcer"',
                        "Recalculer aussi les zones déjà à jour", "csrfmiddlewaretoken"):
            self.assertIn(attendu, actions)

    def test_aucune_info_repetee_hors_details(self):
        self.assertEqual(self.html.count("Méthode active : pondération experte"), 1)
        self.assertEqual(self.html.count("Chaque calcul ajoute une ligne à l'historique"), 1)

    def test_tableau_resume_puis_detail_replie(self):
        self.assertIn("data-lectures-criteres", self.html)
        self.assertIn("Floraison abondante : un bon potentiel de ressources florales", self.html)
        self.assertIn('<details class="env-fiche-detail" data-detail-analyse>', self.html)
        self.assertNotRegex(self.html, r"<details[^>]*\bopen\b")
        # Facteurs, pondérations et explication restent accessibles dans le détail.
        detail = _bloc(self.html, "data-detail-analyse", "</details>")
        for attendu in ("Poids", "Facteurs favorables", "env-eval-explication"):
            self.assertIn(attendu, detail)

    def test_recalcul_force_inchange(self):
        avant = EvaluationZone.objects.count()
        r = self.admin.post(reverse("environnement_bo:evaluation_recalculer"), {"forcer": "1"}, follow=True)
        self.assertContains(r, "2 nouvelle(s) évaluation(s)")
        self.assertEqual(EvaluationZone.objects.count(), avant + 2)

    def test_non_admin_consulte_sans_formulaire(self):
        html = client_connecte().get(reverse("environnement_bo:evaluation")).content.decode()
        self.assertNotIn("Calculer les évaluations</button>", html)
        self.assertIn("Comparer des zones", html)
        self.assertIn("data-details-calcul", html)

    def test_front_office_sans_sections_back_office(self):
        html = Client().get(reverse("environnement:evaluation")).content.decode()
        for absent in ("data-methode-evaluation", "data-details-calcul", "Comprendre la méthode d'évaluation"):
            self.assertNotIn(absent, html)
        self.assertIn("data-lectures-criteres", html)

    def test_script_lectures_sans_injection(self):
        from django.contrib.staticfiles import finders
        js = open(finders.find("js/environnement/evaluation.js"), encoding="utf-8").read()
        for attendu in ("Critères en bref", "data-lectures-criteres", "e.resume.criteres", "prudence"):
            self.assertIn(attendu, js)
        for interdit in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(interdit, js)


# ---------------------------------------------------------------------------
# 14. Phase B (compléments) : confirmation du recalcul forcé, copyright
# ---------------------------------------------------------------------------

class ConfirmationRecalculTest(TestCase):

    def setUp(self):
        self.zone = zone_complete("Zone confirmation", latitude=36.8, longitude=10.2)
        self.admin = client_admin("admin_confirmation")

    def test_dialogue_present_pour_administrateur(self):
        html = self.admin.get(reverse("environnement_bo:evaluation")).content.decode()
        self.assertIn("data-formulaire-recalcul", html)
        debut = html.index('<dialog class="env-confirmation"')
        dialogue = html[debut:html.index("</dialog>", debut)]
        for attendu in ("data-confirmation-recalcul", "Les zones déjà à jour seront recalculées",
                        "Chaque nouveau calcul ajoutera une ligne à l'historique",
                        "Les anciennes évaluations seront conservées",
                        "data-annuler-recalcul", "data-confirmer-recalcul",
                        'aria-labelledby="titre-confirmation-recalcul"'):
            self.assertIn(attendu, dialogue)
        self.assertNotRegex(dialogue, r"<dialog[^>]*\bopen\b")
        self.assertIn("js/environnement/confirmation_recalcul.js", html)

    def test_pas_de_dialogue_sans_droit_de_calcul(self):
        html = client_connecte("lecteur_confirmation").get(reverse("environnement_bo:evaluation")).content.decode()
        self.assertNotIn("data-confirmation-recalcul", html)
        self.assertNotIn("data-formulaire-recalcul", html)

    def test_script_ne_suspend_que_le_recalcul_force(self):
        from django.contrib.staticfiles import finders
        js = open(finders.find("js/environnement/confirmation_recalcul.js"), encoding="utf-8").read()
        for attendu in ('input[name="forcer"]', "forcer.checked", "preventDefault", "showModal",
                        "window.confirm", "formulaire.submit()", "bouton.disabled = true"):
            self.assertIn(attendu, js)
        for interdit in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "fetch(", "XMLHttpRequest"):
            self.assertNotIn(interdit, js)

    def test_calcul_et_historique_inchanges(self):
        self.admin.post(reverse("environnement_bo:evaluation_recalculer"))
        self.assertEqual(EvaluationZone.objects.filter(zone=self.zone).count(), 1)
        premiere = EvaluationZone.objects.get(zone=self.zone)
        # Sans « forcer », une zone à jour n'est pas recalculée.
        r = self.admin.post(reverse("environnement_bo:evaluation_recalculer"), follow=True)
        self.assertEqual(EvaluationZone.objects.filter(zone=self.zone).count(), 1)
        # Avec « forcer » (après confirmation côté navigateur) : nouvelle ligne, l'ancienne est conservée.
        r = self.admin.post(reverse("environnement_bo:evaluation_recalculer"), {"forcer": "1"}, follow=True)
        self.assertContains(r, "1 nouvelle(s) évaluation(s)")
        lignes = EvaluationZone.objects.filter(zone=self.zone)
        self.assertEqual(lignes.count(), 2)
        self.assertTrue(lignes.filter(pk=premiere.pk).exists())
        self.assertEqual({e.score for e in lignes}, {premiere.score})


class CopyrightEvaluationBackOfficeTest(TestCase):

    def test_masquage_local_a_la_page_evaluation(self):
        from django.contrib.staticfiles import finders
        css = open(finders.find("css/environnement.css"), encoding="utf-8").read()
        self.assertIn("body.backoffice:has([data-page-evaluation-bo]) .back-footer > span:first-child { display: none; }", css)
        admin = client_admin("admin_copyright")
        html = admin.get(reverse("environnement_bo:evaluation")).content.decode()
        self.assertIn("data-page-evaluation-bo", html)
        # Le pied de page global est toujours rendu tel quel (seul le CSS de la page le masque).
        self.assertIn("BeeFlow, administration", html)
        self.assertIn("Version 2.0", html)
        for autre in ("environnement_bo:statistiques", "environnement_bo:liste", "environnement_bo:comparer"):
            self.assertNotIn("data-page-evaluation-bo", admin.get(reverse(autre)).content.decode())

    def test_pied_de_page_global_inchange(self):
        # Le pied de page global reste celui du projet : le module ne le
        # remplace pas. Ses libellés peuvent être traduits par le projet
        # ({% translate %}), d'où les deux formes acceptées.
        from django.template.loader import get_template
        source = open(get_template("includes/backoffice_footer.html").origin.name, encoding="utf-8").read()
        self.assertIn('<footer class="back-footer">', source)
        self.assertRegex(
            source,
            r'<span>© \{% now "Y" %\} BeeFlow, (administration|\{% translate "administration" %\})</span>',
        )
        self.assertRegex(source, r'<span>(Version 2\.0|\{% translate "Version 2\.0" %\})</span>')
        # Aucun élément propre au module Environnement dans le gabarit global.
        for propre_au_module in ("data-env", "environnement", "env-racine"):
            self.assertNotIn(propre_au_module, source)
        # Rendu en français : le texte attendu reste affiché.
        html = client_admin("admin_pied_global").get(reverse("environnement_bo:liste")).content.decode()
        self.assertEqual(html.count('class="back-footer"'), 1)
        self.assertIn("BeeFlow, administration", html)
        self.assertIn("Version 2.0", html)


class LecturesFrontOfficeTest(TestCase):

    def test_phrases_visibles_sans_informations_techniques(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3})
        evaluer_zone(zone_complete("Zone FO", latitude=36.80, longitude=10.20))
        html = Client().get(reverse("environnement:evaluation")).content.decode()
        self.assertIn("data-lectures-criteres", html)
        self.assertIn("Floraison abondante : un bon potentiel de ressources florales", html)
        for reserve in ("data-methode-evaluation", "data-details-calcul", "Méthode de calcul",
                        "Apprentissage des préférences", "Jugements utilisables", "data-confirmation-recalcul",
                        "data-page-evaluation-bo"):
            self.assertNotIn(reserve, html)


# ---------------------------------------------------------------------------
# 15. Phase C1 : carte dynamique (fiche rapide, recherche, filtres combinés)
# ---------------------------------------------------------------------------

class CarteDynamiqueTest(TestCase):

    def setUp(self):
        creer_climat(lat=36.80, lon=10.20, vol=vol_complet(),
                     extremes={"jours_gel_par_an": 2, "jours_chaleur_par_an": 3})
        self.complete = zone_complete("Verger Complet", latitude=36.80, longitude=10.20,
                                      typeVegetation=TypeVegetation.VERGER, surface=12.5)
        self.partielle = zone_complete("Maquis Partiel", latitude=35.80, longitude=10.60,
                                       typeVegetation=TypeVegetation.MAQUIS, niveauRisque=NiveauRisque.ELEVE)
        self.jamais = creer_zone("Parcelle Jamais", latitude=36.2, longitude=10.4,
                                 typeVegetation="", niveauRisque="")
        evaluer_zone(self.complete)
        evaluer_zone(self.partielle)
        self.html, self.svg, self.donnees = _page_plan()

    def test_donnees_de_la_fiche_rapide_reelles(self):
        d = self.donnees[self.complete.pk]
        self.assertEqual((d["vegetation"], d["vegetation_code"]), ("Verger", "Verger"))
        self.assertEqual(d["surface"], 12.5)
        self.assertEqual((d["risque"], d["risque_code"]), ("Faible", "Faible"))
        self.assertEqual(d["etat"], "complete")
        self.assertEqual(self.donnees[self.partielle.pk]["etat"], "partielle")
        j = self.donnees[self.jamais.pk]
        self.assertEqual((j["etat"], j["vegetation"], j["risque"], j["evaluation"]), ("non-evaluee", None, None, None))

    def test_options_de_filtres_issues_des_zones(self):
        plan = composer_plan(tableau_evaluations(), "environnement:detail")
        f = plan["filtres"]
        self.assertEqual([(o["valeur"], o["nombre"]) for o in f["vegetation"]],
                         [("Verger", 1), ("Maquis", 1), ("-", 1)])
        self.assertEqual([(o["valeur"], o["nombre"]) for o in f["risque"]],
                         [("Faible", 1), ("Eleve", 1), ("-", 1)])
        self.assertEqual([(o["valeur"], o["nombre"]) for o in f["etat"]],
                         [("complete", 1), ("partielle", 1), ("non-evaluee", 1)])
        for critere in ("vegetation", "risque", "etat"):
            self.assertIn(f'data-filtre-critere="{critere}"', self.html)
        self.assertIn('<option value="Verger">Verger (1)</option>', self.html)
        self.assertNotIn('value="Foret"', self.html)            # aucune option fictive

    def test_recherche_et_synthese_presentes(self):
        for attendu in ("data-recherche-zone", "data-resultats-recherche", "data-etat-recherche",
                        "data-effacer-recherche", 'role="search"', "data-synthese-filtres",
                        'data-compte="affichees">3<', 'data-compte="evaluees">2<', 'data-compte="non-evaluees">1<'):
            self.assertIn(attendu, self.html)
        # La recherche et les filtres sont avant le plan.
        self.assertLess(self.html.index("data-recherche-zone"), self.html.index("data-plan-zones"))

    def test_scores_inchanges_et_jamais_inventes(self):
        e = EvaluationZone.objects.get(zone=self.complete)
        self.assertEqual(self.donnees[self.complete.pk]["svg"]["score"], f"{e.score:.1f}".replace(".", ","))
        self.assertIsNone(self.donnees[self.jamais.pk]["svg"]["score"])
        groupe = re.search(rf'data-zone="{self.jamais.pk}".*?</g>\s*</g>', self.svg, re.S).group(0)
        self.assertNotIn("env-eval-score", groupe)
        self.assertNotIn(">0<", groupe)
        self.assertEqual(EvaluationZone.objects.count(), 2)

    def test_echelle_dans_une_bande_sans_hexagone(self):
        ClimatReference.objects.all().delete()
        Environnement.objects.all().delete()
        creer_zone("Ouest", latitude=36.8, longitude=10.0)
        creer_zone("Est", latitude=36.5, longitude=10.5)
        _, svg, donnees = _page_plan()
        hauteur = int(re.search(r'viewBox="0 0 \d+ (\d+)"', svg).group(1))
        self.assertIn("data-echelle-plan", svg)
        bas = max(float(d["svg"]["classe_y"]) + float(d["svg"]["classe_h"]) for d in donnees.values())
        self.assertLessEqual(bas, hauteur - 34)

    def test_script_interactions_c1(self):
        from django.contrib.staticfiles import finders
        js = open(finders.find("js/environnement/evaluation.js"), encoding="utf-8").read()
        for attendu in ("pointerType", "is-apercu", "Touchez à nouveau", "is-trouvee", "is-correspond",
                        "normaliser", "Aucune zone ne correspond", "data-filtre-critere", "correspondCriteres",
                        "Filtre actif", "data-compte", "scrollTo", "is-visible", "window.innerWidth"):
            self.assertIn(attendu, js)
        for interdit in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "fetch("):
            self.assertNotIn(interdit, js)

    def test_styles_sans_retour_du_bug_d_opacite(self):
        from django.contrib.staticfiles import finders
        css = open(finders.find("css/environnement.css"), encoding="utf-8").read()
        regle = re.search(r"\.env-eval-point \{[^}]*\}", css).group(0)
        self.assertIn("backwards", regle)
        self.assertIn("transition: opacity", regle)
        self.assertNotRegex(regle, r"\b(both|forwards)\b")
        # Les nouvelles animations portent sur le halo, jamais sur l'opacité du groupe filtré.
        self.assertRegex(css, r"\.env-eval-point\.is-trouvee \.env-eval-halo \{[^}]*animation: env-trouvee")
        mouvement = re.search(r"@media \(prefers-reduced-motion: reduce\) \{(.*?)\n\}", css, re.S).group(1)
        self.assertIn(".env-eval-point.is-trouvee .env-eval-halo", mouvement)
        self.assertIn("transition: none", mouvement)
        self.assertNotRegex(css, r"\.env-eval-(score|nom) \{[^}]*font-size")   # tailles via attributs SVG
