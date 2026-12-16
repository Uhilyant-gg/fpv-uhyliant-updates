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
            elif key == "x":
                self.st.update(target=True, active=True, error="")
            elif key == "off":
                self.st.update(target=False, active=False, error="no-target")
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
        self.outside = False
        self.searchable = True
        self.size = 0.0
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
    assert not zone.available and agent.calls == [] and zone.message == ""
    zone, agent, clock = make(Agent())
    agent.missing = True
    zone.refresh()
    assert not zone.available and zone.mode == "off"
    assert zone.message == camera_zone.NO_ZONE_TEXT, "the zone's ⚙ says why: no second window of the station's"
    zone.refresh()
    assert len(agent.calls) == 1, "an image without the zone is asked again only after five minutes"
    clock.t += camera_zone.NO_ZONE_S + 1
    agent.missing = False
    zone.refresh()
    assert zone.available and zone.enabled and zone.mode == "camera"
    assert (
        agent.calls[-1] == "/api/v1/zone?off=1"
    ), "no target from before: the window opens only at a click on the video"
    assert not zone.active and not zone.wants_tracking()


def test_settings_go_to_the_camera():
    zone, agent, _ = make(Agent(enabled=False, active=False))
    zone.refresh()
    assert zone.mode == "off" and not zone.wants_tracking()
    modes = []
    zone.modeChanged.connect(modes.append)
    zone.setEnabled(True)
    assert agent.calls[-1] == "/api/v1/zone?enabled=1&off=1" and zone.enabled and modes == ["camera"]
    zone.setZoom(5.0)
    assert agent.calls[-1] == "/api/v1/zone?zoom=50" and zone.zoom == 5.0
    zone.setZoom(30)
    assert agent.calls[-1] == "/api/v1/zone?zoom=60", "at most ×6 (owner 2026-12-10)"
    zone.zoomBy(-2)
    assert agent.calls[-1] == "/api/v1/zone?zoom=50", "the wheel: half a step a notch"
    zone.setZoomFraction(0.0)
    assert agent.calls[-1] == "/api/v1/zone?zoom=20", "the remote's knob: ×2 … ×6"
    zone.setSize(70)
    assert agent.calls[-1] == "/api/v1/zone?size=50" and zone.size == 50
    zone.setSize(10)
    assert agent.calls[-1] == "/api/v1/zone?size=20", "at least 20 %"
    zone.setPlace("tl")
    assert agent.calls[-1] == "/api/v1/zone?place=tl" and zone.place == "tl"
    zone.setPlace("free")
    assert agent.calls[-1] == "/api/v1/zone?place=tl", "only the four corners"
    assert not hasattr(zone, "setFree")


def test_an_older_cameras_values_go_into_the_new_ranges_once():
    zone, agent, _ = make(Agent(size=15, zoom=80, place="free", wx=100, wy=700))
    zone.refresh()
    assert agent.calls[-1] == "/api/v1/zone?place=bl&size=20&zoom=60" or set(
        agent.calls[-1].partition("?")[2].split("&")
    ) == {"size=20", "zoom=60", "place=bl"}, agent.calls
    assert zone.size == 20 and zone.zoom == 6.0 and zone.place == "bl"
    n = len(agent.calls)
    zone.refresh()
    assert len(agent.calls) == n + 1, "only the poll: the camera took them"


def test_a_refused_value_puts_back_what_the_camera_had():
    zone, agent, _ = make()
    zone.refresh()
    agent.answer = False
    zone.setSize(45)
    assert zone.size == 30 and zone.message == "Камера не відповіла. Спробуйте ще раз"


def test_the_usb_picture_wins_and_the_zone_says_why():
    """Owner 2026-12-10: one zoom window, the camera's: when the camera cannot show it, only its ⚙ says why."""
    zone, agent, _ = make(Agent(active=False, error="usb-priority"))
    modes = []
    zone.modeChanged.connect(modes.append)
    zone.refresh()
    assert zone.mode == "problem" and not zone.wants_tracking() and modes == ["problem"]
    assert "USB-камера в пріоритеті" in zone.message and "вікні станції" not in zone.message
    agent.st.update(active=True, error="")
    zone.refresh()
    assert zone.mode == "camera" and modes == ["problem", "camera"]
    agent.st.update(active=False, error="no-target")
    zone.refresh()
    assert zone.mode == "camera" and zone.message == "", "no target yet is no problem: a click gives one"


