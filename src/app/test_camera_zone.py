"""«Захват цілі» with the camera (camera_zone.py, owner 2026-12-16): right click toggles, the radio's switch has
priority, «Вести об'єкт» / «Точка на екрані», the ROI place for the camera's encoder; no «Зона» window."""

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_journal
import camera_zone
from camera_zone import CameraZone


class Devices:
    activeId = "cam"


class Connections:
    def control_host(self, camera):
        return "10.0.0.2"


def state(**over):
    st = {
        "ok": True,
        "enabled": False,
        "swap": False,
        "roi": 0,
        "active": False,
        "target": False,
        "roiOn": False,
        "error": "",
        "frame": [1280, 720],
        "trk": {"s": 0, "x": 0, "y": 0, "q": 0, "cpu": 0.0, "fps": 0.0, "m": "", "e": ""},
        "httpStatus": 200,
    }
    st.update(over)
    return st


class Lines(QObject):
    line = Signal(object)


class Agent:
    """The camera's /api/v1/zone through the agent's bridge (as uh_zone.c answers it), the type 6 fast path and the
    camera's own tracker's lines (cameraTarget)."""

    def __init__(self, ours=True, tracker=True, **over):
        self.ours = ours
        self.tracker = tracker
        self.calls = []
        self.sent = []
        self.st = state(**over)
        self.answer = True
        self.missing = False
        self._lines = Lines()
        self.cameraTarget = self._lines.line

    def runs_ours_at(self, host):
        return self.ours

    def camera_tracker_at(self, host):
        return self.tracker

    def rtt_ms(self):
        return 40

    def zone_target(self, host, x, y, vx=0, vy=0, off=False, flags=0, age_ms=0):
        self.sent.append(("off",) if off else (x, y, flags, age_ms))
        return True

    def encoder_json(self, host, path):
        self.calls.append(path)
        if not self.answer:
            return None
        if self.missing:
            return {"httpStatus": 404}
        query = dict(item.partition("=")[::2] for item in filter(None, path.partition("?")[2].split("&")))
        for key in ("enabled", "swap"):
            if key in query:
                self.st[key] = query[key] == "1"
        if "roi" in query:
            self.st["roi"] = int(query["roi"])
        if query.get("pt") == "1" and self.st["roi"]:
            self.st["roiOn"] = True
        if "off" in query:
            self.st["roiOn"] = False
            self.st["target"] = False
            self.st["trk"] = dict(self.st["trk"], s=0, x=0, y=0)
        return dict(self.st)


