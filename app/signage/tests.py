from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.utils import timezone

from . import yesplan
from .models import ContentItem, Screen, ScreenGroup, YesplanSettings


class FakeResp:
    def __init__(self, data, status=200):
        self._data, self.status_code = data, status

    def json(self):
        return self._data


class YesplanTests(TestCase):
    def setUp(self):
        cfg = YesplanSettings.load()
        cfg.base_url = "https://theater.yesplan.nl"
        cfg.api_key = "geheim"
        cfg.doors_keyword = "zaal_open"
        cfg.pause_end_keyword = "einde_pauze"
        cfg.save()
        from django.core.cache import cache

        cache.clear()

    def fake_get(self, url, params=None, **kw):
        assert params["api_key"] == "geheim"
        if "/customdata" in url:
            return FakeResp({"items": {"zaal_open": "19:15", "einde_pauze": "2026-12-06T21:35:00+01:00"}})
        if "page=2" in url:
            return FakeResp({"data": [{"id": "3", "name": "Opbouw Cats", "locations": []}]})
        return FakeResp(
            {
                "pagination": {"next": "https://theater.yesplan.nl/api/events?page=2"},
                "data": [
                    {
                        "id": "1",
                        "name": "Cats",
                        "starttime": "2026-12-06T18:00:00+01:00",
                        "defaultschedulestarttime": "2026-12-06T20:00:00+01:00",
                        "endtime": "2026-12-06T23:00:00+01:00",
                        "locations": [{"name": "Pay zaal"}],
                        "status": {"name": "Bevestigd"},
                    },
                    {"id": "2", "name": "Optie X", "locations": [{"name": "Kleine zaal"}], "status": {"name": "Optie"}},
                ],
            }
        )

    def test_day_overview_from_yesplan(self):
        with mock.patch("signage.yesplan.requests.get", side_effect=self.fake_get):
            data = yesplan.day_overview(force=True)
        self.assertEqual(data["source"], "yesplan")
        self.assertEqual(len(data["events"]), 1)  # optie en opbouw eruit gefilterd
        ev = data["events"][0]
        self.assertEqual(ev["start_text"], "20:00")
        self.assertEqual(ev["doors_text"], "19:15")
        self.assertEqual(ev["pause_end_text"], "21:35")
        self.assertEqual(ev["location"], "Pay zaal")

    def test_falls_back_to_last_data_on_error(self):
        with mock.patch("signage.yesplan.requests.get", side_effect=self.fake_get):
            yesplan.day_overview(force=True)
        with mock.patch("signage.yesplan.requests.get", return_value=FakeResp({}, 401)):
            data = yesplan.day_overview(force=True)
        self.assertEqual(data["source"], "laatst bekend")
        self.assertEqual(len(data["events"]), 1)
        self.assertIn("401", YesplanSettings.load().last_error)

    def test_niet_ingesteld(self):
        cfg = YesplanSettings.load()
        cfg.api_key = ""
        cfg.save()
        data = yesplan.day_overview()
        self.assertEqual(data["events"], [])
        self.assertEqual(data["source"], "niet ingesteld")


class PlaylistTests(TestCase):
    def setUp(self):
        self.foyer = ScreenGroup.objects.create(name="Foyer")
        self.bar = ScreenGroup.objects.create(name="Horeca")
        self.screen = Screen.objects.create(name="Foyer 1", group=self.foyer, orientation="portrait")

    def make(self, title, **kw):
        groups = kw.pop("groups", [self.foyer])
        item = ContentItem.objects.create(title=title, kind="webpage", url="https://example.org", **kw)
        item.groups.set(groups)
        return item

    def test_filters(self):
        now = timezone.now()
        self.make("ok")
        self.make("liggend", orientation="landscape")
        self.make("verlopen", end=now - timedelta(hours=1))
        self.make("ver weg", start=now + timedelta(days=3))
        self.make("andere groep", groups=[self.bar])
        self.make("uit", is_active=False)
        resp = self.client.get(f"/api/player/{self.screen.key}/")
        self.assertEqual([i["title"] for i in resp.json()["items"]], ["ok"])
        self.screen.refresh_from_db()
        self.assertTrue(self.screen.is_online)

    def test_player_page(self):
        self.assertEqual(self.client.get(f"/player/{self.screen.key}/").status_code, 200)
        self.assertEqual(self.client.get("/player/bestaat-niet/").status_code, 404)

    def test_kort_adres(self):
        self.assertEqual(self.client.get(f"/{self.screen.key}/").status_code, 200)
        # Zonder slash stuurt Django door naar het adres met slash
        self.assertRedirects(self.client.get(f"/{self.screen.key}"), f"/{self.screen.key}/", status_code=301)
        self.assertEqual(self.client.get("/bestaat-niet/").status_code, 404)
        # Beheer blijft gewoon werken
        self.assertEqual(self.client.get("/beheer").status_code, 301)

    def test_gereserveerde_code(self):
        from django.core.exceptions import ValidationError
        s = Screen(name="Beheer", key="beheer")
        with self.assertRaises(ValidationError):
            s.full_clean()
        self.assertEqual(Screen.objects.create(name="Beheer").key, "beheer-scherm")

    def test_key_generated(self):
        s = Screen.objects.create(name="Foyer 1")
        self.assertEqual(s.key, "foyer-1-2")


class RoleTests(TestCase):
    def test_horeca_only_sees_own_groups(self):
        from django.core.management import call_command

        call_command("setup_roles", verbosity=0)
        horeca = Group.objects.get(name="Horeca")
        bar = ScreenGroup.objects.create(name="Bar")
        bar.editor_groups.add(horeca)
        foyer = ScreenGroup.objects.create(name="Foyer")
        a = ContentItem.objects.create(title="Menukaart", kind="webpage", url="https://x.nl")
        a.groups.add(bar)
        b = ContentItem.objects.create(title="Promo", kind="webpage", url="https://x.nl")
        b.groups.add(foyer)
        user = User.objects.create_user("bar", password="x" * 12, is_staff=True)
        user.groups.add(horeca)
        self.client.force_login(user)
        resp = self.client.get("/beheer/signage/contentitem/")
        self.assertContains(resp, "Menukaart")
        self.assertNotContains(resp, "Promo")


class AgendaZalenTests(TestCase):
    def setUp(self):
        from .models import YesplanZaal

        self.pay = YesplanZaal.objects.create(yesplan_id="1", code="WTPY", display_name="PAY. Zaal")
        self.mcgz = YesplanZaal.objects.create(yesplan_id="2", code="MCGZ", display_name="Grote Zaal")
        self.group = ScreenGroup.objects.create(name="Wilminktheater")
        self.screen = Screen.objects.create(name="Artiesteningang", group=self.group)
        self.data = {
            "events": [
                {"name": "Sherlock", "location": "PAY. Zaal", "location_ids": ["1"]},
                {"name": "Requiem", "location": "Grote Zaal", "location_ids": ["2"]},
            ]
        }

    def names(self):
        from . import yesplan

        self.screen.refresh_from_db()
        return [e["name"] for e in yesplan.filter_for_screen(self.data, self.screen)["events"]]

    def test_geen_zalen_toont_alles(self):
        self.assertEqual(self.names(), ["Sherlock", "Requiem"])

    def test_zalen_van_groep(self):
        self.group.zalen.set([self.mcgz])
        self.assertEqual(self.names(), ["Requiem"])

    def test_scherm_gaat_voor_groep(self):
        self.group.zalen.set([self.mcgz])
        self.screen.zalen.set([self.pay])
        self.assertEqual(self.names(), ["Sherlock"])

    def test_standaard_schermnaam(self):
        from .models import YesplanZaal

        self.assertEqual(YesplanZaal.default_display_name("WTUZ", "Wilminktheater - Urenco Zaal"), "Urenco Zaal")
        self.assertEqual(YesplanZaal.default_display_name("DKW", ""), "DKW")
        self.assertEqual(YesplanZaal.default_display_name("WTPH", "Wilminktheater Penthouse"), "Penthouse")
        mc = YesplanZaal(code="MCGZ", description="Muziekcentrum - Grote Zaal", display_name="Grote Zaal")
        self.assertEqual(str(mc), "Grote Zaal")
        wt = YesplanZaal(code="WTUZ", description="Wilminktheater - Urenco Zaal", display_name="Urenco Zaal")
        self.assertEqual(str(wt), "Urenco Zaal")


