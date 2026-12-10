import secrets
from pathlib import Path
from datetime import timedelta

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

ORIENTATION_CHOICES = [
    ("portrait", "Staand (1080 × 1920)"),
    ("landscape", "Liggend (1920 × 1080)"),
]

WEEKDAY_CHOICES = [
    ("1", "ma"),
    ("2", "di"),
    ("3", "wo"),
    ("4", "do"),
    ("5", "vr"),
    ("6", "za"),
    ("7", "zo"),
]

ONLINE_AFTER = timedelta(minutes=3)


class YesplanZaal(models.Model):
    """Een zaal (locatie) uit Yesplan. Wordt opgehaald uit Yesplan, de schermnaam kun je zelf aanpassen."""

    yesplan_id = models.CharField("Yesplan-nummer", max_length=60, unique=True)
    code = models.CharField("code in Yesplan", max_length=100, blank=True)
    description = models.CharField("omschrijving in Yesplan", max_length=255, blank=True)
    display_name = models.CharField(
        "naam op het scherm", max_length=100, blank=True, help_text="Zo staat de zaal in het dagoverzicht."
    )
    is_active = models.BooleanField(
        "tonen in keuzelijsten", default=True, help_text="Uitzetten voor kleedkamers, vergaderruimtes en dergelijke."
    )
    volgorde = models.PositiveIntegerField(
        "volgorde", default=100,
        help_text="Lager getal staat hoger in het dagoverzicht. Zelfde getal: op aanvangstijd.",
    )

    class Meta:
        verbose_name = "Yesplan-zaal"
        verbose_name_plural = "Yesplan-zalen"
        ordering = ["volgorde", "code"]

    def __str__(self):
        return self.screen_name

    @property
    def screen_name(self):
        return self.display_name or self.description or self.code or self.yesplan_id

    def sort_key(self):
        return (self.volgorde, self.screen_name.lower())

    @staticmethod
    def default_display_name(code, description):
        """'Wilminktheater - Urenco Zaal' wordt 'Urenco Zaal': iedereen kent de zalen bij naam."""
        name = (description or code or "").strip()
        for prefix in ("Wilminktheater", "Muziekcentrum"):
            if name.lower().startswith(prefix.lower()):
                rest = name[len(prefix):].lstrip(" -–").strip()
                if rest:
                    name = rest[0].upper() + rest[1:]
                break
        return name


ZAAL_HELP = (
    "Het dagoverzicht op dit scherm toont alleen voorstellingen in deze zalen. "
    "Leeg = de zalen van de schermgroep, en als die ook leeg is: alle zalen."
)


class ScreenGroup(models.Model):
    name = models.CharField("naam", max_length=100, unique=True)
    description = models.CharField("omschrijving", max_length=255, blank=True)
    editor_groups = models.ManyToManyField(
        Group,
        verbose_name="afdelingen die inhoud mogen plaatsen",
        blank=True,
        help_text=(
            "Gebruikers in deze afdelingen (bijv. Horeca) mogen inhoud op deze schermgroep zetten. "
            "Techniek en Marketing mogen dat altijd."
        ),
    )
    zalen = models.ManyToManyField(
        YesplanZaal,
        verbose_name="zalen",
        blank=True,
        related_name="screen_groups",
        help_text="Het dagoverzicht op de schermen in deze groep toont alleen voorstellingen in deze zalen. Leeg = alle zalen.",
    )

    class Meta:
        verbose_name = "schermgroep"
        verbose_name_plural = "schermgroepen"
        ordering = ["name"]

    def __str__(self):
        return self.name


def _new_key():
    return secrets.token_hex(4)


# Woorden die al een eigen pagina hebben en dus geen schermcode mogen zijn
GERESERVEERDE_CODES = {"beheer", "beheer-hulp", "player", "api", "voorbeeld", "gezond", "static", "media", "tizen"}


