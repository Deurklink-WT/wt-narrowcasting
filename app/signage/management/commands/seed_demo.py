"""Zet bij een lege installatie een paar schermen en voorbeeldcontent klaar."""
from django.core.management.base import BaseCommand

from signage.models import ContentItem, Screen, ScreenGroup, YesplanSettings


class Command(BaseCommand):
    help = "Voorbeeldschermen en -content aanmaken als er nog geen schermen zijn"

    def handle(self, *args, **options):
        YesplanSettings.load()
        if Screen.objects.exists():
            self.stdout.write("Er zijn al schermen, niets gedaan.")
            return
        groups = {}
        for name, desc in [
            ("Artiesteningang", "Dagoverzicht voor artiesten en medewerkers"),
            ("Testopstelling", "Vrije testopstelling, krijgt nieuwe functies als eerste"),
            ("Foyer", "Publiek: promotie en wayfinding"),
            ("Horeca", "Menukaarten en aanbiedingen rond de bar"),
            ("Kassa", "Kassa en publieksservice"),
        ]:
            groups[name], _ = ScreenGroup.objects.get_or_create(name=name, defaults={"description": desc})

        Screen.objects.create(
            name="Artiesteningang", key="artiesteningang", group=groups["Artiesteningang"],
            orientation="portrait", model="Samsung QB43C", location="Artiesteningang",
        )
        Screen.objects.create(
            name="Testscherm", key="testscherm", group=groups["Testopstelling"],
            orientation="landscape", model="Samsung QB24C", location="Testopstelling techniek",
        )

        overview = ContentItem.objects.create(
            title="Dagoverzicht Yesplan", kind=ContentItem.KIND_DAYOVERVIEW, duration=30, order=10
        )
        overview.groups.set([groups["Artiesteningang"], groups["Testopstelling"]])

        tpl = ContentItem.objects.create(
            title="Voorbeeld wayfinding (sjabloon)",
            kind=ContentItem.KIND_TEMPLATE,
            kicker="Vandaag in de Pay zaal:",
            heading="CATS",
            subheading="Het meesterwerk: Andrew Lloyd Webber's wereldberoemde musical",
            info_rows="Ingang: F\nRijen: 1 t/m 10\nStoelen: 10 t/m 32",
            duration=10,
            order=20,
        )
        tpl.groups.set([groups["Testopstelling"]])
        self.stdout.write("Voorbeeldschermen en -content aangemaakt.")
