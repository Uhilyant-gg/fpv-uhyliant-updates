import struct

import starlink_dish as sd


def varint(value):
    return sd._varint(value)


def field(number, wire, payload):
    return varint(number << 3 | wire) + payload


def f32(number, value):
    return field(number, 5, struct.pack("<f", value))


def vint(number, value):
    return field(number, 0, varint(value))


def msg(number, body):
    return field(number, 2, varint(len(body)) + body)


def packed_floats(number, values):
    body = struct.pack(f"<{len(values)}f", *values)
    return msg(number, body)


def packed_bools(number, values):
    return msg(number, b"".join(varint(int(v)) for v in values))


def status_message():
    obstruction = f32(1, 0.031) + vint(5, 1)
    alerts = vint(3, 1)
    device = vint(1, 7200)
    info = msg(3, b"2026.11.1.mr1")
    return (
        msg(1, info)
        + msg(2, device)
        + vint(1006, 1)
        + f32(1009, 41.6)
        + f32(1003, 0.02)
        + f32(1007, 85.3e6)
        + f32(1008, 12.4e6)
        + msg(1004, obstruction)
        + msg(1005, alerts)
    )


def test_request_bytes_for_get_status():
    assert sd.request(sd.GET_STATUS) == bytes([0xE2, 0x3E, 0x00])


def test_status_for_the_pilot():
    s = sd.status(sd.decode(status_message()))
    assert s == {
        "state": 1,
        "stateText": "на зв’язку",
        "stateDerived": False,
        "stateShort": "на зв’язку",
        "outageCause": -1,
        "outageText": "",
        "dishId": "",
        "hardware": "",
        "country": "",
        "bootcount": 0,
        "dishKey": "",
        "notes": [],
        "speedLimited": "",
        "config": {},
        "latencyMs": 42,
        "dropPct": 2.0,
        "downMbps": 85.3,
        "upMbps": 12.4,
        "obstructedPct": 3.1,
        "currentlyObstructed": True,
        "alerts": ["антена перегріта, швидкість знижена"],
        "alertsShort": ["гаряча, повільно"],
        "uptimeS": 7200,
        "software": "2026.11.1.mr1",
        "softwareUpdateState": 0,
        "softwareUpdateText": "стан невідомий",
        "softwareUpdateProgress": 0,
        "updateRequiresReboot": False,
        "rebootScheduledUtc": 0,
        "secondsUntilRebootPossible": 0,
        "snrAboveNoise": False,
        "snrPersistentlyLow": False,
        "gpsValid": None,
        "gpsSats": None,
        "gpsInhibited": None,
        "rfInhibited": False,
        "azimuthDeg": None,
        "elevationDeg": None,
        "ethSpeedMbps": None,
        "tiltDeg": None,
        "dishYawDeg": None,
        "dishYawAltDeg": None,
        "dishPitchDeg": None,
        "dishRollDeg": None,
        "attitudeConverged": None,
        "attitudeText": "",
        "attitudeUncertaintyDeg": None,
    }


def test_empty_status_is_unknown_not_an_error():
    s = sd.status({})
    assert s["stateText"] == "стан невідомий" and s["alerts"] == [] and not s["currentlyObstructed"]


def test_grpc_web_round_trip_through_a_channel():
    response = msg(sd.DISH_GET_STATUS, status_message())
    body = sd.frame(response) + b"\x80" + struct.pack(">I", 15) + b"grpc-status:0\r\n"
    chunked = hex(len(body))[2:].encode() + b"\r\n" + body + b"\r\n0\r\n\r\n"
    http = (
        b"HTTP/1.1 200 OK\r\nContent-Type: application/grpc-web+proto\r\nTransfer-Encoding: chunked\r\n\r\n" + chunked
    )

    class Channel:
        def __init__(self):
            self.sent = b""
            self.parts = [http[:50], http[50:], b""]

        def settimeout(self, t):
            pass

        def sendall(self, data):
            self.sent += data

        def recv(self, n):
            return self.parts.pop(0)

        def close(self):
            pass

    channel = Channel()
    opened = []

    def open_channel(host, port):
        opened.append((host, port))
        return channel

    answer = sd.call(open_channel, sd.GET_STATUS, sd.DISH_GET_STATUS)
    assert opened == [("192.168.100.1", 9201)]
    assert channel.sent.startswith(b"POST /SpaceX.API.Device.Device/Handle HTTP/1.1\r\n")
    assert channel.sent.endswith(sd.frame(sd.request(sd.GET_STATUS)))
    assert sd.status(answer)["latencyMs"] == 42


