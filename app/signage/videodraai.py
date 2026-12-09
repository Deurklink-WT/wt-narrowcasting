"""Gedraaide video's voor schermen waarop de player zelf het beeld draait.

Samsung (Tizen) speelt video af op een aparte hardwarelaag die CSS-rotatie negeert. Op zo'n
scherm draaien we het filmpje daarom vooraf met ffmpeg, eenmalig per bestand en per hoek.
De gedraaide versie komt in MEDIA_ROOT/gedraaid/ en wordt hergebruikt zolang het origineel
niet verandert. Tot hij klaar is, krijgt het scherm het origineel.
"""

import logging
import os
import shutil
import subprocess
import threading
from urllib.parse import unquote
from pathlib import Path

from django.conf import settings

log = logging.getLogger(__name__)

# CSS rotate(x) draait rechtsom; ffmpeg moet het beeld dezelfde kant op draaien.
FILTERS = {
    90: "transpose=1",          # 90° rechtsom
    180: "hflip,vflip",
    270: "transpose=2",         # 90° linksom
}

_bezig = set()
_slot = threading.Lock()


def _root() -> Path:
    return Path(settings.MEDIA_ROOT).resolve()


def _doel(bron: Path, hoek: int) -> Path:
    rel = bron.relative_to(_root())
    naam = f"{rel.stem}__r{hoek}_{int(bron.stat().st_mtime)}.mp4"
    return _root() / "gedraaid" / rel.parent / naam


def _maak(bron: Path, doel: Path, hoek: int):
    tmp = doel.with_suffix(f".bezig{os.getpid()}.mp4")
    try:
        doel.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            shutil.which("ffmpeg") or "ffmpeg", "-y", "-loglevel", "error",
            "-noautorotate", "-i", str(bron),
            "-vf", FILTERS[hoek], "-metadata:s:v:0", "rotate=0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-movflags", "+faststart", str(tmp),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if r.returncode == 0 and tmp.exists():
            tmp.replace(doel)
            log.info("Gedraaide video klaar: %s", doel)
        else:
            log.warning("Video draaien mislukt (%s): %s", bron, r.stderr[-500:])
            tmp.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        log.exception("Video draaien mislukt: %s", bron)
        tmp.unlink(missing_ok=True)
    finally:
        with _slot:
            _bezig.discard(str(doel))


def gedraaide_url(media_url_pad: str, hoek: int):
    """Geef de URL (pad) van de gedraaide versie, of None als die (nog) niet bestaat.

    Start op de achtergrond het draaien als de versie er nog niet is.
    """
    hoek = hoek % 360
    if hoek not in FILTERS or not media_url_pad.startswith(settings.MEDIA_URL):
        return None
    if not shutil.which("ffmpeg"):
        return None
    rel = unquote(media_url_pad[len(settings.MEDIA_URL):])
    bron = (_root() / rel).resolve()
    if not bron.is_file() or not bron.is_relative_to(_root()) or bron.is_relative_to(_root() / "gedraaid"):
        return None
    doel = _doel(bron, hoek)
    if doel.exists():
        return settings.MEDIA_URL + str(doel.relative_to(_root())).replace("\\", "/")
    with _slot:
        if str(doel) in _bezig:
            return None
        _bezig.add(str(doel))
    threading.Thread(target=_maak, args=(bron, doel, hoek), daemon=True).start()
    return None
