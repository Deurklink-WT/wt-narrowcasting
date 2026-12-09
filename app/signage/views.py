import base64
import hashlib
import json
import re
from datetime import timedelta
from pathlib import Path

from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from urllib.parse import urlparse

from . import ov, rss, tizenpkg, videodraai, yesplan
from .models import AlgemeenScherm, ContentItem, Screen, Sjabloon, Slideshow

_HERE = Path(__file__).resolve().parent


def _player_version():
    h = hashlib.sha1()
    for rel in ("static/signage/player.js", "static/signage/player.css", "templates/signage/player.html",
                "static/signage/player-buffer.js"):
        h.update((_HERE / rel).read_bytes())
    return h.hexdigest()[:12]


PLAYER_VERSION = _player_version()


def _client_ip(request):
    fwd = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")) or None


def serialize_item(item, request):
    data = {
        "id": item.id,
        "kind": item.kind,
        "title": item.title,
        "duration": item.duration,
        "src": request.build_absolute_uri(src.url) if (src := item.source_file()) else "",
        "url": item.url,
        "start": timezone.localtime(item.start).isoformat() if item.start else None,
        "end": timezone.localtime(item.end).isoformat() if item.end else None,
        "weekdays": item.weekdays or "1234567",
        "time_from": item.time_from.strftime("%H:%M") if item.time_from else None,
        "time_to": item.time_to.strftime("%H:%M") if item.time_to else None,
        "modified": item.modified.isoformat(),
    }
    feed_url = item.rss_feed.url if item.rss_feed_id else item.url
    if item.kind == ContentItem.KIND_RSS and feed_url:
        feed = rss.feed(feed_url, min(max(item.rss_count, 1), 10))
        data["rss"] = {
            "title": item.heading or feed.get("feed_title") or "Nieuws",
            "source": feed.get("feed_title", ""),
            "items": feed.get("items", []),
            "error": feed.get("error", ""),
        }
        # Zodat de player ziet dat er nieuwe berichten zijn.
        data["modified"] = data["modified"] + "|" + "|".join(i["title"] for i in feed.get("items", []))[:200]
    if item.kind == ContentItem.KIND_OV:
        dep = ov.departures(min(max(item.rss_count, 1), 12))
        data["ov"] = {"title": item.heading or "Vertrektijden treinen", **dep}
        data["modified"] = data["modified"] + "|" + "|".join(f"{d['time']}{d['delay']}{d['track']}" for d in dep["items"])
    if item.kind == ContentItem.KIND_TEMPLATE:
        sj = item._sj()
        show = yesplan.find_event(item.yesplan_day, item.yesplan_event) if item.yesplan_event else None
        data["template"] = {
            "layout": sj.layout if sj else "wayfinding",
            "color": sj.color if sj else "paars",
            "logo": sj.show_logo if sj else True,
            "bar": sj.show_bar if sj else True,
            "arrow": item.arrow,
            "kicker": item.text("kicker"),
            "heading": item.text("heading"),
            "subheading": item.text("subheading"),
            "rows": item.info_rows_list(),
        }
        if show:
            # Gekoppelde voorstelling: titel, zaal en actuele tijden uit Yesplan.
            t = data["template"]
            t["heading"] = item.heading or show["name"] or t["heading"]
            if not item.kicker and show.get("location"):
                t["kicker"] = f"Vandaag in de {show['location']}:"
            for label, key in (("Zaal open", "doors_text"), ("Aanvang", "start_text"),
                               ("Einde pauze", "pause_end_text"), ("Einde", "end_text")):
                if show.get(key):
                    t["rows"].append({"label": label, "value": show[key]})
            data["modified"] += "|" + "|".join(show.get(k) or "" for k in ("name", "doors_text", "start_text", "end_text"))
        if sj:
            data["modified"] += f"|sj{sj.pk}"
    return data


