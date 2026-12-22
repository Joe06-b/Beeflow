from django.contrib import admin, messages
from django.contrib.admin.actions import delete_selected as django_delete_selected
from django.contrib.admin.utils import unquote
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.urls import reverse

from .models import (
    AnomalieEnvironnementale,
    ClimatReference,
    ComparaisonZones,
    DecisionAnomalie,
    Environnement,
    EvaluationZone,
    ExecutionDetection,
    JournalModeleIA,
    ModeleIA,
    ReleveZone,
    SerieClimatique,
)
from .services import ruches_par_zone


MESSAGE_ZONE_AVEC_RUCHES = (
    "Suppression impossible : cette zone contient encore des ruches rattachées. "
    "Supprimez ou rattachez d'abord ces ruches avant de supprimer la zone."
)
MESSAGE_VERIFICATION_IMPOSSIBLE = (
    "Suppression impossible : nous n'avons pas pu vérifier les ruches "
    "rattachées à cette zone. Veuillez réessayer ultérieurement."
)


def _zones_libres(zones):
    """
    Vérification côté serveur, au moment de la requête.
    Retourne (pks des zones sans ruche, zones avec ruches, verifiable).
    """
    zones = list(zones)
    ruches, verifiable = ruches_par_zone([z.pk for z in zones])
    libres = [z.pk for z in zones if not ruches.get(z.pk)]
    bloquees = [z for z in zones if ruches.get(z.pk)]
    return libres, bloquees, verifiable


@admin.action(
    permissions=["delete"],
    description="Supprimer les zones sélectionnées (sans ruche rattachée)",
)
def supprimer_zones_sans_ruche(modeladmin, request, queryset):
    """
    Remplace l'action « delete_selected » de Django (même nom, car la page de
    confirmation de Django renvoie toujours action=delete_selected).
    La vérification est refaite à l'affichage de la confirmation ET à sa
    validation : seules les zones sans ruche sont transmises à Django.
    """
    libres, bloquees, verifiable = _zones_libres(queryset)

    if not verifiable:
        modeladmin.message_user(request, MESSAGE_VERIFICATION_IMPOSSIBLE, messages.ERROR)
        return None

    if bloquees:
        modeladmin.message_user(request, MESSAGE_ZONE_AVEC_RUCHES, messages.ERROR)
        modeladmin.message_user(
            request,
            "Zone(s) conservée(s) : "
            + ", ".join(f"#{z.idZone} {z.nomZone}" for z in bloquees)
            + ".",
            messages.WARNING,
        )

    if not libres:
        return None

    return django_delete_selected(
        modeladmin, request, queryset.model.objects.filter(pk__in=libres)
    )


@admin.register(Environnement)
class EnvironnementAdmin(admin.ModelAdmin):
    list_display = (
        "idZone",
        "nomZone",
        "typeVegetation",
        "surface",
        "temperature",
        "humidite",
        "vitesseVent",
        "niveauFloraison",
        "dateMesure",
        "niveauRisque",
    )
    list_filter = ("typeVegetation", "niveauFloraison", "niveauRisque")
    search_fields = ("nomZone",)
    ordering = ("-dateMesure", "-idZone")

    # ------------------------------------------------------------------
    # Protection des suppressions : une zone avec des ruches rattachées
    # (rucheapp.Ruche.idZone) ne peut pas être supprimée. Si la présence de
    # ruches ne peut pas être vérifiée, la suppression est refusée.
    # Ruche.idZone est une clé étrangère avec on_delete=PROTECT : Django
    # bloque aussi la suppression d'une zone qui a des ruches, même si une
    # ruche est rattachée entre la vérification et la suppression. Cette
    # vérification préalable reste utile pour afficher un message clair.
    # ------------------------------------------------------------------

    def get_actions(self, request):
        actions = super().get_actions(request)
        if "delete_selected" in actions:
            actions["delete_selected"] = (
                supprimer_zones_sans_ruche,
                "delete_selected",
                supprimer_zones_sans_ruche.short_description,
            )
        return actions

    def delete_view(self, request, object_id, extra_context=None):
        """Suppression individuelle : vérifiée à l'affichage (GET) et à la validation (POST)."""
        zone = self.get_object(request, unquote(object_id))
        if zone is not None:
            _, bloquees, verifiable = _zones_libres([zone])
            if not verifiable or bloquees:
                self.message_user(
                    request,
                    MESSAGE_VERIFICATION_IMPOSSIBLE if not verifiable else MESSAGE_ZONE_AVEC_RUCHES,
                    messages.ERROR,
                )
                opts = self.model._meta
                return HttpResponseRedirect(
                    reverse(
                        f"admin:{opts.app_label}_{opts.model_name}_change",
                        args=[zone.pk],
                        current_app=self.admin_site.name,
                    )
                )
        return super().delete_view(request, object_id, extra_context)

    def get_deleted_objects(self, objs, request):
        """US 5.11 : l'historique des relevés (ReleveZone, consultation seule
        dans l'administration) part avec sa zone ; il ne doit pas bloquer une
        suppression autorisée par l'US 5.10. Les autres données IA restent
        protégées comme avant."""
        supprimes, compte, permissions, proteges = super().get_deleted_objects(objs, request)
        permissions = set(permissions) - {ReleveZone._meta.verbose_name}
        return supprimes, compte, permissions, proteges

    def delete_model(self, request, obj):
        """Dernier contrôle juste avant la suppression individuelle."""
        _, bloquees, verifiable = _zones_libres([obj])
        if not verifiable or bloquees:
            raise PermissionDenied(
                MESSAGE_VERIFICATION_IMPOSSIBLE if not verifiable else MESSAGE_ZONE_AVEC_RUCHES
            )
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        """Dernier contrôle juste avant la suppression multiple : seules les zones libres partent."""
        libres, _, verifiable = _zones_libres(queryset)
        if not verifiable:
            raise PermissionDenied(MESSAGE_VERIFICATION_IMPOSSIBLE)
        super().delete_queryset(request, queryset.filter(pk__in=libres))


