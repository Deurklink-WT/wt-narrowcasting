import hashlib
import json
from datetime import timedelta
from pathlib import Path

from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from . import ov, rss, yesplan
from .models import ContentItem, Screen

_HERE = Path(__file__).resolve().parent


def _player_version():
    h = hashlib.sha1()
    for rel in ("static/signage/player.js", "static/signage/player.css", "templates/signage/player.html"):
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
        "src": request.build_absolute_uri(item.file.url) if item.file else "",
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
        data["template"] = {
            "kicker": item.kicker,
            "heading": item.heading,
            "subheading": item.subheading,
            "rows": item.info_rows_list(),
        }
    return data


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


@never_cache
def api_playlist(request, key):
    screen = Screen.objects.filter(key=key).first()
    if not screen:
        raise Http404("Onbekend scherm")
    Screen.objects.filter(pk=screen.pk).update(
        last_seen=timezone.now(),
        last_ip=_client_ip(request),
        last_user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
    )
    items = items_for_screen(screen) if screen.is_active else []
    return JsonResponse(
        {
            "screen": _screen_payload(screen),
            "player_version": PLAYER_VERSION,
            "server_time": timezone.localtime().isoformat(),
            "items": [serialize_item(i, request) for i in items],
        }
    )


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


@staff_member_required
@never_cache
def api_preview(request, pk):
    item = get_object_or_404(ContentItem, pk=pk)
    orientation = request.GET.get("orientation", "portrait")
    data = serialize_item(item, request)
    # In het voorbeeld de planning negeren
    data.update({"start": None, "end": None, "weekdays": "1234567", "time_from": None, "time_to": None})
    return JsonResponse(
        {
            "screen": {"name": "Voorbeeld", "key": "", "orientation": orientation, "rotation": 0, "reload_token": ""},
            "player_version": PLAYER_VERSION,
            "server_time": timezone.localtime().isoformat(),
            "items": [data],
        }
    )


@never_cache
def api_dayoverview(request):
    data = yesplan.day_overview()
    key = request.GET.get("scherm")
    if key:
        screen = Screen.objects.filter(key=key).select_related("group").first()
        data = yesplan.filter_for_screen(data, screen)
    return JsonResponse(data)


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
