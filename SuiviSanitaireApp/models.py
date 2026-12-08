from datetime import date

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _


class EtatSante(models.TextChoices):
    """<<enumeration>> EtatSante"""
    BON = "Bon", _("Bon")
    MOYEN = "Moyen", _("Moyen")
    CRITIQUE = "Critique", _("Critique")


class NiveauRisque(models.TextChoices):
    """<<enumeration>> NiveauRisque"""
    FAIBLE = "Faible", _("Faible")
    MOYEN = "Moyen", _("Moyen")
    ELEVE = "Eleve", _("Élevé")


class SuiviSanitaire(models.Model):
    # - id_suivi : int
    id_suivi = models.AutoField(primary_key=True)

    # - ruche : association "Avoir" : 1 Ruche  ---  0..* SuiviSanitaire
    # Clé étrangère vers la Ruche de rucheapp. La colonne en base reste "id_ruche"
    # (même nom que dans le diagramme de classes). Supprimer une ruche supprime ses suivis.
    ruche = models.ForeignKey(
        "rucheapp.Ruche",
        on_delete=models.CASCADE,
        related_name="suivis",
        db_column="id_ruche",
        verbose_name=_("Ruche"),
    )

    # - date_suivi : Date
    date_suivi = models.DateField(default=date.today, verbose_name=_("Date du suivi"))

    # - etat_sante : EtatSante
    etat_sante = models.CharField(
        max_length=10,
        choices=EtatSante.choices,
        default=EtatSante.BON,
        verbose_name=_("État de santé"),
    )

    # - maladie_detectee : String
    maladie_detectee = models.CharField(
        max_length=150, blank=True, verbose_name=_("Maladie détectée")
    )

    # - symptomes : String
    symptomes = models.TextField(blank=True, verbose_name=_("Symptômes"))

    # - observation : String
    observation = models.TextField(blank=True, verbose_name=_("Observation"))

    # - type_traitement : String
    type_traitement = models.CharField(
        max_length=150, blank=True, verbose_name=_("Type de traitement")
    )

    # - dose : String
    dose = models.CharField(max_length=100, blank=True, verbose_name=_("Dose"))

    # - date_traitement : Date
    date_traitement = models.DateField(
        null=True, blank=True, verbose_name=_("Date du traitement")
    )

    # - date_prochain_controle : Date
    date_prochain_controle = models.DateField(
        null=True, blank=True, verbose_name=_("Date du prochain contrôle")
    )

    # - niveau_risque : NiveauRisque
    niveau_risque = models.CharField(
        max_length=10,
        choices=NiveauRisque.choices,
        default=NiveauRisque.FAIBLE,
        verbose_name=_("Niveau de risque"),
    )

    class Meta:
        db_table = "suivi_sanitaire"
        verbose_name = _("Suivi sanitaire")
        verbose_name_plural = _("Suivis sanitaires")
        ordering = ["-date_suivi", "-id_suivi"]

    def __str__(self):
        return f"Suivi #{self.id_suivi} – Ruche {self.ruche} – {self.date_suivi}"

    # ---------- Règles de validation (appelées par les formulaires / full_clean) ----------
    def clean(self):
        errors = {}

        if self.date_suivi and self.date_suivi > date.today():
            errors["date_suivi"] = _("La date du suivi ne peut pas être dans le futur.")

        if self.date_traitement and self.date_suivi and self.date_traitement < self.date_suivi:
            errors["date_traitement"] = _("La date du traitement doit être postérieure ou égale à la date du suivi.")

        if self.date_prochain_controle and self.date_suivi and self.date_prochain_controle <= self.date_suivi:
            errors["date_prochain_controle"] = _("Le prochain contrôle doit être après la date du suivi.")

        # Un traitement saisi doit avoir une dose et une date
        if self.type_traitement and not self.dose:
            errors["dose"] = _("Indiquez la dose du traitement.")
        if self.type_traitement and not self.date_traitement:
            errors["date_traitement"] = _("Indiquez la date du traitement.")

        # Une ruche en état critique ne peut pas être classée à risque faible
        if self.etat_sante == EtatSante.CRITIQUE and self.niveau_risque == NiveauRisque.FAIBLE:
            errors["niveau_risque"] = _("Un état critique ne peut pas avoir un risque faible.")

        if errors:
            raise ValidationError(errors)

    # ---------- Propriétés utiles pour consulterAlertes() ----------
    @property
    def est_critique(self):
        return self.etat_sante == EtatSante.CRITIQUE or self.niveau_risque == NiveauRisque.ELEVE

    @property
    def est_remplace(self):
        """Vrai si un suivi PLUS RÉCENT existe pour la même ruche.
        Dans ce cas, le contrôle prévu par ce suivi a déjà été fait : il ne doit plus créer d'alerte.
        (Dans les listes, la valeur est calculée d'avance en une seule requête par services.avec_remplace().)"""
        if getattr(self, "_remplace", None) is None and getattr(self, "remplace", None) is not None:
            self._remplace = self.remplace           # valeur annotée par services.avec_remplace()
        if getattr(self, "_remplace", None) is None:
            self._remplace = (
                SuiviSanitaire.objects.filter(ruche_id=self.ruche_id)
                .filter(models.Q(date_suivi__gt=self.date_suivi)
                        | models.Q(date_suivi=self.date_suivi, id_suivi__gt=self.id_suivi))
                .exists()
            )
        return self._remplace

    @property
    def controle_en_retard(self):
        return bool(self.date_prochain_controle and self.date_prochain_controle < date.today()
                    and not self.est_remplace)

    @property
    def jours_avant_controle(self):
        if not self.date_prochain_controle:
            return None
        return (self.date_prochain_controle - date.today()).days

    @property
    def jours_de_retard(self):
        if not self.controle_en_retard:
            return 0
        return (date.today() - self.date_prochain_controle).days

    @property
    def est_en_alerte(self):
        # Seul le DERNIER suivi d'une ruche compte : un ancien suivi critique déjà suivi d'un autre n'alerte plus
        return (self.est_critique and not self.est_remplace) or self.controle_en_retard


