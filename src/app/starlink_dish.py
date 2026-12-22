"""Read a Starlink dish: state, latency, loss, obstructions, alerts, its outages and power, its self-test and
settings, and the clients of a Starlink router, to tell the pilot why the link dropped.

The dish answers on its own network (192.168.100.1). The one on the drone is reached through the SSH connection
to the camera (a forwarded TCP channel), the one next to the PC straight from the PC (it answers there in bypass
mode too). It speaks gRPC-Web over plain HTTP. No extra libraries: the few protobuf messages needed are encoded and
decoded here. Field numbers follow the dish's own protos (its gRPC reflection, api_version 45, firmware 2026.11).

Reading requests are sent by the station by itself. The few commands (reboot, «тиша в ефірі», settings, speed test,
ping, …) are encoded here too but are sent only when the pilot presses their button in the Starlink window
(starlink_control). One exception: «location on the local network» on the drone's dish is allowed by the station
itself (starlink_runtime), since without GPS the dish's position is the drone's.
"""

from __future__ import annotations

import math
import time
import struct

DISH_HOST = "192.168.100.1"
GRPC_WEB_PORT = 9201
# A Starlink router (Gen 3, the Mini's built-in one) answers the same API on its own address.
ROUTER_HOST = "192.168.1.1"
ROUTER_GRPC_WEB_PORT = 9001
PATH = "/SpaceX.API.Device.Device/Handle"

# Request oneof → Response oneof
GET_STATUS, DISH_GET_STATUS = 1004, 2004
GET_HISTORY, DISH_GET_HISTORY = 1007, 2006
# The dish's own position (firmware 2026.11 gives it again, ±0.3 m; between May and November 2026 it did not):
# asked now and then, a backup GPS for the map.
GET_LOCATION, GET_LOCATION_ANSWERS = 1017, (1017, 2017)
GET_DEVICE_INFO, DEVICE_INFO_ANSWER = 1008, 1004
GET_DIAGNOSTICS, DISH_GET_DIAGNOSTICS = 6000, 6001
WIFI_GET_CLIENTS = 3002
# Commands (Request oneof → Response oneof), sent only by a button the pilot pressed (starlink_control).
REBOOT, REBOOT_ANSWER = 1001, 1001
SET_CONFIG, SET_CONFIG_ANSWER = 2010, 2010
CLEAR_OBSTRUCTION_MAP, CLEAR_OBSTRUCTION_MAP_ANSWER = 2017, 2015
INHIBIT_GPS, INHIBIT_GPS_ANSWER = 2014, 2013
INHIBIT_RF, INHIBIT_RF_ANSWER = 2026, 2026
START_SPEEDTEST, START_SPEEDTEST_ANSWER = 1027, 1027
GET_SPEEDTEST_STATUS, SPEEDTEST_STATUS_ANSWER = 1028, 1028
PING_HOST, PING_HOST_ANSWER = 1016, 1016
SNOW_MELT_MODES = {"auto": 0, "on": 1, "off": 2}  # DishConfig.SnowMeltMode
# The sky map: which parts of the sky the dish sees clearly and which are blocked.
GET_OBSTRUCTION_MAP = DISH_GET_OBSTRUCTION_MAP = 2008