def test_a_window_the_camera_cannot_draw_is_said_in_the_menu():
    """Real drone 2026-12-10: the camera's window stayed black (Uhiles 0.2.14). 0.2.16 takes it off with «no-picture»:
    the zone's ⚙ says so (no station window any more)."""
    zone, agent, _ = make(Agent(active=False, error="no-picture", pics=0, picErr=57))
    zone.refresh()
    assert zone.mode == "problem" and not zone.wants_tracking()
    assert zone.message.startswith("Камера не змогла намалювати зону у відео")


def test_a_right_click_picks_the_target_and_only_then_is_there_a_window():
    """Owner 2026-12-10: the zone shows ONLY a target. A left click picks it; the «Зона» tile is the switch."""
    tracker = Tracker()
    zone, agent, clock = make(Agent(enabled=False, active=False), tracker=tracker)
    zone.refresh()
    told = []
    zone.trackingChanged.connect(lambda: told.append(zone.wants_tracking()))
    zone.setEnabled(True)
    assert not zone.hasTarget and not zone.wants_tracking()
    zone.aim(0.2, 0.7)
    assert zone.hasTarget and zone.wants_tracking() and told == [True] and zone.aim_point() == (0.2, 0.7)
    zone.aim(1.5, -1)
    assert zone.aim_point() == (1.0, 0.0) and tracker.aimed[-1] == (1.0, 0.0), "followed: the tracker goes there"
    zone.clearTarget()
    zone._close_window()  # the off timer: the camera's window goes after RELEASE_HOLD_S
    assert not zone.hasTarget and told == [True, False] and agent.calls[-1] == "/api/v1/zone?off=1"
    assert tracker.shown is None, "no corner marks without a target"


def test_a_lost_target_is_searched_for_and_followed_again(qapp):
    """Owner 2026-12-11: lost INSIDE the frame (a dark or smeared frame, covered a moment) the target is held with no
    time-out: «шукаю…» while the tracker searches the whole frame; found again, the zone goes on by itself."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.5, 0.5)
    tracker.move(0.52, 0.5)
    tracker.lost = True
    tracker.move(0.52, 0.5)
    assert zone.hasTarget and zone.searching
    assert not zone.outside
    clock.t += 600.0
    zone._check_lost()
    assert zone.hasTarget and zone.searching, "still searched after 10 minutes: no time-out inside the frame"
    assert not zone._lost_timer.isActive()
    assert "off=1" not in agent.calls[-1]
    tracker.lost = False
    tracker.move(0.7, 0.3)  # found again elsewhere in the frame
    assert zone.hasTarget and not zone.searching
    zone._check_lost()
    assert zone.hasTarget
    zone._send_timer.stop()
    zone._send_target()  # the send gap's timer (no event loop here)
    assert targets(agent)[-1].startswith("/api/v1/zone?x=7000&y=3000"), "the camera follows it there"


def test_a_target_out_of_the_frame_is_released_after_two_seconds(qapp):
    """Owner 2026-12-11: the object left the camera's frame: «ціль за кадром» for OUT_S, then released and the window
    closes; back in time = taken up again."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.9, 0.5)
    tracker.lost = tracker.outside = True
    tracker.move(0.97, 0.5)
    assert zone.searching and zone.outside
    clock.t += camera_zone.OUT_S - 0.5
    zone._check_lost()
    assert zone.hasTarget, "still waited for"
    tracker.lost = tracker.outside = False
    tracker.move(0.93, 0.5)  # back in the frame: taken up again
    assert zone.hasTarget and not zone.searching and not zone.outside
    tracker.lost = True  # lost inside the frame first (no time-out) …
    tracker.move(0.95, 0.5)
    clock.t += 30.0
    zone._check_lost()
    assert zone.hasTarget and not zone.outside
    tracker.outside = True  # … then it left the frame: OUT_S from now
    tracker.move(0.99, 0.5)
    assert zone.outside
    clock.t += camera_zone.OUT_S + 0.01
    zone._check_lost()
    zone._close_window()  # the off timer
    assert not zone.hasTarget and not zone.searching and agent.calls[-1] == "/api/v1/zone?off=1"


