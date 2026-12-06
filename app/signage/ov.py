"""Vertrektijden van treinen via de NS Reisinformatie-API (gratis sleutel via apiportal.ns.nl).

Wordt eens per minuut opgehaald en bewaard; bij een storing blijft de laatst
gelukte lijst staan (vertrekken die al voorbij zijn vallen er vanzelf af).
"""
import logging
from datetime import datetime, timedelta

import requests
from django.core.cache import cache
from django.utils import timezone

from .models import OVSettings

log = logging.getLogger(__name__)
URL = "https://gateway.apiportal.ns.nl/reisinformatie-api/api/v2/departures"
TIMEOUT = 8
CACHE_SECONDS = 60


class OVError(Exception):
    pass


def _dt(value):
    if not value:
        return None
    try:
        return timezone.localtime(datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z"))
    except ValueError:
        try:
            return timezone.localtime(datetime.fromisoformat(value))
        except ValueError:
            return None


def parse(payload):
    out = []
    for d in (payload.get("payload") or {}).get("departures", []):
        planned, actual = _dt(d.get("plannedDateTime")), _dt(d.get("actualDateTime"))
        delay = int(round((actual - planned).total_seconds() / 60)) if planned and actual else 0
        product = d.get("product") or {}
        via = [s.get("mediumName") for s in d.get("routeStations") or [] if s.get("mediumName")]
        messages = [m.get("message") for m in d.get("messages") or [] if m.get("message")]
        out.append(
            {
                "time": planned.strftime("%H:%M") if planned else "",
                "planned": planned.isoformat() if planned else None,
                "delay": max(delay, 0),
                "direction": d.get("direction") or "",
                "via": ", ".join(via[:3]),
                "track": d.get("actualTrack") or d.get("plannedTrack") or "",
                "track_changed": bool(d.get("actualTrack") and d.get("actualTrack") != d.get("plannedTrack")),
                "type": product.get("longCategoryName") or product.get("shortCategoryName") or d.get("trainCategory") or "",
                "operator": product.get("operatorName") or "",
                "cancelled": bool(d.get("cancelled")),
                "message": messages[0] if messages else "",
            }
        )
    return out


def fetch(cfg):
    if not cfg.ns_api_key:
        raise OVError("Vul eerst de NS-API-sleutel in bij OV-instellingen.")
    try:
        resp = requests.get(
            URL,
            params={"station": cfg.station_code, "maxJourneys": 25},
            headers={"Ocp-Apim-Subscription-Key": cfg.ns_api_key, "Accept": "application/json"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise OVError(f"NS niet bereikbaar: {exc}") from exc
    if resp.status_code in (401, 403):
        raise OVError("NS weigert de API-sleutel.")
    if resp.status_code >= 400:
        raise OVError(f"NS gaf foutcode {resp.status_code}.")
    try:
        return parse(resp.json())
    except ValueError as exc:
        raise OVError("NS stuurde geen geldige gegevens.") from exc


def departures(count=8):
    """Komende vertrekken voor het scherm."""
    cfg = OVSettings.load()
    key = f"ov-{cfg.station_code}"
    data = cache.get(key)
    if data is None:
        try:
            data = {"items": fetch(cfg), "error": ""}
            cache.set(key, data, timeout=CACHE_SECONDS)
            cache.set(key + "-laatst", data, timeout=6 * 3600)
        except OVError as exc:
            log.warning("OV-info mislukt: %s", exc)
            data = dict(cache.get(key + "-laatst") or {"items": []})
            data["error"] = str(exc)
            cache.set(key, data, timeout=CACHE_SECONDS)
    now = timezone.now()
    items = [
        i for i in data.get("items", [])
        if not i["planned"] or datetime.fromisoformat(i["planned"]) + timedelta(minutes=i["delay"]) >= now
    ]
    return {"station": cfg.station_name, "items": items[: max(1, count)], "error": data.get("error", "")}
