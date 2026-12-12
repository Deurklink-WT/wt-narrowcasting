"""Welke versie draait er, en wat is er per versie veranderd.

- Het versienummer en de wijzigingen staan in app/WIJZIGINGEN.md (bovenste versie = huidige).
- Welke code (commit) er draait legt update.sh / install.sh vast in app/bouwinfo.json.
  Lokaal zonder dat bestand vragen we het aan git zelf.
"""

import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from django.conf import settings

WIJZIGINGEN = Path(settings.BASE_DIR) / "WIJZIGINGEN.md"
BOUWINFO = Path(settings.BASE_DIR) / "bouwinfo.json"

_KOP = re.compile(r"^##\s+(?P<nummer>\d+(?:\.\d+)*)\s*(?:[—–-]\s*(?P<datum>.+))?$")


@lru_cache(maxsize=1)
def wijzigingen():
    """Lijst van versies, nieuwste eerst: [{"nummer", "datum", "punten": [...]}]."""
    try:
        tekst = WIJZIGINGEN.read_text(encoding="utf-8")
    except OSError:
        return []
    versies, huidig = [], None
    for regel in tekst.splitlines():
        regel = regel.rstrip()
        kop = _KOP.match(regel)
        if kop:
            huidig = {"nummer": kop["nummer"], "datum": (kop["datum"] or "").strip(), "punten": []}
            versies.append(huidig)
        elif huidig is not None and regel.lstrip().startswith(("- ", "* ")):
            huidig["punten"].append(regel.lstrip()[2:].strip())
        elif huidig is not None and regel.startswith("  ") and huidig["punten"]:
            # vervolgregel van een punt
            huidig["punten"][-1] += " " + regel.strip()
    return versies


def _git(*args):
    try:
        uit = subprocess.run(
            ["git", *args], cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=3, check=True
        )
        return uit.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


@lru_cache(maxsize=1)
def bouwinfo():
    """{"commit", "tak", "commitdatum", "geinstalleerd"}; lege waarden als het onbekend is."""
    info = {"commit": "", "tak": "", "commitdatum": "", "geinstalleerd": ""}
    try:
        info.update({k: str(v) for k, v in json.loads(BOUWINFO.read_text(encoding="utf-8")).items() if k in info})
        return info
    except (OSError, ValueError, AttributeError):
        pass
    # Geen bouwinfo.json (bijv. lokaal op de Mac): vraag het git.
    info["commit"] = _git("rev-parse", "--short", "HEAD")
    if info["commit"]:
        info["tak"] = _git("rev-parse", "--abbrev-ref", "HEAD")
        info["commitdatum"] = _git("log", "-1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M")
    return info


def huidige():
    versies = wijzigingen()
    return {"nummer": versies[0]["nummer"] if versies else "onbekend", **bouwinfo()}


def context(request):
    """Contextprocessor: versie in elke beheerpagina (onderaan de pagina)."""
    if not request.path.startswith("/beheer"):
        return {}
    return {"wt_versie": huidige()}


def pagina(request):
    from django.contrib import admin
    from django.shortcuts import render

    return render(request, "admin/versie.html", {
        **admin.site.each_context(request),
        "title": "Versie en wijzigingen",
        "versie": huidige(),
        "versies": wijzigingen(),
    })