class Tracker(QObject):
    """The station's own tracker (zone_tracker.ZoneTrackerRuntime) as camera_zone sees it."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.x, self.y = 0.5, 0.5
        self.following, self.lost = True, False
        self.outside = False
        self.searchable = True
        self.aimed = []
        self.shown = None
        # whether the big view's frames reach it (zone_tracker.can_track): False = the camera's tracker is the
        # fallback (the tests above); True = the station leads alone (owner 2026-12-17, «Б»)
        self.frames = False

    def can_track(self):
        return self.frames

    def move(self, x, y):
        self.x, self.y = x, y
        self.changed.emit()

    def aim(self, x, y):
        self.aimed.append((round(x, 3), round(y, 3)))

    def setShown(self, x, y, w, h):
        self.shown = (round(x, 3), round(y, 3), round(w, 3), round(h, 3))

    def clearShown(self):
        self.shown = None


def middle(tracker):
    """Where the frame on the video stands (the middle of `shown`)."""
    x, y, w, h = tracker.shown
    return round(x + w / 2, 3), round(y + h / 2, 3)


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture
def qapp():
    return QCoreApplication.instance() or QCoreApplication([])


def make(agent=None, tracker=None):
    agent = agent or Agent()
    clock = Clock()
    zone = CameraZone(Devices(), Connections(), agent, tracker=tracker, run_async=False, poll_ms=0, clock=clock)
    return zone, agent, clock


def locks(agent):
    return [s for s in agent.sent if len(s) == 4 and s[2] == camera_zone.ZONE_LOCK]


def arms(agent):
    return [s for s in agent.sent if len(s) == 4 and s[2] == camera_zone.ZONE_ARM]


def points(agent):
    return [c for c in agent.calls if "pt=" in c]


def camera_line(state, x, y):
    return {"state": state, "x": x, "y": y, "score": 0.9, "n": 1}


# --- the mouse: right click toggles in any switch position, every switch move wins -------------------------------------------------
def test_a_right_click_captures_and_the_next_one_releases(qapp):
    """Owner 2026-12-16: nothing held → the right click captures at the click point; held → it releases."""
    tracker = Tracker()
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    zone.click(0.25, 0.75)
    assert zone.hasTarget and middle(tracker) == (0.25, 0.75)
    assert locks(agent) == [(2500, 7500, camera_zone.ZONE_LOCK, int(camera_zone.LEAD_S * 1000) + 20)]
    zone.click(0.9, 0.1)  # anywhere: a held target is released, nothing new captured
    assert not zone.hasTarget and tracker.shown is None
    assert agent.sent[-1] == ("off",) and agent.calls[-1] == "/api/v1/zone?off=1", "the camera forgets it both ways"
    zone.click(0.6, 0.4)
    assert zone.hasTarget and middle(tracker) == (0.6, 0.4)


def test_the_mouse_works_in_any_switch_position_and_every_move_wins(qapp):
    """Owner 2026-12-16 (second decision): the right click captures / releases whatever position the switch stands
    in; every MOVE of the switch wins over the last click (middle = capture at the centre, up = release)."""
    tracker = Tracker()
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    zone.clearTarget()  # the switch moved up: released
    zone.click(0.3, 0.3)  # it stays up: the mouse still captures
    assert zone.hasTarget and middle(tracker) == (0.3, 0.3), "the switch up does not block the mouse"
    zone.aim(0.5, 0.5)  # the switch moved into the middle: it wins over the click
    assert zone.hasTarget and middle(tracker) == (0.5, 0.5) and locks(agent)[-1][:2] == (5000, 5000)
    zone.click(0.2, 0.2)  # it stays in the middle: a right click releases the switch's target
    assert not zone.hasTarget
    zone.click(0.7, 0.6)  # … and the next one points it again
    assert zone.hasTarget and middle(tracker) == (0.7, 0.6)
    zone.clearTarget()  # the switch moved up: it wins again
    assert not zone.hasTarget and agent.calls[-1] == "/api/v1/zone?off=1"


# --- «Вести об'єкт» ------------------------------------------------------------------------------------------------
def test_track_mode_the_camera_follows_the_target_itself(qapp):
    """The click only says where; the camera follows the target on its own frames, the station
    shows the frame and its state; the station's own tracker does not move it meanwhile."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.6)
    assert zone.wants_tracking() and zone.kind == "track"
    clock.t += 0.05
    agent.cameraTarget.emit(camera_line(1, 0.45, 0.6))
    assert zone._cam_live() and middle(tracker) == (0.45, 0.6), "the frame on the camera's place"
    tracker.move(0.9, 0.1)  # the station's own tracker drifted off: it does not lead now
    assert middle(tracker) == (0.45, 0.6)
    assert points(agent) == [], "no place sent: no ROI (it made the picture worse)"
    assert "об’єкт веде камера" in zone.info
    agent.cameraTarget.emit(camera_line(2, 0.45, 0.6))
    assert zone.searching and not zone.outside, "«шукаю…»: lost inside the frame"
    clock.t += 30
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
    assert not zone.hasTarget and agent.sent[-1] == ("off",), "out 2 s: released here as on the camera"


