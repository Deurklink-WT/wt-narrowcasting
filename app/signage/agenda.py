"""Agenda in het beheer: een weekoverzicht (zoals de Agenda-app van de Mac) met
de voorstellingen uit Yesplan en de geplande inhoud per scherm of schermgroep."""
from datetime import datetime, time, timedelta

from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
import json

from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import yesplan
from .admin import allowed_groups, can_manage_all
from .models import ContentItem, Screen, YesplanZaal

MAX_DAYS = 45


KIND_COLORS = {
    ContentItem.KIND_IMAGE: "#e32219",
    ContentItem.KIND_VIDEO: "#be1c15",
    ContentItem.KIND_WEBPAGE: "#e8590c",
    ContentItem.KIND_TEMPLATE: "#f08a24",
    ContentItem.KIND_DAYOVERVIEW: "#8a8a8a",
    ContentItem.KIND_RSS: "#6d6d6d",
    ContentItem.KIND_OV: "#6d6d6d",
    ContentItem.KIND_SLIDESHOW: "#7b2d8e",
}


def _to_date(value):
    """FullCalendar stuurt '2026-12-07T00:00:00+01:00' of '2026-12-07'."""
    if not value:
        return None
    dt = parse_datetime(value)
    if dt:
        return timezone.localtime(dt).date() if timezone.is_aware(dt) else dt.date()
    return parse_date(value[:10])


def _parse_filter(value, user):
    """'groep:3', 'scherm:2' of 'zaal:5' omzetten naar (soort, object)."""
    kind, _, pk = (value or "").partition(":")
    if not pk.isdigit():
        return "", None
    if kind == "groep":
        obj = allowed_groups(user).filter(pk=pk).first()
    elif kind == "scherm":
        obj = Screen.objects.select_related("group").filter(pk=pk).first()
    elif kind == "zaal":
        obj = YesplanZaal.objects.filter(pk=pk).first()
    else:
        obj = None
    return (kind, obj) if obj else ("", None)


def _items_and_zalen(kind, obj, user):
    items = ContentItem.objects.filter(is_active=True).prefetch_related("groups", "screens")
    if not can_manage_all(user):
        items = items.filter(groups__in=allowed_groups(user))
    zalen = []
    if kind == "groep":
        items = items.filter(Q(groups=obj) | Q(screens__group=obj))
        zalen = list(obj.zalen.all())
    elif kind == "scherm":
        items = items.filter(Q(screens=obj) | Q(groups__screens=obj))
        zalen = obj.agenda_zalen()
    elif kind == "zaal":
        items = items.filter(Q(groups__zalen=obj) | Q(screens__zalen=obj) | Q(screens__group__zalen=obj))
        zalen = [obj]
    return items.distinct(), zalen


def _wayfinding_id():
    from .models import Sjabloon

    qs = Sjabloon.objects.filter(is_active=True, layout="wayfinding")
    sj = qs.filter(name__icontains="voorstelling").first() or qs.first()
    return sj.pk if sj else None


def _occurrences(item, first, last):
    """Het item als blokken per dag, volgens vanaf/tot, dagen en tijdvak."""
    tz = timezone.get_current_timezone()
    start = timezone.localtime(item.start) if item.start else None
    end = timezone.localtime(item.end) if item.end else None
    day = first
    while day <= last:
        this = day
        day += timedelta(days=1)
        if start and start.date() > this or end and end.date() < this:
            continue
        if str(this.isoweekday()) not in (item.weekdays or "1234567"):
            continue
        if item.time_from or item.time_to:
            s = datetime.combine(this, item.time_from or time(0, 0), tzinfo=tz)
            e = datetime.combine(this, item.time_to or time(23, 59), tzinfo=tz)
            if e <= s:
                e = datetime.combine(this, time(23, 59), tzinfo=tz)
        elif start and start.date() == this and start.time() != time(0, 0):
            s, e = start, datetime.combine(this, time(23, 59), tzinfo=tz)
        elif end and end.date() == this and end.time() != time(23, 59):
            s, e = datetime.combine(this, time(0, 0), tzinfo=tz), end
        else:
            # Hele dag actief: gewoon als blok in de tijdlijn (er is geen 'hele dag'-balk).
            s = datetime.combine(this, time(0, 0), tzinfo=tz)
            e = datetime.combine(this, time(23, 59), tzinfo=tz)
        if start:
            s = max(s, start)
        if end:
            e = min(e, end)
        if e > s:
            yield {"start": s.isoformat(), "end": e.isoformat(), "allDay": False}