def test_outage_cause_from_the_dish_history():
    size = 10
    current = 23  # ring position: 23 % 10 = 3 is the next slot
    obstructed = [False] * size
    scheduled = [True] * size
    drop = [0.0] * size
    for second in (20, 21):  # two seconds ago
        obstructed[second % size] = True
    hist = sd.history(
        sd.decode(
            vint(1, current)
            + packed_floats(1001, drop)
            + packed_bools(1006, scheduled)
            + packed_bools(1007, obstructed)
        )
    )
    assert sd.last_seconds(hist["obstructed"], current, 3) == [True, True, False]
    assert sd.outage_cause(hist, 4).startswith("перешкода в небі")
    hist["obstructed"] = [False] * size
    hist["scheduled"][2] = False
    assert sd.outage_cause(hist, 4) == "немає супутника в розкладі Starlink"
    hist["scheduled"] = [True] * size
    hist["drop"][1] = 1.0
    assert sd.outage_cause(hist, 4) == "Starlink втратив зв’язок із мережею"
    hist["drop"] = [0.0] * size
    assert sd.outage_cause(hist, 4).startswith("Starlink працював")


def test_location_answer_and_refusal():
    import struct

    lla = b"".join(field(n, 1, struct.pack("<d", v)) for n, v in ((1, 48.5), (2, 35.0), (3, 120.0)))
    assert sd.location(sd.decode(msg(1017, msg(1, lla)))) == {"lat": 48.5, "lon": 35.0, "alt": 120.0}
    assert sd.location({}) is None, "refused: an empty answer"
    zero = b"".join(field(n, 1, struct.pack("<d", 0.0)) for n in (1, 2, 3))
    assert sd.location(sd.decode(msg(1017, msg(1, zero)))) is None, "0,0 is no position"


def test_update_fields_are_read_from_the_dish():
    update = vint(1, 4) + f32(2, 0.42) + vint(3, 0)
    message = msg(1, msg(3, b"2026.11.1.mr1")) + msg(1026, update) + vint(1031, 120)
    s = sd.status(sd.decode(message))
    assert s["softwareUpdateState"] == 4
    assert s["softwareUpdateText"] == "записується"
    assert s["softwareUpdateProgress"] == 42
    assert s["updateRequiresReboot"] is False
    assert s["secondsUntilRebootPossible"] == 120

    reboot = msg(1, msg(3, b"2026.11.1.mr1")) + msg(1026, vint(1, 6)) + vint(1030, 1)
    s = sd.status(sd.decode(reboot))
    assert s["updateRequiresReboot"] is True
    assert s["softwareUpdateText"] == "потрібне перезавантаження"


def test_signal_gps_and_pointing_are_read_and_absent_ones_stay_unknown():
    body = vint(1018, 1) + msg(1015, vint(1, 1) + vint(2, 14)) + f32(1011, 181.44) + f32(1012, 63.96) + vint(1016, 100)
    s = sd.status(sd.decode(body))
    assert s["snrAboveNoise"] is True and s["snrPersistentlyLow"] is False
    assert s["gpsValid"] is True and s["gpsSats"] == 14
    assert s["azimuthDeg"] == 181.4 and s["elevationDeg"] == 64.0 and s["ethSpeedMbps"] == 100
    empty = sd.status({})
    assert empty["gpsValid"] is None and empty["gpsSats"] is None
    assert empty["azimuthDeg"] is None and empty["elevationDeg"] is None and empty["ethSpeedMbps"] is None


