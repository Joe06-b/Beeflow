from django.core.exceptions import ValidationError
from django.db import models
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
