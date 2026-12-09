"""Koppeling met Yesplan voor het automatische dagoverzicht.

Haalt de events van vandaag op via de Yesplan REST API
(https://manual.yesplan.nl/nl/developers/rest-api/) en zet ze om naar een
eenvoudige lijst die de player toont. Gaat er iets mis, dan blijft de laatst
gelukte lijst staan, zodat het scherm nooit leeg wordt door een storing.
"""
import logging
from datetime import datetime, time, timedelta

import requests
from django.core.cache import cache
from django.utils import timezone

from .models import YesplanSettings, YesplanZaal

log = logging.getLogger(__name__)
CACHE_KEY = "yesplan-dagoverzicht"
TIMEOUT = 15


class YesplanError(Exception):
    pass


def _parse_dt(value):
    """Zet een Yesplan-tijd (ISO-tekst of 'HH:MM') om naar een lokale datetime of time."""
    if not value:
        return None
    if isinstance(value, (int, float)):
        return None
    text = str(value).strip()
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt)
        return timezone.localtime(dt)
    except ValueError:
        pass
    for fmt in ("%H:%M", "%H:%M:%S", "%H.%M"):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    return None


def _hhmm(value):
    parsed = _parse_dt(value)
    if isinstance(parsed, datetime):
        return parsed.strftime("%H:%M")
    if isinstance(parsed, time):
        return parsed.strftime("%H:%M")
    return str(value).strip() if value not in (None, "") else ""


def _iso(value, day=None):
    parsed = _parse_dt(value)
    if isinstance(parsed, time) and day:
        # Yesplan geeft soms alleen een tijd (bijv. '20:15'): koppelen aan de dag zelf.
        parsed = timezone.make_aware(datetime.combine(day, parsed))
    return parsed.isoformat() if isinstance(parsed, datetime) else None


def _status_name(event):
    status = event.get("status")
    if isinstance(status, dict):
        return (status.get("name") or "").lower()
    return str(status or "").lower()


def _get(url, params, api_key):
    params = dict(params or {})
    params["api_key"] = api_key
    try:
        resp = requests.get(url, params=params, timeout=TIMEOUT, headers={"Accept": "application/json"})
    except requests.RequestException as exc:
        raise YesplanError(f"Yesplan niet bereikbaar: {exc}") from exc
    if resp.status_code == 401:
        raise YesplanError("Yesplan weigert de API-sleutel (401).")
    if resp.status_code == 403:
        raise YesplanError("De API-sleutel heeft geen rechten op deze gegevens (403).")
    if resp.status_code >= 400:
        raise YesplanError(f"Yesplan gaf foutcode {resp.status_code}.")
    try:
        return resp.json()
    except ValueError as exc:
        raise YesplanError("Yesplan stuurde geen geldige JSON terug.") from exc


def fetch_raw_events(cfg, day):
    """Alle events op een dag, inclusief volgende pagina's."""
    base = cfg.base_url.rstrip("/")
    if base.endswith("/api"):
        base = base[:-4]
    url = f"{base}/api/events/date:{day.strftime('%d-%m-%Y')}"
    events, params, pages = [], {}, 0
    while url and pages < 20:
        data = _get(url, params, cfg.api_key)
        if isinstance(data, list):
            events.extend(data)
            break
        events.extend(data.get("data", []))
        url = (data.get("pagination") or {}).get("next")
        params, pages = {}, pages + 1
    return events


def fetch_customdata(cfg, event_id, keywords):
    if not keywords:
        return {}
    base = cfg.base_url.rstrip("/")
    if base.endswith("/api"):
        base = base[:-4]
    data = _get(
        f"{base}/api/event/{event_id}/customdata",
        {"keywords": ",".join(keywords), "valuesonly": ""},
        cfg.api_key,
    )
    items = data.get("items", {}) if isinstance(data, dict) else {}
    if isinstance(items, list):  # oudere variant zonder valuesonly
        return {i.get("keyword"): i.get("value") for i in items}
    return items


def fetch_schedule(cfg, event_id):
    data = _get(f"{_base(cfg)}/api/event/{event_id}/schedule", {}, cfg.api_key)
    return data.get("entries", []) if isinstance(data, dict) else []


def _blok_naam(description):
    naam = " ".join((description or "").split())
    for staart in ("(start)", "(stop)"):
        if naam.endswith(staart):
            naam = naam[: -len(staart)].strip()
    return naam.rstrip(" .")


