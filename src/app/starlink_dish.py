"""Read the Starlink dish on the drone: state, latency, loss, obstructions, alerts and
the last minutes of history, to tell the pilot why the link dropped.

The dish answers on its own network (192.168.100.1) next to the camera, so the
station reaches it through the SSH connection to the camera (a forwarded TCP
channel) and speaks gRPC-Web over plain HTTP. No extra libraries: the few
protobuf messages needed are encoded and decoded here. Field numbers follow the
public SpaceX.API.Device protos (device.proto, dish.proto).
"""

from __future__ import annotations

import math
import struct

DISH_HOST = "192.168.100.1"
GRPC_WEB_PORT = 9201
PATH = "/SpaceX.API.Device.Device/Handle"

# Request oneof → Response oneof
GET_STATUS, DISH_GET_STATUS = 1004, 2004
GET_HISTORY, DISH_GET_HISTORY = 1007, 2006
# The dish's own position. Since May 2026 Starlink no longer answers it over the local API; the
# station keeps asking now and then, so the map gets it again by itself if Starlink brings it back.
GET_LOCATION, GET_LOCATION_ANSWERS = 1017, (1017, 2017)
# The sky map: which parts of the sky the dish sees clearly and which are blocked.
GET_OBSTRUCTION_MAP = DISH_GET_OBSTRUCTION_MAP = 2008

STATE_TEXT = {0: "стан невідомий", 1: "на зв’язку", 2: "шукає супутник", 3: "завантажується"}
SOFTWARE_UPDATE_TEXT = {
    0: "стан невідомий",
    1: "немає оновлення",
    2: "завантажується",
    3: "перевіряється",
    4: "записується",
    5: "перевірка після запису",
    6: "потрібне перезавантаження",
    7: "вимкнено",
    8: "помилка оновлення",
}
ALERT_TEXT = {
    1: "двигуни антени заблоковані",
    2: "антена вимкнулась від перегріву",
    3: "антена перегріта, швидкість знижена",
    4: "антена в незвичному місці",
    5: "антена нахилена",
    6: "повільне підключення кабелю",
}
# The flight bar's one line (owner 2026-12-09: «скороти опис, тільки конкретика»): «Starlink: <це>» ≤ 26 characters.
ALERT_SHORT = {
    1: "двигуни стоять",
    2: "перегрілась",
    3: "гаряча, повільно",
    4: "незвичне місце",
    5: "нахилена",
    6: "повільний кабель",
}


# --- protobuf wire format (only what the dish needs) ----------------------------
def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def request(field: int) -> bytes:
    """A Request with one empty sub-request (get_status, get_history, …)."""
    return _varint(field << 3 | 2) + _varint(0)


