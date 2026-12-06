"""RSS- en Atom-feeds ophalen voor de schermen.

De server haalt een feed hooguit eens per CACHE_MINUTES op en bewaart de laatst
gelukte versie, zodat een storing bij de nieuwsbron het scherm niet leeg maakt.
"""
import html
import logging
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import requests
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

log = logging.getLogger(__name__)
CACHE_MINUTES = 10
TIMEOUT = 8
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "media": "http://search.yahoo.com/mrss/",
    "content": "http://purl.org/rss/1.0/modules/content/",
}


class RSSError(Exception):
    pass


def _text(node):
    return (node.text or "").strip() if node is not None else ""


def _clean(text, limit=None):
    """HTML weghalen en witruimte opruimen."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    if limit and len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"
    return text


def _date(value):
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        dt = parse_datetime(value)
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return timezone.localtime(dt).isoformat()


def _image(item):
    for tag in ("media:content", "media:thumbnail"):
        for node in item.findall(tag, NS):
            url = node.get("url")
            if url and (node.get("medium") in (None, "image") or tag == "media:thumbnail"):
                return url
    enc = item.find("enclosure")
    if enc is not None and (enc.get("type") or "").startswith("image/"):
        return enc.get("url")
    return ""


def parse(content):
    """Geeft (feedtitel, [berichten]) terug voor RSS 2.0 en Atom."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise RSSError("Dit is geen geldige RSS-feed.") from exc
    items = []
    channel = root.find("channel")
    if channel is not None:  # RSS 2.0
        title = _text(channel.find("title"))
        for it in channel.findall("item"):
            items.append(
                {
                    "title": _clean(_text(it.find("title")), 160),
                    "summary": _clean(_text(it.find("description")), 260),
                    "date": _date(_text(it.find("pubDate"))),
                    "image": _image(it),
                }
            )
    elif root.tag == "{%s}feed" % NS["atom"]:  # Atom
        title = _text(root.find("atom:title", NS))
        for it in root.findall("atom:entry", NS):
            summary = it.find("atom:summary", NS)
            if summary is None:
                summary = it.find("atom:content", NS)
            items.append(
                {
                    "title": _clean(_text(it.find("atom:title", NS)), 160),
                    "summary": _clean(_text(summary), 260),
                    "date": _date(_text(it.find("atom:updated", NS)) or _text(it.find("atom:published", NS))),
                    "image": _image(it),
                }
            )
    else:
        raise RSSError("Onbekend feed-formaat (geen RSS of Atom).")
    return _clean(title, 80), [i for i in items if i["title"]]


def fetch(url):
    try:
        resp = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": "Narrowcasting-WT/1.0"})
    except requests.RequestException as exc:
        raise RSSError(f"Feed niet bereikbaar: {exc}") from exc
    if resp.status_code >= 400:
        raise RSSError(f"Feed gaf foutcode {resp.status_code}.")
    return parse(resp.content)


def feed(url, count=5):
    """De feed voor het scherm, met cache en terugval op de laatst gelukte versie."""
    key = "rss-" + url
    data = cache.get(key)
    if data is None:
        try:
            title, items = fetch(url)
            data = {"feed_title": title, "items": items, "error": ""}
            cache.set(key, data, timeout=CACHE_MINUTES * 60)
            cache.set(key + "-laatst", data, timeout=7 * 24 * 3600)
        except RSSError as exc:
            log.warning("RSS %s mislukt: %s", url, exc)
            data = dict(cache.get(key + "-laatst") or {"feed_title": "", "items": []})
            data["error"] = str(exc)
            cache.set(key, data, timeout=120)  # niet elke minuut opnieuw proberen tijdens een storing
    return {**data, "items": data.get("items", [])[: max(1, count)]}