class Screen(models.Model):
    name = models.CharField("naam", max_length=100)
    key = models.SlugField(
        "schermcode",
        max_length=60,
        unique=True,
        blank=True,
        help_text="Komt in het webadres van het scherm, bijv. /player/artiesteningang/. Laat leeg om automatisch te maken.",
    )
    group = models.ForeignKey(
        ScreenGroup,
        verbose_name="schermgroep",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="screens",
    )
    orientation = models.CharField("oriëntatie", max_length=10, choices=ORIENTATION_CHOICES, default="portrait")
    rotation = models.PositiveSmallIntegerField(
        "beeld draaien (graden)",
        choices=[(0, "niet draaien"), (90, "90° rechtsom"), (180, "180°"), (270, "90° linksom")],
        default=0,
        help_text="Alleen nodig als het scherm zelf het beeld niet kan draaien (staand ophangen met URL Launcher).",
    )
    location = models.CharField("locatie", max_length=150, blank=True,
                                help_text="Waar hangt het scherm? Bijv. 'Artiesteningang, begane grond' of 'Foyer bar boven'.")
    model = models.CharField("type scherm", max_length=60, blank=True, help_text="Bijv. Samsung QB43C")
    ip_address = models.GenericIPAddressField(
        "vast IP-adres",
        null=True,
        blank=True,
        help_text="Nodig om het scherm op afstand aan/uit te zetten en te herstarten (Samsung MDC, poort 1515).",
    )
    mdc_pin = models.CharField(
        "MDC-pincode", max_length=8, default="0000", blank=True,
        help_text="Pincode van het beveiligde MDC-protocol op het scherm. Samsung-standaard is 0000.",
    )
    mdc_id = models.PositiveSmallIntegerField(
        "MDC-nummer (ID)", null=True, blank=True,
        help_text="Leeg laten werkt bijna altijd. Alleen invullen als het scherm een vast ID heeft en je een bevestiging wilt.",
    )
    auto_power = models.BooleanField(
        "automatisch aan/uit", default=False,
        help_text="Zet het scherm uit als er niets voor gepland staat, en een paar minuten voor het volgende item "
                  "weer aan. Werkt via MDC: vul het IP-adres in en zet op het scherm MDC en netwerk-standby aan.",
    )
    brightness = models.PositiveSmallIntegerField(
        "helderheid",
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="0 is het donkerst, 100 het felst. Leeg laten wijzigt het scherm niet. "
                  "Gaat via het Samsung-protocol (MDC), hetzelfde als aan/uit.",
    )
    notes = models.TextField("notities", blank=True)
    is_active = models.BooleanField("actief", default=True)
    zalen = models.ManyToManyField(
        YesplanZaal, verbose_name="zalen", blank=True, related_name="screens", help_text=ZAAL_HELP
    )

    # Wordt door de schermpagina bijgehouden
    last_seen = models.DateTimeField("laatst gezien", null=True, blank=True, editable=False)
    last_ip = models.GenericIPAddressField("laatste IP-adres", null=True, blank=True, editable=False)
    last_user_agent = models.CharField("webbrowser van het scherm", max_length=300, blank=True, editable=False)
    reload_token = models.CharField(max_length=16, default=_new_key, editable=False)
    identify_until = models.DateTimeField("testbeeld tot", null=True, blank=True, editable=False)
    power_state = models.CharField("laatst gestuurd", max_length=10, blank=True, editable=False)
    power_note = models.CharField("aan/uit-melding", max_length=255, blank=True, editable=False)

    class Meta:
        verbose_name = "scherm"
        verbose_name_plural = "schermen"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.key in GERESERVEERDE_CODES:
            raise ValidationError({"key": f"'{self.key}' is al in gebruik door het systeem. Kies een andere schermcode."})

    def save(self, *args, **kwargs):
        if not self.key:
            base = slugify(self.name) or "scherm"
            if base in GERESERVEERDE_CODES:
                base = f"{base}-scherm"
            key = base
            n = 2
            while Screen.objects.filter(key=key).exclude(pk=self.pk).exists():
                key = f"{base}-{n}"
                n += 1
            self.key = key
        super().save(*args, **kwargs)

    @property
    def is_online(self):
        return bool(self.last_seen and timezone.now() - self.last_seen < ONLINE_AFTER)

    def agenda_zalen(self):
        """De zalen voor het dagoverzicht op dit scherm. Leeg = alle zalen."""
        own = list(self.zalen.all())
        if own:
            return own
        if self.group_id:
            return list(self.group.zalen.all())
        return []

    IDENTIFY_SECONDS = 12 * 3600  # blijft staan tot "Testbeeld uit", uiterlijk 12 uur

    @property
    def identifying(self):
        return bool(self.identify_until and self.identify_until > timezone.now())

    def identify(self, on=True):
        """Testbeeld met naam en gegevens tonen, zodat je het scherm in het gebouw terugvindt."""
        self.identify_until = timezone.now() + timedelta(seconds=self.IDENTIFY_SECONDS) if on else None
        self.save(update_fields=["identify_until"])

    def request_reload(self):
        self.reload_token = _new_key()
        self.save(update_fields=["reload_token"])


