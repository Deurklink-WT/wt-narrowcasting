"""Samsung MDC (Multiple Display Control) over het netwerk: aan, uit, herstarten en helderheid.

Werkt met Samsung Smart Signage-schermen via TCP-poort 1515. Nieuwere schermen
gebruiken het 'beveiligde protocol': eerst TLS, dan een pincode (standaard 0000).
Oudere schermen praten zonder TLS; beide worden hier automatisch herkend.
"""
import socket
import ssl

PORT = 1515
TIMEOUT = 5
CMD_POWER = 0x11
CMD_BRIGHTNESS = 0x25
POWER = {"uit": 0x00, "aan": 0x01, "herstart": 0x02}
BROADCAST_ID = 0xFE  # "alle schermen": werkt altijd, maar het scherm stuurt geen antwoord


class MDCError(Exception):
    pass


def _packet(cmd, display_id, data):
    body = bytes([cmd, display_id, len(data), *data])
    return bytes([0xAA]) + body + bytes([sum(body) & 0xFF])


def _connect(ip, pin, timeout=None):
    timeout = timeout or TIMEOUT
    try:
        sock = socket.create_connection((ip, PORT), timeout=timeout)
    except OSError as exc:
        raise MDCError(
            f"Geen verbinding met {ip}:{PORT}. Staat het scherm in het netwerk en staat MDC (en 'netwerk stand-by') aan?"
        ) from exc
    # Beveiligd protocol? Dan stuurt het scherm meteen 'MDCSTART<<TLS>>'.
    sock.settimeout(1.5)
    try:
        hello = sock.recv(15)
    except socket.timeout:
        hello = b""
    sock.settimeout(timeout)
    if hello != b"MDCSTART<<TLS>>":
        return sock
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
    try:
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    except ssl.SSLError:
        pass
    try:
        tls = ctx.wrap_socket(sock)
        tls.sendall(str(pin or "0000").rjust(4, "0").encode())
        answer = tls.recv(15)
    except (OSError, ssl.SSLError) as exc:
        sock.close()
        raise MDCError(f"Beveiligde verbinding met {ip} mislukt: {exc}") from exc
    if answer != b"MDCAUTH<<PASS>>":
        tls.close()
        raise MDCError(f"Het scherm {ip} weigert de pincode. Controleer de MDC-pincode bij dit scherm.")
    return tls


def _read_ack(conn, cmd):
    """Antwoord: AA FF id len 'A'/'N' cmd data... checksum."""
    data = b""
    while len(data) < 4:
        chunk = conn.recv(64)
        if not chunk:
            break
        data += chunk
    if len(data) < 4 or data[0] != 0xAA:
        raise MDCError("Onverwacht antwoord van het scherm.")
    length = data[3]
    while len(data) < 4 + length + 1:
        chunk = conn.recv(64)
        if not chunk:
            break
        data += chunk
    if length >= 2 and data[5] == cmd and data[4] == ord("N"):
        raise MDCError("Het scherm weigert dit commando.")


def _exchange(conn, cmd, display_id, data):
    """Stuur een commando en geef de antwoordbytes na het commando-nummer terug."""
    conn.sendall(_packet(cmd, display_id, data))
    buf = b""
    while len(buf) < 4 or len(buf) < 4 + buf[3] + 1:
        chunk = conn.recv(64)
        if not chunk:
            break
        buf += chunk
    if len(buf) < 6 or buf[0] != 0xAA:
        raise MDCError("Onverwacht antwoord van het scherm.")
    payload = buf[4 : 4 + buf[3]]
    if payload[:1] == b"N":
        raise MDCError("Het scherm weigert dit commando.")
    if payload[:1] != b"A" or len(payload) < 2 or payload[1] != cmd:
        raise MDCError("Onverwacht antwoord van het scherm.")
    return payload[2:]