def test_sky_map_from_the_dish():
    cells = [-1.0, 0.0, 0.5, 1.0, 1.3, -1.0]
    message = sd.decode(vint(1, 2) + vint(2, 3) + packed_floats(3, cells))
    sky = sd.obstruction_map(message)
    assert sky == {"rows": 2, "cols": 3, "snr": [-1.0, 0.0, 0.5, 1.0, 1.0, -1.0], "frame": 0}
    assert sd.obstruction_map(sd.decode(vint(1, 1) + vint(2, 1) + packed_floats(3, [1.0]) + vint(6, 1)))["frame"] == 1
    assert sd.obstruction_map(sd.decode(vint(1, 2) + vint(2, 3) + packed_floats(3, [0.5]))) == {}, "too few cells"
    assert sd.obstruction_map({}) == {}
    assert sd.request(sd.GET_OBSTRUCTION_MAP)[:2] == b"\xc2\x7d"


def test_dish_attitude_from_its_quaternion():
    import math

    half = math.radians(90) / 2  # turned 90° to the east, level
    body = msg(1049, f32(1, math.cos(half)) + f32(4, math.sin(half))) + msg(
        1027, vint(6, 2) + f32(3, 4.0) + f32(7, 1.5)
    )
    s = sd.status(sd.decode(body))
    assert s["dishYawDeg"] == 90.0 and s["dishYawAltDeg"] == 270.0, "both readings of the heading"
    assert s["dishPitchDeg"] == 0.0 and s["dishRollDeg"] == 0.0
    assert s["attitudeConverged"] is True and s["attitudeText"] == "впевнена"
    assert s["tiltDeg"] == 4.0 and s["attitudeUncertaintyDeg"] == 1.5
    # A dish lying flat (its x axis straight up): the heading still comes, from its y axis.
    flat = sd.dish_attitude(math.cos(math.radians(-45)), 0.0, math.sin(math.radians(-45)), 0.0)
    assert flat is not None and flat["yawDeg"] is not None
    assert sd.dish_attitude(0, 0, 0, 0) is None


def test_quality_from_the_dishs_own_history():
    from starlink_dish import quality

    n = 300
    hist = {
        "current": 1000,
        "drop": [0.0] * 900,
        "obstructed": [False] * 900,
        "latency": [40.0] * 900,
        "down": [2e6] * 900,
        "up": [5e5] * 900,
    }
    for k in range(1000 - 10, 1000):  # the last 10 s: half the pings lost, 2 s blocked
        hist["drop"][k % 900] = 0.5
    hist["obstructed"][999 % 900] = True
    hist["obstructed"][998 % 900] = True
    q = quality(hist)
    assert len(q["series"]) == n // 5
    assert q["series"][0]["q"] == 100 and q["series"][-1]["blocked"] and q["series"][-1]["q"] < 50
    assert q["pct"] == round((50 * 100 + 8 * 50) / 60)
    assert q["downMbps"] == 2.0 and q["upMbps"] == 0.5 and q["mb"] == round(2.5e6 * 300 / 8 / 1e6, 1)
    assert quality({"current": 0, "drop": []}) == {}


def test_negative_int64_fields_are_read_as_negative_not_as_huge_numbers():
    # protobuf sends a negative int64/int32 as a 10-byte varint ≥ 2**63 (2.0.65 closed on such a number)
    s = sd.status(sd.decode(msg(1026, vint(1, 0) + vint(4, 2**64 - 1)) + vint(1031, 2**64 - 30)))
    assert s["secondsUntilRebootPossible"] == -30
    assert s["rebootScheduledUtc"] == -1


# --- firmware 2026.11 (recorded on the owner's dish, 2026-12-11) ------------------------------------------------
from test_starlink_recorded import DIAGNOSTICS_2026_11, HISTORY_2026_11, HISTORY_NOW, STATUS_2026_11  # noqa: E402


def recorded(blob, answer):
    return sd._message(sd.decode(blob), answer)


def test_firmware_2026_11_without_the_state_field_is_on_the_link_not_unknown():
    # The bug of 2026-12-11: «Starlink: стан невідомий» and an amber banner all day, the recorder wrote state 0.
    message = recorded(STATUS_2026_11, sd.DISH_GET_STATUS)
    assert 1006 not in message
    s = sd.status(message)
    assert (s["state"], s["stateText"], s["stateDerived"]) == (1, "на зв’язку", True)
    assert s["hardware"] == "rev4_panda_prod1" and s["software"].startswith("2026.11.16") and s["bootcount"] == 189
    assert s["config"]["updateHour"] == 9 and s["config"]["autoOffNoSats"] and s["config"]["autoOffNoSatsS"] == 900
    assert s["speedLimited"] == "" and s["dishKey"]


