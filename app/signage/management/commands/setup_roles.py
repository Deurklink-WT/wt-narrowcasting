"""Maakt de afdelingen (rollen) met de juiste rechten aan. Veilig om vaker te draaien."""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

ROLES = {
    "Techniek": {
        "signage": ["screen", "screengroup", "contentitem", "yesplansettings", "yesplanzaal", "mediafile", "sjabloon",
                    "rssfeed", "ovsettings", "algemeenscherm"],
        "auth": ["user", "group"],
        "extra": ["manage_all_content"],
    },
    "Marketing": {
        "signage": ["contentitem", "mediafile", "sjabloon", "rssfeed", "algemeenscherm"],
        "view": ["screen", "screengroup", "yesplansettings", "yesplanzaal", "ovsettings"],
        "extra": ["manage_all_content"],
    },
    # Horeca en publieksservice vullen hun eigen schermen binnen de sjablonen van marketing.
    "Horeca": {"signage": ["contentitem"], "view": ["screen", "screengroup", "sjabloon", "rssfeed"],
               "extra_codes": ["add_mediafile", "view_mediafile"]},
    "Publieksservice": {"signage": ["contentitem"], "view": ["screen", "screengroup", "sjabloon", "rssfeed"],
                        "extra_codes": ["add_mediafile", "view_mediafile"]},
}


class Command(BaseCommand):
    help = "Rollen Techniek, Marketing, Horeca en Publieksservice aanmaken/bijwerken"

    def handle(self, *args, **options):
        for role, spec in ROLES.items():
            group, _ = Group.objects.get_or_create(name=role)
            perms = []
            for app in ("signage", "auth"):
                for model in spec.get(app, []):
                    perms += Permission.objects.filter(
                        content_type__app_label=app, content_type__model=model
                    ).exclude(codename="manage_all_content")
            for model in spec.get("view", []):
                perms += Permission.objects.filter(content_type__app_label="signage", codename=f"view_{model}")
            perms += Permission.objects.filter(content_type__app_label="signage", codename__in=spec.get("extra", []))
            perms += Permission.objects.filter(content_type__app_label="signage", codename__in=spec.get("extra_codes", []))
            group.permissions.set(perms)
        self.stdout.write("Rollen bijgewerkt.")