def blocks_from_schedule(entries, day=None):
    """Tijdblokken uit het Yesplan-tijdschema van een event.

    Yesplan zet elk blok als twee regels: 'Opbouw (start)' en 'Opbouw (stop)'. Losse momenten
    (zoals 'Aankomst techniek') slaan we over. Een blok dat helemaal binnen een ander blok valt
    (zoals de pauze binnen de voorstelling) laten we ook weg, zodat bouw / voorstelling / breek
    overblijven.
    """
    open_ = {}
    blokken = []
    for entry in entries or []:
        desc = " ".join((entry.get("description") or "").split())
        tijd = entry.get("starttime")
        if not tijd:
            continue
        naam = _blok_naam(desc)
        if desc.endswith("(start)"):
            open_.setdefault(naam, []).append(tijd)
        elif desc.endswith("(stop)") and open_.get(naam):
            begin = open_[naam].pop(0)
            blokken.append({"name": naam, "start": _iso(begin, day), "end": _iso(tijd, day),
                            "start_text": _hhmm(begin), "end_text": _hhmm(tijd)})
    blokken = [b for b in blokken if b["start"] and b["end"]]
    blokken.sort(key=lambda b: (b["start"], b["end"]))
    return [
        b for b in blokken
        if not any(o is not b and o["start"] <= b["start"] and b["end"] <= o["end"]
                   and (o["start"], o["end"]) != (b["start"], b["end"]) for o in blokken)
    ]


VOORSTELLING = ("voorstelling", "concert", "uitvoering", "show")
ZAAL_OPEN = ("zaal open", "zaalopen", "deuren open", "deur open")


def times_from_schedule(entries, day=None):
    """Voorstelling, pauze en zaal open uit het Yesplan-tijdschema ('Voorstelling (start)', 'Pauze (stop)', ...)."""
    out = {}
    for entry in entries or []:
        desc = " ".join((entry.get("description") or "").split())
        tijd = entry.get("starttime")
        if not tijd:
            continue
        naam = _blok_naam(desc).lower()
        kant = "start" if desc.endswith("(start)") else "stop" if desc.endswith("(stop)") else ""
        if naam in VOORSTELLING and kant:
            key = "show_" + kant
            if kant == "start":
                out.setdefault(key, tijd)  # eerste start
            else:
                out[key] = tijd  # laatste stop
        elif naam.startswith("pauze") and kant:
            out.setdefault("pause_" + kant, tijd)
        elif any(w in naam for w in ZAAL_OPEN):
            out.setdefault("doors", tijd)
    return out


def _schedules(cfg, ids):
    """Tijdschema's van meerdere events tegelijk ophalen."""
    from concurrent.futures import ThreadPoolExecutor

    def een(event_id):
        try:
            return event_id, fetch_schedule(cfg, event_id)
        except YesplanError as exc:
            log.warning("Tijdschema voor %s mislukt: %s", event_id, exc)
            return event_id, []

    if not ids:
        return {}
    with ThreadPoolExecutor(max_workers=min(8, len(ids))) as pool:
        return dict(pool.map(een, ids))


def _base(cfg):
    base = cfg.base_url.rstrip("/")
    return base[:-4] if base.endswith("/api") else base


def sync_zalen(cfg=None):
    """Haalt alle locaties uit Yesplan op en zet ze in de lijst met zalen. Geeft (nieuw, totaal) terug."""
    cfg = cfg or YesplanSettings.load()
    if not (cfg.base_url and cfg.api_key):
        raise YesplanError("Vul eerst het Yesplan-adres en de API-sleutel in bij Yesplan-instellingen.")
    url, locations, pages = f"{_base(cfg)}/api/locations", [], 0
    while url and pages < 20:
        data = _get(url, {}, cfg.api_key)
        if isinstance(data, list):
            locations.extend(data)
            break
        locations.extend(data.get("data", []))
        url = (data.get("pagination") or {}).get("next")
        pages += 1
    new = 0
    for loc in locations:
        if loc.get("id"):
            new += _remember_zaal(loc.get("id"), loc.get("name") or "", loc.get("description") or "")
    return new, len(locations)


def _remember_zaal(yesplan_id, code, description=""):
    """Legt een zaal vast. Een zelf aangepaste schermnaam blijft staan. Geeft 1 terug als hij nieuw is."""
    zaal, created = YesplanZaal.objects.get_or_create(
        yesplan_id=str(yesplan_id),
        defaults={
            "code": code,
            "description": description,
            "display_name": YesplanZaal.default_display_name(code, description),
        },
    )
    if not created:
        changed = False
        if code and zaal.code != code:
            zaal.code, changed = code, True
        if description and zaal.description != description:
            zaal.description, changed = description, True
        if changed:
            zaal.save(update_fields=["code", "description"])
    return int(created)


def _location_names(event, names):
    out = []
    for loc in event.get("locations") or []:
        out.append(names.get(str(loc.get("id"))) or loc.get("name") or "")
    return ", ".join(n for n in out if n)


def _keep(cfg, event):
    name = (event.get("name") or "").lower()
    if any(word in name for word in cfg.exclude_word_list()):
        return False
    if _status_name(event) in cfg.exclude_status_list():
        return False
    includes = cfg.include_list()
    if includes:
        locs = [(l.get("name") or "").lower() for l in event.get("locations") or []]
        if not any(inc in loc for inc in includes for loc in locs):
            return False
    return True