# ---------------------------------------------------------------------------
# Données IA (US 5.10 / 5.11) : consultation seule dans l'administration.
# Aucun ajout, aucune modification, aucune suppression : les snapshots, les
# comparaisons et les modèles sont produits et protégés par l'application.
# Les colonnes binaires (snapshot ERA5, fichier joblib) ne sont pas affichées.
# ---------------------------------------------------------------------------

class LectureSeuleAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ClimatReference)
class ClimatReferenceAdmin(LectureSeuleAdmin):
    list_display = ("source", "latitude_grille", "longitude_grille",
                    "periode_debut", "periode_fin", "active", "cree_le")
    list_filter = ("source", "active")


@admin.register(ModeleIA)
class ModeleIAAdmin(LectureSeuleAdmin):
    list_display = ("type", "cle_cellule", "version", "decision", "actif",
                    "nb_exemples", "taille_octets", "cree_le")
    list_filter = ("type", "decision", "actif")
    exclude = ("jeu_donnees_binaire", "fichier")


@admin.register(ComparaisonZones)
class ComparaisonZonesAdmin(LectureSeuleAdmin):
    list_display = ("zone_a_nom", "zone_b_nom", "choix", "est_controle",
                    "juge", "cree_le")
    list_filter = ("est_controle", "choix")


@admin.register(EvaluationZone)
class EvaluationZoneAdmin(LectureSeuleAdmin):
    list_display = ("zone", "score", "classe", "fiabilite", "ponderation",
                    "calculee_le")
    list_filter = ("classe", "ponderation")


@admin.register(AnomalieEnvironnementale)
class AnomalieEnvironnementaleAdmin(LectureSeuleAdmin):
    list_display = ("zone", "famille", "type_donnees", "mesure", "gravite",
                    "statut", "moment_concerne", "donnee_de_test")
    list_filter = ("famille", "type_donnees", "gravite", "statut", "donnee_de_test")


# --- US 5.11 : consultables, jamais modifiables depuis l'administration ---

@admin.register(SerieClimatique)
class SerieClimatiqueAdmin(LectureSeuleAdmin):
    list_display = ("cle_cellule", "nature", "source_principale", "periode_debut",
                    "periode_fin", "nb_jours", "importee_le")
    list_filter = ("nature", "source_principale")
    exclude = ("donnees",)


@admin.register(ExecutionDetection)
class ExecutionDetectionAdmin(LectureSeuleAdmin):
    list_display = ("type", "etat", "cle_cellule", "periode_debut", "periode_fin",
                    "lancee_le", "lancee_par", "donnee_de_test")
    list_filter = ("type", "etat", "donnee_de_test")


@admin.register(DecisionAnomalie)
class DecisionAnomalieAdmin(LectureSeuleAdmin):
    list_display = ("anomalie", "ancien_statut", "nouveau_statut", "auteur", "decidee_le")
    list_filter = ("nouveau_statut",)


@admin.register(JournalModeleIA)
class JournalModeleIAAdmin(LectureSeuleAdmin):
    list_display = ("modele", "action", "auteur", "cree_le")
    list_filter = ("action",)


@admin.register(ReleveZone)
class ReleveZoneAdmin(LectureSeuleAdmin):
    list_display = ("zone", "origine", "dateMesure", "temperature", "humidite",
                    "precipitation", "vitesseVent", "enregistre_le")
    list_filter = ("origine",)
