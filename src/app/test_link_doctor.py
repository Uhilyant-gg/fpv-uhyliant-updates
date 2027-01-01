import pytest
from PySide6.QtCore import QObject, Signal

from link_doctor import LinkDoctor, diagnose, internet_reachable


@pytest.mark.parametrize(
    ("kind", "stream", "internet", "reachable", "code", "text"),
    [
        ("starlink", None, False, None, "pc-offline", "Пропав інтернет на ПК пілота"),
        (
            "static",
            {"packets": 40},
            True,
            None,
            "no-picture",
            "Відео приходить, але не показується · чекаю повного кадру",
        ),
        ("starlink", None, True, True, "camera-silent", "Камера на зв’язку, але не надсилає відео"),
        (
            "starlink",
            None,
            True,
            False,
            "camera-unreachable",
            "Камера не відповідає · ймовірно, зник зв’язок Starlink на дроні",
        ),
        ("cloud", None, True, False, "camera-unreachable", "Камера не відповідає через WireGuard"),
        ("local", None, False, False, "camera-unreachable", "Камера не відповідає в локальній мережі"),
        ("static", {"packets": 0}, True, None, "no-packets", "Від камери не надходить жодного пакета відео"),
        ("starlink", None, None, None, "checking", "Визначаю причину…"),
    ],
)
def test_the_first_broken_link_is_named(kind, stream, internet, reachable, code, text):
    verdict = diagnose(kind, True, stream, internet, reachable)
    assert (verdict["code"], verdict["level"], verdict["text"]) == (code, "lost", text)


def test_local_flight_does_not_blame_the_internet():
    assert diagnose("local", True, None, False, True)["code"] == "camera-silent"


def test_warnings_while_the_video_plays():
    assert (
        diagnose("static", False, {"lossPct": 8.5, "jitterMs": 2})["text"]
        == "Втрачається 8,5% пакетів · канал перевантажений"
    )
    assert diagnose("static", False, {"lossPct": 0, "jitterMs": 45})["code"] == "jitter"
    assert diagnose("starlink", False, {"lossPct": 0, "cutPackets": 90})["text"] == "Зв’язок щойно уривався"
    assert (
        diagnose("starlink", False, {"lossPct": 0, "cutPackets": 5})["code"] == "cut"
    ), "0.5 s of ten packets a second"
    assert (
        diagnose("starlink", False, {"lossPct": 0, "cutPackets": 1})["code"] == "ok"
    ), "a pause of the video, not an outage"
    ok = diagnose("static", False, {"lossPct": 1.0, "cutPackets": 0, "jitterMs": 5})
    assert ok == {"code": "ok", "level": "ok", "text": ""}
    assert diagnose("starlink", False, None, False)["code"] == "ok", "video plays: nothing to blame"


def test_internet_check_tries_the_next_host():
    tried = []

    class Conn:
        def close(self):
            pass

    def connect(address, timeout):
        tried.append(address[0])
        if address[0] != "8.8.8.8":
            raise OSError
        return Conn()

    assert internet_reachable(connect=connect) is True and tried == ["1.1.1.1", "8.8.8.8"]
    assert internet_reachable(connect=lambda a, timeout: (_ for _ in ()).throw(OSError())) is False


class Monitor:
    lost = False


class Devices:
    activeId = "c1"


class Connections(QObject):
    changed = Signal()

    def __init__(self, kind):
        super().__init__()
        self.selected = {"c1": kind}
        self.statuses = {"c1": {kind: {"state": "available"}}}
        self.windows = []
        self.probes = []

    def relay_window(self, device_id):
        return self.windows.pop(0) if self.windows else None

    def probeSelected(self, device_id):
        self.probes.append(device_id)


class Clock:
    def __init__(self):
        self.now = 50.0

    def __call__(self):
        return self.now


def make(kind, internet=True):
    monitor, connections, clock = Monitor(), Connections(kind), Clock()
    checks = []

    def check():
        checks.append(clock.now)
        return internet

    doctor = LinkDoctor(monitor, Devices(), connections, internet_check=check, run_async=False, clock=clock)
    return doctor, monitor, connections, clock, checks