class MediaMap(models.Model):
    """Een map voor media. Eén laag: mappen hebben geen submappen."""

    name = models.CharField("naam", max_length=100, unique=True)

    class Meta:
        verbose_name = "map"
        verbose_name_plural = "mappen"
        ordering = ["name"]

    def __str__(self):
        return self.name


class MediaCategorie(models.Model):
    """Categorie (label) voor media; een bestand kan in meerdere categorieën zitten."""

    name = models.CharField("naam", max_length=60, unique=True)

    class Meta:
        verbose_name = "categorie"
        verbose_name_plural = "categorieën"
        ordering = ["name"]

    def __str__(self):
        return self.name


class MediaFile(models.Model):
    KIND_CHOICES = [("image", "Afbeelding"), ("video", "Video")]

    title = models.CharField("naam", max_length=150)
    file = models.FileField("bestand", upload_to="media/%Y/%m/")
    kind = models.CharField("soort", max_length=10, choices=KIND_CHOICES, editable=False, default="image")
    width = models.PositiveIntegerField("breedte", null=True, blank=True, editable=False)
    height = models.PositiveIntegerField("hoogte", null=True, blank=True, editable=False)
    size = models.PositiveBigIntegerField("grootte", default=0, editable=False)
    map = models.ForeignKey(MediaMap, verbose_name="map", null=True, blank=True, on_delete=models.SET_NULL,
                            related_name="bestanden")
    categorieen = models.ManyToManyField(MediaCategorie, verbose_name="categorieën", blank=True,
                                         related_name="bestanden")
    uploaded_by = models.ForeignKey(
        "auth.User", verbose_name="geüpload door", null=True, blank=True, on_delete=models.SET_NULL, editable=False
    )
    created = models.DateTimeField("geüpload", auto_now_add=True)

    class Meta:
        verbose_name = "mediabestand"
        verbose_name_plural = "media"
        ordering = ["-created"]

    def __str__(self):
        return self.title

    @property
    def stand(self):
        if not (self.width and self.height):
            return ""
        if abs(self.width - self.height) < min(self.width, self.height) * 0.05:
            return "vierkant"
        return "staand" if self.height > self.width else "liggend"

    def detect(self):
        from . import media

        self.kind = media.kind_for(self.file.name) or self.kind
        try:
            self.size = self.file.size
        except (OSError, ValueError):
            pass
        read = media.image_size if self.kind == "image" else media.video_size
        if not getattr(self.file, "_committed", True):
            # Nog niet opgeslagen upload: lezen zonder het bestand te sluiten.
            dims = read(self.file.file)
        else:
            try:
                f = self.file.open("rb")
            except (OSError, ValueError):
                return
            try:
                dims = read(f)
            finally:
                f.close()
        if dims:
            self.width, self.height = dims

    def save(self, *args, **kwargs):
        if self.file and (not self.size or not self.width):
            self.detect()
        if not self.title and self.file:
            self.title = Path(self.file.name).stem.replace("_", " ").replace("-", " ")[:150]
        super().save(*args, **kwargs)


ARROW_CHOICES = [
    ("", "geen pijl"),
    ("up", "↑ rechtdoor / omhoog"),
    ("left", "← links"),
    ("right", "→ rechts"),
    ("down", "↓ omlaag"),
    ("up-left", "↖ links voor"),
    ("up-right", "↗ rechts voor"),
]


