"""Bewegwijzering: per voorstelling uit Yesplan zet het systeem vanzelf bewegwijzering op de schermen
die daarvoor zijn ingesteld (Bewegwijzering: schermen en pijlen). Een mens kan elk voorstel afvinken
als gecontroleerd, overslaan, of aanpassen (dan wordt het een gewoon planning-item)."""
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import yesplan
from .models import ARROW_CHOICES, BewegwijzeringBesluit as Besluit, ContentItem, Screen, Sjabloon

# Tijden, ten opzichte van de voorstelling
ZAAL_VOOR_AANVANG = timedelta(hours=1)      # naar de zaal: vanaf 1 uur voor aanvang
ZAAL_NA_EINDE = timedelta(hours=1)          # ... tot 1 uur na het einde (als er geen uitgang is ingesteld)
UITGANG_VOOR_EINDE = timedelta(minutes=10)  # uitgang: vanaf 10 minuten voor het einde
UITGANG_NA_EINDE = timedelta(minutes=30)    # ... tot 30 minuten na het einde
ZONDER_EINDE = timedelta(hours=3)           # geen eindtijd in Yesplan: reken met 3 uur

PIJL_TEKST = dict(ARROW_CHOICES)
PIJL_TEKEN = {k: (v.split(" ")[0] if k else "") for k, v in ARROW_CHOICES}
STATUS_AUTOMATISCH = "automatisch"


class BewegwijzeringFout(Exception):
    pass


def _datum(day):
    return day if isinstance(day, date) else date.fromisoformat(str(day))


def schermen(screen_id=None):
    """Actieve schermen met de functie bewegwijzering (zelf of via hun schermgroep)."""
    qs = (
        Screen.objects.filter(is_active=True)
        .filter(Q(wegwijs_regels__isnull=False) | Q(group__wegwijs_regels__isnull=False))
        .distinct()
        .select_related("group")
        .prefetch_related("wegwijs_regels__zaal", "group__wegwijs_regels__zaal")
        .order_by("name")
    )
    return qs.filter(pk=screen_id) if screen_id else qs


def regel_voor(screen, show):
    """De regel van dit scherm (of anders van zijn schermgroep) voor de zaal van deze voorstelling, of None."""
    eigen = list(screen.wegwijs_regels.all())
    groep = list(screen.group.wegwijs_regels.all()) if screen.group_id else []
    for r in eigen + groep:
        if yesplan.in_zalen([show], [r.zaal]):
            return r
    return None


def tijden(show, soort, met_uitgang=False):
    begin = parse_datetime(show.get("start") or "")
    if not begin:
        return None, None
    einde = parse_datetime(show.get("end") or "") or begin + ZONDER_EINDE
    if soort == Besluit.SOORT_UITGANG:
        return einde - UITGANG_VOOR_EINDE, einde + UITGANG_NA_EINDE
    return begin - ZAAL_VOOR_AANVANG, (einde - UITGANG_VOOR_EINDE if met_uitgang else einde + ZAAL_NA_EINDE)


def _voor_show(show, screens):
    """[(soort, scherm, regel, begin, einde)] voor één voorstelling."""
    out = []
    if not (show.get("id") and show.get("start")):
        return out
    for screen in screens:
        r = regel_voor(screen, show)
        if r is None:
            continue
        soorten = [Besluit.SOORT_ZAAL] + ([Besluit.SOORT_UITGANG] if r.uitgang_pijl else [])
        for soort in soorten:
            begin, einde = tijden(show, soort, met_uitgang=bool(r.uitgang_pijl))
            if begin:
                out.append((soort, screen, r, begin, einde))
    return out


def _sjablonen():
    out = {}
    for soort, layout in ((Besluit.SOORT_ZAAL, "wayfinding"), (Besluit.SOORT_UITGANG, "uitgang")):
        qs = Sjabloon.objects.filter(is_active=True, layout=layout)
        out[soort] = qs.filter(name__icontains="voorstelling").first() or qs.first()
    return out


