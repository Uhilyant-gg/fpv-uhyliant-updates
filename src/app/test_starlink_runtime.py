import starlink_dish as sd
import starlink_runtime as sd_runtime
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
        other = [k for k in self.answers if k == sd.WIFI_GET_CLIENTS and data.endswith(sd.frame(sd.request(k)))]
        if other:
            field = other[0]
        elif data.endswith(sd.frame(sd.request(sd.GET_LOCATION))):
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


def sky_answer(cells):
    return msg(sd.DISH_GET_OBSTRUCTION_MAP, vint(1, 8) + vint(2, 8) + packed_floats(3, cells))


def reset_rt():
    """A runtime with a full old sky map (50 of 64 cells seen) and a clock the test moves."""
    rt = make()
    clock = [1000.0]
    rt._clock = lambda: clock[0]
    old = [0.9] * 50 + [-1.0] * 14
    Shell.answers[sd.GET_OBSTRUCTION_MAP] = sky_answer(old)
    rt.poll()
    assert rt.skyMap["snr"].count(0.9) == 50
    return rt, clock, old


def test_sky_map_reset_drops_the_old_map_at_once_and_draws_only_fresh_reads():
    rt, clock, old = reset_rt()
    asked = Shell.asks
    rt.skyMapReset()
    assert Shell.asks > asked, "the dish is read again at once"
    assert rt.skyMap == {}, "the old map is not drawn: the dish still sends it, so nothing"
    assert rt.skyReset["state"] == "waiting" and "заповнює мапу заново" in rt.skyReset["text"]
    # The dish refills gradually: read every 5 s for a while, a fresh (nearly empty) map is drawn.
    Shell.answers[sd.GET_OBSTRUCTION_MAP] = sky_answer([0.9] * 3 + [-1.0] * 61)
    clock[0] += 5
    rt.poll()
    assert rt.skyMap["snr"].count(0.9) == 3, "only the fresh data"
    clock[0] += 5
    Shell.answers[sd.GET_OBSTRUCTION_MAP] = sky_answer([0.9] * 6 + [-1.0] * 58)
    rt.poll()
    assert rt.skyMap["snr"].count(0.9) == 6, "read again after 5 s, not 30"
    clock[0] += sd_runtime.SKY_REFILL_FOR_S
    rt.poll()
    assert rt.skyReset == {}, "a fresh map came: nothing to tell any more"


def test_sky_map_reset_says_so_when_the_dish_still_sends_the_old_map():
    rt, clock, old = reset_rt()
    rt.skyMapReset()
    for _ in range(8):
        clock[0] += 5
        rt.poll()
        assert rt.skyMap == {}, "the old map is never drawn after a reset"
    clock[0] += 5
    rt.poll()
    assert rt.skyReset["state"] == "stale" and "стару мапу" in rt.skyReset["text"]
    assert "скинуто" not in rt.skyReset["text"].replace("не підтвердилось", "")


def test_sky_map_reset_when_the_dish_does_not_answer_is_told_too():
    rt, clock, old = reset_rt()
    Shell.fail = True
    rt.skyMapReset()
    clock[0] += sd_runtime.SKY_REFILL_FOR_S + 1
    rt.refreshSkyMap()
    rt.poll()
    assert rt.skyMap == {} and rt.skyReset["state"] == "failed"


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


# --- the dish next to the PC, outages for «Підсумок польоту», early spares (owner 2026-12-11) -------------------
from test_starlink_recorded import HISTORY_2026_11, HISTORY_NOW, STATUS_2026_11  # noqa: E402


class Direct:
    """The PC's own channel to the dish next to it (or to the Starlink router)."""

    def __init__(self, answers, fail=False):
        self.answers, self.fail, self.asked = answers, fail, []

    def __call__(self, host, port):
        self.asked.append((host, port))
        if self.fail:
            raise OSError("no route")
        return Channel(self.answers)