class YesplanTijdTests(TestCase):
    def test_alleen_tijd_krijgt_datum(self):
        from datetime import date

        iso = yesplan._iso("20:15", date(2026, 12, 6))
        self.assertTrue(iso.startswith("2026-12-06T20:15"))


class AgendaTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("beheer", "b@example.org", "x")
        self.client.force_login(self.user)
        self.group = ScreenGroup.objects.create(name="Foyer")

    def test_pagina_en_data(self):
        item = ContentItem.objects.create(
            title="Menukaart", kind="webpage", url="https://x.nl", weekdays="12345",
            time_from=timezone.datetime(2026, 1, 1, 17, 0).time(), time_to=timezone.datetime(2026, 1, 1, 23, 0).time(),
        )
        item.groups.set([self.group])
        self.assertEqual(self.client.get("/beheer/agenda/").status_code, 200)
        # week van ma 7 t/m zo 13 december 2026
        resp = self.client.get(
            "/beheer/agenda/data/", {"start": "2026-12-07T00:00:00+01:00", "end": "2026-12-14T00:00:00+01:00",
                                     "f": f"groep:{self.group.pk}"}
        )
        data = resp.json()
        inhoud = [e for e in data["events"] if e["extendedProps"]["bron"] == "inhoud"]
        yesplan_ = [e for e in data["events"] if e["extendedProps"]["bron"] == "yesplan"]
        self.assertEqual(len(inhoud), 5)  # alleen ma t/m vr
        self.assertTrue(inhoud[0]["start"].startswith("2026-12-07T17:00"))
        self.assertEqual(yesplan_, [])  # Yesplan niet ingesteld in de test
        self.assertTrue(data["errors"])

    def test_formulier_vooringevuld(self):
        resp = self.client.get("/beheer/signage/contentitem/add/", {"start": "2026-12-07 18:00", "groups": self.group.pk})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'value="18:00:00"')


class MenuTests(TestCase):
    def test_agenda_in_menu(self):
        user = User.objects.create_superuser("menu", "m@example.org", "x")
        self.client.force_login(user)
        for url in ("/beheer/", "/beheer/agenda/", "/beheer/signage/screen/"):
            self.assertContains(self.client.get(url), "app-yesplan")
            self.assertContains(self.client.get(url), 'href="/beheer/agenda/"')

    def test_afmelden_altijd_bereikbaar(self):
        user = User.objects.create_superuser("menu2", "m2@example.org", "x")
        self.client.force_login(user)
        for url in ("/beheer/", "/beheer/agenda/", "/beheer/signage/screen/"):
            self.assertContains(self.client.get(url), 'action="/beheer/logout/"')


class MDCTests(TestCase):
    def test_pakket(self):
        from . import mdc

        # AA 11 FE 01 01 checksum (11+FE+01+01 = 0x111 -> 0x11)
        self.assertEqual(mdc._packet(0x11, 0xFE, [0x01]), bytes([0xAA, 0x11, 0xFE, 0x01, 0x01, 0x11]))

    def test_knoppen_en_actie(self):
        user = User.objects.create_superuser("tech", "t@example.org", "x")
        self.client.force_login(user)
        screen = Screen.objects.create(name="Kassa", ip_address="10.0.0.9")
        resp = self.client.get("/beheer/signage/screen/")
        self.assertContains(resp, f"/beheer/signage/screen/{screen.pk}/bediening/herstart/")
        with mock.patch("signage.mdc.power") as power:
            resp = self.client.post(f"/beheer/signage/screen/{screen.pk}/bediening/uit/")
        self.assertEqual(resp.status_code, 302)
        power.assert_called_once_with("10.0.0.9", "uit", pin="0000", display_id=None)
        # GET doet niets
        with mock.patch("signage.mdc.power") as power:
            self.client.get(f"/beheer/signage/screen/{screen.pk}/bediening/uit/")
        power.assert_not_called()

    def test_yesplan_onder_planning(self):
        user = User.objects.create_superuser("menu3", "m3@example.org", "x")
        self.client.force_login(user)
        apps = self.client.get("/beheer/").context["app_list"]
        self.assertEqual([a["app_label"] for a in apps], ["signage", "yesplan", "auth"])
        self.assertEqual([m["object_name"] for m in apps[1]["models"]], ["YesplanSettings", "YesplanZaal"])
        narrowcasting = [m["object_name"] for m in apps[0]["models"]]
        self.assertEqual(narrowcasting, ["Agenda", "Bewegwijzering", "WegwijsRegel", "ContentItem", "Slideshow", "MediaFile", "Sjabloon", "Screen", "ScreenGroup", "RSSFeed", "OVSettings"])


class AgendaVerplaatsTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("plan", "p@example.org", "x"))

    def post(self, item, old, new):
        import json

        return self.client.post(
            "/beheer/agenda/verplaats/",
            json.dumps({"id": str(item.pk), "oldStart": old[0], "oldEnd": old[1], "newStart": new[0], "newEnd": new[1]}),
            content_type="application/json",
        )

    def test_tijdvak_verslepen(self):
        from datetime import time as t

        item = ContentItem.objects.create(title="Bar", kind="webpage", url="https://x.nl",
                                          time_from=t(17, 0), time_to=t(19, 0), weekdays="1")
        resp = self.post(item, ("2026-12-07T17:00:00+01:00", "2026-12-07T19:00:00+01:00"),
                         ("2026-12-08T18:00:00+01:00", "2026-12-08T21:30:00+01:00"))
        self.assertTrue(resp.json()["ok"])
        item.refresh_from_db()
        self.assertEqual((item.time_from, item.time_to, item.weekdays), (t(18, 0), t(21, 30), "2"))

    def test_eenmalig_oprekken(self):
        from datetime import datetime as dt

        tz = timezone.get_current_timezone()
        item = ContentItem.objects.create(title="Actie", kind="webpage", url="https://x.nl",
                                          start=dt(2026, 12, 7, 14, 0, tzinfo=tz), end=dt(2026, 12, 7, 16, 0, tzinfo=tz))
        resp = self.post(item, ("2026-12-07T14:00:00+01:00", "2026-12-07T16:00:00+01:00"),
                         ("2026-12-07T14:00:00+01:00", "2026-12-07T17:30:00+01:00"))
        self.assertTrue(resp.json()["ok"])
        item.refresh_from_db()
        self.assertEqual(timezone.localtime(item.end).hour, 17)
        self.assertEqual(timezone.localtime(item.start).hour, 14)

    def test_einde_voor_begin(self):
        item = ContentItem.objects.create(title="X", kind="webpage", url="https://x.nl")
        resp = self.post(item, ("2026-12-07T14:00:00+01:00", "2026-12-07T16:00:00+01:00"),
                         ("2026-12-07T16:00:00+01:00", "2026-12-07T15:00:00+01:00"))
        self.assertEqual(resp.status_code, 400)


class AgendaZalenKeuzeTests(TestCase):
    def test_opslaan_als_agenda(self):
        import json
        from .models import YesplanZaal

        self.client.force_login(User.objects.create_superuser("z", "z@example.org", "x"))
        zaal = YesplanZaal.objects.create(yesplan_id="9", code="WTPY", display_name="PAY. Zaal")
        screen = Screen.objects.create(name="Kassa")
        resp = self.client.post("/beheer/agenda/zalen/", json.dumps({"f": f"scherm:{screen.pk}", "zalen": [zaal.pk]}),
                                content_type="application/json")
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(list(screen.zalen.all()), [zaal])
        self.assertEqual(self.client.get("/beheer/agenda/").status_code, 200)
        data = self.client.get("/beheer/agenda/data/", {"start": "2026-12-07", "end": "2026-12-08", "zalen": str(zaal.pk)})
        self.assertEqual(data.status_code, 200)


RSS_VOORBEELD = b"""<?xml version="1.0"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel><title>NOS Nieuws</title>
<item><title>Eerste &amp; beste</title><description>&lt;p&gt;Tekst &lt;b&gt;met&lt;/b&gt; html&lt;/p&gt;</description>
<pubDate>Sun, 06 Dec 2026 20:15:00 +0100</pubDate><enclosure url="https://x.nl/a.jpg" type="image/jpeg"/></item>
<item><title>Tweede</title></item></channel></rss>"""

