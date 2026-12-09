"""Klein Tizen-pakket voor de Samsung URL Launcher.

Het scherm downloadt geen webpagina. Het verwacht sssp_config.xml plus een
.wgt met dezelfde naam als widgetname, in dezelfde map.
"""
import io
import json
import struct
import zipfile
import zlib

WIDGET = "sssp_dl"
VERSION = "2"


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


def sssp_config(size):
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<widget>\n"
        f"<ver>{VERSION}</ver>\n"
        f"<size>{size}</size>\n"
        f"<widgetname>{WIDGET}</widgetname>\n"
        "<webtype>tizen</webtype>\n"
        "</widget>\n"
    )