def test_a_click_on_the_held_target_releases_it_and_elsewhere_captures_anew(qapp):
    """Owner 2026-12-11: a left click on another object = a new capture; on the held one = release."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.3, 0.6)
    tracker.move(0.32, 0.6)  # the object moved a little
    zone.aim(0.7, 0.2)  # another object
    assert zone.hasTarget and zone.aim_point() == (0.7, 0.2) and tracker.aimed[-1] == (0.7, 0.2)
    tracker.move(0.71, 0.21)
    zone.aim(0.71 + 0.005, 0.21)  # on it (the box is tiny: a little beside it counts)
    zone._close_window()  # the off timer: the camera's window goes after RELEASE_HOLD_S
    assert not zone.hasTarget and agent.calls[-1] == "/api/v1/zone?off=1"
    zone.aim(0.71, 0.21)  # released: the same place captures again
    assert zone.hasTarget


def test_a_click_beside_the_held_target_captures_the_other_object(qapp):
    """Owner 2026-12-11, «біля прицілу не захоплює»: the pilot aims the drone so the object is at the reticle (the
    picture's middle), where the held target often sits too. A click on an object 2 % of the width beside it released
    the target (the old 3 % radius, four times the 14-px mark) and captured nothing. Now only a click on the mark itself
    releases; beside it = a new capture."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.setMarkSize(0.0072)  # 1 m at 40 m through 120° (target_look.sideFraction)
    zone.refresh()
    zone.aim(0.5, 0.5)
    tracker.move(0.5, 0.5)
    zone.aim(0.52, 0.5)  # the object beside it, near the reticle
    assert zone.hasTarget and zone.aim_point() == (0.52, 0.5) and tracker.aimed[-1] == (0.52, 0.5)
    tracker.move(0.52, 0.5)
    zone.aim(0.52 + 0.006, 0.5)  # on its mark
    assert not zone.hasTarget
    # a bigger mark (the pilot's 4 m box) is hit wider
    zone.setMarkSize(0.029)
    zone.aim(0.5, 0.5)
    tracker.move(0.5, 0.5)
    zone.aim(0.52, 0.5)
    assert not zone.hasTarget


def test_a_click_on_a_searched_target_captures_it_anew(qapp):
    """Lost in the frame («шукаю…»): a click where the pilot sees it is «here it is», never a release."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.5, 0.5)
    tracker.lost = True
    tracker.move(0.5, 0.5)
    assert zone.searching
    tracker.lost = False
    zone.aim(0.503, 0.5)
    assert zone.hasTarget and not zone.searching and tracker.aimed[-1] == (0.503, 0.5)


def test_with_the_zone_off_a_capture_is_only_the_mark(qapp):
    """«Показувати зону (збільшення) при захваті» off (owner 2026-12-11): the target is captured and tracked, the
    camera's window never opens (its zone is switched off) and gets no target; on again = the window at once."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.setZoneWanted(False)
    assert agent.calls[-1] == "/api/v1/zone?enabled=0" and not zone.enabled
    before = len(agent.calls)
    zone.aim(0.4, 0.45)
    assert zone.hasTarget and zone.markOnly and zone.wants_tracking()
    tracker.move(0.42, 0.45)
    assert targets(agent) == [] and len(agent.calls) == before, agent.calls
    assert tracker.shown is not None, "the mark lies on the target"
    zone.refresh()  # the camera answers its zone is off: the target stays
    assert zone.hasTarget and zone.mode == "off"
    zone.setZoneWanted(True)
    assert zone.enabled and agent.calls[-1].startswith("/api/v1/zone?enabled=1&x=4200&y=4500"), agent.calls
    assert zone.hasTarget and not zone.markOnly


def test_with_the_zone_off_a_camera_without_a_zone_still_captures(qapp):
    """Only the mark needs no camera: an image without the zone (404) still holds a target."""
    tracker = Tracker()
    agent = Agent()
    agent.missing = True
    zone, agent, clock = make(agent, tracker=tracker)
    zone.setZoneWanted(False)
    zone.refresh()
    zone.aim(0.5, 0.5)
    assert zone.hasTarget and zone.wants_tracking() and zone.notice == ""


def test_a_camera_that_kept_its_zone_on_is_switched_off_when_only_the_mark_is_wanted(qapp):
    zone, agent, clock = make(Agent())
    zone.setZoneWanted(False)
    zone.refresh()
    assert agent.calls[-1] == "/api/v1/zone?enabled=0" and not zone.enabled


def test_a_click_on_plain_ground_closes_at_once(qapp):
    """Nothing to search for (no look of the target): the window closes after LOST_GRACE_S as before."""
    tracker = Tracker()
    tracker.searchable = False
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.5, 0.5)
    tracker.lost = True
    tracker.move(0.5, 0.5)
    clock.t += camera_zone.LOST_GRACE_S + 0.01
    zone._check_lost()
    assert not zone.hasTarget