ATOM_VOORBEELD = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
<entry><title>Hallo</title><updated>2026-12-06T10:00:00Z</updated><summary>Kort</summary></entry></feed>"""


class RSSTests(TestCase):
    def test_rss(self):
        from . import rss

        title, items = rss.parse(RSS_VOORBEELD)
        self.assertEqual(title, "NOS Nieuws")
        self.assertEqual(items[0]["title"], "Eerste & beste")
        self.assertEqual(items[0]["summary"], "Tekst met html")
        self.assertEqual(items[0]["image"], "https://x.nl/a.jpg")
        self.assertTrue(items[0]["date"].startswith("2026-12-06T20:15"))

    def test_atom(self):
        from . import rss

        title, items = rss.parse(ATOM_VOORBEELD)
        self.assertEqual((title, items[0]["title"], items[0]["summary"]), ("Blog", "Hallo", "Kort"))

    def test_in_playlist(self):
        group = ScreenGroup.objects.create(name="Foyer")
        screen = Screen.objects.create(name="F1", group=group)
        from .models import RSSFeed

        feed = RSSFeed.objects.create(name="NOS", url="https://feed.example/rss")
        item = ContentItem.objects.create(title="Nieuws", kind="rss", rss_feed=feed, rss_count=1)
        item.groups.set([group])
        with mock.patch("signage.rss.requests.get", return_value=mock.Mock(status_code=200, content=RSS_VOORBEELD)):
            data = self.client.get(f"/api/player/{screen.key}/").json()
        rss_item = data["items"][0]["rss"]
        self.assertEqual(rss_item["title"], "NOS Nieuws")
        self.assertEqual(len(rss_item["items"]), 1)


NS_VOORBEELD = {"payload": {"departures": [
    {"direction": "Zwolle", "plannedDateTime": "2026-12-06T22:41:00+0100", "actualDateTime": "2026-12-06T22:44:00+0100",
     "plannedTrack": "2b", "actualTrack": "3", "product": {"longCategoryName": "Sprinter", "operatorName": "NS"},
     "routeStations": [{"mediumName": "Hengelo"}, {"mediumName": "Almelo"}], "cancelled": False, "messages": []},
]}}


class OVTests(TestCase):
    def test_parse(self):
        from . import ov

        d = ov.parse(NS_VOORBEELD)[0]
        self.assertEqual((d["time"], d["delay"], d["track"], d["track_changed"], d["via"]),
                         ("22:41", 3, "3", True, "Hengelo, Almelo"))

    def test_zonder_sleutel(self):
        from . import ov

        data = ov.departures()
        self.assertEqual(data["items"], [])
        self.assertIn("sleutel", data["error"])


class ZoekenEnTestbeeldTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("zoek", "z@example.org", "x"))

    def test_scan(self):
        from . import scan

        with mock.patch("signage.mdc.probe", side_effect=lambda ip: "beveiligd" if ip == "10.9.0.7" else None),                 mock.patch("signage.mdc.info", return_value={"model": "QB43C", "serie": "ABC", "id": 0}),                 mock.patch("signage.scan._hostname", return_value=""):
            found = scan.scan("10.9.0.0/28")
        self.assertEqual([(d["ip"], d["model"], d["mdc"]) for d in found], [("10.9.0.7", "QB43C", "beveiligd")])
        with self.assertRaises(scan.ScanError):
            scan.hosts("10.0.0.0/16")

    def test_pagina_en_koppelen(self):
        screen = Screen.objects.create(name="Kassa")
        dev = [{"ip": "10.9.0.7", "mdc": "beveiligd", "hostname": "", "model": "QB43C", "serie": "", "mdc_id": 0, "info_fout": ""}]
        with mock.patch("signage.scan.scan", return_value=dev):
            r = self.client.post("/beheer/signage/screen/zoeken/", {"doe": "zoek", "netwerk": "10.9.0.0/28"})
        self.assertContains(r, "QB43C")
        self.assertContains(r, "Koppelen")
        self.assertContains(self.client.get("/beheer/signage/screen/"), "/beheer/signage/screen/zoeken/")
        self.client.post("/beheer/signage/screen/zoeken/", {"doe": "koppel", "ip": "10.9.0.7", "scherm": str(screen.pk)})
        screen.refresh_from_db()
        self.assertEqual((screen.ip_address, screen.model), ("10.9.0.7", "QB43C"))
        self.assertContains(self.client.get("/beheer/signage/screen/zoeken/"), "Kassa")
        r = self.client.post("/beheer/signage/screen/zoeken/", {"doe": "koppel", "ip": "10.9.0.7", "scherm": "nieuw"})
        self.assertIn("ip_address=10.9.0.7", r["Location"])

    def test_testbeeld(self):
        screen = Screen.objects.create(name="Artiesteningang")
        self.assertIsNone(self.client.get(f"/api/player/{screen.key}/").json()["screen"]["identify"])
        self.client.post(f"/beheer/signage/screen/{screen.pk}/bediening/testbeeld/")
        info = self.client.get(f"/api/player/{screen.key}/").json()["screen"]["identify"]
        self.assertEqual(info["name"], "Artiesteningang")
        self.assertContains(self.client.get("/beheer/signage/screen/"), "Testbeeld uit")
        self.client.post(f"/beheer/signage/screen/{screen.pk}/bediening/testbeeld-uit/")
        self.assertIsNone(self.client.get(f"/api/player/{screen.key}/").json()["screen"]["identify"])

    def test_rss_feed_beheer(self):
        from .models import RSSFeed

        with mock.patch("signage.rss.requests.get", return_value=mock.Mock(status_code=200, content=RSS_VOORBEELD)):
            self.client.post("/beheer/signage/rssfeed/add/", {"name": "NOS", "url": "https://feed.example/rss", "is_active": "on"})
            feed = RSSFeed.objects.get()
            self.assertContains(self.client.get(f"/beheer/signage/rssfeed/{feed.pk}/change/"), "Eerste")
        with mock.patch("signage.rss.requests.get", return_value=mock.Mock(status_code=200, content=b"geen xml")):
            r = self.client.post("/beheer/signage/rssfeed/add/", {"name": "Fout", "url": "https://kapot.example/rss"})
        self.assertContains(r, "Deze feed werkt niet")


def _png(w=40, h=80):
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (105, 30, 124)).save(buf, "PNG")
    return buf.getvalue()


class MediaEnSjabloonTests(TestCase):
    def setUp(self):
        import shutil
        import tempfile

        from django.test import override_settings

        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        ov = override_settings(MEDIA_ROOT=self.tmp)
        ov.enable()
        self.addCleanup(ov.disable)
        self.client.force_login(User.objects.create_superuser("media", "md@example.org", "x"))

    def test_meerdere_uploaden(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from .models import MediaFile

        files = [SimpleUploadedFile("staand_foto.png", _png(40, 80), "image/png"),
                 SimpleUploadedFile("liggend.png", _png(80, 40), "image/png")]
        from .models import MediaCategorie

        horeca = MediaCategorie.objects.create(name="horeca")
        r = self.client.post("/beheer/signage/mediafile/uploaden/",
                             {"bestanden": files, "nieuwe_map": "Kerst", "categorieen": [horeca.pk]})
        self.assertEqual(r.status_code, 302)
        m = {x.title: x for x in MediaFile.objects.all()}
        self.assertEqual({x.map.name for x in m.values()}, {"Kerst"})
        self.assertEqual(list(m["liggend"].categorieen.values_list("name", flat=True)), ["horeca"])
        self.assertEqual((m["staand foto"].width, m["staand foto"].height, m["staand foto"].stand), (40, 80, "staand"))
        self.assertEqual(m["liggend"].stand, "liggend")
        self.assertContains(self.client.get("/beheer/signage/mediafile/"), "staand foto")
        bad = SimpleUploadedFile("tekst.txt", b"hallo", "text/plain")
        r = self.client.post("/beheer/signage/mediafile/uploaden/", {"bestanden": [bad]})
        self.assertContains(r, "Deze bestanden kunnen niet")

    def test_mp4_afmeting(self):
        import io
        import struct

        from . import media

        tkhd = b"tkhd" + bytes([0, 0, 0, 0]) + bytes(20) + bytes(8) + bytes(8) + bytes(36) + struct.pack(">II", 1080 << 16, 1920 << 16)
        self.assertEqual(media.video_size(io.BytesIO(b"\0" * 100 + tkhd)), (1080, 1920))

    def test_planning_kiest_bestand_uit_media(self):
        from .models import MediaFile
        from django.core.files.base import ContentFile

        group = ScreenGroup.objects.create(name="Foyer")
        velden = {"title": "Poster", "kind": "image", "is_active": "on", "duration": 10, "orientation": "all",
                  "rss_count": 5, "order": 100, "weekdays": list("1234567"), "groups": [group.pk]}
        r = self.client.post("/beheer/signage/contentitem/add/", velden)
        self.assertEqual(r.status_code, 200)
        self.assertIn("media", r.context["adminform"].form.errors)
        mf = MediaFile(title="poster")
        mf.file.save("poster.png", ContentFile(_png()), save=False)
        mf.save()
        r = self.client.post("/beheer/signage/contentitem/add/", {**velden, "media": mf.pk})
        self.assertEqual(r.status_code, 302)
        screen = Screen.objects.create(name="F1", group=group)
        data = self.client.get(f"/api/player/{screen.key}/").json()
        self.assertIn(mf.file.name, data["items"][0]["src"])

    def test_sjabloon(self):
        from .models import Sjabloon

        self.assertTrue(Sjabloon.objects.filter(layout="uitgang").exists())  # startset uit de migratie
        sj = Sjabloon.objects.create(name="Exit", layout="uitgang", color="rood", heading="Uitgang")
        item = ContentItem.objects.create(title="Exit links", kind="template", sjabloon=sj, arrow="left")
        group = ScreenGroup.objects.create(name="Foyer")
        item.groups.set([group])
        screen = Screen.objects.create(name="F1", group=group)
        t = self.client.get(f"/api/player/{screen.key}/").json()["items"][0]["template"]
        self.assertEqual((t["layout"], t["color"], t["arrow"], t["heading"]), ("uitgang", "rood", "left", "Uitgang"))
        api = self.client.get(f"/api/sjabloon/{sj.pk}/").json()
        self.assertEqual(api["items"][0]["template"]["layout"], "uitgang")
        self.assertEqual(self.client.get(f"/voorbeeld/sjabloon/{sj.pk}/").status_code, 200)
        self.assertContains(self.client.get("/beheer/signage/sjabloon/"), "Exit")
        # menukaart-voorbeeld heeft voorbeeldregels
        menu = Sjabloon.objects.create(name="Bar", layout="menukaart")
        rows = self.client.get(f"/api/sjabloon/{menu.pk}/").json()["items"][0]["template"]["rows"]
        self.assertEqual(rows[0]["label"], "Koffie of thee")


class LiveVoorbeeldTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser("vb", "vb@example.org", "x"))

    def test_live_sjabloon(self):
        r = self.client.get("/api/sjabloon/0/", {"live": "1", "layout": "uitgang", "color": "rood", "logo": "0",
                                                  "heading": "Nooduitgang", "info_rows": ""}).json()
        t = r["items"][0]["template"]
        self.assertEqual((t["layout"], t["color"], t["logo"], t["heading"]), ("uitgang", "rood", False, "Nooduitgang"))
        self.assertEqual(t["kicker"], "Bedankt voor uw bezoek")  # voorbeeldtekst voor leeg veld

    def test_live_inhoud(self):
        from .models import Sjabloon

        sj = Sjabloon.objects.create(name="Bar", layout="menukaart", kicker="Foyerbar")
        r = self.client.get(f"/api/sjabloon/{sj.pk}/", {"live": "1", "inhoud": "1", "heading": "Wijnkaart",
                                                         "kicker": "", "info_rows": "Rood: € 5"}).json()
        t = r["items"][0]["template"]
        self.assertEqual((t["kicker"], t["heading"], t["rows"][0]["label"]), ("Foyerbar", "Wijnkaart", "Rood"))
        self.assertEqual(self.client.get("/voorbeeld/sjabloon/0/?live=1&layout=promotie").status_code, 200)


class VoorstellingKoppelenTests(TestCase):
    SHOW = {"id": "77", "name": "CATS", "location": "PAY. Zaal", "location_ids": [], "start": "2026-12-12T20:15:00+01:00",
            "start_text": "20:15", "end": "2026-12-12T22:45:00+01:00", "end_text": "22:45", "doors_text": "19:30",
            "pause_end_text": "21:30", "extra": "", "day": "2026-12-12"}

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("vk", "vk@example.org", "x"))

    def test_kiezen_en_tijden(self):
        from .models import Sjabloon

        sj = Sjabloon.objects.get(name="Bewegwijzering voorstelling")
        group = ScreenGroup.objects.create(name="Foyer")
        with mock.patch("signage.yesplan.upcoming", return_value=[self.SHOW]):
            r = self.client.get("/beheer/signage/contentitem/add/", {"kind": "template", "voorstelling": "2026-12-12|77"})
            self.assertContains(r, "PAY. Zaal · CATS")
            self.assertContains(r, 'value="19:15:00"')  # tijden staan meteen ingevuld
            r = self.client.post("/beheer/signage/contentitem/add/", {
                "title": "Bewegwijzering CATS", "kind": "template", "is_active": "on", "duration": 10, "orientation": "all",
                "rss_count": 5, "order": 100, "weekdays": list("1234567"), "groups": [group.pk],
                "sjabloon": sj.pk, "voorstelling": "2026-12-12|77", "info_rows": "Ingang: F",
            })
        self.assertEqual(r.status_code, 302, r.content[-3000:])
        item = ContentItem.objects.get(title="Bewegwijzering CATS")
        self.assertEqual((str(item.yesplan_day), item.yesplan_event), ("2026-12-12", "77"))
        self.assertEqual(timezone.localtime(item.start).strftime("%H:%M"), "19:15")
        self.assertEqual(timezone.localtime(item.end).strftime("%H:%M"), "23:45")
        from .views import serialize_item
        from django.test import RequestFactory

        with mock.patch("signage.yesplan.find_event", return_value=self.SHOW):
            t = serialize_item(item, RequestFactory().get("/"))["template"]
        self.assertEqual(t["heading"], "CATS")
        self.assertEqual(t["kicker"], "Vandaag in de PAY. Zaal:")
        self.assertEqual([r["label"] for r in t["rows"]], ["Ingang", "Zaal open", "Aanvang", "Pauze", "Einde"])


class StrakBeheerTests(TestCase):
    """Alle beheerpagina's openen zonder uitlegteksten en met een vast aantal databasevragen."""

    def setUp(self):
        self.client.force_login(User.objects.create_superuser("strak", "s@example.org", "x"))

    def test_lijsten_en_formulieren(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from .models import MediaFile, RSSFeed, Screen, ScreenGroup, Sjabloon, YesplanZaal

        groep = ScreenGroup.objects.create(name="Foyer")
        zaal = YesplanZaal.objects.create(yesplan_id="z1", code="Z1", display_name="Zaal 1")
        groep.zalen.add(zaal)
        for i in range(6):
            Screen.objects.create(name=f"Scherm {i}", group=groep)
        for model in (Screen, ScreenGroup, YesplanZaal, MediaFile, Sjabloon, RSSFeed, ContentItem):
            url = f"/beheer/signage/{model._meta.model_name}/"
            with CaptureQueriesContext(connection) as q:
                self.assertEqual(self.client.get(url).status_code, 200, url)
            self.assertLess(len(q), 25, f"{url}: {len(q)} queries")
        for model in (Screen, ScreenGroup, Sjabloon, RSSFeed, ContentItem):
            html = self.client.get(f"/beheer/signage/{model._meta.model_name}/add/").content.decode()
            self.assertNotIn('class="help"', html, model.__name__)


class StroomTests(TestCase):
    def setUp(self):
        self.groep = ScreenGroup.objects.create(name="Artiesten")
        self.screen = Screen.objects.create(
            name="Artiesteningang", group=self.groep, orientation="portrait",
            ip_address="192.168.0.2", auto_power=True,
        )

    def item(self, **kw):
        i = ContentItem.objects.create(title="x", kind="webpage", url="https://example.org", **kw)
        i.groups.set([self.groep])
        return i

    def moment(self, hh, mm=0):
        return timezone.localtime().replace(hour=hh, minute=mm, second=0, microsecond=0)

    def test_plays_at_dagelijks(self):
        from datetime import time

        i = self.item(time_from=time(8, 0), time_to=time(12, 45))
        self.assertTrue(i.plays_at(self.moment(9)))
        self.assertFalse(i.plays_at(self.moment(13)))
        nacht = self.item(time_from=time(22, 0), time_to=time(2, 0))
        self.assertTrue(nacht.plays_at(self.moment(23)))
        self.assertTrue(nacht.plays_at(self.moment(1)))
        self.assertFalse(nacht.plays_at(self.moment(12)))

    def test_gewenst_met_voorloop(self):
        from datetime import time

        from . import stroom

        self.item(time_from=time(8, 0), time_to=time(12, 0))
        self.assertEqual(stroom.gewenst(self.screen, self.moment(7, 0)), "uit")
        self.assertEqual(stroom.gewenst(self.screen, self.moment(7, 58)), "aan")  # binnen de voorloop
        self.assertEqual(stroom.gewenst(self.screen, self.moment(10)), "aan")
        self.assertEqual(stroom.gewenst(self.screen, self.moment(12, 30)), "uit")

    def test_ronde_stuurt_alleen_bij_verandering(self):
        from . import stroom

        with mock.patch("signage.stroom.mdc.power") as power:
            stroom.ronde(log=lambda m: None)  # niets gepland: uit
            stroom.ronde(log=lambda m: None)  # al uit: niets sturen
            self.assertEqual(power.call_count, 1)
            self.assertEqual(power.call_args[0][:2], ("192.168.0.2", "uit"))
            self.item()
            stroom.ronde(log=lambda m: None)
            self.assertEqual(power.call_args[0][:2], ("192.168.0.2", "aan"))
        self.screen.refresh_from_db()
        self.assertEqual(self.screen.power_state, "aan")

    def test_mislukt_wordt_opnieuw_geprobeerd(self):
        from . import mdc, stroom

        with mock.patch("signage.stroom.mdc.power", side_effect=mdc.MDCError("weg")) as power:
            stroom.ronde(log=lambda m: None)
            stroom.ronde(log=lambda m: None)
            self.assertEqual(power.call_count, 2)
        self.screen.refresh_from_db()
        self.assertEqual(self.screen.power_state, "")
        self.assertIn("mislukt", self.screen.power_note)


class TizenConfigTests(TestCase):
    def test_url_launcher_krijgt_een_app(self):
        import io
        import zipfile

        Screen.objects.create(name="Artiesteningang")
        xml = self.client.get("/tizen/artiesteningang/sssp_config.xml")
        wgt = self.client.get("/tizen/artiesteningang/sssp_dl.wgt")
        self.assertEqual(xml.status_code, 200)
        self.assertIn(b"<webtype>tizen</webtype>", xml.content)
        self.assertIn(b"<widgetname>sssp_dl</widgetname>", xml.content)
        self.assertIn(f"<size>{len(wgt.content)}</size>".encode(), xml.content)
        self.assertEqual(wgt.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(wgt.content)) as zf:
            self.assertEqual(sorted(zf.namelist()), ["config.xml", "icon.png", "index.html"])
            self.assertIn(b"http://testserver/artiesteningang/", zf.read("index.html"))
        self.assertEqual(self.client.get("/tizen/onbekend/sssp_dl.wgt").status_code, 404)


class ZaalVolgordeTests(TestCase):
    def test_sorteren_op_zaalvolgorde(self):
        from .models import YesplanZaal

        YesplanZaal.objects.create(yesplan_id="1", code="WTPY", display_name="PAY", volgorde=2)
        YesplanZaal.objects.create(yesplan_id="2", code="MCGZ", display_name="Grote Zaal", volgorde=1)
        events = [
            {"name": "a", "location": "PAY", "location_ids": ["1"]},
            {"name": "b", "location": "Grote Zaal", "location_ids": ["2"]},
            {"name": "c", "location": "Onbekend"},
            {"name": "d", "location": "PAY", "location_ids": ["1"]},
        ]
        self.assertEqual([e["name"] for e in yesplan.sort_by_zaal(events)], ["b", "a", "d", "c"])


class SlideshowTests(TestCase):
    def test_voeg_toe_aan_slideshow(self):
        from .admin import voeg_toe_aan_slideshow
        from .models import MediaFile, Slideshow

        show = Slideshow.objects.create(name="Kerst")
        a = MediaFile.objects.create(title="poster a", file="media/a.jpg", kind="image", width=1, height=1, size=1)
        b = MediaFile.objects.create(title="film b", file="media/b.mp4", kind="video", width=1, height=1, size=1)
        self.assertEqual(voeg_toe_aan_slideshow([a], show), 1)
        self.assertEqual(voeg_toe_aan_slideshow([b], show), 1)
        self.assertEqual([d.media.title for d in show.dias.all()], ["poster a", "film b"])


class SlideshowMenuTests(TestCase):
    def setUp(self):
        from .models import Dia, MediaFile, Slideshow

        self.groep = ScreenGroup.objects.create(name="Artiesteningang")
        self.screen = Screen.objects.create(name="Artiesteningang", key="ai", group=self.groep, orientation="landscape")
        self.show = Slideshow.objects.create(name="Kerst", standaard_duur=6)
        self.foto = MediaFile.objects.create(title="poster", file="media/p.jpg", kind="image", width=1, height=1, size=1)
        self.overzicht = ContentItem.objects.create(title="Dagoverzicht", kind="dayoverview", duration=20)
        Dia.objects.create(slideshow=self.show, volgorde=20, inhoud=self.overzicht)
        Dia.objects.create(slideshow=self.show, volgorde=10, media=self.foto)
        item = ContentItem.objects.create(title="Kerst", kind="slideshow", slideshow=self.show, time_from="08:00", time_to="12:00")
        item.groups.set([self.groep])

    def test_uitgeklapt_in_player(self):
        items = self.client.get("/api/player/ai/").json()["items"]
        self.assertEqual([(i["kind"], i["duration"]) for i in items], [("image", 6), ("dayoverview", 20)])
        self.assertTrue(all(i["time_from"] == "08:00" for i in items))
        self.assertEqual(len({i["id"] for i in items}), 2)

    def test_overgang_gaat_mee_naar_player(self):
        items = self.client.get("/api/player/ai/").json()["items"]
        self.assertEqual({i["transition"] for i in items}, {"crossfade"})
        self.show.overgang = "hard"
        self.show.save()
        items = self.client.get("/api/player/ai/").json()["items"]
        self.assertEqual({i["transition"] for i in items}, {"hard"})
        dia = self.show.dias.get(volgorde=20)
        dia.overgang = "crossfade"
        dia.save()
        items = self.client.get("/api/player/ai/").json()["items"]
        self.assertEqual([i["transition"] for i in items], ["hard", "crossfade"])

    def test_overlay_in_player(self):
        from .models import MediaFile

        items = self.client.get("/api/player/ai/").json()["items"]
        self.assertTrue(all("overlay" not in i for i in items))
        logo = MediaFile.objects.create(title="logo", file="media/logo.png", kind="image", width=1, height=1, size=1)
        self.show.overlay = logo
        self.show.save()
        dia = self.show.dias.get(volgorde=10)
        dia.overlay_tekst = "Nog 2 plaatsen"
        dia.tekst_positie = "boven"
        dia.save()
        items = self.client.get("/api/player/ai/").json()["items"]
        self.assertEqual(items[0]["overlay"]["text"], "Nog 2 plaatsen")
        self.assertEqual(items[0]["overlay"]["position"], "boven")
        self.assertTrue(items[0]["overlay"]["src"].endswith("/media/media/logo.png"))
        self.assertTrue(items[1]["overlay"]["src"].endswith("/media/media/logo.png"))
        self.assertEqual(items[1]["overlay"]["text"], "")

    def test_dia_moet_een_keuze_hebben(self):
        from django.core.exceptions import ValidationError

        from .models import Dia

        with self.assertRaises(ValidationError):
            Dia(slideshow=self.show).full_clean()
        with self.assertRaises(ValidationError):
            Dia(slideshow=self.show, media=self.foto, inhoud=self.overzicht).full_clean()

    def test_beheer_en_voorbeeld(self):
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_superuser("b", "", "b"))
        self.assertEqual(self.client.get(f"/beheer/signage/slideshow/{self.show.pk}/change/").status_code, 200)
        self.assertEqual(self.client.get("/beheer/signage/slideshow/").status_code, 200)
        self.assertEqual(self.client.get(f"/voorbeeld/slideshow/{self.show.pk}/").status_code, 200)
        self.assertEqual(len(self.client.get(f"/api/slideshow/{self.show.pk}/").json()["items"]), 2)