def _dia_payload(parent, dia, request, nr):
    """Eén dia van een slideshow als gewoon item voor de player, met de planning van de slideshow."""
    show = parent.slideshow
    if dia.inhoud_id:
        bron = dia.inhoud
        if not bron.is_active or bron.kind == ContentItem.KIND_SLIDESHOW:
            return None  # een slideshow in een slideshow kan niet
        data = serialize_item(bron, request)
        data["duration"] = dia.duur or bron.duration or show.standaard_duur
        data["modified"] = f"{data['modified']}|{bron.modified.isoformat()}"
    else:
        mf = dia.media
        video = mf.kind == "video"
        data = {
            "kind": ContentItem.KIND_VIDEO if video else ContentItem.KIND_IMAGE,
            "title": mf.title,
            "duration": dia.duur or (0 if video else show.standaard_duur),
            "src": request.build_absolute_uri(mf.file.url),
            "url": "",
            "modified": mf.created.isoformat(),
        }
    data.update({
        "id": f"s{parent.pk}-{dia.pk}-{nr}",
        "transition": dia.overgang or show.overgang,
        "start": timezone.localtime(parent.start).isoformat() if parent.start else None,
        "end": timezone.localtime(parent.end).isoformat() if parent.end else None,
        "weekdays": parent.weekdays or "1234567",
        "time_from": parent.time_from.strftime("%H:%M") if parent.time_from else None,
        "time_to": parent.time_to.strftime("%H:%M") if parent.time_to else None,
    })
    data["modified"] = f"{data['modified']}|{parent.modified.isoformat()}|{show.modified.isoformat()}"
    return data


def playlist_payload(items, request):
    """Items voor de player; een slideshow wordt uitgeklapt in zijn dia's, op zijn plek in de volgorde."""
    out = []
    for item in items:
        if item.kind == ContentItem.KIND_SLIDESHOW:
            if not item.slideshow_id:
                continue
            for nr, dia in enumerate(item.slideshow.dias.select_related("media", "inhoud").all()):
                d = _dia_payload(item, dia, request, nr)
                if d:
                    out.append(d)
        else:
            out.append(serialize_item(item, request))
    return out


def items_for_screen(screen):
    now = timezone.now()
    qs = (
        ContentItem.objects.filter(is_active=True)
        .filter(Q(screens=screen) | Q(groups__screens=screen))
        .filter(orientation__in=["all", screen.orientation])
        .filter(Q(end__isnull=True) | Q(end__gte=now))
        # items die binnen een dag starten alvast meesturen, de player bewaakt de exacte tijd
        .filter(Q(start__isnull=True) | Q(start__lte=now + timedelta(days=1)))
        .distinct()
        .select_related("media", "sjabloon__media", "rss_feed", "slideshow")
        .order_by("order", "title")
    )
    return list(qs)


def _screen_payload(screen):
    return {
        "name": screen.name,
        "key": screen.key,
        "orientation": screen.orientation,
        "rotation": screen.rotation,
        "reload_token": screen.reload_token,
        "identify": _identify_payload(screen),
    }


def _identify_payload(screen):
    if not screen.identifying:
        return None
    return {
        "until": timezone.localtime(screen.identify_until).isoformat(),
        "name": screen.name,
        "key": screen.key,
        "group": screen.group.name if screen.group_id else "",
        "location": screen.location,
        "orientation": "staand" if screen.orientation == "portrait" else "liggend",
        "ip": screen.ip_address or "",
        "model": screen.model,
    }


@never_cache
def player(request, key):
    screen = get_object_or_404(Screen, key=key)
    return render(
        request,
        "signage/player.html",
        {
            "screen": screen,
            "config": {
                "api": f"/api/player/{screen.key}/",
                "screen": _screen_payload(screen),
                "player_version": PLAYER_VERSION,
            },
        },
    )


def _cors(resp):
    """De Tizen-app draait niet op dit webadres maar vanaf het scherm zelf; die mag de API ook lezen."""
    resp["Access-Control-Allow-Origin"] = "*"
    return resp


def _speler_info(request):
    """Wat de player over zichzelf meldt: 'browser' of 'Tizen-app 1', plus de lokale buffer."""
    app = request.GET.get("app", "")[:20]
    if not app:
        return "browser (geen lokale buffer)"
    tekst = f"Tizen-app {app}"
    buf = request.GET.get("buffer", "")
    m = re.fullmatch(r"(\d+)/(\d+)/(\d+)", buf)
    if m:
        klaar, nodig, mb = (int(x) for x in m.groups())
        tekst += f" · buffer {klaar} van {nodig} bestanden, {mb} MB"
    elif buf:
        tekst += f" · buffer: {buf[:80]}"
    return tekst[:200]


def algemeen_payload(screen, request):
    """Het algemene scherm (terugvaller) voor dit scherm, zonder planning: dat bepaalt de player."""
    inst = AlgemeenScherm.load()
    item = None
    if screen and screen.group_id and screen.group.algemeen_scherm_id:
        item = screen.group.algemeen_scherm
    elif inst.inhoud_id:
        item = inst.inhoud
    items = []
    if item and item.is_active:
        items = playlist_payload([item], request)
        for d in items:
            d["id"] = f"alg-{d['id']}"
            d.update({"start": None, "end": None, "weekdays": "1234567", "time_from": None, "time_to": None})
        if screen:
            items = _draai_videos(items, screen, request)
    return {
        "items": items,
        "bij_niets_gepland": inst.bij_niets_gepland,
        "na_minuten_offline": inst.na_minuten_offline,
    }