def test_a_restart_the_station_ordered_gets_no_cause_and_no_advice():
    """Bench 2.1.45, bug 1: the pilot restarted the camera himself in flight and read «виберіть «Через WireGuard» у ⚙
    камери» and «Обрив зв’язку · бік: …» in the events."""
    doctor, monitor, connections, clock, _ = make("local")
    connections.statuses["c1"]["cloud"] = {"state": "available"}
    lines = []
    doctor.outageRecorded.connect(lines.append)
    doctor.setActive(True)
    monitor.lost = monitor.cameraRestarting = True
    connections.statuses["c1"]["local"]["state"] = "unavailable"
    for _ in range(30):
        clock.now += 1
        doctor.evaluate()
    assert doctor.code == "camera-restart" and doctor.level == "lost", "the summary still knows there was no video"
    assert "WireGuard" not in doctor.text and "перезапускається" in doctor.text
    monitor.lost = False
    clock.now += 1
    doctor.evaluate()
    assert lines == ["Камера перезапускалась за командою станції: без відео 30 с"], lines
    # a camera that does not come back: the calm time is over, the usual cause and the advice are said again
    monitor.lost = True
    doctor.evaluate()
    monitor.cameraRestarting = False
    clock.now += 1
    doctor.evaluate()
    assert doctor.code == "camera-unreachable" and "виберіть" in doctor.text


def test_doctor_names_the_cause_when_the_link_is_lost():
    doctor, monitor, connections, clock, checks = make("starlink")
    doctor.evaluate()
    assert doctor.code == "ok" and checks == [], "nothing is checked off the flight screen"
    doctor.setActive(True)
    doctor.evaluate()
    assert doctor.code == "ok" and checks == [50.0]
    monitor.lost = True
    connections.statuses["c1"]["starlink"]["state"] = "unavailable"
    clock.now += 1
    doctor.evaluate()
    assert doctor.text == "Камера не відповідає · ймовірно, зник зв’язок Starlink на дроні"
    assert connections.probes == ["c1"], "the camera is pinged at once when the video is lost"
    clock.now += 1
    doctor.evaluate()
    assert connections.probes == ["c1"]
    clock.now += 1.5
    doctor.evaluate()
    assert connections.probes == ["c1", "c1"] and checks == [50.0, 53.5]


def test_doctor_blames_the_pc_when_its_internet_is_gone():
    doctor, monitor, connections, clock, checks = make("static", internet=False)
    doctor.setActive(True)
    monitor.lost = True
    doctor.evaluate()
    assert doctor.code == "pc-offline" and doctor.level == "lost"
    assert doctor.details["internet"] is False


def test_a_restarted_camera_stream_is_reopened_at_once():
    doctor, monitor, connections, clock, checks = make("static")
    retries = []
    doctor.retryNeeded.connect(lambda: retries.append(1))
    doctor.setActive(True)
    connections.windows = [{"packets": 30, "lossPct": 0.0, "jitterMs": 1, "kbps": 3000, "restarted": True}]
    doctor.evaluate()
    assert retries == [1]
    assert doctor.details["kbps"] == 3000 and doctor.details["hasStream"] is True


def test_local_flight_skips_the_internet_check():
    doctor, monitor, connections, clock, checks = make("local")
    doctor.setActive(True)
    doctor.evaluate()
    assert checks == []


def test_static_ip_is_judged_by_packets_not_by_an_old_status():
    doctor, monitor, connections, clock, checks = make("static")
    doctor.setActive(True)
    monitor.lost = True
    connections.windows = [{"packets": 0, "lossPct": 0.0, "jitterMs": 0, "kbps": 0, "restarted": False}]
    doctor.evaluate()
    assert doctor.text == "Від камери не надходить жодного пакета відео"
    assert connections.probes == [], "nothing to ping with a static IP"


class Starlink:
    def __init__(self):
        self.asked = []
        self.text = ""

    def warning(self):
        return self.text

    def explainOutage(self, seconds):
        self.asked.append(seconds)


def test_starlink_warns_while_flying_and_is_asked_after_a_dropout():
    monitor, connections, clock = Monitor(), Connections("starlink"), Clock()
    starlink = Starlink()
    doctor = LinkDoctor(
        monitor, Devices(), connections, internet_check=lambda: True, run_async=False, clock=clock, starlink=starlink
    )
    doctor.setActive(True)
    starlink.text = "Starlink: перешкода в небі зараз"
    doctor.evaluate()
    assert doctor.level == "warning" and doctor.text == "Starlink: перешкода в небі зараз"
    starlink.text = ""
    monitor.lost = True
    doctor.evaluate()
    clock.now += 7
    monitor.lost = False
    doctor.evaluate()
    assert starlink.asked == [7], "asked about the 7 seconds without video"


