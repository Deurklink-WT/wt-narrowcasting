"""Waarschuwingen bij het opstarten als de installatie onveilig is ingesteld (zie `manage.py check`)."""
from django.conf import settings
from django.core.checks import Warning, register

ONVEILIGE_SLEUTELS = {"", "verander-mij", "alleen-voor-ontwikkeling-niet-gebruiken"}


@register()
def geheime_sleutel(app_configs, **kwargs):
    if settings.DEBUG or settings.SECRET_KEY not in ONVEILIGE_SLEUTELS:
        return []
    return [Warning(
        "DJANGO_SECRET_KEY staat niet (goed) in .env. Iedereen die de standaardsleutel kent, kan inlogsessies namaken.",
        hint="Zet een lange willekeurige tekst bij DJANGO_SECRET_KEY in .env (install.sh doet dat vanzelf).",
        id="signage.W001",
    )]