STATE_TEXT = {
    0: "стан невідомий",
    1: "на зв’язку",
    2: "шукає супутник",
    3: "завантажується",
    4: "обрив",
    5: "немає обслуговування",
}
# Firmware 2026.11 dropped the state field (1006 is reserved now): the state is told from what the dish still sends.
# DishOutage.Cause → what the pilot reads.
OUTAGE_TEXT = {
    0: "невідома причина",
    1: "антена завантажується",
    2: "антена складена",
    3: "антена вимкнулась від перегріву",
    4: "немає супутника в розкладі",
    5: "немає супутників",
    6: "перешкода в небі",
    7: "немає прийому від супутника",
    8: "мережа Starlink не відповідає",
    9: "рухаються двигуни антени",
    10: "перевірка кабелю",
    11: "антена спить (енергозбереження)",
    13: "антена шукає небо",
    14: "передавач вимкнено («тиша в ефірі»)",
}
# The flight bar's few words (owner 2026-12-09: «Starlink: <це>» ≤ 26 characters).
OUTAGE_SHORT = {
    0: "обрив",
    2: "складена",
    3: "перегрів",
    6: "перешкода в небі",
    7: "немає прийому",
    8: "мережа мовчить",
    9: "рухаються двигуни",
    10: "тест кабелю",
    11: "спить",
    14: "тиша в ефірі",
}
OUTAGE_STATE = {1: 3, 4: 2, 5: 2, 13: 2}  # these causes are the old states; any other is «обрив: …»
DISABLEMENT_TEXT = {
    2: "немає активного акаунта",
    3: "задалеко від адреси обслуговування",
    4: "антена в океані",
    6: "країну заблоковано",
    7: "вичерпано трафік",
    8: "комірку вимкнено",
    10: "роумінг обмежено",
    11: "невідоме місце",
    12: "акаунт вимкнено",
    13: "застаріла прошивка",
    14: "надто швидкий рух для тарифу",
    15: "обмеження над авіацією",
    16: "заблокована зона",
    17: "поза домашнім регіоном",
}
RATE_LIMIT_TEXT = {
    2: "обмеження тарифу",
    3: "обмеження користувача",
    5: "перевищено трафік",
    6: "низька швидкість тарифу",
}
READY_PARTS = (2, 3, 4, 5, 6)  # DishReadyStates: scp, l1l2, xphy, aap, rf (cady is false on a working dish)
# Outage times in the dish's outage list are GPS time; its event log is Unix time.
GPS_UNIX_OFFSET_S = 315964800 - 18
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
    10: "блок живлення перегрітий, швидкість знижена",
    16: "слабкий струм двигунів",
    17: "сигнал слабший, ніж мав би бути",
    18: "кабель працює лише на 100 Мбіт/с",
    20: "вода в антені",
    21: "вода в роутері",
    22: "повільний порт роутера",
    23: "немає зв’язку по кабелю Ethernet",
}
# Facts, not problems: told in the Starlink window only.
NOTE_TEXT = {
    8: "чекає встановлення оновлення",
    9: "гріється (танення снігу)",
    11: "енергозбереження: антена простоює",
    19: "мапу неба скинуто",
}
# The flight bar's one line (owner 2026-12-09: «скороти опис, тільки конкретика»): «Starlink: <це>» ≤ 26 characters.
ALERT_SHORT = {
    1: "двигуни стоять",
    2: "перегрілась",
    3: "гаряча, повільно",
    4: "незвичне місце",
    5: "нахилена",
    6: "повільний кабель",
    10: "живлення гаряче",
    16: "слабкі двигуни",
    17: "сигнал слабший",
    18: "кабель 100 Мбіт",
    20: "вода в антені",
    21: "вода в роутері",
    22: "повільний порт",
    23: "немає кабелю",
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


def _field(number: int, value) -> bytes:
    """One protobuf field as protobuf itself writes it: a default value (0, False, "") is left out."""
    if isinstance(value, (bool, int)):
        value = int(value)
        return _varint(number << 3) + _varint(value & 0xFFFFFFFFFFFFFFFF) if value else b""
    if isinstance(value, str):
        value = value.encode("utf-8")
    return _varint(number << 3 | 2) + _varint(len(value)) + value if value else b""


def request_with(field: int, *parts: bytes) -> bytes:
    """A Request whose sub-request carries fields (``parts``, each from ``_field``)."""
    body = b"".join(parts)
    return _varint(field << 3 | 2) + _varint(len(body)) + body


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


def http_request(message: bytes, host: str = DISH_HOST, port: int = GRPC_WEB_PORT) -> bytes:
    body = frame(message)
    head = (
        f"POST {PATH} HTTP/1.1\r\nHost: {host}:{port}\r\n"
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


MAX_REPLY_BYTES = 4 * 1024 * 1024


def _read_reply(channel, timeout) -> bytearray:
    """Everything the dish answers, until it closes: at most MAX_REPLY_BYTES and about ``timeout`` seconds in total
    (a socket timeout alone restarts on every byte, so a dribbling or endless peer could hold the poller forever)."""
    deadline = time.monotonic() + max(float(timeout), 0.5) * 2
    raw = bytearray()
    while True:
        if time.monotonic() > deadline:
            raise TimeoutError("the dish's reply took too long")
        chunk = channel.recv(65536)
        if not chunk:
            return raw
        raw += chunk
        if len(raw) > MAX_REPLY_BYTES:
            raise ValueError("the dish's reply is too large")


def call(open_channel, field: int, answer: int, timeout=4.0, host=DISH_HOST, port=GRPC_WEB_PORT) -> dict:
    """Ask the dish (or a router: ``host``/``port``) through a channel opened to it; the decoded answer message."""
    channel = open_channel(host, port)
    try:
        channel.settimeout(timeout)
        channel.sendall(http_request(request(field), host, port))
        raw = _read_reply(channel, timeout)
    finally:
        channel.close()
    response = decode(unframe(http_body(bytes(raw))))
    return _message(response, answer)


class DishRefused(Exception):
    """The dish (or router) answered the command with a gRPC error."""

    def __init__(self, code: int, message: str = ""):
        super().__init__(f"grpc status {code}: {message}")
        self.code, self.message = code, message


# gRPC status codes → what the pilot reads.
REFUSAL_TEXT = {
    7: "антена не дозволяє цю команду без входу в акаунт Starlink",
    16: "антена не дозволяє цю команду без входу в акаунт Starlink",
    12: "ця антена такої команди не знає (інша прошивка)",
    9: "антена зараз не може це зробити",
    3: "антена не прийняла значення",
    14: "антена зараз не відповідає",
    4: "антена не відповіла вчасно",
}


def refusal_text(code: int) -> str:
    return REFUSAL_TEXT.get(code, f"антена відмовила (код {code})")


def _grpc_status_in(text: bytes):
    for line in text.replace(b"\r\n", b"\n").split(b"\n"):
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"grpc-status":
            try:
                code = int(value.strip())
            except ValueError:
                return None
            message = b""
            for other in text.replace(b"\r\n", b"\n").split(b"\n"):
                key, _, val = other.partition(b":")
                if key.strip().lower() == b"grpc-message":
                    message = val.strip()
            return code, message.decode("utf-8", "replace")
    return None


def reply(raw: bytes) -> dict:
    """The decoded Response of a gRPC-Web reply; DishRefused when the dish answered with an error (in the HTTP
    headers of a trailers-only reply, in the trailer frame, or in the Response's own status)."""
    head, _, _ = raw.partition(b"\r\n\r\n")
    found = _grpc_status_in(head.split(b"\r\n", 1)[1] if b"\r\n" in head else b"")
    if found and found[0] != 0:
        raise DishRefused(*found)
    body = http_body(raw)
    payload, i = None, 0
    while i + 5 <= len(body):
        flag, length = body[i], struct.unpack(">I", body[i + 1 : i + 5])[0]
        chunk = body[i + 5 : i + 5 + length]
        if flag & 0x80:
            found = _grpc_status_in(chunk)
            if found and found[0] != 0:
                raise DishRefused(*found)
        elif payload is None:
            payload = chunk
        i += 5 + length
    if payload is None:
        raise ValueError("no data frame")
    response = decode(payload)
    status_ = _message(response, 2)
    if status_ and _int(status_, 1, 0):
        raise DishRefused(_int(status_, 1, 0), _text(status_, 2))
    return response


def exchange(open_channel, message: bytes, answer: int, timeout=6.0, host=DISH_HOST, port=GRPC_WEB_PORT) -> dict:
    """Send one Request (already encoded) through a channel opened to the dish or router; the answer's message.

    A reboot may close the connection before it answers: that is an empty reply, given back as {} only for it
    (the caller knows which command it sent)."""
    channel = open_channel(host, port)
    try:
        channel.settimeout(timeout)
        channel.sendall(http_request(message, host, port))
        raw = _read_reply(channel, timeout)
    finally:
        channel.close()
    if not raw:
        raise ConnectionError("no reply")
    return _message(reply(bytes(raw)), answer)


def reboot_request() -> bytes:
    return request(REBOOT)


def set_config_request(**values) -> bytes:
    """dish_set_config with only the given settings (each with its «apply» flag): snow_melt ("auto"|"on"|"off"),
    update_deferral (bool), location_local (bool: the dish gives its position on the local network)."""
    parts = []
    if "location_local" in values:
        parts += [_field(2, 1 if values["location_local"] else 0), _field(1002, True)]
    if "snow_melt" in values:
        parts += [_field(1, SNOW_MELT_MODES[values["snow_melt"]]), _field(1001, True)]
    if "update_deferral" in values:
        parts += [_field(7, bool(values["update_deferral"])), _field(7001, True)]
    config_ = b"".join(parts)
    return request_with(SET_CONFIG, _varint(1 << 3 | 2) + _varint(len(config_)) + config_)


def clear_obstruction_map_request() -> bytes:
    return request(CLEAR_OBSTRUCTION_MAP)


def inhibit_gps_request(on: bool) -> bytes:
    return request_with(INHIBIT_GPS, _field(1, bool(on)))


def inhibit_rf_request(on: bool) -> bytes:
    return request_with(INHIBIT_RF, _field(1, bool(on)))


def start_speedtest_request(seconds: int = 0) -> bytes:
    return request_with(START_SPEEDTEST, _field(1, int(seconds)))


def speedtest_status_request() -> bytes:
    return request(GET_SPEEDTEST_STATUS)


def ping_host_request(address: str, size: int = 0) -> bytes:
    return request_with(PING_HOST, _field(3, address), _field(4, int(size)))


SPEEDTEST_ERROR_TEXT = {
    1: "невідома помилка",
    2: "немає дозволу",
    3: "сервер тесту не відповів",
    4: "без результату",
    5: "антена не в мережі",
}


def speedtest(answer: dict) -> dict:
    """GetSpeedtestStatusResponse → {running, id, downMbps, upMbps, error}."""
    status_ = _message(answer, 1)
    out = {"running": bool(_int(status_, 1, 0)), "id": _int(status_, 2, 0)}
    errors = []
    for key, number in (("upMbps", 1000), ("downMbps", 1001)):
        direction = _message(status_, number)
        values = [v for v in _floats(direction, 1) if v == v and v >= 0]
        out[key] = round(max(values), 1) if values else None
        err = _int(direction, 2, 0)
        if err and SPEEDTEST_ERROR_TEXT.get(err, "") not in errors:
            errors.append(SPEEDTEST_ERROR_TEXT.get(err, f"помилка {err}"))
    out["error"] = ", ".join(errors)
    return out


def ping_result(answer: dict) -> dict:
    """PingHostResponse → {latencyMs, dropPct} (None when the dish gave none)."""
    result = _message(answer, 1)
    latency, drop = _float(result, 2), _float(result, 1)
    return {
        "latencyMs": None if latency is None else round(latency, 1),
        # A router leaves the loss out when it is 0 (protobuf's default).
        "dropPct": None if latency is None else round(100 * (drop or 0.0), 1),
    }


def location(response_fields: dict) -> dict | None:
    """{lat, lon, alt, sigmaM?, source?} from a get_location answer, or None when the dish gives none."""
    for answer in GET_LOCATION_ANSWERS:
        message = _message(response_fields, answer)
        lla = _message(message, 1)
        lat, lon, alt = _double(lla, 1), _double(lla, 2), _double(lla, 3)
        if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat or lon):
            out = {"lat": lat, "lon": lon, "alt": alt}
            sigma = _double(message, 4)
            if sigma is not None and sigma >= 0:
                out["sigmaM"] = sigma
            source = _int(message, 3, 0)
            if source:
                out["source"] = source
            return out
    return None


# PositionSource of a get_location answer: the dish's own GPS, or the Starlink satellites.
POSITION_GPS, POSITION_STARLINK = (4, 8), 5
# A position this unsure (metres) is only «приблизна», whatever it comes from.
ROUGH_SIGMA_M = 30.0


def position_state(position: dict | None, status: dict) -> dict:
    """{word, level ok|warn, source} for «Позиція» (owner 2.1.31: the header said «немає» over real coordinates, as
    it showed the GPS fix). «немає» only without coordinates; the source says where they came from."""
    if not position or position.get("lat") is None:
        return {"word": "немає", "level": "warn", "source": ""}
    kind, sigma = position.get("source"), position.get("sigmaM")
    gps = kind in POSITION_GPS or (kind is None and status.get("gpsValid") is True)
    source = "GPS антени" if gps else ("супутники Starlink" if kind == POSITION_STARLINK else "антена, без GPS")
    if (sigma is not None and sigma > ROUGH_SIGMA_M) or (sigma is None and not gps and kind != POSITION_STARLINK):
        return {"word": "приблизна", "level": "warn", "source": source}
    word = "є" if gps else ("є · від Starlink" if kind == POSITION_STARLINK else "є · без GPS")
    return {"word": word, "level": "ok", "source": source}


def ask_location(open_channel, timeout=4.0) -> dict | None:
    """Ask the dish where it is; None when it does not say (refused or not supported)."""
    channel = open_channel(DISH_HOST, GRPC_WEB_PORT)
    try:
        channel.settimeout(timeout)
        channel.sendall(http_request(request(GET_LOCATION)))
        raw = _read_reply(channel, timeout)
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
        "rollDeg": round(_lean(roll), 1),
    }