class SlideshowInZichzelfTests(TestCase):
    def test_dia_die_zelf_slideshow_is_wordt_overgeslagen(self):
        from .models import Dia, Slideshow

        g = ScreenGroup.objects.create(name="A")
        Screen.objects.create(name="A", key="a", group=g)
        show = Slideshow.objects.create(name="S")
        item = ContentItem.objects.create(title="x", kind="slideshow", slideshow=show)
        item.groups.set([g])
        Dia.objects.create(slideshow=show, inhoud=item)
        self.assertEqual(self.client.get("/api/player/a/").json()["items"], [])


class TijdblokkenTests(TestCase):
    def test_opbouw_voorstelling_afbouw_zonder_pauze(self):
        from signage.yesplan import blocks_from_schedule
        entries = [
            {"starttime": "2026-12-10T13:00:00+01:00", "description": "Opbouw (start)"},
            {"starttime": "2026-12-10T17:00:00+01:00", "description": "Opbouw (stop)"},
            {"starttime": "2026-12-10T19:00:00+01:00", "description": "Aankomst techniek"},
            {"starttime": "2026-12-10T20:00:00+01:00", "description": "Voorstelling (start)"},
            {"starttime": "2026-12-10T21:00:00+01:00", "description": "Pauze (start)"},
            {"starttime": "2026-12-10T21:25:00+01:00", "description": "Pauze (stop)"},
            {"starttime": "2026-12-10T22:25:00+01:00", "description": "Voorstelling (stop)"},
            {"starttime": "2026-12-10T22:25:00+01:00", "description": "Afbouw (start)"},
            {"starttime": "2026-12-10T23:30:00+01:00", "description": "Afbouw (stop)"},
        ]
        blokken = blocks_from_schedule(entries)
        self.assertEqual([b["name"] for b in blokken], ["Opbouw", "Voorstelling", "Afbouw"])
        self.assertEqual((blokken[1]["start_text"], blokken[1]["end_text"]), ("20:00", "22:25"))

    def test_herhaald_blok_wordt_per_keer_gepaard(self):
        from signage.yesplan import blocks_from_schedule
        entries = [
            {"starttime": "2026-12-09T10:30:00+01:00", "description": "Kerstmarkt (start)"},
            {"starttime": "2026-12-09T12:30:00+01:00", "description": "Kerstmarkt (stop)"},
            {"starttime": "2026-12-09T14:00:00+01:00", "description": "Kerstmarkt (start)"},
            {"starttime": "2026-12-09T16:00:00+01:00", "description": "Kerstmarkt (stop)"},
        ]
        blokken = blocks_from_schedule(entries)
        self.assertEqual([(b["start_text"], b["end_text"]) for b in blokken], [("10:30", "12:30"), ("14:00", "16:00")])


