"""Hulpjes voor de mediabibliotheek: soort, afmetingen en grootte van een bestand bepalen."""
import struct
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_EXT = {".mp4", ".m4v", ".mov", ".webm"}


def kind_for(name):
    ext = Path(name or "").suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    return ""


def image_size(fileobj):
    try:
        from PIL import Image, ImageOps

        fileobj.seek(0)
        with Image.open(fileobj) as img:
            img = ImageOps.exif_transpose(img) or img  # rekening houden met gedraaide telefoonfoto's
            return img.size
    except Exception:  # noqa: BLE001 - kapotte of onbekende afbeelding: geen afmetingen
        return None
    finally:
        fileobj.seek(0)


def _tkhd_size(chunk):
    pos = 0
    while True:
        pos = chunk.find(b"tkhd", pos)
        if pos < 0 or pos + 8 > len(chunk):
            return None
        version = chunk[pos + 4]
        offset = pos + 8 + (32 if version == 1 else 20) + 8 + 8 + 36
        if offset + 8 <= len(chunk):
            w, h = struct.unpack(">II", chunk[offset : offset + 8])
            w, h = w >> 16, h >> 16
            if w and h:
                return w, h
        pos += 4


def video_size(fileobj):
    """Breedte en hoogte uit de MP4-kop halen (zit aan het begin of het eind van het bestand)."""
    try:
        fileobj.seek(0)
        head = fileobj.read(4 * 1024 * 1024)
        found = _tkhd_size(head)
        if not found:
            fileobj.seek(0, 2)
            end = fileobj.tell()
            fileobj.seek(max(0, end - 8 * 1024 * 1024))
            found = _tkhd_size(fileobj.read())
        return found
    except (OSError, struct.error):
        return None
    finally:
        fileobj.seek(0)


def human_size(n):
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "kB") else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return ""


def ruim_bestand_op(sender, instance, **kwargs):
    """Na het verwijderen van een mediabestand ook het bestand (en gedraaide video's) van schijf halen,
    tenzij iets anders hetzelfde bestand nog gebruikt."""
    from django.conf import settings
    from django.db import transaction

    from .models import ContentItem, MediaFile

    naam = instance.file.name if instance.file else ""
    if not naam:
        return

    def weg():
        if MediaFile.objects.filter(file=naam).exists() or ContentItem.objects.filter(file=naam).exists():
            return
        storage = instance.file.storage
        if storage.exists(naam):
            storage.delete(naam)
        root = Path(settings.MEDIA_ROOT)
        rel = Path(naam)
        for oud in (root / "gedraaid" / rel.parent).glob(f"{rel.stem}__r*.mp4"):
            oud.unlink(missing_ok=True)

    transaction.on_commit(weg)
