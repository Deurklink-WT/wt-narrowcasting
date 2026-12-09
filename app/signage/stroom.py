"""Schermen automatisch aan- en uitzetten: uit als er niets gepland staat, aan vlak voor het volgende item."""
from datetime import timedelta

from django.utils import timezone

from . import mdc
from .models import Screen
from .views import items_for_screen

# Zoveel eerder aan, zodat het scherm opgestart en de pagina geladen is als het item begint.
VOORLOOP = timedelta(minutes=3)


def gewenst(screen, nu=None):
    """'aan' als er nu (of binnen de voorloop) iets voor dit scherm gepland staat, anders 'uit'."""
    nu = nu or timezone.now()
    if not screen.is_active:
        return "uit"
    items = items_for_screen(screen)
    if any(i.plays_at(nu) or i.plays_at(nu + VOORLOOP) for i in items):
        return "aan"
    return "uit"


def ronde(log=print):
    """Eén keer alle schermen met 'automatisch aan/uit' langs. Stuurt alleen iets als de stand verandert."""
    nu = timezone.now()
    for screen in Screen.objects.filter(auto_power=True).exclude(ip_address=None):
        stand = gewenst(screen, nu)
        if stand == screen.power_state:
            continue
        try:
            mdc.power(screen.ip_address, stand, pin=screen.mdc_pin, display_id=screen.mdc_id)
        except mdc.MDCError as exc:
            note = f"{timezone.localtime(nu):%d-%m %H:%M} {stand}zetten mislukt: {exc}"
            Screen.objects.filter(pk=screen.pk).update(power_note=note[:255])
            log(f"{screen.name}: {note}")
            continue  # volgende ronde opnieuw proberen
        note = f"{timezone.localtime(nu):%d-%m %H:%M} automatisch {stand}gezet"
        Screen.objects.filter(pk=screen.pk).update(power_state=stand, power_note=note)
        log(f"{screen.name}: {note}")