def brightness(ip, value=None, pin="0000", display_id=None, timeout=None):
    """Lees of zet de helderheid (0–100). Zonder value wordt de huidige stand teruggegeven."""
    if not ip:
        raise MDCError("Bij dit scherm is nog geen vast IP-adres ingevuld.")
    # Zonder MDC-nummer eerst ID 0 (dan krijgen we een bevestiging); antwoordt het scherm niet,
    # dan alsnog naar 'alle schermen' sturen.
    zonder_id = display_id in (None, "")
    target = 0 if zonder_id else int(display_id)
    data = []
    if value is not None:
        value = int(value)
        if not 0 <= value <= 100:
            raise MDCError("Helderheid moet tussen 0 en 100 liggen.")
        data = [value]
    conn = _connect(ip, pin, timeout)
    try:
        try:
            result = _exchange(conn, CMD_BRIGHTNESS, target, data)
        except socket.timeout as exc:
            if zonder_id and value is not None:
                conn.close()
                conn = _connect(ip, pin)
                conn.sendall(_packet(CMD_BRIGHTNESS, BROADCAST_ID, data))
                return value
            raise MDCError("Het scherm gaf geen antwoord. Klopt het MDC-nummer (ID)?") from exc
        if not result:
            raise MDCError("Het scherm gaf geen helderheid terug.")
        return result[0]
    except OSError as exc:
        raise MDCError(f"Versturen naar {ip} mislukt: {exc}") from exc
    finally:
        conn.close()


def power(ip, action, pin="0000", display_id=None):
    """Zet een scherm aan, uit of herstart het. Gooit MDCError bij problemen."""
    if not ip:
        raise MDCError("Bij dit scherm is nog geen vast IP-adres ingevuld.")
    if action not in POWER:
        raise MDCError(f"Onbekende actie: {action}")
    target = BROADCAST_ID if display_id in (None, "") else int(display_id)
    conn = _connect(ip, pin)
    try:
        conn.sendall(_packet(CMD_POWER, target, [POWER[action]]))
        if target != BROADCAST_ID:
            try:
                _read_ack(conn, CMD_POWER)
            except socket.timeout as exc:
                raise MDCError("Het scherm gaf geen antwoord. Klopt het MDC-nummer (ID)?") from exc
    except OSError as exc:
        raise MDCError(f"Versturen naar {ip} mislukt: {exc}") from exc
    finally:
        conn.close()


CMD_SERIAL = 0x0B
CMD_MODEL_NAME = 0x8A


def probe(ip, timeout=0.6):
    """Snelle check: luistert er iets op MDC-poort 1515? Geeft None, 'beveiligd' of 'open' terug."""
    try:
        sock = socket.create_connection((ip, PORT), timeout=timeout)
    except OSError:
        return None
    try:
        sock.settimeout(1.0)
        try:
            hello = sock.recv(15)
        except socket.timeout:
            hello = b""
        return "beveiligd" if hello == b"MDCSTART<<TLS>>" else "open"
    finally:
        sock.close()


def _query(conn, cmd, display_id):
    conn.sendall(_packet(cmd, display_id, []))
    data = b""
    conn.settimeout(1.5)
    while len(data) < 4 or len(data) < 4 + data[3] + 1:
        chunk = conn.recv(128)
        if not chunk:
            break
        data += chunk
    if len(data) < 7 or data[0] != 0xAA or data[4] != ord("A"):
        raise MDCError("geen antwoord")
    return data[6 : 4 + data[3]].split(b"\0")[0].decode("ascii", "replace").strip()


def info(ip, pin="0000"):
    """Model en serienummer opvragen (best effort). Probeert ID 0 en 1."""
    result = {}
    for display_id in (0, 1):
        try:
            conn = _connect(ip, pin)
        except MDCError as exc:
            return {"fout": str(exc)}
        try:
            result["model"] = _query(conn, CMD_MODEL_NAME, display_id)
            try:
                result["serie"] = _query(conn, CMD_SERIAL, display_id)
            except (MDCError, OSError):
                pass
            result["id"] = display_id
            return result
        except (MDCError, OSError):
            continue
        finally:
            conn.close()
    return {"fout": "Scherm antwoordt niet op MDC-vragen (ander ID?)."}
