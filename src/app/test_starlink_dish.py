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