def ground_answers(status=STATUS_2026_11, history=HISTORY_2026_11):
    return {
        sd.GET_STATUS: status,
        sd.GET_HISTORY: history,
    }


def make_two(ground, wall=lambda: HISTORY_NOW, drone_status=None):
    rt = make()
    if drone_status is not None:
        Shell.answers[sd.GET_STATUS] = drone_status
    rt._ground_open = ground
    rt._wall = wall
    return rt


def test_the_dish_next_to_the_pc_is_read_straight_from_the_pc():
    ground = Direct(ground_answers())
    rt = make_two(ground)
    rt.setActive(True)
    assert ("192.168.100.1", 9201) in ground.asked
    g = rt.ground
    assert g["available"] and g["status"]["stateText"] == "на зв’язку" and not g["same"]
    # Its outages are in the Starlink window, with the side told.
    events = rt.events
    assert events[0]["text"] == "великі втрати на прийомі" and events[0]["side"] == "Starlink біля ПК"
    assert rt.details["side"] == "drone"


def test_one_dish_for_the_pc_and_the_drone_is_told_once():
    # Case A (2026-12-11): the PC and the drone on one Starlink router: both reads are the same dish.
    ground = Direct(ground_answers())
    rt = make_two(ground, drone_status=STATUS_2026_11)
    rt.setActive(True)
    rt.poll()
    assert rt.ground["same"]
    sides = {e["side"] for e in rt.events}
    assert sides == {"Starlink"}
    assert len(rt.events) == len({(e["time"], e["text"]) for e in rt.events})


def test_a_pc_without_a_dish_is_asked_rarely():
    clock = [0.0]
    ground = Direct({}, fail=True)
    rt = StarlinkRuntime(Devices(), Connections(""), Shell, run_async=False, clock=lambda: clock[0], ground_open=ground)
    rt.setActive(True)
    for _ in range(5):
        clock[0] += 3
        rt.poll()
    assert len(ground.asked) == 1 and not rt.ground["available"]
    clock[0] += 30
    rt.poll()
    assert len(ground.asked) == 2


def test_outages_during_the_flight_go_to_the_flight_summary_once():
    ground = Direct(ground_answers(history=msg(sd.DISH_GET_HISTORY, vint(1, 1))))
    now = [HISTORY_NOW - 5000]  # the flight screen opened before the last few of the dish's events
    rt = make_two(ground, wall=lambda: now[0])
    seen = []
    rt.outageSeen.connect(lambda data: seen.append(dict(data)))
    rt.setActive(True)
    now[0] = HISTORY_NOW
    ground.answers[sd.GET_HISTORY] = HISTORY_2026_11
    rt._ground_hist_at = -1e9
    rt.poll()
    texts = [(e["sideText"], e["text"]) for e in seen]
    assert ("Starlink біля ПК", "великі втрати на прийомі") in texts
    hist = sd.history(sd._message(sd.decode(HISTORY_2026_11), sd.DISH_GET_HISTORY), HISTORY_NOW)
    in_flight = [e for e in hist["events"] if e["agoS"] <= 5000 + 5]
    assert len(seen) == len(in_flight) == 1
    rt._ground_hist_at = -1e9
    rt.poll()
    assert len(seen) == 1, "each outage only once"


def test_an_outage_waits_until_it_is_known_whose_dish_it_is():
    """The first seconds of a flight: the PC's dish answers before the drone's, and they may be one dish (2.1.44: «Starlink
    біля ПК» in some summaries of the same place)."""
    ground = Direct(ground_answers())
    now = [HISTORY_NOW]
    rt = make_two(ground, wall=lambda: now[0], drone_status=STATUS_2026_11)
    seen = []
    rt.outageSeen.connect(lambda data: seen.append(dict(data)))
    rt._flight_wall = now[0] - 1
    hist = {"events": [{"key": "e1", "kind": "outage", "text": "обрив", "agoS": 0.5, "seconds": 1.0, "ongoing": False}]}
    rt._take_history("ground", hist)
    assert seen == [], "not «біля ПК» while the drone's dish is not known"
    now[0] += 30
    rt._take_history("ground", hist)
    assert [e["side"] for e in seen] == ["ground"], "no answer from the drone: told all the same"