def test_esc_or_a_click_on_the_window_release_a_searched_target_at_once(qapp):
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.5, 0.5)
    tracker.lost = True
    tracker.move(0.5, 0.5)
    assert zone.searching
    zone.clearTarget()
    zone._close_window()  # the off timer: the camera's window goes after RELEASE_HOLD_S
    assert not zone.hasTarget and not zone.searching and agent.calls[-1] == "/api/v1/zone?off=1"


def zooms(agent):
    return [c for c in agent.calls if "zoom=" in c]


def test_auto_zoom_makes_the_target_a_third_of_the_window(qapp, tmp_path):
    tracker = Tracker()
    tracker.size = 0.06
    agent = Agent()
    clock = Clock()
    zone = CameraZone(
        Devices(),
        Connections(),
        agent,
        tracker=tracker,
        run_async=False,
        poll_ms=0,
        clock=clock,
        store_path=tmp_path / "camera-zone.json",
    )
    zone.refresh()
    assert zone.autoZoom and zone.autoZoomNow and zone.zoomText == "×4"
    zone.aim(0.5, 0.5)
    tracker.move(0.5, 0.5)
    assert zooms(agent)[-1] == "/api/v1/zone?zoom=55" and zone.zoomText == "×5,5"
    # the pilot turns the wheel: «Авто» stops for this target
    zone.zoomBy(-1)
    assert zooms(agent)[-1] == "/api/v1/zone?zoom=50" and not zone.autoZoomNow and zone.autoZoom
    tracker.size = 0.2
    for _ in range(40):
        clock.t += 0.1
        tracker.move(0.5, 0.5)
    assert zooms(agent)[-1] == "/api/v1/zone?zoom=50", "the pilot's zoom stays"
    # a new target: «Авто» again
    zone.aim(0.4, 0.4)
    tracker.move(0.4, 0.4)
    assert zooms(agent)[-1] == "/api/v1/zone?zoom=20"
    # «вручну» is kept
    zone.setAutoZoom(False)
    assert not zone.autoZoom and not zone.autoZoomNow
    again = CameraZone(
        Devices(), Connections(), Agent(), run_async=False, poll_ms=0, store_path=tmp_path / "camera-zone.json"
    )
    assert again.autoZoom is False
    zone.aim(0.5, 0.5)
    tracker.size = 0.06
    tracker.move(0.5, 0.5)
    assert zooms(agent)[-1] == "/api/v1/zone?zoom=20", "manual: the station never zooms by itself"


def test_the_remotes_knob_at_rest_keeps_auto(qapp):
    tracker = Tracker()
    tracker.size = 0.06
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.5, 0.5)
    tracker.move(0.5, 0.5)
    zone.setZoomFraction(0.0)  # the knob's first value: where it happens to stand
    assert zone.autoZoomNow and zooms(agent)[-1] == "/api/v1/zone?zoom=55"
    zone.setZoomFraction(0.004)  # the same half step
    assert zone.autoZoomNow
    zone.setZoomFraction(0.5)  # the pilot turns it
    assert not zone.autoZoomNow and zooms(agent)[-1] == "/api/v1/zone?zoom=40"