class AgendaVerwijderenTests(TestCase):
    def test_knop_en_verwijderen_vanuit_popup(self):
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_superuser("v", "", "v"))
        self.assertContains(self.client.get("/beheer/agenda/"), "agenda-modal-delete")
        item = ContentItem.objects.create(title="Weg ermee", kind="image")
        url = f"/beheer/signage/contentitem/{item.pk}/delete/?_popup=1"
        self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.post(url, {"post": "yes", "_popup": "1"})
        self.assertContains(r, "django-admin-popup-response-constants")
        self.assertFalse(ContentItem.objects.filter(pk=item.pk).exists())


class HelderheidTests(TestCase):
    def test_buiten_bereik_geweigerd(self):
        from signage import mdc

        with self.assertRaises(mdc.MDCError):
            mdc.brightness("192.0.2.1", 120)

    def test_opslaan_in_beheer_stuurt_naar_scherm(self):
        from unittest import mock

        from django.contrib.auth.models import User

        scherm = Screen.objects.create(name="Test", key="t", ip_address="192.0.2.5")
        self.client.force_login(User.objects.create_superuser("h", "", "h"))
        url = f"/beheer/signage/screen/{scherm.pk}/change/"
        form = self.client.get(url).context["adminform"].form
        data = {k: v for k, v in form.initial.items() if v is not None and not isinstance(v, list)}
        data.update({"brightness": "60", "zalen": []})
        with mock.patch("signage.mdc.brightness", return_value=60) as zet:
            r = self.client.post(url, data, follow=True)
        self.assertEqual(r.status_code, 200)
        scherm.refresh_from_db()
        self.assertEqual(scherm.brightness, 60)
        zet.assert_called_once()


class MediaMappenTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User

        from .models import MediaFile, MediaMap

        self.client.force_login(User.objects.create_superuser("mm", "", "x"))
        self.map = MediaMap.objects.create(name="Horeca")
        self.a = MediaFile.objects.create(title="menukaart", file="media/a.jpg", kind="image", map=self.map)
        self.b = MediaFile.objects.create(title="poster", file="media/b.jpg", kind="image")

    def test_mappenbalk_en_filter(self):
        r = self.client.get("/beheer/signage/mediafile/")
        self.assertContains(r, "📁 Horeca")
        r = self.client.get(f"/beheer/signage/mediafile/?map__id__exact={self.map.pk}")
        self.assertContains(r, "menukaart")
        self.assertNotContains(r, ">poster<")
        self.assertEqual(self.client.get("/beheer/signage/mediamap/").status_code, 200)
        self.assertEqual(self.client.get("/beheer/signage/mediacategorie/").status_code, 200)

    def test_verplaatsen_en_categorie_acties(self):
        from .models import MediaCategorie

        url = "/beheer/signage/mediafile/"
        sel = {"_selected_action": [self.a.pk, self.b.pk]}
        self.assertContains(self.client.post(url, {**sel, "action": "naar_map"}), "Verplaatsen naar map")
        self.client.post(url, {**sel, "action": "naar_map", "map_kiezen": "1", "nieuwe_map": "Kerst"})
        self.a.refresh_from_db(); self.b.refresh_from_db()
        self.assertEqual((self.a.map.name, self.b.map.name), ("Kerst", "Kerst"))
        self.client.post(url, {**sel, "action": "naar_map", "map_kiezen": "1", "map": "geen"})
        self.b.refresh_from_db()
        self.assertIsNone(self.b.map)
        self.client.post(url, {**sel, "action": "categorie_erbij", "categorie_kiezen": "1", "nieuwe_categorie": "kerst"})
        self.assertEqual(MediaCategorie.objects.get(name="kerst").bestanden.count(), 2)

    def test_niet_in_menu(self):
        r = self.client.get("/beheer/")
        self.assertNotContains(r, "/beheer/signage/mediamap/")


class GroepRechtenTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser("paul", password="x" * 12)
        self.client.force_login(self.admin)
        self.bar = ScreenGroup.objects.create(name="Bar")
        self.jan = User.objects.create_user("jan", password="x" * 12)

    def test_groep_maken_met_vinkjes(self):
        from .rechten import ONDERDELEN

        planning = [i for i, o in enumerate(ONDERDELEN) if o[0].startswith("Planning")][0]
        schermen = [i for i, o in enumerate(ONDERDELEN) if o[0] == "Schermen"][0]
        resp = self.client.post("/beheer/auth/group/add/", {
            "name": "Publieksservice",
            "rechten": [f"{planning}:change", f"{planning}:add", f"{schermen}:view"],
            "schermgroepen": [self.bar.pk],
            "leden": [self.jan.pk],
        })
        self.assertEqual(resp.status_code, 302, resp.content[:2000])
        g = Group.objects.get(name="Publieksservice")
        codes = set(g.permissions.values_list("codename", flat=True))
        self.assertEqual(codes, {"view_contentitem", "add_contentitem", "change_contentitem", "view_screen"})
        self.assertEqual(list(self.bar.editor_groups.all()), [g])
        self.jan.refresh_from_db()
        self.assertTrue(self.jan.is_staff)
        self.assertIn(g, self.jan.groups.all())

        # Het scherm toont de vinkjes weer, en het menu van Jan alleen zijn onderdelen.
        resp = self.client.get(f"/beheer/auth/group/{g.pk}/change/")
        self.assertContains(resp, f'value="{schermen}:view" data-actie="view" aria-label="Schermen zien" checked')
        self.client.force_login(self.jan)
        resp = self.client.get("/beheer/")
        self.assertContains(resp, "Agenda")
        self.assertNotContains(resp, "/beheer/signage/sjabloon/")

    def test_zonder_planning_geen_agenda(self):
        g = Group.objects.create(name="Kijkers")
        self.jan.is_staff = True
        self.jan.save()
        self.jan.groups.add(g)
        self.client.force_login(self.jan)
        from django.urls import reverse

        self.assertEqual(self.client.get(reverse("agenda")).status_code, 403)

    def test_setup_roles_laat_aanpassingen_staan(self):
        from django.core.management import call_command

        call_command("setup_roles", verbosity=0)
        horeca = Group.objects.get(name="Horeca")
        horeca.permissions.clear()
        call_command("setup_roles", verbosity=0)
        self.assertFalse(horeca.permissions.exists())
        call_command("setup_roles", "--opnieuw", verbosity=0)
        self.assertTrue(horeca.permissions.filter(codename="change_contentitem").exists())