# ===========================================================================
# MÉTIER IA : analyse d'une ruche (photo + symptômes) -> maladie probable + niveau de risque
# Une analyse peut être liée ensuite au suivi que l'apiculteur enregistre : la maladie et le
# risque qu'il VALIDE dans ce suivi servent d'étiquettes réelles pour ré-entraîner le modèle 2.
# ===========================================================================
class StatutPhoto(models.TextChoices):
    ABSENTE = "absente", _("Pas de photo")
    ANALYSEE = "analysee", _("Photo analysée")
    INCERTAINE = "incertaine", _("Résultat incertain")
    NON_EXPLOITABLE = "non_exploitable", _("Photo inexploitable")
    MODELE_ABSENT = "modele_absent", _("Modèle photo non installé")


class AnalyseIA(models.Model):
    id_analyse = models.AutoField(primary_key=True)
    ruche = models.ForeignKey("rucheapp.Ruche", on_delete=models.CASCADE, related_name="analyses_ia", verbose_name=_("Ruche"))
    suivi = models.ForeignKey(SuiviSanitaire, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name="analyses_ia", verbose_name=_("Suivi créé à partir de l'analyse"))
    date_analyse = models.DateTimeField(auto_now_add=True, verbose_name=_("Date de l'analyse"))

    # Modèle 1 : photo
    photo = models.ImageField(upload_to="suivi_sanitaire/analyses/%Y/%m/", blank=True, verbose_name=_("Photo d'abeille"))
    carte_zones = models.ImageField(upload_to="suivi_sanitaire/analyses/%Y/%m/", blank=True,
                                    verbose_name=_("Zones qui ont influencé la décision"))
    statut_photo = models.CharField(max_length=20, choices=StatutPhoto.choices, default=StatutPhoto.ABSENTE)
    proba_varroa = models.FloatField(null=True, blank=True, verbose_name=_("Probabilité de varroa"))

    # Entrées du modèle 2
    symptomes = models.JSONField(default=list, blank=True, verbose_name=_("Symptômes cochés"))
    observation = models.TextField(blank=True, verbose_name=_("Observation"))
    caracteristiques = models.JSONField(default=dict, blank=True, verbose_name=_("Valeurs envoyées au modèle"))

    # Sorties du modèle 2
    maladie_predite = models.CharField(max_length=40, blank=True, verbose_name=_("Maladie probable"))
    probas_maladies = models.JSONField(default=dict, blank=True)
    risque_predit = models.CharField(max_length=10, choices=NiveauRisque.choices, blank=True, verbose_name=_("Risque prédit"))
    probas_risque = models.JSONField(default=dict, blank=True)
    explication = models.JSONField(default=dict, blank=True)
    versions = models.JSONField(default=dict, blank=True, verbose_name=_("Versions des modèles"))

    class Meta:
        db_table = "analyse_ia"
        verbose_name = _("Analyse IA")
        verbose_name_plural = _("Analyses IA")
        ordering = ["-date_analyse", "-id_analyse"]

    def __str__(self):
        return f"Analyse IA #{self.id_analyse} – Ruche {self.ruche} – {self.date_analyse:%d/%m/%Y}"

    @property
    def photo_utilisee(self):
        return self.statut_photo in (StatutPhoto.ANALYSEE, StatutPhoto.INCERTAINE)

    @property
    def maladie_predite_nom(self):
        from .maladies import fiche_par_slug

        fiche = fiche_par_slug(self.maladie_predite)
        return fiche["nom"] if fiche else _("Aucune maladie")

    @property
    def top3(self):
        return list(self.probas_maladies.items())[:3]

    @property
    def confiance_maladie(self):
        return self.probas_maladies.get(self.maladie_predite, 0.0)

    @property
    def confiance_risque(self):
        return self.probas_risque.get(self.risque_predit, 0.0)