def decode(data: bytes) -> dict[int, list]:
    """Fields of one message: number → list of raw values (int, bytes or float bits)."""
    fields: dict[int, list] = {}
    i = 0
    while i < len(data):
        key, i = _read_varint(data, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _read_varint(data, i)
        elif wire == 1:
            value, i = data[i : i + 8], i + 8
        elif wire == 2:
            length, i = _read_varint(data, i)
            value, i = data[i : i + length], i + length
        elif wire == 5:
            value, i = data[i : i + 4], i + 4
        else:
            raise ValueError("unsupported wire type")
        fields.setdefault(number, []).append(value)
    return fields


def _read_varint(data: bytes, i: int):
    shift = result = 0
    while True:
        if i >= len(data):
            raise ValueError("truncated")
        byte = data[i]
        i += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, i
        shift += 7


def _float(fields, number, default=None):
    raw = fields.get(number)
    if not raw or not isinstance(raw[-1], bytes) or len(raw[-1]) != 4:
        return default
    return struct.unpack("<f", raw[-1])[0]


def _double(fields, number, default=None):
    raw = fields.get(number)
    if not raw or not isinstance(raw[-1], bytes) or len(raw[-1]) != 8:
        return default
    return struct.unpack("<d", raw[-1])[0]


def _int(fields, number, default=0):
    """A varint field as protobuf's int64/int32 reads it: a negative number comes as 10 bytes ≥ 2**63."""
    raw = fields.get(number)
    if not raw or not isinstance(raw[-1], int):
        return default
    value = raw[-1] & 0xFFFFFFFFFFFFFFFF
    return value - (1 << 64) if value >= 1 << 63 else value


def _floats(fields, number) -> list[float]:
    """Repeated float: packed (one bytes value) or not."""
    out = []
    for raw in fields.get(number, []):
        if isinstance(raw, bytes):
            out.extend(struct.unpack(f"<{len(raw) // 4}f", raw[: len(raw) // 4 * 4]))
    return out


def _bools(fields, number) -> list[bool]:
    out = []
    for raw in fields.get(number, []):
        if isinstance(raw, int):
            out.append(bool(raw))
        elif isinstance(raw, bytes):
            i = 0
            while i < len(raw):
                value, i = _read_varint(raw, i)
                out.append(bool(value))
    return out


def _message(fields, number) -> dict:
    raw = fields.get(number)
    return decode(raw[-1]) if raw and isinstance(raw[-1], bytes) else {}


# --- gRPC-Web framing ------------------------------------------------------------
def frame(message: bytes) -> bytes:
    return b"\x00" + struct.pack(">I", len(message)) + message


def unframe(body: bytes) -> bytes:
    """The first data frame of a gRPC-Web response body."""
    i = 0
    while i + 5 <= len(body):
        flag, length = body[i], struct.unpack(">I", body[i + 1 : i + 5])[0]
        payload = body[i + 5 : i + 5 + length]
        if not flag & 0x80:
            return payload
        i += 5 + length
    raise ValueError("no data frame")


def http_request(message: bytes) -> bytes:
    body = frame(message)
    head = (
        f"POST {PATH} HTTP/1.1\r\nHost: {DISH_HOST}:{GRPC_WEB_PORT}\r\n"
        "Content-Type: application/grpc-web+proto\r\nX-Grpc-Web: 1\r\nAccept: application/grpc-web+proto\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    )
    return head.encode("ascii") + body


def http_body(raw: bytes) -> bytes:
    head, _, body = raw.partition(b"\r\n\r\n")
    status = head.split(b"\r\n", 1)[0]
    if b" 200 " not in status + b" ":
        raise ValueError("dish refused")
    if b"transfer-encoding: chunked" in head.lower():
        out, i = bytearray(), 0
        while True:
            end = body.index(b"\r\n", i)
            size = int(body[i:end].split(b";")[0], 16)
            if size == 0:
                return bytes(out)
            out += body[end + 2 : end + 2 + size]
            i = end + 2 + size + 2
    return body


def call(open_channel, field: int, answer: int, timeout=4.0) -> dict:
    """Ask the dish through a channel opened to it; the decoded answer message."""
    channel = open_channel(DISH_HOST, GRPC_WEB_PORT)
    try:
        channel.settimeout(timeout)
        channel.sendall(http_request(request(field)))
        raw = bytearray()
        while True:
            chunk = channel.recv(65536)
            if not chunk:
                break
            raw += chunk
    finally:
        channel.close()
    response = decode(unframe(http_body(bytes(raw))))
    return _message(response, answer)


def location(response_fields: dict) -> dict | None:
    """{lat, lon, alt} from a get_location answer, or None when the dish gives none."""
    for answer in GET_LOCATION_ANSWERS:
        message = _message(response_fields, answer)
        lla = _message(message, 1)
        lat, lon, alt = _double(lla, 1), _double(lla, 2), _double(lla, 3)
        if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon):
            out = {"lat": lat, "lon": lon, "alt": alt}
            sigma = _double(message, 4)
            if sigma is not None and sigma >= 0:
                out["sigmaM"] = sigma
            return out
    return None


def ask_location(open_channel, timeout=4.0) -> dict | None:
    """Ask the dish where it is; None when it does not say (refused or not supported)."""
    channel = open_channel(DISH_HOST, GRPC_WEB_PORT)
    try:
        channel.settimeout(timeout)
        channel.sendall(http_request(request(GET_LOCATION)))
        raw = bytearray()
        while True:
            chunk = channel.recv(65536)
            if not chunk:
                break
            raw += chunk
    finally:
        channel.close()
    return location(decode(unframe(http_body(bytes(raw)))))


# --- what the pilot needs --------------------------------------------------------
def _present_float(fields, number):
    """A float the dish sent, rounded; None when it did not send it (shown as «—»)."""
    value = _float(fields, number)
    return None if value is None else round(value, 1)


def _azimuth(north, east):
    return round(math.degrees(math.atan2(east, north)) % 360, 1)


def dish_attitude(w: float, x: float, y: float, z: float) -> dict | None:
    """The dish's attitude from its NED quaternion (ned2dish_quaternion).

    The public protos do not say which way the quaternion turns, so both readings of the dish's heading
    are given: ``yawDeg`` (the quaternion as the dish's attitude in NED) and ``yawAltDeg`` (as its
    inverse); the station keeps the one that follows the drone's flight (starlink_mount). The heading is
    that of the dish's x axis, or of its y axis less 90° when x points nearly straight up or down (a dish
    lying flat), so it stays defined however the dish is mounted. Pitch and roll as the usual
    aerospace angles of the first reading.
    """
    norm = math.sqrt(w * w + x * x + y * y + z * z)
    if not math.isfinite(norm) or norm < 0.5:
        return None
    w, x, y, z = w / norm, x / norm, y / norm, z / norm

    def heading(ax, ay):
        # ax / ay: the dish's x / y axis in NED (north, east, down)
        if abs(ax[2]) < 0.9:
            return _azimuth(ax[0], ax[1])
        return round((_azimuth(ay[0], ay[1]) - 90) % 360, 1)

    cols_x = (1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y))
    cols_y = (2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x))
    rows_x = (1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y))
    rows_y = (2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x)))))
    roll = math.degrees(math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)))
    return {
        "yawDeg": heading(cols_x, cols_y),
        "yawAltDeg": heading(rows_x, rows_y),
        "pitchDeg": round(pitch, 1),
        "rollDeg": round(roll, 1),
    }