def _target_text(item):
    names = [g.name for g in item.groups.all()] + [s.name for s in item.screens.all()]
    return ", ".join(names) or "nergens"


@staff_member_required
@never_cache
def agenda(request):
    if not request.user.has_perm("signage.view_contentitem"):
        raise PermissionDenied
    groups = allowed_groups(request.user).order_by("name").prefetch_related("zalen")
    screens = (
        Screen.objects.filter(is_active=True).order_by("name").select_related("group").prefetch_related("zalen", "group__zalen")
        if can_manage_all(request.user) else []
    )
    agenda_zalen = {f"groep:{g.pk}": [z.pk for z in g.zalen.all()] for g in groups}
    eigen = {}
    for sc in screens:
        own = [z.pk for z in sc.zalen.all()]
        eigen[f"scherm:{sc.pk}"] = bool(own)
        agenda_zalen[f"scherm:{sc.pk}"] = own or ([z.pk for z in sc.group.zalen.all()] if sc.group_id else [])
    context = {
        **admin.site.each_context(request),
        "agenda_zalen": {"zalen": agenda_zalen, "eigen": eigen,
                         "mag_opslaan": request.user.has_perm("signage.change_screen")
                         and request.user.has_perm("signage.change_screengroup")},
        "title": "Agenda",
        "groups": groups,
        "screens": screens,
        "zalen": sorted(YesplanZaal.objects.filter(is_active=True), key=lambda z: z.sort_key()),
        "add_url": reverse("admin:signage_contentitem_add"),
        "can_add": request.user.has_perm("signage.add_contentitem"),
        "can_delete": request.user.has_perm("signage.delete_contentitem"),
        "wayfinding_id": _wayfinding_id(),
    }
    return render(request, "signage/agenda.html", context)


@staff_member_required
@never_cache
def agenda_data(request):
    if not request.user.has_perm("signage.view_contentitem"):
        raise PermissionDenied
    first = _to_date(request.GET.get("start")) or timezone.localdate()
    last = (_to_date(request.GET.get("end")) or first + timedelta(days=7)) - timedelta(days=1)
    last = min(max(last, first), first + timedelta(days=MAX_DAYS))
    kind, obj = _parse_filter(request.GET.get("f"), request.user)
    items, zalen = _items_and_zalen(kind, obj, request.user)
    keuze = request.GET.get("zalen")
    if keuze is not None and kind != "zaal":
        # Zalen die in de agenda zelf zijn aangevinkt gaan voor; 'alle' = geen beperking.
        ids = [i for i in keuze.split(",") if i.isdigit()]
        zalen = [] if keuze == "alle" else list(YesplanZaal.objects.filter(pk__in=ids)) or [YesplanZaal(yesplan_id="-")]

    events = []
    if request.GET.get("yesplan", "1") == "1":
        shows, errors = yesplan.events_for_range(first, last)
        for i, e in enumerate(yesplan.in_zalen(shows, zalen)):
            start = e.get("start") or f"{e['day']}T00:00:00"
            end = e.get("end")
            if end and end <= start:
                end = None
            title = e.get("name") or "(zonder naam)"
            events.append(
                {
                    "id": f"y{i}",
                    "title": title,
                    "start": start,
                    "end": end,
                    "allDay": False,
                    "classNames": ["ev-yesplan"],
                    "extendedProps": {
                        "bron": "yesplan",
                        "yid": f"{e['day']}|{e['id']}" if e.get("id") else "",
                        "zaal": e.get("location", ""),
                        "aanvang": e.get("start_text", ""),
                        "einde": e.get("end_text", ""),
                        "zaal_open": e.get("doors_text", ""),
                        "pauze": " – ".join(t for t in (e.get("pause_start_text"), e.get("pause_end_text")) if t),
                        "extra": e.get("extra", ""),
                    },
                }
            )
    else:
        errors = []

    if request.GET.get("inhoud", "1") == "1":
        change = "admin:signage_contentitem_change"
        can_edit = request.user.has_perm("signage.change_contentitem")
        for item in items:
            for occ in _occurrences(item, first, last):
                events.append(
                    {
                        **occ,
                        "id": f"i{item.pk}-{occ['start']}",
                        "title": item.title,
                        "url": reverse(change, args=[item.pk]),
                        "borderColor": KIND_COLORS.get(item.kind, "#e32219"),
                        "classNames": ["ev-inhoud"],
                        "editable": can_edit and not occ["allDay"],
                        "extendedProps": {
                            "bron": "inhoud",
                            "soort": item.get_kind_display(),
                            "op": _target_text(item),
                        },
                    }
                )
    return JsonResponse({"events": events, "errors": errors})