class Sjabloon(models.Model):
    LAYOUT_CHOICES = [
        ("wayfinding", "Bewegwijzering / welkom: foto, kop en informatieregels"),
        ("promotie", "Promotie: grote foto met titel"),
        ("mededeling", "Mededeling: grote tekst op een kleurvlak"),
        ("menukaart", "Menukaart / aanbieding: kop en prijslijst"),
        ("uitgang", "Uitgang: grote pijl met tekst"),
    ]
    COLOR_CHOICES = [
        ("paars", "Paars (huisstijl)"),
        ("lavendel", "Lavendel (licht)"),
        ("rood", "Rood"),
        ("donker", "Donker"),
        ("wit", "Wit"),
    ]

    name = models.CharField("naam", max_length=100)
    layout = models.CharField("opmaak", max_length=20, choices=LAYOUT_CHOICES, default="wayfinding")
    color = models.CharField("kleur", max_length=20, choices=COLOR_CHOICES, default="paars")
    show_logo = models.BooleanField("logo tonen", default=True)
    show_bar = models.BooleanField("paarse balk onderaan", default=True)
    media = models.ForeignKey(
        MediaFile, verbose_name="standaardfoto", null=True, blank=True, on_delete=models.PROTECT,
        related_name="sjablonen", limit_choices_to={"kind": "image"},
        help_text="Wordt gebruikt als de inhoud zelf geen foto heeft.",
    )
    kicker = models.CharField("standaard bovenregel", max_length=100, blank=True)
    heading = models.CharField("standaard kop", max_length=100, blank=True)
    subheading = models.CharField("standaard onderregel", max_length=200, blank=True)
    info_rows = models.TextField(
        "standaard informatieregels", blank=True,
        help_text="Eén regel per blok, label en waarde gescheiden door een dubbele punt. Bijv. Ingang: F",
    )
    notes = models.TextField("uitleg voor collega's", blank=True, help_text="Waarvoor is dit sjabloon bedoeld?")
    is_active = models.BooleanField("actief", default=True)

    class Meta:
        verbose_name = "sjabloon"
        verbose_name_plural = "sjablonen"
        ordering = ["name"]

    def __str__(self):
        return self.name


class RSSFeed(models.Model):
    name = models.CharField("naam", max_length=100, help_text="Bijv. 'NOS Algemeen' of 'Tubantia Enschede'.")
    url = models.URLField("adres van de feed", max_length=500, unique=True,
                          help_text="Bijv. https://feeds.nos.nl/nosnieuwsalgemeen")
    is_active = models.BooleanField("actief", default=True)
    notes = models.TextField("notities", blank=True)

    class Meta:
        verbose_name = "RSS-feed"
        verbose_name_plural = "RSS-feeds"
        ordering = ["name"]

    def __str__(self):
        return self.name


