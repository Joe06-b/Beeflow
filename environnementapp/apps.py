from django.apps import AppConfig


class EnvironnementappConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'environnementapp'
    verbose_name = 'Gestion des Environnements'

    def ready(self):
        # US 5.11 : historique des relevés saisis (ajout seul).
        from . import signaux  # noqa: F401
