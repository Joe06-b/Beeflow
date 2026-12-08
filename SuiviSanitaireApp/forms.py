from django import forms
from django.utils.translation import gettext_lazy as _

from rucheapp.models import Ruche

from .maladies import nom_canonique, noms_maladies
from .models import EtatSante, NiveauRisque, SuiviSanitaire


class SuiviSanitaireForm(forms.ModelForm):
    """Formulaire d'ajout / modification d'un suivi sanitaire.
    Les règles de SuiviSanitaire.clean() sont appliquées automatiquement."""

    class Meta:
        model = SuiviSanitaire
        fields = [
            "ruche",
            "date_suivi",
            "etat_sante",
            "maladie_detectee",
            "symptomes",
            "observation",
            "type_traitement",
            "dose",
            "date_traitement",
            "date_prochain_controle",
            "niveau_risque",
        ]
        widgets = {
            "date_suivi": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "date_traitement": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "date_prochain_controle": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "symptomes": forms.Textarea(attrs={"rows": 3, "placeholder": _("Ex : abeilles traînantes, ailes déformées...")}),
            "observation": forms.Textarea(attrs={"rows": 3, "placeholder": _("Remarques de l'apiculteur")}),
            "maladie_detectee": forms.TextInput(attrs={"placeholder": _("Ex : Varroase, Loque américaine...")}),
            "type_traitement": forms.TextInput(attrs={"placeholder": _("Ex : Acide oxalique")}),
            "dose": forms.TextInput(attrs={"placeholder": _("Ex : 5 ml / cadre")}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = "bf-select" if isinstance(field.widget, forms.Select) else "bf-input"
            field.widget.attrs["class"] = css
        # Liste déroulante alimentée par les vraies ruches (app rucheapp), triées par code
        self.fields["ruche"].queryset = Ruche.objects.order_by("code_ruche")
        self.fields["ruche"].empty_label = _("Choisir une ruche")
        # Suggestions de l'atlas des maladies dans le champ libre (liste <datalist>)
        self.fields["maladie_detectee"].widget.attrs["list"] = "maladies-connues"
        self.fields["maladie_detectee"].widget.attrs["autocomplete"] = "off"
        self.maladies_connues = noms_maladies()
        # En anglais ou en arabe, le nom choisi dans la liste est affiché traduit
        if self.instance.pk and self.instance.maladie_detectee and not self.is_bound:
            from .maladies import nom_affiche
            self.initial["maladie_detectee"] = nom_affiche(self.instance.maladie_detectee)

    def clean_maladie_detectee(self):
        """Un nom de l'atlas saisi en anglais ou en arabe est enregistré sous son nom français,
        pour que les statistiques et l'atlas reconnaissent la maladie quelle que soit la langue."""
        return nom_canonique((self.cleaned_data.get("maladie_detectee") or "").strip())


class RechercheSuiviForm(forms.Form):
    """Formulaire GET de recherche / filtre / tri."""

    TRI_CHOICES = [
        ("date_desc", _("Tri : plus récents")),
        ("date_asc", _("Tri : plus anciens")),
        ("ruche", _("Tri : par ruche")),
        ("etat", _("Tri : critiques")),
        ("risque", _("Tri : risque élevé")),
        ("controle", _("Tri : prochain contrôle")),
    ]

    q = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={"placeholder": _("Rechercher une maladie, un traitement, une ruche…"), "aria-label": _("Rechercher"), "class": "bf-input"}),
    )
    ruche = forms.ModelChoiceField(
        required=False,
        queryset=Ruche.objects.order_by("code_ruche"),
        empty_label=_("Toutes les ruches"),
        widget=forms.Select(attrs={"class": "bf-select"}),
    )
    etat_sante = forms.ChoiceField(
        required=False,
        choices=[("", _("Tous les états"))] + EtatSante.choices,
        widget=forms.Select(attrs={"class": "bf-select"}),
    )
    niveau_risque = forms.ChoiceField(
        required=False,
        choices=[("", _("Tous les risques"))] + NiveauRisque.choices,
        widget=forms.Select(attrs={"class": "bf-select"}),
    )
    tri = forms.ChoiceField(
        required=False, choices=TRI_CHOICES,
        widget=forms.Select(attrs={"class": "bf-select"}),
    )

# ---------------------------------------------------------------------------
# MÉTIER IA : formulaire du diagnostic (photo + symptômes)
# ---------------------------------------------------------------------------
from .ia.catalogue import SYMPTOMES  # noqa: E402

TAILLE_MAX_PHOTO = 8 * 1024 * 1024    # 8 Mo


class DiagnosticIAForm(forms.Form):
    ruche = forms.ModelChoiceField(queryset=Ruche.objects.none(), label=_("Ruche"), empty_label=_("Choisir une ruche"))
    photo = forms.ImageField(
        required=False, label=_("Photo d'une abeille"),
        help_text=_("Photo rapprochée et nette d'une seule abeille (JPG ou PNG, 8 Mo maximum)."),
        widget=forms.ClearableFileInput(attrs={"accept": "image/*", "capture": "environment"}),
    )
    symptomes = forms.MultipleChoiceField(
        required=False, label=_("Symptômes observés"), choices=[(code, _(label)) for code, label, _aide in SYMPTOMES],
        widget=forms.CheckboxSelectMultiple,
    )
    observation = forms.CharField(
        required=False, label=_("Observation"), max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": _("Remarques libres (non utilisées par l'IA, reprises dans le suivi)")}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ruche"].queryset = Ruche.objects.order_by("code_ruche")
        self.fields["ruche"].widget.attrs["class"] = "bf-select"
        self.fields["observation"].widget.attrs["class"] = "bf-input"
        self.aides = {code: _(aide) for code, _label, aide in SYMPTOMES}

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and photo.size > TAILLE_MAX_PHOTO:
            raise forms.ValidationError(_("La photo dépasse 8 Mo."))
        return photo
