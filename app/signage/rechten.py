"""Groepen en rechten: per groep met vinkjes kiezen welke onderdelen van het beheer zichtbaar en te bewerken zijn.

Onder de motorkap zijn dit gewone Django-groepen met Django-rechten; dit scherm maakt ze overzichtelijk.
"""
from django import forms
from django.apps import apps
from django.contrib import admin
from django.contrib.auth import admin as auth_admin  # registreert eerst Group en User, zodat we die hier kunnen vervangen
from django.contrib.auth.models import Group, Permission, User
from django.db.models import Count, Q
from django.utils.html import format_html, format_html_join

from .admin import NetteTitels, Vinkjes
from .models import ScreenGroup

# Onderdelen van het beheer zoals ze in het menu staan, met de tabellen (modellen) die erbij horen.
ONDERDELEN = [
    ("Planning en agenda", "Wat, waar en wanneer op de schermen staat", [("signage", "contentitem")]),
    ("Bewegwijzering", "Automatische bewegwijzering bij voorstellingen: controleren en schermen/pijlen instellen",
     [("signage", "bewegwijzeringbesluit"), ("signage", "wegwijsregel")]),
    ("Slideshows", "Slideshows en hun dia's", [("signage", "slideshow"), ("signage", "dia")]),
    ("Media", "Afbeeldingen en video's, met mappen en categorieën",
     [("signage", "mediafile"), ("signage", "mediamap"), ("signage", "mediacategorie")]),
    ("Sjablonen", "Vaste opmaak in de huisstijl", [("signage", "sjabloon")]),
    ("Schermen", "Losse schermen, aan/uit en herstarten", [("signage", "screen")]),
    ("Schermgroepen", "Schermen per locatie of functie", [("signage", "screengroup")]),
    ("RSS-feeds", "Nieuwsfeeds", [("signage", "rssfeed")]),
    ("OV-instellingen", "Vertrektijden openbaar vervoer", [("signage", "ovsettings")]),
    ("Yesplan-instellingen", "Koppeling met Yesplan", [("signage", "yesplansettings")]),
    ("Yesplan-zalen", "Zalen uit Yesplan", [("signage", "yesplanzaal")]),
    ("Gebruikers en groepen", "Accounts en deze rechten", [("auth", "user"), ("auth", "group")]),
]
ACTIES = [("view", "Zien"), ("add", "Toevoegen"), ("change", "Wijzigen"), ("delete", "Verwijderen")]
ALLE_SCHERMGROEPEN = "manage_all_content"


def _perm_filter(onderdeel_idx, actie):
    q = Q()
    for app, model in ONDERDELEN[onderdeel_idx][2]:
        q |= Q(content_type__app_label=app, codename=f"{actie}_{model}")
    return q


def keuzes_van(perms):
    """Welke vinkjes ("3:change") horen bij deze set rechten."""
    codes = {(p.content_type.app_label, p.codename) for p in perms}
    gekozen = []
    for i, (_, _, modellen) in enumerate(ONDERDELEN):
        for actie, _ in ACTIES:
            app, model = modellen[0]  # het hoofdmodel van het onderdeel bepaalt het vinkje
            if (app, f"{actie}_{model}") in codes:
                gekozen.append(f"{i}:{actie}")
    return gekozen


def rechten_van(keuzes):
    """De Django-rechten die bij de vinkjes horen. Wie iets mag toevoegen, wijzigen of verwijderen, mag het ook zien."""
    q = Q(pk__in=[])
    for keuze in keuzes:
        i, actie = keuze.split(":")
        i = int(i)
        q |= _perm_filter(i, actie) | _perm_filter(i, "view")
    return set(Permission.objects.filter(q))


def alle_tabel_rechten():
    q = Q(pk__in=[])
    for i in range(len(ONDERDELEN)):
        for actie, _ in ACTIES:
            q |= _perm_filter(i, actie)
    return set(Permission.objects.filter(q))


class RechtenTabel(forms.Widget):
    """Tabel met een rij per onderdeel en een kolom per actie, met vinkjes."""

    def value_from_datadict(self, data, files, name):
        return data.getlist(name)

    def render(self, name, value, attrs=None, renderer=None):
        gekozen = set(value or [])
        kop = format_html_join("", '<th class="wt-r-actie"><label><input type="checkbox" data-kolom="{}"> {}</label></th>',
                               ACTIES)
        rijen = []
        for i, (titel, uitleg, _) in enumerate(ONDERDELEN):
            cellen = format_html_join(
                "", '<td class="wt-r-actie"><input type="checkbox" name="{}" value="{}" data-actie="{}" '
                    'aria-label="{} {}"{}></td>',
                ((name, f"{i}:{a}", a, titel, label.lower(), " checked" if f"{i}:{a}" in gekozen else "")
                 for a, label in ACTIES),
            )
            rijen.append(format_html('<tr><th scope="row">{}<small>{}</small></th>{}</tr>', titel, uitleg, cellen))
        return format_html(
            '<table class="wt-rechten"><thead><tr><th>Onderdeel</th>{}</tr></thead><tbody>{}</tbody></table>',
            kop, format_html_join("", "{}", ((r,) for r in rijen)),
        )


