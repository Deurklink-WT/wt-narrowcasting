"""Alleen voor de lokale testversie (zonder nginx): mediabestanden serveren mét 'byte ranges'.
Samsung-schermen willen video's in stukjes ophalen (HTTP 206); de standaard Django-server kan dat niet,
waardoor video's op het scherm niet afspelen. Op de echte server doet nginx dit."""
import mimetypes
import os
import re
from pathlib import Path

from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.utils._os import safe_join

RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def _stukken(path, start, length, blok=64 * 1024):
    with open(path, "rb") as f:
        f.seek(start)
        rest = length
        while rest > 0:
            data = f.read(min(blok, rest))
            if not data:
                break
            rest -= len(data)
            yield data


def serve(request, path, document_root=None):
    try:
        full = Path(safe_join(document_root, path))
    except ValueError as exc:
        raise Http404 from exc
    if not full.is_file():
        raise Http404("Bestand bestaat niet")
    size = full.stat().st_size
    ctype = mimetypes.guess_type(str(full))[0] or "application/octet-stream"
    m = RANGE_RE.match(request.headers.get("Range", ""))
    if not m or (not m.group(1) and not m.group(2)):
        resp = FileResponse(open(full, "rb"), content_type=ctype)
        resp["Accept-Ranges"] = "bytes"
        return _koppen(resp)
    if m.group(1):
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else size - 1
    else:  # laatste N bytes
        start = max(size - int(m.group(2)), 0)
        end = size - 1
    end = min(end, size - 1)
    if start > end or start >= size:
        resp = HttpResponse(status=416)
        resp["Content-Range"] = f"bytes */{size}"
        return resp
    length = end - start + 1
    resp = StreamingHttpResponse(_stukken(full, start, length), status=206, content_type=ctype)
    resp["Content-Length"] = str(length)
    resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    resp["Accept-Ranges"] = "bytes"
    return _koppen(resp)


def _koppen(resp):
    """Zelfde als nginx op de server: lang bewaren (namen zijn uniek) en de Tizen-app mag ze ophalen."""
    resp["Cache-Control"] = "public, max-age=31536000, immutable"
    resp["Access-Control-Allow-Origin"] = "*"
    return resp
