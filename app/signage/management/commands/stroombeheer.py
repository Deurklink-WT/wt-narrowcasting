import os
import sys
import time
from pathlib import Path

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
        stand_code = _code_stand()
        fouten = 0
        while True:
            try:
                stroom.ronde(log)
                fouten = 0
            except Exception as exc:  # database even weg o.i.d.: gewoon doorgaan
                fouten += 1
                log(f"Fout: {exc}")
            time.sleep(60)
            # Na een update (nieuwe code of database) zichzelf opnieuw starten, anders blijft hij met
            # de oude code draaien en zet hij geen schermen meer aan of uit.
            if _code_stand() != stand_code or fouten >= 3:
                log("Nieuwe versie of herhaalde fout: automatisch aan/uit start opnieuw.")
                os.execv(sys.executable, [sys.executable] + sys.argv)


def _code_stand():
    """Laatste wijzigingstijd van de app-code en migraties."""
    app = Path(__file__).resolve().parents[2]
    return max((p.stat().st_mtime for p in app.rglob("*.py")), default=0)
