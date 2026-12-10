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


class StartpaginaTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "pw")
        self.client.force_login(self.admin)
        self.foyer = ScreenGroup.objects.create(name="Foyer")

    def test_snelknoppen_en_alles_in_orde(self):
        from django.utils import timezone

        Screen.objects.create(name="Bar", key="bar", group=self.foyer, last_seen=timezone.now())
        r = self.client.get("/beheer/")
        self.assertContains(r, "Nieuwe planning")
        self.assertContains(r, "Bestanden uploaden")
        self.assertContains(r, "Alles in orde")

    def test_scherm_zonder_verbinding_en_wat_er_nu_op_staat(self):
        from datetime import timedelta

        from django.utils import timezone

        Screen.objects.create(name="Bar", key="bar", group=self.foyer, last_seen=timezone.now() - timedelta(hours=2))
        item = ContentItem.objects.create(title="Kerstborrel", kind="dayoverview")
        item.groups.add(self.foyer)
        r = self.client.get("/beheer/")
        self.assertContains(r, "Geen verbinding met Bar")
        self.assertContains(r, "Kerstborrel")
        self.assertNotContains(r, "Alles in orde")

    def test_melding_planning_nergens_en_verlopen(self):
        from datetime import timedelta

        from django.utils import timezone

        ContentItem.objects.create(title="Los", kind="dayoverview")
        oud = ContentItem.objects.create(title="Oud", kind="dayoverview", end=timezone.now() - timedelta(days=2))
        oud.groups.add(self.foyer)
        r = self.client.get("/beheer/")
        self.assertContains(r, "1 planning staat aan, maar op geen enkel scherm")
        self.assertContains(r, "?status=nergens")
        self.assertContains(r, "1 planning is verlopen")

    def test_yesplan_fout_op_startpagina(self):
        from .models import YesplanSettings

        cfg = YesplanSettings.load()
        cfg.last_error = "Yesplan weigert de API-sleutel (401)."
        cfg.save()
        r = self.client.get("/beheer/")
        self.assertContains(r, "Yesplan weigert de API-sleutel")

    def test_horeca_ziet_alleen_eigen_schermen(self):
        from django.core.management import call_command

        call_command("setup_roles", verbosity=0)
        horeca_groep = Group.objects.get(name="Horeca")
        bar = ScreenGroup.objects.create(name="Bar")
        bar.editor_groups.add(horeca_groep)
        Screen.objects.create(name="Barscherm", key="barscherm", group=bar)
        Screen.objects.create(name="Kassascherm", key="kassascherm", group=self.foyer)
        u = User.objects.create_user("tap", password="pw", is_staff=True)
        u.groups.add(horeca_groep)
        self.client.force_login(u)
        r = self.client.get("/beheer/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Barscherm")
        self.assertContains(r, "Nieuwe planning")
        self.assertNotContains(r, "Yesplan:")


class LijstenTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "pw")
        self.client.force_login(self.admin)

    def test_lege_lijst_geeft_uitleg_en_knop(self):
        r = self.client.get("/beheer/signage/contentitem/")
        self.assertContains(r, "Nog niets gepland")
        self.assertContains(r, "Eerste planning maken")
        r = self.client.get("/beheer/signage/mediafile/")
        self.assertContains(r, "/beheer/signage/mediafile/uploaden/")

    def test_niets_gevonden_bij_zoeken(self):
        ContentItem.objects.create(title="Dagoverzicht", kind="dayoverview")
        r = self.client.get("/beheer/signage/contentitem/?q=bestaatniet")
        self.assertContains(r, "Niets gevonden")

    def test_statusfilter(self):
        from datetime import timedelta

        from django.utils import timezone

        g = ScreenGroup.objects.create(name="Foyer")
        nu = ContentItem.objects.create(title="Loopt", kind="dayoverview")
        nu.groups.add(g)
        straks = ContentItem.objects.create(title="Straks", kind="dayoverview", start=timezone.now() + timedelta(days=1))
        straks.groups.add(g)
        oud = ContentItem.objects.create(title="Oud", kind="dayoverview", end=timezone.now() - timedelta(days=1))
        oud.groups.add(g)
        ContentItem.objects.create(title="Nergens", kind="dayoverview")
        ContentItem.objects.create(title="Uit", kind="dayoverview", is_active=False)

        def titels(status):
            r = self.client.get(f"/beheer/signage/contentitem/?status={status}")
            return sorted(o.title for o in r.context["cl"].result_list)

        self.assertEqual(titels("loopt"), ["Loopt", "Nergens"])
        self.assertEqual(titels("gepland"), ["Straks"])
        self.assertEqual(titels("verlopen"), ["Oud"])
        self.assertEqual(titels("uit"), ["Uit"])
        self.assertEqual(titels("nergens"), ["Nergens"])

    def test_korte_soort_in_lijst(self):
        ContentItem.objects.create(title="Nieuws", kind="ov")
        r = self.client.get("/beheer/signage/contentitem/")
        self.assertContains(r, "OV-info")
        self.assertNotContains(r, "vertrektijden treinen (automatisch)")


class BeveiligingTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "goed-wachtwoord-123")

    def test_inloggen_afgeremd_na_te_veel_fouten(self):
        from .inloggen import MAX_POGINGEN

        for _ in range(MAX_POGINGEN):
            r = self.client.post("/beheer/login/", {"username": "baas", "password": "fout"})
            self.assertEqual(r.status_code, 200)
        # Nu zelfs met het goede wachtwoord even niet
        r = self.client.post("/beheer/login/", {"username": "baas", "password": "goed-wachtwoord-123"})
        self.assertContains(r, "Te vaak een verkeerd wachtwoord")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_goed_inloggen_zet_teller_terug(self):
        from .inloggen import MAX_POGINGEN

        for _ in range(MAX_POGINGEN - 1):
            self.client.post("/beheer/login/", {"username": "baas", "password": "fout"})
        r = self.client.post("/beheer/login/", {"username": "baas", "password": "goed-wachtwoord-123"})
        self.assertEqual(r.status_code, 302)
        self.client.logout()
        r = self.client.post("/beheer/login/", {"username": "baas", "password": "fout"})
        self.assertNotContains(r, "Te vaak")

    def test_ip_adres_niet_te_vervalsen(self):
        from django.test import RequestFactory

        from .inloggen import client_ip

        rf = RequestFactory()
        req = rf.get("/", HTTP_X_FORWARDED_FOR="1.2.3.4, 10.0.1.50", REMOTE_ADDR="172.18.0.5")
        self.assertEqual(client_ip(req), "10.0.1.50")  # nginx zet het echte adres achteraan
        self.assertEqual(client_ip(rf.get("/", REMOTE_ADDR="10.0.1.9")), "10.0.1.9")

    def test_zalen_ophalen_alleen_met_post_en_recht(self):
        from unittest import mock

        self.client.force_login(self.admin)
        with mock.patch("signage.yesplan.sync_zalen", return_value=(1, 3)) as sync:
            self.client.get("/beheer/signage/yesplanzaal/ophalen/")
            sync.assert_not_called()
            r = self.client.post("/beheer/signage/yesplanzaal/ophalen/")
            sync.assert_called_once()
        self.assertEqual(r.status_code, 302)
        u = User.objects.create_user("kijker", password="pw", is_staff=True)
        self.client.force_login(u)
        with mock.patch("signage.yesplan.sync_zalen", return_value=(1, 3)) as sync:
            self.client.post("/beheer/signage/yesplanzaal/ophalen/")
            sync.assert_not_called()


class InstellingenTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "pw")
        self.client.force_login(self.admin)

    def test_sleutel_niet_zichtbaar_en_blijft_bewaard(self):
        from .models import YesplanSettings

        cfg = YesplanSettings.load()
        cfg.api_key = "supergeheim123"
        cfg.save()
        url = f"/beheer/signage/yesplansettings/{cfg.pk}/change/"
        r = self.client.get(url)
        self.assertNotContains(r, "supergeheim123")
        self.assertContains(r, "bewaard (leeg laten")
        self.assertContains(r, "<h1>Yesplan-instellingen</h1>", html=True)
        data = {"base_url": "https://wt.yesplan.nl", "api_key": "", "cache_minutes": 5,
                "start_field": "a", "end_field": "b", "title": "Vandaag", "exclude_words": "", "exclude_statuses": ""}
        r = self.client.post(url, data)
        self.assertEqual(r.status_code, 302)
        cfg.refresh_from_db()
        self.assertEqual(cfg.api_key, "supergeheim123")
        self.assertEqual(cfg.base_url, "https://wt.yesplan.nl")
        data["api_key"] = "nieuw456"
        self.client.post(url, data)
        cfg.refresh_from_db()
        self.assertEqual(cfg.api_key, "nieuw456")

    def test_tijden_zonder_seconden(self):
        from datetime import time

        item = ContentItem.objects.create(title="x", kind="dayoverview", time_from=time(18, 30))
        r = self.client.get(f"/beheer/signage/contentitem/{item.pk}/change/")
        self.assertContains(r, 'value="18:30"')


class VoorbeeldTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "pw")
        self.client.force_login(self.admin)

    def test_stand_uit_webadres_wordt_gecontroleerd(self):
        item = ContentItem.objects.create(title="x", kind="dayoverview")
        r = self.client.get(f"/voorbeeld/{item.pk}/?orientation=<script>")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "<script>alert")
        self.assertEqual(r.context["config"]["screen"]["orientation"], "portrait")
        r = self.client.get(f"/api/voorbeeld/{item.pk}/?orientation=landscape")
        self.assertEqual(r.json()["screen"]["orientation"], "landscape")
        self.assertEqual(r.json()["items"][0]["kind"], "dayoverview")

    def test_voorbeeld_alleen_voor_beheer(self):
        self.client.logout()
        item = ContentItem.objects.create(title="x", kind="dayoverview")
        self.assertEqual(self.client.get(f"/voorbeeld/{item.pk}/").status_code, 302)


class OpslaanMeldingTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "pw")
        self.client.force_login(self.admin)
        self.foyer = ScreenGroup.objects.create(name="Foyer")
        Screen.objects.create(name="Bar staand", key="bar", group=self.foyer, orientation="portrait")

    def post(self, **extra):
        data = {"title": "Dagoverzicht", "kind": "dayoverview", "is_active": "on", "duration": 30,
                "orientation": "all", "weekdays": list("1234567"), "order": 100, "rss_count": 5, **extra}
        return self.client.post("/beheer/signage/contentitem/add/", data, follow=True)

    def test_melding_waar_het_komt(self):
        r = self.post(groups=[self.foyer.pk])
        self.assertContains(r, "komt op 1 scherm: Bar staand")

    def test_waarschuwing_nergens(self):
        r = self.post()
        self.assertContains(r, "staat op geen enkel scherm")

    def test_waarschuwing_stand_past_niet(self):
        r = self.post(groups=[self.foyer.pk], orientation="landscape")
        self.assertContains(r, "komt nu op geen enkel actief scherm")