def _shift_weekdays(weekdays, days):
    """Dagenpatroon meeschuiven als een blok naar een andere dag wordt gesleept."""
    if not weekdays or len(weekdays) == 7 or days % 7 == 0:
        return weekdays
    return "".join(sorted(str((int(d) - 1 + days) % 7 + 1) for d in weekdays))


@staff_member_required
@require_POST
def agenda_move(request):
    """Een blok is in de agenda versleept of opgerekt: de planning van het item aanpassen."""
    if not request.user.has_perm("signage.change_contentitem"):
        return JsonResponse({"ok": False, "error": "Je mag geen inhoud wijzigen."}, status=403)
    try:
        data = json.loads(request.body)
        pk = int(data["id"])
        old_start, new_start = parse_datetime(data["oldStart"]), parse_datetime(data["newStart"])
        old_end, new_end = parse_datetime(data["oldEnd"]), parse_datetime(data["newEnd"])
        if None in (old_start, new_start, old_end, new_end):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Onbegrijpelijke wijziging."}, status=400)

    items = ContentItem.objects.all()
    if not can_manage_all(request.user):
        items = items.filter(groups__in=allowed_groups(request.user))
    item = items.filter(pk=pk).distinct().first()
    if not item:
        return JsonResponse({"ok": False, "error": "Dit item bestaat niet (meer) of is niet van jou."}, status=404)

    old_start, new_start = timezone.localtime(old_start), timezone.localtime(new_start)
    old_end, new_end = timezone.localtime(old_end), timezone.localtime(new_end)
    if new_end <= new_start:
        return JsonResponse({"ok": False, "error": "Het einde moet na het begin liggen."}, status=400)

    if item.time_from or item.time_to:
        # Dagelijks tijdvak: de nieuwe tijden gelden voor alle dagen.
        if new_end.date() != new_start.date():
            return JsonResponse({"ok": False, "error": "Een dagelijks tijdvak moet op één dag blijven."}, status=400)
        item.time_from = new_start.time().replace(second=0, microsecond=0)
        item.time_to = new_end.time().replace(second=0, microsecond=0)
        days = (new_start.date() - old_start.date()).days
        if days:
            shift = timedelta(days=days)
            item.start = item.start + shift if item.start else None
            item.end = item.end + shift if item.end else None
            item.weekdays = _shift_weekdays(item.weekdays, days)
    else:
        d_start, d_end = new_start - old_start, new_end - old_end
        if d_start:
            item.start = item.start + d_start if item.start else new_start
        if d_end:
            item.end = item.end + d_end if item.end else new_end
    if item.start and item.end and item.end <= item.start:
        return JsonResponse({"ok": False, "error": "Het einde moet na het begin liggen."}, status=400)
    item.save()
    return JsonResponse({"ok": True})


@staff_member_required
@require_POST
def agenda_zalen_opslaan(request):
    """De aangevinkte zalen vastleggen als agenda van een scherm of schermgroep."""
    if not (request.user.has_perm("signage.change_screen") and request.user.has_perm("signage.change_screengroup")):
        return JsonResponse({"ok": False, "error": "Je mag schermen niet wijzigen."}, status=403)
    try:
        data = json.loads(request.body)
        ids = [int(i) for i in data.get("zalen", [])]
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "error": "Onbegrijpelijke keuze."}, status=400)
    kind, obj = _parse_filter(data.get("f"), request.user)
    if kind not in ("groep", "scherm"):
        return JsonResponse({"ok": False, "error": "Kies eerst een scherm of schermgroep."}, status=400)
    obj.zalen.set(YesplanZaal.objects.filter(pk__in=ids))
    return JsonResponse({"ok": True})