def test_track_mode_the_station_leads_and_the_camera_is_told_nothing(qapp):
    """The camera refused (plain ground for it, an older firmware without its tracker): the station's tracker leads.
    The camera gets no place for an encoder ROI (owner's E3822A 2026-12-16: the ROI made the frame grainy and froze
    the rest of the picture), so nothing goes over the link while the frame moves."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.6)
    clock.t += 1
    agent.cameraTarget.emit(camera_line(0, 0.0, 0.0))  # refused
    n = len(agent.calls)
    tracker.move(0.42, 0.6)
    tracker.move(0.6, 0.3)
    assert middle(tracker) == (0.6, 0.3), "the station's tracker leads"
    assert not zone._cam and points(agent) == [] and len(agent.calls) == n


def test_track_mode_a_silent_camera_hands_the_lead_back(qapp):
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.2, 0.3)
    clock.t += 0.05
    agent.cameraTarget.emit(camera_line(1, 0.21, 0.3))
    tracker.lost = True
    clock.t += camera_zone.CAM_STALE_S + 0.1
    zone._arm()
    assert not zone._cam and tracker.aimed[-1] == (0.21, 0.3), "its own starts where the camera last held it"
    tracker.lost = False
    tracker.move(0.25, 0.3)
    assert middle(tracker) == (0.25, 0.3)


def test_track_mode_out_of_the_frame_is_released_after_two_seconds(qapp):
    tracker = Tracker()
    zone, agent, clock = make(Agent(tracker=False), tracker=tracker)
    zone.refresh()
    zone.aim(0.9, 0.5)
    tracker.lost = tracker.outside = True
    tracker.move(0.97, 0.5)
    assert zone.searching and zone.outside
    clock.t += camera_zone.OUT_S + 0.01
    zone._check_lost()
    assert not zone.hasTarget and agent.calls[-1] == "/api/v1/zone?off=1"


def test_a_click_on_plain_ground_is_let_go(qapp):
    tracker = Tracker()
    zone, _, clock = make(Agent(tracker=False), tracker=tracker)
    zone.refresh()
    zone.aim(0.5, 0.5)
    tracker.following, tracker.searchable, tracker.lost = False, False, True
    tracker.move(0.5, 0.5)
    clock.t += camera_zone.LOST_GRACE_S + 0.01
    zone._check_lost()
    assert not zone.hasTarget


def test_the_camera_is_armed_only_for_a_followed_capture(qapp):
    zone, agent, _ = make()
    zone.refresh()
    zone._arm()
    assert len(arms(agent)) == 1
    zone.setCaptureOn(False)
    zone._arm()
    assert len(arms(agent)) == 1, "the capture off: not armed"
    zone.setCaptureOn(True)
    zone.setMode("point")
    zone._arm()
    assert len(arms(agent)) == 2, "(armed once when switched on)"
    zone._arm()
    assert len(arms(agent)) == 2, "«Точка на екрані»: the camera's tracker is never armed"


# --- «Точка на екрані» -------------------------------------------------------------------------------------------------
def test_point_mode_the_frame_stays_and_nothing_is_tracked(qapp):
    """Owner 2026-12-16: the frame stays where the pilot clicked; no tracker runs, here or on the camera; the camera's
    encoder is not asked for more bits there (ROI: the frame got grainy and the rest froze, E3822A 2026-12-16)."""
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.setMode("point")
    tracking = []
    zone.trackingChanged.connect(lambda: tracking.append(zone.wants_tracking()))
    zone.click(0.3, 0.7)
    assert zone.hasTarget and zone.kind == "point"
    assert not zone.wants_tracking() and tracking == [], "the station's tracker never starts"
    assert locks(agent) == [], "the camera's tracker is not asked to capture"
    assert points(agent) == [], "no ROI place: the picture stays as it is"
    tracker.move(0.8, 0.2)
    tracker.lost = True
    tracker.move(0.8, 0.2)
    assert middle(tracker) == (0.3, 0.7) and not zone.searching, "the frame never moves, never «шукаю…»"
    agent.cameraTarget.emit(camera_line(1, 0.5, 0.5))
    assert middle(tracker) == (0.3, 0.7), "no camera tracker line moves it"
    assert zone.info == "" and agent.st["roiOn"] is False
    zone.click(0.1, 0.1)
    assert not zone.hasTarget and agent.calls[-1] == "/api/v1/zone?off=1", "released: the camera forgets the place"


def test_the_mode_changes_in_flight_and_the_held_target_goes_on(qapp):
    tracker = Tracker()
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.4)
    clock.t += 0.05
    agent.cameraTarget.emit(camera_line(1, 0.45, 0.4))
    zone.setMode("point")
    assert zone.hasTarget and zone.kind == "point" and middle(tracker) == (0.45, 0.4), "a point where it was"
    assert ("off",) in agent.sent and not zone.wants_tracking(), "the camera's tracker let go"
    assert points(agent) == []
    n = len(locks(agent))
    zone.setMode("track")
    assert zone.kind == "track" and zone.wants_tracking() and len(locks(agent)) == n + 1
    assert locks(agent)[-1][:2] == (4500, 4000), "followed from the point"


def test_a_camera_with_a_saved_roi_gets_it_off_once(qapp):
    """Uhiles up to 2.1.30 kept roi=-6 (the encoder's QP change round the capture frame): it made the frame grainy and
    froze the rest of the picture on E3822A (owner 2026-12-16, «захват робить перешкоди в районі цілі»). Set to 0 once."""
    zone, agent, _ = make(Agent(roi=-6))
    zone.refresh()
    assert "/api/v1/zone?enabled=0&swap=0&roi=0" in agent.calls and agent.st["roi"] == 0
    n = len(agent.calls)
    zone.refresh()
    zone.setMode("point")
    zone.click(0.5, 0.5)
    assert len(agent.calls) == n + 1, "only the poll: nothing more to fix, no place sent"
    assert zone.hasTarget and agent.st["roiOn"] is False


# --- the camera's old «Зона» window, the camera ⚙, the journal ---------------------------------------------------------
def test_a_camera_that_kept_its_old_zone_window_on_gets_it_switched_off(qapp):
    """Owner 2026-12-16: «Зона» removed; a camera that kept its zoom window on (its flash) gets it off once."""
    zone, agent, _ = make(Agent(enabled=True, swap=True))
    zone.refresh()
    assert "/api/v1/zone?enabled=0&swap=0&roi=0" in agent.calls
    n = len(agent.calls)
    zone.refresh()
    assert len(agent.calls) == n + 1, "only the poll: the window is off now"
    assert not hasattr(zone, "setZoom") and not hasattr(zone, "setZoneWanted") and not hasattr(zone, "window")


def test_a_firmware_without_the_api_is_asked_again_only_later(qapp):
    zone, agent, clock = make(Agent(ours=False))
    zone.refresh()
    assert not zone.available and agent.calls == []
    zone, agent, clock = make()
    agent.missing = True
    zone.refresh()
    zone.refresh()
    assert not zone.available and len(agent.calls) == 1
    clock.t += camera_zone.NO_ZONE_S + 1
    agent.missing = False
    zone.refresh()
    assert zone.available


def test_the_journal_keeps_one_line_for_the_places():
    assert camera_journal.describe("/api/v1/zone?pt=1&x=5120&y=4300") == "/api/v1/zone?ціль"


# --- a stale target on the camera (owner 2026-12-16, «Автоперевірка 2.1.31» proposal 2) ---------------------------
def stale(**trk):
    return {"target": True, "trk": dict({"s": 1, "x": 2500, "y": 5000, "q": 80, "cpu": 6.0, "fps": 30.0}, **trk)}


def test_a_target_left_on_the_camera_is_released_at_flight_start(qapp):
    """The camera still tracks a target of an earlier flight the station does not show: released on the first answer."""
    tracker = Tracker()
    zone, agent, _ = make(Agent(**stale()), tracker=tracker)
    zone.refresh()
    assert not zone.hasTarget and tracker.shown is None
    assert agent.sent[-1] == ("off",) and agent.calls[-1] == "/api/v1/zone?off=1"
    assert agent.st["target"] is False
    zone.refresh()  # nothing held any more: nothing more sent
    assert agent.calls[-1] == "/api/v1/zone" and agent.sent.count(("off",)) == 1


def test_the_radio_switch_in_capture_keeps_and_shows_the_cameras_target(qapp):
    """The switch has priority: standing in «захват» at flight start, the camera's target is the switch's — shown."""
    tracker = Tracker()
    zone, agent, _ = make(Agent(**stale()), tracker=tracker)
    zone.switch_holds = lambda: True
    zone.refresh()
    assert zone.hasTarget and middle(tracker) == (0.25, 0.5)
    assert ("off",) not in agent.sent and locks(agent)[-1][:2] == (2500, 5000)


def test_a_held_target_is_not_released_by_the_reconcile(qapp):
    tracker = Tracker()
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    zone.click(0.25, 0.5)
    agent.st.update(stale())  # the camera took up the station's own target
    zone.refresh()
    assert zone.hasTarget and ("off",) not in agent.sent


def test_a_reconnect_reconciles_again(qapp):
    """Gone and back (the link, the agent): the first answer back is checked like a flight start."""
    tracker = Tracker()
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    agent.ours = False
    zone.refresh()  # gone
    agent.ours = True
    agent.st.update(stale(x=7500, y=2500))
    zone.switch_holds = lambda: True
    zone.refresh()
    assert zone.hasTarget and middle(tracker) == (0.75, 0.25)
    zone.clearTarget()
    agent.st.update(stale())  # later (not a reconnect): a stale one is released whatever the switch says
    zone._sending = False
    zone.refresh()
    assert not zone.hasTarget and agent.sent[-1] == ("off",)


# --- the capture is on the camera whose picture was clicked (owner 2026-12-28) ------------------------------------------------
def test_an_object_on_a_second_camera_is_tracked_by_the_station(qapp):
    """«клік супроводу на меншому екрані, наприклад камера 2, ставить супровід саме на ній»: on a second camera the
    station's tracker follows the object and the main camera's tracker is not asked; one that held the object before
    is let go. Saying which camera never releases the object by itself (swapping the pictures changes nothing for
    it): whoever moves it to another camera aims anew."""
    tracker = Tracker()
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.4)
    assert locks(agent), "the main camera's tracker takes the target"
    zone.setSecond(True)
    assert zone.hasTarget and zone.onSecond, "the object stays held: the one who moves it aims anew"
    assert agent.calls[-1] == "/api/v1/zone?off=1" and not zone._cam, "the main camera's tracker lets its one go"
    before = len(locks(agent))
    zone.aim(0.3, 0.6)
    assert zone.hasTarget and zone.kind == "track" and zone.wants_tracking()
    assert middle(tracker) == (0.3, 0.6) and len(locks(agent)) == before, "the station tracks, the camera is not asked"
    zone._arm()
    assert len(locks(agent)) == before, "nor later, when the station's frames stop"
    zone.setSecond(False)
    assert zone.hasTarget and not zone.onSecond
    zone.aim(0.5, 0.5)
    assert len(locks(agent)) == before + 1, "back on the main camera: its tracker again"


def test_a_second_camera_without_picture_loses_the_object_aloud_and_takes_it_back(qapp):
    """«Камера 2» gave no frames any more (unplugged, its stream fell): the object is lost — amber, noPicture for the
    line — and stays on its camera (the main camera's tracker is not asked); frames back = followed again."""
    tracker = Tracker()
    tracker.frames = True
    zone, agent, _ = make(tracker=tracker)
    zone.refresh()
    zone.setSecond(True)
    zone.aim(0.3, 0.6)
    zone._arm()
    assert zone.hasTarget and not zone.searching and not zone.noPicture
    said = []
    zone.changed.connect(lambda: said.append(zone.noPicture))
    tracker.frames = False
    zone._arm()
    assert zone.hasTarget and zone.searching and zone.noPicture and said[-1] is True
    assert not zone.outside and locks(agent) == [], "lost in place; the main camera's tracker is not asked"
    tracker.frames = True
    zone._arm()
    assert zone.hasTarget and not zone.searching and not zone.noPicture
    tracker.frames = False
    zone._arm()
    zone.clearTarget()
    assert not zone.noPicture and not zone.searching


def test_the_main_camera_without_picture_says_so_only_when_its_own_tracker_does_not_hold(qapp):
    """The main camera's frames stopped: its own tracker is asked first and leads while it holds (no line); refused or
    absent, the object is lost aloud as well."""
    tracker = Tracker()
    tracker.frames = True
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.6)
    tracker.frames = False
    zone._arm()
    assert locks(agent) and not zone.noPicture, "asked; its answer is not due yet"
    agent._lines.line.emit(camera_line(1, 0.4, 0.6))
    zone._arm()
    assert not zone.noPicture, "the camera's tracker holds it"
    zone.clearTarget()

    zone, agent, clock = make(agent=Agent(tracker=False), tracker=tracker)
    zone.refresh()
    tracker.frames = True
    zone.aim(0.4, 0.6)
    tracker.frames = False
    zone._arm()
    assert zone.noPicture and zone.searching, "no tracker on this camera: said at once"

    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    tracker.frames = True
    zone.aim(0.4, 0.6)
    tracker.frames = False
    zone._arm()
    assert not zone.noPicture
    clock.t += camera_zone.CAM_WAIT_S + 0.1
    zone._arm()
    assert zone.noPicture, "the camera's tracker never took it up"


# --- the station leads (owner 2026-12-17, «Б»): the camera is neither armed nor asked while the station has frames ---------------
def test_the_station_follows_the_target_and_the_camera_is_neither_armed_nor_asked(qapp):
    """«захват погано тримає ціль»: the camera's place came ≤5×/s, ahead of the picture; its tracker kept ~50 % of its
    processor busy while armed. With the big view's frames reaching the station, the station alone follows."""
    tracker = Tracker()
    tracker.frames = True
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone._arm()
    assert arms(agent) == [], "not armed: the camera's processor is free"
    zone.aim(0.4, 0.6)
    assert locks(agent) == [] and not zone._cam, "the camera is not asked to track"
    tracker.move(0.45, 0.62)
    assert middle(tracker) == (0.45, 0.62), "the frame follows the station's tracker"
    assert zone.info == "об’єкт веде станція"
    clock.t += 5
    zone._arm()
    assert arms(agent) == [] and locks(agent) == []
    zone.clearTarget()
    assert not zone.hasTarget


def test_the_camera_takes_the_target_when_the_station_loses_its_frames_and_gives_it_back(qapp):
    """Universality: a station whose decoder stopped (no frames of the big view) falls back to the camera's own
    tracker where it is; the frames back, the station takes over from the camera's place and the camera lets go."""
    tracker = Tracker()
    tracker.frames = True
    zone, agent, clock = make(tracker=tracker)
    zone.refresh()
    zone.aim(0.4, 0.6)
    tracker.move(0.5, 0.5)
    tracker.frames = False  # the station's frames stopped
    zone._arm()
    assert locks(agent)[-1][:2] == (5000, 5000), "the camera's tracker takes it where the station last held it"
    clock.t += 0.05
    agent.cameraTarget.emit(camera_line(1, 0.55, 0.5))
    assert zone._cam_live() and middle(tracker) == (0.55, 0.5)
    tracker.frames = True  # back
    zone._arm()
    assert not zone._cam and tracker.aimed[-1] == (0.55, 0.5), "the station takes over from the camera's place"
    assert agent.sent[-1] == ("off",), "the camera lets go"
    tracker.move(0.56, 0.5)
    assert middle(tracker) == (0.56, 0.5)