class ContentItem(models.Model):
    KIND_IMAGE = "image"
    KIND_VIDEO = "video"
    KIND_WEBPAGE = "webpage"
    KIND_TEMPLATE = "template"
    KIND_DAYOVERVIEW = "dayoverview"
    KIND_RSS = "rss"
    KIND_OV = "ov"
    KIND_SLIDESHOW = "slideshow"
    KIND_CHOICES = [
        (KIND_SLIDESHOW, "Slideshow (gemaakt bij Slideshows)"),
        (KIND_IMAGE, "Afbeelding (JPG/PNG)"),
        (KIND_VIDEO, "Video (MP4)"),
        (KIND_WEBPAGE, "Webpagina"),
        (KIND_TEMPLATE, "Huisstijl-sjabloon (bewegwijzering, promotie, mededeling, menukaart, uitgang)"),
        (KIND_DAYOVERVIEW, "Dagoverzicht uit Yesplan (automatisch)"),
        (KIND_RSS, "Nieuws uit een RSS-feed (automatisch)"),
        (KIND_OV, "OV-info: vertrektijden treinen (automatisch)"),
    ]

    title = models.CharField("titel (intern)", max_length=150)
    kind = models.CharField("soort", max_length=20, choices=KIND_CHOICES, default=KIND_IMAGE)
    is_active = models.BooleanField("actief", default=True)

    file = models.FileField(
        "of nieuw bestand uploaden",
        upload_to="media/%Y/%m/",
        blank=True,
        help_text="Komt na opslaan vanzelf ook in Media te staan.",
    )
    slideshow = models.ForeignKey(
        "Slideshow", verbose_name="slideshow", null=True, blank=True, on_delete=models.PROTECT, related_name="items",
        help_text="Bij slideshow: kies welke. De dia's spelen na elkaar af, met de planning hieronder.",
    )
    sjabloon = models.ForeignKey(
        Sjabloon, verbose_name="sjabloon", null=True, blank=True, on_delete=models.PROTECT, related_name="items",
        limit_choices_to={"is_active": True},
        help_text="Bij huisstijl-sjabloon: kies de opmaak. Lege tekstvelden nemen de standaardtekst van het sjabloon over.",
    )
    media = models.ForeignKey(
        MediaFile, verbose_name="uit de mediabibliotheek", null=True, blank=True, on_delete=models.PROTECT,
        related_name="items", help_text="Kies een afbeelding of video uit Media. Nieuwe bestanden upload je eerst bij Media.",
    )
    yesplan_event = models.CharField("voorstelling (Yesplan-id)", max_length=64, blank=True, editable=False)
    yesplan_day = models.DateField("dag van de voorstelling", null=True, blank=True, editable=False)
    arrow = models.CharField("pijl", max_length=10, choices=ARROW_CHOICES, blank=True,
                             help_text="Bij bewegwijzering en uitgang: welke kant op?")
    url = models.URLField(
        "webadres", blank=True, max_length=500,
        help_text="Het adres van de webpagina, bijv. https://www.wilminktheater.nl",
    )
    rss_feed = models.ForeignKey(
        RSSFeed, verbose_name="RSS-feed", null=True, blank=True, on_delete=models.PROTECT, related_name="items",
        help_text="Bij RSS: kies een feed. Nieuwe feeds voeg je toe bij Narrowcasting › RSS-feeds.",
    )
    rss_count = models.PositiveSmallIntegerField(
        "aantal regels", default=5,
        help_text="Bij RSS: aantal berichten (1 tot 10). Bij OV-info: aantal vertrektijden (1 tot 12).",
    )

    # Velden voor het huisstijl-sjabloon
    kicker = models.CharField("bovenregel", max_length=100, blank=True, help_text="Bijv. 'Vandaag in de Pay zaal:'")
    heading = models.CharField("kop", max_length=100, blank=True, help_text="Bijv. 'CATS'. Bij RSS: de titel boven het nieuws (leeg = naam van de feed).")
    subheading = models.CharField("onderregel", max_length=200, blank=True)
    info_rows = models.TextField(
        "informatieregels",
        blank=True,
        help_text="Eén regel per blok, label en waarde gescheiden door een dubbele punt. Bijv.<br>"
        "Ingang: F<br>Rijen: 1 t/m 10<br>Stoelen: 10 t/m 32",
    )

    duration = models.PositiveIntegerField(
        "tijdsduur (seconden)", default=10, help_text="Bij video: 0 = de hele video afspelen."
    )
    orientation = models.CharField(
        "geschikt voor",
        max_length=10,
        choices=[("all", "Staand én liggend")] + ORIENTATION_CHOICES,
        default="all",
    )

    # Planning
    groups = models.ManyToManyField(ScreenGroup, verbose_name="schermgroepen", blank=True, related_name="items")
    screens = models.ManyToManyField(
        Screen,
        verbose_name="losse schermen",
        blank=True,
        related_name="items",
        help_text="Optioneel: ook (of alleen) op deze schermen tonen.",
    )
    start = models.DateTimeField(
        "vanaf", null=True, blank=True,
        help_text="Begin van de hele periode (leeg = direct). De tijd geldt alleen voor die eerste dag. "
                  "Elke dag op vaste uren? Gebruik dan 'dagelijks van' en 'dagelijks tot'.",
    )
    end = models.DateTimeField(
        "tot en met", null=True, blank=True,
        help_text="Einde van de hele periode (leeg = geen einddatum). De tijd geldt alleen voor die laatste dag.",
    )
    weekdays = models.CharField(
        "dagen", max_length=7, default="1234567", blank=True, help_text="Op welke dagen van de week."
    )
    time_from = models.TimeField(
        "dagelijks van", null=True, blank=True,
        help_text="Elke dag binnen de periode vanaf deze tijd te zien (leeg = hele dag).",
    )
    time_to = models.TimeField(
        "dagelijks tot", null=True, blank=True,
        help_text="Elke dag tot deze tijd. Mag over middernacht heen, bijv. 18:00 tot 01:00.",
    )
    order = models.IntegerField("volgorde", default=100, help_text="Lager getal komt eerder.")

    created_by = models.ForeignKey(
        "auth.User", verbose_name="gemaakt door", null=True, blank=True, on_delete=models.SET_NULL, editable=False
    )
    created = models.DateTimeField("gemaakt", auto_now_add=True)
    modified = models.DateTimeField("gewijzigd", auto_now=True)

    class Meta:
        verbose_name = "planning"
        verbose_name_plural = "planning"
        ordering = ["order", "title"]
        permissions = [("manage_all_content", "Mag inhoud op alle schermgroepen plaatsen")]

    def plays_at(self, moment):
        """Staat dit item op dit moment op het scherm? Zelfde regels als de player (player.js: isPlayable)."""
        if not self.is_active:
            return False
        if self.start and self.start > moment:
            return False
        if self.end and self.end < moment:
            return False
        local = timezone.localtime(moment)
        if str(local.isoweekday()) not in (self.weekdays or "1234567"):
            return False
        if self.time_from or self.time_to:
            t = local.strftime("%H:%M")
            van = self.time_from.strftime("%H:%M") if self.time_from else "00:00"
            tot = self.time_to.strftime("%H:%M") if self.time_to else "24:00"
            if van <= tot:
                return van <= t < tot
            return t >= van or t < tot  # over middernacht heen
        return True

    def __str__(self):
        return self.title

    def _sj(self):
        # Ook een nog niet opgeslagen sjabloon (voorbeeld in het beheer) meenemen.
        if self.sjabloon_id or self._state.fields_cache.get("sjabloon") is not None:
            return self.sjabloon
        return None

    def source_file(self):
        """Het bestand dat het scherm toont: uit Media, los geüpload, of de standaardfoto van het sjabloon."""
        if self.media_id:
            return self.media.file
        if self.file:
            return self.file
        sj = self._sj()
        if self.kind == self.KIND_TEMPLATE and sj and sj.media_id:
            return sj.media.file
        return None

    def text(self, field):
        value = getattr(self, field)
        sj = self._sj()
        if not value and sj:
            value = getattr(sj, field)
        return value

    def info_rows_list(self):
        rows = []
        for line in self.text("info_rows").splitlines():
            if not line.strip():
                continue
            label, sep, value = line.partition(":")
            rows.append({"label": label.strip(), "value": value.strip()} if sep else {"label": "", "value": label.strip()})
        return rows

    def status_text(self):
        now = timezone.now()
        if not self.is_active:
            return "uit"
        if self.end and self.end < now:
            return "verlopen"
        if self.start and self.start > now:
            return "gepland"
        return "loopt"


