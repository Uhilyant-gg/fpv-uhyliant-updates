"""«Камеру 2 не видно» (owner 2026-12-22): seen on this drone, not seen any more, by the looks the station makes anyway."""

import flight_recorder
import pytest
from second_camera import TEXT_GONE, TEXT_SEEN, SecondCamera


class Devices:
    activeId = ""
    items = [{"id": "c1", "displayName": "Квадрик", "openipcIdentity": {"firmwareNow": "Uhiles 2.1.47"}}]


class Bench:
    def __init__(self, path):
        self.path, self.now, self.lines = path, 0.0, []
        self.devices = Devices()
        self.boot()

    def boot(self):
        self.watch = SecondCamera(self.devices, self.path, clock=lambda: self.now, wall=lambda: 1000 + self.now)
        self.watch.noted.connect(lambda text, found: self.lines.append((text, dict(found))))

    def look(self, names, uptime=500, times=1):
        for _ in range(times):
            self.now += 5
            self.watch.look("c1", {"usb": names, "uptimeS": uptime})


@pytest.fixture
def bench(tmp_path):
    return Bench(tmp_path / "second-camera.json")


def test_a_camera_2_that_was_there_and_is_gone_is_said_until_the_pilot_ends_it(bench):
    bench.look([], times=5)
    assert bench.watch.missing == {} and bench.lines == [], "a drone that never had one"
    bench.look(["T2S Plus"], times=3)
    bench.look([])
    assert bench.watch.missing == {}, "one look proves nothing"
    bench.look([], times=4)
    assert bench.watch.missing == {"c1": TEXT_GONE}
    assert [t for t, _ in bench.lines] == [
        "Квадрик: камеру 2 видно",
        "Квадрик: камеру 2 не видно: дрон не бачить її USB-плату",
    ]
    assert bench.lines[1][1] == {"device": "T2S Plus", "firmware": "Uhiles 2.1.47", "seenAt": 1030, "goneAt": 1045}
    bench.boot()
    assert bench.watch.missing == {"c1": TEXT_GONE}, "kept over a restart of the station"
    bench.watch.forget("c1")
    bench.look([], times=4)
    bench.boot()
    bench.look([], times=4)
    assert bench.watch.missing == {}, "«Камери 2 більше немає»: never said again"
    bench.look(["Any UVC camera"])
    bench.look([], times=4)
    assert bench.watch.missing == {"c1": TEXT_GONE}, "plugged in again: remembered again"
    bench.look(["Any UVC camera"])
    assert bench.watch.missing == {}, "back by itself"


def test_a_camera_that_has_just_started_or_does_not_answer_says_nothing(bench):
    bench.look(["T2S Plus"])
    bench.look([], uptime=20, times=6)
    for _ in range(6):
        bench.now += 5
        bench.watch.look("c1", {})
        bench.watch.look_pip("c1", {"ok": True})
        bench.watch.look_pip("c1", {"httpStatus": 404})
    assert bench.watch.missing == {}


def test_each_flights_black_box_says_how_camera_2_stands(bench, monkeypatch):
    told, flight = [], {"now": None}
    monkeypatch.setattr(flight_recorder, "current", lambda: flight["now"])
    monkeypatch.setattr(flight_recorder, "recording", lambda: flight["now"] is not None)
    monkeypatch.setattr(
        flight_recorder, "event", lambda kind, text="", **data: told.append((kind, text, data["firmware"]))
    )
    there = {"ok": True, "usb": {"present": True, "name": "", "id": "534d:0021"}}
    gone = {"ok": True, "usb": {"present": False}}
    bench.watch.look_pip("c1", there)
    assert told == []
    bench.devices.activeId, flight["now"] = "c1", object()
    bench.watch.look_pip("c1", there)
    bench.watch.look_pip("c1", there)
    assert told == [("camera2", TEXT_SEEN, "Uhiles 2.1.47")]
    for _ in range(3):
        bench.now += 30
        bench.watch.look_pip("c1", gone)
    assert [t for _, t, _ in told] == [TEXT_SEEN, TEXT_GONE], "gone in flight"
    flight["now"] = object()
    bench.watch.look_pip("c1", gone)
    bench.watch.look_pip("c1", gone)
    assert [t for _, t, _ in told] == [TEXT_SEEN, TEXT_GONE, TEXT_GONE], "the next flight says it once"
    bench.devices.activeId = ""


