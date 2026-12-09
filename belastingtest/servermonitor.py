#!/usr/bin/env python3
"""Servermeter voor de belastingtest: CPU, geheugen, netwerk en de zwaarste programma's.

Draai dit OP DE SERVER (de LXC 'narrowcast'), tijdens de belastingtest:

    python3 /opt/wt-narrowcasting/belastingtest/servermonitor.py

Het opent een klein meetpunt op poort 8766. Het testprogramma op de Mac haalt daar elke paar
seconden de cijfers op en zet ze in het dashboard. Stoppen: Ctrl+C. Alleen standaard-Python nodig.
Werkt op Linux (de server) en, minder precies, op een Mac (voor een test op de eigen computer).
"""

import argparse
import json
import os
import platform
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LINUX = platform.system() == "Linux"
STAP = 2.0  # seconden tussen metingen

# Programmanamen samenvoegen tot herkenbare groepen
GROEPEN = {
    "gunicorn": "Django (gunicorn)",
    "python": "Django (python)",
    "python3": "Django (python)",
    "nginx": "nginx (bestanden/webserver)",
    "postgres": "database (Postgres)",
    "dockerd": "docker",
    "containerd": "docker",
    "containerd-shim": "docker",
    "containerd-shim-runc-v2": "docker",
}

laatste = {"tijd": None, "fout": "nog geen meting"}
slot = threading.Lock()


# ---------------------------------------------------------------- Linux (/proc)
def _cpu_totaal():
    with open("/proc/stat") as f:
        delen = [int(x) for x in f.readline().split()[1:]]
    idle = delen[3] + (delen[4] if len(delen) > 4 else 0)
    return sum(delen), idle


def _geheugen():
    info = {}
    with open("/proc/meminfo") as f:
        for regel in f:
            k, v = regel.split(":", 1)
            info[k] = int(v.split()[0]) * 1024
    totaal = info["MemTotal"]
    vrij = info.get("MemAvailable", info.get("MemFree", 0))
    return totaal - vrij, totaal


def _standaard_interface():
    try:
        with open("/proc/net/route") as f:
            for regel in f.readlines()[1:]:
                d = regel.split()
                if d[1] == "00000000":
                    return d[0]
    except OSError:
        pass
    return None


def _netwerk(iface):
    rx = tx = 0
    with open("/proc/net/dev") as f:
        for regel in f.readlines()[2:]:
            naam, rest = regel.split(":", 1)
            naam = naam.strip()
            if (iface and naam != iface) or (not iface and naam == "lo"):
                continue
            d = rest.split()
            rx += int(d[0])
            tx += int(d[8])
    return rx, tx


def _processen():
    """CPU-tijd (ticks) en geheugen per programmanaam."""
    uit = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/stat") as f:
                s = f.read()
            naam = s[s.index("(") + 1:s.rindex(")")]
            d = s[s.rindex(")") + 2:].split()
            ticks = int(d[11]) + int(d[12])
            rss = int(d[21]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, IndexError):
            continue
        if naam.startswith("gunicorn"):
            naam = "gunicorn"
        elif naam.startswith("postgres"):
            naam = "postgres"
        elif naam.startswith("nginx"):
            naam = "nginx"
        elif naam.startswith("python"):
            naam = "python"
        groep = GROEPEN.get(naam, naam)
        t, r = uit.get(groep, (0, 0))
        uit[groep] = (t + ticks, r + rss)
    return uit


def meet_linux():
    iface = _standaard_interface()
    hz = os.sysconf("SC_CLK_TCK")
    kernen = os.cpu_count() or 1
    vorige = (_cpu_totaal(), _netwerk(iface), _processen(), time.time())
    while True:
        time.sleep(STAP)
        try:
            nu = (_cpu_totaal(), _netwerk(iface), _processen(), time.time())
            (t0, i0), (rx0, tx0), p0, s0 = vorige
            (t1, i1), (rx1, tx1), p1, s1 = nu
            dt = max(s1 - s0, 0.001)
            cpu = 100.0 * (1 - (i1 - i0) / max(t1 - t0, 1))
            progs = []
            for groep, (ticks, rss) in p1.items():
                oud = p0.get(groep, (ticks, 0))[0]
                pct = 100.0 * (ticks - oud) / hz / dt / kernen
                progs.append({"naam": groep, "cpu": round(pct, 1), "geheugen_mb": round(rss / 1e6)})
            progs.sort(key=lambda p: (-p["cpu"], -p["geheugen_mb"]))
            gebruikt, totaal = _geheugen()
            with open("/proc/loadavg") as f:
                load = float(f.read().split()[0])
            zet({
                "cpu": round(cpu, 1),
                "kernen": kernen,
                "load": load,
                "geheugen_gebruikt_mb": round(gebruikt / 1e6),
                "geheugen_totaal_mb": round(totaal / 1e6),
                "net_in_mbit": round((rx1 - rx0) * 8 / dt / 1e6, 2),
                "net_uit_mbit": round((tx1 - tx0) * 8 / dt / 1e6, 2),
                "interface": iface or "alle",
                "programmas": progs[:6],
            })
            vorige = nu
        except Exception as e:  # meten mag nooit stoppen
            zet_fout(e)