def test_an_outage_is_blamed_on_the_dish_next_to_the_pc_when_the_drones_lost_nothing():
    start_gps_ns = int((HISTORY_NOW - 3 - sd.GPS_UNIX_OFFSET_S) * 1e9)
    pc_outage = vint(1, 10) + msg(1009, vint(1, 7) + vint(2, start_gps_ns) + vint(3, 2_000_000_000))
    other = sd.decode(STATUS_2026_11)[sd.DISH_GET_STATUS][-1]
    other = other.replace(b"ut-test-dish", b"ut-pc-dish-1")
    ground = Direct(
        {sd.GET_STATUS: msg(sd.DISH_GET_STATUS, other), sd.GET_HISTORY: msg(sd.DISH_GET_HISTORY, pc_outage)}
    )
    rt = make_two(ground)
    rt.setActive(True)
    Shell.answers[sd.GET_HISTORY] = msg(sd.DISH_GET_HISTORY, vint(1, 5) + packed_floats(1001, [0.0] * 10))
    rt.explainOutage(3)
    assert rt.lastOutageCause == "Starlink біля ПК: немає прийому від супутника"
    import link_doctor

    assert link_doctor.outage_side("camera-unreachable", "cloud", rt.lastOutageCause) == "тарілка біля ПК"


def test_lost_pings_on_the_dish_raise_the_spares_before_the_video_suffers():
    raw = sd.decode(STATUS_2026_11)[sd.DISH_GET_STATUS][-1]
    rt = make_two(None, drone_status=msg(sd.DISH_GET_STATUS, raw + f32(1003, 0.05)))
    rt.setActive(True)
    assert rt.loss_warning() == "Starlink на дроні: втрати 5 %"

    import video_fec

    policy = video_fec.ReservePolicy()
    assert policy.update("auto", {"expected": 100, "lost": 0}, early=True) == video_fec.EARLY_PCT
    assert video_fec.ReservePolicy().update("off", {"expected": 100}, early=True) == 0


def test_router_clients_only_while_the_starlink_window_is_open():
    def client(name, role):
        return msg(1, msg(1, name.encode()) + vint(14, role))

    router = Direct({sd.WIFI_GET_CLIENTS: msg(sd.WIFI_GET_CLIENTS, client("Controller", 3) + client("PILOT-PC", 1))})
    rt = make()
    rt._router_open = router
    rt.setActive(True)
    assert router.asked == []
    rt.setMenuOpen(True)
    assert router.asked == [("192.168.1.1", 9001)]
    assert [c["name"] for c in rt.clients] == ["PILOT-PC"]


def test_without_gps_the_dish_position_is_asked_every_few_seconds():
    rt = make()
    clock = [1000.0]
    rt._clock = lambda: clock[0]
    Shell.answers[sd.GET_LOCATION] = lla(50.45, 30.52, 180.0)
    rt.poll()
    assert rt.position["lat"] == 50.45
    asked = rt._location_at
    clock[0] += 3
    rt.poll()
    assert rt._location_at == asked, "with GPS (or unknown): every 30 s"
    rt.fast_location = lambda: True  # the drone has no GPS fix: the dish is its position
    rt.poll()
    assert rt._location_at == clock[0], "without GPS: at every status poll"


def test_without_gps_a_failed_ask_keeps_the_position_only_briefly():
    rt = make()
    clock = [1000.0]
    rt._clock = lambda: clock[0]
    rt.fast_location = lambda: True
    Shell.answers[sd.GET_LOCATION] = lla(50.45, 30.52, 180.0)
    rt.poll()
    import starlink_runtime

    clock[0] += 5
    rt._apply_location(starlink_runtime.KEEP)
    assert rt.position, "one failed ask: kept"
    clock[0] += 10
    rt._apply_location(starlink_runtime.KEEP)
    assert rt.position == {}, "without GPS a stale position would put the drone in the wrong place"


