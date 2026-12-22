import hashlib
import json
import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


# Bornes de plausibilité d'une température saisie (détection d'erreur de
# saisie, pas un seuil biologique).
TEMPERATURE_MIN = -30
TEMPERATURE_MAX = 60

# Ancienneté (en jours) au-delà de laquelle le dernier relevé d'une zone est
# signalé comme ancien. Seuil indicatif choisi pour le projet.
RELEVE_ANCIEN_JOURS = 30
RELEVE_RECENT_JOURS = 7


def normaliser_nom_zone(nom):
    """Clé de comparaison d'un nom de zone : espaces superflus retirés, casse ignorée.

    `casefold()` en Python (et non `__iexact`) car, sous SQLite, `iexact`
    n'ignore la casse que pour les lettres sans accent (« Étang » / « étang »).
    """
    return " ".join((nom or "").split()).casefold()


class TypeVegetation(models.TextChoices):
    """<<enumeration>> TypeVegetation"""
    FORET = "Foret", "Forêt"
    PRAIRIE = "Prairie", "Prairie"
    CULTURE = "Culture", "Culture"
    VERGER = "Verger", "Verger"
    MAQUIS = "Maquis", "Maquis"
    AUTRE = "Autre", "Autre"


class NiveauFloraison(models.TextChoices):
    """<<enumeration>> niveauFloraison"""
    ABSENTE = "Absente", "Absente"
    FAIBLE = "Faible", "Faible"
    MOYENNE = "Moyenne", "Moyenne"
    ABONDANTE = "Abondante", "Abondante"


class NiveauRisque(models.TextChoices):
    """<<enumeration>> niveauRisque"""
    FAIBLE = "Faible", "Faible"
    MOYEN = "Moyen", "Moyen"
    ELEVE = "Eleve", "Élevé"
    CRITIQUE = "Critique", "Critique"


class Environnement(models.Model):
    """
    Classe principale représentant une zone géographique où sont installées les ruches.
    Conforme au diagramme de classes UML.
    """
    # - idZone : int
    idZone = models.AutoField(primary_key=True, verbose_name="Identifiant de la zone")

    # Identifiant permanent de la zone (US 5.10 / 5.11). idZone reste la clé
    # primaire, mais un numéro AUTOINCREMENT n'est pas stable d'une base à
    # l'autre (base reconstruite, autre poste) : les données IA (comparaisons,
    # snapshots d'entraînement) désignent donc les zones par cet UUID.
    # Non modifiable : absent des formulaires (editable=False).
    uuidZone = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
        verbose_name="Identifiant permanent (UUID)",
    )

    # - nomZone : String
    nomZone = models.CharField(max_length=150, verbose_name="Nom de la zone")

    # - latitude : double
    latitude = models.FloatField(verbose_name="Latitude (°)")

    # - longitude : double
    longitude = models.FloatField(verbose_name="Longitude (°)")

    # - typeVegetation : String (<<enumeration>> TypeVegetation)
    typeVegetation = models.CharField(
        max_length=20,
        choices=TypeVegetation.choices,
        default=TypeVegetation.PRAIRIE,
        verbose_name="Type de végétation",
    )

    # - surface : double (en hectares)
    surface = models.FloatField(verbose_name="Surface (ha)")

    # - temperature : double (en °C)
    temperature = models.FloatField(verbose_name="Température (°C)")

    # - humidite : double (en %)
    humidite = models.FloatField(verbose_name="Humidité (%)")

    # - precipitation : double (en mm)
    precipitation = models.FloatField(default=0.0, verbose_name="Précipitations (mm)")

    # - vitesseVent : double (en km/h)
    vitesseVent = models.FloatField(default=0.0, verbose_name="Vitesse du vent (km/h)")

    # - niveauFloraison : String (<<enumeration>> niveauFloraison)
    niveauFloraison = models.CharField(
        max_length=20,
        choices=NiveauFloraison.choices,
        default=NiveauFloraison.MOYENNE,
        verbose_name="Niveau de floraison",
    )

    # - dateMesure : DateTime
    dateMesure = models.DateTimeField(
        default=timezone.now,
        verbose_name="Date et heure de mesure",
    )

    # - niveauRisque : String (<<enumeration>> niveauRisque)
    # Conservé conformément à l'UML, non calculé/modifié automatiquement à l'étape 1
    niveauRisque = models.CharField(
        max_length=20,
        choices=NiveauRisque.choices,
        default=NiveauRisque.FAIBLE,
        blank=True,
        verbose_name="Niveau de risque",
    )

    # - scoreQualite : double
    # Conservé conformément à l'UML, non calculé/modifié automatiquement à l'étape 1
    scoreQualite = models.FloatField(
        null=True,
        blank=True,
        verbose_name="Score de qualité",
    )

    class Meta:
        db_table = "environnement"
        verbose_name = "Environnement"
        verbose_name_plural = "Environnements"
        ordering = ["-dateMesure", "-idZone"]

    def __str__(self):
        return f"{self.nomZone} (#{self.idZone}) – {self.get_typeVegetation_display()}"

    # ---------- Affichage (propriétés calculées, sans champ ni migration) ----------
    @property
    def risque_css(self):
        """Classe de badge existante (beeflow.css) selon le niveau de risque."""
        return {
            NiveauRisque.FAIBLE: "is-good",
            NiveauRisque.MOYEN: "is-warn",
            NiveauRisque.ELEVE: "is-bad",
            NiveauRisque.CRITIQUE: "is-bad",
        }.get(self.niveauRisque, "is-neutral")

    @property
    def floraison_css(self):
        """Classe de badge existante (beeflow.css) selon la floraison."""
        return {
            NiveauFloraison.ABONDANTE: "is-good",
            NiveauFloraison.MOYENNE: "is-good",
            NiveauFloraison.FAIBLE: "is-warn",
            NiveauFloraison.ABSENTE: "is-bad",
        }.get(self.niveauFloraison, "is-neutral")

    @property
    def anciennete_releve_jours(self):
        if not self.dateMesure:
            return None
        return (timezone.localdate() - timezone.localtime(self.dateMesure).date()).days

    @property
    def releve_ancien(self):
        """Relevé de plus de RELEVE_ANCIEN_JOURS jours (seuil indicatif)."""
        age = self.anciennete_releve_jours
        return age is not None and age > RELEVE_ANCIEN_JOURS

    # ---------- Règles de validation (appelées par les formulaires / full_clean) ----------
    def clean(self):
        errors = {}

        # Nom unique, sans tenir compte des majuscules ni des espaces superflus.
        # Contrôle applicatif (formulaires FO/BO et admin via full_clean) :
        # aucune contrainte SQL, donc pas de garantie en cas de création
        # simultanée ni pour objects.create()/save() appelés directement.
        if self.nomZone is not None:
            self.nomZone = self.nomZone.strip()
        if self.nomZone:
            cle = normaliser_nom_zone(self.nomZone)
            autres = Environnement.objects.all()
            if self.pk is not None:
                autres = autres.exclude(pk=self.pk)
            if any(
                normaliser_nom_zone(nom) == cle
                for nom in autres.values_list("nomZone", flat=True)
            ):
                errors["nomZone"] = (
                    "Une zone porte déjà ce nom (les majuscules et minuscules "
                    "ne sont pas distinguées). Choisissez un autre nom."
                )

        if self.temperature is not None and not (
            TEMPERATURE_MIN <= self.temperature <= TEMPERATURE_MAX
        ):
            errors["temperature"] = (
                f"La température doit être comprise entre {TEMPERATURE_MIN} °C "
                f"et {TEMPERATURE_MAX} °C : vérifiez la valeur saisie."
            )

        if self.surface is not None and self.surface <= 0:
            errors["surface"] = "La surface doit être strictement positive (> 0 ha)."

        if self.latitude is not None and (self.latitude < -90 or self.latitude > 90):
            errors["latitude"] = "La latitude doit être comprise entre -90° et 90°."

        if self.longitude is not None and (self.longitude < -180 or self.longitude > 180):
            errors["longitude"] = "La longitude doit être comprise entre -180° et 180°."

        if self.humidite is not None and (self.humidite < 0 or self.humidite > 100):
            errors["humidite"] = "L'humidité doit être comprise entre 0% et 100%."

        if self.precipitation is not None and self.precipitation < 0:
            errors["precipitation"] = "Les précipitations ne peuvent pas être négatives."

        if self.vitesseVent is not None and self.vitesseVent < 0:
            errors["vitesseVent"] = "La vitesse du vent ne peut pas être négative."

        if self.dateMesure and self.dateMesure > timezone.now():
            errors["dateMesure"] = "La date de mesure ne peut pas être dans le futur."

        # Le niveau de risque est une appréciation obligatoire de l'apiculteur.
        # Contrôle placé ici pour couvrir aussi l'administration Django
        # (le champ garde blank=True en base : aucune migration).
        if not self.niveauRisque:
            errors["niveauRisque"] = "Le niveau de risque est obligatoire."

        if errors:
            raise ValidationError(errors)