def test_switched_off_the_target_is_gone():
    tracker = Tracker()
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.4)
    zone.setEnabled(False)
    assert not zone.hasTarget and agent.calls[-1] == "/api/v1/zone?enabled=0"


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
    zone.aim(0.5, 0.5)
    first = targets(agent)
    assert first == ["/api/v1/zone?x=5000&y=5000&vx=0&vy=0"], "the target at once when picked"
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
    assert targets(agent)[-1] == "/api/v1/zone?x=5200&y=5000&vx=0&vy=0", "lost: stands on the last good spot a moment"
    tracker.lost = False
    n = len(targets(agent))
    clock.t += 2
    tracker.move(0.52, 0.5)
    flush(zone, clock)
    assert len(targets(agent)) == n, "an unchanged still target is not sent again"


class FastAgent(Agent):
    """An agent that takes the target as type 6 (camera_agent.zone_target): every frame, no answer."""

    def __init__(self, fast=True, **over):
        super().__init__(**over)
        self.fast = fast
        self.datagrams = []

    def zone_fast_at(self, host):
        return self.fast

    def zone_target(self, host, x, y, vx=0, vy=0, off=False):
        if not self.fast:
            return False
        self.datagrams.append("off" if off else (x, y, vx, vy))
        return True


def test_an_agent_that_takes_type_6_gets_the_target_every_frame(qapp):
    tracker = Tracker()
    agent = FastAgent()
    zone, _, clock = make(agent, tracker=tracker)
    zone.refresh()
    zone.setAutoZoom(False)  # the send path alone (a zoom change's answer sends the target once more)
    zone.aim(0.5, 0.5)
    assert targets(agent) == ["/api/v1/zone?x=5000&y=5000&vx=0&vy=0"], "the first through the bridge: its answer opens"
    before = len(agent.datagrams)
    for i in range(1, 31):  # one second of frames at 30 a second
        clock.t += 1 / 30
        tracker.move(0.5 + i * 0.002, 0.5)
    assert len(agent.datagrams) - before == 30, "every tracked frame, no gap"
    assert len(targets(agent)) == 1 and not zone._send_timer.isActive(), "nothing through the bridge meanwhile"
    x, y, vx, vy = agent.datagrams[-1]
    # 0.002 of the width each 1/30 s = 0.06 a second → vx 600, sent LEAD_S ahead
    lead = round((0.56 + 0.06 * camera_zone.LEAD_S) * 10000)
    assert abs(vx - 600) <= 2 and abs(x - lead) <= 2 and y == 5000, agent.datagrams[-1]
    zone.clearTarget()
    zone._close_window()  # the off timer: the camera's window goes after RELEASE_HOLD_S
    assert agent.datagrams[-1] == "off" and agent.calls[-1] == "/api/v1/zone?off=1", "forgotten both ways"


def test_an_older_agent_keeps_the_bridge(qapp):
    tracker = Tracker()
    agent = FastAgent(fast=False)
    zone, _, clock = make(agent, tracker=tracker)
    zone.refresh()
    zone.aim(0.5, 0.5)
    for i in range(1, 7):
        clock.t += 1 / 30
        tracker.move(0.5 + i * 0.01, 0.5)
    assert agent.datagrams == [] and zone._send_timer.isActive(), "≤5 a second, the bridge's way"
    flush(zone, clock)
    assert len(targets(agent)) == 2 and "vx=" in targets(agent)[-1]


class Lines(QObject):
    line = Signal(object)


class TrackerAgent(FastAgent):
    """An agent that passes the camera's own tracker (lock / arm out, its lines back as cameraTarget)."""

    def __init__(self, **over):
        super().__init__(**over)
        self.sent = []
        self._lines = Lines()
        self.cameraTarget = self._lines.line

    def camera_tracker_at(self, host):
        return True

    def rtt_ms(self):
        return 40

    def zone_target(self, host, x, y, vx=0, vy=0, off=False, flags=0, age_ms=0):
        self.sent.append(("off",) if off else (x, y, flags, age_ms))
        return FastAgent.zone_target(self, host, x, y, vx, vy, off)


def camera_line(state, x, y):
    return {"state": state, "x": x, "y": y, "score": 0.9, "n": 1}


