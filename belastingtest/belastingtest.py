#!/usr/bin/env python3
"""Belastingtest: bootst tientallen schermen (players) tegelijk na en laat live zien wat dat doet.

Elke nep-player doet wat de echte player op een Samsung-scherm doet:
  * opent zijn pagina /player/<schermcode>/ (plus player.js en player.css);
  * vraagt elke 20 seconden de planning op via /api/player/<schermcode>/;
  * speelt de slideshow af: haalt elke foto en video op en wacht zo lang als de dia duurt.

Gebruik (meestal via 'Belastingtest starten.command'):

    python3 belastingtest.py --server http://10.0.1.210
    python3 belastingtest.py --server http://10.0.1.210 --aantal 60 --minuten 10 --cache niets

Tijdens de test staat er een dashboard op http://127.0.0.1:8765. Na afloop komt er een
verslag (HTML + CSV) in de map 'resultaten' naast dit script. Alleen standaard-Python nodig.
"""

import argparse
import csv
import http.client
import json
import re
import socket
import statistics
import struct
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

POLL_S = 20            # zo vaak vraagt de echte player de planning op
VIDEO_WAAKHOND_S = 15  # zo lang wacht de echte player op een video voordat hij hem overslaat
EMMER_S = 5            # meetgegevens per 5 seconden samenvoegen
HIER = Path(__file__).resolve().parent