ATTITUDE_TEXT = {0: "скидається", 1: "уточнює", 2: "впевнена", 3: "збій", 4: "недійсне"}


def status(message: dict) -> dict:
    gps = _message(message, 1015) if message.get(1015) else None
    alignment = _message(message, 1027)
    quaternion = _message(message, 1049) if message.get(1049) else None
    attitude = None
    if quaternion is not None:
        attitude = dish_attitude(*(_float(quaternion, n, 0.0) for n in (1, 2, 3, 4)))
    attitude_state = _int(alignment, 6, -1) if alignment else -1
    obstruction = _message(message, 1004)
    alerts = _message(message, 1005)
    device = _message(message, 2)
    info = _message(message, 1)
    update = _message(message, 1026)
    update_state = _int(update, 1, _int(message, 1021, 0))
    progress = max(0.0, min(1.0, _float(update, 2, 0.0)))
    requires_reboot = bool(_int(update, 3, 0)) or bool(_int(message, 1030, 0)) or update_state == 6
    return {
        "softwareUpdateState": update_state,
        "softwareUpdateText": SOFTWARE_UPDATE_TEXT.get(update_state, "стан невідомий"),
        "softwareUpdateProgress": round(progress * 100),
        "updateRequiresReboot": requires_reboot,
        "rebootScheduledUtc": _int(update, 4, 0),
        "secondsUntilRebootPossible": _int(message, 1031, 0),
        "state": _int(message, 1006, 0),
        "stateText": STATE_TEXT.get(_int(message, 1006, 0), "стан невідомий"),
        "latencyMs": round(_float(message, 1009, 0.0)),
        "dropPct": round(100 * _float(message, 1003, 0.0), 1),
        "downMbps": round(_float(message, 1007, 0.0) / 1e6, 1),
        "upMbps": round(_float(message, 1008, 0.0) / 1e6, 1),
        "obstructedPct": round(100 * _float(obstruction, 1, 0.0), 1),
        "currentlyObstructed": bool(_int(obstruction, 5, 0)),
        "alerts": [ALERT_TEXT[n] for n in sorted(ALERT_TEXT) if _int(alerts, n, 0)],
        "alertsShort": [ALERT_SHORT[n] for n in sorted(ALERT_TEXT) if _int(alerts, n, 0)],
        "uptimeS": _int(device, 1, 0),
        "software": (info.get(3) or [b""])[-1].decode("utf-8", "replace") if info.get(3) else "",
        # Signal: whether the dish hears the satellites above the noise, and whether it is low for long.
        "snrAboveNoise": bool(_int(message, 1018, 0)),
        "snrPersistentlyLow": bool(_int(message, 1022, 0)),
        # The dish's own GPS (None: the dish did not report it).
        "gpsValid": None if gps is None else bool(_int(gps, 1, 0)),
        "gpsSats": None if gps is None else _int(gps, 2, 0),
        # Where the dish looks (degrees; None when not reported; newer firmware moved them to alignment).
        "azimuthDeg": _present_float(message, 1011) if message.get(1011) else _present_float(alignment, 4),
        "elevationDeg": _present_float(message, 1012) if message.get(1012) else _present_float(alignment, 5),
        "tiltDeg": _present_float(alignment, 3),
        # The dish's own attitude (newer firmware): heading both ways, pitch, roll, and how sure it is.
        "dishYawDeg": attitude["yawDeg"] if attitude else None,
        "dishYawAltDeg": attitude["yawAltDeg"] if attitude else None,
        "dishPitchDeg": attitude["pitchDeg"] if attitude else None,
        "dishRollDeg": attitude["rollDeg"] if attitude else None,
        "attitudeConverged": None if attitude_state < 0 else attitude_state == 2,
        "attitudeText": ATTITUDE_TEXT.get(attitude_state, "") if attitude_state >= 0 else "",
        "attitudeUncertaintyDeg": _present_float(alignment, 7),
        "ethSpeedMbps": _int(message, 1016, 0) or None,
    }


