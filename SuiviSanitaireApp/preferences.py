"""
Préférences d'affichage du module Suivi sanitaire : LANGUE (fr / en / ar) et THÈME (clair / sombre).

Langue
    Le choix est gardé dans le cookie « ss_langue ». Chaque vue du module est enveloppée par
    avec_langue() (voir urls.py et urls_backoffice.py) : la traduction Django est activée pour la
    durée de la vue, puis rendue à la langue du projet. Aucun réglage commun n'est modifié
    (ni settings.py, ni middleware) : les autres modules de l'équipe ne sont pas concernés.
    Les traductions sont dans SuiviSanitaireApp/locale/<langue>/LC_MESSAGES/django.po (+ .mo compilé).

Thème
    Entièrement côté navigateur (localStorage « ss_theme ») : voir static/js/ss_preferences.js
    et static/css/ss_preferences.css.
"""
from functools import wraps

from django.http import HttpResponseRedirect
from django.utils import translation
from django.utils.http import url_has_allowed_host_and_scheme

COOKIE_LANGUE = "ss_langue"
LANGUES = [
    ("fr", "Français", "FR"),
    ("en", "English", "EN"),
    ("ar", "العربية", "ع"),
]
CODES = {code for code, _, _ in LANGUES}
LANGUE_DEFAUT = "fr"


def langue_de(request):
    code = request.COOKIES.get(COOKIE_LANGUE, LANGUE_DEFAUT)
    return code if code in CODES else LANGUE_DEFAUT


def avec_langue(vue):
    """Exécute la vue (et le rendu de son gabarit) dans la langue choisie par l'utilisateur."""
    @wraps(vue)
    def enveloppe(request, *args, **kwargs):
        langue = langue_de(request)
        with translation.override(langue):
            request.LANGUAGE_CODE = langue
            reponse = vue(request, *args, **kwargs)
            if hasattr(reponse, "render") and not getattr(reponse, "is_rendered", True):
                reponse.render()
        return reponse
    return enveloppe


def traduire_urls(urlpatterns):
    """Applique avec_langue() à toutes les vues d'une liste de path()."""
    for motif in urlpatterns:
        motif.callback = avec_langue(motif.callback)
    return urlpatterns


def changer_langue(request):
    """GET /suivis/langue/?langue=en&suivant=/suivis/ : mémorise la langue puis revient à la page."""
    langue = request.GET.get("langue", LANGUE_DEFAUT)
    suivant = request.GET.get("suivant") or "/suivis/"
    if not url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        suivant = "/suivis/"
    reponse = HttpResponseRedirect(suivant)
    if langue in CODES:
        reponse.set_cookie(COOKIE_LANGUE, langue, max_age=365 * 24 * 3600, samesite="Lax")
    return reponse
