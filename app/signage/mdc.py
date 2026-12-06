"""Samsung MDC (Multiple Display Control) over het netwerk: aan, uit en herstarten.

Werkt met Samsung Smart Signage-schermen via TCP-poort 1515. Nieuwere schermen
gebruiken het 'beveiligde protocol': eerst TLS, dan een pincode (standaard 0000).
Oudere schermen praten zonder TLS; beide worden hier automatisch herkend.
"""
import socket
import ssl

PORT = 1515
TIMEOUT = 5
CMD_POWER = 0x11
POWER = {"uit": 0x00, "aan": 0x01, "herstart": 0x02}
BROADCAST_ID = 0xFE  # "alle schermen": werkt altijd, maar het scherm stuurt geen antwoord


class MDCError(Exception):
    pass


def _packet(cmd, display_id, data):
    body = bytes([cmd, display_id, len(data), *data])
    return bytes([0xAA]) + body + bytes([sum(body) & 0xFF])


def _connect(ip, pin):
    try:
        sock = socket.create_connection((ip, PORT), timeout=TIMEOUT)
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
    sock.settimeout(TIMEOUT)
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
