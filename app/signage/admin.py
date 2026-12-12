import ipaddress
import re
import subprocess
from urllib.parse import urlencode

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import RelatedFieldWidgetWrapper
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import escape, escapejs, format_html, format_html_join
from django.utils.safestring import mark_safe
from django.utils.text import capfirst

from .models import WEEKDAY_CHOICES, ContentItem, Dia, MediaCategorie, MediaFile, MediaMap, Slideshow, OVSettings, RSSFeed, Screen, Sjabloon, ScreenGroup, WegwijsRegel, YesplanSettings, YesplanZaal

def _netwerk_adressen():
    """IPv4-adressen van de netwerkkaarten van deze computer (zonder 127.x). Leeg als het niet lukt."""
    for cmd in (["ifconfig"], ["hostname", "-I"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=2).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        ips = []
        for ip in re.findall(r"(?:inet |^|\s)(\d+\.\d+\.\d+\.\d+)", out):
            try:
                a = ipaddress.ip_address(ip)
            except ValueError:
                continue
            if a.is_private and not a.is_loopback and not str(a).endswith(".255") and str(a) not in ips:
                ips.append(str(a))
        if ips:
            return ips
    return []



def voorbeeld_links(url):
    """'staand · liggend': het voorbeeld in een nieuw tabblad, in beide standen."""
    return format_html('<a href="{0}?orientation=portrait" target="_blank">staand</a> · '
                       '<a href="{0}?orientation=landscape" target="_blank">liggend</a>', url)


def _aantal_link(n, pk, param):
    if not n:
        return "–"
    url = reverse("admin:signage_contentitem_changelist") + f"?{param}={pk}"
    return format_html('<a href="{}">{} {}</a>', url, n, "planning" if n == 1 else "planningen")


def can_manage_all(user):
    return user.is_superuser or user.has_perm("signage.manage_all_content")


def allowed_groups(user):
    if can_manage_all(user):
        return ScreenGroup.objects.all()
    return ScreenGroup.objects.filter(editor_groups__in=user.groups.all()).distinct()


PLACEHOLDERS = {
    "info_rows": "Ingang: F\nRijen: 1 t/m 10",
    "url": "https://",
    "location": "bijv. Foyer begane grond",
    "kicker": "bijv. Vandaag in de Pay zaal:",
}


class Vinkjes(forms.CheckboxSelectMultiple):
    """Vinkjes in plaats van de twee keuzelijsten met pijltjes: zien wat gekozen is en met één klik wijzigen.
    Zonder keuzes staat er een korte uitleg in plaats van een lege plek."""

    template_name = "admin/signage/widgets/vinkjes.html"

    def __init__(self, *args, leeg="Er is nog niets om uit te kiezen.", **kwargs):
        super().__init__(*args, **kwargs)
        self.leeg = leeg

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context["widget"]["leeg"] = self.leeg
        return context


LEEG_KEUZE = {
    "zalen": "Nog geen zalen. Haal ze op bij Yesplan › Yesplan-zalen.",
    "groups": "Nog geen schermgroepen. Maak er een bij Schermgroepen.",
    "screens": "Nog geen schermen.",
    "editor_groups": "Nog geen afdelingen. Maak ze bij Gebruikers en groepen › Groepen.",
    "categorieen": "Nog geen categorieën. Je maakt ze bij Media › Categorieën.",
}


class NetteTitels:
    """Paginatitels in gewone taal: 'Planning' in plaats van 'Selecteer planning om te wijzigen', en
    'Scherm wijzigen' met hoofdletter. Ook minder knoppen onderaan: 'Opslaan en nieuwe toevoegen' is weg."""

    # Uitleg als de lijst nog helemaal leeg is: (titel, tekst, knoptekst). Leeg = de standaardlijst.
    leeg = None

    def changelist_view(self, request, extra_context=None):
        titel = capfirst(self.model._meta.verbose_name_plural)
        extra = {"title": titel}
        if self.leeg:
            kop, tekst, knop = self.leeg
            opts = self.model._meta
            naam = getattr(self, "leeg_url", None) or f"admin:{opts.app_label}_{opts.model_name}_add"
            url = reverse(naam) if self.has_add_permission(request) else ""
            extra["wt_leeg"] = {"titel": kop, "tekst": tekst, "knop": knop, "url": url}
        return super().changelist_view(request, {**extra, **(extra_context or {})})

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        naam = capfirst(self.model._meta.verbose_name)
        if object_id is None:
            titel = f"{naam} toevoegen"
        elif self.has_change_permission(request):
            titel = f"{naam} wijzigen"
        else:
            titel = f"{naam} bekijken"
        extra = {"title": titel, "show_save_and_add_another": False, **(extra_context or {})}
        return super().changeform_view(request, object_id, form_url, extra)


def _alleen_plusje(field):
    """Naast een keuzelijst alleen het plusje laten staan (zie Strak)."""
    if field is not None and isinstance(field.widget, RelatedFieldWidgetWrapper):
        field.widget.can_change_related = False
        field.widget.can_delete_related = False
        field.widget.can_view_related = False
        if isinstance(field.widget.widget, Vinkjes):
            field.widget.can_add_related = False  # het plusje werkt alleen bij een keuzelijst
    return field


class Strak(NetteTitels, admin.ModelAdmin):
    """Basis voor alle beheerschermen: geen uitlegteksten onder de velden, korte hints in het veld zelf,
    vinkjes voor keuzes uit meerdere, en naast keuzelijsten alleen het plusje (geen potlood, kruis of oog:
    met het kruis kon je per ongeluk een mediabestand of schermgroep zelf verwijderen)."""

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = _alleen_plusje(super().formfield_for_dbfield(db_field, request, **kwargs))
        if field is None:
            return field
        w = field.widget
        # Tijden als 19:30 in plaats van 19:30:00
        if isinstance(w, forms.SplitDateTimeWidget):
            w.widgets[1].format = "%H:%M"
        elif isinstance(w, forms.TimeInput):
            w.format = "%H:%M"
        # Lijstjes (één per regel) niet tien regels hoog
        if isinstance(w, forms.Textarea):
            w.attrs["rows"] = 4
        return field

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if "widget" not in kwargs and db_field.name not in self.filter_horizontal:
            kwargs["widget"] = Vinkjes(leeg=LEEG_KEUZE.get(db_field.name, "Er is nog niets om uit te kiezen."))
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        for name, field in form.base_fields.items():
            field.help_text = ""
            if PLACEHOLDERS.get(name) and hasattr(field.widget, "attrs"):
                field.widget.attrs.setdefault("placeholder", PLACEHOLDERS[name])
        return form

    def get_changelist_formset(self, request, **kwargs):
        formset = super().get_changelist_formset(request, **kwargs)
        for field in formset.form.base_fields.values():
            field.help_text = ""
        return formset


class ZaalKeuzeMixin:
    """Alleen de zalen tonen die 'tonen in keuzelijsten' aan hebben (plus de al gekozen zalen)."""

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "zalen":
            kwargs["queryset"] = YesplanZaal.objects.filter(is_active=True)
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name == "zalen":
            zalen = sorted(kwargs["queryset"], key=lambda z: z.sort_key())
            field.choices = [(z.pk, str(z)) for z in zalen]
        return field


@admin.register(YesplanZaal)
class YesplanZaalAdmin(Strak):
    leeg = ("Nog geen zalen", "Haal de zalen op uit Yesplan met de knop rechtsboven. Vul eerst het Yesplan-adres en de API-sleutel in bij Yesplan-instellingen.", "")
    list_display = ["volgorde", "display_name", "code", "description", "is_active", "gebruikt_op"]
    list_display_links = ["code"]
    list_editable = ["volgorde", "display_name", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["display_name", "code", "description"]
    readonly_fields = ["yesplan_id", "code", "description"]
    fields = ["display_name", "volgorde", "is_active", "code", "description", "yesplan_id"]
    change_list_template = "admin/signage/yesplanzaal/change_list.html"

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("screen_groups", "screens")

    @admin.display(description="gekoppeld aan")
    def gebruikt_op(self, obj):
        names = [g.name for g in obj.screen_groups.all()] + [s.name for s in obj.screens.all()]
        return ", ".join(names) or "-"

    def get_urls(self):
        return [
            path("ophalen/", self.admin_site.admin_view(self.ophalen), name="signage_yesplanzaal_ophalen")
        ] + super().get_urls()

    def ophalen(self, request):
        from . import yesplan

        terug = HttpResponseRedirect(reverse("admin:signage_yesplanzaal_changelist"))
        if request.method != "POST" or not self.has_change_permission(request):
            self.message_user(request, "Je mag de zalen niet ophalen.", messages.ERROR)
            return terug
        try:
            new, total = yesplan.sync_zalen()
            self.message_user(request, f"{total} zalen opgehaald uit Yesplan, waarvan {new} nieuw.", messages.SUCCESS)
        except yesplan.YesplanError as exc:
            self.message_user(request, str(exc), messages.ERROR)
        return terug


@admin.register(ScreenGroup)
class ScreenGroupAdmin(ZaalKeuzeMixin, Strak):
    leeg = ("Nog geen schermgroepen", "Groepeer schermen per plek of functie, bijvoorbeeld Foyer, Horeca of Artiesteningang. Je plant dan op de groep in plaats van per scherm.", "Schermgroep maken")
    list_display = ["name", "description", "screen_count", "agenda"]
    search_fields = ["name"]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("zalen").annotate(n_screens=Count("screens"))

    @admin.display(description="agenda")
    def agenda(self, obj):
        return ", ".join(str(z) for z in obj.zalen.all()) or "alle zalen"

    @admin.display(description="schermen", ordering="n_screens")
    def screen_count(self, obj):
        n = getattr(obj, "n_screens", None)
        return obj.screens.count() if n is None else n


@admin.register(Screen)
class ScreenAdmin(ZaalKeuzeMixin, Strak):
    leeg = ("Nog geen schermen", "Voeg een scherm toe, of zoek de Samsung-schermen op het netwerk met de knop rechtsboven.", "Scherm toevoegen")
    list_display = ["name", "locatie", "stand", "agenda", "verbinding", "bediening"]
    list_filter = ["group", "location", "orientation", "is_active"]
    search_fields = ["name", "location", "key"]
    readonly_fields = ["player_url", "verbinding_detail", "power_note"]
    actions = ["reload_players", "testbeeld", "testbeeld_uit", "zet_aan", "zet_uit", "herstart"]
    fieldsets = [
        (None, {"fields": ["name", "location", "group", "orientation", "rotation", "is_active"]}),
        ("Agenda", {"fields": ["zalen"]}),
        ("Schermpagina", {"fields": ["key", "player_url", "verbinding_detail"]}),
        ("Apparaat", {"fields": ["model", "ip_address", "auto_power", "brightness", "power_note", "notes"]}),
        ("MDC (alleen als het scherm een eigen pincode of ID heeft)", {
            "fields": ["mdc_pin", "mdc_id"], "classes": ["collapse"]}),
    ]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("group").prefetch_related("zalen", "group__zalen")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "brightness" not in form.changed_data or obj.brightness is None:
            return
        if not obj.ip_address:
            self.message_user(
                request,
                f"{obj.name}: helderheid is bewaard, maar dit scherm heeft geen IP-adres.",
                messages.WARNING,
            )
            return
        from . import mdc

        try:
            stand = mdc.brightness(obj.ip_address, obj.brightness, pin=obj.mdc_pin, display_id=obj.mdc_id)
        except mdc.MDCError as exc:
            self.message_user(request, f"{obj.name}: helderheid niet gezet. {exc}", messages.ERROR)
            return
        self.message_user(request, f"{obj.name}: helderheid staat op {stand}.", messages.SUCCESS)

    def get_object(self, request, object_id, from_field=None):
        """Helderheid live van het scherm halen, zodat het veld laat zien waar het scherm nu op staat."""
        obj = super().get_object(request, object_id, from_field)
        if obj is None:
            return obj
        if not obj.ip_address:
            obj._helderheid_status = "Vul eerst het vaste IP-adres in om de helderheid te kunnen regelen."
            return obj
        from . import mdc

        try:
            obj.brightness = mdc.brightness(obj.ip_address, pin=obj.mdc_pin, display_id=obj.mdc_id, timeout=2)
            obj._helderheid_status = "Dit is de stand van het scherm op dit moment. Wijzig en sla op om hem aan te passen."
        except mdc.MDCError as exc:
            obj._helderheid_status = f"Kon de huidige stand niet uitlezen (laatst ingesteld getal staat erin). {exc}"
        return obj

    def get_form(self, request, obj=None, **kwargs):
        self.request = request  # voor de kolommen en het webadres
        form = super().get_form(request, obj, **kwargs)
        status = getattr(obj, "_helderheid_status", None)
        if status and "brightness" in form.base_fields:
            form.base_fields["brightness"].help_text = f"0 is het donkerst, 100 het felst. {status}"
        return form

    def get_fieldsets(self, request, obj=None):
        fs = super().get_fieldsets(request, obj)
        if obj:
            return fs
        leeg = {"player_url", "verbinding_detail", "power_note"}
        return [(n, {**o, "fields": [f for f in o["fields"] if f not in leeg]}) for n, o in fs]

    @admin.display(description="locatie · groep", ordering="location")
    def locatie(self, obj):
        return format_html("{}<br><small>{}</small>", obj.location or "–", obj.group or "geen groep")

    @admin.display(description="oriëntatie", ordering="orientation")
    def stand(self, obj):
        return "Staand" if obj.orientation == "portrait" else "Liggend"

    @admin.display(description="agenda")
    def agenda(self, obj):
        own = list(obj.zalen.all())
        if own:
            return ", ".join(str(z) for z in own)
        if obj.group_id and obj.group.zalen.all():
            return "zoals groep"
        return "alle zalen"

    @admin.display(description="status")
    def status(self, obj):
        if not obj.pk:
            return "-"
        if obj.is_online:
            return format_html('<b style="color:#1a7f37">● verbonden</b>')
        if not obj.last_seen:
            return format_html('<span style="color:#888">nog nooit verbonden</span>')
        return format_html('<b style="color:#c62828">● geen verbinding</b>')

    @admin.display(description="verbinding")
    def verbinding_detail(self, obj):
        """Status, laatst gezien, IP-adres en browser in één regel in plaats van vier losse rijen."""
        if not obj.pk:
            return "-"
        if not obj.last_seen:
            return format_html('{}<br><small>Open het webadres hierboven op het scherm.</small>', self.status(obj))
        delen = ["laatst gezien " + timezone.localtime(obj.last_seen).strftime("%d-%m-%Y %H:%M")]
        if obj.last_ip:
            delen.append(f"vanaf {obj.last_ip}")
        return format_html('{} · {}<br><small class="wt-klein">{}</small>{}', self.status(obj), ", ".join(delen),
                           obj.last_user_agent or "", self._speler_meldingen(obj))

    def _speler_meldingen(self, obj):
        """Wat het scherm zelf meldde (video hing, bestand laadde niet, herstart), nieuwste eerst."""
        from . import spelerlog

        lijst = spelerlog.lees(obj.pk)[:12]
        if not lijst:
            return format_html('<p class="wt-spelerlog-leeg">Het scherm heeft de afgelopen twee weken niets gemeld.</p>')
        regels = format_html_join(
            "", '<li class="{}"><time>{}</time> {}{}</li>',
            ((m["soort"], timezone.localtime(m["tijd"]).strftime("%d-%m %H:%M"), m["tekst"],
              f" ({m['aantal']}×)" if m["aantal"] > 1 else "") for m in lijst))
        return format_html('<div class="wt-spelerlog"><b>Gemeld door het scherm</b><ul>{}</ul></div>', regels)

    @admin.display(description="verbinding", ordering="last_seen")
    def verbinding(self, obj):
        from . import spelerlog

        gezien = timezone.localtime(obj.last_seen).strftime("%d-%m %H:%M") if obj.last_seen else ""
        n = spelerlog.fouten_recent([obj.pk]).get(obj.pk)
        hapert = format_html('<br><small class="wt-hapert-klein">{}× gehaperd (24 u)</small>', n) if n else ""
        return format_html('{}<br><small title="{}">{}</small> · <a href="{}" target="_blank">openen</a>{}',
                           self.status(obj), obj.last_ip or "", gezien, reverse("player_kort", args=[obj.key]), hapert)

    @admin.display(description="webadres (URL Launcher)")
    def player_url(self, obj):
        if not obj.pk:
            return "Verschijnt na opslaan."
        pad = reverse("player_kort", args=[obj.key])
        host = self.request.get_host().rsplit(":", 1)[0].strip("[]")
        if host in ("127.0.0.1", "localhost", "::1"):
            # Beheer is op de server zelf geopend: toon de adressen van alle netwerkkaarten,
            # zodat je ziet wat je op een scherm moet invullen.
            poort = self.request.get_port()
            achter = "" if poort in ("80", "443") else f":{poort}"
            urls = [f"http://{ip}{achter}{pad}" for ip in _netwerk_adressen()]
            if urls:
                return format_html_join(mark_safe("<br>"), '<a href="{0}" target="_blank"><code>{0}</code></a>',
                                        ((u,) for u in urls))
        url = self.request.build_absolute_uri(pad)
        return format_html('<a href="{0}" target="_blank"><code>{0}</code></a>', url)

    # ---- bediening op afstand (Samsung MDC) ----
    BEDIENING = [("aan", "Aan"), ("uit", "Uit"), ("herstart", "Herstart"), ("verversen", "Ververs"),
                 ("testbeeld", "Testbeeld")]

    BEDIEN_UITLEG = {
        "testbeeld": "Testbeeld tot je het uitzet (max. 12 uur)",
        "verversen": "Pagina op het scherm opnieuw laden",
    }

    @admin.display(description="bediening")
    def bediening(self, obj):
        if not self.request.user.has_perm("signage.change_screen"):
            return "-"
        buttons = []
        for action, label in self.BEDIENING:
            if action in ("aan", "uit", "herstart") and not obj.ip_address:
                continue
            if action == "testbeeld" and obj.identifying:
                action, label = "testbeeld-uit", "Testbeeld uit"
            url = reverse("admin:signage_screen_bediening", args=[obj.pk, action])
            confirm = (
                f"return confirm('{label}: {escapejs(obj.name)}?')" if action in ("uit", "herstart") else "return true"
            )
            buttons.append(
                format_html(
                    '<button type="submit" class="button wt-bedien wt-bedien-{}" formaction="{}" formmethod="post" '
                    'onclick="{}" title="{}">{}</button>',
                    action, url, confirm, self.BEDIEN_UITLEG.get(action, ""), label,
                )
            )
        return mark_safe('<div class="wt-bedien-rij">' + "".join(str(b) for b in buttons) + "</div>")

    def changelist_view(self, request, extra_context=None):
        self.request = request
        return super().changelist_view(request, extra_context)

    def get_urls(self):
        return [
            path(
                "<int:pk>/bediening/<str:actie>/",
                self.admin_site.admin_view(self.bediening_view),
                name="signage_screen_bediening",
            ),
            path("zoeken/", self.admin_site.admin_view(self.zoeken_view), name="signage_screen_zoeken"),
        ] + super().get_urls()

    # ---- schermen zoeken op het netwerk ----
    def zoeken_view(self, request):
        from . import scan

        if not request.user.has_perm("signage.change_screen"):
            raise PermissionDenied
        subnet = request.POST.get("netwerk") or request.session.get("wt_scan_subnet") or scan.default_subnet()
        pin = request.POST.get("pin") or "0000"
        found = request.session.get("wt_scan_result")
        error = ""
        if request.method == "POST" and request.POST.get("doe") == "zoek":
            try:
                found = scan.scan(subnet, pin=pin)
                request.session["wt_scan_subnet"] = subnet
                request.session["wt_scan_result"] = found
                request.session["wt_scan_time"] = timezone.localtime().strftime("%d-%m-%Y %H:%M")
            except scan.ScanError as exc:
                error = str(exc)
        elif request.method == "POST" and request.POST.get("doe") == "koppel":
            ip = request.POST.get("ip", "")
            dev = next((d for d in (found or []) if d["ip"] == ip), None)
            target = request.POST.get("scherm", "")
            if dev and target == "nieuw":
                params = urlencode({"ip_address": ip, "model": dev.get("model", ""), "name": dev.get("hostname", "").split(".")[0],
                                    "mdc_pin": pin if pin != "0000" else ""})
                return HttpResponseRedirect(reverse("admin:signage_screen_add") + "?" + params)
            screen = Screen.objects.filter(pk=target).first() if target.isdigit() else None
            if dev and screen:
                screen.ip_address = ip
                if dev.get("model") and not screen.model:
                    screen.model = dev["model"]
                screen.save(update_fields=["ip_address", "model"])
                self.message_user(request, f"{ip} is gekoppeld aan {screen.name}.", messages.SUCCESS)
            return HttpResponseRedirect(reverse("admin:signage_screen_zoeken"))
        screens = list(Screen.objects.select_related("group"))
        by_ip = {}
        for sc in screens:
            for ip in (sc.ip_address, sc.last_ip):
                if ip:
                    by_ip.setdefault(ip, sc)
        rows = [dict(d, scherm=by_ip.get(d["ip"])) for d in (found or [])]
        # Schermen die de schermpagina openen maar niet op poort 1515 antwoorden ook laten zien
        found_ips = {d["ip"] for d in rows}
        players = [sc for sc in screens if sc.last_ip and sc.last_ip not in found_ips]
        context = {
            **self.admin_site.each_context(request),
            "title": "Schermen zoeken op het netwerk",
            "opts": self.model._meta,
            "netwerk": subnet,
            "pin": pin,
            "rows": rows,
            "players": players,
            "screens": screens,
            "gezocht": found is not None,
            "scan_time": request.session.get("wt_scan_time", ""),
            "error": error,
        }
        return TemplateResponse(request, "admin/signage/screen/zoeken.html", context)

    def bediening_view(self, request, pk, actie):
        back = HttpResponseRedirect(reverse("admin:signage_screen_changelist"))
        if request.method != "POST" or not request.user.has_perm("signage.change_screen"):
            self.message_user(request, "Je hebt geen rechten om schermen te bedienen.", messages.ERROR)
            return back
        screen = Screen.objects.filter(pk=pk).first()
        if screen:
            self._bedien(request, [screen], actie)
        return back

    def _bedien(self, request, screens, actie):
        from . import mdc

        done = {"aan": "aangezet", "uit": "uitgezet", "herstart": "herstart"}
        for screen in screens:
            if actie in ("testbeeld", "testbeeld-uit"):
                screen.identify(actie == "testbeeld")
                if actie == "testbeeld-uit":
                    self.message_user(request, f"{screen.name}: testbeeld wordt weggehaald.", messages.SUCCESS)
                elif screen.is_online:
                    self.message_user(request, f"{screen.name}: testbeeld verschijnt binnen 20 seconden.", messages.SUCCESS)
                else:
                    self.message_user(request, f"{screen.name}: testbeeld staat klaar, maar dit scherm is nu niet "
                                      "verbonden. Het verschijnt zodra het scherm de schermpagina opent.", messages.WARNING)
                continue
            if actie == "verversen":
                screen.request_reload()
                self.message_user(request, f"{screen.name}: pagina wordt binnen een minuut ververst.", messages.SUCCESS)
                continue
            try:
                mdc.power(screen.ip_address, actie, pin=screen.mdc_pin, display_id=screen.mdc_id)
                self.message_user(request, f"{screen.name}: {done.get(actie, actie)}.", messages.SUCCESS)
            except mdc.MDCError as exc:
                self.message_user(request, f"{screen.name}: {exc}", messages.ERROR)

    @admin.action(description="Aanzetten", permissions=["change"])
    def zet_aan(self, request, queryset):
        self._bedien(request, list(queryset), "aan")

    @admin.action(description="Uitzetten", permissions=["change"])
    def zet_uit(self, request, queryset):
        self._bedien(request, list(queryset), "uit")

    @admin.action(description="Herstarten", permissions=["change"])
    def herstart(self, request, queryset):
        self._bedien(request, list(queryset), "herstart")

    @admin.action(description="Testbeeld tonen", permissions=["change"])
    def testbeeld(self, request, queryset):
        self._bedien(request, list(queryset), "testbeeld")

    @admin.action(description="Testbeeld uitzetten", permissions=["change"])
    def testbeeld_uit(self, request, queryset):
        self._bedien(request, list(queryset), "testbeeld-uit")

    @admin.action(description="Scherm opnieuw laden (ververst binnen 1 minuut)", permissions=["change"])
    def reload_players(self, request, queryset):
        for screen in queryset:
            screen.request_reload()
        self.message_user(request, f"{queryset.count()} scherm(en) krijgen binnen een minuut een verse pagina.")


def tijdvak(show):
    """Van een uur voor aanvang tot een uur na het einde van de voorstelling."""
    from datetime import timedelta

    from django.utils.dateparse import parse_datetime

    uur = timedelta(hours=1)
    begin = parse_datetime(show.get("start") or "")
    einde = parse_datetime(show.get("end") or "") or (begin + 3 * uur if begin else None)
    return (begin - uur if begin else None), (einde + uur if einde else None)


class ContentItemForm(forms.ModelForm):
    weekdays = forms.MultipleChoiceField(
        label="Dagen",
        choices=WEEKDAY_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        required=False,
        initial=[c[0] for c in WEEKDAY_CHOICES],
    )

    class Meta:
        model = ContentItem
        fields = "__all__"

    voorstelling = forms.ChoiceField(
        label="Voorstelling uit Yesplan", required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.initial["weekdays"] = list(self.instance.weekdays or "1234567")
            if self.instance.yesplan_event:
                self.initial["voorstelling"] = f"{self.instance.yesplan_day}|{self.instance.yesplan_event}"
        if "voorstelling" in self.fields:
            self.fields["voorstelling"].choices = self._voorstellingen()
            # Nieuw vanuit een voorstelling: tijden meteen invullen, dan staat het item direct goed in de agenda.
            show = self._shows.get(self.initial.get("voorstelling") or "")
            if show and not self.is_bound and not self.initial.get("start") and not self.initial.get("end"):
                self.initial["start"], self.initial["end"] = tijdvak(show)

    def _voorstellingen(self):
        from datetime import date

        from . import yesplan

        dagen = ["ma", "di", "wo", "do", "vr", "za", "zo"]
        choices = [("", "– geen –")]
        self._shows = {}
        for e in yesplan.upcoming(14):
            key = f"{e['day']}|{e['id']}"
            d = date.fromisoformat(e["day"])
            choices.append((key, f"{dagen[d.weekday()]} {d:%d-%m} {e.get('start_text') or ''} · {e.get('location') or '?'} · {e['name']}"))
            self._shows[key] = e
        huidig = self.initial.get("voorstelling") or self.data.get("voorstelling")
        if huidig and "|" in huidig and huidig not in self._shows:
            # Een voorstelling buiten de komende 14 dagen (bijv. eerder deze week): die dag apart ophalen.
            day, event_id = huidig.split("|", 1)
            try:
                e = yesplan.find_event(date.fromisoformat(day), event_id)
            except ValueError:
                e = None
            if e:
                d = date.fromisoformat(day)
                choices.insert(1, (huidig, f"{dagen[d.weekday()]} {d:%d-%m} {e.get('start_text') or ''} · {e.get('location') or '?'} · {e['name']}"))
                self._shows[huidig] = e
            else:
                choices.insert(1, (huidig, "(gekozen voorstelling, niet meer gevonden in Yesplan)"))
        return choices

    def clean_weekdays(self):
        days = "".join(sorted(self.cleaned_data.get("weekdays") or []))
        return days or "1234567"

    def clean(self):
        data = super().clean()
        kind = data.get("kind")
        if kind == ContentItem.KIND_SLIDESHOW and not data.get("slideshow"):
            self.add_error("slideshow", "Kies een slideshow (maak er een bij Slideshows).")
        if kind == ContentItem.KIND_SLIDESHOW and self.instance.pk and self.instance.als_dia.exists():
            namen = ", ".join(sorted({d.slideshow.name for d in self.instance.als_dia.select_related("slideshow")}))
            self.add_error("kind", f"Dit onderdeel staat zelf als dia in slideshow {namen}, dus het kan geen slideshow worden. "
                                   "Maak bij Planning een nieuw item met soort Slideshow.")
        chosen = data.get("media")
        if kind in (ContentItem.KIND_IMAGE, ContentItem.KIND_VIDEO, ContentItem.KIND_TEMPLATE):
            want = "video" if kind == ContentItem.KIND_VIDEO else "image"
            if chosen and chosen.kind != want:
                self.add_error("media", "Kies een video." if want == "video" else "Kies een afbeelding.")
            elif kind != ContentItem.KIND_TEMPLATE and not (chosen or self.instance.file):
                self.add_error("media", "Kies een bestand uit Media (nieuwe bestanden upload je bij Media).")
        keuze = data.get("voorstelling") or ""
        show = getattr(self, "_shows", {}).get(keuze)
        if kind == ContentItem.KIND_TEMPLATE and show:
            begin, einde = tijdvak(show)
            if begin and not data.get("start"):
                data["start"] = begin
            if einde and not data.get("end"):
                data["end"] = einde
        if kind == ContentItem.KIND_TEMPLATE:
            sj = data.get("sjabloon")
            if not sj:
                self.add_error("sjabloon", "Kies een sjabloon. Nieuwe sjablonen maak je bij Narrowcasting › Sjablonen.")
            elif not (data.get("heading") or sj.heading or keuze):
                self.add_error("heading", "Vul een kop in (dit sjabloon heeft geen standaardkop).")
        if kind == ContentItem.KIND_WEBPAGE and not data.get("url"):
            self.add_error("url", "Vul het webadres in.")
        if kind == ContentItem.KIND_RSS:
            if not data.get("rss_feed"):
                self.add_error("rss_feed", "Kies een RSS-feed. Staat hij er niet bij? Voeg hem toe met het plusje.")
            count = data.get("rss_count") or 0
            if not 1 <= count <= 10:
                self.add_error("rss_count", "Kies 1 tot 10 berichten.")
        if kind == ContentItem.KIND_OV and not 1 <= (data.get("rss_count") or 0) <= 12:
            self.add_error("rss_count", "Kies 1 tot 12 vertrektijden.")
        start, end = data.get("start"), data.get("end")
        if start and end and end < start:
            self.add_error("end", "De einddatum ligt voor de startdatum.")
        return data


KORTE_SOORT = {
    ContentItem.KIND_SLIDESHOW: "Slideshow",
    ContentItem.KIND_IMAGE: "Afbeelding",
    ContentItem.KIND_VIDEO: "Video",
    ContentItem.KIND_WEBPAGE: "Webpagina",
    ContentItem.KIND_TEMPLATE: "Sjabloon",
    ContentItem.KIND_DAYOVERVIEW: "Dagoverzicht",
    ContentItem.KIND_RSS: "Nieuws (RSS)",
    ContentItem.KIND_OV: "OV-info",
}


class SoortFilter(admin.SimpleListFilter):
    title = "soort"
    parameter_name = "kind"

    def lookups(self, request, model_admin):
        return [(k, KORTE_SOORT.get(k, label)) for k, label in ContentItem.KIND_CHOICES]

    def queryset(self, request, queryset):
        return queryset.filter(kind=self.value()) if self.value() else queryset


class StatusFilter(admin.SimpleListFilter):
    """Snel zien wat nu loopt, wat nog komt, wat verlopen is en wat nergens staat."""

    title = "status"
    parameter_name = "status"

    def lookups(self, request, model_admin):
        return [("loopt", "Loopt nu"), ("gepland", "Gepland (begint later)"), ("verlopen", "Verlopen"),
                ("uit", "Uitgezet"), ("nergens", "Op geen enkel scherm")]

    def queryset(self, request, queryset):
        from django.db.models import Q

        nu = timezone.now()
        aan = queryset.filter(is_active=True)
        v = self.value()
        if v == "loopt":
            return aan.filter(Q(start__isnull=True) | Q(start__lte=nu)).filter(Q(end__isnull=True) | Q(end__gte=nu))
        if v == "gepland":
            return aan.filter(start__gt=nu)
        if v == "verlopen":
            return aan.filter(end__lt=nu)
        if v == "uit":
            return queryset.filter(is_active=False)
        if v == "nergens":
            return aan.filter(groups=None, screens=None)
        return queryset


@admin.register(ContentItem)
class ContentItemAdmin(Strak):
    leeg = ("Nog niets gepland", "Met een planning zet je iets op een scherm: een foto, video, slideshow, sjabloon of het dagoverzicht uit Yesplan. Je kiest waar (schermgroep) en wanneer.", "Eerste planning maken")
    form = ContentItemForm
    autocomplete_fields = ["media"]
    list_display = ["thumb", "title", "soort", "status_badge", "planning", "target", "order", "is_active"]
    list_display_links = ["thumb", "title"]
    list_editable = ["order", "is_active"]
    list_filter = [StatusFilter, SoortFilter, "groups"]
    search_fields = ["title", "heading"]
    readonly_fields = ["preview_links", "gemaakt_door", "created", "modified"]
    actions = ["duplicate"]
    fieldsets = [
        (None, {"fields": ["title", "kind", "is_active", "preview_links"]}),
        ("Inhoud", {"fields": ["slideshow", "sjabloon", "voorstelling", "media", "url", "rss_feed", "rss_count", "duration", "orientation"]}),
        (
            "Teksten",
            {"fields": ["kicker", "heading", "subheading", "info_rows", "arrow"], "classes": ["collapse"]},
        ),
        ("Waar", {"fields": ["groups", "screens"]}),
        ("Wanneer", {"fields": ["start", "end", "weekdays", "time_from", "time_to", "order"]}),
        ("Gegevens", {"fields": ["gemaakt_door", "created", "modified"], "classes": ["collapse"]}),
    ]

    class Media:
        js = ["signage/admin-content.js", "signage/admin-voorbeeld.js"]

    # ---- kolommen ----
    @admin.display(description="")
    def thumb(self, obj):
        src = obj.source_file()
        if src and obj.kind in (ContentItem.KIND_IMAGE, ContentItem.KIND_TEMPLATE):
            return format_html('<img src="{}" class="wt-thumb" loading="lazy" alt="">', src.url)
        icons = {"video": "🎬", "webpage": "🌐", "dayoverview": "📅", "template": "🟪", "rss": "📰", "ov": "🚆",
                 "slideshow": "🎞️", "image": "🖼️"}
        return format_html('<span class="wt-thumb-ico">{}</span>', icons.get(obj.kind, ""))

    @admin.display(description="soort", ordering="kind")
    def soort(self, obj):
        if obj.kind == ContentItem.KIND_SLIDESHOW and obj.slideshow_id:
            return format_html('Slideshow<br><small class="wt-klein">{}</small>', obj.slideshow.name)
        if obj.kind == ContentItem.KIND_TEMPLATE and obj.sjabloon_id:
            return format_html('Sjabloon<br><small class="wt-klein">{}</small>', obj.sjabloon.name)
        return KORTE_SOORT.get(obj.kind, obj.get_kind_display())

    @admin.display(description="status")
    def status_badge(self, obj):
        s = obj.status_text()
        return format_html('<span class="wt-label wt-label-{}">{}</span>', s, s)

    @admin.display(description="planning")
    def planning(self, obj):
        parts = []
        fmt = "%d-%m-%Y %H:%M"
        if obj.start:
            parts.append("vanaf " + timezone.localtime(obj.start).strftime(fmt))
        if obj.end:
            parts.append("t/m " + timezone.localtime(obj.end).strftime(fmt))
        if obj.weekdays and obj.weekdays != "1234567":
            names = dict(WEEKDAY_CHOICES)
            parts.append(" ".join(names[d] for d in obj.weekdays))
        if obj.time_from or obj.time_to:
            f = obj.time_from.strftime("%H:%M") if obj.time_from else "00:00"
            t = obj.time_to.strftime("%H:%M") if obj.time_to else "24:00"
            parts.append(f"{f}–{t}")
        return ", ".join(parts) or "altijd"

    @admin.display(description="op")
    def target(self, obj):
        names = [g.name for g in obj.groups.all()] + [s.name for s in obj.screens.all()]
        return ", ".join(names) or format_html('<span class="wt-label wt-label-fout">nergens</span>')

    @admin.display(description="voorbeeld")
    def preview_links(self, obj):
        return voorbeeld_links(reverse("preview", args=[obj.pk]))

    @admin.display(description="gemaakt door")
    def gemaakt_door(self, obj):
        return _naam(obj.created_by)

    # ---- rechten per afdeling ----
    def get_queryset(self, request):
        qs = super().get_queryset(request).select_related("media", "sjabloon__media", "slideshow").prefetch_related(
            "groups", "screens")
        if can_manage_all(request.user):
            return qs
        return qs.filter(groups__in=allowed_groups(request.user)).distinct()

    def get_fieldsets(self, request, obj=None):
        weg = set() if obj else {"preview_links", "gemaakt_door", "created", "modified"}
        if not can_manage_all(request.user):
            weg.add("screens")
        out = []
        for name, opts in super().get_fieldsets(request, obj):
            fields = [f for f in opts["fields"] if f not in weg]
            if fields:
                out.append((name, {**opts, "fields": fields}))
        return out

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        if db_field.name == "groups":
            kwargs["queryset"] = allowed_groups(request.user)
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        if not can_manage_all(request.user) and "groups" in form.base_fields:
            form.base_fields["groups"].required = True
        return form

    def save_related(self, request, form, formsets, change):
        """Wie niet overal mag plaatsen, ziet alleen de eigen schermgroepen. Groepen van anderen die al aan
        het item hingen, blijven daarom gewoon staan (anders zou opslaan ze stilletjes weghalen)."""
        andere = []
        if change and not can_manage_all(request.user):
            andere = list(form.instance.groups.exclude(pk__in=allowed_groups(request.user)))
        super().save_related(request, form, formsets, change)
        if andere:
            form.instance.groups.add(*andere)
        self._meld_waar(request, form.instance)

    def _meld_waar(self, request, item):
        """Na opslaan zeggen op hoeveel schermen het komt, of waarschuwen dat het nergens staat."""
        from django.db.models import Q

        schermen = Screen.objects.filter(is_active=True).filter(
            Q(items=item) | Q(group__items=item)).filter(
            orientation__in=[item.orientation] if item.orientation != "all" else ["portrait", "landscape"]).distinct()
        n = schermen.count()
        if not item.is_active:
            return
        if not (item.groups.exists() or item.screens.exists()):
            self.message_user(request, f"Let op: '{item.title}' staat op geen enkel scherm. Kies bij 'Waar' een "
                                       "schermgroep of scherm.", messages.WARNING)
        elif not n:
            self.message_user(request, f"Let op: '{item.title}' komt nu op geen enkel actief scherm "
                                       "(geen schermen in de gekozen groep, of de stand staand/liggend past niet).",
                              messages.WARNING)
        else:
            namen = ", ".join(sc.name for sc in schermen[:5]) + (f" en nog {n - 5}" if n > 5 else "")
            self.message_user(request, f"'{item.title}' komt op {n} scherm{'en' if n != 1 else ''}: {namen}.",
                              messages.INFO)

    def get_changeform_initial_data(self, request):
        """Vanuit de agenda: start/eind als '2026-12-06 14:00' meegeven."""
        from django.utils.dateparse import parse_datetime

        initial = super().get_changeform_initial_data(request)
        for name in ("start", "end"):
            value = request.GET.get(name)
            dt = parse_datetime(value) if value else None
            if dt:
                initial[name] = timezone.make_aware(dt) if timezone.is_naive(dt) else dt
            else:
                initial.pop(name, None)
        return initial

    def save_model(self, request, obj, form, change):
        if not obj.created_by_id:
            obj.created_by = request.user
        keuze = form.cleaned_data.get("voorstelling") or ""
        if obj.kind == ContentItem.KIND_TEMPLATE and "|" in keuze:
            day, event_id = keuze.split("|", 1)
            obj.yesplan_day, obj.yesplan_event = day, event_id
        else:
            obj.yesplan_day, obj.yesplan_event = None, ""
        super().save_model(request, obj, form, change)

    @admin.action(description="Kopie maken", permissions=["add"])
    def duplicate(self, request, queryset):
        for item in queryset:
            groups, screens = list(item.groups.all()), list(item.screens.all())
            item.pk = None
            item.title = f"{item.title} (kopie)"
            item.is_active = False
            item.created_by = request.user
            item.save()
            item.groups.set(groups)
            item.screens.set(screens)
        self.message_user(request, "Kopie gemaakt (staat nog uit).", messages.SUCCESS)


def geheim_veld_form(model, veld):
    """Formulier waarin een sleutel niet leesbaar op het scherm staat (meekijkers, schermafdrukken).
    Leeg laten = de bewaarde sleutel blijft staan."""

    class GeheimForm(forms.ModelForm):
        class Meta:
            fields = "__all__"

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            f = self.fields.get(veld)
            if f is None:
                return
            bewaard = bool(getattr(self.instance, veld, ""))
            f.required = False
            f.widget = forms.PasswordInput(render_value=False, attrs={
                "autocomplete": "new-password", "class": "vTextField",
                "placeholder": "•••••••• bewaard (leeg laten = niet wijzigen)" if bewaard else "plak hier de sleutel",
            })

        def clean(self):
            data = super().clean()
            if not data.get(veld) and self.instance.pk:
                data[veld] = getattr(type(self.instance).objects.get(pk=self.instance.pk), veld)
            return data

    GeheimForm.Meta.model = model
    return GeheimForm


class EnkelInstellingMixin:
    """Instellingen met maar één rij: titel 'Yesplan-instellingen' zonder 'wijzigen' en zonder dubbele ondertitel."""

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        extra = {"title": capfirst(self.model._meta.verbose_name), "subtitle": None, **(extra_context or {})}
        return super().changeform_view(request, object_id, form_url, extra)


@admin.register(YesplanSettings)
class YesplanSettingsAdmin(EnkelInstellingMixin, Strak):
    form = geheim_veld_form(YesplanSettings, "api_key")
    readonly_fields = ["status", "help_links"]
    fieldsets = [
        ("Status", {"fields": ["status", "help_links"]}),
        ("Verbinding", {"fields": ["base_url", "api_key", "cache_minutes"]}),
        ("Velden", {"fields": ["start_field", "end_field", "doors_keyword", "pause_end_keyword", "extra_keyword"]}),
        ("Filters en weergave", {"fields": ["title", "include_locations", "exclude_words", "exclude_statuses"]}),
    ]

    def has_add_permission(self, request):
        return False  # er is er altijd precies één: de lijst maakt hem zo nodig aan en opent hem

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = YesplanSettings.load()
        return HttpResponseRedirect(reverse("admin:signage_yesplansettings_change", args=[obj.pk]))

    @admin.display(description="status")
    def status(self, obj):
        if not (obj.base_url and obj.api_key):
            return "Nog niet ingesteld: vul het Yesplan-adres en de API-sleutel in."
        if obj.last_error:
            return format_html('<b style="color:#c62828">{}</b>', obj.last_error)
        if obj.last_success:
            return "Laatst gelukt: " + timezone.localtime(obj.last_success).strftime("%d-%m-%Y %H:%M")
        return "Nog niet opgehaald."

    @admin.display(description="gegevens")
    def help_links(self, obj):
        return format_html(
            '<a href="{}" target="_blank">dagoverzicht</a> · <a href="{}" target="_blank">Yesplan-velden</a>',
            reverse("api_dayoverview"),
            reverse("yesplan_explore"),
        )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        from django.core.cache import cache

        cache.clear()


@admin.register(OVSettings)
class OVSettingsAdmin(EnkelInstellingMixin, Strak):
    form = geheim_veld_form(OVSettings, "ns_api_key")
    readonly_fields = ["status"]
    fields = ["status", "station_code", "station_name", "ns_api_key"]

    def has_add_permission(self, request):
        return False  # er is er altijd precies één: de lijst maakt hem zo nodig aan en opent hem

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = OVSettings.load()
        return HttpResponseRedirect(reverse("admin:signage_ovsettings_change", args=[obj.pk]))

    @admin.display(description="status")
    def status(self, obj):
        from . import ov

        if not obj.ns_api_key:
            return "Nog geen NS-API-sleutel ingevuld."
        try:
            n = len(ov.fetch(obj))
            return f"Verbinding met NS werkt: {n} vertrekken gevonden voor {obj.station_name}."
        except ov.OVError as exc:
            return format_html('<b style="color:#c62828">{}</b>', exc)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        from django.core.cache import cache

        cache.delete(f"ov-{obj.station_code}")


class MediaFileForm(forms.ModelForm):
    class Meta:
        model = MediaFile
        fields = ["title", "file", "map", "categorieen"]
        widgets = {"categorieen": forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "title" in self.fields:  # niet bij alleen-bekijken (dan heeft het formulier geen velden)
            self.fields["title"].required = False
            self.fields["title"].widget.attrs["placeholder"] = "naam van het bestand"

    def clean_file(self):
        from . import media

        f = self.cleaned_data["file"]
        if f and not media.kind_for(f.name):
            raise forms.ValidationError("Alleen afbeeldingen (JPG, PNG, WebP, GIF) en video's (MP4).")
        return f


class MeerdereBestanden(forms.ClearableFileInput):
    allow_multiple_selected = True


class MeerdereBestandenField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MeerdereBestanden(attrs={"accept": "image/jpeg,image/png,image/webp,image/gif,video/mp4"}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            return [single(d, initial) for d in data]
        return [single(data, initial)]


class AanSlideshowVelden(forms.Form):
    """Bestanden meteen in een slideshow zetten (bestaande of nieuwe)."""
    slideshow = forms.ModelChoiceField(
        label="Toevoegen aan slideshow", queryset=Slideshow.objects.all(), required=False,
        empty_label="– geen, alleen in Media zetten –",
    )
    nieuwe_slideshow = forms.CharField(
        label="of nieuwe slideshow", required=False, max_length=150,
        widget=forms.TextInput(attrs={"placeholder": "naam, bijv. Kerst 2026"}),
    )

    def clean(self):
        data = super().clean()
        naam = (data.get("nieuwe_slideshow") or "").strip()
        if naam and data.get("slideshow"):
            self.add_error("nieuwe_slideshow", "Kies een bestaande slideshow óf vul een nieuwe naam in.")
        elif naam and Slideshow.objects.filter(name__iexact=naam).exists():
            self.add_error("nieuwe_slideshow", "Die naam bestaat al; kies hem hierboven.")
        return data

    def gekozen_slideshow(self):
        naam = (self.cleaned_data.get("nieuwe_slideshow") or "").strip()
        if naam:
            return Slideshow.objects.create(name=naam)
        return self.cleaned_data.get("slideshow")


def voeg_toe_aan_slideshow(mediafiles, show):
    """Achteraan in de slideshow, in de gegeven volgorde. Geeft het aantal toegevoegde dia's terug."""
    laatste = show.dias.order_by("-volgorde").values_list("volgorde", flat=True).first() or 0
    n = 0
    for mf in mediafiles:
        laatste += 10
        Dia.objects.create(slideshow=show, media=mf, volgorde=laatste)
        n += 1
    return n


class UploadForm(AanSlideshowVelden):
    bestanden = MeerdereBestandenField(label="Bestanden")
    map = forms.ModelChoiceField(label="In map", queryset=MediaMap.objects.all(), required=False,
                                 empty_label="– geen map –")
    nieuwe_map = forms.CharField(label="of nieuwe map", required=False, max_length=100,
                                 widget=forms.TextInput(attrs={"placeholder": "naam, bijv. Kerst"}))
    categorieen = forms.ModelMultipleChoiceField(label="Categorieën", queryset=MediaCategorie.objects.all(),
                                                 required=False, widget=forms.CheckboxSelectMultiple)
    field_order = ["bestanden", "map", "nieuwe_map", "categorieen", "slideshow", "nieuwe_slideshow"]

    def clean(self):
        data = super().clean()
        naam = (data.get("nieuwe_map") or "").strip()
        if naam and data.get("map"):
            self.add_error("nieuwe_map", "Kies een bestaande map óf vul een nieuwe naam in.")
        return data

    def gekozen_map(self):
        naam = (self.cleaned_data.get("nieuwe_map") or "").strip()
        if naam:
            return MediaMap.objects.get_or_create(name=naam)[0]
        return self.cleaned_data.get("map")

    def clean_bestanden(self):
        from . import media

        files = self.cleaned_data["bestanden"]
        fout = [f.name for f in files if not media.kind_for(f.name)]
        if fout:
            raise forms.ValidationError("Deze bestanden kunnen niet: " + ", ".join(fout) + ". Alleen JPG, PNG, WebP, GIF en MP4.")
        return files


def _media_in_gebruik(m):
    return (m.items.exists() or m.sjablonen.exists() or m.dias.exists()
            or m.overlay_dias.exists() or m.overlay_slideshows.exists())


def _naam(user):
    """Naam van een gebruiker als gewone tekst (geen link naar het gebruikersbeheer, dat niet iedereen mag zien)."""
    if not user:
        return "–"
    return user.get_full_name() or user.username


class GebruikFilter(admin.SimpleListFilter):
    """Om op te ruimen: welke bestanden nergens (meer) in staan."""
    title = "gebruik"
    parameter_name = "gebruik"

    def lookups(self, request, model_admin):
        return [("ja", "In gebruik"), ("nee", "Nergens gebruikt")]

    def queryset(self, request, queryset):
        from django.db.models import Q

        leeg = Q(items=None, sjablonen=None, dias=None, overlay_dias=None, overlay_slideshows=None)
        if self.value() == "nee":
            return queryset.filter(leeg)
        if self.value() == "ja":
            return queryset.exclude(leeg)
        return queryset


@admin.register(MediaFile)
class MediaFileAdmin(Strak):
    leeg = ("Nog geen media", "Upload hier foto's (JPG, PNG) en video's (MP4). Daarna kun je ze inplannen of in een slideshow zetten.", "Bestanden uploaden")
    leeg_url = "admin:signage_mediafile_upload"
    form = MediaFileForm
    list_display = ["thumb", "title", "map_col", "cats", "formaat", "grootte", "gebruikt"]
    list_display_links = ["thumb", "title"]
    list_filter = [GebruikFilter, "map", "categorieen", "kind", "created"]
    search_fields = ["title", "map__name", "categorieen__name"]
    readonly_fields = ["preview", "kind", "afmeting", "grootte", "gebruikt", "geupload_door", "created"]
    list_per_page = 50
    actions = ["aan_slideshow", "naar_map", "categorie_erbij"]

    @admin.display(description="categorieën")
    def cats(self, obj):
        return ", ".join(c.name for c in obj.categorieen.all()) or "–"

    @admin.display(description="map", ordering="map__name")
    def map_col(self, obj):
        return obj.map.name if obj.map_id else "–"

    @admin.display(description="formaat", ordering="width")
    def formaat(self, obj):
        """'Video · 1920 × 1080 · liggend' op één plek in plaats van drie kolommen."""
        soort = "Video" if obj.kind == "video" else "Afbeelding"
        if not obj.width:
            return soort
        return format_html('{}<br><small class="wt-klein">{} × {} · {}</small>', soort, obj.width, obj.height,
                           obj.stand)

    def changelist_view(self, request, extra_context=None):
        # Mappenbalk boven de lijst: klik op een map om alleen die bestanden te zien.
        huidig = request.GET.get("map__id__exact", "")
        zonder = request.GET.get("map__isnull") == "True"
        mappen = MediaMap.objects.annotate(n=Count("bestanden"))
        extra = {
            "wt_mappen": [{"pk": str(m.pk), "name": m.name, "n": m.n, "actief": huidig == str(m.pk)} for m in mappen],
            "wt_zonder_map": MediaFile.objects.filter(map__isnull=True).count(),
            "wt_map_alle": not huidig and not zonder,
            "wt_map_zonder": zonder,
        }
        return super().changelist_view(request, {**extra, **(extra_context or {})})

    @admin.action(description="Verplaatsen naar map", permissions=["change"])
    def naar_map(self, request, queryset):
        if "map_kiezen" in request.POST:
            naam = (request.POST.get("nieuwe_map") or "").strip()
            pk = request.POST.get("map")
            if naam:
                doel = MediaMap.objects.get_or_create(name=naam)[0]
            elif pk == "geen":
                doel = None
            else:
                doel = MediaMap.objects.filter(pk=pk).first() if pk and pk.isdigit() else None
                if not doel:
                    self.message_user(request, "Kies een map of vul een nieuwe naam in.", messages.ERROR)
                    return None
            n = queryset.update(map=doel)
            self.message_user(request, f"{n} bestand(en) verplaatst naar {doel.name if doel else 'geen map'}.",
                              messages.SUCCESS)
            return None
        return TemplateResponse(request, "admin/signage/mediafile/kiezen.html", {
            **self.admin_site.each_context(request),
            "title": "Verplaatsen naar map", "opts": self.model._meta, "bestanden": queryset.order_by("title"),
            "action": "naar_map", "knop": "map_kiezen", "keuzes": MediaMap.objects.all(), "keuze_naam": "map",
            "geen_optie": "– uit de map halen –", "nieuw_naam": "nieuwe_map", "nieuw_label": "of nieuwe map",
            "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
        })

    @admin.action(description="Categorie toevoegen", permissions=["change"])
    def categorie_erbij(self, request, queryset):
        if "categorie_kiezen" in request.POST:
            naam = (request.POST.get("nieuwe_categorie") or "").strip()
            pk = request.POST.get("categorie")
            if naam:
                cat = MediaCategorie.objects.get_or_create(name=naam)[0]
            else:
                cat = MediaCategorie.objects.filter(pk=pk).first() if pk and pk.isdigit() else None
            if not cat:
                self.message_user(request, "Kies een categorie of vul een nieuwe naam in.", messages.ERROR)
                return None
            for mf in queryset:
                mf.categorieen.add(cat)
            self.message_user(request, f"Categorie {cat.name} toegevoegd aan {queryset.count()} bestand(en).",
                              messages.SUCCESS)
            return None
        return TemplateResponse(request, "admin/signage/mediafile/kiezen.html", {
            **self.admin_site.each_context(request),
            "title": "Categorie toevoegen", "opts": self.model._meta, "bestanden": queryset.order_by("title"),
            "action": "categorie_erbij", "knop": "categorie_kiezen", "keuzes": MediaCategorie.objects.all(),
            "keuze_naam": "categorie", "geen_optie": "", "nieuw_naam": "nieuwe_categorie",
            "nieuw_label": "of nieuwe categorie", "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
        })

    @admin.action(description="Toevoegen aan een slideshow")
    def aan_slideshow(self, request, queryset):
        if not request.user.has_perm("signage.change_slideshow"):
            raise PermissionDenied
        form = AanSlideshowVelden(request.POST if "slideshow_kiezen" in request.POST else None)
        if "slideshow_kiezen" in request.POST and form.is_valid():
            show = form.gekozen_slideshow()
            if not show:
                form.add_error("slideshow", "Kies een slideshow of vul een nieuwe naam in.")
            else:
                n = voeg_toe_aan_slideshow(queryset.order_by("title"), show)
                self.message_user(request, f"{n} dia('s) toegevoegd aan {show.name}.", messages.SUCCESS)
                return HttpResponseRedirect(reverse("admin:signage_slideshow_change", args=[show.pk]))
        context = {
            **self.admin_site.each_context(request),
            "title": "Toevoegen aan een slideshow",
            "opts": self.model._meta,
            "form": form,
            "bestanden": queryset.order_by("title"),
            "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
        }
        return TemplateResponse(request, "admin/signage/mediafile/slideshow.html", context)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ["file", "title", "map", "categorieen"]
        return ["preview", "title", "file", "map", "categorieen", "kind", "afmeting", "grootte", "gebruikt", "geupload_door", "created"]

    @admin.display(description="geüpload door")
    def geupload_door(self, obj):
        return _naam(obj.uploaded_by)

    @admin.display(description="")
    def thumb(self, obj):
        if obj.kind == "image":
            return format_html('<img src="{}" class="wt-media-thumb" loading="lazy">', obj.file.url)
        return format_html('<video src="{}#t=1" class="wt-media-thumb" muted preload="metadata"></video>', obj.file.url)

    @admin.display(description="voorbeeld")
    def preview(self, obj):
        if obj.kind == "image":
            return format_html('<img src="{}" style="max-width:520px;max-height:520px;border-radius:6px">', obj.file.url)
        return format_html('<video src="{}" controls muted style="max-width:520px;max-height:520px"></video>', obj.file.url)

    @admin.display(description="afmeting")
    def afmeting(self, obj):
        return f"{obj.width} × {obj.height}" if obj.width else "–"

    @admin.display(description="grootte", ordering="size")
    def grootte(self, obj):
        from . import media

        return media.human_size(obj.size) if obj.size else "–"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("map").prefetch_related(
            "categorieen", "dias__slideshow", "overlay_dias__slideshow", "overlay_slideshows").annotate(
            n_items=Count("items", distinct=True), n_sj=Count("sjablonen", distinct=True))

    @admin.display(description="gebruikt in")
    def gebruikt(self, obj):
        n = getattr(obj, "n_items", None)
        n = obj.items.count() if n is None else n
        n_sj = getattr(obj, "n_sj", None)
        n_sj = obj.sjablonen.count() if n_sj is None else n_sj
        parts = []
        if n:
            parts.append(str(_aantal_link(n, obj.pk, "media")))
        if n_sj:
            parts.append(f"{n_sj} sjabloon" if n_sj == 1 else f"{n_sj} sjablonen")
        shows = sorted({d.slideshow.name for d in obj.dias.all()} | {d.slideshow.name for d in obj.overlay_dias.all()}
                       | {s.name for s in obj.overlay_slideshows.all()})
        if shows:
            parts.append(str(format_html("slideshow {}", ", ".join(shows))))
        return mark_safe(", ".join(parts)) if parts else "–"

    def save_model(self, request, obj, form, change):
        if not obj.uploaded_by_id:
            obj.uploaded_by = request.user
        if "file" in form.changed_data:
            obj.size = 0
            obj.width = obj.height = None
        super().save_model(request, obj, form, change)

    def delete_model(self, request, obj):
        if _media_in_gebruik(obj):
            self.message_user(request, f"'{obj}' wordt nog gebruikt en kan niet weg.", messages.ERROR)
            return
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        vrij = [m for m in queryset if not _media_in_gebruik(m)]
        bezet = queryset.count() - len(vrij)
        for m in vrij:
            m.delete()
        if bezet:
            self.message_user(request, f"{bezet} bestand(en) worden nog gebruikt en zijn blijven staan.", messages.WARNING)

    def get_urls(self):
        return [
            path("uploaden/", self.admin_site.admin_view(self.upload_view), name="signage_mediafile_upload"),
        ] + super().get_urls()

    def upload_view(self, request):
        if not self.has_add_permission(request):
            raise PermissionDenied
        form = UploadForm(request.POST or None, request.FILES or None)
        if request.method == "POST" and form.is_valid():
            nieuw = []
            doelmap = form.gekozen_map()
            for f in form.cleaned_data["bestanden"]:
                mf = MediaFile(file=f, map=doelmap, uploaded_by=request.user)
                mf.save()
                mf.categorieen.set(form.cleaned_data["categorieen"])
                nieuw.append(mf)
            show = form.gekozen_slideshow()
            if show:
                voeg_toe_aan_slideshow(nieuw, show)
                self.message_user(request, f"{len(nieuw)} bestand(en) toegevoegd aan Media en aan slideshow {show.name}.",
                                  messages.SUCCESS)
                return HttpResponseRedirect(reverse("admin:signage_slideshow_change", args=[show.pk]))
            self.message_user(request, f"{len(nieuw)} bestand(en) toegevoegd aan Media.", messages.SUCCESS)
            return HttpResponseRedirect(reverse("admin:signage_mediafile_changelist"))
        context = {
            **self.admin_site.each_context(request),
            "title": "Meerdere bestanden uploaden",
            "opts": self.model._meta,
            "form": form,
        }
        return TemplateResponse(request, "admin/signage/mediafile/uploaden.html", context)


class _MediaOrdeningAdmin(Strak):
    """Mappen en categorieën: beheerd vanaf de Media-pagina, niet als los menu-item."""

    list_display = ["name", "aantal"]
    search_fields = ["name"]

    def has_module_permission(self, request):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(n=Count("bestanden"))

    @admin.display(description="bestanden", ordering="n")
    def aantal(self, obj):
        return obj.n


@admin.register(MediaMap)
class MediaMapAdmin(_MediaOrdeningAdmin):
    pass


@admin.register(MediaCategorie)
class MediaCategorieAdmin(_MediaOrdeningAdmin):
    pass


@admin.register(Sjabloon)
class SjabloonAdmin(Strak):
    leeg = ("Nog geen sjablonen", "Een sjabloon is een vaste opmaak in de huisstijl (bewegwijzering, promotie, mededeling, menukaart of uitgang). Collega's vullen alleen de teksten in.", "Eerste sjabloon maken")
    list_display = ["name", "layout", "color", "gebruikt", "voorbeeld", "is_active"]
    list_filter = ["layout", "is_active"]
    search_fields = ["name", "notes"]
    autocomplete_fields = ["media"]
    fieldsets = [
        (None, {"fields": ["name", "layout", "color", "show_logo", "show_bar", "media", "is_active"]}),
        ("Standaardteksten", {"fields": ["kicker", "heading", "subheading", "info_rows"]}),
        (None, {"fields": ["notes"]}),
    ]
    actions = ["duplicate"]

    class Media:
        js = ["signage/admin-voorbeeld.js"]

    @admin.display(description="voorbeeld")
    def voorbeeld(self, obj):
        return voorbeeld_links(reverse("sjabloon_preview", args=[obj.pk]))

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(n_items=Count("items"))

    @admin.display(description="gebruikt in", ordering="n_items")
    def gebruikt(self, obj):
        n = getattr(obj, "n_items", None)
        return _aantal_link(obj.items.count() if n is None else n, obj.pk, "sjabloon")

    def delete_model(self, request, obj):
        if obj.items.exists():
            self.message_user(request, "Dit sjabloon wordt nog gebruikt. Zet het op niet-actief in plaats van verwijderen.",
                              messages.ERROR)
            return
        super().delete_model(request, obj)

    @admin.action(description="Kopie maken", permissions=["add"])
    def duplicate(self, request, queryset):
        for sj in queryset:
            sj.pk = None
            sj.name = f"{sj.name} (kopie)"
            sj.save()
        self.message_user(request, f"{queryset.count()} sjabloon/sjablonen gekopieerd.")


class RSSFeedForm(forms.ModelForm):
    class Meta:
        model = RSSFeed
        fields = "__all__"

    def clean_url(self):
        from . import rss

        url = self.cleaned_data["url"]
        try:
            rss.fetch(url)
        except rss.RSSError as exc:
            raise forms.ValidationError(f"Deze feed werkt niet: {exc}") from exc
        return url


@admin.register(RSSFeed)
class RSSFeedAdmin(Strak):
    leeg = ("Nog geen RSS-feeds", "Voeg een nieuwsfeed toe, bijvoorbeeld https://feeds.nos.nl/nosnieuwsalgemeen. Daarna kun je bij Planning het nieuws op een scherm zetten.", "Feed toevoegen")
    form = RSSFeedForm
    list_display = ["name", "url_kort", "gebruikt", "is_active"]
    list_editable = ["is_active"]
    search_fields = ["name", "url"]
    fields = ["name", "url", "is_active", "notes", "laatste_berichten"]
    readonly_fields = ["laatste_berichten"]

    @admin.display(description="adres", ordering="url")
    def url_kort(self, obj):
        return format_html('<a href="{0}" target="_blank" rel="noopener">{1}</a>', obj.url,
                           obj.url if len(obj.url) < 60 else obj.url[:57] + "…")

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(n_items=Count("items"))

    @admin.display(description="gebruikt in", ordering="n_items")
    def gebruikt(self, obj):
        n = getattr(obj, "n_items", None)
        return _aantal_link(obj.items.count() if n is None else n, obj.pk, "rss_feed")

    @admin.display(description="laatste berichten")
    def laatste_berichten(self, obj):
        from . import rss

        if not obj.pk:
            return "Verschijnt na opslaan."
        data = rss.feed(obj.url, 5)
        if data.get("error"):
            return format_html('<b style="color:#c62828">{}</b>', data["error"])
        items = "".join(str(format_html("<li>{}</li>", i["title"])) for i in data["items"])
        return mark_safe(f'<b>{escape(data.get("feed_title", ""))}</b><ul style="margin:6px 0 0 18px">{items}</ul>')

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        from django.core.cache import cache

        cache.delete("rss-" + obj.url)

    def delete_model(self, request, obj):
        if obj.items.exists():
            self.message_user(request, "Deze feed wordt nog gebruikt bij inhoud en kan niet weg.", messages.ERROR)
            return
        super().delete_model(request, obj)


# ---- Agenda als eerste onderdeel in het menu links en op de startpagina ----
_standaard_app_list = admin.site.get_app_list


@admin.register(WegwijsRegel)
class WegwijsRegelAdmin(Strak):
    """Welke schermen (of schermgroepen) bewegwijzering tonen, met de pijl per zaal."""

    list_display = ["zaal", "waar", "pijl", "info_kort", "uitgang_pijl"]
    list_display_links = ["zaal", "waar"]
    list_editable = ["pijl", "uitgang_pijl"]
    list_filter = ["zaal", "group", "screen"]
    fields = ["zaal", "screen", "group", "pijl", "info_rows", "uitgang_pijl"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("zaal", "screen", "group")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "zaal":
            kwargs["queryset"] = YesplanZaal.objects.filter(is_active=True)
        if db_field.name == "screen":
            kwargs["queryset"] = Screen.objects.filter(is_active=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        hints = {"screen": "één scherm", "group": "of alle schermen in een groep",
                 "info_rows": "Ingang: F (één regel per blok; tijden komen uit Yesplan)"}
        for name, hint in hints.items():
            if name in form.base_fields:
                form.base_fields[name].help_text = hint
        return form

    @admin.display(description="scherm of groep")
    def waar(self, obj):
        return obj.screen.name if obj.screen_id else f"Groep {obj.group.name}"

    @admin.display(description="informatieregels")
    def info_kort(self, obj):
        return " · ".join(l.strip() for l in obj.info_rows.splitlines() if l.strip()) or "-"


def _link(name, url):
    return {"name": name, "object_name": name.title().replace(" ", ""), "perms": {"view": True},
            "admin_url": url, "add_url": None, "view_only": True}


# Volgorde binnen het blok Narrowcasting
# De route: Agenda (overzicht) › Planning (wat, waar, wanneer) › Slideshows › Media › Sjablonen, daarna de schermen.
NARROWCASTING_VOLGORDE = ["Agenda", "Bewegwijzering", "WegwijsRegel", "ContentItem", "Slideshow", "MediaFile", "Sjabloon", "Screen", "ScreenGroup", "RSSFeed", "OVSettings"]


def _app_list_met_agenda(request, app_label=None):
    apps = _standaard_app_list(request, app_label)
    if app_label is None and request.user.is_active and request.user.is_staff:
        yesplan_models = []
        for app in apps:
            if app["app_label"] == "signage":
                yesplan_models = [m for m in app["models"] if m["object_name"] in ("YesplanSettings", "YesplanZaal")]
                # Schermen zoeken zit als knop op de Schermen-pagina
                extra = [_link("Agenda", reverse("agenda"))] if request.user.has_perm("signage.view_contentitem") else []
                if request.user.has_perm("signage.view_bewegwijzeringbesluit"):
                    extra.append(_link("Bewegwijzering", reverse("bewegwijzering")))
                models = [m for m in app["models"] if m not in yesplan_models] + extra
                orde = {n: i for i, n in enumerate(NARROWCASTING_VOLGORDE)}
                app["models"] = sorted(models, key=lambda m: orde.get(m["object_name"], 99))
        apps = [a for a in apps if a["models"]]
        yesplan = {
            "name": "Yesplan",
            "app_label": "yesplan",
            "app_url": yesplan_models[0]["admin_url"] if yesplan_models else reverse("agenda"),
            "has_module_perms": True,
            "models": yesplan_models,
        }
        # Volgorde in het menu: Narrowcasting, Yesplan, daarna de rest (gebruikers en groepen).
        eerst = [a for a in apps if a["app_label"] == "signage"]
        rest = [a for a in apps if a["app_label"] != "signage"]
        apps = eerst + ([yesplan] if yesplan_models else []) + rest
    return apps


admin.site.get_app_list = _app_list_met_agenda

_standaard_index = admin.site.index


def _index_met_overzicht(request, extra_context=None):
    """Startpagina met snelknoppen, meldingen en wat er nu op elk scherm staat (zie startpagina.py)."""
    from . import startpagina

    return _standaard_index(request, {**startpagina.context(request), **(extra_context or {})})


admin.site.index = _index_met_overzicht

from .inloggen import InlogForm  # noqa: E402

admin.site.login_form = InlogForm  # na te veel verkeerde wachtwoorden een kwartier wachten


class DiaInline(admin.TabularInline):
    model = Dia
    extra = 1
    fields = ["volgorde", "media", "inhoud", "duur", "overgang", "overlay", "overlay_tekst", "tekst_positie", "dia_voorbeeld"]
    readonly_fields = ["dia_voorbeeld"]
    autocomplete_fields = ["media", "overlay"]
    classes = ["wt-dias"]

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = _alleen_plusje(super().formfield_for_dbfield(db_field, request, **kwargs))
        if db_field.name == "inhoud" and field is not None and isinstance(field.widget, RelatedFieldWidgetWrapper):
            field.widget.can_add_related = False  # content maak je bij Planning, niet vanuit een dia
        return field

    @admin.display(description="")
    def dia_voorbeeld(self, obj):
        if obj and obj.media_id and obj.media.kind == "image":
            return format_html('<img src="{}" style="max-height:60px;max-width:110px">', obj.media.file.url)
        if obj and obj.inhoud_id:
            return obj.inhoud.get_kind_display()
        return ""

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "inhoud":
            kwargs["queryset"] = ContentItem.objects.exclude(kind=ContentItem.KIND_SLIDESHOW).order_by("title")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(Slideshow)
class SlideshowAdmin(Strak):
    leeg = ("Nog geen slideshows", "Een slideshow is een reeks foto's, video's of sjablonen die na elkaar afspelen. Tip: bij Media kun je meerdere bestanden in één keer uploaden en meteen in een nieuwe slideshow zetten.", "Eerste slideshow maken")
    list_display = ["thumb", "name", "aantal", "ingepland", "voorbeeld"]
    list_display_links = ["thumb", "name"]
    search_fields = ["name"]
    fields = ["name", "standaard_duur", "overgang", "overlay", "notes", "voorbeeld"]
    autocomplete_fields = ["overlay"]
    readonly_fields = ["voorbeeld"]
    inlines = [DiaInline]

    class Media:
        js = ["signage/admin-dias.js"]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related(
            "dias__media", "dias__inhoud", "items__groups", "items__screens")

    @admin.display(description="")
    def thumb(self, obj):
        for d in obj.dias.all():
            if d.media and d.media.kind == "image":
                return format_html('<img src="{}" class="wt-thumb" loading="lazy" alt="">', d.media.file.url)
        return format_html('<span class="wt-thumb-ico">🎞️</span>')

    @admin.display(description="dia's en speelduur")
    def aantal(self, obj):
        dias = list(obj.dias.all())
        if not dias:
            return format_html('<span class="wt-label wt-label-fout">leeg</span>')
        seconden, videos = 0, 0
        for d in dias:
            if d.duur:
                seconden += d.duur
            elif d.inhoud_id:
                seconden += d.inhoud.duration or obj.standaard_duur
            elif d.media and d.media.kind == "video":
                videos += 1  # speelt tot het eind; lengte weten we niet
            else:
                seconden += obj.standaard_duur
        tekst = "1 dia" if len(dias) == 1 else f"{len(dias)} dia's"
        duur = f"{seconden // 60}:{seconden % 60:02d} min" if seconden >= 60 else f"{seconden} s"
        if videos:
            duur = (f"{duur} + " if seconden else "") + ("1 video" if videos == 1 else f"{videos} video's")
        return format_html('{}<br><small class="wt-klein">{}</small>', tekst, duur)

    @admin.display(description="ingepland op")
    def ingepland(self, obj):
        namen = sorted({g.name for i in obj.items.all() for g in i.groups.all()} |
                       {s.name for i in obj.items.all() for s in i.screens.all()})
        if namen:
            return ", ".join(namen)
        return format_html('<a href="{}?kind=slideshow&slideshow={}&title={}">nog nergens: inplannen</a>',
                           reverse("admin:signage_contentitem_add"), obj.pk, obj.name)

    @admin.display(description="voorbeeld")
    def voorbeeld(self, obj):
        if not obj or not obj.pk:
            return "Verschijnt na opslaan."
        return voorbeeld_links(reverse("slideshow_preview", args=[obj.pk]))


from . import rechten  # noqa: E402,F401  Groepen met het vinkjesscherm voor rechten
