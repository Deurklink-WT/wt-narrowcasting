"""Inloggen afremmen: na te veel verkeerde wachtwoorden even niet meer proberen.

Telt mislukte pogingen per gebruikersnaam en per IP-adres (in de cache, 15 minuten). Zo kan niemand op
het netwerk eindeloos wachtwoorden raden voor het beheer.
"""
from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.cache import cache

MAX_POGINGEN = 8
WACHTTIJD = 15 * 60  # seconden


def client_ip(request):
    """IP-adres van de bezoeker. Achter nginx staat het echte adres achteraan in X-Forwarded-For
    (nginx voegt het toe); wat ervoor staat kan de bezoeker zelf hebben meegestuurd."""
    fwd = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if fwd:
        laatste = fwd.split(",")[-1].strip()
        if laatste:
            return laatste
    return request.META.get("REMOTE_ADDR") or None


def _sleutels(request, gebruikersnaam):
    return [f"inlog-ip-{client_ip(request) or '?'}", f"inlog-naam-{(gebruikersnaam or '').strip().lower()[:150]}"]


def geblokkeerd(request, gebruikersnaam):
    return any((cache.get(k) or 0) >= MAX_POGINGEN for k in _sleutels(request, gebruikersnaam))


def mislukt(request, gebruikersnaam):
    for k in _sleutels(request, gebruikersnaam):
        cache.add(k, 0, WACHTTIJD)
        try:
            cache.incr(k)
        except ValueError:  # net verlopen
            cache.set(k, 1, WACHTTIJD)


def gelukt(request, gebruikersnaam):
    cache.delete_many(_sleutels(request, gebruikersnaam))


class InlogForm(AdminAuthenticationForm):
    error_messages = {
        **AdminAuthenticationForm.error_messages,
        "te_vaak": "Te vaak een verkeerd wachtwoord. Wacht een kwartier en probeer het dan opnieuw.",
    }

    def clean(self):
        naam = self.cleaned_data.get("username")
        if self.request is not None and geblokkeerd(self.request, naam):
            raise forms.ValidationError(self.error_messages["te_vaak"], code="te_vaak")
        try:
            data = super().clean()
        except forms.ValidationError:
            if self.request is not None:
                mislukt(self.request, naam)
            raise
        if self.request is not None:
            gelukt(self.request, naam)
        return data