def build_from_yesplan(cfg, day, with_blocks=False):
    keywords = [k for k in (cfg.doors_keyword, cfg.pause_end_keyword, cfg.extra_keyword) if k]
    raw = fetch_raw_events(cfg, day)
    # Onbekende zalen meteen vastleggen, zodat ze in de keuzelijsten staan.
    known = set(YesplanZaal.objects.values_list("yesplan_id", flat=True))
    for ev in raw:
        for loc in ev.get("locations") or []:
            if loc.get("id") and str(loc["id"]) not in known:
                _remember_zaal(loc["id"], loc.get("name") or "")
                known.add(str(loc["id"]))
    names = {z.yesplan_id: z.screen_name for z in YesplanZaal.objects.all()}
    kept = [ev for ev in raw if _keep(cfg, ev)]
    schemas = _schedules(cfg, [ev["id"] for ev in kept if ev.get("id")])
    result = []
    for ev in kept:
        custom = {}
        if keywords and ev.get("id"):
            try:
                custom = fetch_customdata(cfg, ev["id"], keywords)
            except YesplanError as exc:
                log.warning("Custom data voor %s mislukt: %s", ev.get("id"), exc)
        schema = schemas.get(ev.get("id"), [])
        blocks = blocks_from_schedule(schema, day) if with_blocks else []
        st = times_from_schedule(schema, day)
        # Voorkeur: de voorstellingstijden uit het tijdschema, anders de ingestelde velden.
        start = st.get("show_start") or ev.get(cfg.start_field) or ev.get("starttime")
        end = st.get("show_stop") or ev.get(cfg.end_field) or ev.get("endtime")
        doors = custom.get(cfg.doors_keyword) if cfg.doors_keyword else None
        pause_end = custom.get(cfg.pause_end_keyword) if cfg.pause_end_keyword else None
        start_iso, end_iso = _iso(start, day), _iso(end, day)
        if start_iso and end_iso and end_iso <= start_iso:
            # Alleen een tijd en eindigt na middernacht (bijv. 23:00 tot 00:00): einde is de volgende dag.
            end_iso = (datetime.fromisoformat(end_iso) + timedelta(days=1)).isoformat()
        result.append(
            {
                "id": str(ev.get("id") or ""),
                "name": ev.get("name") or "",
                "location": _location_names(ev, names),
                "location_ids": [str(l.get("id")) for l in ev.get("locations") or [] if l.get("id")],
                "start": start_iso,
                "start_text": _hhmm(start),
                "end": end_iso,
                "end_text": _hhmm(end),
                "doors_text": _hhmm(doors or st.get("doors")),
                "pause_start_text": _hhmm(st.get("pause_start")),
                "pause_end_text": _hhmm(pause_end or st.get("pause_stop")),
                "extra": str(custom.get(cfg.extra_keyword) or "") if cfg.extra_keyword else "",
                # Meer dan één blok (bv. opbouw / voorstelling / afbouw): de player toont het blok van dat moment.
                "blocks": blocks if len(blocks) > 1 else [],
            }
        )
    result.sort(key=lambda e: (e["start"] or "", e["location"]))
    return result


def day_overview(force=False):
    """Dagoverzicht van vandaag, met cache en terugval op de laatst gelukte data."""
    cfg = YesplanSettings.load()
    today = timezone.localdate()
    if not (cfg.base_url and cfg.api_key):
        return {
            "date": today.isoformat(),
            "title": cfg.title,
            "source": "niet ingesteld",
            "error": "Yesplan is nog niet ingesteld.",
            "events": [],
        }

    cache_key = f"{CACHE_KEY}-{today.isoformat()}"
    if not force:
        cached = cache.get(cache_key)
        if cached:
            return cached

    try:
        events = build_from_yesplan(cfg, today, with_blocks=True)
        data = {"date": today.isoformat(), "title": cfg.title, "source": "yesplan", "error": "", "events": events}
        cfg.last_success = timezone.now()
        cfg.last_error = ""
        cfg.last_data = data
        cfg.save(update_fields=["last_success", "last_error", "last_data"])
        cache.set(cache_key, data, timeout=max(60, cfg.cache_minutes * 60))
        return data
    except YesplanError as exc:
        log.error("Yesplan-dagoverzicht mislukt: %s", exc)
        cfg.last_error = f"{timezone.localtime():%d-%m-%Y %H:%M}: {exc}"
        cfg.save(update_fields=["last_error"])
        data = dict(cfg.last_data or {})
        if data.get("date") != today.isoformat():
            data = {"date": today.isoformat(), "title": cfg.title, "events": []}
        data["source"] = "laatst bekend"
        data["error"] = str(exc)
        # Kort cachen zodat Yesplan niet bestookt wordt tijdens een storing.
        cache.set(cache_key, data, timeout=60)
        return data