class Camera:
    def __init__(self):
        self.down = False
        self.text = ""

    def video_service_down(self):
        return self.down

    def warning(self):
        return self.text


def test_camera_health_names_its_own_causes():
    monitor, connections, clock = Monitor(), Connections("cloud"), Clock()
    camera = Camera()
    doctor = LinkDoctor(
        monitor, Devices(), connections, internet_check=lambda: True, run_async=False, clock=clock, camera=camera
    )
    doctor.setActive(True)
    camera.text = "Камера перевантажена · можливі посмикування відео"
    doctor.evaluate()
    assert (doctor.code, doctor.text) == ("camera-health", "Камера перевантажена · можливі посмикування відео")
    monitor.lost = True
    camera.down = True
    doctor.evaluate()
    assert doctor.code == "camera-service" and "Відеосервіс камери не працює" in doctor.text
    assert "живлення" not in doctor.text, "the camera may still start it again"
    clock.now += 19
    doctor.evaluate()
    assert "живлення" not in doctor.text
    clock.now += 2
    doctor.evaluate()
    assert doctor.text == "Відеосервіс камери не працює вже 21 с і сам не повернувся · станція перепідключає відео сама"
    camera.down = False
    doctor.evaluate()
    camera.down = True
    doctor.evaluate()
    assert "живлення" not in doctor.text, "a service that came back starts the count again"
    connections.statuses["c1"]["cloud"]["state"] = "unavailable"
    doctor.evaluate()
    assert doctor.code == "camera-unreachable", "an unreachable camera is not blamed on its service"


class FcLink:
    def __init__(self):
        self.on = False

    def alive(self):
        return self.on


def test_flight_controller_data_through_the_camera_proves_the_link_is_up():
    monitor, connections, clock = Monitor(), Connections("starlink"), Clock()
    fc = FcLink()
    doctor = LinkDoctor(
        monitor, Devices(), connections, internet_check=lambda: True, run_async=False, clock=clock, fc_link=fc
    )
    doctor.setActive(True)
    monitor.lost = True
    connections.statuses["c1"]["starlink"]["state"] = "unavailable"
    doctor.evaluate()
    assert doctor.code == "camera-unreachable"
    fc.on = True
    doctor.evaluate()
    assert doctor.code == "video-only" and "дані польотника надходять" in doctor.text


def test_a_full_cut_in_the_lan_is_not_the_servers_nor_the_drones():
    """Bench 2.1.53, F4: the LAN cut, everything silent. The first second said «дані польотника надходять» (data of 2 s
    before), then «Авто» tried WireGuard and the outage was the server's."""
    doctor, monitor, connections, clock, _ = make("local")
    data_at, lines = [clock.now], []
    doctor._fc_link = type(
        "Fc", (), {"alive": lambda self: clock.now - data_at[0] <= 2, "data_age": lambda self: clock.now - data_at[0]}
    )()
    connections.autoFor = lambda device_id: True
    doctor.outageRecorded.connect(lines.append)
    doctor.setActive(True)
    doctor.evaluate()
    monitor.lost = True
    clock.now += 1
    doctor.evaluate()
    assert "дані польотника" not in doctor.text, "they came before the loss"
    connections.statuses["c1"].update(local={"state": "unavailable"}, cloud={"state": "unavailable"})
    clock.now += 5
    doctor.evaluate()
    assert doctor.text == "Камера не відповідає в локальній мережі"
    connections.selected["c1"] = "cloud"  # «Авто» tries the next one, it is dead too
    clock.now += 1
    doctor.evaluate()
    assert doctor.text == "Камера не відповідає в локальній мережі"
    monitor.lost = False  # back by whatever way
    clock.now += 1
    doctor.evaluate()
    assert doctor.outages[-1]["side"] == "мережа" and "бік: мережа" in lines[-1], lines
    # The way «Авто» went to answers: the loss goes on there and is told by it.
    connections.statuses["c1"]["cloud"]["state"] = "unavailable"
    connections.selected["c1"] = "local"
    doctor.evaluate()
    monitor.lost = True
    clock.now += 1
    doctor.evaluate()
    connections.selected["c1"] = "cloud"
    connections.statuses["c1"]["cloud"]["state"] = "available"
    clock.now += 1
    doctor.evaluate()
    assert doctor.code == "camera-silent"
    # The controller's data that do come after the loss prove the way as before.
    connections.statuses["c1"]["cloud"]["state"] = "unavailable"
    clock.now += 3
    data_at[0] = clock.now
    doctor.evaluate()
    assert doctor.code == "video-only"