class YesplanSettings(models.Model):
    """Eén rij met de instellingen voor de Yesplan-koppeling."""

    base_url = models.URLField(
        "Yesplan-adres", blank=True, help_text="Bijv. https://wilminktheater.yesplan.nl (zonder /api)"
    )
    api_key = models.CharField("koppelsleutel (API-sleutel)", max_length=200, blank=True)
    start_field = models.CharField(
        "veld aanvang",
        max_length=100,
        default="defaultschedulestarttime",
        help_text="Veldnaam in Yesplan voor de aanvangstijd. Valt terug op 'starttime' als het leeg is.",
    )
    end_field = models.CharField(
        "veld einde", max_length=100, default="defaultscheduleendtime", help_text="Veldnaam in Yesplan voor de eindtijd. Valt terug op 'endtime'."
    )
    doors_keyword = models.CharField(
        "sleutelwoord zaal open", max_length=100, blank=True, help_text="Sleutelwoord van het eigen veld in Yesplan."
    )
    pause_end_keyword = models.CharField(
        "sleutelwoord einde pauze", max_length=100, blank=True, help_text="Sleutelwoord van het eigen veld in Yesplan."
    )
    extra_keyword = models.CharField(
        "sleutelwoord extra regel", max_length=100, blank=True, help_text="Optioneel, bijv. gezelschap of opmerking."
    )
    include_locations = models.TextField(
        "alleen deze zalen",
        blank=True,
        help_text="Eén zaalnaam per regel. Leeg = alle zalen. Een deel van de naam is genoeg.",
    )
    exclude_words = models.TextField(
        "evenementen met deze woorden overslaan",
        blank=True,
        default="opbouw\nafbouw\nrepetitie",
        help_text="Eén woord per regel, kijkt naar de naam van het evenement.",
    )
    exclude_statuses = models.TextField(
        "evenementen met deze status overslaan",
        blank=True,
        default="optie\ngeannuleerd",
        help_text="Eén status per regel.",
    )
    cache_minutes = models.PositiveIntegerField("vernieuwen elke (minuten)", default=5)
    title = models.CharField("kop op het scherm", max_length=100, default="Vandaag in huis")

    last_success = models.DateTimeField("laatst gelukt", null=True, blank=True, editable=False)
    last_error = models.TextField("laatste foutmelding", blank=True, editable=False)
    last_data = models.JSONField("laatst opgehaalde gegevens", null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "Yesplan-instellingen"
        verbose_name_plural = "Yesplan-instellingen"

    def __str__(self):
        return "Yesplan-instellingen"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @staticmethod
    def _lines(text):
        return [l.strip().lower() for l in text.splitlines() if l.strip()]

    def include_list(self):
        return self._lines(self.include_locations)

    def exclude_word_list(self):
        return self._lines(self.exclude_words)

    def exclude_status_list(self):
        return self._lines(self.exclude_statuses)


class OVSettings(models.Model):
    """Eén rij met de instellingen voor OV-info (vertrektijden)."""

    station_code = models.CharField(
        "stationscode", max_length=10, default="ES", help_text="NS-stationscode. ES = Enschede."
    )
    station_name = models.CharField("stationsnaam op het scherm", max_length=60, default="Enschede")
    ns_api_key = models.CharField(
        "NS-API-sleutel", max_length=100, blank=True,
        help_text="Gratis aan te vragen op apiportal.ns.nl (product 'Ns-App'). Vul de 'Primary key' in.",
    )

    class Meta:
        verbose_name = "OV-instellingen"
        verbose_name_plural = "OV-instellingen"

    def __str__(self):
        return "OV-instellingen"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)