# ===========================================================================
# Socle de données IA — US 5.10 (évaluation des zones) et US 5.11 (anomalies)
# ===========================================================================
#
# Cinq tables : ClimatReference, ModeleIA, ComparaisonZones, EvaluationZone,
# AnomalieEnvironnementale. Aucune dépendance vers un autre module : le juge
# d'une comparaison est un simple texte (pas de clé étrangère vers les
# utilisateurs).
#
# Protection des données d'entraînement : les snapshots de ModeleIA et les
# comparaisons sont protégés au niveau de l'application (save, update,
# bulk_update, delete, administration en lecture seule) et vérifiables par
# empreinte SHA-256. Ces protections DÉTECTENT une modification faite
# directement dans SQLite ; elles ne peuvent pas l'EMPÊCHER (limite assumée).


class DonneeProtegeeError(Exception):
    """Tentative de modification ou de suppression d'une donnée IA protégée."""


class SnapshotAltereError(Exception):
    """Le snapshot d'un modèle ne correspond plus à son empreinte SHA-256."""


def json_canonique(donnees):
    """Sérialisation JSON déterministe (clés triées, sans espaces, UTF-8)."""
    return json.dumps(
        donnees,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def empreinte_json(donnees):
    """SHA-256 (hexadécimal) de la forme canonique d'une donnée JSON."""
    return hashlib.sha256(json_canonique(donnees)).hexdigest()


def empreinte_octets(octets):
    """SHA-256 (hexadécimal) d'un contenu binaire."""
    return hashlib.sha256(bytes(octets)).hexdigest()


# ---------------------------------------------------------------------------
# Énumérations
# ---------------------------------------------------------------------------

class SourceClimat(models.TextChoices):
    ERA5 = "era5", "Réanalyse ERA5"
    ERA5_LAND = "era5_land", "Réanalyse ERA5-Land"


class TypeModeleIA(models.TextChoices):
    PREFERENCES = "preferences", "Préférences (pondération apprise, US 5.10)"
    ISOLATION_FOREST = "isolation_forest", "Isolation Forest (anomalies, US 5.11)"


class DecisionModele(models.TextChoices):
    CANDIDAT = "candidat", "Candidat"
    ADOPTE = "adopte", "Adopté"
    REJETE = "rejete", "Rejeté"
    INCOMPATIBLE = "incompatible", "Incompatible"


class ChoixComparaison(models.TextChoices):
    A = "a", "Zone A"
    B = "b", "Zone B"
    EQUIVALENT = "equivalent", "Équivalentes"


class ClasseEvaluation(models.TextChoices):
    TRES_FAVORABLE = "tres_favorable", "Très favorable"
    FAVORABLE = "favorable", "Favorable"
    MOYENNE = "moyenne", "Moyenne"
    PEU_FAVORABLE = "peu_favorable", "Peu favorable"
    DONNEES_INSUFFISANTES = "donnees_insuffisantes", "Données insuffisantes"


class Ponderation(models.TextChoices):
    EXPERTE = "experte", "Pondération experte"
    APPRISE = "apprise", "Pondération apprise"


class SourceExplication(models.TextChoices):
    AUTOMATIQUE = "automatique", "Explication automatique"
    GROQ = "groq", "Reformulation Groq (vérifiée)"


class FamilleAnomalie(models.TextChoices):
    METEO = "meteo", "Conditions météorologiques"
    SAISIE = "saisie", "Relevé saisi dans BeeFlow"
    CAPTEUR = "capteur", "Capteur"


class TypeDonnees(models.TextChoices):
    REANALYSE = "reanalyse", "Réanalyse (données passées)"
    PREVISION = "prevision", "Prévision"
    RELEVE = "releve", "Relevé saisi"
    CAPTEUR = "capteur", "Mesure de capteur"


class SourceObservation(models.TextChoices):
    ERA5 = "era5", "ERA5"
    ERA5_LAND = "era5_land", "ERA5-Land"
    OPEN_METEO_PREVISION = "open_meteo_prevision", "Prévision Open-Meteo"
    SAISIE_BEEFLOW = "saisie_beeflow", "Saisie BeeFlow"
    CAPTEUR = "capteur", "Capteur"


class MethodeDetection(models.TextChoices):
    REGLE = "regle", "Règle"
    ZSCORE = "zscore", "Écart statistique (z-score)"
    PERCENTILE = "percentile", "Percentiles"
    ISOLATION_FOREST = "isolation_forest", "Isolation Forest"
    ECART_REANALYSE = "ecart_reanalyse", "Écart avec la réanalyse"


class MesureAnomalie(models.TextChoices):
    TEMPERATURE = "temperature", "Température"
    HUMIDITE = "humidite", "Humidité"
    PRECIPITATION = "precipitation", "Précipitations"
    VENT = "vent", "Vitesse du vent"
    COMBINAISON = "combinaison", "Combinaison de mesures"


class GraviteAnomalie(models.TextChoices):
    INFORMATION = "information", "Information"
    A_VERIFIER = "a_verifier", "À vérifier"
    IMPORTANTE = "importante", "Importante"


class StatutAnomalie(models.TextChoices):
    NOUVELLE = "nouvelle", "Nouvelle"
    CONFIRMEE = "confirmee", "Confirmée"
    ARTEFACT = "artefact", "Artefact"
    NON_VERIFIABLE = "non_verifiable", "Non vérifiable"
    TRAITEE = "traitee", "Traitée"


def _choix(champ, enumeration):
    """Contrainte SQL : la valeur du champ appartient à l'énumération."""
    return Q(**{f"{champ}__in": enumeration.values})


def _pourcentage(champ, nullable=False):
    condition = Q(**{f"{champ}__gte": 0}) & Q(**{f"{champ}__lte": 100})
    if nullable:
        condition |= Q(**{f"{champ}__isnull": True})
    return condition


# ---------------------------------------------------------------------------
# 1. Référence climatique d'une cellule de grille (ERA5 / ERA5-Land)
# ---------------------------------------------------------------------------

class ClimatReference(models.Model):
    """Statistiques climatiques de référence d'une cellule de réanalyse.

    Les anciennes références sont conservées (les anomalies passées y font
    référence) ; `active` désigne celle qui est en service pour la cellule.
    """

    source = models.CharField(max_length=20, choices=SourceClimat.choices)
    latitude_grille = models.FloatField(verbose_name="Latitude de la cellule (°)")
    longitude_grille = models.FloatField(verbose_name="Longitude de la cellule (°)")
    altitude_grille = models.FloatField(
        null=True, blank=True, verbose_name="Altitude de la cellule (m)"
    )
    periode_debut = models.DateField()
    periode_fin = models.DateField()
    variables = models.JSONField(default=list, verbose_name="Variables (liste ordonnée)")
    statistiques_mensuelles = models.JSONField(
        default=dict, verbose_name="Statistiques par mois et par heure"
    )
    statistiques_saisonnieres = models.JSONField(
        default=dict, verbose_name="Statistiques par saison"
    )
    percentiles = models.JSONField(default=dict)
    parametres_requete = models.JSONField(
        default=dict,
        verbose_name="Paramètres exacts de la requête (modèle, variables, fuseau UTC)",
    )
    empreinte_donnees = models.CharField(max_length=64, blank=True)
    active = models.BooleanField(default=False)
    cree_le = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        db_table = "environnement_climat_reference"
        verbose_name = "Référence climatique"
        verbose_name_plural = "Références climatiques"
        ordering = ["-cree_le"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "latitude_grille", "longitude_grille",
                        "periode_debut", "periode_fin"],
                name="climat_ref_unique_source_cellule_periode",
            ),
            models.UniqueConstraint(
                fields=["source", "latitude_grille", "longitude_grille"],
                condition=Q(active=True),
                name="climat_ref_une_active_par_cellule",
            ),
            models.CheckConstraint(
                condition=_choix("source", SourceClimat),
                name="climat_ref_source_valide",
            ),
            models.CheckConstraint(
                condition=Q(periode_debut__lt=F("periode_fin")),
                name="climat_ref_periode_ordonnee",
            ),
            models.CheckConstraint(
                condition=Q(latitude_grille__gte=-90) & Q(latitude_grille__lte=90)
                & Q(longitude_grille__gte=-180) & Q(longitude_grille__lte=180),
                name="climat_ref_coordonnees_valides",
            ),
        ]
        indexes = [
            models.Index(
                fields=["latitude_grille", "longitude_grille"],
                name="climat_ref_cellule_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.get_source_display()} ({self.latitude_grille}, "
            f"{self.longitude_grille}) {self.periode_debut}–{self.periode_fin}"
        )


# ---------------------------------------------------------------------------
# 2. Modèle IA entraîné (préférences 5.10 ou Isolation Forest 5.11)
# ---------------------------------------------------------------------------

# Seuls champs modifiables après la création (activation, décision, purge du
# fichier joblib). Tous les autres champs sont figés.
CHAMPS_MODIFIABLES_MODELE_IA = frozenset(
    {"actif", "decision", "fichier", "empreinte_fichier", "taille_octets"}
)


class ModeleIAQuerySet(models.QuerySet):
    """Refuse les modifications groupées des champs figés et les suppressions."""

    def _verifier_champs(self, champs):
        interdits = set(champs) - CHAMPS_MODIFIABLES_MODELE_IA
        if interdits:
            raise DonneeProtegeeError(
                "Champs figés d'un modèle IA : " + ", ".join(sorted(interdits))
            )

    def update(self, **kwargs):
        self._verifier_champs(kwargs)
        return super().update(**kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        self._verifier_champs(fields)
        return super().bulk_update(objs, fields, batch_size=batch_size)

    def bulk_create(self, *args, **kwargs):
        raise DonneeProtegeeError(
            "Créer les modèles IA un par un avec save() : les empreintes "
            "SHA-256 y sont calculées et vérifiées."
        )

    def delete(self):
        raise DonneeProtegeeError(
            "Les modèles IA (snapshots et métadonnées) ne sont jamais supprimés."
        )


class ModeleIAManager(models.Manager.from_queryset(ModeleIAQuerySet)):
    """Les colonnes binaires (snapshot ERA5, fichier joblib) ne sont chargées
    qu'à la demande."""

    def get_queryset(self):
        return super().get_queryset().defer("jeu_donnees_binaire", "fichier")


class ModeleIA(models.Model):
    """Modèle entraîné, avec tout ce qu'il faut pour le reconstruire.

    - Snapshot des données d'entraînement : `jeu_donnees` (JSON, préférences)
      ou `jeu_donnees_binaire` (ERA5 compressé, Isolation Forest). Jamais
      purgé.
    - Fichier joblib (`fichier`) : purgeable pour les anciennes versions ; le
      modèle se réentraîne alors à partir du snapshot.
    """

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    type = models.CharField(max_length=20, choices=TypeModeleIA.choices)
    cle_cellule = models.CharField(
        max_length=32, default="global",
        verbose_name="Cellule climatique (ou « global »)",
    )
    version = models.PositiveIntegerField()
    actif = models.BooleanField(default=False)
    decision = models.CharField(
        max_length=20, choices=DecisionModele.choices, default=DecisionModele.CANDIDAT
    )

    algorithme = models.CharField(max_length=60)
    version_algorithme = models.CharField(max_length=20)
    version_pretraitement = models.CharField(max_length=20)
    variables = models.JSONField(default=list, verbose_name="Variables (liste ordonnée)")
    parametres = models.JSONField(default=dict)
    random_state = models.IntegerField(null=True, blank=True)
    versions_bibliotheques = models.JSONField(default=dict)
    periode_debut = models.DateField(null=True, blank=True)
    periode_fin = models.DateField(null=True, blank=True)
    sources_variables = models.JSONField(default=dict, blank=True)

    poids = models.JSONField(null=True, blank=True)
    seuil = models.FloatField(null=True, blank=True)
    metriques = models.JSONField(default=dict, blank=True)
    controle_scores = models.JSONField(null=True, blank=True)

    # Snapshot des données d'entraînement (jamais purgé).
    jeu_donnees = models.JSONField(null=True, blank=True, editable=False)
    jeu_donnees_binaire = models.BinaryField(null=True, blank=True, editable=False)
    format_jeu_donnees = models.CharField(max_length=30)
    nb_exemples = models.PositiveIntegerField(default=0)
    empreinte_donnees = models.CharField(max_length=64, editable=False)

    # Modèle sérialisé (joblib) : purgeable selon la politique de conservation.
    fichier = models.BinaryField(null=True, blank=True, editable=False)
    empreinte_fichier = models.CharField(max_length=64, blank=True, editable=False)
    taille_octets = models.PositiveBigIntegerField(null=True, blank=True)

    cree_le = models.DateTimeField(default=timezone.now, editable=False)
    cree_par = models.CharField(max_length=150, blank=True)

    objects = ModeleIAManager()

    class Meta:
        db_table = "environnement_modele_ia"
        verbose_name = "Modèle IA"
        verbose_name_plural = "Modèles IA"
        ordering = ["type", "cle_cellule", "-version"]
        constraints = [
            models.UniqueConstraint(
                fields=["type", "cle_cellule", "version"],
                name="modele_ia_unique_type_cellule_version",
            ),
            models.UniqueConstraint(
                fields=["type", "cle_cellule"],
                condition=Q(actif=True),
                name="modele_ia_un_actif_par_type_cellule",
            ),
            models.CheckConstraint(
                condition=_choix("type", TypeModeleIA),
                name="modele_ia_type_valide",
            ),
            models.CheckConstraint(
                condition=_choix("decision", DecisionModele),
                name="modele_ia_decision_valide",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1),
                name="modele_ia_version_positive",
            ),
            models.CheckConstraint(
                condition=~Q(empreinte_donnees=""),
                name="modele_ia_empreinte_donnees_requise",
            ),
            # Préférences : snapshot JSON, portée globale, aucun binaire.
            models.CheckConstraint(
                condition=~Q(type=TypeModeleIA.PREFERENCES) | (
                    Q(jeu_donnees__isnull=False)
                    & Q(jeu_donnees_binaire__isnull=True)
                    & Q(fichier__isnull=True)
                    & Q(cle_cellule="global")
                ),
                name="modele_ia_preferences_coherent",
            ),
            # Isolation Forest : snapshot binaire obligatoire, pas de JSON.
            models.CheckConstraint(
                condition=~Q(type=TypeModeleIA.ISOLATION_FOREST) | (
                    Q(jeu_donnees__isnull=True)
                    & Q(jeu_donnees_binaire__isnull=False)
                ),
                name="modele_ia_isolation_forest_coherent",
            ),
            # Seul un modèle adopté peut être actif.
            models.CheckConstraint(
                condition=Q(actif=False) | Q(decision=DecisionModele.ADOPTE),
                name="modele_ia_actif_si_adopte",
            ),
            # Un Isolation Forest actif doit avoir son fichier joblib.
            models.CheckConstraint(
                condition=~(
                    Q(type=TypeModeleIA.ISOLATION_FOREST)
                    & Q(actif=True)
                    & Q(fichier__isnull=True)
                ),
                name="modele_ia_actif_avec_fichier",
            ),
            # Fichier présent => empreinte du fichier renseignée.
            models.CheckConstraint(
                condition=Q(fichier__isnull=True) | ~Q(empreinte_fichier=""),
                name="modele_ia_empreinte_fichier_requise",
            ),
        ]

    def __str__(self):
        return f"{self.get_type_display()} · {self.cle_cellule} · v{self.version}"

    # ---------- Empreintes ----------
    def calculer_empreinte_donnees(self):
        """SHA-256 du snapshot réellement stocké (JSON canonique ou octets)."""
        if self.type == TypeModeleIA.PREFERENCES:
            if self.jeu_donnees is None:
                raise SnapshotAltereError("Snapshot JSON absent.")
            return empreinte_json(self.jeu_donnees)
        if self.jeu_donnees_binaire is None:
            raise SnapshotAltereError("Snapshot binaire absent.")
        return empreinte_octets(self.jeu_donnees_binaire)

    def snapshot_integre(self):
        """True si le snapshot correspond toujours à son empreinte."""
        try:
            return self.calculer_empreinte_donnees() == self.empreinte_donnees
        except SnapshotAltereError:
            return False

    def exiger_snapshot_integre(self):
        """À appeler avant toute reconstruction ou tout réentraînement."""
        if not self.snapshot_integre():
            raise SnapshotAltereError(
                f"Le snapshot du modèle {self.uuid} ne correspond plus à son "
                "empreinte SHA-256 : reconstruction refusée."
            )

    # ---------- Enregistrement protégé ----------
    def save(self, *args, **kwargs):
        if self._state.adding:
            calculee = self.calculer_empreinte_donnees()
            if self.empreinte_donnees and self.empreinte_donnees != calculee:
                raise SnapshotAltereError(
                    "L'empreinte fournie ne correspond pas au snapshot."
                )
            self.empreinte_donnees = calculee
            self._synchroniser_fichier()
            return super().save(*args, **kwargs)

        # Modèle existant : seuls les champs autorisés sont réécrits.
        update_fields = kwargs.get("update_fields")
        if update_fields is None:
            update_fields = CHAMPS_MODIFIABLES_MODELE_IA - self.get_deferred_fields()
        else:
            interdits = set(update_fields) - CHAMPS_MODIFIABLES_MODELE_IA
            if interdits:
                raise DonneeProtegeeError(
                    "Champs figés d'un modèle IA : " + ", ".join(sorted(interdits))
                )
            update_fields = set(update_fields)
        if "fichier" in update_fields:
            self._synchroniser_fichier()
            update_fields |= {"empreinte_fichier", "taille_octets"}
        kwargs["update_fields"] = sorted(update_fields)
        return super().save(*args, **kwargs)

    def _synchroniser_fichier(self):
        if self.fichier is None:
            self.empreinte_fichier = ""
            self.taille_octets = None
        else:
            self.empreinte_fichier = empreinte_octets(self.fichier)
            self.taille_octets = len(self.fichier)

    def delete(self, *args, **kwargs):
        raise DonneeProtegeeError(
            "Les modèles IA (snapshots et métadonnées) ne sont jamais supprimés."
        )


# ---------------------------------------------------------------------------
# 3. Jugement de préférence entre deux zones (entraînement US 5.10)
# ---------------------------------------------------------------------------

class ComparaisonZonesQuerySet(models.QuerySet):
    """Les comparaisons sont immuables : ni modification groupée ni suppression.

    (La mise à NULL des liens vers une zone supprimée passe par le gestionnaire
    interne de Django et reste donc possible.)
    """

    def update(self, **kwargs):
        raise DonneeProtegeeError("Les comparaisons de zones sont immuables.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise DonneeProtegeeError("Les comparaisons de zones sont immuables.")

    def delete(self):
        raise DonneeProtegeeError("Les comparaisons de zones ne sont jamais supprimées.")


class ComparaisonZones(models.Model):
    """Jugement « quelle zone est la plus favorable ? » entre deux zones.

    Les zones sont rangées dans un ordre fixe (zone_a_uuid < zone_b_uuid) ;
    `choix` est toujours exprimé dans cet ordre, même si l'écran les a
    présentées inversées (`affichage_inverse`). Les copies des critères, les
    UUID et les noms rendent la comparaison exploitable même si une zone est
    supprimée (liens zone_a / zone_b mis à NULL).
    """

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    zone_a = models.ForeignKey(
        Environnement, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="comparaisons_a",
    )
    zone_b = models.ForeignKey(
        Environnement, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="comparaisons_b",
    )
    zone_a_uuid = models.UUIDField()
    zone_b_uuid = models.UUIDField()
    zone_a_ref = models.PositiveIntegerField(verbose_name="Numéro de la zone A (information)")
    zone_b_ref = models.PositiveIntegerField(verbose_name="Numéro de la zone B (information)")
    zone_a_nom = models.CharField(max_length=150)
    zone_b_nom = models.CharField(max_length=150)
    zone_a_latitude = models.FloatField()
    zone_a_longitude = models.FloatField()
    zone_b_latitude = models.FloatField()
    zone_b_longitude = models.FloatField()
    criteres_a = models.JSONField(verbose_name="Critères de la zone A au moment du jugement")
    criteres_b = models.JSONField(verbose_name="Critères de la zone B au moment du jugement")
    version_criteres = models.CharField(max_length=20)

    choix = models.CharField(max_length=20, choices=ChoixComparaison.choices)
    affichage_inverse = models.BooleanField(default=False)
    juge = models.CharField(
        max_length=150,
        verbose_name="Juge (pseudonyme ou identifiant, sans lien vers les utilisateurs)",
    )
    session = models.UUIDField()
    est_controle = models.BooleanField(default=False)
    controle_de = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True,
        related_name="controles",
        verbose_name="Jugement initial contrôlé",
    )
    cree_le = models.DateTimeField(default=timezone.now, editable=False)

    objects = ComparaisonZonesQuerySet.as_manager()

    class Meta:
        db_table = "environnement_comparaison_zones"
        verbose_name = "Comparaison de zones"
        verbose_name_plural = "Comparaisons de zones"
        ordering = ["cree_le", "uuid"]
        constraints = [
            models.CheckConstraint(
                condition=Q(zone_a_uuid__lt=F("zone_b_uuid")),
                name="comparaison_ordre_fixe_des_zones",
            ),
            models.CheckConstraint(
                condition=_choix("choix", ChoixComparaison),
                name="comparaison_choix_valide",
            ),
            models.CheckConstraint(
                condition=(Q(est_controle=True) & Q(controle_de__isnull=False))
                | (Q(est_controle=False) & Q(controle_de__isnull=True)),
                name="comparaison_controle_coherent",
            ),
            models.UniqueConstraint(
                fields=["juge", "session", "zone_a_uuid", "zone_b_uuid"],
                condition=Q(est_controle=False),
                name="comparaison_initiale_unique_par_session",
            ),
            models.UniqueConstraint(
                fields=["controle_de"],
                condition=Q(est_controle=True),
                name="comparaison_un_controle_par_jugement",
            ),
        ]
        indexes = [
            models.Index(fields=["juge", "session"], name="comparaison_juge_session_idx"),
        ]

    def __str__(self):
        genre = "Contrôle" if self.est_controle else "Jugement"
        return f"{genre} {self.zone_a_nom} / {self.zone_b_nom} : {self.get_choix_display()}"

    def clean(self):
        errors = {}
        if self.zone_a_uuid and self.zone_b_uuid and not self.zone_a_uuid < self.zone_b_uuid:
            errors["zone_b_uuid"] = (
                "Les zones doivent être rangées dans l'ordre fixe (UUID A < UUID B)."
            )
        if self.est_controle:
            initial = self.controle_de
            if initial is None:
                errors["controle_de"] = "Un contrôle doit désigner le jugement initial."
            elif initial.est_controle:
                errors["controle_de"] = "Un contrôle ne peut pas contrôler un autre contrôle."
            elif (
                initial.juge != self.juge
                or initial.session != self.session
                or initial.zone_a_uuid != self.zone_a_uuid
                or initial.zone_b_uuid != self.zone_b_uuid
            ):
                errors["controle_de"] = (
                    "Le contrôle doit porter sur la même paire, le même juge et "
                    "la même session que le jugement initial."
                )
        elif self.controle_de_id is not None:
            errors["controle_de"] = "Seul un contrôle peut désigner un jugement initial."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise DonneeProtegeeError(
                "Une comparaison ne se modifie pas : enregistrer un nouveau jugement."
            )
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise DonneeProtegeeError("Les comparaisons de zones ne sont jamais supprimées.")


# ---------------------------------------------------------------------------
# 4. Évaluation d'une zone (US 5.10)
# ---------------------------------------------------------------------------

class EvaluationZone(models.Model):
    """Résultat d'une évaluation multicritère d'une zone (score sur 100)."""

    zone = models.ForeignKey(
        Environnement, on_delete=models.CASCADE, related_name="evaluations"
    )
    modele = models.ForeignKey(
        ModeleIA, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="evaluations",
    )
    climat = models.ForeignKey(
        ClimatReference, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="evaluations",
    )
    score = models.FloatField(null=True, blank=True, verbose_name="Score sur 100")
    classe = models.CharField(max_length=30, choices=ClasseEvaluation.choices)
    fiabilite = models.FloatField(verbose_name="Fiabilité (%)")
    completude = models.FloatField(verbose_name="Complétude des critères (%)")
    ponderation = models.CharField(
        max_length=20, choices=Ponderation.choices, default=Ponderation.EXPERTE
    )
    poids_utilises = models.JSONField(default=dict)
    version_formule = models.CharField(max_length=20)
    criteres = models.JSONField(default=dict)
    facteurs = models.JSONField(default=dict)
    risques = models.JSONField(default=list, blank=True)
    explication = models.TextField(blank=True)
    source_explication = models.CharField(
        max_length=20, choices=SourceExplication.choices,
        default=SourceExplication.AUTOMATIQUE,
    )
    calculee_le = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "environnement_evaluation_zone"
        verbose_name = "Évaluation de zone"
        verbose_name_plural = "Évaluations de zones"
        ordering = ["-calculee_le", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=_pourcentage("score", nullable=True),
                name="evaluation_score_0_100",
            ),
            models.CheckConstraint(
                condition=_pourcentage("fiabilite"),
                name="evaluation_fiabilite_0_100",
            ),
            models.CheckConstraint(
                condition=_pourcentage("completude"),
                name="evaluation_completude_0_100",
            ),
            models.CheckConstraint(
                condition=_choix("classe", ClasseEvaluation),
                name="evaluation_classe_valide",
            ),
            models.CheckConstraint(
                condition=_choix("ponderation", Ponderation),
                name="evaluation_ponderation_valide",
            ),
            # Sans score, la seule classe possible est « Données insuffisantes ».
            models.CheckConstraint(
                condition=Q(score__isnull=False)
                | Q(classe=ClasseEvaluation.DONNEES_INSUFFISANTES),
                name="evaluation_sans_score_donnees_insuffisantes",
            ),
        ]
        indexes = [
            models.Index(fields=["zone", "-calculee_le"], name="evaluation_zone_date_idx"),
        ]

    def __str__(self):
        score = "—" if self.score is None else f"{self.score:.1f}/100"
        return f"{self.zone_id} · {score} · {self.get_classe_display()}"