def _lean(roll):
    """The dish's z axis comes out of its face (up), so a dish lying level reads a roll near ±180°: its lean."""
    return roll - math.copysign(180.0, roll) if abs(roll) > 90 else roll


def _bearing(value):
    """The dish says its azimuth in −180…180°: as a compass bearing."""
    return None if value is None else round(value % 360, 1)


ATTITUDE_TEXT = {0: "скидається", 1: "уточнює", 2: "впевнена", 3: "збій", 4: "недійсне"}


def _text(fields, number) -> str:
    raw = fields.get(number)
    return raw[-1].decode("utf-8", "replace") if raw and isinstance(raw[-1], bytes) else ""


def dish_state(message: dict) -> dict:
    """{state, stateText, outageCause (-1 none), outageText}.

    An older firmware sends the state itself (field 1006). Firmware 2026.11 does not: then a current outage (1014,
    present only while it lasts) tells its cause, a disabled service its reason, a dish whose radio parts are not
    ready yet is still starting, a dish whose every ping is lost is cut off, and any other dish is on the link."""
    outage = _message(message, 1014) if message.get(1014) else None
    cause = _int(outage, 1, 0) if outage is not None else -1
    out = {"outageCause": cause, "outageText": OUTAGE_TEXT.get(cause, OUTAGE_TEXT[0]) if cause >= 0 else ""}
    if message.get(1006):
        state = _int(message, 1006, 0)
        text = STATE_TEXT.get(state, STATE_TEXT[0])
        return {**out, "state": state, "stateText": text, "stateShort": text, "stateDerived": False}
    if outage is not None:
        state = OUTAGE_STATE.get(cause, 4)
        text = STATE_TEXT[state] if state != 4 else "обрив: " + out["outageText"]
        short = STATE_TEXT[state] if state != 4 else OUTAGE_SHORT.get(cause, OUTAGE_SHORT[0])
        return {**out, "state": state, "stateText": text, "stateShort": short, "stateDerived": True}
    disabled = _int(message, 1024, 0)
    if disabled not in (0, 1):
        text = STATE_TEXT[5] + ": " + DISABLEMENT_TEXT.get(disabled, "причину не сказано")
        return {**out, "state": 5, "stateText": text, "stateShort": STATE_TEXT[5], "stateDerived": True}
    ready = _message(message, 1019) if message.get(1019) else None
    if ready is not None and not all(_int(ready, n, 0) for n in READY_PARTS):
        return {**out, "state": 3, "stateText": STATE_TEXT[3], "stateShort": STATE_TEXT[3], "stateDerived": True}
    if message.get(1003) and _float(message, 1003, 0.0) >= 0.99:
        text = "обрив: " + OUTAGE_TEXT[8]
        out["outageText"] = OUTAGE_TEXT[8]
        return {**out, "state": 4, "stateText": text, "stateShort": OUTAGE_SHORT[8], "stateDerived": True}
    if ready is None and not message.get(1003) and not message.get(1009):
        # nothing to tell it from
        return {**out, "state": 0, "stateText": STATE_TEXT[0], "stateShort": STATE_TEXT[0], "stateDerived": True}
    return {**out, "state": 1, "stateText": STATE_TEXT[1], "stateShort": STATE_TEXT[1], "stateDerived": True}


