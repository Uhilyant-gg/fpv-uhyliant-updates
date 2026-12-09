import starlink_dish as sd
from starlink_runtime import StarlinkRuntime
from test_starlink_dish import f32, msg, packed_bools, packed_floats, status_message, vint


class Devices:
    activeId = "c1"


class Connections:
    def __init__(self, host="10.147.17.5"):
        self.host = host

    def control_host(self, device_id):
        return self.host


class Shell:
    opened = 0
    closed = 0
    asks = 0
    answers = {}
    fail = False

    def __init__(self, host):
        self.host = host

    def __enter__(self):
        Shell.opened += 1
        return self

    def __exit__(self, *exc):
        Shell.closed += 1
        return False

    def open_tcp(self, host, port):
        assert (host, port) == ("192.168.100.1", 9201)
        Shell.asks += 1
        if Shell.fail:
            raise OSError("no route")
        return Channel(Shell.answers)


class Channel:
    def __init__(self, answers):
        self.answers = answers
        self.sent = b""
        self.reply = None

    def settimeout(self, t):
        pass

    def sendall(self, data):
        self.sent += data
        if data.endswith(sd.frame(sd.request(sd.GET_LOCATION))):
            field = sd.GET_LOCATION
        elif data.endswith(sd.frame(sd.request(sd.GET_OBSTRUCTION_MAP))):
            field = sd.GET_OBSTRUCTION_MAP
        else:
            field = sd.GET_HISTORY if data.endswith(sd.frame(sd.request(sd.GET_HISTORY))) else sd.GET_STATUS
        body = sd.frame(self.answers.get(field, b""))
        self.reply = [b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body, b""]

    def recv(self, n):
        return self.reply.pop(0)

    def close(self):
        pass


def make(host="10.147.17.5"):
    Shell.opened = Shell.closed = 0
    Shell.fail = False
    size, current = 10, 25
    obstructed = [False] * size
    for second in (22, 23):
        obstructed[second % size] = True
    history = (
        vint(1, current)
        + packed_floats(1001, [0.0] * size)
        + packed_bools(1006, [True] * size)
        + packed_bools(1007, obstructed)
    )
    Shell.answers = {
        sd.GET_STATUS: msg(sd.DISH_GET_STATUS, status_message()),
        sd.GET_HISTORY: msg(sd.DISH_GET_HISTORY, history),
    }
    return StarlinkRuntime(Devices(), Connections(host), Shell, run_async=False)


def test_status_in_flight_through_one_kept_session():
    rt = make()
    rt.setActive(True)
    rt.poll()
    assert rt.available and rt.status["latencyMs"] == 42 and rt.status["obstructedPct"] == 3.1
    assert Shell.opened == 1, "one login, the session is kept between reads"
    assert rt.warning() == "Starlink: перешкода в небі зараз"
    rt.setActive(False)
    assert Shell.closed == 1


def test_cause_of_the_last_dropout_from_the_dish_history():
    rt = make()
    rt.explainOutage(3)
    assert rt.lastOutageCause.startswith("перешкода в небі")


def test_no_camera_path_or_a_silent_dish_is_explained():
    rt = make(host="")
    rt.poll()
    assert not rt.available and rt.reason.startswith("Антену видно лише через WireGuard")
    rt = make()
    Shell.fail = True
    rt.poll()
    assert not rt.available and rt.reason == "Антена Starlink не відповідає через камеру"
    assert Shell.closed == 1, "a broken session is closed and reopened next time"


class Transport:
    active = True

    def is_active(self):
        return Transport.active


class Client:
    def get_transport(self):
        return Transport()


def test_no_dish_costs_no_new_ssh_login_and_is_asked_rarely():
    """The owner's camera (2026-12-09, no dish on the drone) was logged in to every 6 s the whole flight: each poll
    waited for 192.168.100.1, then threw the working SSH session away."""
    import starlink_runtime

    clock = [0.0]
    Shell.client = Client()
    try:
        rt = make()
        rt._clock = lambda: clock[0]
        Shell.fail = True
        Shell.asks = 0
        rt.setActive(True)  # the first poll at once
        for _ in range(40):  # two minutes of 3-s polls
            clock[0] += 3
            rt.poll()
        assert Shell.opened == 1 and Shell.closed == 0, "one login, kept: the dish failing is no broken session"
        assert not rt.available and rt.reason == "Антена Starlink не відповідає через камеру"
        assert Shell.asks == 5, f"without a dish: once in 30 s, not every 3 s ({Shell.asks})"
        Shell.fail = False  # the dish is switched on: found at the next slow poll, then every 3 s again
        clock[0] += starlink_runtime.NO_DISH_EVERY_S
        rt.poll()
        assert rt.available and Shell.opened == 1
        Shell.fail = True  # the dish reboots: still asked every 3 s (the take-off gate watches it)
        rt.poll()
        assert not rt.available
        Shell.fail = False
        clock[0] += 3
        rt.poll()
        assert rt.available, "a dish seen in this flight is asked every 3 s"
        Transport.active = False  # the camera's session itself broke: thrown away, a new login next time
        Shell.fail = True
        rt.poll()
        assert Shell.closed == 1
    finally:
        del Shell.client
        Transport.active = True


def lla(lat, lon, alt):
    import struct

    from test_starlink_dish import field

    doubles = b"".join(field(n, 1, struct.pack("<d", v)) for n, v in ((1, lat), (2, lon), (3, alt)))
    return msg(sd.GET_LOCATION, msg(1, doubles) + field(4, 1, struct.pack("<d", 3.5)))


