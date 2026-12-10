from datetime import date

from django import forms
from django.contrib.auth import get_user_model
from environnementapp.models import Environnement

from .models import RaceAbeilles, Ruche, TypeRuche


class UtilisateurRucheChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, utilisateur):
        nom = utilisateur.get_full_name().strip() or utilisateur.username
        role = utilisateur.get_role_display()
        return f"ID {utilisateur.pk} — {nom} — {role}"


class ZoneRucheChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, zone):
        return f"ID {zone.pk} — {zone.nomZone}"


class RucheForm(forms.ModelForm):
    type_ruche = forms.ChoiceField(
        choices=TypeRuche.choices,
        label="Type de ruche",
        widget=forms.Select(attrs={"class": "bf-select"}),
    )
    race_abeilles = forms.ChoiceField(
        choices=RaceAbeilles.choices,
        label="Race des abeilles",
        widget=forms.Select(attrs={"class": "bf-select"}),
    )
    user = UtilisateurRucheChoiceField(
        queryset=get_user_model().objects.order_by("id"),
        required=False,
        empty_label="Aucun utilisateur (optionnel)",
        label="Utilisateur",
        help_text="Sélectionnez un utilisateur existant ou laissez ce choix vide.",
        widget=forms.Select(attrs={"class": "bf-select"}),
    )
    idZone = ZoneRucheChoiceField(
        queryset=Environnement.objects.order_by("idZone"),
        required=False,
        empty_label="Aucune zone (optionnel)",
        label="IdZone",
        help_text="Sélectionnez une zone existante du module Environnement.",
        widget=forms.Select(attrs={"class": "bf-select"}),
    )

    class Meta:
        model = Ruche
        fields = [
            "code_ruche",
            "type_ruche",
            "race_abeilles",
            "date_installation",
            "presence_reine",
            "nombre_abeilles",
            "etat_predit",
            "user",
            "idZone",
        ]
        widgets = {
            "code_ruche": forms.TextInput(
                attrs={"class": "bf-input", "placeholder": "Ex. R-001", "autocomplete": "off"}
            ),
            "date_installation": forms.DateInput(
                attrs={"class": "bf-input", "type": "date"},
                format="%Y-%m-%d",
            ),
            "presence_reine": forms.CheckboxInput(attrs={"class": "rch-checkbox"}),
            "nombre_abeilles": forms.NumberInput(
                attrs={"class": "bf-input", "min": 1, "max": 100_000, "step": 1}
            ),
            "etat_predit": forms.Select(attrs={"class": "bf-select"}),
        }
        help_texts = {
            "code_ruche": "Code unique : lettres, chiffres et tirets uniquement.",
            "type_ruche": "Sélectionnez le modèle de la ruche.",
            "race_abeilles": "Sélectionnez la race principale de la colonie.",
            "date_installation": "La date ne peut pas être postérieure à aujourd'hui.",
            "presence_reine": "Décochez cette case si aucune reine n'est présente.",
            "nombre_abeilles": (
                "Estimez le nombre total d'abeilles, pas le nombre de cadres "
                "(entre 1 et 100 000)."
            ),
            "etat_predit": "État courant ou résultat du modèle de prédiction.",
        }
        labels = {
            "nombre_abeilles": "Population estimée d'abeilles",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        population = self.fields["nombre_abeilles"]
        population.min_value = 1
        population.max_value = 100_000
        population.widget.attrs.update({"min": 1, "max": 100_000})
        if "user" in self.fields:
            self.fields["user"].queryset = get_user_model().objects.order_by("id")
        self.fields["idZone"].queryset = Environnement.objects.order_by("idZone")
        if self.instance and self.instance.pk:
            self.fields["code_ruche"].disabled = True
            self.fields["code_ruche"].help_text = (
                "Le code identifie définitivement la ruche et ne peut pas être modifié."
            )

        # Préserver les anciennes valeurs libres lors de la modification d'une
        # ruche créée avant l'ajout des listes déroulantes.
        for nom_champ in ("type_ruche", "race_abeilles"):
            valeur = getattr(self.instance, nom_champ, "") if self.instance else ""
            valeurs_connues = {choix[0] for choix in self.fields[nom_champ].choices}
            if valeur and valeur not in valeurs_connues:
                self.fields[nom_champ].choices = [
                    (valeur, f"{valeur} (valeur existante)"),
                    *self.fields[nom_champ].choices,
                ]

    def clean_code_ruche(self):
        return self.cleaned_data["code_ruche"].strip().upper()

    def clean_type_ruche(self):
        return self.cleaned_data["type_ruche"].strip()

    def clean_race_abeilles(self):
        return self.cleaned_data["race_abeilles"].strip()


class RucheFrontForm(RucheForm):
    """Formulaire apiculteur : le propriétaire est imposé par la vue."""

    user = None

    class Meta(RucheForm.Meta):
        fields = [champ for champ in RucheForm.Meta.fields if champ != "user"]


class PredictionRucheForm(forms.Form):
    type_ruche = forms.ChoiceField(
        choices=TypeRuche.choices,
        label="Type de ruche",
        widget=forms.Select(attrs={"class": "bf-select"}),
    )
    race_abeilles = forms.ChoiceField(
        choices=RaceAbeilles.choices,
        label="Race des abeilles",
        widget=forms.Select(attrs={"class": "bf-select"}),
    )
    date_installation = forms.DateField(
        label="Date d'installation",
        widget=forms.DateInput(attrs={"class": "bf-input", "type": "date"}),
        help_text="Cette date permet de calculer automatiquement l'ancienneté de la ruche.",
    )
    presence_reine = forms.BooleanField(
        required=False,
        initial=True,
        label="Présence de la reine",
        widget=forms.CheckboxInput(attrs={"class": "rch-checkbox"}),
    )
    nombre_abeilles = forms.IntegerField(
        min_value=1,
        max_value=100_000,
        label="Population estimée d'abeilles",
        widget=forms.NumberInput(
            attrs={"class": "bf-input", "min": 1, "max": 100_000, "step": 1}
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["date_installation"].widget.attrs["max"] = date.today().isoformat()

    def clean_date_installation(self):
        valeur = self.cleaned_data["date_installation"]
        if valeur > date.today():
            raise forms.ValidationError("La date d'installation ne peut pas être dans le futur.")
        return valeur
