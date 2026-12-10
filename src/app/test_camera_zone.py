"""«Зона» composed on the camera (camera_zone.py, owner 2026-12-10)."""

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_journal
import camera_zone
from camera_zone import CameraZone, problem_text
from extra_windows import ExtraWindowsRuntime


class Devices:
    activeId = "cam"


class Connections:
    def control_host(self, camera):
        return "10.0.0.2"


def state(**over):
    st = {
        "ok": True,
        "enabled": True,
        "swap": False,
        "size": 30,
        "zoom": 40,
        "place": "br",
        "wx": 0,
        "wy": 0,
        "roi": -6,
        "active": True,
        "target": True,
        "usb": False,
        "fps": 30.0,
        "cpu": 6.5,
        "win": [880, 470, 384, 216],
        "frame": [1280, 720],
        "in": [2592, 1458],
        "native": 67,
        "zoomNow": 40,
        "crop": [972, 546, 648, 364],
        "fmt": "rgb565",
        "error": "",
        "httpStatus": 200,
    }
    st.update(over)
    return st


class Agent:
    """The camera's /api/v1/zone through the agent, as uh_zone.c answers it."""

    def __init__(self, ours=True, **over):
        self.ours = ours
        self.calls = []
        self.st = state(**over)
        self.answer = True
        self.missing = False

    def runs_ours_at(self, host):
        return self.ours

    def encoder_json(self, host, path):
        self.calls.append(path)
        if not self.answer:
            return None
        if self.missing:
            return {"httpStatus": 404}
        query = path.partition("?")[2]
        for item in filter(None, query.split("&")):
            key, _, value = item.partition("=")
            if key in ("enabled", "swap"):
                self.st[key] = value == "1"
            elif key == "place":
                self.st[key] = value
            elif key == "zoom" and not 20 <= int(value) <= 80:
                return {"ok": False, "error": "bad zoom", "httpStatus": 400}
            elif key in ("size", "zoom", "wx", "wy"):
                self.st[key] = int(value)
        if "zoom=" in path and not self.st["swap"]:
            self.st["zoomNow"] = self.st["zoom"]
        if "swap=1" in path:
            self.st["zoomNow"] = min(self.st["zoom"], 20)
        return dict(self.st)