def events_for_range(first_day, last_day):
    """Voorstellingen per dag voor de agenda in het beheer. Geeft (events, fouten) terug.

    Elke dag wordt apart gecachet, zodat bladeren door weken Yesplan niet overbelast.
    """
    from datetime import timedelta

    cfg = YesplanSettings.load()
    if not (cfg.base_url and cfg.api_key):
        return [], ["Yesplan is nog niet ingesteld (adres en API-sleutel bij Yesplan-instellingen)."]
    events, errors, day = [], [], first_day
    while day <= last_day:
        key = f"yesplan-agenda-{day.isoformat()}"
        day_events = cache.get(key)
        if day_events is None:
            try:
                day_events = build_from_yesplan(cfg, day)
                cache.set(key, day_events, timeout=max(300, cfg.cache_minutes * 60))
            except YesplanError as exc:
                errors.append(f"{day:%d-%m}: {exc}")
                day_events = []
        for e in day_events:
            events.append({**e, "day": day.isoformat()})
        day += timedelta(days=1)
    return events, errors


def upcoming(days=14):
    """Voorstellingen van vandaag en de komende dagen, voor de keuzelijst bij Inhoud.
    Stopt bij de eerste fout, zodat een storing bij Yesplan het formulier niet traag maakt."""
    from datetime import timedelta

    cfg = YesplanSettings.load()
    if not (cfg.base_url and cfg.api_key):
        return []
    out, day = [], timezone.localdate()
    for _ in range(days):
        key = f"yesplan-agenda-{day.isoformat()}"
        day_events = cache.get(key)
        if day_events is None:
            try:
                day_events = build_from_yesplan(cfg, day)
                cache.set(key, day_events, timeout=max(300, cfg.cache_minutes * 60))
            except YesplanError as exc:
                log.warning("Yesplan-keuzelijst: %s", exc)
                break
        out += [{**e, "day": day.isoformat()} for e in day_events if e.get("id")]
        day += timedelta(days=1)
    return out


def find_event(day, event_id):
    """Eén voorstelling terugvinden (met de actuele tijden uit Yesplan)."""
    if not (day and event_id):
        return None
    events, _ = events_for_range(day, day)
    return next((e for e in events if e.get("id") == str(event_id)), None)


def in_zalen(events, zalen):
    """Alleen de voorstellingen in deze zalen. Geen zalen = alles."""
    if not zalen:
        return list(events)
    ids = {z.yesplan_id for z in zalen}
    names = {n.lower() for z in zalen for n in (z.display_name, z.code) if n}
    return [
        e
        for e in events
        if ids.intersection(e.get("location_ids") or [])
        or any(part.strip().lower() in names for part in (e.get("location") or "").split(","))
    ]


def sort_by_zaal(events, zalen=None):
    """Op de volgorde van de zalen (instelbaar bij Yesplan-zalen), daarbinnen op aanvangstijd."""
    from .models import YesplanZaal

    zalen = list(YesplanZaal.objects.all()) if zalen is None else zalen
    by_id = {z.yesplan_id: z.volgorde for z in zalen}
    by_name = {n.lower(): z.volgorde for z in zalen for n in (z.display_name, z.code) if n}

    def rank(e):
        ranks = [by_id[i] for i in (e.get("location_ids") or []) if i in by_id]
        ranks += [by_name[p.strip().lower()] for p in (e.get("location") or "").split(",") if p.strip().lower() in by_name]
        return min(ranks) if ranks else 10**6

    # sorted() is stabiel: bij gelijke zaalvolgorde blijft de bestaande volgorde (op tijd) staan
    return sorted(events, key=rank)


def filter_for_screen(data, screen):
    """Alleen de voorstellingen in de zalen die aan dit scherm (of zijn groep) gekoppeld zijn."""
    zalen = screen.agenda_zalen() if screen else []
    if not zalen:
        return data
    return {**data, "events": in_zalen(data.get("events", []), zalen)}


def explore(day=None):
    """Ruwe data voor de beheerpagina 'Yesplan-velden zoeken'."""
    cfg = YesplanSettings.load()
    if not (cfg.base_url and cfg.api_key):
        raise YesplanError("Vul eerst het Yesplan-adres en de API-sleutel in bij Yesplan-instellingen.")
    day = day or timezone.localdate()
    events = fetch_raw_events(cfg, day)
    sample_custom = None
    if events and events[0].get("id"):
        base = cfg.base_url.rstrip("/").removesuffix("/api")
        sample_custom = _get(f"{base}/api/event/{events[0]['id']}/customdata", {}, cfg.api_key)
    return {"events": events, "customdata_first_event": sample_custom}