def obstruction_map(message: dict) -> dict:
    """The sky above the dish as a square grid (the zenith in the middle, the horizon at the circle's edge).

    Each cell: -1 the dish has not looked there yet, else 0…1 how well it hears the satellites there
    (low = something blocks the sky). Empty when the dish sends no map.
    """
    rows, cols = _int(message, 1, 0), _int(message, 2, 0)
    snr = _floats(message, 3)
    if rows <= 0 or cols <= 0 or rows * cols > 256 * 256 or len(snr) < rows * cols:
        return {}
    cells = [-1.0 if not (v == v) or v < 0 else round(min(1.0, v), 2) for v in snr[: rows * cols]]
    # 1: north is up (the Earth's frame); 2: the dish's own frame; 0 or absent: not said.
    return {"rows": rows, "cols": cols, "snr": cells, "frame": _int(message, 6, 0)}


def history(message: dict) -> dict:
    """The dish keeps per-second rings; ``current`` is the total count written."""
    return {
        "current": _int(message, 1, 0),
        "drop": _floats(message, 1001),
        "latency": _floats(message, 1002),
        "down": _floats(message, 1003),
        "up": _floats(message, 1004),
        "obstructed": _bools(message, 1007),
        "scheduled": _bools(message, 1006),
    }


def last_seconds(ring: list, current: int, seconds: int) -> list:
    """The newest ``seconds`` values of a ring buffer, oldest first."""
    size = len(ring)
    if not size:
        return []
    seconds = min(seconds, size, current)
    return [ring[(current - seconds + k) % size] for k in range(seconds)]


def quality(hist: dict, seconds: int = 300, step: int = 5) -> dict:
    """The dish's link quality from its own per-second history (owner, 2026-12-03).

    A second's quality is 100 − its ping loss in %, 0 when the sky was blocked. ``pct`` is the last minute's
    average (the flight bar), ``series`` the last ``seconds`` in ``step``-second points, oldest first:
    {q, drop, ms, blocked}; ``downMbps``/``upMbps`` the average traffic and ``mb`` the megabytes moved."""
    current = hist.get("current", 0)
    drop = last_seconds(hist.get("drop", []), current, seconds)
    if not drop:
        return {}
    n = len(drop)

    def ring(name, default):
        values = last_seconds(hist.get(name, []), current, seconds)
        return values if len(values) == n else [default] * n

    blocked = ring("obstructed", False)
    latency = ring("latency", 0.0)
    down, up = ring("down", 0.0), ring("up", 0.0)
    per_second = [0.0 if b else max(0.0, 100.0 * (1.0 - min(1.0, d))) for d, b in zip(drop, blocked)]
    series = []
    for start in range(0, n, step):
        q = per_second[start : start + step]
        ms = [v for v in latency[start : start + step] if v and v == v]
        series.append(
            {
                "q": round(sum(q) / len(q)),
                "drop": round(100 * max(drop[start : start + step]), 1),
                "ms": round(sum(ms) / len(ms)) if ms else 0,
                "blocked": any(blocked[start : start + step]),
            }
        )
    last = per_second[-60:]
    return {
        "pct": round(sum(last) / len(last)),
        "series": series,
        "downMbps": round(sum(down) / n / 1e6, 2),
        "upMbps": round(sum(up) / n / 1e6, 2),
        "mb": round((sum(down) + sum(up)) / 8 / 1e6, 1),
    }


def warning(status: dict) -> str:
    """A problem the dish reports while the video still plays (for the link doctor)."""
    if status.get("currentlyObstructed"):
        return "Starlink: перешкода в небі зараз"
    alerts = status.get("alerts") or []
    return f"Starlink: {alerts[0]}" if alerts else ""


def outage_cause(hist: dict, seconds: int) -> str:
    """Why the link dropped during the last ``seconds``, from the dish's own history."""
    seconds = max(1, int(seconds))
    obstructed = last_seconds(hist.get("obstructed", []), hist.get("current", 0), seconds)
    scheduled = last_seconds(hist.get("scheduled", []), hist.get("current", 0), seconds)
    drop = last_seconds(hist.get("drop", []), hist.get("current", 0), seconds)
    if any(obstructed):
        return "перешкода в небі (дерева, будівлі, корпус дрона)"
    if scheduled and not all(scheduled):
        return "немає супутника в розкладі Starlink"
    if drop and max(drop) >= 1.0:
        return "Starlink втратив зв’язок із мережею"
    if drop:
        return "Starlink працював — причина між Starlink і ПК (інтернет, WireGuard)"
    return ""