def maak_item(show, soort, screen, regel, begin, einde, sjabloon):
    """Het voorstel als (nog niet opgeslagen) planning-item."""
    uitgang = soort == Besluit.SOORT_UITGANG
    return ContentItem(
        title=f"{'Uitgang' if uitgang else 'Bewegwijzering'} {show.get('name') or ''} · {screen.name}"[:150],
        kind=ContentItem.KIND_TEMPLATE,
        sjabloon=sjabloon,
        arrow=regel.uitgang_pijl if uitgang else regel.pijl,
        info_rows="" if uitgang else regel.info_rows,
        yesplan_day=None if uitgang else _datum(show["day"]),
        yesplan_event="" if uitgang else str(show["id"]),
        start=begin,
        end=einde,
        duration=10,
    )


def _besluiten(first, last, screen_ids=None):
    qs = Besluit.objects.filter(day__range=(first, last)).select_related("item", "door")
    if screen_ids is not None:
        qs = qs.filter(screen_id__in=screen_ids)
    return {(b.day.isoformat(), b.event_id, b.screen_id, b.soort): b for b in qs}


def heeft_functie(screen):
    return screen.wegwijs_regels.exists() or bool(screen.group_id and screen.group.wegwijs_regels.exists())


def items_voor_scherm(screen, now=None):
    """Automatische bewegwijzering voor de player: voorstellen van gisteren t/m morgen die nog niet voorbij zijn,
    zonder de overgeslagen en aangepaste (een aangepaste staat als eigen planning-item al in de lijst)."""
    now = now or timezone.now()
    if not (screen.is_active and heeft_functie(screen)):
        return []
    vandaag = timezone.localdate(now)
    first, last = vandaag - timedelta(days=1), vandaag + timedelta(days=1)
    shows, _ = yesplan.events_for_range(first, last)
    besluiten = _besluiten(first, last, [screen.pk])
    sjablonen = _sjablonen()
    screen = schermen(screen.pk).first()
    out = []
    for show in shows:
        for soort, sc, r, begin, einde in _voor_show(show, [screen]):
            b = besluiten.get((show["day"], show["id"], sc.pk, soort))
            if b and b.status in (Besluit.OVERGESLAGEN, Besluit.AANGEPAST):
                continue
            if not sjablonen[soort] or einde < now or begin > now + timedelta(days=1):
                continue
            item = maak_item(show, soort, sc, r, begin, einde, sjablonen[soort])
            item.id = f"bw-{show['day']}-{show['id']}-{soort}"
            item.modified = begin  # vast, zodat de player niet bij elke ronde opnieuw begint
            out.append(item)
    return out


def voorstellen(first, last, screen_id=None):
    """Blokken voor de bewegwijzeringsagenda: één per voorstelling en soort (naar de zaal / naar de uitgang),
    met per scherm wat er staat. Geeft (blokken, fouten) terug."""
    shows, errors = yesplan.events_for_range(first, last)
    screens = list(schermen(screen_id))
    besluiten = _besluiten(first, last)
    sjablonen = _sjablonen()
    if screens and not sjablonen[Besluit.SOORT_ZAAL]:
        errors.append("Er is geen actief sjabloon met opmaak bewegwijzering, dus er komt nu niets op de schermen.")
    blokken = []
    for show in shows:
        per_soort = {}
        for soort, screen, r, begin, einde in _voor_show(show, screens):
            b = besluiten.get((show["day"], show["id"], screen.pk, soort))
            pijl = r.uitgang_pijl if soort == Besluit.SOORT_UITGANG else r.pijl
            per_soort.setdefault(soort, []).append({
                "id": screen.pk,
                "naam": screen.name,
                "via": "" if r.screen_id else (screen.group.name if screen.group_id else ""),
                "pijl": PIJL_TEKEN.get(pijl, ""),
                "pijl_tekst": PIJL_TEKST.get(pijl, "") if pijl else "geen pijl",
                "info": r.info_rows.replace("\r", "").replace("\n", " · ") if soort == Besluit.SOORT_ZAAL else "",
                "status": b.status if b else STATUS_AUTOMATISCH,
                "door": (b.door.get_full_name() or b.door.get_username()) if b and b.door_id else "",
                "moment": timezone.localtime(b.moment).strftime("%d-%m %H:%M") if b else "",
                "van": begin.isoformat(), "tot": einde.isoformat(),
                "van_tekst": timezone.localtime(begin).strftime("%H:%M"),
                "tot_tekst": timezone.localtime(einde).strftime("%H:%M"),
                "item_url": reverse("admin:signage_contentitem_change", args=[b.item_id]) if b and b.item_id else "",
            })
        for soort, rijen in per_soort.items():
            open_ = sum(r["status"] == STATUS_AUTOMATISCH for r in rijen)
            alles_weg = all(r["status"] == Besluit.OVERGESLAGEN for r in rijen)
            blokken.append({
                "day": show["day"], "event_id": show["id"], "soort": soort,
                "naam": show.get("name") or "(zonder naam)", "zaal": show.get("location", ""),
                "aanvang": show.get("start_text", ""), "einde": show.get("end_text", ""),
                "zaal_open": show.get("doors_text", ""),
                "start": min(r["van"] for r in rijen), "end": max(r["tot"] for r in rijen),
                "status": "open" if open_ else ("overgeslagen" if alles_weg else "gecontroleerd"),
                "open": open_,
                "schermen": rijen,
            })
    return blokken, errors


