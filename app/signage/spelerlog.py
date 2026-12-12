"""Meldingen van de schermen zelf ('video bleef hangen', 'bestand laadt niet', 'speler herstart').

De player op het scherm verzamelt wat er misgaat en stuurt dat mee met de volgende vraag om de
afspeellijst. We bewaren de laatste meldingen per scherm in de cache (geen database nodig): ze zijn
bedoeld om te zien óf en wat er hapert, niet als blijvend archief.
"""
import json
from datetime import datetime, timedelta

from django.core.cache import cache
from django.utils import timezone

BEWAAR = 50            # meldingen per scherm
BEWAARTIJD = 14 * 24 * 3600
PER_KEER = 10          # hoeveel er per verzoek meekomen
MAX_LENGTE = 160
SOORTEN = {"fout", "info"}


def _sleutel(pk):
    return f"spelerlog:{pk}"


def uit_verzoek(waarde):
    """Zet de 'meld'-parameter van de player om in een nette lijst. Rommel wordt genegeerd."""
    if not waarde or len(waarde) > 4000:
        return []
    try:
        data = json.loads(waarde)
    except ValueError:
        return []
    if not isinstance(data, list):
        return []
    uit = []
    for m in data[:PER_KEER]:
        if isinstance(m, str):
            m = {"s": "fout", "m": m}
        if not isinstance(m, dict) or not isinstance(m.get("m"), str):
            continue
        tekst = " ".join(m["m"].split())[:MAX_LENGTE]
        if tekst:
            uit.append({"soort": m.get("s") if m.get("s") in SOORTEN else "fout", "tekst": tekst})
    return uit


def bewaar(pk, meldingen):
    if not meldingen:
        return
    nu = timezone.now().isoformat()
    lijst = cache.get(_sleutel(pk)) or []
    for m in meldingen:  # oudste eerst; de nieuwste komt bovenaan
        # Zelfde melding als de laatste: optellen in plaats van de lijst vol te laten lopen.
        if lijst and lijst[0].get("tekst") == m["tekst"]:
            lijst[0] = dict(lijst[0], tijd=nu, aantal=lijst[0].get("aantal", 1) + 1)
        else:
            lijst.insert(0, dict(m, tijd=nu))
    cache.set(_sleutel(pk), lijst[:BEWAAR], BEWAARTIJD)


def _uitpakken(lijst):
    uit = []
    for m in lijst or []:
        try:
            tijd = datetime.fromisoformat(m["tijd"])
        except (KeyError, TypeError, ValueError):
            continue
        uit.append({"tijd": tijd, "soort": m.get("soort", "fout"), "tekst": m.get("tekst", ""),
                    "aantal": m.get("aantal", 1)})
    return uit


def lees(pk):
    """Nieuwste eerst."""
    return _uitpakken(cache.get(_sleutel(pk)))


def fouten_recent(pks, uren=24):
    """{scherm-pk: aantal fouten in de afgelopen uren}, voor de startpagina (één cache-ronde)."""
    if not pks:
        return {}
    grens = timezone.now() - timedelta(hours=uren)
    data = cache.get_many([_sleutel(pk) for pk in pks])
    uit = {}
    for pk in pks:
        n = sum(m["aantal"] for m in _uitpakken(data.get(_sleutel(pk))) if m["soort"] == "fout" and m["tijd"] >= grens)
        if n:
            uit[pk] = n
    return uit


def wis(pk):
    cache.delete(_sleutel(pk))