def test_an_old_no_of_the_video_service_is_not_the_cause_of_a_new_loss():
    """Bench 2.1.53, F1: the LAN was cut a minute after the service had been killed and had come back; the reason said
    «Відеосервіс камери не працює»."""
    doctor, monitor, connections, clock, _ = make("local")
    asked, answered = [], [clock.now - 40]

    class Asked(Camera):
        def ask_lost(self):
            asked.append(clock.now)

        def answer_age(self):
            return clock.now - answered[0]

    doctor._camera = Asked()
    doctor._camera.down = True
    doctor.setActive(True)
    monitor.lost = True
    clock.now += 1
    doctor.evaluate()
    assert doctor.code != "camera-service" and asked, "asked again instead"
    clock.now += 3
    answered[0] = clock.now - 1
    doctor.evaluate()
    assert doctor.code == "camera-service", "this «no» is about this loss"


def test_each_outage_is_recorded_with_the_side_it_happened_on():
    monitor, connections, clock = Monitor(), Connections("starlink"), Clock()
    starlink = Starlink()
    starlink.lastOutageCause = ""
    lines = []
    doctor = LinkDoctor(
        monitor,
        Devices(),
        connections,
        internet_check=lambda: True,
        run_async=False,
        clock=clock,
        starlink=starlink,
        wall_clock=lambda: "12:00:05",
    )
    doctor.outageRecorded.connect(lines.append)
    doctor.setActive(True)
    monitor.lost = True
    connections.statuses["c1"]["starlink"]["state"] = "unavailable"
    doctor.evaluate()
    clock.now += 12
    monitor.lost = False
    doctor.evaluate()
    assert doctor.outages[0]["side"] == "тарілка" and lines == [], "waits for the dish to say why"
    starlink.lastOutageCause = "Starlink працював — причина між Starlink і ПК (інтернет, WireGuard)"
    clock.now += 2
    doctor.evaluate()
    last = doctor.outages[-1]
    assert (last["time"], last["seconds"], last["side"]) == ("12:00:05", 12, "інтернет / сервер")
    assert lines == ["Обрив зв’язку 12 с · бік: інтернет / сервер · " + starlink.lastOutageCause]


def test_the_side_of_an_outage():
    from link_doctor import outage_side

    assert outage_side("pc-offline", "starlink") == "станція"
    assert outage_side("camera-silent", "cloud") == "дрон"
    assert outage_side("camera-unreachable", "cloud") == "інтернет / сервер"
    assert outage_side("checking", "static") == "не визначено"
    assert (
        outage_side("camera-unreachable", "starlink", "перешкода в небі (дерева, будівлі, корпус дрона)") == "тарілка"
    )


def test_the_doctor_gives_the_delay_in_parts_and_advice():
    doctor, monitor, connections, clock, _ = make("cloud")
    connections.statuses["c1"]["cloud"] = {"state": "available", "latencyMs": 180, "label": "180 мс · через сервер"}
    connections.windows = [{"packets": 100, "lossPct": 4.0, "jitterMs": 5, "kbps": 3000, "smoothingMs": 30}]

    class Meter:
        resultMs = 0

    doctor._video_delay = Meter()
    doctor.setActive(True)
    doctor.evaluate()
    split = doctor.delaySplit
    assert (split["channel"], split["pc"], split["total"], split["measured"], split["pcTimed"]) == (
        90,
        90,
        180,
        False,
        False,
    )

    class Probe:
        resultMs = 120

    doctor._decode_probe = Probe()
    connections.windows = [{"packets": 100, "lossPct": 4.0, "jitterMs": 5, "kbps": 3000, "smoothingMs": 30}]
    doctor.evaluate()
    assert (doctor.delaySplit["pc"], doctor.delaySplit["pcTimed"]) == (150, True), "the timed share + smoothing"
    assert doctor.advice[0].startswith("Втрачається 4% пакетів")
    monitor.lost = True
    doctor.evaluate()
    assert doctor.delaySplit == {}, "no delay while there is no video"
    doctor.setActive(False)
    assert doctor.advice == [] and doctor.delaySplit == {}


