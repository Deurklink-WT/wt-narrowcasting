"""Klein Tizen-pakket voor de Samsung URL Launcher.

Het scherm downloadt geen webpagina. Het verwacht sssp_config.xml plus een
.wgt met dezelfde naam als widgetname, in dezelfde map.
"""
import io
import json
import struct
import zipfile
import zlib
from pathlib import Path

WIDGET = "sssp_dl"
VERSION = "2"        # eenvoudige app (opent alleen de webpagina)
APP_VERSION = "10"   # app met lokale buffer; ophogen bij elke wijziging aan de app zelf


def _png(width, height, rgb):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _config():
    return """<?xml version="1.0" encoding="UTF-8"?>
<widget xmlns="http://www.w3.org/ns/widgets" xmlns:tizen="http://tizen.org/ns/widgets" id="http://wilminktheater.nl/Narrowcasting" version="1.0.2" viewmodes="maximized">
<access origin="*" subdomains="true"/>
<tizen:application id="WtPlayer00.app" package="WtPlayer00" required_version="2.3"/>
<content src="index.html"/>
<icon src="icon.png"/>
<name>sssp_dl</name>
<tizen:privilege name="http://tizen.org/privilege/internet"/>
<tizen:profile name="tv-samsung"/>
<tizen:setting screen-orientation="landscape" context-menu="enable" background-support="disable" encryption="disable" install-location="auto" hwkey-event="enable"/>
</widget>
"""


def _html(page_url):
    target = json.dumps(page_url)
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        f"<title>Narrowcasting</title><script>location.replace({target});</script>"
        "</head><body style=\"margin:0;background:#000\"></body></html>"
    )


def build_wgt(page_url):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.xml", _config())
        zf.writestr("index.html", _html(page_url))
        zf.writestr("icon.png", _png(117, 117, (88, 28, 135)))
    return buf.getvalue()


def sssp_config(size, version=None):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<widget>\n"
        f"<ver>{version or VERSION}</ver>\n"
        f"<size>{size}</size>\n"
        f"<widgetname>{WIDGET}</widgetname>\n"
        "<webtype>tizen</webtype>\n"
        "</widget>\n"
    )


# ---------- Tizen-app met lokale buffer ----------
#
# De app bevat alleen een opstarter. Die haalt de player-code bij de server op (api/app/<code>/),
# bewaart die op het scherm en start hem. Nieuwe player-versies komen dus vanzelf binnen, zonder
# de app opnieuw te installeren. Foto's en video's downloadt de player één keer naar de opslag van
# het scherm (zie static/signage/player-buffer.js) en speelt ze daarna lokaal af.

_APP_DIR = Path(__file__).resolve().parent / "tizenapp"


def _app_config():
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<widget xmlns="http://www.w3.org/ns/widgets" xmlns:tizen="http://tizen.org/ns/widgets" id="http://wilminktheater.nl/Narrowcasting" version="1.0.{APP_VERSION}" viewmodes="maximized">
<access origin="*" subdomains="true"/>
<tizen:application id="WtPlayer00.app" package="WtPlayer00" required_version="2.3"/>
<content src="index.html"/>
<icon src="icon.png"/>
<name>sssp_dl</name>
<tizen:allow-navigation>*</tizen:allow-navigation>
<tizen:content-security-policy>default-src * file: data: blob: 'unsafe-inline' 'unsafe-eval'; img-src * file: data: blob:; media-src * file: data: blob:; font-src * data:</tizen:content-security-policy>
<tizen:privilege name="http://tizen.org/privilege/internet"/>
<tizen:privilege name="http://tizen.org/privilege/download"/>
<tizen:privilege name="http://tizen.org/privilege/filesystem.read"/>
<tizen:privilege name="http://tizen.org/privilege/filesystem.write"/>
<tizen:profile name="tv-samsung"/>
<tizen:setting screen-orientation="landscape" context-menu="disable" background-support="disable" encryption="disable" install-location="auto" hwkey-event="enable"/>
</widget>
"""


def build_app_wgt(server_url, key):
    instellingen = "window.WTNC_APP = " + json.dumps(
        {"server": server_url, "scherm": key, "versie": APP_VERSION}, ensure_ascii=True
    ) + ";\n"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.xml", _app_config())
        zf.writestr("index.html", (_APP_DIR / "index.html").read_text(encoding="utf-8"))
        zf.writestr("loader.js", (_APP_DIR / "loader.js").read_text(encoding="utf-8"))
        zf.writestr("instellingen.js", instellingen)
        zf.writestr("icon.png", _png(117, 117, (88, 28, 135)))
    return buf.getvalue()