# ---------------------------------------------------------------- macOS (voor een test op de Mac zelf)
def _sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout


def _mac_net(iface):
    rx = tx = 0
    for regel in _sh("netstat", "-ibn").splitlines()[1:]:
        d = regel.split()
        if len(d) >= 10 and d[0] == iface and d[2].startswith("<Link"):
            i = 1 if len(d) >= 11 else 0  # kolom 'Address' is soms leeg
            rx, tx = int(d[5 + i]), int(d[8 + i])
    return rx, tx


def meet_mac():
    iface = "lo0"
    for regel in _sh("route", "-n", "get", "default").splitlines():
        if "interface:" in regel:
            iface = regel.split()[-1]
    if os.environ.get("MONITOR_INTERFACE"):
        iface = os.environ["MONITOR_INTERFACE"]
    totaal = int(_sh("sysctl", "-n", "hw.memsize").strip())
    kernen = os.cpu_count() or 1
    vorige = (_mac_net(iface), time.time())
    while True:
        try:
            uit = _sh("top", "-l", "2", "-n", "0", "-s", "1")
            cpu = 0.0
            for regel in uit.splitlines():
                if regel.startswith("CPU usage"):
                    idle = float(regel.split(",")[-1].split("%")[0])
                    cpu = 100 - idle
            pagina = 16384
            vm = {}
            for regel in _sh("vm_stat").splitlines()[1:]:
                if ":" in regel:
                    k, v = regel.split(":", 1)
                    vm[k.strip()] = int(v.strip().rstrip("."))
            vrij = (vm.get("Pages free", 0) + vm.get("Pages inactive", 0) + vm.get("Pages speculative", 0)) * pagina
            progs = {}
            for regel in _sh("ps", "-Ao", "pcpu=,rss=,comm=").splitlines():
                d = regel.split(None, 2)
                if len(d) < 3:
                    continue
                naam = os.path.basename(d[2])
                naam = "gunicorn" if "gunicorn" in naam else ("python" if naam.startswith("python") else naam)
                groep = GROEPEN.get(naam, naam)
                c, r = progs.get(groep, (0.0, 0))
                progs[groep] = (c + float(d[0]) / kernen, r + int(d[1]) * 1024)
            lijst = [{"naam": n, "cpu": round(c, 1), "geheugen_mb": round(r / 1e6)} for n, (c, r) in progs.items()]
            lijst.sort(key=lambda p: (-p["cpu"], -p["geheugen_mb"]))
            nu = (_mac_net(iface), time.time())
            (rx0, tx0), s0 = vorige
            (rx1, tx1), s1 = nu
            dt = max(s1 - s0, 0.001)
            vorige = nu
            zet({
                "cpu": round(cpu, 1),
                "kernen": kernen,
                "load": float(_sh("sysctl", "-n", "vm.loadavg").split()[1]),
                "geheugen_gebruikt_mb": round((totaal - vrij) / 1e6),
                "geheugen_totaal_mb": round(totaal / 1e6),
                "net_in_mbit": round((rx1 - rx0) * 8 / dt / 1e6, 2),
                "net_uit_mbit": round((tx1 - tx0) * 8 / dt / 1e6, 2),
                "interface": iface,
                "programmas": lijst[:6],
            })
        except Exception as e:
            zet_fout(e)
            time.sleep(STAP)


# ---------------------------------------------------------------- meetpunt
def zet(meting):
    meting["tijd"] = time.time()
    meting["systeem"] = platform.node()
    with slot:
        laatste.clear()
        laatste.update(meting)
    if os.environ.get("MONITOR_STIL") != "1":
        print(
            f"{time.strftime('%H:%M:%S')}  CPU {meting['cpu']:5.1f}%  "
            f"geheugen {meting['geheugen_gebruikt_mb']:>6} / {meting['geheugen_totaal_mb']} MB  "
            f"netwerk uit {meting['net_uit_mbit']:7.1f} Mbit/s  in {meting['net_in_mbit']:6.1f} Mbit/s",
            flush=True,
        )


def zet_fout(e):
    with slot:
        laatste["fout"] = str(e)


class Meetpunt(BaseHTTPRequestHandler):
    def do_GET(self):
        with slot:
            body = json.dumps(laatste).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--poort", type=int, default=8766)
    a = p.parse_args()
    threading.Thread(target=meet_linux if LINUX else meet_mac, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", a.poort), Meetpunt)
    print(f"Servermeter draait op poort {a.poort}. Laat dit venster open tijdens de test. Stoppen: Ctrl+C.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nServermeter gestopt.")


if __name__ == "__main__":
    main()