def test_location_on_the_local_network_is_allowed_by_the_station_once(monkeypatch):
    import starlink_runtime

    sent = []
    monkeypatch.setattr(starlink_runtime.sd, "exchange", lambda open_, message, answer, **kw: sent.append(message))
    rt = make()
    clock = [1000.0]
    rt._clock = lambda: clock[0]
    off = msg(sd.DISH_GET_STATUS, status_message() + msg(2000, vint(9, 3)))  # a config without location (field 2)
    Shell.answers[sd.GET_STATUS] = off
    rt.poll()
    assert sent == [sd.set_config_request(location_local=True)]
    assert rt.locationAccess == "enabling" and rt.locationHelp == ""
    clock[0] += 3
    rt.poll()
    assert len(sent) == 1, "asked once per drone"
    clock[0] += 10
    rt.poll()
    assert rt.locationAccess == "refused"
    assert "Розташування в локальній мережі" in rt.locationHelp
    Shell.answers[sd.GET_STATUS] = msg(sd.DISH_GET_STATUS, status_message() + msg(2000, vint(2, 1)))
    rt.poll()
    assert rt.locationAccess == "enabled" and len(sent) == 1


def test_set_config_location_request():
    body = sd.decode(sd.set_config_request(location_local=True))
    config = sd.decode(sd._message(body, sd.SET_CONFIG)[1][0])  # dish_set_config → its DishConfig
    assert config == {2: [1], 1002: [1]}


def test_a_viewer_never_logs_in_for_the_dish_of_a_drone_another_station_flies():
    """Bench, 2027-01-01: each login takes the camera's one core for a second or two; three at once as a viewer opened
    the flight took the pilot's second video from 25 to 5 fps."""
    rt = make()
    there, looks = {"c1"}, []
    rt.flown_elsewhere = lambda device_id: looks.append(device_id) or device_id in there
    rt.setActive(True)
    for _ in range(3):
        rt.poll()
    rt.refreshSkyMap()
    rt.explainOutage(3)
    assert Shell.opened == 0 and set(looks) == {"c1"}
    assert rt.elsewhere and not rt.available and rt.reason == sd_runtime.DISH_ELSEWHERE
    there.clear()  # the controls came here
    rt.poll()
    assert Shell.opened == 1 and rt.available and not rt.elsewhere
    there.add("c1")  # and went away again: nothing old is shown as the dish's state now
    asks = Shell.asks
    rt.poll()
    assert rt.elsewhere and not rt.available and Shell.asks == asks


def test_a_station_that_gets_the_drone_asks_its_dish_at_once_even_after_no_dish():
    rt = make()
    now, there = [100.0], set()
    rt._clock = lambda: now[0]
    rt.flown_elsewhere = lambda device_id: device_id in there
    Shell.fail = True
    rt.poll()
    there.add("c1")
    rt.poll()
    there.clear()
    Shell.fail = False
    now[0] += 3
    rt.poll()
    assert rt.available


def test_a_question_about_who_flies_that_fails_reads_the_dish_as_ever():
    rt = make()

    def broken(_device):
        raise RuntimeError

    rt.flown_elsewhere = broken
    rt.poll()
    assert rt.available


def test_the_dish_next_to_a_viewers_pc_is_read_as_ever():
    rt = StarlinkRuntime(Devices(), Connections(), Shell, run_async=False, ground_open=Shell("pc").open_tcp)
    Shell.opened = 0
    rt.flown_elsewhere = lambda device_id: True
    rt.poll()
    assert rt._ground_available and Shell.opened == 0


