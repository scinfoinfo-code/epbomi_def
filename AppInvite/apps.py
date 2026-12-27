from django.apps import AppConfig


class AppinviteConfig(AppConfig):
    name = 'AppInvite'
    verbose_name = "Gestion des invités"

    def ready(self):
        from .images import brancher_signaux
        brancher_signaux(self)
        from .securite import brancher_validateurs
        brancher_validateurs(self)
