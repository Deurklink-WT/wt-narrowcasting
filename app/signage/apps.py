from django.apps import AppConfig


class SignageConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "signage"
    verbose_name = "Narrowcasting"

    def ready(self):
        from django.db.models.signals import post_delete

        from . import checks  # noqa: F401  waarschuwingen bij een onveilige installatie
        from .media import ruim_bestand_op
        from .models import MediaFile

        post_delete.connect(ruim_bestand_op, sender=MediaFile, dispatch_uid="signage-media-opruimen")