def test_an_answer_from_before_the_loss_is_no_advice():
    """Bench 2.1.46, 18:30:17: 4 s after the drone's power was cut the pilot read «камера на зв’язку: виберіть «Через
    WireGuard» у ⚙ камери»: that connection had answered before the cut."""
    doctor, monitor, connections, clock, _ = make("local")
    connections.statuses["c1"]["cloud"] = {"state": "available"}
    answered = {"local": clock.now, "cloud": clock.now}
    connections.answerAge = lambda device_id, kind: clock.now - answered[kind]
    doctor.setActive(True)
    clock.now += 3
    monitor.lost = True
    doctor.evaluate()
    assert "на зв’язку" not in doctor.text, "nor «Камера на зв’язку, але не надсилає відео»"
    clock.now += 4
    answered["local"] = clock.now
    connections.statuses["c1"]["local"]["state"] = "unavailable"
    doctor.evaluate()
    assert doctor.text == "Камера не відповідає в локальній мережі"
    clock.now += 2
    answered["cloud"] = clock.now  # it does answer there, after the loss: now it is worth choosing
    doctor.evaluate()
    assert "виберіть «" in doctor.text
    answered["local"], connections.statuses["c1"]["local"]["state"] = clock.now, "available"
    doctor.evaluate()
    assert doctor.code == "camera-silent"


def test_nothing_to_choose_when_the_station_goes_there_by_itself():
    """Bench 2.1.52: connection «WireGuard», the LAN used by itself, and the text still said «виберіть «Локальна мережа»»."""
    doctor, monitor, connections, clock, _ = make("cloud")
    connections.statuses["c1"].update(cloud={"state": "unavailable"}, local={"state": "available"})
    auto, allowed, moving = [True], {"local": True}, [""]
    connections.autoFor = lambda device_id: auto[0]
    connections.linkPrefsFor = lambda device_id: {"allowed": allowed}
    connections.switchingFor = lambda device_id: moving[0]
    doctor.setActive(True)
    monitor.lost = True

    def text():
        clock.now += 1
        doctor.evaluate()
        return doctor.text

    assert text() == "Камера не відповідає через WireGuard"
    allowed["local"] = False  # «Авто» may not take it: only the pilot can
    assert "виберіть «" in text()
    auto[0] = False
    assert "виберіть «" in text()
    moving[0] = "local"
    assert "виберіть «" not in text()


def test_local_chosen_but_the_camera_is_elsewhere_says_what_to_choose():
    """Owner 2026-12-11: Starlink BYPASS on — the router's LAN is gone, the camera answers over WireGuard. The station
    never switches the type (owner 2026-12-08); it says clearly what to choose."""
    doctor, monitor, connections, clock, _ = make("local")
    doctor.setActive(True)
    monitor.lost = True
    connections.statuses["c1"]["local"]["state"] = "unavailable"
    doctor.evaluate()
    assert doctor.text == "Камера не відповідає в локальній мережі", "no other way known: as before"
    connections.statuses["c1"]["cloud"] = {"state": "available"}
    connections.labelFor = lambda device_id, kind: {"cloud": "Через WireGuard", "starlink": "IPv6"}[kind]
    clock.now += 1
    doctor.evaluate()
    assert doctor.text.startswith("Камери немає в локальній мережі ПК")
    assert "виберіть «Через WireGuard» у ⚙ камери" in doctor.text
    assert connections.selected["c1"] == "local", "never switched by the station"
    monitor.lost = False
    clock.now += 1
    doctor.evaluate()
    assert doctor.code == "ok"


def _outage(packets_by_second):
    """One outage on the local network; ``packets_by_second`` = the video's packets in each lost second."""
    doctor, monitor, connections, clock, _ = make("local")
    doctor.setActive(True)
    monitor.lost = True
    said = []
    for packets in packets_by_second:
        connections.statuses["c1"]["local"]["state"] = "unavailable" if not packets else "available"
        connections.windows = [{"packets": packets}]
        clock.now += 1
        doctor.evaluate()
        said.append((doctor.code, list(doctor.cameraAdvice)))
    monitor.lost = False
    clock.now += 1
    doctor.evaluate()
    return doctor.outages[-1], said


def test_a_cut_link_coming_back_is_not_the_cameras_fault():
    """Bench 2.1.51 (L): a network cut was recorded «бік: камера», for the second in which packets were back and the
    first full frame not yet."""
    entry, said = _outage([0, 0, 0, 400])
    assert entry["side"] != "камера" and "показується" not in entry["cause"], entry
    assert said[-1] == ("picture-wait", []), said[-1]
    # Packets all the way and no whole frame: that is the camera's.
    entry, said = _outage([400, 400, 400])
    assert entry["side"] == "камера" and said[-1][0] == "no-picture" and said[-1][1], (entry, said[-1])