class Slideshow(models.Model):
    """Een reeks dia's die na elkaar afspelen. Een dia is een mediabestand of een bestaand content-item
    (bijv. het dagoverzicht of een sjabloon). Inplannen doe je bij Content met soort 'Slideshow'."""

    name = models.CharField("naam", max_length=150, unique=True)
    standaard_duur = models.PositiveIntegerField(
        "seconden per dia", default=8, help_text="Voor afbeeldingen zonder eigen tijd. Video's spelen helemaal af."
    )
    OVERGANG_CROSSFADE = "crossfade"
    OVERGANG_HARD = "hard"
    overgang = models.CharField(
        "standaard overgang", max_length=10, default=OVERGANG_CROSSFADE,
        choices=[(OVERGANG_CROSSFADE, "crossfade (zacht overvloeien)"), (OVERGANG_HARD, "hard (direct wisselen)")],
        help_text="Hoe een dia in beeld komt. Per dia kun je dit nog anders kiezen.",
    )
    overlay = models.ForeignKey(
        "MediaFile", verbose_name="overlay op alle dia's", null=True, blank=True, on_delete=models.PROTECT,
        related_name="overlay_slideshows", limit_choices_to={"kind": "image"},
        help_text="Een PNG met transparantie (bijv. logo of rand) die over elke dia komt. Een dia met een eigen "
                  "overlay gebruikt die.",
    )
    notes = models.TextField("notities", blank=True)
    modified = models.DateTimeField("gewijzigd", auto_now=True)

    class Meta:
        verbose_name = "slideshow"
        verbose_name_plural = "slideshows"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Dia(models.Model):
    slideshow = models.ForeignKey(Slideshow, on_delete=models.CASCADE, related_name="dias")
    volgorde = models.PositiveIntegerField("volgorde", default=0)
    media = models.ForeignKey(
        MediaFile, verbose_name="mediabestand", null=True, blank=True, on_delete=models.PROTECT, related_name="dias",
    )
    inhoud = models.ForeignKey(
        ContentItem, verbose_name="of content (overzicht, sjabloon, webpagina)", null=True, blank=True,
        on_delete=models.CASCADE, related_name="als_dia", limit_choices_to=~models.Q(kind="slideshow"),
    )
    duur = models.PositiveIntegerField(
        "seconden", null=True, blank=True, help_text="Leeg = standaard van de slideshow (of de tijdsduur van de content).",
    )
    overlay = models.ForeignKey(
        "MediaFile", verbose_name="overlay", null=True, blank=True, on_delete=models.PROTECT,
        related_name="overlay_dias", limit_choices_to={"kind": "image"},
        help_text="PNG met transparantie die over deze dia komt (logo, rand, kader).",
    )
    TEKST_POSITIES = [("onder", "onder"), ("midden", "midden"), ("boven", "boven")]
    overlay_tekst = models.CharField("tekst erover", max_length=200, blank=True,
                                     help_text="Tekst die over de dia komt, bijv. 'Nog 2 plaatsen vrij!'.")
    tekst_positie = models.CharField("plaats tekst", max_length=10, choices=TEKST_POSITIES, default="onder")
    overgang = models.CharField(
        "overgang", max_length=10, blank=True, default="",
        choices=[("", "standaard"), ("crossfade", "crossfade"), ("hard", "hard")],
        help_text="Hoe deze dia in beeld komt. Standaard = de instelling van de slideshow.",
    )

    class Meta:
        verbose_name = "dia"
        verbose_name_plural = "dia's"
        ordering = ["volgorde", "pk"]

    def __str__(self):
        return str(self.media or self.inhoud or "lege dia")

    def clean(self):
        super().clean()
        if bool(self.media_id) == bool(self.inhoud_id):
            raise ValidationError("Kies per dia óf een mediabestand óf content.")