class TijdschemaTijdenTests(TestCase):
    def test_voorstelling_en_pauze_uit_tijdschema(self):
        from signage.yesplan import times_from_schedule

        entries = [{"starttime": t, "description": d} for t, d in [
            ("2026-12-10T13:00:00+01:00", "Opbouw (start)"), ("2026-12-10T17:00:00+01:00", "Opbouw (stop)"),
            ("2026-12-10T20:00:00+01:00", "Voorstelling (start)"), ("2026-12-10T21:00:00+01:00", "Pauze (start)"),
            ("2026-12-10T21:25:00+01:00", "Pauze (stop)"), ("2026-12-10T22:25:00+01:00", "Voorstelling (stop)"),
            ("2026-12-10T19:30:00+01:00", "Zaal open"),
        ]]
        st = times_from_schedule(entries)
        self.assertEqual([st[k][11:16] for k in ("show_start", "show_stop", "pause_start", "pause_stop", "doors")],
                         ["20:00", "22:25", "21:00", "21:25", "19:30"])

    def test_pauze_tekst(self):
        from signage.views import pauze

        self.assertEqual(pauze({"pause_start_text": "21:00", "pause_end_text": "21:25"}), "21:00 – 21:25")
        self.assertEqual(pauze({"pause_end_text": "21:25"}), "tot 21:25")


class YesplanSleutelLektNietTests(TestCase):
    def test_sleutel_niet_in_foutmelding(self):
        import requests

        cfg = YesplanSettings.load()
        cfg.base_url, cfg.api_key = "https://theater.yesplan.nl", "supergeheim123"
        cfg.save()
        from django.core.cache import cache

        cache.clear()
        fout = requests.ConnectionError(
            "HTTPSConnectionPool: Max retries exceeded with url: /api/events/date:01-01-2027?api_key=supergeheim123")
        with mock.patch("signage.yesplan.requests.get", side_effect=fout):
            data = yesplan.day_overview(force=True)
        self.assertNotIn("supergeheim123", data["error"])
        self.assertNotIn("supergeheim123", YesplanSettings.load().last_error)
        resp = self.client.get("/api/dagoverzicht/")
        self.assertNotIn("supergeheim123", resp.content.decode())


class HelderheidUitlezenTests(TestCase):
    def test_live_stand_staat_bij_het_veld(self):
        from signage import mdc

        scherm = Screen.objects.create(name="Test", key="t", ip_address="192.0.2.5")
        self.client.force_login(User.objects.create_superuser("h", "", "h"))
        with mock.patch("signage.mdc.brightness", return_value=42):
            r = self.client.get(f"/beheer/signage/screen/{scherm.pk}/change/")
        form = r.context["adminform"].form
        self.assertEqual(form.initial["brightness"], 42)
        self.assertIn("stand van het scherm op dit moment", form.fields["brightness"].help_text)
        with mock.patch("signage.mdc.brightness", side_effect=mdc.MDCError("weg")):
            r = self.client.get(f"/beheer/signage/screen/{scherm.pk}/change/")
        self.assertIn("Kon de huidige stand niet uitlezen", r.context["adminform"].form.fields["brightness"].help_text)


class RechtenAanscherpingTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import Permission

        self.techniek = User.objects.create_user("tech", password="x", is_staff=True)
        self.techniek.user_permissions.set(Permission.objects.filter(
            content_type__app_label__in=["auth", "signage"]).exclude(codename="manage_all_content")
            | Permission.objects.filter(codename="manage_all_content"))
        self.baas = User.objects.create_superuser("baas", "", "x")

    def test_geen_superuser_maken_zonder_superuser(self):
        self.client.force_login(self.techniek)
        r = self.client.get(f"/beheer/auth/user/{self.techniek.pk}/change/")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("is_superuser", r.context["adminform"].form.fields)
        self.assertNotIn("user_permissions", r.context["adminform"].form.fields)
        # Een superuser-account is voor hen onzichtbaar
        r = self.client.get(f"/beheer/auth/user/{self.baas.pk}/change/")
        self.assertNotEqual(r.status_code, 200)

    def test_superuser_ziet_alles(self):
        self.client.force_login(self.baas)
        r = self.client.get(f"/beheer/auth/user/{self.techniek.pk}/change/")
        self.assertIn("is_superuser", r.context["adminform"].form.fields)

    def test_alleen_zien_mag_geen_acties(self):
        from django.contrib.auth.models import Permission

        kijker = User.objects.create_user("kijk", password="x", is_staff=True)
        kijker.user_permissions.set(Permission.objects.filter(codename__in=["view_screen", "view_contentitem"]))
        self.client.force_login(kijker)
        r = self.client.get("/beheer/signage/screen/")
        self.assertNotIn("reload_players", r.content.decode())
        r = self.client.get("/beheer/signage/contentitem/")
        self.assertNotIn('value="duplicate"', r.content.decode())

    def test_yesplan_velden_alleen_met_recht(self):
        kijker = User.objects.create_user("kijk2", password="x", is_staff=True)
        self.client.force_login(kijker)
        self.assertEqual(self.client.get("/beheer-hulp/yesplan-velden/").status_code, 403)

    def test_groepen_van_anderen_blijven_staan(self):
        horeca_afd = Group.objects.create(name="Horeca")
        from django.contrib.auth.models import Permission

        horeca_afd.permissions.set(Permission.objects.filter(codename__in=["view_contentitem", "change_contentitem"]))
        bar = ScreenGroup.objects.create(name="Bar")
        bar.editor_groups.add(horeca_afd)
        foyer = ScreenGroup.objects.create(name="Foyer")
        item = ContentItem.objects.create(title="Menu", kind="webpage", url="https://example.org")
        item.groups.set([bar, foyer])
        u = User.objects.create_user("bar", password="x", is_staff=True)
        u.groups.add(horeca_afd)
        self.client.force_login(u)
        url = f"/beheer/signage/contentitem/{item.pk}/change/"
        form = self.client.get(url).context["adminform"].form
        data = {k: v for k, v in form.initial.items() if isinstance(v, (str, int)) and k != "file"}
        data.update({"title": "Menu 2", "groups": [bar.pk], "weekdays": list("1234567"), "kind": "webpage",
                     "url": "https://example.org"})
        r = self.client.post(url, data)
        self.assertEqual(r.status_code, 302, r.context["adminform"].form.errors if r.context else "")
        item.refresh_from_db()
        self.assertEqual(item.title, "Menu 2")
        self.assertEqual(set(item.groups.all()), {bar, foyer})


class MediaOpruimenTests(MediaEnSjabloonTests):
    def test_verwijderen_haalt_bestand_van_schijf(self):
        import os

        from django.core.files.base import ContentFile

        from .models import Dia, MediaFile, Slideshow

        mf = MediaFile(title="weg")
        mf.file.save("weg.png", ContentFile(_png()), save=False)
        mf.save()
        pad = mf.file.path
        self.assertTrue(os.path.exists(pad))
        # In gebruik in een slideshow: dat staat in de lijst
        show = Slideshow.objects.create(name="Kerst")
        dia = Dia.objects.create(slideshow=show, media=mf)
        r = self.client.get("/beheer/signage/mediafile/")
        self.assertIn("slideshow Kerst", r.content.decode())
        dia.delete()
        with self.captureOnCommitCallbacks(execute=True):
            mf.delete()
        self.assertFalse(os.path.exists(pad))


class VersieTests(TestCase):
    def setUp(self):
        from . import versie

        versie.wijzigingen.cache_clear()
        versie.bouwinfo.cache_clear()
        self.admin = User.objects.create_superuser("baas", "b@x.nl", "pw")

    def test_wijzigingen_gelezen(self):
        from . import versie

        versies = versie.wijzigingen()
        self.assertTrue(versies)
        self.assertRegex(versies[0]["nummer"], r"^\d+\.\d+\.\d+$")
        self.assertTrue(all(v["punten"] for v in versies))
        self.assertEqual(versie.huidige()["nummer"], versies[0]["nummer"])

    def test_bouwinfo_uit_bestand(self):
        import json
        import tempfile
        from pathlib import Path

        from . import versie

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bouwinfo.json"
            p.write_text(json.dumps({"commit": "abc1234", "tak": "main", "geinstalleerd": "2026-12-10 20:00"}))
            with mock.patch.object(versie, "BOUWINFO", p):
                versie.bouwinfo.cache_clear()
                info = versie.huidige()
        self.assertEqual(info["commit"], "abc1234")
        self.assertEqual(info["geinstalleerd"], "2026-12-10 20:00")

    def test_pagina_en_voet(self):
        from . import versie

        self.client.force_login(self.admin)
        r = self.client.get("/beheer/versie/")
        self.assertContains(r, "Versie en wijzigingen")
        self.assertContains(r, versie.wijzigingen()[-1]["punten"][0])
        r = self.client.get("/beheer/")
        self.assertContains(r, f"Narrowcasting versie {versie.huidige()['nummer']}")

    def test_pagina_alleen_ingelogd(self):
        r = self.client.get("/beheer/versie/")
        self.assertEqual(r.status_code, 302)