def config(message: dict) -> dict:
    """The dish's own settings (DishConfig, sent inside its status), to show only."""
    if not message:
        return {}
    snow = {0: "авто", 1: "завжди", 2: "вимкнено"}.get(_int(message, 1, 0), "авто")
    start, length = _int(message, 4, 0), _int(message, 5, 0)
    return {
        "snowMelt": snow,
        "updateHour": _int(message, 9, 0),
        "updateDeferral": bool(_int(message, 7, 0)),
        "powerSave": bool(_int(message, 6, 0)),
        "powerSaveFrom": f"{start // 60 % 24:02d}:{start % 60:02d}",
        "powerSaveMinutes": length,
        "autoOffNoPower": bool(_int(message, 10, 0)),
        "autoOffNoPowerS": _int(message, 12, 0),
        "autoOffNoSats": bool(_int(message, 11, 0)),
        "autoOffNoSatsS": _int(message, 13, 0),
        "levelDish": bool(_int(message, 3, 0)),
        "locationLocal": _int(message, 2, 0) == 1,
    }


def device_info(info: dict) -> dict:
    """Model, firmware, boots (DeviceInfo). ``dishKey`` only tells two readings of one dish apart (never shown)."""
    import hashlib

    ident = _text(info, 1)
    return {
        "dishId": (ident[:4] + "…" + ident[-4:]) if len(ident) > 9 else ident,
        "hardware": _text(info, 2),
        "software": _text(info, 3),
        "country": _text(info, 4),
        "bootcount": _int(info, 8, 0),
        "dishKey": hashlib.sha256(ident.encode()).hexdigest()[:12] if ident else "",
    }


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
    limits = [RATE_LIMIT_TEXT[_int(message, n, 0)] for n in (1044, 1045) if _int(message, n, 0) in RATE_LIMIT_TEXT]
    return {
        **dish_state(message),
        **device_info(info),
        "softwareUpdateState": update_state,
        "softwareUpdateText": SOFTWARE_UPDATE_TEXT.get(update_state, "стан невідомий"),
        "softwareUpdateProgress": round(progress * 100),
        "updateRequiresReboot": requires_reboot,
        "rebootScheduledUtc": _int(update, 4, 0),
        "secondsUntilRebootPossible": _int(message, 1031, 0),
        "latencyMs": round(_float(message, 1009, 0.0)),
        "dropPct": round(100 * _float(message, 1003, 0.0), 1),
        "downMbps": round(_float(message, 1007, 0.0) / 1e6, 1),
        "upMbps": round(_float(message, 1008, 0.0) / 1e6, 1),
        "obstructedPct": round(100 * _float(obstruction, 1, 0.0), 1),
        "currentlyObstructed": bool(_int(obstruction, 5, 0)),
        "alerts": [ALERT_TEXT[n] for n in sorted(ALERT_TEXT) if _int(alerts, n, 0)],
        "alertsShort": [ALERT_SHORT[n] for n in sorted(ALERT_TEXT) if _int(alerts, n, 0)],
        "notes": [NOTE_TEXT[n] for n in sorted(NOTE_TEXT) if _int(alerts, n, 0)],
        "speedLimited": limits[0] if limits else "",
        "uptimeS": _int(device, 1, 0),
        "config": config(_message(message, 2000)),
        # Signal: whether the dish hears the satellites above the noise, and whether it is low for long.
        "snrAboveNoise": bool(_int(message, 1018, 0)),
        "snrPersistentlyLow": bool(_int(message, 1022, 0)),
        # The dish's own GPS (None: the dish did not report it).
        "gpsValid": None if gps is None else bool(_int(gps, 1, 0)),
        "gpsSats": None if gps is None else _int(gps, 2, 0),
        # «Не брати GPS» (M23) and «Тиша в ефірі» (M24) as the dish itself says them.
        "gpsInhibited": None if gps is None else bool(_int(gps, 4, 0)),
        "rfInhibited": message.get(1014) is not None and _int(_message(message, 1014), 1, 0) == 14,
        # Where the dish looks (degrees; None when not reported; newer firmware moved them to alignment).
        "azimuthDeg": _bearing(_present_float(message, 1011) if message.get(1011) else _present_float(alignment, 4)),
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


SELF_TEST_CODE_TEXT = {
    0: "причину не вказано",
    1: "запуск",
    2: "живлення процесора",
    3: "антенна решітка",
    4: "антенна решітка",
    5: "антенна решітка",
    6: "температура решітки",
    7: "температура решітки",
    8: "температура решітки",
    9: "температура решітки",
    10: "Ethernet",
    11: "потужність передавача",
    12: "підсилювачі",
    13: "живлення",
    14: "GPS",
    15: "датчик положення",
    16: "радіоканал",
    17: "захищений процесор",
    18: "температура",
    19: "датчики напруги",
    20: "периферія",
}


def diagnostics(message: dict) -> dict:
    """The dish's own self-test: {selfTest passed|failed|"", selfTestText}."""
    result = _int(message, 7, 0)
    codes = []
    for raw in message.get(11, []):
        values = [raw] if isinstance(raw, int) else []
        if isinstance(raw, bytes):
            i = 0
            while i < len(raw):
                value, i = _read_varint(raw, i)
                values.append(value)
        for value in values:
            text = SELF_TEST_CODE_TEXT.get(value, f"код {value}")
            if text not in codes:
                codes.append(text)
    if result == 1:
        return {"selfTest": "passed", "selfTestText": "пройдена"}
    if result == 2:
        return {"selfTest": "failed", "selfTestText": "помилка" + (": " + ", ".join(codes) if codes else "")}
    return {"selfTest": "", "selfTestText": ""}


CLIENT_VIA = {1: "кабель", 2: "Wi‑Fi 2,4 ГГц", 3: "Wi‑Fi 5 ГГц", 4: "Wi‑Fi 5 ГГц"}


def router_clients(message: dict) -> list[dict]:
    """Who is connected to a Starlink router: [{name, ip, via, signalDbm, minutes}] (the router itself left out)."""
    out = []
    for raw in message.get(1, []):
        if not isinstance(raw, bytes):
            continue
        client = decode(raw)
        if _int(client, 14, 0) == 3:  # CONTROLLER: the router itself
            continue
        signal = _float(client, 4)
        out.append(
            {
                "name": _text(client, 31) or _text(client, 1) or _text(client, 3) or "без назви",
                "ip": _text(client, 3),
                "via": CLIENT_VIA.get(_int(client, 9, 0), ""),
                "signalDbm": None if signal is None or not signal else round(signal),
                "minutes": _int(client, 7, 0) // 60,
            }
        )
    return sorted(out, key=lambda c: c["name"].lower())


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


# The dish's event log (firmware 2026.11): EventReason → (kind, text). Outages, long stretches of lost packets, the
# signal, the cable and the router's own troubles; reasons not listed (Wi-Fi clients, mesh) are not the link's.
EVENT_TEXT = {
    1: ("outage", OUTAGE_TEXT[0]),
    2: ("outage", OUTAGE_TEXT[1]),
    3: ("outage", OUTAGE_TEXT[2]),
    4: ("outage", OUTAGE_TEXT[3]),
    5: ("outage", OUTAGE_TEXT[4]),
    6: ("outage", OUTAGE_TEXT[5]),
    7: ("outage", OUTAGE_TEXT[6]),
    8: ("outage", OUTAGE_TEXT[7]),
    9: ("outage", OUTAGE_TEXT[8]),
    10: ("outage", OUTAGE_TEXT[11]),
    11: ("outage", "антену рухали, а тариф цього не дозволяє"),
    19: ("outage", OUTAGE_TEXT[13]),
    50: ("outage", OUTAGE_TEXT[14]),
    12: ("loss", "великі втрати на прийомі"),
    22: ("signal", "слабкий сигнал (дощ або сніг)"),
    23: ("cable", "немає зв’язку по кабелю"),
    24: ("cable", "повільний кабель"),
    25: ("cable", "кабель лише 100 Мбіт/с"),
    14: ("router", "роутер перезапустився"),
    15: ("router", "роутер вимикали"),
    17: ("router", "роутер оновлювався"),
    18: ("router", "роутер перегрівся"),
    20: ("router", "роутер перезапустився після зміни налаштувань"),
    21: ("router", "змінилась публічна адреса IPv4"),
    26: ("router", "роутер не чує мережу Starlink (IPv4)"),
    27: ("router", "роутер не чує мережу Starlink (IPv6)"),
    28: ("router", "втрати на кабелі до ПК"),
    29: ("router", "втрати на кабелі до антени"),
    40: ("router", "роутер не чує антену"),
    53: ("router", "порт роутера до антени впав"),
}
# The outage list's causes as event reasons (for a firmware with outages but no event log).
OUTAGE_REASON = {0: 1, 1: 2, 2: 3, 3: 4, 4: 5, 5: 6, 6: 7, 7: 8, 8: 9, 11: 10, 13: 19, 14: 50}


# An event dated later than «now» is one the dish wrote before it knew the time (its own start: «немає супутника в розкладі»,
# «антена шукає небо»). Its real time is lost; «just now» would put it into every flight (owner's dish, 2026-12-20…22: the same
# seven outages in every summary). The dish's list against the PC's clock: a PC some seconds behind is no reason.
FUTURE_S = 2.0
FUTURE_PC_CLOCK_S = 60.0


def _ago(seconds: float, slack: float) -> float | None:
    """How long ago, or None for an event from the future: its time is not known."""
    return None if seconds < -slack else round(max(0.0, seconds), 1)


def events(message: dict, now: float | None = None) -> list[dict]:
    """The dish's outages and troubles, oldest first: [{key, kind, text, agoS, seconds, ongoing, didSwitch}].

    ``agoS``: how long before the dish's own «now» it began (the dish's clock is never compared with the PC's when
    it says its «now»: the event log does; the outage list alone is GPS time, put against ``now``); None = not known."""
    import time

    out = []
    log = _message(message, 1011) if message.get(1011) else None
    if log is not None and log.get(1):
        current = _int(log, 3, 0)
        for raw in log.get(1, []):
            event = decode(raw) if isinstance(raw, bytes) else {}
            reason = _int(event, 2, 0)
            if reason not in EVENT_TEXT:
                continue
            kind, text = EVENT_TEXT[reason]
            start, length = _int(event, 3, 0), _int(event, 4, 0)
            out.append(
                {
                    "key": f"e{start}",
                    "kind": kind,
                    "text": text,
                    "agoS": _ago((current - start) / 1e9, FUTURE_S) if current else None,
                    "seconds": round(max(0, length) / 1e9, 1),
                    "ongoing": bool(current) and length <= 0,
                    "didSwitch": False,
                }
            )
        return out
    now = time.time() if now is None else now
    for raw in message.get(1009, []):
        outage = decode(raw) if isinstance(raw, bytes) else {}
        cause, start, length = _int(outage, 1, 0), _int(outage, 2, 0), _int(outage, 3, 0)
        _, text = EVENT_TEXT[OUTAGE_REASON.get(cause, 1)]
        unix = start / 1e9 + GPS_UNIX_OFFSET_S
        out.append(
            {
                "key": f"e{int(unix * 1e9)}",
                "kind": "outage",
                "text": text,
                "agoS": _ago(now - unix, FUTURE_PC_CLOCK_S),
                "seconds": round(max(0, length) / 1e9, 1),
                "ongoing": False,
                "didSwitch": bool(_int(outage, 4, 0)),
            }
        )
    return out


def history(message: dict, now: float | None = None) -> dict:
    """The dish keeps per-second rings; ``current`` is the total count written. Firmware 2026.11 keeps no
    «obstructed»/«scheduled» rings (their numbers are reserved) but an outage list, an event log and the power."""
    return {
        "current": _int(message, 1, 0),
        "drop": _floats(message, 1001),
        "latency": _floats(message, 1002),
        "down": _floats(message, 1003),
        "up": _floats(message, 1004),
        "obstructed": _bools(message, 1007),
        "scheduled": _bools(message, 1006),
        "powerW": _floats(message, 1012),
        "events": events(message, now),
    }


def power(hist: dict, step: int = 10) -> dict:
    """What the dish draws (W): now, average and most over its history (15 min), and ``step``-s points for a chart."""
    watts = [w for w in last_seconds(hist.get("powerW", []), hist.get("current", 0), 3600) if w == w and w >= 0]
    if not watts:
        return {}
    series = [round(sum(watts[i : i + step]) / len(watts[i : i + step]), 1) for i in range(0, len(watts), step)]
    return {
        "nowW": round(sum(watts[-5:]) / len(watts[-5:])),
        "avgW": round(sum(watts) / len(watts)),
        "maxW": round(max(watts)),
        "minutes": round(len(watts) / 60),
        "series": series,
    }


def chart_series(hist: dict, seconds: int = 900, step: int = 5) -> dict:
    """The four charts of the Starlink window (15 min, one point per ``step`` s, oldest first, None = no reading):
    quality %, latency ms, speed down and up Mbit/s, power W
    (the power only feeds the number; its chart gave way to the upload, owner 2026-12-16), and ``lost`` (the dish was cut off: nearly every ping lost)."""
    current = hist.get("current", 0)
    drop = last_seconds(hist.get("drop", []), current, seconds)
    n = len(drop)
    if not n:
        return {}

    def ring(name):
        values = last_seconds(hist.get(name, []), current, seconds)
        return [None] * (n - len(values)) + list(values) if len(values) < n else list(values[-n:])

    blocked, latency = ring("obstructed"), ring("latency")
    down, up, watts = ring("down"), ring("up"), ring("powerW")

    def good(chunk, floor=0.0):
        return [v for v in chunk if v is not None and v == v and v >= floor]

    out = {"quality": [], "latency": [], "down": [], "up": [], "power": [], "lost": [], "step": step, "span": n}
    for start in range(0, n, step):
        end = start + step
        d, b = drop[start:end], blocked[start:end]
        q = [0.0 if bl else max(0.0, 100.0 * (1.0 - min(1.0, x))) for x, bl in zip(d, b)]
        out["quality"].append(round(sum(q) / len(q)))
        ms = good(latency[start:end], 0.5)
        out["latency"].append(round(sum(ms) / len(ms)) if ms else None)
        dn = good(down[start:end])
        out["down"].append(round(sum(dn) / len(dn) / 1e6, 1) if dn else None)
        upload = good(up[start:end])
        out["up"].append(round(sum(upload) / len(upload) / 1e6, 1) if upload else None)
        w = good(watts[start:end])
        out["power"].append(round(sum(w) / len(w), 1) if w else None)
        out["lost"].append(sum(d) / len(d) >= 0.9)
    return out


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


def recent_events(hist: dict, seconds: float, kinds=("outage", "loss")) -> list[dict]:
    """The dish's events that overlapped the last ``seconds`` (by its own clock)."""
    out = []
    for event in hist.get("events") or []:
        ago = event.get("agoS")
        if event.get("kind") not in kinds or ago is None:
            continue
        if ago - float(event.get("seconds") or 0) <= seconds or event.get("ongoing"):
            out.append(event)
    return out


def outage_cause(hist: dict, seconds: int) -> str:
    """Why the link dropped during the last ``seconds``, from the dish's own history."""
    seconds = max(1, int(seconds))
    found = recent_events(hist, seconds)
    outages = [e for e in found if e["kind"] == "outage"]
    if outages:
        text = max(outages, key=lambda e: e["seconds"])["text"]
        return "перешкода в небі (дерева, будівлі, корпус дрона)" if text == OUTAGE_TEXT[6] else "Starlink: " + text
    if found:
        return "Starlink: " + found[-1]["text"]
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
