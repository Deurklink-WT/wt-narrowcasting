"""Zet de standaardgroepen Techniek, Marketing en Horeca klaar.

Draait bij elke start van de server, maar raakt een groep die al bestaat niet aan: wat er in het beheer
onder Groepen is aangevinkt, blijft staan. Met --opnieuw krijgen de standaardgroepen hun standaardrechten terug.
"""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db.models import Q

ALLES_SIGNAGE = ["contentitem", "slideshow", "dia", "mediafile", "mediamap", "mediacategorie", "sjabloon", "screen",
                 "screengroup", "rssfeed", "ovsettings", "yesplansettings", "yesplanzaal"]

ROLES = {
    # Techniek beheert hardware, netwerk en koppelingen, en de gebruikers.
    "Techniek": {
        "signage": ALLES_SIGNAGE,
        "auth": ["user", "group"],
        "extra": ["manage_all_content"],
    },
    # Marketing maakt sjablonen en campagnes en plant overal.
    "Marketing": {
        "signage": ["contentitem", "slideshow", "dia", "mediafile", "mediamap", "mediacategorie", "sjabloon", "rssfeed",
                    "bewegwijzeringbesluit", "wegwijsregel"],
        "view": ["screen", "screengroup", "yesplansettings", "yesplanzaal", "ovsettings"],
        "extra": ["manage_all_content"],
    },
    # Horeca vult de eigen schermgroepen binnen de sjablonen van marketing.
    "Horeca": {
        "signage": ["contentitem"],
        "view": ["screen", "screengroup", "sjabloon", "rssfeed", "slideshow", "mediamap", "mediacategorie"],
        "extra": ["add_mediafile", "view_mediafile"],
    },
}


def standaard_rechten(spec):
    q = Q(pk__in=[])
    for app in ("signage", "auth"):
        for model in spec.get(app, []):
            q |= Q(content_type__app_label=app, content_type__model=model) & ~Q(codename="manage_all_content")
    for model in spec.get("view", []):
        q |= Q(content_type__app_label="signage", codename=f"view_{model}")
    q |= Q(content_type__app_label="signage", codename__in=spec.get("extra", []))
    return Permission.objects.filter(q)


class Command(BaseCommand):
    help = "Standaardgroepen Techniek, Marketing en Horeca aanmaken (bestaande groepen blijven zoals ze zijn)"

    def add_arguments(self, parser):
        parser.add_argument("--opnieuw", action="store_true",
                            help="Ook bestaande standaardgroepen hun standaardrechten teruggeven")

    def handle(self, *args, **options):
        for role, spec in ROLES.items():
            group = Group.objects.filter(name__iexact=role).first()
            if group and not options["opnieuw"]:
                continue
            if not group:
                group = Group.objects.create(name=role)
            group.permissions.set(standaard_rechten(spec))
            if options["verbosity"]:
                self.stdout.write(f"Groep {role}: standaardrechten gezet.")