def test_an_mjpg_camera_leaves_its_figures_in_the_flights_black_box(bench, monkeypatch):
    """Owner 2026-12-22: what the USB camera offers and what decoding it costs is read after the flight, not on the drone."""
    told, flight = [], {"now": object()}
    monkeypatch.setattr(flight_recorder, "current", lambda: flight["now"])
    monkeypatch.setattr(flight_recorder, "recording", lambda: False)
    monkeypatch.setattr(
        flight_recorder, "event", lambda kind, text="", **data: told.append(data) if "mjpg" in data else 0
    )
    offers = {"32c9:2004": "MJPG 640x512@50"}

    def look(why="", fps=25, **over):
        mjpg = {"half": False, "fps": fps, "ms": 9.1, "bad": 0, "why": why}
        bench.watch.look_pip("c1", {"ok": True, "usb": {"present": True}, "offers": offers, "mjpg": mjpg, **over})

    look()
    assert told == [], "another camera is flown"
    bench.devices.activeId = "c1"
    for _ in range(4):
        bench.now += 3
        look()
    assert len(told) == 1 and told[0]["offers"] == offers and told[0]["mjpg"]["ms"] == 9.1
    look(why="cpu", fps=12)
    look(why="cpu", fps=13)
    look(why="cpu", fps=0)
    assert [t["mjpg"]["fps"] for t in told] == [25, 12, 0], "every change of what holds it, not every figure"
    bench.now += 31
    look(why="cpu", fps=0)
    assert len(told) == 4, "and twice a minute"
    bench.watch.look_pip("c1", {"ok": True, "usb": {"present": True}})
    assert len(told) == 4, "a raw camera 2: nothing"
    bench.watch.look_pip("c1", {"ok": True, "usb": {"present": True}, "offers": offers})
    assert told[-1]["mjpg"] == {}, "refused: what it offers is still kept"
    flight["now"] = None
    look(why="heat")
    assert len(told) == 5
    bench.devices.activeId = ""


def test_an_unreadable_file_is_no_trouble(tmp_path):
    path = tmp_path / "second-camera.json"
    path.write_text('{"c1": {"seen": "x"}, "c2": 5, "c3": {"seen": 5, "gone": 6}}', encoding="utf-8")
    assert SecondCamera(Devices(), path).missing == {"c3": TEXT_GONE}


def test_another_device_in_its_place_is_the_one_remembered(bench):
    """A capture card, then a USB camera, then the card (owner 2026-12-22): the line is about the last one."""

    def pip(name, dev):
        bench.now += 3
        bench.watch.look_pip("c1", {"usb": {"present": bool(dev), "name": name, "id": dev}})

    bench.look(["USB Video: USB Video"])  # the home screen's look knows no id
    pip("USB Video", "534d:0021")
    pip("USB Video", "534d:0021")
    assert [t for t, _ in bench.lines] == ["Квадрик: камеру 2 видно"]
    pip("ircam-composite", "32c9:2004")
    pip("ircam-composite", "32c9:2004")
    assert bench.lines[-1] == (
        "Квадрик: камера 2 тепер інший USB-пристрій",
        {"device": "ircam-composite", "firmware": "Uhiles 2.1.47", "seenAt": 1014, "goneAt": 0},
    )
    assert len(bench.lines) == 2
    for _ in range(5):
        pip("", "")
    assert bench.lines[-1][1]["device"] == "ircam-composite"


def test_the_flight_bar_is_told_only_of_a_camera_2_the_drones_own_firmware_described(bench):
    assert bench.watch.had("c1") is False
    bench.look(["USB Video"])  # the home screen's read: a name only, any firmware
    assert bench.watch.had("c1") is False
    bench.watch.look_pip("c1", {"usb": {"present": True, "name": "ircam", "id": "32c9:2004"}})
    assert bench.watch.had("c1") is True
    bench.now += 60
    bench.watch.look_pip("c1", {"usb": {"present": False, "name": "", "id": ""}})
    bench.now += 60
    bench.watch.look_pip("c1", {"usb": {"present": False, "name": "", "id": ""}})
    assert bench.watch.missing and bench.watch.had("c1") is True, "gone: still the drone's camera 2"
    bench.boot()
    assert bench.watch.had("c1") is True, "kept across a restart of the station"
    bench.watch.forget("c1")  # «Не нагадувати»
    assert bench.watch.had("c1") is False
