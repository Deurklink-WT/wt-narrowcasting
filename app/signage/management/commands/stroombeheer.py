import time

from django.core.management.base import BaseCommand

from signage import stroom


class Command(BaseCommand):
    help = "Zet schermen met 'automatisch aan/uit' aan of uit volgens de planning (met --loop: elke minuut)."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Blijven draaien en elke minuut controleren.")

    def handle(self, *args, loop=False, **opts):
        def log(msg):
            self.stdout.write(msg)
            self.stdout.flush()

        if not loop:
            return stroom.ronde(log)
        log("Automatisch aan/uit draait (elke minuut).")
        while True:
            try:
                stroom.ronde(log)
            except Exception as exc:  # database even weg o.i.d.: gewoon doorgaan
                log(f"Fout: {exc}")
            time.sleep(60)