# ---------------------------------------------------------------------------
# 5. Anomalie environnementale (US 5.11)
# ---------------------------------------------------------------------------

# Seul champ modifiable d'une anomalie après sa création : le statut, et
# uniquement par le service de décision (qui trace chaque changement dans
# DecisionAnomalie). Valeurs, scores, explications et liens restent figés.
CHAMPS_MODIFIABLES_ANOMALIE = frozenset({"statut"})
LIENS_ANNULABLES_ANOMALIE = frozenset({"climat", "modele", "anomalie_precedente"})


class AnomalieQuerySet(models.QuerySet):
    """Ni modification groupée des champs figés ni suppression directe.

    (La suppression d'une zone supprime toujours ses anomalies : la cascade
    de Django n'appelle pas QuerySet.delete().)"""

    def update(self, **kwargs):
        # Mise à NULL des liens SET_NULL par la cascade de Django (référence
        # climatique, modèle ou épisode précédent supprimés) : autorisée.
        interdits = {
            champ for champ, valeur in kwargs.items()
            if champ not in CHAMPS_MODIFIABLES_ANOMALIE
            and not (champ in LIENS_ANNULABLES_ANOMALIE and valeur is None)
        }
        if interdits:
            raise DonneeProtegeeError(
                "Champs figés d'une anomalie : " + ", ".join(sorted(interdits))
            )
        return super().update(**kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        interdits = set(fields) - CHAMPS_MODIFIABLES_ANOMALIE
        if interdits:
            raise DonneeProtegeeError(
                "Champs figés d'une anomalie : " + ", ".join(sorted(interdits))
            )
        return super().bulk_update(objs, fields, batch_size=batch_size)

    def delete(self):
        raise DonneeProtegeeError(
            "Les anomalies ne sont jamais supprimées : leur historique est conservé."
        )


class AnomalieEnvironnementale(models.Model):
    """Anomalie détectée pour une zone, avec sa source et son type de données.

    `type_donnees` distingue une réanalyse (passé), une prévision et un relevé
    saisi : une réanalyse n'est jamais présentée comme une prévision.

    US 5.11 : chaque anomalie appartient à une exécution de détection
    (`execution`). Une nouvelle exécution n'écrase jamais les anomalies des
    exécutions précédentes. Une anomalie est une situation INHABITUELLE, pas
    une alerte de danger.
    """

    zone = models.ForeignKey(
        Environnement, on_delete=models.CASCADE, related_name="anomalies"
    )
    famille = models.CharField(max_length=20, choices=FamilleAnomalie.choices)
    type_donnees = models.CharField(max_length=20, choices=TypeDonnees.choices)
    source_observation = models.CharField(max_length=30, choices=SourceObservation.choices)
    modele_meteo = models.CharField(
        max_length=40, blank=True,
        verbose_name="Modèle météo demandé (paramètre models= de la requête)",
    )
    methode = models.CharField(max_length=30, choices=MethodeDetection.choices)
    mesure = models.CharField(max_length=20, choices=MesureAnomalie.choices)
    moment_concerne = models.DateTimeField(verbose_name="Début de la période concernée (UTC)")
    fin_periode = models.DateTimeField(null=True, blank=True)
    date_emission_prevision = models.DateTimeField(null=True, blank=True)
    detectee_le = models.DateTimeField(default=timezone.now)

    valeurs = models.JSONField(default=dict, verbose_name="Valeurs observées")
    bornes = models.JSONField(default=dict, verbose_name="Limites de référence")
    score = models.FloatField(null=True, blank=True)
    gravite = models.CharField(max_length=20, choices=GraviteAnomalie.choices)
    explication = models.TextField()
    recommandation = models.TextField(blank=True)
    statut = models.CharField(
        max_length=20, choices=StatutAnomalie.choices, default=StatutAnomalie.NOUVELLE
    )
    donnee_de_test = models.BooleanField(default=False)

    modele = models.ForeignKey(
        ModeleIA, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="anomalies",
    )
    climat = models.ForeignKey(
        ClimatReference, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="anomalies",
    )

    # --- US 5.11 : traçabilité et explication ---
    execution = models.ForeignKey(
        "ExecutionDetection", on_delete=models.PROTECT, null=True, blank=True,
        related_name="anomalies",
        verbose_name="Exécution de détection",
    )
    contributions = models.JSONField(
        default=dict, blank=True,
        verbose_name="Contribution de chaque variable au score (%)",
    )
    centile = models.FloatField(
        null=True, blank=True,
        verbose_name="Centile du score parmi les jours d'apprentissage",
    )
    anomalie_precedente = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="suites",
        verbose_name="Épisode déjà signalé que celui-ci prolonge",
    )

    objects = AnomalieQuerySet.as_manager()

    class Meta:
        db_table = "environnement_anomalie"
        verbose_name = "Anomalie environnementale"
        verbose_name_plural = "Anomalies environnementales"
        ordering = ["-detectee_le", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=_choix("famille", FamilleAnomalie),
                name="anomalie_famille_valide",
            ),
            models.CheckConstraint(
                condition=_choix("methode", MethodeDetection),
                name="anomalie_methode_valide",
            ),
            models.CheckConstraint(
                condition=_choix("mesure", MesureAnomalie),
                name="anomalie_mesure_valide",
            ),
            models.CheckConstraint(
                condition=_choix("gravite", GraviteAnomalie),
                name="anomalie_gravite_valide",
            ),
            models.CheckConstraint(
                condition=_choix("statut", StatutAnomalie),
                name="anomalie_statut_valide",
            ),
            # Famille, type de données et source cohérents.
            models.CheckConstraint(
                condition=(
                    Q(famille=FamilleAnomalie.METEO)
                    & (
                        (Q(type_donnees=TypeDonnees.REANALYSE)
                         & Q(source_observation__in=[SourceObservation.ERA5,
                                                     SourceObservation.ERA5_LAND]))
                        | (Q(type_donnees=TypeDonnees.PREVISION)
                           & Q(source_observation=SourceObservation.OPEN_METEO_PREVISION))
                    )
                )
                | (
                    Q(famille=FamilleAnomalie.SAISIE)
                    & Q(type_donnees=TypeDonnees.RELEVE)
                    & Q(source_observation=SourceObservation.SAISIE_BEEFLOW)
                )
                | (
                    Q(famille=FamilleAnomalie.CAPTEUR)
                    & Q(type_donnees=TypeDonnees.CAPTEUR)
                    & Q(source_observation=SourceObservation.CAPTEUR)
                ),
                name="anomalie_famille_type_source_coherents",
            ),
            # Date d'émission renseignée si et seulement si c'est une prévision.
            models.CheckConstraint(
                condition=(Q(type_donnees=TypeDonnees.PREVISION)
                           & Q(date_emission_prevision__isnull=False))
                | (~Q(type_donnees=TypeDonnees.PREVISION)
                   & Q(date_emission_prevision__isnull=True)),
                name="anomalie_emission_si_prevision",
            ),
            # Une réanalyse décrit le passé.
            models.CheckConstraint(
                condition=~Q(type_donnees=TypeDonnees.REANALYSE)
                | Q(moment_concerne__lt=F("detectee_le")),
                name="anomalie_reanalyse_dans_le_passe",
            ),
            models.CheckConstraint(
                condition=Q(fin_periode__isnull=True)
                | Q(fin_periode__gte=F("moment_concerne")),
                name="anomalie_periode_ordonnee",
            ),
            # Pas de doublon. Anomalies rattachées à une exécution (US 5.11) :
            # unicité DANS l'exécution, afin qu'une nouvelle version du modèle
            # ou une nouvelle exécution n'écrase jamais l'historique.
            models.UniqueConstraint(
                fields=["execution", "zone", "moment_concerne", "mesure",
                        "methode", "type_donnees", "source_observation"],
                condition=Q(execution__isnull=False),
                name="anomalie_unique_par_execution",
            ),
            # Anomalies sans exécution : règles d'origine (NULL n'est jamais
            # égal en SQL, d'où deux contraintes).
            models.UniqueConstraint(
                fields=["zone", "moment_concerne", "mesure", "methode",
                        "type_donnees", "source_observation"],
                condition=~Q(type_donnees=TypeDonnees.PREVISION)
                & Q(execution__isnull=True),
                name="anomalie_unique_hors_prevision",
            ),
            models.UniqueConstraint(
                fields=["zone", "moment_concerne", "mesure", "methode",
                        "type_donnees", "source_observation",
                        "date_emission_prevision"],
                condition=Q(type_donnees=TypeDonnees.PREVISION)
                & Q(execution__isnull=True),
                name="anomalie_unique_prevision",
            ),
            models.CheckConstraint(
                condition=Q(centile__isnull=True)
                | (Q(centile__gte=0) & Q(centile__lte=100)),
                name="anomalie_centile_valide",
            ),
        ]
        indexes = [
            models.Index(fields=["zone", "-detectee_le"], name="anomalie_zone_date_idx"),
            models.Index(fields=["statut"], name="anomalie_statut_idx"),
            models.Index(fields=["gravite"], name="anomalie_gravite_idx"),
        ]

    def __str__(self):
        return (
            f"{self.get_mesure_display()} · {self.get_type_donnees_display()} · "
            f"{self.get_gravite_display()}"
        )

    # ---------- Enregistrement protégé ----------
    def save(self, *args, **kwargs):
        if not self._state.adding:
            champs = kwargs.get("update_fields")
            if champs is None or set(champs) - CHAMPS_MODIFIABLES_ANOMALIE:
                raise DonneeProtegeeError(
                    "Une anomalie enregistrée est figée : seul son statut peut "
                    "changer, par une décision tracée."
                )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise DonneeProtegeeError(
            "Les anomalies ne sont jamais supprimées : leur historique est conservé."
        )

    @property
    def est_episode(self):
        return bool(self.fin_periode and self.fin_periode.date() != self.moment_concerne.date())