def test_the_camera_tracks_the_target_itself(qapp):
    """Owner 2026-12-15: the click only says where; the camera follows the target on its own frames, the station shows
    its box and state; the station's own tracker does not move it meanwhile."""
    tracker = Tracker()
    agent = TrackerAgent()
    zone, _, clock = make(agent, tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.6)
    lock = [s for s in agent.sent if len(s) == 4 and s[2] == camera_zone.ZONE_LOCK]
    assert lock == [(4000, 6000, camera_zone.ZONE_LOCK, int(camera_zone.LEAD_S * 1000) + 20)], agent.sent
    clock.t += 0.05
    agent.cameraTarget.emit(camera_line(1, 0.45, 0.6))
    assert zone._cam_live() and tracker.shown == (0.325, 0.475, 0.25, 0.25), "the box on the camera's place"
    n = len(agent.datagrams)
    tracker.move(0.9, 0.1)  # the station's own tracker drifted off: it does not lead now
    assert tracker.shown == (0.325, 0.475, 0.25, 0.25) and len(agent.datagrams) == n, "no target sent over it"
    assert "ціль веде камера" in zone.info
    clock.t += 0.05
    agent.cameraTarget.emit(camera_line(2, 0.45, 0.6))
    assert zone.searching and not zone.outside, "«шукаю…»: lost inside the frame"
    clock.t += 30
    agent.cameraTarget.emit(camera_line(2, 0.45, 0.6))
    zone._check_lost()
    assert zone.hasTarget, "searched for as long as it takes"
    agent.cameraTarget.emit(camera_line(3, 0.99, 0.6))
    assert zone.outside, "«ціль за кадром»"
    clock.t += 0.5
    agent.cameraTarget.emit(camera_line(1, 0.97, 0.6))
    assert not zone.searching, "back in the frame: taken up again"
    agent.cameraTarget.emit(camera_line(3, 0.99, 0.6))
    clock.t += 2.1
    agent.cameraTarget.emit(camera_line(0, 0.0, 0.0))
    zone._close_window()  # the off timer
    assert not zone.hasTarget and agent.sent[-1] == ("off",), "out 2 s: released here as on the camera"


def test_the_station_takes_over_when_the_camera_cannot(qapp):
    tracker = Tracker()
    agent = TrackerAgent()
    zone, _, clock = make(agent, tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.6)
    clock.t += 1
    agent.cameraTarget.emit(camera_line(0, 0.0, 0.0))  # refused (plain ground for it)
    assert not zone._cam
    tracker.move(0.42, 0.6)
    assert round(tracker.shown[0] + tracker.shown[2] / 2, 3) == 0.42, "the station's tracker leads"
    # held by the camera, then its answers stop (the link): the station's tracker leads again
    zone.aim(0.2, 0.3)
    clock.t += 0.05
    agent.cameraTarget.emit(camera_line(1, 0.21, 0.3))
    tracker.lost = True
    clock.t += camera_zone.CAM_STALE_S + 0.1
    zone._arm()
    assert not zone._cam and tracker.aimed[-1] == (0.21, 0.3), "its own starts where the camera last held it"
    tracker.lost = False
    tracker.move(0.25, 0.3)
    assert round(tracker.shown[0] + tracker.shown[2] / 2, 3) == 0.25


def test_the_camera_is_armed_only_while_the_capture_is_on(qapp):
    agent = TrackerAgent()
    zone, _, _ = make(agent)
    zone.refresh()
    zone._arm()
    assert agent.sent[-1][2] == camera_zone.ZONE_ARM
    n = len(agent.sent)
    zone.setCaptureOn(False)
    zone._arm()
    assert len(agent.sent) == n


def test_corner_marks_lie_on_what_the_camera_window_shows():
    tracker = Tracker()
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.3, 0.6)
    tracker.move(0.3, 0.6)
    assert tracker.shown == (0.175, 0.475, 0.25, 0.25)  # 4×: a quarter of the picture around the target
    assert zone.window == {"valid": True, "x": 880 / 1280, "y": 470 / 720, "w": 384 / 1280, "h": 216 / 720}