@never_cache
def api_playlist(request, key):
    screen = Screen.objects.filter(key=key).select_related("group__algemeen_scherm").first()
    if not screen:
        raise Http404("Onbekend scherm")
    Screen.objects.filter(pk=screen.pk).update(
        last_seen=timezone.now(),
        last_ip=_client_ip(request),
        last_user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
        speler_info=_speler_info(request),
    )
    items = items_for_screen(screen) if screen.is_active else []
    return _cors(JsonResponse(
        {
            "screen": _screen_payload(screen),
            "player_version": PLAYER_VERSION,
            "server_time": timezone.localtime().isoformat(),
            "items": _draai_videos(playlist_payload(items, request), screen, request),
            "algemeen": algemeen_payload(screen, request) if screen.is_active else None,
        }
    ))


def _draai_videos(items, screen, request):
    """Op een scherm dat de player zelf draait: video's vervangen door een vooraf gedraaide versie.

    Samsung speelt video op een aparte laag die de CSS-rotatie negeert; een vooraf gedraaid
    filmpje (dat de player daarna niet meer draait) staat dan wel goed. Zolang de gedraaide
    versie nog gemaakt wordt, krijgt het scherm het origineel.
    """
    hoek = (screen.rotation or 0) % 360
    if not hoek:
        return items
    for it in items:
        if it.get("kind") != ContentItem.KIND_VIDEO or not it.get("src"):
            continue
        pad = videodraai.gedraaide_url(urlparse(it["src"]).path, hoek)
        if pad:
            it["src"] = request.build_absolute_uri(pad)
            it["voorgedraaid"] = True
    return items


@staff_member_required
@never_cache
def preview(request, pk):
    item = get_object_or_404(ContentItem, pk=pk)
    orientation = request.GET.get("orientation") or (
        item.orientation if item.orientation != "all" else "portrait"
    )
    return render(
        request,
        "signage/player.html",
        {
            "screen": None,
            "config": {
                "api": f"/api/voorbeeld/{item.pk}/?orientation={orientation}",
                "screen": {"name": "Voorbeeld", "key": "", "orientation": orientation, "rotation": 0, "reload_token": ""},
                "player_version": PLAYER_VERSION,
                "preview": True,
            },
        },
    )


VOORBEELDTEKST = {
    "wayfinding": ("Vandaag in de Pay zaal:", "Titel van de voorstelling", "Korte omschrijving",
                   "Ingang: F|Rijen: 1 t/m 10|Stoelen: 10 t/m 32"),
    "promotie": ("Binnenkort", "Titel van de voorstelling", "Do 12 maart · Grote zaal", ""),
    "mededeling": ("Let op", "De zaal gaat om 19.30 uur open", "Garderobe beneden bij ingang B", ""),
    "menukaart": ("Foyerbar", "Pauzedrankjes", "Bestel vooraf, dan staat het klaar",
                  "Koffie of thee: € 3,20|Wijn wit/rood/rosé: € 5,50|Biertje: € 4,20|Bitterballen (8): € 7,50"),
    "uitgang": ("Bedankt voor uw bezoek", "Uitgang", "Parkeergarage en tram", "Tram: 3 min lopen|Parkeergarage: niveau -1"),
}
TEKSTVELDEN = ("kicker", "heading", "subheading", "info_rows")