# ===========================================================================
# US 5.11 — Détection intelligente des anomalies environnementales
# ===========================================================================
#
# Tables ajoutées (migration 0004) :
#   SerieClimatique     séries journalières ERA5-Land / ERA5 importées (immuables)
#   ExecutionDetection  une exécution de détection (immuable, jamais écrasée)
#   DecisionAnomalie    historique des décisions humaines (ajout seul)
#   JournalModeleIA     historique des décisions sur les modèles (ajout seul)
#   ReleveZone          historique des relevés saisis (ajout seul)
# Toutes sont protégées au niveau de l'application : ni modification ni
# suppression directe (la cascade de suppression d'une zone reste possible).


class EnregistrementFigeQuerySet(models.QuerySet):
    """Ni modification groupée ni suppression directe."""

    def update(self, **kwargs):
        raise DonneeProtegeeError(f"{self.model._meta.verbose_name} : enregistrement figé.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise DonneeProtegeeError(f"{self.model._meta.verbose_name} : enregistrement figé.")

    def delete(self):
        raise DonneeProtegeeError(
            f"{self.model._meta.verbose_name} : historique conservé, suppression refusée."
        )


class EnregistrementFige(models.Model):
    """Créé une seule fois, jamais modifié ni supprimé directement."""

    objects = EnregistrementFigeQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise DonneeProtegeeError(
                f"{self._meta.verbose_name} : enregistrement figé, modification refusée."
            )
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise DonneeProtegeeError(
            f"{self._meta.verbose_name} : historique conservé, suppression refusée."
        )


class NatureSerie(models.TextChoices):
    HISTORIQUE = "historique", "Série historique (apprentissage et évaluation)"
    RECENTE = "recente", "Série récente (détection)"


class TypeExecution(models.TextChoices):
    METEO_ML = "meteo_ml", "Détection météo (Isolation Forest)"
    SAISIES = "saisies", "Contrôle des relevés saisis"


class EtatExecution(models.TextChoices):
    TERMINEE = "terminee", "Terminée"
    DONNEES_INSUFFISANTES = "donnees_insuffisantes", "Données insuffisantes"
    ECHEC = "echec", "Échec"


class ActionModele(models.TextChoices):
    CREATION = "creation", "Création (candidat)"
    ADOPTION = "adoption", "Adoption"
    REJET = "rejet", "Rejet"
    DESACTIVATION = "desactivation", "Désactivation"
    RECALIBRAGE = "recalibrage", "Version recalibrée proposée"


class OrigineReleve(models.TextChoices):
    INITIALISATION = "initialisation", "Relevé existant (initialisation de l'historique)"
    CREATION = "creation", "Création de la zone"
    MODIFICATION = "modification", "Modification de la zone"


class SerieClimatique(EnregistrementFige):
    """Série journalière importée de l'API archive Open-Meteo pour une cellule.

    Les données horaires sont agrégées en jours (fuseau local de la cellule).
    Chaque variable garde sa source réelle (`sources_variables`) : ERA5-Land
    en priorité, ERA5 en repli quand ERA5-Land ne fournit pas la variable.
    `qualite` décrit honnêtement les jours manquants et les trous.
    """

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    nature = models.CharField(max_length=20, choices=NatureSerie.choices)
    source_principale = models.CharField(max_length=20, choices=SourceClimat.choices)
    cle_cellule = models.CharField(max_length=32)
    latitude_grille = models.FloatField()
    longitude_grille = models.FloatField()
    altitude_grille = models.FloatField(null=True, blank=True)
    latitude_demandee = models.FloatField()
    longitude_demandee = models.FloatField()
    sources_variables = models.JSONField(default=dict)
    unites = models.JSONField(default=dict)
    fuseau = models.CharField(max_length=60, blank=True)
    decalage_utc_secondes = models.IntegerField(default=0)
    periode_debut = models.DateField()
    periode_fin = models.DateField()
    derniere_date_complete = models.DateField(null=True, blank=True)
    variables = models.JSONField(default=list)
    donnees = models.BinaryField(editable=False)
    format_donnees = models.CharField(max_length=30)
    nb_jours = models.PositiveIntegerField(default=0)
    empreinte_donnees = models.CharField(max_length=64, editable=False)
    qualite = models.JSONField(default=dict)
    parametres_requete = models.JSONField(default=dict)
    importee_le = models.DateTimeField(default=timezone.now, editable=False)
    importee_par = models.CharField(max_length=150, blank=True)

    class Meta:
        db_table = "environnement_serie_climatique"
        verbose_name = "Série climatique importée"
        verbose_name_plural = "Séries climatiques importées"
        ordering = ["cle_cellule", "nature", "-periode_fin"]
        constraints = [
            models.UniqueConstraint(
                fields=["cle_cellule", "nature", "periode_debut", "periode_fin"],
                name="serie_climat_unique_cellule_periode",
            ),
            models.CheckConstraint(
                condition=Q(periode_debut__lte=F("periode_fin")),
                name="serie_climat_periode_ordonnee",
            ),
            models.CheckConstraint(
                condition=_choix("source_principale", SourceClimat),
                name="serie_climat_source_valide",
            ),
            models.CheckConstraint(
                condition=_choix("nature", NatureSerie),
                name="serie_climat_nature_valide",
            ),
            models.CheckConstraint(
                condition=~Q(empreinte_donnees=""),
                name="serie_climat_empreinte_requise",
            ),
        ]

    def __str__(self):
        return f"{self.cle_cellule} · {self.get_nature_display()} · {self.periode_debut}–{self.periode_fin}"

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.empreinte_donnees = empreinte_octets(self.donnees)
        return super().save(*args, **kwargs)

    def donnees_integres(self):
        return empreinte_octets(self.donnees) == self.empreinte_donnees


class ExecutionDetection(EnregistrementFige):
    """Une exécution de détection : ce qui a été analysé, avec quoi, et le
    résultat. Une nouvelle exécution n'écrase jamais les précédentes."""

    uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    type = models.CharField(max_length=20, choices=TypeExecution.choices)
    etat = models.CharField(max_length=30, choices=EtatExecution.choices)
    modele = models.ForeignKey(
        ModeleIA, on_delete=models.PROTECT, null=True, blank=True,
        related_name="executions",
    )
    serie = models.ForeignKey(
        SerieClimatique, on_delete=models.PROTECT, null=True, blank=True,
        related_name="executions",
    )
    cle_cellule = models.CharField(max_length=32, blank=True)
    periode_debut = models.DateField(null=True, blank=True)
    periode_fin = models.DateField(null=True, blank=True)
    version_pipeline = models.CharField(max_length=20)
    parametres = models.JSONField(default=dict, blank=True)
    resume = models.JSONField(default=dict, blank=True)
    message = models.TextField(blank=True)
    lancee_le = models.DateTimeField(default=timezone.now, editable=False)
    lancee_par = models.CharField(max_length=150, blank=True)
    donnee_de_test = models.BooleanField(default=False)

    class Meta:
        db_table = "environnement_execution_detection"
        verbose_name = "Exécution de détection"
        verbose_name_plural = "Exécutions de détection"
        ordering = ["-lancee_le", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=_choix("type", TypeExecution),
                name="execution_type_valide",
            ),
            models.CheckConstraint(
                condition=_choix("etat", EtatExecution),
                name="execution_etat_valide",
            ),
            # Une détection météo terminée a toujours un modèle et une série.
            models.CheckConstraint(
                condition=~(Q(type=TypeExecution.METEO_ML) & Q(etat=EtatExecution.TERMINEE))
                | (Q(modele__isnull=False) & Q(serie__isnull=False)),
                name="execution_meteo_avec_modele",
            ),
            models.CheckConstraint(
                condition=Q(periode_debut__isnull=True) | Q(periode_fin__isnull=True)
                | Q(periode_debut__lte=F("periode_fin")),
                name="execution_periode_ordonnee",
            ),
        ]

    def __str__(self):
        return f"{self.get_type_display()} · {self.cle_cellule or '—'} · {self.lancee_le:%Y-%m-%d %H:%M}"


