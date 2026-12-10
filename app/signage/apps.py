from django.apps import AppConfig


class SignageConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "signage"
    verbose_name = "Narrowcasting"

    def ready(self):
        from . import checks  # noqa: F401  waarschuwingen bij een onveilige installatie