class WegwijsRegel(models.Model):
    """Bewegwijzering als functie van een scherm of schermgroep: welke kant op naar een zaal, en naar de uitgang.
    Een scherm met een eigen regel voor een zaal gebruikt die; anders die van zijn schermgroep."""

    screen = models.ForeignKey(Screen, verbose_name="scherm", null=True, blank=True, on_delete=models.CASCADE,
                               related_name="wegwijs_regels")
    group = models.ForeignKey(ScreenGroup, verbose_name="schermgroep", null=True, blank=True, on_delete=models.CASCADE,
                              related_name="wegwijs_regels", help_text="Of: alle schermen in deze groep.")
    zaal = models.ForeignKey(YesplanZaal, verbose_name="zaal", on_delete=models.CASCADE, related_name="wegwijs_regels")
    pijl = models.CharField("pijl naar de zaal", max_length=10, choices=ARROW_CHOICES, blank=True)
    info_rows = models.TextField(
        "informatieregels", blank=True,
        help_text="Eén regel per blok, bijv. Ingang: F. Zaal open, aanvang en einde komen vanzelf uit Yesplan.",
    )
    uitgang_pijl = models.CharField(
        "pijl naar de uitgang", max_length=10, choices=ARROW_CHOICES, blank=True,
        help_text="Na afloop van een voorstelling in deze zaal. Leeg = geen uitgangsbord.",
    )

    class Meta:
        verbose_name = "bewegwijzeringsregel"
        verbose_name_plural = "bewegwijzering: schermen en pijlen"
        ordering = ["zaal__volgorde", "zaal__code", "group__name", "screen__name"]
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(screen__isnull=False, group__isnull=True)
                           | models.Q(screen__isnull=True, group__isnull=False)),
                name="wegwijsregel_scherm_of_groep",
            ),
        ]

    def __str__(self):
        return f"{self.screen or self.group} → {self.zaal}"

    def clean(self):
        super().clean()
        if bool(self.screen_id) == bool(self.group_id):
            raise ValidationError("Kies een scherm óf een schermgroep.")
        dubbel = WegwijsRegel.objects.filter(zaal_id=self.zaal_id, screen_id=self.screen_id, group_id=self.group_id)
        if self.zaal_id and dubbel.exclude(pk=self.pk).exists():
            raise ValidationError("Voor deze zaal is er al een regel bij dit scherm of deze groep.")


class BewegwijzeringBesluit(models.Model):
    """Wat een mens met een automatisch voorstel heeft gedaan. Geen besluit = het voorstel staat gewoon op het scherm."""

    SOORT_ZAAL = "zaal"
    SOORT_UITGANG = "uitgang"
    SOORT_CHOICES = [(SOORT_ZAAL, "naar de zaal"), (SOORT_UITGANG, "naar de uitgang")]
    GECONTROLEERD = "gecontroleerd"
    OVERGESLAGEN = "overgeslagen"
    AANGEPAST = "aangepast"
    STATUS_CHOICES = [(GECONTROLEERD, "gecontroleerd"), (OVERGESLAGEN, "overgeslagen"), (AANGEPAST, "aangepast")]

    day = models.DateField("dag")
    event_id = models.CharField("voorstelling (Yesplan-id)", max_length=64)
    screen = models.ForeignKey(Screen, on_delete=models.CASCADE, related_name="bewegwijzering_besluiten")
    soort = models.CharField(max_length=10, choices=SOORT_CHOICES, default=SOORT_ZAAL)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES)
    # Bij 'aangepast': het eigen planning-item. Wordt dat verwijderd, dan staat het voorstel er weer.
    item = models.ForeignKey(ContentItem, null=True, blank=True, on_delete=models.CASCADE, related_name="bewegwijzering")
    door = models.ForeignKey("auth.User", null=True, blank=True, on_delete=models.SET_NULL)
    moment = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "bewegwijzering"
        verbose_name_plural = "bewegwijzering"
        unique_together = [("day", "event_id", "screen", "soort")]

    def __str__(self):
        return f"{self.day} {self.event_id} {self.screen} {self.soort}: {self.status}"
