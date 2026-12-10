"""Tests voor de verbeterronde van het beheer (titels, vinkjes, startpagina, lege lijsten)."""
from django.contrib.auth.models import Group, User
from django.test import TestCase

from .models import ContentItem, Screen, ScreenGroup


class BeheerBasisTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "pw")
        self.client.force_login(self.admin)
        self.foyer = ScreenGroup.objects.create(name="Foyer")
        self.scherm = Screen.objects.create(name="Bar", key="bar", group=self.foyer)

    def test_titels_in_gewone_taal(self):
        r = self.client.get("/beheer/signage/contentitem/")
        self.assertContains(r, "<h1>Planning</h1>", html=True)
        self.assertNotContains(r, "Selecteer")
        r = self.client.get("/beheer/signage/screen/add/")
        self.assertContains(r, "<h1>Scherm toevoegen</h1>", html=True)
        r = self.client.get(f"/beheer/signage/screen/{self.scherm.pk}/change/")
        self.assertContains(r, "<h1>Scherm wijzigen</h1>", html=True)

    def test_minder_knoppen_onderaan(self):
        r = self.client.get("/beheer/signage/contentitem/add/")
        self.assertNotContains(r, 'name="_addanother"')
        self.assertContains(r, 'name="_continue"')

    def test_vinkjes_in_plaats_van_keuzelijsten(self):
        r = self.client.get("/beheer/signage/contentitem/add/")
        self.assertContains(r, 'class="wt-vinkjes"')
        self.assertContains(r, f'type="checkbox" name="groups" value="{self.foyer.pk}"')
        self.assertNotContains(r, "selectfilter")
        # opslaan met vinkjes werkt gewoon
        r = self.client.post("/beheer/signage/contentitem/add/", {
            "title": "Dagoverzicht", "kind": "dayoverview", "is_active": "on", "duration": 30, "orientation": "all",
            "groups": [self.foyer.pk], "weekdays": list("1234567"), "order": 100, "rss_count": 5,
        })
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["adminform"].form.errors)
        self.assertEqual(list(ContentItem.objects.get().groups.all()), [self.foyer])

    def test_lege_keuze_geeft_uitleg(self):
        r = self.client.get(f"/beheer/signage/screen/{self.scherm.pk}/change/")
        self.assertContains(r, "Nog geen zalen")

    def test_geen_verwijderkruisje_naast_keuzelijst(self):
        r = self.client.get(f"/beheer/signage/screen/{self.scherm.pk}/change/")
        self.assertNotContains(r, 'id="delete_id_group"')
        self.assertNotContains(r, 'id="change_id_group"')
        self.assertContains(r, 'id="add_id_group"')

    def test_verbinding_op_een_regel(self):
        r = self.client.get(f"/beheer/signage/screen/{self.scherm.pk}/change/")
        self.assertContains(r, "nog nooit verbonden")
        self.assertNotContains(r, "Laatste IP-adres")

    def test_groepen_en_gebruikers_ook_nette_titels(self):
        Group.objects.create(name="Horeca")
        r = self.client.get("/beheer/auth/group/")
        self.assertContains(r, "<h1>Groepen</h1>", html=True)