def test_no_swap_and_a_swap_kept_from_before_is_put_back(qapp):
    """Owner 2026-12-10 «тут ця кнопка не потрібна»: «Поміняти місцями» of the zone is gone. A camera that kept the
    zone full screen from before is put back once (the whole field big), and the target maps 1:1 to the field."""
    tracker = Tracker()
    zone, agent, clock = make(Agent(swap=True), tracker=tracker)
    assert not hasattr(zone, "swap") and not hasattr(zone, "swapped")
    zone.refresh()
    assert agent.calls[-1] == "/api/v1/zone?swap=0", agent.calls
    assert agent.st["swap"] is False
    zone.aim(0.3, 0.6)
    clock.t += 1
    tracker.move(0.3, 0.6)
    flush(zone, clock)
    assert targets(agent)[-1].startswith("/api/v1/zone?x=3000&y=6000")
    assert tracker.shown is not None


def test_the_menu_says_honestly_how_sharp_the_window_is():
    zone, agent, _ = make(Agent(zoom=60, zoomNow=60, native=40))
    zone.refresh()
    zone.aim(0.5, 0.5)
    assert "без втрати чіткості до ×4,0" in zone.info and "без нових деталей" in zone.info
    assert "розмитим" not in zone.info, "an older image says nothing about the ROI"
    agent.st["roiOn"] = False
    zone.refresh()
    assert "кодер не дав вікну більше бітів" in zone.info


def test_texts():
    assert problem_text(None) == "" and problem_text({"error": "no-target"}) == ""
    assert problem_text({"error": "overlay"}) == "Камера не змогла накласти вікно зони"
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


def test_the_station_has_no_zone_window_of_its_own(tmp_path):
    """Owner 2026-12-10: «вікна призумлювання 2, потрібно залишити 1, яке з камери». The «Зона» tile stays (it switches
    the camera's window), but nothing opens a zone window on the station, not even an old session's."""
    import json

    path = tmp_path / "w.json"
    path.write_text(json.dumps({"c1": {"session": [{"streamId": "zone", "x": 0.6, "y": 0.6, "w": 0.3}]}}), "utf-8")
    rt = ExtraWindowsRuntime(WinDevices(), Workspace(), path, runtime_factory=Runtime)
    assert not any(s["id"] == "zone" for s in rt.sources), "its tile is in the side panel's bottom group"
    assert rt.open("zone") == -1
    rt.restoreSession()
    assert rt.openCount == 0 and rt.live
    assert not hasattr(rt, "setZone") and not hasattr(rt, "zone_elsewhere")


def test_a_right_click_on_a_switched_off_zone_switches_it_on_with_the_target():
    """Owner 2.1.13: «не запускається натисканням правої кнопки» while the tile had it off. Now the click switches the
    zone on with its target in ONE request (no off=1 after it that could wipe the target), and the window opens."""
    tracker = Tracker()
    zone, agent, clock = make(Agent(enabled=False, active=False, target=False, error=""), tracker=tracker)
    zone.refresh()
    assert not zone.enabled
    zone.aim(0.25, 0.75)
    assert zone.enabled and zone.hasTarget and zone.wants_tracking() and zone.notice == ""
    sent = [c for c in agent.calls if c != "/api/v1/zone"]
    assert sent == ["/api/v1/zone?enabled=1&x=2500&y=7500&vx=0&vy=0"], sent
    tracker.move(0.25, 0.75)  # the tracker's first answer on the same spot: nothing sent twice
    clock.t += 1
    zone._send_timer.stop()
    zone._send_target()
    assert [c for c in agent.calls if c != "/api/v1/zone"] == sent


def test_a_right_click_that_opens_no_window_says_why(qapp):
    zone, agent, _ = make(Agent(missing=False))
    agent.missing = True
    zone.refresh()
    zone.aim(0.5, 0.5)
    assert zone.notice == camera_zone.NO_ZONE_TEXT, "an image without the zone"
    zone, agent, _ = make(Agent(ours=False))
    zone.refresh()
    zone.aim(0.5, 0.5)
    assert zone.notice == camera_zone.NO_ANSWER_TEXT, "no answer from the camera yet"
    zone, agent, _ = make(Agent(error="usb-swap", active=False))
    zone.refresh()
    zone.aim(0.5, 0.5)
    assert zone.mode == "problem" and "USB" in zone.notice
    zone, agent, _ = make(Agent(enabled=False, active=False))
    zone.refresh()
    agent.answer = False  # the switch-on gets no answer
    zone.aim(0.5, 0.5)
    assert not zone.enabled and not zone.hasTarget and zone.notice, zone.notice
    zone._notice_timer.timeout.emit()
    assert zone.notice == "", "gone after a moment"