class GroepForm(forms.ModelForm):
    rechten = forms.MultipleChoiceField(
        label="Onderdelen", required=False, widget=RechtenTabel,
        choices=[(f"{i}:{a}", f"{i}:{a}") for i in range(len(ONDERDELEN)) for a, _ in ACTIES],
    )
    alle_schermgroepen = forms.BooleanField(
        label="Inhoud op alle schermgroepen en losse schermen", required=False,
    )
    schermgroepen = forms.ModelMultipleChoiceField(
        label="Anders alleen op deze schermgroepen", required=False, queryset=ScreenGroup.objects.order_by("name"),
        widget=Vinkjes(leeg="Nog geen schermgroepen."),
    )
    leden = forms.ModelMultipleChoiceField(
        label="Gebruikers in deze groep", required=False, queryset=User.objects.filter(is_active=True).order_by("username"),
        widget=Vinkjes(leeg="Nog geen gebruikers."),
    )

    class Meta:
        model = Group
        fields = ["name"]
        labels = {"name": "Naam van de groep"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["leden"].label_from_instance = lambda u: (
            f"{u.get_full_name()} ({u.username})" if u.get_full_name() else u.username)
        g = self.instance
        if g.pk:
            perms = g.permissions.select_related("content_type")
            self.fields["rechten"].initial = keuzes_van(perms)
            self.fields["alle_schermgroepen"].initial = perms.filter(codename=ALLE_SCHERMGROEPEN).exists()
            self.fields["schermgroepen"].initial = list(g.screengroup_set.all())
            self.fields["leden"].initial = list(g.user_set.all())

    def save_rechten(self, group):
        d = self.cleaned_data
        overig = set(group.permissions.all()) - alle_tabel_rechten()
        overig = {p for p in overig if p.codename != ALLE_SCHERMGROEPEN}
        nieuw = overig | rechten_van(d["rechten"])
        if d["alle_schermgroepen"]:
            nieuw |= set(Permission.objects.filter(content_type__app_label="signage", codename=ALLE_SCHERMGROEPEN))
        group.permissions.set(nieuw)
        group.screengroup_set.set(d["schermgroepen"])
        # Inactieve gebruikers staan niet in de lijst; die houden hun lidmaatschap.
        group.user_set.set(list(d["leden"]) + list(group.user_set.filter(is_active=False)))
        # Wie in een groep zit, moet kunnen inloggen in het beheer.
        User.objects.filter(pk__in=[u.pk for u in d["leden"]], is_staff=False).update(is_staff=True)


apps.get_app_config("auth").verbose_name = "Gebruikers en groepen"  # in het menu en het kruimelpad
admin.site.unregister(Group)


@admin.register(Group)
class GroepAdmin(NetteTitels, admin.ModelAdmin):
    form = GroepForm
    list_display = ["name", "aantal_leden", "onderdelen"]
    search_fields = ["name"]
    fieldsets = [
        (None, {"fields": ["name"]}),
        ("Wat mag deze groep?", {
            "fields": ["rechten"],
            "description": "Vink per onderdeel aan wat de groep mag. Wie iets mag wijzigen, mag het ook zien. "
                           "Een onderdeel zonder vinkjes staat voor deze groep niet in het menu.",
        }),
        ("Op welke schermen mag deze groep inhoud zetten?", {
            "fields": ["alle_schermgroepen", "schermgroepen"],
        }),
        ("Wie zit in deze groep?", {"fields": ["leden"]}),
    ]

    class Media:
        js = ["signage/admin-rechten.js"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(n_leden=Count("user", distinct=True))

    @admin.display(description="gebruikers", ordering="n_leden")
    def aantal_leden(self, obj):
        return obj.n_leden

    @admin.display(description="onderdelen")
    def onderdelen(self, obj):
        keuzes = keuzes_van(obj.permissions.select_related("content_type"))
        per = {}
        for k in keuzes:
            i, actie = k.split(":")
            per.setdefault(int(i), set()).add(actie)
        delen = []
        for i, acties in sorted(per.items()):
            woord = "bewerken" if acties & {"change", "delete"} else ("zien en toevoegen" if "add" in acties else "zien")
            delen.append(f"{ONDERDELEN[i][0]} ({woord})")
        return ", ".join(delen) or "–"

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.save_rechten(form.instance)


# ---- Gebruikers: alleen een superuser mag superusers maken of losse rechten uitdelen ----
admin.site.unregister(User)


@admin.register(User)
class GebruikerAdmin(NetteTitels, auth_admin.UserAdmin):
    """Zoals het standaardscherm, maar wie zelf geen superuser is (bijv. Techniek) kan zichzelf of een ander
    geen superuser maken, geen losse rechten geven en geen superuser-account wijzigen. Rechten gaan via de groepen."""

    ALLEEN_SUPERUSER = ("is_superuser", "user_permissions")

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if request.user.is_superuser:
            return fieldsets
        return [(naam, {**opts, "fields": [f for f in opts["fields"] if f not in self.ALLEEN_SUPERUSER]})
                for naam, opts in fieldsets]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs if request.user.is_superuser else qs.filter(is_superuser=False)