# ======================================================================= metingen
class Metingen:
    def __init__(self):
        self.slot = threading.Lock()
        self.start = time.time()
        self.emmers = {}          # emmer-nummer -> dict met tellers
        self.server = []          # (tijd, meting van de servermeter)
        self.totaal = {"verzoeken": 0, "fouten": 0, "bytes": 0, "video_te_laat": 0}
        self.actief = 0
        self.laatste_fouten = []
        self.cache = ""

    def _emmer(self, t):
        n = int((t - self.start) // EMMER_S)
        e = self.emmers.get(n)
        if e is None:
            e = self.emmers[n] = {"bytes": 0, "verzoeken": 0, "fouten": 0, "api": [], "foto": [],
                                  "video": [], "video_start": [], "pagina": []}
        return e

    def noteer(self, soort, ok, duur, bytes_, video_start=None, fout=None):
        nu = time.time()
        with self.slot:
            e = self._emmer(nu)
            e["verzoeken"] += 1
            e["bytes"] += bytes_
            self.totaal["verzoeken"] += 1
            self.totaal["bytes"] += bytes_
            if ok:
                e[soort].append(duur)
                if video_start is not None:
                    e["video_start"].append(video_start)
                    if video_start > VIDEO_WAAKHOND_S:
                        self.totaal["video_te_laat"] += 1
            else:
                e["fouten"] += 1
                self.totaal["fouten"] += 1
                self.laatste_fouten = ([f"{time.strftime('%H:%M:%S')} {soort}: {fout}"] + self.laatste_fouten)[:8]

    def bytes_bij(self, n):
        """Tussentijds bijtellen tijdens een lange download, zodat de grafiek niet met schokken loopt."""
        with self.slot:
            self._emmer(time.time())["bytes"] += n
            self.totaal["bytes"] += n

    def reeks(self):
        with self.slot:
            laatste = int((time.time() - self.start) // EMMER_S)
            uit = []
            for n in range(0, laatste):  # de lopende emmer is nog niet vol
                e = self.emmers.get(n, {})
                uit.append({
                    "t": n * EMMER_S + EMMER_S,
                    "mbit": round(e.get("bytes", 0) * 8 / EMMER_S / 1e6, 2),
                    "per_s": round(e.get("verzoeken", 0) / EMMER_S, 1),
                    "fouten": e.get("fouten", 0),
                    "api_p50": _ms(_pct(e.get("api"), 50)),
                    "api_p95": _ms(_pct(e.get("api"), 95)),
                    "foto_p95": _ms(_pct(e.get("foto"), 95)),
                    "video_gem": _r(_gem(e.get("video"))),
                    "video_max": _r(max(e.get("video") or [0]) or None),
                    "video_start_max": _r(max(e.get("video_start") or [0]) or None),
                })
            server = [dict(m, t=round(t - self.start, 1)) for t, m in self.server]
            alle_api = [x for e in self.emmers.values() for x in e["api"]]
            alle_video = [x for e in self.emmers.values() for x in e["video"]]
            alle_start = [x for e in self.emmers.values() for x in e["video_start"]]
            piek = max([r["mbit"] for r in uit] or [0])
            return {
                "looptijd": round(time.time() - self.start),
                "actief": self.actief,
                "cache": self.cache,
                "totaal": dict(self.totaal),
                "samenvatting": {
                    "api_p50": _ms(_pct(alle_api, 50)), "api_p95": _ms(_pct(alle_api, 95)),
                    "api_max": _ms(max(alle_api) if alle_api else None),
                    "video_gem": _r(_gem(alle_video)), "video_max": _r(max(alle_video) if alle_video else None),
                    "video_start_max": _r(max(alle_start) if alle_start else None),
                    "piek_mbit": piek,
                    "gem_mbit": round(sum(r["mbit"] for r in uit) / len(uit), 1) if uit else 0,
                },
                "reeks": uit,
                "server": server,
                "fouten": list(self.laatste_fouten),
            }


def _pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def _gem(xs):
    return statistics.fmean(xs) if xs else None


def _ms(x):
    return None if x is None else round(x * 1000)


def _r(x):
    return None if x is None else round(x, 2)


M = Metingen()
STOP = threading.Event()


# ======================================================================= http
class Verbinding:
    """Eén blijvende verbinding (keep-alive), zoals een browser die ook hergebruikt."""

    def __init__(self, server):
        u = urlparse(server)
        self.host, self.poort = u.hostname, u.port or (443 if u.scheme == "https" else 80)
        self.https = u.scheme == "https"
        self.conn = None

    def _open(self):
        cls = http.client.HTTPSConnection if self.https else http.client.HTTPConnection
        self.conn = cls(self.host, self.poort, timeout=60)

    def haal(self, pad, bewaar=False, voortgang=False):
        """Geeft (status, eerste-byte-tijd, totale tijd, bytes, inhoud-of-begin)."""
        for poging in (1, 2):
            if self.conn is None:
                self._open()
            t0 = time.time()
            try:
                self.conn.request("GET", pad, headers={"User-Agent": "WT-belastingtest/1.0 (nep-player)"})
                r = self.conn.getresponse()
                t_eerste = time.time() - t0
                n, delen, tussen = 0, [], 0
                while True:
                    blok = r.read(65536)
                    if not blok:
                        break
                    n += len(blok)
                    if bewaar or sum(map(len, delen)) < 262144:
                        delen.append(blok)
                    if voortgang:
                        tussen += len(blok)
                        if tussen >= 1_000_000:
                            M.bytes_bij(tussen)
                            tussen = 0
                    if STOP.is_set():
                        break
                if voortgang:
                    M.bytes_bij(tussen)
                if r.getheader("Connection", "").lower() == "close":
                    self.sluit()
                return r.status, t_eerste, time.time() - t0, n, b"".join(delen)
            except (OSError, http.client.HTTPException):
                # Een hergebruikte verbinding kan door de server al gesloten zijn: één keer opnieuw.
                self.sluit()
                if poging == 2 or STOP.is_set():
                    raise

    def sluit(self):
        if self.conn:
            try:
                self.conn.close()
            except OSError:
                pass
        self.conn = None


def mp4_duur(begin):
    """Lengte van een MP4 in seconden uit de 'mvhd'-kop (staat vooraan bij een web-geschikte MP4)."""
    i = begin.find(b"mvhd")
    if i < 0:
        return None
    versie = begin[i + 4]
    try:
        if versie == 1:
            schaal, duur = struct.unpack(">IQ", begin[i + 24:i + 36])
        else:
            schaal, duur = struct.unpack(">II", begin[i + 16:i + 24])
        return duur / schaal if schaal else None
    except struct.error:
        return None


# ======================================================================= nep-player
class NepPlayer:
    def __init__(self, server, code, cache, standaard_videoduur):
        self.server, self.code, self.cache = server, code, cache
        self.standaard_videoduur = standaard_videoduur
        self.items = []
        self.gecachet = set()
        self.videoduur = {}
        self.slot = threading.Lock()

    def run(self, vertraging):
        if STOP.wait(vertraging):
            return
        with M.slot:
            M.actief += 1
        try:
            self.open_pagina()
            threading.Thread(target=self.peilen, daemon=True).start()
            self.afspelen()
        finally:
            with M.slot:
                M.actief -= 1

    def open_pagina(self):
        c = Verbinding(self.server)
        try:
            st, _, t, n, html = c.haal(f"/player/{self.code}/", bewaar=True)
            M.noteer("pagina", st == 200, t, n, fout=f"status {st}")
            for pad in re.findall(rb'(?:src|href)="(/static/[^"]+)"', html):
                st, _, t, n, _ = c.haal(pad.decode())
                M.noteer("pagina", st == 200, t, n, fout=f"status {st} {pad.decode()}")
        except Exception as e:
            M.noteer("pagina", False, 0, 0, fout=e)
        finally:
            c.sluit()
        self.vraag_planning(Verbinding(self.server), eerste=True)

    def vraag_planning(self, c, eerste=False):
        try:
            st, _, t, n, body = c.haal(f"/api/player/{self.code}/", bewaar=True)
            if st != 200:
                M.noteer("api", False, t, n, fout=f"status {st} voor {self.code}")
                return
            M.noteer("api", True, t, n)
            items = json.loads(body).get("items", [])
            with self.slot:
                self.items = items
        except Exception as e:
            M.noteer("api", False, 0, 0, fout=e)

    def peilen(self):
        c = Verbinding(self.server)
        while not STOP.wait(POLL_S):
            self.vraag_planning(c)
        c.sluit()

    def afspelen(self):
        c = Verbinding(self.server)
        while not STOP.is_set():
            with self.slot:
                items = list(self.items)
            if not items:
                STOP.wait(2)
                continue
            for it in items:
                if STOP.is_set():
                    break
                soort, src = it.get("kind"), it.get("src")
                if soort not in ("image", "video") or not src:
                    STOP.wait(max(3, it.get("duration") or 8))
                    continue
                pad = urlparse(src).path
                video = soort == "video"
                in_cache = pad in self.gecachet and (self.cache == "alles" or (self.cache == "fotos" and not video))
                gekost = 0.0
                if not in_cache:
                    try:
                        st, eerste, t, n, begin = c.haal(pad, voortgang=video)
                        ok = st in (200, 206)
                        if video:
                            # de player start de video zodra er genoeg binnen is; ruwe schatting: 1e MB
                            start = eerste + (t - eerste) * min(1.0, 1_000_000 / max(n, 1))
                            M.noteer("video", ok, t, 0, video_start=start, fout=f"status {st} {pad}")
                            if ok and pad not in self.videoduur:
                                self.videoduur[pad] = mp4_duur(begin) or self.standaard_videoduur
                        else:
                            M.noteer("foto", ok, t, n, fout=f"status {st} {pad}")
                        if ok:
                            self.gecachet.add(pad)
                        gekost = t
                    except Exception as e:
                        c.sluit()
                        M.noteer("video" if video else "foto", False, 0, 0, fout=e)
                        STOP.wait(2)
                        continue
                if video:
                    duur = self.videoduur.get(pad, self.standaard_videoduur)
                    STOP.wait(max(0.5, duur - gekost))
                else:
                    STOP.wait(max(3, it.get("duration") or 8))
        c.sluit()


# ======================================================================= servermeter ophalen
def servermeter(url):
    while not STOP.is_set():
        try:
            with urlopen(url, timeout=4) as r:
                m = json.load(r)
            if m.get("tijd"):
                with M.slot:
                    M.server.append((time.time(), m))
        except Exception:
            pass
        STOP.wait(3)


# ======================================================================= dashboard
class Dashboard(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/data"):
            body = json.dumps(M.reeks()).encode()
            ctype = "application/json"
        else:
            body = (HIER / "dashboard.html").read_bytes()
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def verslag(instellingen):
    map_ = HIER / "resultaten"
    map_.mkdir(exist_ok=True)
    stempel = datetime.now().strftime("%Y-%m-%d_%H%M")
    data = M.reeks()
    data["instellingen"] = instellingen
    data["klaar"] = True
    html = (HIER / "dashboard.html").read_text(encoding="utf-8")
    html = html.replace("/*VASTE_DATA*/null", json.dumps(data))
    pad_html = map_ / f"belastingtest_{stempel}.html"
    pad_html.write_text(html, encoding="utf-8")
    pad_csv = map_ / f"belastingtest_{stempel}.csv"
    server = {round(m["t"] / EMMER_S): m for m in data["server"]}
    with pad_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["seconde", "ontvangen Mbit/s", "verzoeken per s", "fouten", "planning mediaan ms",
                    "planning 95% ms", "video download gem s", "video download max s",
                    "server CPU %", "server geheugen MB", "server netwerk uit Mbit/s"])
        for r in data["reeks"]:
            s = server.get(round(r["t"] / EMMER_S), {})
            w.writerow([r["t"], r["mbit"], r["per_s"], r["fouten"], r["api_p50"], r["api_p95"],
                        r["video_gem"], r["video_max"], s.get("cpu"), s.get("geheugen_gebruikt_mb"),
                        s.get("net_uit_mbit")])
    return pad_html, pad_csv


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", default="http://10.0.1.210", help="Adres van de narrowcasting-server.")
    p.add_argument("--aantal", type=int, default=60, help="Aantal nep-players (standaard 60).")
    p.add_argument("--minuten", type=float, default=10, help="Hoe lang de test duurt (standaard 10 minuten).")
    p.add_argument("--cache", choices=["fotos", "niets", "alles"], default="fotos",
                   help="Wat een player onthoudt: 'fotos' (zoals een gewone browser: foto's 1x, video elke "
                        "ronde opnieuw), 'niets' (zwaarste geval) of 'alles' (lichtste geval).")
    p.add_argument("--spreiding", type=float, default=0,
                   help="Players verspreid over zoveel seconden laten starten (0 = allemaal tegelijk, "
                        "zoals na een stroomstoring of 's ochtends aanzetten).")
    p.add_argument("--meter", help="Adres van de servermeter (standaard: <server>:8766).")
    p.add_argument("--videoduur", type=float, default=30, help="Lengte video als die niet uit het bestand te lezen is.")
    p.add_argument("--dashboard-poort", type=int, default=8765)
    p.add_argument("--geen-browser", action="store_true", help="Dashboard niet automatisch openen.")
    a = p.parse_args()

    server = a.server.rstrip("/")
    if "://" not in server:
        server = "http://" + server
    meter = a.meter or f"{urlparse(server).scheme}://{urlparse(server).hostname}:8766/"
    M.cache = a.cache

    # Controle vooraf: bereikbaar en testschermen aanwezig?
    try:
        st, _, _, _, body = Verbinding(server).haal("/api/player/belastingtest-01/", bewaar=True)
    except (OSError, socket.timeout) as e:
        sys.exit(f"Kan {server} niet bereiken ({e}). Klopt het adres en zit deze computer in hetzelfde netwerk?")
    if st == 404:
        sys.exit("De testschermen bestaan nog niet op de server. Zet ze eerst klaar met:\n"
                 "  python manage.py belastingtest opzetten   (zie LEESMIJ.md)")
    items = json.loads(body).get("items", [])
    if not items:
        print("Let op: testscherm belastingtest-01 krijgt geen content. Staat de slideshow 'Belastingtest' actief?")

    dash = ThreadingHTTPServer(("127.0.0.1", a.dashboard_poort), Dashboard)
    threading.Thread(target=dash.serve_forever, daemon=True).start()
    threading.Thread(target=servermeter, args=(meter,), daemon=True).start()
    url = f"http://127.0.0.1:{a.dashboard_poort}/"
    print(f"Belastingtest: {a.aantal} nep-players tegen {server}, {a.minuten:g} minuten, cache: {a.cache}.")
    print(f"Dashboard: {url}   (servermeter: {meter})")
    print("Voortijdig stoppen: Ctrl+C. Het verslag wordt dan toch gemaakt.\n")
    if not a.geen_browser:
        webbrowser.open(url)

    for n in range(1, a.aantal + 1):
        player = NepPlayer(server, f"belastingtest-{n:02d}", a.cache, a.videoduur)
        vertraging = a.spreiding * (n - 1) / max(a.aantal - 1, 1)
        threading.Thread(target=player.run, args=(vertraging,), daemon=True).start()

    einde = time.time() + a.minuten * 60
    try:
        while time.time() < einde:
            time.sleep(5)
            d = M.reeks()
            r = d["reeks"][-1] if d["reeks"] else {}
            print(f"{time.strftime('%H:%M:%S')}  players {d['actief']:>3}  "
                  f"{r.get('mbit', 0):7.1f} Mbit/s  {r.get('per_s', 0):5.1f} verz/s  "
                  f"planning 95%: {r.get('api_p95') or '-':>5} ms  fouten totaal: {d['totaal']['fouten']}", flush=True)
    except KeyboardInterrupt:
        print("\nGestopt op verzoek.")
    STOP.set()
    time.sleep(1)
    instellingen = {"server": server, "aantal": a.aantal, "minuten": a.minuten, "cache": a.cache,
                    "spreiding": a.spreiding, "datum": datetime.now().strftime("%d-%m-%Y %H:%M")}
    html, csv_ = verslag(instellingen)
    print(f"\nVerslag: {html}\nCijfers (Excel): {csv_}")
    if not a.geen_browser:
        webbrowser.open(html.as_uri())


if __name__ == "__main__":
    main()