class Tracker(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.x, self.y = 0.5, 0.5
        self.following, self.lost = True, False
        self.aimed = []
        self.shown = None

    def move(self, x, y):
        self.x, self.y = x, y
        self.changed.emit()

    def aim(self, x, y):
        self.aimed.append((round(x, 3), round(y, 3)))

    def setShown(self, x, y, w, h):
        self.shown = (round(x, 3), round(y, 3), round(w, 3), round(h, 3))

    def clearShown(self):
        self.shown = None


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make(agent=None, tracker=None):
    agent = agent or Agent()
    clock = Clock()
    zone = CameraZone(Devices(), Connections(), agent, tracker=tracker, run_async=False, poll_ms=0, clock=clock)
    return zone, agent, clock


def targets(agent):
    return [c for c in agent.calls if "x=" in c]


def test_shown_only_on_a_firmware_with_the_zone():
    zone, agent, _ = make(Agent(ours=False))
    zone.refresh()
    assert not zone.available and agent.calls == []
    zone, agent, clock = make(Agent())
    agent.missing = True
    zone.refresh()
    assert not zone.available and zone.mode == "off"
    zone.refresh()
    assert len(agent.calls) == 1, "an image without the zone is asked again only after five minutes"
    clock.t += camera_zone.NO_ZONE_S + 1
    agent.missing = False
    zone.refresh()
    assert zone.available and zone.enabled and zone.active and zone.mode == "camera" and zone.takes_zone()


def test_settings_go_to_the_camera():
    zone, agent, _ = make(Agent(enabled=False, active=False))
    zone.refresh()
    assert zone.mode == "off" and not zone.takes_zone()
    modes = []
    zone.modeChanged.connect(modes.append)
    zone.setEnabled(True)
    assert agent.calls[-1] == "/api/v1/zone?enabled=1" and zone.enabled and modes == ["camera"]
    zone.setZoom(6.0)
    assert agent.calls[-1] == "/api/v1/zone?zoom=60" and zone.zoom == 6.0
    zone.setZoom(30)
    assert agent.calls[-1] == "/api/v1/zone?zoom=80", "at most 8×"
    zone.setSize(70)
    assert agent.calls[-1] == "/api/v1/zone?size=50" and zone.size == 50
    zone.setPlace("tl")
    assert agent.calls[-1] == "/api/v1/zone?place=tl" and zone.place == "tl"
    zone.setPlace("middle")
    assert agent.calls[-1] == "/api/v1/zone?place=tl", "only the four corners"
    zone.setFree(0.4, 0.25)
    assert agent.calls[-1] == "/api/v1/zone?place=free&wx=400&wy=250" and zone.place == "free"


def test_a_refused_value_puts_back_what_the_camera_had():
    zone, agent, _ = make()
    zone.refresh()
    agent.answer = False
    zone.setSize(45)
    assert zone.size == 30 and zone.message == "Камера не відповіла. Спробуйте ще раз"


def test_the_usb_picture_wins_and_the_station_window_takes_over():
    zone, agent, _ = make(Agent(active=False, error="usb-priority"))
    modes = []
    zone.modeChanged.connect(modes.append)
    zone.refresh()
    assert zone.mode == "fallback" and not zone.takes_zone() and modes == ["fallback"]
    assert "USB-камера в пріоритеті" in zone.message
    agent.st.update(active=True, error="")
    zone.refresh()
    assert zone.mode == "camera" and modes == ["fallback", "camera"]
    agent.st.update(active=False, error="no-target")
    zone.refresh()
    assert zone.mode == "camera" and zone.message == "", "no target yet is no problem: a right click gives one"


def test_a_window_the_camera_cannot_draw_goes_to_the_station():
    """Real drone 2026-12-10: the camera's window stayed black (Uhiles 0.2.14). 0.2.16 takes it off with «no-picture»:
    the station's own zone window shows the zone instead."""
    zone, agent, _ = make(Agent(active=False, error="no-picture", pics=0, picErr=57))
    zone.refresh()
    assert zone.mode == "fallback" and not zone.takes_zone()
    assert zone.message == "Камера не змогла намалювати зону у відео: зона — у вікні станції"


@pytest.fixture
def qapp():
    return QCoreApplication.instance() or QCoreApplication([])


def flush(zone, clock):
    """The send timer's turn came."""
    clock.t += camera_zone.SEND_GAP_S
    zone._send_timer.stop()
    zone._send_target()


def test_the_tracked_target_goes_to_the_camera_with_its_motion(qapp):
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    first = targets(agent)
    assert first == ["/api/v1/zone?x=5000&y=5000&vx=0&vy=0"], "the target at once when the camera takes the zone"
    clock.t += 0.05
    tracker.move(0.52, 0.5)  # too soon: waits for its turn
    assert len(targets(agent)) == 1 and zone._send_timer.isActive()
    flush(zone, clock)
    sent = targets(agent)[-1]
    # 0.02 of the width in 0.05 s → 0.4 a second; half of it taken at once (smoothed), sent ahead by LEAD_S
    assert "vx=2000" in sent and "x=5440" in sent, sent
    clock.t += 0.3
    tracker.lost = True
    tracker.move(0.52, 0.5)
    flush(zone, clock)
    assert targets(agent)[-1] == "/api/v1/zone?x=5200&y=5000&vx=0&vy=0", "lost: the zone stands on the last good spot"
    n = len(targets(agent))
    clock.t += 2
    tracker.move(0.52, 0.5)
    flush(zone, clock)
    assert len(targets(agent)) == n, "an unchanged still target is not sent again"


def test_corner_marks_lie_on_what_the_camera_window_shows():
    tracker = Tracker()
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    tracker.move(0.3, 0.6)
    assert tracker.shown == (0.175, 0.475, 0.25, 0.25)  # 4×: a quarter of the picture around the target
    assert zone.window == {"valid": True, "x": 880 / 1280, "y": 470 / 720, "w": 384 / 1280, "h": 216 / 720}


def test_swapped_the_tracker_starts_anew_on_the_zone_picture_and_maps_back(qapp):
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    clock.t += 1
    tracker.move(0.3, 0.6)
    flush(zone, clock)
    assert targets(agent)[-1].startswith("/api/v1/zone?x=3000&y=6000")
    zone.swap()
    assert zone.swapped and tracker.aimed[-1] == (0.5, 0.5), "the target is in the middle of the zone picture"
    assert tracker.shown is None, "no corner marks: the main picture is the zone"
    # 2× (capped at the sensor's detail): the ground a tenth of the picture to the right = a twentieth of the field
    clock.t += 1
    tracker.following = False  # just aimed: no speed yet
    tracker.move(0.6, 0.5)
    flush(zone, clock)
    assert targets(agent)[-1] == "/api/v1/zone?x=3500&y=6000&vx=0&vy=0", targets(agent)[-1]
    clock.t += 1
    zone.swap()
    assert not zone.swapped
    assert tracker.aimed[-1] == (0.35, 0.6), "back on the whole field, where the target is"
    assert tracker.shown is not None


def test_texts():
    assert problem_text(None) == "" and problem_text({"error": "no-target"}) == ""
    assert "у вікні станції" in problem_text({"error": "overlay"})
    assert "(weird)" in problem_text({"error": "weird"})


def test_the_journal_keeps_one_line_for_the_targets():
    assert camera_journal.describe("/api/v1/zone?x=5120&y=4300&vx=-120&vy=0") == "/api/v1/zone?ціль"
    assert camera_journal.describe("/api/v1/zone?zoom=40") == "/api/v1/zone?zoom=40"


class WinDevices(QObject):
    changed = Signal()
    streamsChanged = Signal()
    activeId = "c1"
    activeStreams = [{"id": "main", "name": "Основний", "kind": "main", "enabled": True}]


class Workspace(QObject):
    changed = Signal()
    state = {"primaryId": "main"}


class Runtime(QObject):
    changed = Signal()
    host_resolver = None

    def prepare(self, stream_id):
        return True

    def stop(self):
        pass


def test_a_right_click_only_aims_when_the_camera_shows_the_zone(tmp_path):
    rt = ExtraWindowsRuntime(WinDevices(), Workspace(), tmp_path / "w.json", runtime_factory=Runtime)
    on_camera = {"v": True}
    rt.zone_elsewhere = lambda: on_camera["v"]
    aimed = []
    rt.zoneAimed.connect(lambda x, y: aimed.append((x, y)))
    assert rt.setZone(0.2, 0.7) == -1 and not rt.zoneOpen and aimed == [(0.2, 0.7)]
    on_camera["v"] = False
    assert rt.setZone(0.3, 0.7) >= 0 and rt.zoneOpen, "the station's own window when the camera cannot"
    rt.suspend()
    on_camera["v"] = True
    rt.restoreSession()
    assert not rt.zoneOpen and rt.live, "the camera's window shows it: the station's is not opened again"