def _sjabloon_item(sj, request):
    """Een voorbeeld-inhoud voor een sjabloon. Met ?live=1 komen de (nog niet opgeslagen) waarden uit
    het formulier mee, zodat het voorbeeld in het beheer direct meeverandert."""
    from .models import MediaFile

    g = request.GET
    item = ContentItem(pk=0, title=sj.name or "Voorbeeld", kind=ContentItem.KIND_TEMPLATE, sjabloon=sj,
                       duration=3600, arrow="up", modified=timezone.now())
    if g.get("live") == "1":
        # Formulier van een sjabloon: opmaak en standaardteksten
        if g.get("layout") in dict(Sjabloon.LAYOUT_CHOICES):
            sj.layout = g["layout"]
        if g.get("color") in dict(Sjabloon.COLOR_CHOICES):
            sj.color = g["color"]
        if "logo" in g:
            sj.show_logo = g["logo"] == "1"
        if "bar" in g:
            sj.show_bar = g["bar"] == "1"
        target = item if g.get("inhoud") == "1" else sj
        for f in TEKSTVELDEN:
            if f in g:
                setattr(target, f, g[f][:500])
        if "arrow" in g:
            item.arrow = g["arrow"]
        if "|" in g.get("voorstelling", ""):
            from datetime import date

            day, event_id = g["voorstelling"].split("|", 1)
            try:
                item.yesplan_day, item.yesplan_event = date.fromisoformat(day), event_id
            except ValueError:
                pass
        if g.get("media", "").isdigit():
            media = MediaFile.objects.filter(pk=g["media"], kind="image").first()
            if g.get("inhoud") == "1":
                item.media = media
            else:
                sj.media = media
        elif "media" in g and g.get("inhoud") != "1":
            sj.media = None
    # Velden die nergens zijn ingevuld tonen voorbeeldtekst, zodat je ziet hoe het eruitziet.
    voorbeeld = dict(zip(TEKSTVELDEN, VOORBEELDTEKST.get(sj.layout, VOORBEELDTEKST["wayfinding"])))
    for f in TEKSTVELDEN:
        if item.yesplan_event:
            continue  # titel, zaal en tijden komen uit Yesplan
        if not getattr(item, f) and not getattr(sj, f):
            setattr(item, f, voorbeeld[f].replace("|", chr(10)))
    return serialize_item(item, request)


@staff_member_required
@never_cache
def sjabloon_preview(request, pk):
    """Voorbeeld van een sjabloon. pk 0 = nieuw sjabloon (nog niet opgeslagen)."""
    if pk:
        get_object_or_404(Sjabloon, pk=pk)
    params = request.GET.copy()
    orientation = params.get("orientation", "portrait")
    params["orientation"] = orientation
    return render(request, "signage/player.html", {"screen": None, "config": {
        "api": f"/api/sjabloon/{pk}/?{params.urlencode()}",
        "screen": {"name": "Voorbeeld", "key": "", "orientation": orientation, "rotation": 0, "reload_token": ""},
        "player_version": PLAYER_VERSION,
        "preview": True,
    }})


@staff_member_required
@never_cache
def api_sjabloon(request, pk):
    sj = get_object_or_404(Sjabloon, pk=pk) if pk else Sjabloon(name="Voorbeeld")
    orientation = request.GET.get("orientation", "portrait")
    return JsonResponse({
        "screen": {"name": "Voorbeeld", "key": "", "orientation": orientation, "rotation": 0, "reload_token": ""},
        "player_version": PLAYER_VERSION,
        "server_time": timezone.localtime().isoformat(),
        "items": [_sjabloon_item(sj, request)],
    })


@staff_member_required
@never_cache
def api_preview(request, pk):
    item = get_object_or_404(ContentItem, pk=pk)
    orientation = request.GET.get("orientation", "portrait")
    items = playlist_payload([item], request)
    # In het voorbeeld de planning negeren
    for data in items:
        data.update({"start": None, "end": None, "weekdays": "1234567", "time_from": None, "time_to": None})
    return JsonResponse(
        {
            "screen": {"name": "Voorbeeld", "key": "", "orientation": orientation, "rotation": 0, "reload_token": ""},
            "player_version": PLAYER_VERSION,
            "server_time": timezone.localtime().isoformat(),
            "items": items,
        }
    )


@staff_member_required
@never_cache
def slideshow_preview(request, pk):
    show = get_object_or_404(Slideshow, pk=pk)
    orientation = request.GET.get("orientation", "portrait")
    return render(
        request,
        "signage/player.html",
        {
            "screen": None,
            "config": {
                "api": f"/api/slideshow/{show.pk}/?orientation={orientation}",
                "screen": {"name": show.name, "key": "", "orientation": orientation, "rotation": 0, "reload_token": ""},
                "player_version": PLAYER_VERSION,
                "preview": True,
            },
        },
    )


@staff_member_required
@never_cache
def api_slideshow(request, pk):
    show = get_object_or_404(Slideshow, pk=pk)
    orientation = request.GET.get("orientation", "portrait")
    tijdelijk = ContentItem(pk=0, title=show.name, kind=ContentItem.KIND_SLIDESHOW, slideshow=show,
                            modified=show.modified)
    return JsonResponse(
        {
            "screen": {"name": show.name, "key": "", "orientation": orientation, "rotation": 0, "reload_token": ""},
            "player_version": PLAYER_VERSION,
            "server_time": timezone.localtime().isoformat(),
            "items": playlist_payload([tijdelijk], request),
        }
    )


