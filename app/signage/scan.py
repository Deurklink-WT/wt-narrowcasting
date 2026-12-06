"""Het netwerk afzoeken naar Samsung-schermen (MDC-poort 1515 open)."""
import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings

from . import mdc

MAX_HOSTS = 1024


class ScanError(Exception):
    pass


def default_subnet():
    return getattr(settings, "SCAN_SUBNET", "10.0.1.0/24")


def hosts(subnet):
    try:
        net = ipaddress.ip_network((subnet or "").strip(), strict=False)
    except ValueError as exc:
        raise ScanError("Dit is geen geldig netwerk. Schrijf het zo: 10.0.1.0/24") from exc
    if net.version != 4:
        raise ScanError("Alleen IPv4-netwerken worden ondersteund.")
    if net.num_addresses > MAX_HOSTS + 2:
        raise ScanError(f"Dit netwerk is te groot om te doorzoeken (maximaal {MAX_HOSTS} adressen, bijv. /22).")
    return [str(h) for h in (net.hosts() if net.num_addresses > 2 else net)]


def _hostname(ip):
    try:
        return socket.gethostbyaddr(ip)[0]
    except OSError:
        return ""


def _check(ip):
    kind = mdc.probe(ip)
    if not kind:
        return None
    return {"ip": ip, "mdc": kind, "hostname": _hostname(ip)}


def scan(subnet, pin="0000", with_info=True):
    """Geeft een lijst gevonden apparaten terug, gesorteerd op IP."""
    ips = hosts(subnet)
    with ThreadPoolExecutor(max_workers=128) as pool:
        found = [r for r in pool.map(_check, ips) if r]
    if with_info and found:
        with ThreadPoolExecutor(max_workers=16) as pool:
            for dev, info in zip(found, pool.map(lambda d: mdc.info(d["ip"], pin), found)):
                dev.update({"model": info.get("model", ""), "serie": info.get("serie", ""),
                            "mdc_id": info.get("id"), "info_fout": info.get("fout", "")})
    return sorted(found, key=lambda d: ipaddress.ip_address(d["ip"]))