# ---------------------------------------------------------------------------
# Bewegwijzering: aparte agenda met de automatische voorstellen per voorstelling

def _mag_bewegwijzering(user, actie="view"):
    return user.has_perm(f"signage.{actie}_bewegwijzeringbesluit")


@staff_member_required
@never_cache
def bewegwijzering(request):
    from . import bewegwijzering as bw

    if not _mag_bewegwijzering(request.user):
        raise PermissionDenied
    context = {
        **admin.site.each_context(request),
        "title": "Bewegwijzering",
        "screens": list(bw.schermen()),
        "mag_wijzigen": _mag_bewegwijzering(request.user, "change"),
        "mag_aanpassen": _mag_bewegwijzering(request.user, "change") and request.user.has_perm("signage.add_contentitem"),
        "regels_url": reverse("admin:signage_wegwijsregel_changelist"),
        "mag_regels": request.user.has_perm("signage.view_wegwijsregel"),
    }
    return render(request, "signage/bewegwijzering.html", context)


@staff_member_required
@never_cache
def bewegwijzering_data(request):
    from . import bewegwijzering as bw

    if not _mag_bewegwijzering(request.user):
        raise PermissionDenied
    first = _to_date(request.GET.get("start")) or timezone.localdate()
    last = (_to_date(request.GET.get("end")) or first + timedelta(days=7)) - timedelta(days=1)
    last = min(max(last, first), first + timedelta(days=MAX_DAYS))
    scherm = request.GET.get("scherm", "")
    blokken, errors = bw.voorstellen(first, last, int(scherm) if scherm.isdigit() else None)
    events = []
    for b in blokken:
        uitgang = b["soort"] == "uitgang"
        events.append({
            "id": f"{b['day']}|{b['event_id']}|{b['soort']}",
            "title": ("Uitgang · " if uitgang else "") + b["naam"],
            "start": b["start"],
            "end": b["end"],
            "allDay": False,
            "classNames": ["bw-" + b["status"], "bw-uitgang" if uitgang else "bw-zaal"],
            "extendedProps": b,
        })
    return JsonResponse({"events": events, "errors": errors})


@staff_member_required
@require_POST
def bewegwijzering_actie(request):
    from . import bewegwijzering as bw

    if not _mag_bewegwijzering(request.user, "change"):
        return JsonResponse({"ok": False, "error": "Je mag de bewegwijzering niet wijzigen."}, status=403)
    try:
        data = json.loads(request.body)
        naam = data["actie"]
        if naam == "controleer_alles":
            first = _to_date(data.get("start"))
            last = _to_date(data.get("end")) - timedelta(days=1)
            if not first or last < first or (last - first).days > MAX_DAYS:
                raise ValueError
            scherm = str(data.get("scherm") or "")
            n, _ = bw.controleer_alles(first, last, request.user, int(scherm) if scherm.isdigit() else None)
            return JsonResponse({"ok": True, "aantal": n})
        day, event_id, soort = data["day"], str(data["event_id"]), data["soort"]
        ids = [int(i) for i in data.get("schermen", [])]
        if naam == "aanpassen":
            if not request.user.has_perm("signage.add_contentitem") or len(ids) != 1:
                return JsonResponse({"ok": False, "error": "Je mag geen planning maken."}, status=403)
            item = bw.aanpassen(day, event_id, soort, ids[0], request.user)
            return JsonResponse({"ok": True, "url": reverse("admin:signage_contentitem_change", args=[item.pk])})
        n = bw.actie(naam, day, event_id, soort, ids, request.user)
    except bw.BewegwijzeringFout as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except (ValueError, KeyError, TypeError, AttributeError):
        return JsonResponse({"ok": False, "error": "Onbegrijpelijke opdracht."}, status=400)
    return JsonResponse({"ok": True, "aantal": n})
