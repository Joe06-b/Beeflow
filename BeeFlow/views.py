from django.views.generic import TemplateView
from django.utils.decorators import method_decorator
from UtilisateursApp.mixins import UtilisateurMetierRequisMixin,AdminRequisMixin
from SuiviSanitaireApp.preferences import avec_langue


class EspaceView(TemplateView):
    template_name = 'frontoffice/espace.html'

@method_decorator(avec_langue, name="dispatch")
class DashboardView(TemplateView):
    template_name = 'backoffice/dashboard.html'

    extra_context = {
        'page_title': 'Tableau de bord',
        'active_page': 'dashboard'
    }
