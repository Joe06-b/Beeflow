from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MinLengthValidator,EmailValidator,RegexValidator
from django.utils import timezone

def valider_date_nomination(value):
    if value < timezone.localdate():
        raise ValidationError(
            "La date de nomination ne peut pas être antérieure à la date actuelle."
        )
def validate_date_naissance(date):
    if not date:
        raise ValidationError(
            "La date de naissance est obligatoire."
        )
    today = timezone.localdate()
    if date > today:
        raise ValidationError(
            "La date de naissance ne peut pas être dans le futur."
        )
    age = today.year - date.year - ((today.month, today.day) < (date.month, date.day))
    if age < 10:
        raise ValidationError(
            "L'utilisateur doit avoir au moins 10 ans."
        )
    if age > 120:
        raise ValidationError(
            "Veuillez entrer une date de naissance réaliste."
        )
    
class Utilisateur(AbstractUser):
    username = models.CharField(max_length=150,unique=True,validators=[MinLengthValidator(4)])
    email = models.EmailField(unique=True,validators=[EmailValidator()])
    sexe = models.CharField(max_length=5,choices=[("homme","Homme"),("femme","Femme")])
    date_naissance = models.DateField(validators=[validate_date_naissance])
    role = models.CharField(max_length=20, choices=[("admin","Administrateur"),("apiculteur","Apiculteur"),("responsable","Responsable production et stock")])
    statut = models.CharField(max_length=10,choices=[("actif", "Actif"),("inactif", "Inactif"),("suspendu", "Suspendu")],default="actif")
    telephone = models.CharField(unique=True,max_length=13,validators=[RegexValidator(regex=r'^\+?[0-9]{8,12}$',message="Veuillez saisir un numéro de téléphone valide.")])
    face_encoding = models.TextField(null=True, blank=True)
    face_configured = models.BooleanField(default=False)
    profil_comportemental = models.JSONField(null=True, blank=True)
    premiere_connexion = models.BooleanField(default=True)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    REQUIRED_FIELDS = ['role','email']

    def __str__(self):
        return self.username

class Admin(Utilisateur):
    date_nomination = models.DateField(null=True, blank=True, validators=[valider_date_nomination])
    def clean(self):
        super().clean()

        if self.date_nomination:
            if self.created_at:
                date_reference = self.created_at.date()
            else:
                date_reference = timezone.localdate()

            if self.date_nomination < date_reference:
                raise ValidationError(
                    "La date de nomination doit être supérieure ou égale à la date de création du compte."
                )  
    def save(self, *args, **kwargs):
        self.role = 'admin'
        super().save(*args, **kwargs)

class Apiculteur(Utilisateur):
    specialite = models.CharField(max_length=100, null=True, blank=True,validators=[MinLengthValidator(3)])
    def save(self, *args, **kwargs):
        self.role = 'apiculteur'
        super().save(*args, **kwargs)

class Responsable(Utilisateur):
    niveau_experience = models.CharField(max_length=20, choices=[("debutant", "Débutant"),("intermediaire", "Intermédiaire"),("experimente", "Expérimenté"),], null=True, blank=True)
    def save(self, *args, **kwargs):
        self.role = 'responsable'
        super().save(*args, **kwargs)


class ActionHistoriqueUtilisateur(models.TextChoices):
    AJOUT = "ajout", "Ajout"
    MODIFICATION = "modification", "Modification"
    SUPPRESSION = "suppression", "Suppression"


class HistoriqueUtilisateur(models.Model):
    utilisateur = models.ForeignKey(
        Utilisateur,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="historiques",
    )
    nom_utilisateur = models.CharField(max_length=150)
    auteur = models.CharField(max_length=150, default="Système")
    action = models.CharField(
        max_length=20,
        choices=ActionHistoriqueUtilisateur.choices,
        db_index=True,
    )
    changements = models.JSONField(default=dict, blank=True)
    date_modification = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "historique_utilisateur"
        ordering = ["-date_modification", "-id"]
        verbose_name = "Historique d'utilisateur"
        verbose_name_plural = "Historiques des utilisateurs"

    def __str__(self):
        return f"{self.nom_utilisateur} - {self.get_action_display()}"

    @classmethod
    def enregistrer(cls, utilisateur, action, auteur=None, changements=None):
        changements = changements or {}
        if action == ActionHistoriqueUtilisateur.MODIFICATION and not changements:
            return None
        nom_auteur = "Système"
        if auteur and getattr(auteur, "is_authenticated", False):
            nom_auteur = auteur.get_full_name() or auteur.username
        return cls.objects.create(
            utilisateur=utilisateur if action != ActionHistoriqueUtilisateur.SUPPRESSION else None,
            nom_utilisateur=utilisateur.username,
            auteur=nom_auteur,
            action=action,
            changements=changements,
        )


class StatutEvenementSecurite(models.TextChoices):
    NORMAL = "normal", "Connexion normale"
    EN_ATTENTE_FACEID = "en_attente_faceid", "En attente Face ID"
    VALIDEE_FACEID = "validee_faceid", "Validée par Face ID"
    AUTORISEE_ADMIN = "autorisee_admin", "Autorisée par l'administrateur"
    REFUSEE_FACEID = "refusee_faceid", "Refusée (Face ID échoué)"
    REFUSEE_SANS_FACEID = "refusee_sans_faceid", "Refusée (Face ID non configuré)"
    APPAREIL_BLOQUE = "appareil_bloque", "Appareil bloqué"
    EXPIREE = "expiree", "Expirée"


class EvenementSecurite(models.Model):
    utilisateur = models.ForeignKey(
        Utilisateur,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="evenements_securite",
    )
    nom_utilisateur = models.CharField(max_length=150)
    statut = models.CharField(
        max_length=30,
        choices=StatutEvenementSecurite.choices,
        db_index=True,
    )
    score = models.FloatField(null=True, blank=True)
    seuil = models.FloatField(null=True, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True)
    navigateur = models.CharField(max_length=50, blank=True)
    os = models.CharField(max_length=50, blank=True)
    appareil = models.CharField(max_length=50, blank=True)
    pays = models.CharField(max_length=100, blank=True)
    emplacement = models.CharField(max_length=100, blank=True)
    details_features = models.JSONField(default=dict, blank=True)
    date_evenement = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "evenement_securite"
        ordering = ["-date_evenement", "-id"]
        verbose_name = "Événement de sécurité"
        verbose_name_plural = "Événements de sécurité"

    def __str__(self):
        return f"{self.nom_utilisateur} — {self.get_statut_display()}"


class AppareilBloque(models.Model):
    ip_hash = models.CharField(max_length=64, blank=True, db_index=True)
    navigateur = models.CharField(max_length=50, blank=True)
    os = models.CharField(max_length=50, blank=True)
    appareil = models.CharField(max_length=50, blank=True)
    date_blocage = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "appareil_bloque"
        unique_together = ("ip_hash", "navigateur", "os", "appareil")

    def __str__(self):
        return f"{self.appareil} · {self.navigateur} ({self.os})"