class BewegwijzeringTests(TestCase):
    """Automatische bewegwijzering per voorstelling: vanzelf op het scherm, afvinken, overslaan, aanpassen."""

    def setUp(self):
        from datetime import datetime

        from .models import WegwijsRegel, YesplanZaal

        self.user = User.objects.create_superuser("bw", "bw@example.org", "x")
        self.client.force_login(self.user)
        self.pay = YesplanZaal.objects.create(yesplan_id="z1", code="PAY. Zaal", display_name="PAY. Zaal")
        self.kleine = YesplanZaal.objects.create(yesplan_id="z2", code="Kleine Zaal", display_name="Kleine Zaal")
        self.groep = ScreenGroup.objects.create(name="Foyer")
        self.foyer = Screen.objects.create(name="Foyer 1", group=self.groep)
        self.trap = Screen.objects.create(name="Trap")
        self.los = Screen.objects.create(name="Kassa")
        # Groepsregel voor PAY, plus een eigen regel op de trap voor de kleine zaal met uitgang.
        WegwijsRegel.objects.create(group=self.groep, zaal=self.pay, pijl="left", info_rows="Ingang: F")
        WegwijsRegel.objects.create(screen=self.trap, zaal=self.kleine, pijl="up", uitgang_pijl="down")
        self.day = timezone.localdate() + timedelta(days=1)
        tz = timezone.get_current_timezone()
        start = datetime.combine(self.day, datetime.min.time(), tzinfo=tz).replace(hour=20, minute=15)
        self.show = {"id": "77", "name": "CATS", "location": "PAY. Zaal", "location_ids": ["z1"],
                     "start": start.isoformat(), "start_text": "20:15",
                     "end": (start + timedelta(hours=2, minutes=30)).isoformat(), "end_text": "22:45",
                     "doors_text": "19:30", "day": self.day.isoformat()}
        self.show2 = {**self.show, "id": "88", "name": "Cabaret", "location": "Kleine Zaal", "location_ids": ["z2"]}
        p = mock.patch("signage.yesplan.events_for_range", return_value=([self.show, self.show2], []))
        p.start()
        self.addCleanup(p.stop)
        f = mock.patch("signage.yesplan.find_event",
                       side_effect=lambda day, eid: next((s for s in (self.show, self.show2) if s["id"] == str(eid)), None))
        f.start()
        self.addCleanup(f.stop)

    def _data(self):
        r = self.client.get("/beheer/bewegwijzering/data/", {"start": self.day.isoformat(),
                                                             "end": (self.day + timedelta(days=1)).isoformat()})
        self.assertEqual(r.status_code, 200)
        return {e["id"]: e["extendedProps"] for e in r.json()["events"]}

    def _actie(self, **body):
        import json

        return self.client.post("/beheer/bewegwijzering/actie/", json.dumps(body), content_type="application/json")

    def test_voorstellen_per_scherm_en_groep(self):
        data = self._data()
        d = self.day.isoformat()
        self.assertEqual(set(data), {f"{d}|77|zaal", f"{d}|88|zaal", f"{d}|88|uitgang"})
        cats = data[f"{d}|77|zaal"]
        self.assertEqual([(s["naam"], s["pijl"], s["via"], s["status"]) for s in cats["schermen"]],
                         [("Foyer 1", "←", "Foyer", "automatisch")])
        self.assertEqual((cats["schermen"][0]["van_tekst"], cats["schermen"][0]["tot_tekst"]), ("19:15", "23:45"))
        # Met uitgang: naar de zaal tot 10 min voor het einde, uitgang tot 30 min erna.
        zaal = data[f"{d}|88|zaal"]["schermen"][0]
        uit = data[f"{d}|88|uitgang"]["schermen"][0]
        self.assertEqual((zaal["van_tekst"], zaal["tot_tekst"]), ("19:15", "22:35"))
        self.assertEqual((uit["van_tekst"], uit["tot_tekst"], uit["pijl"]), ("22:35", "23:15", "↓"))
        r = self.client.get("/beheer/bewegwijzering/")
        self.assertContains(r, "Alles in beeld afvinken")

    def test_vanzelf_op_het_scherm_en_overslaan(self):
        from datetime import datetime

        from .views import items_for_screen, serialize_item
        from django.test import RequestFactory

        moment = datetime.fromisoformat(self.show["start"])

        def auto(screen):
            with mock.patch("signage.bewegwijzering.timezone.now", return_value=moment):
                return [i for i in items_for_screen(screen) if isinstance(i.id, str)]

        items = auto(self.foyer)
        self.assertEqual(len(items), 1)
        t = serialize_item(items[0], RequestFactory().get("/"))["template"]
        self.assertEqual((t["heading"], t["arrow"]), ("CATS", "left"))
        self.assertEqual([r["label"] for r in t["rows"]][:2], ["Ingang", "Zaal open"])
        self.assertEqual(auto(self.los), [])
        r = self._actie(actie="overslaan", day=self.day.isoformat(), event_id="77", soort="zaal",
                        schermen=[self.foyer.pk])
        self.assertTrue(r.json()["ok"])
        self.assertEqual(auto(self.foyer), [])
        self._actie(actie="automatisch", day=self.day.isoformat(), event_id="77", soort="zaal", schermen=[self.foyer.pk])
        self.assertEqual(len(auto(self.foyer)), 1)

    def test_afvinken_zichtbaar_met_naam(self):
        r = self._actie(actie="controleer_alles", start=self.day.isoformat(), end=(self.day + timedelta(days=1)).isoformat())
        self.assertEqual(r.json()["aantal"], 3)
        for blok in self._data().values():
            self.assertEqual(blok["status"], "gecontroleerd")
            self.assertEqual(blok["schermen"][0]["door"], "bw")

    def test_aanpassen_maakt_planning_item(self):
        d = self.day.isoformat()
        r = self._actie(actie="aanpassen", day=d, event_id="77", soort="zaal", schermen=[self.foyer.pk])
        self.assertTrue(r.json()["ok"], r.content)
        item = ContentItem.objects.get()
        self.assertEqual(list(item.screens.all()), [self.foyer])
        self.assertEqual((item.arrow, item.info_rows, item.yesplan_event), ("left", "Ingang: F", "77"))
        self.assertEqual(self._data()[f"{d}|77|zaal"]["schermen"][0]["status"], "aangepast")
        # Het eigen item vervangt het automatische: niet dubbel op het scherm.
        from datetime import datetime

        from .views import items_for_screen

        with mock.patch("signage.bewegwijzering.timezone.now", return_value=datetime.fromisoformat(self.show["start"])):
            self.assertEqual([i for i in items_for_screen(self.foyer) if isinstance(i.id, str)], [])
        # Item verwijderen = terug naar automatisch.
        item.delete()
        self.assertEqual(self._data()[f"{d}|77|zaal"]["schermen"][0]["status"], "automatisch")

    def test_alleen_met_rechten(self):
        horeca = User.objects.create_user("h", password="x", is_staff=True)
        self.client.force_login(horeca)
        self.assertEqual(self.client.get("/beheer/bewegwijzering/").status_code, 403)
        self.assertEqual(self._actie(actie="controleer_alles", start="2026-01-01", end="2026-01-02").status_code, 403)
        from django.core.management import call_command

        call_command("setup_roles", verbosity=0)
        marketing = User.objects.create_user("m", password="x", is_staff=True)
        marketing.groups.add(Group.objects.get(name="Marketing"))
        self.client.force_login(marketing)
        self.assertEqual(self.client.get("/beheer/bewegwijzering/").status_code, 200)
        self.assertEqual(self.client.get("/beheer/signage/wegwijsregel/add/").status_code, 200)