class SpelerMeldingTests(TestCase):
    """Het scherm meldt wat er misgaat; dat is zichtbaar in het beheer."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "pw")
        self.scherm = Screen.objects.create(name="Bar", key="bar")
        self.addCleanup(cache.clear)

    def _poll(self, meldingen):
        import json

        r = self.client.get("/api/player/bar/", {"alleen": "melden", "meld": json.dumps(meldingen)})
        self.assertEqual(r.json(), {"ok": True})
        return r

    def test_meldingen_worden_bewaard_en_samengevoegd(self):
        from . import spelerlog

        self.assertEqual(self._poll([{"s": "fout", "m": "Video ‘Promo’ bleef hangen"}]).status_code, 200)
        self._poll([{"s": "fout", "m": "Video ‘Promo’ bleef hangen"}, {"s": "info", "m": "Speler gestart"}])
        lijst = spelerlog.lees(self.scherm.pk)
        self.assertEqual([m["tekst"] for m in lijst], ["Speler gestart", "Video ‘Promo’ bleef hangen"])
        self.assertEqual(lijst[1]["aantal"], 2)
        self.assertEqual(spelerlog.fouten_recent([self.scherm.pk]), {self.scherm.pk: 2})

    def test_rommel_wordt_genegeerd(self):
        from . import spelerlog

        for waarde in ["{kapot", '"tekst"', "[1, 2]", "x" * 5000, '[{"s": "fout"}]']:
            self.assertEqual(self.client.get("/api/player/bar/", {"meld": waarde}).status_code, 200)
        self.assertEqual(spelerlog.lees(self.scherm.pk), [])
        self._poll([{"s": "raar", "m": "a" * 200}] * 12)
        lijst = spelerlog.lees(self.scherm.pk)
        self.assertEqual(len(lijst), 1)  # dubbele samengevoegd
        self.assertEqual(lijst[0]["soort"], "fout")
        self.assertEqual(len(lijst[0]["tekst"]), spelerlog.MAX_LENGTE)
        self.assertEqual(lijst[0]["aantal"], spelerlog.PER_KEER)

    def test_zichtbaar_bij_scherm_en_op_startpagina(self):
        self.client.force_login(self.admin)
        self.client.get("/api/player/bar/")
        r = self.client.get(f"/beheer/signage/screen/{self.scherm.pk}/change/")
        self.assertContains(r, "niets gemeld")
        self._poll([{"s": "fout", "m": "<b>Foyer</b> laadde niet"}])
        r = self.client.get(f"/beheer/signage/screen/{self.scherm.pk}/change/")
        self.assertContains(r, "Gemeld door het scherm")
        self.assertContains(r, "&lt;b&gt;Foyer&lt;/b&gt; laadde niet")
        r = self.client.get("/beheer/signage/screen/")
        self.assertContains(r, "1× gehaperd (24 u)")
        r = self.client.get("/beheer/")
        self.assertContains(r, "1× gehaperd in de afgelopen 24 uur")
        self.assertContains(r, "Gehaperd in de afgelopen 24 uur: Bar (1×)")


class SlideshowEnMediaLijstTests(TestCase):
    def setUp(self):
        from .models import Dia, MediaFile, Slideshow

        self.client.force_login(User.objects.create_superuser("baas", "b@x.nl", "pw"))
        self.show = Slideshow.objects.create(name="Kerst", standaard_duur=8)
        self.foto = MediaFile.objects.create(title="poster", file="media/p.jpg", kind="image", width=1, height=1, size=1)
        self.film = MediaFile.objects.create(title="film", file="media/f.mp4", kind="video", width=1, height=1, size=1)
        self.los = MediaFile.objects.create(title="vergeten", file="media/v.jpg", kind="image", width=1, height=1, size=1)
        Dia.objects.create(slideshow=self.show, media=self.foto, volgorde=1)
        Dia.objects.create(slideshow=self.show, media=self.foto, volgorde=2, duur=60)
        Dia.objects.create(slideshow=self.show, media=self.film, volgorde=3)
        Slideshow.objects.create(name="Nog leeg")

    def test_slideshowlijst_toont_duur_en_plaatje(self):
        r = self.client.get("/beheer/signage/slideshow/")
        self.assertContains(r, "3 dia&#x27;s")
        self.assertContains(r, "1:08 min + 1 video")
        self.assertContains(r, "/media/media/p.jpg")
        self.assertContains(r, ">leeg<")

    def test_media_filter_nergens_gebruikt(self):
        r = self.client.get("/beheer/signage/mediafile/?gebruik=nee")
        self.assertContains(r, "vergeten")
        self.assertNotContains(r, ">poster<")
        r = self.client.get("/beheer/signage/mediafile/?gebruik=ja")
        self.assertNotContains(r, "vergeten")
        self.assertContains(r, "film")


class VeelSchermenTests(TestCase):
    """Met veel schermen en planning blijft het aantal databasevragen gelijk (geen vraag per scherm)."""

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("baas", "b@x.nl", "pw"))
        self.groepen = [ScreenGroup.objects.create(name=f"Groep {i}") for i in range(4)]

    def _vul(self, n):
        start = Screen.objects.count()
        for i in range(start, start + n):
            s = Screen.objects.create(name=f"Scherm {i}", key=f"s{i}", group=self.groepen[i % 4])
            item = ContentItem.objects.create(title=f"Item {i}", kind="dayoverview")
            item.groups.add(self.groepen[i % 4])
            item.screens.add(s)

    def _vragen(self, url):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.get(url)
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(ctx.captured_queries)

    def test_aantal_vragen_groeit_niet_mee(self):
        urls = ["/beheer/", "/beheer/signage/screen/", "/beheer/signage/contentitem/", "/api/player/s1/"]
        self._vul(3)
        voor = [self._vragen(u) for u in urls]
        self._vul(30)
        na = [self._vragen(u) for u in urls]
        self.assertEqual(voor, na)


class FoutpaginaTests(TestCase):
    def test_niet_gevonden_in_gewone_taal(self):
        r = self.client.get("/bestaat-echt-niet/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "Deze pagina bestaat niet (meer)", status_code=404)

    def test_verlopen_formulier_legt_uit_wat_er_gebeurde(self):
        from django.test import Client

        c = Client(enforce_csrf_checks=True)
        r = c.post("/beheer/login/", {"username": "x", "password": "y"})
        self.assertContains(r, "Deze pagina is verlopen", status_code=403)

    def test_serverfout_pagina_is_te_renderen(self):
        from django.template.loader import render_to_string

        self.assertIn("Er ging iets mis", render_to_string("500.html"))


class RondgangPerRolTests(TestCase):
    """Loop als gewone medewerker alle links in het beheer af: geen enkele mag een fout of 'geen toegang' geven."""

    def setUp(self):
        from django.contrib.auth.models import Permission

        from .models import MediaFile

        baas = User.objects.create_superuser("baas", "b@x.nl", "pw")
        foyer = ScreenGroup.objects.create(name="Foyer")
        Screen.objects.create(name="Bar", key="bar", group=foyer)
        MediaFile.objects.create(title="poster", file="media/p.jpg", kind="image", width=1, height=1, size=1,
                                 uploaded_by=baas)
        item = ContentItem.objects.create(title="Welkom", kind="dayoverview", created_by=baas)
        item.groups.add(foyer)
        self.kijker = Group.objects.create(name="Alleen kijken")
        self.kijker.permissions.set(Permission.objects.filter(codename__startswith="view_"))
        self.kijker.screengroup_set.add(foyer)
        self.gebruiker = User.objects.create_user("kijker", password="x", is_staff=True)
        self.gebruiker.groups.add(self.kijker)

    def _rondgang(self):
        import re

        self.client.force_login(self.gebruiker)
        gezien, rij, fouten = set(), [("/beheer/", "")], []
        while rij and len(gezien) < 150:
            url, van = rij.pop(0)
            if url in gezien:
                continue
            gezien.add(url)
            r = self.client.get(url)
            if r.status_code >= 400:
                fouten.append(f"{url} gaf {r.status_code} (link op {van})")
                continue
            if r.status_code != 200 or "html" not in r.get("Content-Type", ""):
                continue
            for href in re.findall(r'href="(/beheer/[^"#?]*)"', r.content.decode()):
                if not any(x in href for x in ("logout", "jsi18n", "password_change")):
                    rij.append((href, url))
        return gezien, fouten

    def test_alleen_kijken(self):
        gezien, fouten = self._rondgang()
        self.assertGreater(len(gezien), 15)
        self.assertEqual(fouten, [])

    def test_planning_maken(self):
        from django.contrib.auth.models import Permission

        self.kijker.permissions.add(*Permission.objects.filter(codename__in=[
            "add_contentitem", "change_contentitem", "add_mediafile", "change_mediafile"]))
        gezien, fouten = self._rondgang()
        self.assertEqual(fouten, [])