class DecisionAnomalie(EnregistrementFige):
    """Décision humaine sur une anomalie (ajout seul : l'historique complet
    des statuts est conservé)."""

    anomalie = models.ForeignKey(
        AnomalieEnvironnementale, on_delete=models.CASCADE, related_name="decisions",
    )
    ancien_statut = models.CharField(max_length=20, choices=StatutAnomalie.choices)
    nouveau_statut = models.CharField(max_length=20, choices=StatutAnomalie.choices)
    auteur = models.CharField(max_length=150)
    commentaire = models.TextField(blank=True)
    decidee_le = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        db_table = "environnement_decision_anomalie"
        verbose_name = "Décision sur une anomalie"
        verbose_name_plural = "Décisions sur les anomalies"
        ordering = ["-decidee_le", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=_choix("ancien_statut", StatutAnomalie),
                name="decision_ancien_statut_valide",
            ),
            models.CheckConstraint(
                condition=_choix("nouveau_statut", StatutAnomalie),
                name="decision_nouveau_statut_valide",
            ),
            models.CheckConstraint(
                condition=~Q(ancien_statut=F("nouveau_statut")),
                name="decision_change_le_statut",
            ),
            models.CheckConstraint(
                condition=~Q(auteur=""),
                name="decision_auteur_requis",
            ),
            # Un rejet (artefact) est toujours justifié.
            models.CheckConstraint(
                condition=~Q(nouveau_statut=StatutAnomalie.ARTEFACT) | ~Q(commentaire=""),
                name="decision_rejet_commente",
            ),
        ]

    def __str__(self):
        return f"{self.anomalie_id} : {self.ancien_statut} → {self.nouveau_statut}"