def test_what_was_said_about_the_camera_watched_before_is_not_said_about_the_next():
    rt = make()
    rt.flown_elsewhere = lambda device_id: device_id == "c1"
    rt.setActive(True)
    assert rt.elsewhere and rt.reason == sd_runtime.DISH_ELSEWHERE
    rt.setActive(False)
    rt._devices.activeId = "c2"
    rt.flyer_unknown = lambda device_id: True  # who flies it is not read yet
    rt.setActive(True)
    assert not rt.elsewhere and rt.reason != sd_runtime.DISH_ELSEWHERE


def test_while_who_flies_is_being_read_the_dish_waits_and_says_nothing():
    rt = make()
    unknown = {"c1"}
    rt.flyer_unknown = lambda device_id: device_id in unknown
    rt.setActive(True)
    assert Shell.opened == 0 and not rt.elsewhere and rt.reason != sd_runtime.DISH_ELSEWHERE
    unknown.clear()
    rt.poll()
    assert rt.available


def handed_over(**status):
    """This station flew, its dish said ``status``, then another station took the drone."""
    rt = make()
    there, told = set(), []
    rt.flown_elsewhere = lambda device_id: device_id in there
    rt.poll()
    rt._position = {"lat": 1.0, "lon": 2.0}
    rt._gate.observe(True, {**rt._data, **status})
    rt._safety, rt._safety_device = rt._gate.observe(True, {**rt._data, **status}), "c1"
    rt.safetyChanged.connect(told.append)
    there.add("c1")
    rt.poll()
    return rt, there, told


def test_after_a_handover_the_old_position_is_not_shown_as_the_drones():
    rt, _there, _told = handed_over()
    assert rt.elsewhere and rt.position == {}
    rt._apply_location({"lat": 1.0, "lon": 2.0})
    assert rt.position == {}, "an answer that was on its way"


def test_a_dish_s_ban_does_not_stay_with_the_station_that_watches():
    rt, there, told = handed_over(softwareUpdateState=3)
    assert not rt.safety["blocked"] and not told, "nobody said that the update is over"
    there.clear()
    Shell.fail = True
    rt.poll()
    assert rt.safety["blocked"], "back here and the dish is silent: it may still be restarting"
    Shell.fail = False
    rt.poll()
    assert rt.available and not rt.safety["blocked"], "it answers, and it is fine: no minute more"


def test_an_answer_of_the_dish_tells_the_screen_only_what_is_new():
    """O7: one signal for all made the screen read 24 values anew every 3 s, the picture stood 60-150 ms."""
    import fine_timer

    assert fine_timer.SWITCH_S >= 0.001, "less is no wait at all on Windows: waiting threads burn a core each"
    rt = make()
    rt.setActive(True)
    told = []
    for name in StarlinkRuntime.TOLD:
        getattr(rt, name + "Told").connect(lambda name=name: told.append(name))
    rt.changed.emit()
    told.clear()
    rt._apply(dict(rt._data))
    assert told == [], "the same answer again"
    rt._apply({**rt._data, "latencyMs": 77})
    assert told == ["status"] and rt.status["latencyMs"] == 77


def test_every_value_for_qml_has_its_own_signal():
    meta = StarlinkRuntime.staticMetaObject
    names = [meta.property(i) for i in range(meta.propertyOffset(), meta.propertyCount())]
    told = {p.name(): p.notifySignal().name().data().decode() for p in names if p.hasNotifySignal()}
    assert told == {name: name + "Told" for name in StarlinkRuntime.TOLD}


def test_a_value_read_in_between_is_told_again():
    """«armed» in the ban's message comes from the telemetry: on, read by one window, off again before the next answer."""
    rt = make()
    rt._telemetry = type("T", (), {"telemetry": {"connected": True, "armed": False}})()
    rt.changed.emit()
    told = []
    rt.safetyTold.connect(lambda: told.append(rt.safety["armed"]))
    rt._telemetry.telemetry = {"connected": True, "armed": True}
    assert rt.safety["armed"] is True
    rt._telemetry.telemetry = {"connected": True, "armed": False}
    rt.changed.emit()
    assert told == [False]
