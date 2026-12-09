"""Testdata voor de belastingtest: een groep nepschermen met één slideshow (4 foto's + 1 video).

    python manage.py belastingtest opzetten            # 60 testschermen + slideshow
    python manage.py belastingtest opzetten --aantal 30
    python manage.py belastingtest opzetten --video /pad/naar/eigen.mp4
    python manage.py belastingtest status
    python manage.py belastingtest opruimen            # alles weer weg

Alles wat dit maakt heet 'Belastingtest' en de schermcodes beginnen met 'belastingtest-',
zodat opruimen precies dat weghaalt en niets anders. Echte schermen merken er niets van:
de slideshow staat alleen op de groep 'Belastingtest'.
"""

import random
import shutil
import subprocess
import tempfile
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from signage.models import ContentItem, MediaFile, Screen, ScreenGroup

try:  # oudere versies van de app hebben nog geen slideshows: dan losse items
    from signage.models import Dia, Slideshow
except ImportError:
    Dia = Slideshow = None

NAAM = "Belastingtest"
CODE = "belastingtest-"
LABEL = "belastingtest"
FOTO_KLEUREN = [(103, 45, 140), (200, 60, 90), (30, 120, 160), (220, 150, 40)]


class Command(BaseCommand):
    help = "Zet testschermen voor de belastingtest klaar, of ruim ze op."

    def add_arguments(self, parser):
        parser.add_argument("actie", choices=["opzetten", "opruimen", "status"])
        parser.add_argument("--aantal", type=int, default=60, help="Aantal testschermen (standaard 60).")
        parser.add_argument("--video", help="Eigen MP4 gebruiken in plaats van een gemaakte testvideo.")
        parser.add_argument("--videoduur", type=int, default=30, help="Lengte van de gemaakte testvideo in seconden.")
        parser.add_argument("--videobitrate", default="8M", help="Bitrate van de gemaakte testvideo (8M is gangbaar voor full-HD).")
        parser.add_argument("--fotoduur", type=int, default=8, help="Seconden per foto.")

    def handle(self, *args, **o):
        getattr(self, o["actie"])(o)

    # ------------------------------------------------------------------ opzetten
    def opzetten(self, o):
        if Screen.objects.filter(key__startswith=CODE).exists():
            raise CommandError("Er staat al een belastingtest klaar. Eerst 'opruimen', of kijk met 'status'.")
        if not 1 <= o["aantal"] <= 500:
            raise CommandError("Kies een aantal tussen 1 en 500.")

        werk = Path(tempfile.mkdtemp(prefix="belastingtest-"))
        try:
            fotos = [self._maak_foto(werk / f"belastingtest-foto-{i + 1}.jpg", i) for i in range(4)]
            if o["video"]:
                video = Path(o["video"])
                if not video.is_file():
                    raise CommandError(f"Video niet gevonden: {video}")
            else:
                video = self._maak_video(werk / "belastingtest-video.mp4", o["videoduur"], o["videobitrate"])

            with transaction.atomic():
                media = []
                for pad in fotos + [video]:
                    mf = MediaFile(title=f"{NAAM} – {pad.stem}", tags=LABEL)
                    with pad.open("rb") as fh:
                        mf.file.save(pad.name, File(fh), save=False)
                    mf.save()
                    media.append(mf)

                groep = ScreenGroup.objects.create(
                    name=NAAM, description="Nepschermen voor de belastingtest. Weg met 'belastingtest opruimen'.",
                )
                extra = {}
                if any(f.name == "auto_power" for f in Screen._meta.get_fields()):
                    extra["auto_power"] = False  # nepschermen nooit via MDC aan/uit proberen te zetten
                Screen.objects.bulk_create([
                    Screen(
                        name=f"{NAAM} {n:02d}", key=f"{CODE}{n:02d}", group=groep, orientation="portrait",
                        location="Belastingtest (nepscherm)", **extra,
                    )
                    for n in range(1, o["aantal"] + 1)
                ])
                if Slideshow is not None:
                    show = Slideshow.objects.create(
                        name=NAAM, standaard_duur=o["fotoduur"], notes="Gemaakt door 'manage.py belastingtest'.",
                    )
                    for nr, mf in enumerate(media):
                        Dia.objects.create(slideshow=show, volgorde=nr, media=mf)
                    item = ContentItem.objects.create(
                        title=NAAM, kind=ContentItem.KIND_SLIDESHOW, slideshow=show, orientation="all", order=0,
                    )
                    item.groups.add(groep)
                else:
                    for nr, mf in enumerate(media):
                        item = ContentItem.objects.create(
                            title=NAAM, kind=mf.kind, media=mf, orientation="all", order=nr,
                            duration=o["fotoduur"] if mf.kind == "image" else 0,
                        )
                        item.groups.add(groep)
        finally:
            shutil.rmtree(werk, ignore_errors=True)

        self.stdout.write(self.style.SUCCESS(f"Klaar: {o['aantal']} testschermen in groep '{NAAM}'."))
        self.status(o)

    def _maak_foto(self, pad, nr):
        """Staande foto van 1080x1920 met wat 'ruis', zodat hij ongeveer zo groot is als een echte poster."""
        from PIL import Image, ImageDraw, ImageFilter

        rnd = random.Random(nr)
        klein = Image.new("RGB", (270, 480))
        basis = FOTO_KLEUREN[nr % len(FOTO_KLEUREN)]
        klein.putdata([
            tuple(max(0, min(255, c + rnd.randint(-70, 70))) for c in basis) for _ in range(270 * 480)
        ])
        img = klein.resize((1080, 1920), Image.BILINEAR).filter(ImageFilter.DETAIL)
        d = ImageDraw.Draw(img)
        d.rectangle((80, 820, 1000, 1100), fill=(255, 255, 255))
        d.text((120, 900), f"BELASTINGTEST  FOTO {nr + 1}", fill=(0, 0, 0), font_size=70)
        img.save(pad, "JPEG", quality=88)
        return pad

    def _maak_video(self, pad, duur, bitrate):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise CommandError("ffmpeg ontbreekt om een testvideo te maken. Geef een eigen video met --video /pad/naar.mp4")
        self.stdout.write(f"Testvideo maken ({duur} s, {bitrate}bit/s, staand full-HD)... even geduld.")
        cmd = [
            ffmpeg, "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size=1080x1920:rate=25:duration={duur}",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-b:v", bitrate, "-minrate", bitrate, "-maxrate", bitrate, "-bufsize", bitrate,
            "-movflags", "+faststart", str(pad),
        ]
        subprocess.run(cmd, check=True)
        return pad

    # ------------------------------------------------------------------ opruimen
    def opruimen(self, o):
        schermen = Screen.objects.filter(key__startswith=CODE)
        media = list(MediaFile.objects.filter(tags=LABEL, title__startswith=NAAM))
        with transaction.atomic():
            ContentItem.objects.filter(title=NAAM).delete()
            if Slideshow is not None:
                Slideshow.objects.filter(name=NAAM).delete()  # dia's gaan mee
            n_schermen, _ = schermen.delete()
            ScreenGroup.objects.filter(name=NAAM).delete()
            for mf in media:
                if mf.file:
                    mf.file.delete(save=False)
                mf.delete()
        self.stdout.write(self.style.SUCCESS(
            f"Opgeruimd: {n_schermen} testschermen, {len(media)} mediabestanden, slideshow en groep '{NAAM}'."
        ))

    # ------------------------------------------------------------------ status
    def status(self, o):
        n = Screen.objects.filter(key__startswith=CODE).count()
        if not n:
            self.stdout.write("Er staat geen belastingtest klaar.")
            return
        media = MediaFile.objects.filter(tags=LABEL, title__startswith=NAAM)
        totaal = sum(m.size for m in media)
        self.stdout.write(f"Testschermen: {n}  (schermcodes {CODE}01 t/m {CODE}{n:02d})")
        for m in media:
            self.stdout.write(f"  {m.kind:6} {m.size / 1e6:6.1f} MB  {m.file.name}")
        self.stdout.write(f"Eén rondje slideshow = {totaal / 1e6:.1f} MB per scherm als er niets gecachet wordt.")
