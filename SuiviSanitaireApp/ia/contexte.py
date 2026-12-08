"""
Construction des entrées du modèle 2 à partir de la base BeeFlow (partie qui dépend de Django).

On LIT seulement les données des autres modules (Ruche de rucheapp, Environnement de
environnementapp) : aucune écriture, aucune modification de leurs modèles.
"""
from datetime import date, timedelta

from django.db.models import Q
from django.utils.translation import gettext as _

from .catalogue import HUMIDITE_DEFAUT, TEMPERATURE_DEFAUT, force_colonie, saison


def _environnement(ruche):
    """Mesures de la zone de la ruche (ruche.idZone -> Environnement), ou None.
    Import local : le module Suivi sanitaire fonctionne même si environnementapp change."""
    if not getattr(ruche, "idZone", None):
        return None
    try:
        from environnementapp.models import Environnement

        return Environnement.objects.filter(pk=ruche.idZone).first()
    except Exception:  # noqa: BLE001  (module absent, table non migrée…)
        return None


def contexte_ruche(ruche, aujourd_hui=None, exclure_suivi=None):
    """Caractéristiques de contexte (dict) pour une ruche, à la date d'aujourd'hui.
    exclure_suivi : suivi à ignorer dans l'historique (utile pour reconstruire un exemple passé)."""
    from ..models import EtatSante, NiveauRisque, SuiviSanitaire

    aujourd_hui = aujourd_hui or date.today()
    suivis = SuiviSanitaire.objects.filter(ruche=ruche, date_suivi__lte=aujourd_hui)
    if exclure_suivi is not None:
        suivis = suivis.exclude(pk=exclure_suivi.pk)

    critiques = suivis.filter(date_suivi__gte=aujourd_hui - timedelta(days=90)).filter(
        Q(etat_sante=EtatSante.CRITIQUE) | Q(niveau_risque=NiveauRisque.ELEVE)).count()
    dernier = suivis.order_by("-date_suivi", "-id_suivi").first()
    en_retard = bool(dernier and dernier.date_prochain_controle and dernier.date_prochain_controle < aujourd_hui)
    traitement = suivis.exclude(type_traitement="").filter(
        date_traitement__gte=aujourd_hui - timedelta(days=60), date_traitement__lte=aujourd_hui).exists()

    env = _environnement(ruche)
    sin_m, cos_m = saison(aujourd_hui.month)
    age = 0.0
    if getattr(ruche, "date_installation", None):
        age = max((aujourd_hui - ruche.date_installation).days, 0) / 365.25

    return {
        "photo_dispo": 0.0,
        "proba_varroa": 0.0,
        "presence_reine": 1.0 if ruche.presence_reine else 0.0,
        "force_colonie": force_colonie(ruche.nombre_abeilles),
        "age_ruche": float(min(age, 12.0)),
        "mois_sin": sin_m,
        "mois_cos": cos_m,
        "env_dispo": 1.0 if env else 0.0,
        "temperature": float(min(max(env.temperature, -5), 45)) if env else TEMPERATURE_DEFAUT,
        "humidite": float(min(max(env.humidite, 0), 100)) if env else HUMIDITE_DEFAUT,
        "nb_critiques_90j": float(min(critiques, 5)),
        "controle_en_retard": 1.0 if en_retard else 0.0,
        "traitement_recent": 1.0 if traitement else 0.0,
    }


def resume_contexte(ruche, ctx):
    """Phrases lisibles pour l'écran de résultat (ce que l'IA a pris en compte)."""
    env = _environnement(ruche)
    lignes = [
        (_("Reine"), _("présente") if ctx["presence_reine"] else _("absente")),
        (_("Colonie"), _("%(n)s abeilles") % {"n": f"{ruche.nombre_abeilles:,}".replace(",", " ")}),
        (_("Âge de la ruche"), _("%(n)s an(s)") % {"n": f"{ctx['age_ruche']:.1f}"}),
        (_("Zone"), _("%(z)s — %(t)s °C, %(h)s %% d'humidité") % {"z": env.nomZone, "t": f"{env.temperature:.0f}", "h": f"{env.humidite:.0f}"}
         if env else _("non renseignée (valeurs moyennes utilisées)")),
        (_("Suivis critiques (90 j)"), f"{int(ctx['nb_critiques_90j'])}"),
        (_("Contrôle en retard"), _("oui") if ctx["controle_en_retard"] else _("non")),
        (_("Traitement récent (60 j)"), _("oui") if ctx["traitement_recent"] else _("non")),
    ]
    return lignes