def with_fields(message: bytes, *extra: bytes) -> dict:
    return sd.decode(message + b"".join(extra))


def test_the_state_is_told_from_what_firmware_2026_11_still_sends():
    base = sd._message(sd.decode(STATUS_2026_11), sd.DISH_GET_STATUS)
    raw = sd.decode(STATUS_2026_11)[sd.DISH_GET_STATUS][-1]
    # A current outage (field 1014, present only while it lasts): its cause.
    s = sd.status(with_fields(raw, msg(1014, vint(1, 6))))
    assert (s["state"], s["stateText"], s["outageCause"]) == (4, "обрив: перешкода в небі", 6)
    assert sd.status(with_fields(raw, msg(1014, vint(1, 1))))["stateText"] == "завантажується"
    assert sd.status(with_fields(raw, msg(1014, vint(1, 13))))["stateText"] == "шукає супутник"
    # A service that is off (disablement_code), radio parts not ready, every ping lost.
    assert sd.status(with_fields(raw, vint(1024, 7)))["stateText"] == "немає обслуговування: вичерпано трафік"
    assert sd.status(with_fields(raw, msg(1019, vint(2, 1) + vint(3, 0))))["stateText"] == "завантажується"
    assert sd.status(with_fields(raw, f32(1003, 1.0)))["stateText"] == "обрив: мережа Starlink не відповідає"
    # An older firmware's own state still wins.
    assert sd.status(with_fields(raw, vint(1006, 2)))["stateText"] == "шукає супутник"
    assert base.get(1014) is None


def test_outages_and_losses_from_the_event_log_of_firmware_2026_11():
    hist = sd.history(recorded(HISTORY_2026_11, sd.DISH_GET_HISTORY), HISTORY_NOW)
    kinds = [e["kind"] for e in hist["events"]]
    assert kinds.count("outage") == 8 and kinds.count("loss") == 18
    last = hist["events"][-1]
    assert (last["kind"], last["text"], last["seconds"]) == ("loss", "великі втрати на прийомі", 21.8)
    assert round(last["agoS"]) == 4246
    blocked = [e for e in hist["events"] if e["text"] == "перешкода в небі"]
    assert len(blocked) == 1 and blocked[0]["seconds"] == 0.8
    # The rings of the old firmware are gone: the cause comes from the events.
    assert hist["obstructed"] == [] and hist["scheduled"] == []
    assert sd.outage_cause(hist, 5000) == "Starlink: великі втрати на прийомі"
    assert sd.outage_cause(hist, 10) == "Starlink працював — причина між Starlink і ПК (інтернет, WireGuard)"


def test_outage_list_alone_is_gps_time():
    # A firmware with the outage list but no event log: GPS-time starts, put against the PC's clock.
    start_gps_ns = int((HISTORY_NOW - 30 - sd.GPS_UNIX_OFFSET_S) * 1e9)
    outage = msg(1009, vint(1, 6) + vint(2, start_gps_ns) + vint(3, 2_000_000_000) + vint(4, 1))
    hist = sd.history(sd.decode(vint(1, 10) + outage), HISTORY_NOW)
    (event,) = hist["events"]
    assert event["text"] == "перешкода в небі" and event["seconds"] == 2.0 and event["didSwitch"]
    assert abs(event["agoS"] - 30) < 0.01
    assert sd.outage_cause(hist, 40).startswith("перешкода в небі")


def test_events_dated_in_the_future_have_no_time():
    """The owner's dish, 2.1.44: seven outages of its own start, written before it knew the time, lay ahead of its «now»;
    clamped to 0 s ago they came back as new in every flight."""
    now = int(HISTORY_NOW * 1e9)

    def event(reason, start, seconds):
        return msg(1, vint(2, reason) + vint(3, start) + vint(4, int(seconds * 1e9)))

    log = msg(1011, event(3, now + 90 * 10**9, 75.3) + event(7, now - 8 * 10**9, 0.8) + vint(3, now))
    old, fresh = sd.history(sd.decode(vint(1, 10) + log), HISTORY_NOW)["events"]
    assert old["seconds"] == 75.3 and old["agoS"] is None and fresh["agoS"] == 8.0
    assert [e["seconds"] for e in sd.recent_events({"events": [old, fresh]}, 60)] == [0.8]
    # The outage list alone goes by the PC's clock: some seconds of difference are not the future.
    start = int((HISTORY_NOW - sd.GPS_UNIX_OFFSET_S) * 1e9)
    for ahead, expected in ((5, 0.0), (300, None)):
        outage = msg(1009, vint(1, 6) + vint(2, start + ahead * 10**9) + vint(3, 10**9))
        assert sd.history(sd.decode(vint(1, 10) + outage), HISTORY_NOW)["events"][0]["agoS"] == expected


