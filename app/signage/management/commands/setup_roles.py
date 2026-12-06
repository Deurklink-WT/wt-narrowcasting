"""Maakt de afdelingen (rollen) met de juiste rechten aan. Veilig om vaker te draaien."""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

ROLES = {
    "Techniek": {
        "signage": ["screen", "screengroup", "contentitem", "yesplansettings"],
        "auth": ["user", "group"],
        "extra": ["manage_all_content"],
    },
    "Marketing": {
        "signage": ["contentitem"],
        "view": ["screen", "screengroup", "yesplansettings"],
        "extra": ["manage_all_content"],
    },
    "Horeca": {"signage": ["contentitem"], "view": ["screen", "screengroup"]},
    "Publieksservice": {"signage": ["contentitem"], "view": ["screen", "screengroup"]},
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
            group.permissions.set(perms)
        self.stdout.write("Rollen bijgewerkt.")