def test_fast_wheel_steps_are_never_lost(qapp):
    """Drone test 2.1.13: fast scrolling over the zone window lost steps (a step while the last one was on its way to
    the camera was dropped). Every notch counts now: they go one after another."""
    zone, agent, _ = make()
    zone.refresh()
    zone.setAutoZoom(False)
    waiting = []
    real_run = zone._run
    zone._run = lambda *a: waiting.append(a)  # the camera answers later
    zone.zoomBy(1)  # ×4 → ×4,5 on its way
    zone.zoomBy(1)
    zone.zoomBy(1)  # ×5,5 wanted
    assert len(waiting) == 1
    while waiting:
        real_run(*waiting.pop(0))
    assert zone.zoom == 5.5 and [c for c in agent.calls if "zoom=" in c] == [
        "/api/v1/zone?zoom=45",
        "/api/v1/zone?zoom=55",
    ]


def test_the_capture_switch_flicked_fast_never_rebuilds_the_cameras_window_quickly(qapp):
    """The owner's drone, 2.1.25 (2026-12-15): the capture switch flicked middle ↔ up opened and took down the camera's
    window (hardware: VPE port 1 + an overlay) 8 times in 20 s and the camera froze whole (watchdog restart). A release
    within WINDOW_MIN_S of the opening waits; a capture meanwhile only moves the window; after a close the window comes
    back no sooner than REOPEN_S."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.setAutoZoom(False)
    zone.aim(0.5, 0.5)  # middle: capture → the window opens
    assert targets(agent) == ["/api/v1/zone?x=5000&y=5000&vx=0&vy=0"]
    opened = len(agent.calls)
    for _ in range(10):  # up, middle, up, middle… every half second, 10 s
        clock.t += 0.5
        zone.clearTarget()
        assert "/api/v1/zone?off=1" not in agent.calls[opened:], "released within WINDOW_MIN_S: the window still stands"
        assert zone._off_timer.isActive() and not zone.hasTarget
        clock.t += 0.5
        zone.aim(0.4, 0.6)
        assert zone.hasTarget and not zone._off_timer.isActive(), "captured again: the window only moves"
    zone.clearTarget()
    assert zone._off_timer.isActive() and zone._off_timer.interval() == int(camera_zone.RELEASE_HOLD_S * 1000) + 1
    clock.t += camera_zone.RELEASE_HOLD_S
    zone._close_window()  # the timer: up for RELEASE_HOLD_S, now the window goes
    assert agent.calls[-1] == "/api/v1/zone?off=1"
    sent = len(targets(agent))
    clock.t += 0.5
    zone.aim(0.3, 0.3)  # captured 0.5 s after the close: the window is not made again yet
    assert len(targets(agent)) == sent and zone._send_timer.isActive() and zone.hasTarget
    clock.t += camera_zone.REOPEN_S
    zone._send_target()  # the timer
    assert targets(agent)[-1] == "/api/v1/zone?x=3000&y=3000&vx=0&vy=0", "REOPEN_S after the close: the window comes"


def test_tracker_line_for_the_camera_window():
    """The camera ⚙ «Трекер цілі» (owner 2026-12-16): on / off, and the tracker's CPU only while the camera leads."""
    zone, _agent, clock = make()
    zone._camera = "c1"
    assert zone.trackerFor("c1") == {"on": True, "holding": False, "cpu": None, "here": True}
    zone._state = {"trk": {"cpu": 9.7}}
    zone._cam, zone._cam_held, zone._cam_at = True, True, clock()
    assert zone.trackerFor("c1") == {"on": True, "holding": True, "cpu": 9.7, "here": True}
    assert zone.trackerFor("c2") == {"on": True, "holding": False, "cpu": None, "here": False}, "another camera"
    zone.setCaptureOn(False)
    assert zone.trackerFor("c1")["on"] is False