class JournalModeleIA(EnregistrementFige):
    """Historique des décisions sur les modèles IA (création, adoption,
    rejet, désactivation, recalibrage proposé)."""

    modele = models.ForeignKey(ModeleIA, on_delete=models.PROTECT, related_name="journal")
    action = models.CharField(max_length=20, choices=ActionModele.choices)
    auteur = models.CharField(max_length=150)
    commentaire = models.TextField(blank=True)
    details = models.JSONField(default=dict, blank=True)
    cree_le = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        db_table = "environnement_journal_modele_ia"
        verbose_name = "Journal d'un modèle IA"
        verbose_name_plural = "Journal des modèles IA"
        ordering = ["-cree_le", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=_choix("action", ActionModele),
                name="journal_modele_action_valide",
            ),
            models.CheckConstraint(
                condition=~Q(action=ActionModele.REJET) | ~Q(commentaire=""),
                name="journal_modele_rejet_commente",
            ),
        ]


class ReleveZone(EnregistrementFige):
    """Historique des relevés saisis d'une zone (le relevé courant reste dans
    Environnement). Sert aux contrôles des saisies (US 5.11, famille B)."""

    zone = models.ForeignKey(Environnement, on_delete=models.CASCADE, related_name="releves")
    zone_uuid = models.UUIDField()
    origine = models.CharField(max_length=20, choices=OrigineReleve.choices)
    temperature = models.FloatField(null=True)
    humidite = models.FloatField(null=True)
    precipitation = models.FloatField(null=True)
    vitesseVent = models.FloatField(null=True)
    niveauFloraison = models.CharField(max_length=20, blank=True)
    typeVegetation = models.CharField(max_length=20, blank=True)
    niveauRisque = models.CharField(max_length=20, blank=True)
    surface = models.FloatField(null=True)
    dateMesure = models.DateTimeField(null=True)
    enregistre_le = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        db_table = "environnement_releve_zone"
        verbose_name = "Relevé historisé"
        verbose_name_plural = "Relevés historisés"
        ordering = ["-dateMesure", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=_choix("origine", OrigineReleve),
                name="releve_origine_valide",
            ),
        ]
        indexes = [
            models.Index(fields=["zone", "-dateMesure"], name="releve_zone_date_idx"),
        ]

    CHAMPS_RELEVE = ("temperature", "humidite", "precipitation", "vitesseVent",
                     "niveauFloraison", "typeVegetation", "niveauRisque",
                     "surface", "dateMesure")

    CHAMPS_TEXTE = ("niveauFloraison", "typeVegetation", "niveauRisque")

    @classmethod
    def valeurs_de_zone(cls, zone):
        valeurs = {}
        for champ in cls.CHAMPS_RELEVE:
            valeur = getattr(zone, champ)
            valeurs[champ] = (valeur or "") if champ in cls.CHAMPS_TEXTE else valeur
        return valeurs

    @classmethod
    def depuis_zone(cls, zone, origine):
        return cls(zone=zone, zone_uuid=zone.uuidZone, origine=origine,
                   **cls.valeurs_de_zone(zone))

    def identique_a(self, zone):
        return all(getattr(self, champ) == valeur
                   for champ, valeur in self.valeurs_de_zone(zone).items())