def test_power_and_self_test_of_firmware_2026_11():
    power = sd.power(sd.history(recorded(HISTORY_2026_11, sd.DISH_GET_HISTORY), HISTORY_NOW))
    assert (power["avgW"], power["maxW"], power["minutes"]) == (39, 79, 15) and len(power["series"]) == 90
    diag = sd.diagnostics(recorded(DIAGNOSTICS_2026_11, sd.DISH_GET_DIAGNOSTICS))
    assert diag == {"selfTest": "failed", "selfTestText": "помилка: причину не вказано"}
    assert sd.diagnostics(sd.decode(vint(7, 1)))["selfTest"] == "passed"


def test_router_clients_without_the_router_itself():
    def client(name, ip, iface, role, signal=None, seconds=0):
        body = msg(1, name.encode()) + msg(3, ip.encode()) + vint(9, iface) + vint(14, role) + vint(7, seconds)
        return msg(1, body + (f32(4, signal) if signal is not None else b""))

    message = sd.decode(
        client("Controller", "", 0, 3)
        + client("PILOT-PC", "192.168.1.152", 3, 1, -48.0, 2879)
        + client("ssc30kq-imx335", "192.168.1.220", 1, 1)
    )
    assert sd.router_clients(message) == [
        {"name": "PILOT-PC", "ip": "192.168.1.152", "via": "Wi‑Fi 5 ГГц", "signalDbm": -48, "minutes": 47},
        {"name": "ssc30kq-imx335", "ip": "192.168.1.220", "via": "кабель", "signalDbm": None, "minutes": 0},
    ]


def test_new_alerts_and_notes_and_a_speed_limit():
    s = sd.status(sd.decode(msg(1005, vint(20, 1) + vint(9, 1)) + vint(1044, 2)))
    assert s["alerts"] == ["вода в антені"] and s["notes"] == ["гріється (танення снігу)"]
    assert s["speedLimited"] == "обмеження тарифу"


def test_chart_series_is_fifteen_minutes_in_five_second_points():
    hist = {
        "current": 1000,
        "drop": [0.0] * 900,
        "obstructed": [False] * 900,
        "latency": [30.0] * 900,
        "down": [4e7] * 900,
        "up": [4.2e6] * 900,
        "powerW": [30.0] * 900,
    }
    for k in range(1000 - 10, 1000):  # the last 10 s: cut off
        hist["drop"][k % 900] = 1.0
        hist["latency"][k % 900] = 0.0
        hist["down"][k % 900] = 0.0
    c = sd.chart_series(hist)
    assert len(c["quality"]) == len(c["latency"]) == len(c["lost"]) == 180
    assert c["quality"][0] == 100 and c["quality"][-1] == 0 and c["lost"][-1] and not c["lost"][0]
    assert (
        c["latency"][0] == 30
        and c["latency"][-1] is None
        and c["down"][0] == 40.0
        and c["up"][0] == 4.2
        and c["power"][0] == 30.0
    )
    assert sd.chart_series({"current": 0, "drop": []}) == {}


def test_a_dish_reply_is_read_with_a_size_limit_and_a_deadline():
    """B9: an endless or dribbling peer cannot hold the poller."""
    import pytest

    import starlink_dish as sd

    class Endless:
        def recv(self, n):
            return b"x" * n

    with pytest.raises(ValueError):
        sd._read_reply(Endless(), 4.0)

    class Done:
        chunks = [b"ab", b"cd", b""]

        def recv(self, n):
            return self.chunks.pop(0)

    assert bytes(sd._read_reply(Done(), 4.0)) == b"abcd"
