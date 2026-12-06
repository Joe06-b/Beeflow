from django.contrib import admin, messages
from django.contrib.admin.actions import delete_selected as django_delete_selected
from django.contrib.admin.utils import unquote
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.urls import reverse

from .models import Environnement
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
    # Limite : idZone n'est pas une clé étrangère ; une ruche rattachée
    # simultanément, entre la vérification et la suppression, n'est pas
    # détectable sans modifier rucheapp.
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