def test_dish_position_is_asked_and_kept_for_when_starlink_gives_it_again():
    rt = make()
    rt.poll()
    assert rt.position == {}, "Starlink gives no position now: nothing shown"
    rt._location_at = -1e9
    Shell.answers[sd.GET_LOCATION] = lla(50.45, 30.52, 180.0)
    rt.poll()
    assert rt.position == {"lat": 50.45, "lon": 30.52, "alt": 180.0, "sigmaM": 3.5}


def test_dish_position_is_not_asked_often_while_refused():
    rt = make()
    rt.poll()
    asked_at = rt._location_at
    rt.poll()
    assert rt._location_at == asked_at, "while refused: asked again only after 10 minutes"


def test_sky_map_is_asked_now_and_then_and_kept_when_the_dish_is_busy():
    rt = make()
    rt.poll()
    assert rt.skyMap == {}, "no map from the dish yet"
    Shell.answers[sd.GET_OBSTRUCTION_MAP] = msg(
        sd.DISH_GET_OBSTRUCTION_MAP, vint(1, 2) + vint(2, 2) + packed_floats(3, [1.0, 0.2, -1.0, 0.9])
    )
    rt.poll()
    assert rt.skyMap == {}, "asked again only after 30 s"
    rt.refreshSkyMap()  # the Starlink panel opened
    assert rt.skyMap == {"rows": 2, "cols": 2, "snr": [1.0, 0.2, -1.0, 0.9], "frame": 0}
    Shell.fail = True
    rt.refreshSkyMap()
    assert rt.skyMap["rows"] == 2, "a failed read keeps the last map"


class Router:
    telemetry = {}


def test_mount_angle_is_learned_in_level_flight_and_a_typed_one_wins(tmp_path):
    import starlink_mount as sm

    rt = make()
    router = Router()
    rt._telemetry = router
    rt._mount_store = sm.MountStore(tmp_path / 'mount.json')
    status = status_message() + vint(1018, 1)
    assert rt.mount['angle'] == -1 and rt.droneHeading == -1.0
    for i in range(sm.MIN_SAMPLES):
        heading = (i * 29) % 360
        Shell.answers[sd.GET_STATUS] = msg(sd.DISH_GET_STATUS, status + f32(1011, (heading + 40) % 360))
        router.telemetry = {'connected': True, 'heading': heading, 'groundSpeed': 12.0, 'roll': 1, 'pitch': 2}
        rt.poll()
    assert rt.mount == {
        'angle': 40,
        'source': 'auto',
        'autoAngle': 40,
        'samples': sm.MIN_SAMPLES,
        'needed': sm.MIN_SAMPLES,
    }
    last_azimuth = rt.status['azimuthDeg']
    assert abs(rt.droneHeading - (last_azimuth - 40) % 360) < 0.01, "the drone's heading from the dish"
    rt.setMountAngle(-15)
    assert rt.mount['angle'] == 345 and rt.mount['source'] == 'manual'
    rt.clearMountAngle()
    assert rt.mount['angle'] == 40 and rt.mount['source'] == 'auto'


def test_the_reading_of_the_dish_attitude_that_follows_the_flight_is_kept(tmp_path):
    import math

    import starlink_mount as sm

    rt = make()
    router = Router()
    rt._telemetry = router
    rt._mount_store = sm.MountStore(tmp_path / 'mount.json')
    for i in range(sm.MIN_SAMPLES):
        heading = (i * 29) % 360
        # The dish turned 30° from the nose, its quaternion the other way round from the first reading.
        half = math.radians(-((heading + 30) % 360)) / 2
        quaternion = msg(1049, f32(1, math.cos(half)) + f32(4, math.sin(half)))
        Shell.answers[sd.GET_STATUS] = msg(sd.DISH_GET_STATUS, status_message() + quaternion + msg(1027, vint(6, 2)))
        router.telemetry = {'connected': True, 'heading': heading, 'groundSpeed': 12.0}
        rt.poll()
    saved = rt._mount_store.get('c1')
    assert saved['auto'] == 30 and saved['autoSource'] == 'yawAlt'
    assert abs(rt.droneHeading - ((i * 29) % 360)) < 0.5, "the drone's heading from the dish"


def test_leaving_the_flight_screen_does_not_wait_for_a_slow_login():
    import threading
    import time

    entered, release = threading.Event(), threading.Event()

    class SlowShell:
        def __init__(self, host):
            pass

        def __enter__(self):
            entered.set()
            release.wait(5)  # a login over a weak link
            return self

        def __exit__(self, *args):
            pass

    rt = StarlinkRuntime(Devices(), Connections("10.0.0.2"), SlowShell, run_async=False)
    failures = []

    def read():
        try:
            rt._with_session("10.0.0.2", lambda s: "ok")
        except Exception as error:
            failures.append(error)

    worker = threading.Thread(target=read, daemon=True)
    worker.start()
    assert entered.wait(2)
    started = time.monotonic()
    rt.setActive(False)
    assert time.monotonic() - started < 0.5, "the interface thread is not held by the login"
    release.set()
    worker.join(2)
    assert failures and rt._session is None, "a login finished after the close is not kept"


def test_a_huge_number_from_the_dish_never_breaks_the_screen(monkeypatch):
    import sys

    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: errors.append(exc[1]))
    rt = make()
    Shell.answers[sd.GET_STATUS] = msg(sd.DISH_GET_STATUS, status_message() + vint(1031, 2**64 - 30))
    rt.setActive(True)
    rt.poll()
    assert rt.property("status")["secondsUntilRebootPossible"] == -30
    rt._data = {**rt._data, "odd": 2**64 + 5}  # whatever else may come: still readable by Qt
    rt._quality = {"pct": 99, "series": [{"q": 2**70}]}
    for name in ("status", "position", "mount", "skyMap", "safety", "quality"):
        rt.property(name)
    assert not errors
    assert rt.property("status")["odd"] == float(2**64 + 5)