def _show(day, event_id):
    show = yesplan.find_event(day, event_id)
    if not show:
        raise BewegwijzeringFout("Deze voorstelling is niet (meer) gevonden in Yesplan.")
    return {**show, "day": day.isoformat()}


def _zet(day, event_id, soort, screen, status, user, item=None):
    oud = Besluit.objects.filter(day=day, event_id=event_id, screen=screen, soort=soort).select_related("item").first()
    if oud and oud.item_id and oud.item_id != getattr(item, "pk", None):
        oud.item.delete()  # neemt het oude besluit mee
    Besluit.objects.update_or_create(
        day=day, event_id=event_id, screen=screen, soort=soort,
        defaults={"status": status, "item": item, "door": user},
    )


@transaction.atomic
def actie(naam, day, event_id, soort, screen_ids, user):
    """controleer / overslaan / automatisch (terug naar het voorstel). Geeft het aantal schermen terug."""
    day = _datum(day)
    if soort not in (Besluit.SOORT_ZAAL, Besluit.SOORT_UITGANG):
        raise BewegwijzeringFout("Onbekende soort.")
    if naam not in ("controleer", "overslaan", "automatisch"):
        raise BewegwijzeringFout("Onbekende actie.")
    screens = list(Screen.objects.filter(pk__in=screen_ids))
    for screen in screens:
        if naam == "controleer":
            _zet(day, event_id, soort, screen, Besluit.GECONTROLEERD, user)
        elif naam == "overslaan":
            _zet(day, event_id, soort, screen, Besluit.OVERGESLAGEN, user)
        else:
            for b in Besluit.objects.filter(day=day, event_id=event_id, screen=screen, soort=soort):
                (b.item if b.item_id else b).delete()
    return len(screens)


@transaction.atomic
def aanpassen(day, event_id, soort, screen_id, user):
    """Het voorstel voor één scherm omzetten in een eigen planning-item dat je vrij kunt wijzigen.
    Geeft het item terug (bestaat het al, dan dat)."""
    day = _datum(day)
    screen = schermen(screen_id).first()
    if not screen:
        raise BewegwijzeringFout("Dit scherm heeft geen bewegwijzering (meer).")
    b = Besluit.objects.filter(day=day, event_id=event_id, screen=screen, soort=soort).select_related("item").first()
    if b and b.item_id:
        return b.item
    show = _show(day, event_id)
    gevonden = [x for x in _voor_show(show, [screen]) if x[0] == soort]
    sj = _sjablonen()[soort]
    if not gevonden or not sj:
        raise BewegwijzeringFout("Voor deze voorstelling is er geen voorstel op dit scherm.")
    _, _, r, begin, einde = gevonden[0]
    item = maak_item(show, soort, screen, r, begin, einde, sj)
    item.created_by = user
    item.save()
    item.screens.set([screen])
    _zet(day, event_id, soort, screen, Besluit.AANGEPAST, user, item=item)
    return item


@transaction.atomic
def controleer_alles(first, last, user, screen_id=None):
    """Alle nog niet gecontroleerde voorstellen in deze periode afvinken."""
    blokken, errors = voorstellen(first, last, screen_id)
    n = 0
    for blok in blokken:
        ids = [s["id"] for s in blok["schermen"] if s["status"] == STATUS_AUTOMATISCH]
        if ids:
            n += actie("controleer", blok["day"], blok["event_id"], blok["soort"], ids, user)
    return n, errors