@never_cache
def api_dayoverview(request):
    data = yesplan.day_overview()
    key = request.GET.get("scherm")
    if key:
        screen = Screen.objects.filter(key=key).select_related("group").first()
        data = yesplan.filter_for_screen(data, screen)
    data = {**data, "events": yesplan.sort_by_zaal(data.get("events", []))}
    return _cors(JsonResponse(data))


@staff_member_required
def yesplan_explore(request):
    error, data = "", None
    try:
        data = yesplan.explore()
    except yesplan.YesplanError as exc:
        error = str(exc)
    except Exception as exc:  # hulpscherm: liever een melding dan een foutpagina
        error = f"Onverwachte fout: {exc}"
    return render(
        request,
        "signage/yesplan_explore.html",
        {
            "error": error,
            "pretty": json.dumps(data, indent=2, ensure_ascii=False) if data else "",
            "count": len(data["events"]) if data else 0,
            "title": "Yesplan-velden zoeken",
        },
    )


def health(request):
    return HttpResponse("ok", content_type="text/plain")


def _tizen_page(request, screen):
    return request.build_absolute_uri(f"/{screen.key}/")


def _server_url(request):
    return request.build_absolute_uri("/").rstrip("/")


@never_cache
def tizen_config(request, key):
    """Beschrijving die de Samsung URL Launcher downloadt vóór het app-pakket (Tizen-app met lokale buffer)."""
    screen = get_object_or_404(Screen, key=key, is_active=True)
    wgt = tizenpkg.build_app_wgt(_server_url(request), screen.key)
    return HttpResponse(tizenpkg.sssp_config(len(wgt), tizenpkg.APP_VERSION), content_type="text/xml; charset=utf-8")


@never_cache
def tizen_wgt(request, key):
    """De Tizen-app met lokale buffer. Download hem ook zelf voor installeren via USB."""
    screen = get_object_or_404(Screen, key=key, is_active=True)
    wgt = tizenpkg.build_app_wgt(_server_url(request), screen.key)
    resp = HttpResponse(wgt, content_type="application/octet-stream")
    if request.GET.get("download"):
        resp["Content-Disposition"] = f'attachment; filename="{tizenpkg.WIDGET}.wgt"'
    return resp


@never_cache
def tizen_eenvoudig_config(request, key):
    """Oude, eenvoudige app: opent alleen de webpagina van de player (geen lokale buffer)."""
    screen = get_object_or_404(Screen, key=key, is_active=True)
    wgt = tizenpkg.build_wgt(_tizen_page(request, screen))
    return HttpResponse(tizenpkg.sssp_config(len(wgt)), content_type="text/xml; charset=utf-8")


@never_cache
def tizen_eenvoudig_wgt(request, key):
    screen = get_object_or_404(Screen, key=key, is_active=True)
    wgt = tizenpkg.build_wgt(_tizen_page(request, screen))
    return HttpResponse(wgt, content_type="application/octet-stream")


def _data_uri(rel, mime):
    return f"data:{mime};base64," + base64.b64encode((_HERE / "static/signage" / rel).read_bytes()).decode()


def _app_css():
    """player.css met de lettertypes erin, zodat de app ook zonder server in de huisstijl blijft."""
    css = (_HERE / "static/signage/player.css").read_text(encoding="utf-8")
    return re.sub(r'url\("(fonts/[^"]+\.woff2)"\)', lambda m: f'url("{_data_uri(m.group(1), "font/woff2")}")', css)


_APP_BUNDLE = {}


def _app_bundle():
    """De player-code voor de Tizen-app. Eén keer per player-versie opgebouwd."""
    if _APP_BUNDLE.get("version") != PLAYER_VERSION:
        js = "\n;\n".join(
            (_HERE / "static/signage" / f).read_text(encoding="utf-8") for f in ("player-buffer.js", "player.js")
        )
        _APP_BUNDLE.update({
            "version": PLAYER_VERSION,
            "css": _app_css(),
            "js": js,
            "logo": _data_uri("img/logo-wilminktheater.svg", "image/svg+xml"),
        })
    return _APP_BUNDLE


@never_cache
def api_app(request, key):
    """Alles wat de Tizen-app nodig heeft om de player te starten. De app bewaart dit, zodat hij
    na een herstart ook zonder server weer opstart."""
    screen = get_object_or_404(Screen, key=key)
    bundle = _app_bundle()
    return _cors(JsonResponse({
        "player_version": bundle["version"],
        "css": bundle["css"],
        "js": bundle["js"],
        "config": {
            "api": f"/api/player/{screen.key}/",
            "screen": _screen_payload(screen),
            "player_version": bundle["version"],
            "logo": bundle["logo"],
        },
    }))
