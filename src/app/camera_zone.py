"""«Зона» composed on the camera (owner, 2026-12-10): a window INTO the main video, like the USB picture.

The camera (Uhiles, Waybeam module uh_zone, image v0.2.14+) cuts the chosen ground from the sensor at its full
resolution with its second scaler and lays it into the frame before encoding, with more bits for it (ROI). ONE
stream: the zone is in the recording and the broadcast too, and it is far sharper than the PC's own enlargement
of the 720p picture. The station keeps choosing the target (left click) and following it (zone_tracker); this
sends the camera where the target is, how it moves and the window's settings: on/off, zoom ×2–×6, size 20–50 %, one
of the 4 corners. «Поміняти місцями» (the zone full screen) is gone (owner 2026-12-10: «тут ця кнопка не потрібна»);
a camera that kept it on from before is put back once (the whole field big).

The zone shows ONLY a target. The lock (owner 2026-12-11, «не правою, а лівою»): a LEFT click on the main video captures
the object under the cursor and holds it, the window opens; a left click on another object = a new capture, on the held
one (within RELEASE_RADIUS) or on the window = release; Esc releases. A right click on the video does nothing. Held, it
is let go only (1) by the pilot or (2) when it left the frame: «ціль за кадром» for OUT_S, back in that time = taken up
again, else released. Lost INSIDE the frame (a dark or smeared frame, covered for a moment) = «шукаю…» (amber) for as
long as it takes: no time-out. Released = the window closes (the camera forgets it: off=1). A click on plain ground
captures nothing (no look to follow: closed after LOST_GRACE_S). ONE tile «Захват цілі» (T, owner 2026-12-11) switches
the capture; its ⚙ «Показувати зону (збільшення) при захваті» (target_look.zone, Z, the remote's «zone» switch) says
whether the camera's window opens at a capture: off = only the mark on the video (the target is still tracked here, the
camera's zone is kept switched off and gets no target).

The held target is let go by a click ON it: within its mark (the box's side, never under RELEASE_RADIUS) — the old
3 % of the width was four times the 14-px mark, so a click on an object beside the held one (the pilot aims it at the
reticle, the target sits there too) released instead of capturing: «біля прицілу не захоплює». A target that is
searched for is never released by a click: a click there captures anew (the pilot shows where it is).

«Збільшення: Авто» (owner 2026-12-10, default; kept in camera-zone.json): the station picks the zoom so the target
takes about a third of the window (zone_autozoom); the pilot's own zoom (wheel, remote, the ⚙ slider) turns it off
until the next target.

ONE zoom window, the camera's (owner 2026-12-10: «вікна призумлювання 2, потрібно залишити 1, яке з камери … щоб воно
не гуляло по екрану … прибрати щілинки»): the station has no zone window of its own any more. The camera's window stays
where the pilot put it, flush against the frame's edges in its corner (Uhiles 0.2.17; 0.2.14–0.2.16 still move it aside
from the target and keep a margin). When the camera cannot show it (the USB picture took its scaler — «USB в
пріоритеті» —, no overlay left, no picture, …) or its firmware has no zone (older image), the zone's ⚙ says why.

The camera answers GET /api/v1/zone (any of enabled swap size zoom place wx wy x y vx vy) with its state, through
our agent's encoder bridge.

The camera's own tracker (owner 2026-12-15, Uhiles 2.1.25+, agent «uh_zone_fast» with a 3rd number): at a capture the
station sends only WHERE the pilot clicked and how old the frame he saw is (lock, age); the camera finds that ground in
the frame it kept from then and follows it on its own full-sensor frames, whatever the link does. Its answers (state,
place; camera_agent.cameraTarget) drive the box, «шукаю…» and «ціль за кадром»; out of the frame 2 s it releases the
target itself (the same rules as here). The station's own tracker keeps running beside it: it takes over when the camera
cannot (refused a plain ground, the USB picture took its port, no answers for CAM_STALE_S). While the capture is on,
the camera is «armed» every ARM_S: it keeps its newest frames for a click to come.

NOT verified on the real SSC30KQ (test day: the detail at 4–8×, CPU and MMA with the USB picture too).
"""

from __future__ import annotations

import threading
import time
import urllib.parse
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import json_store
from camera_agent import ZONE_ARM, ZONE_LOCK
from zone_autozoom import AutoZoom
from number_utils import clamp as _clamp

PATH = "/api/v1/zone"
POLL_MS = 3000
NO_ZONE_S = 300.0  # a firmware without the zone (404) is asked again only after this
UNIT = 10000  # the camera's coordinates: the main picture's width / height
SIZE_MIN, SIZE_MAX, SIZE_DEFAULT = 20, 50, 30  # owner 2026-12-10
ZOOM_MIN, ZOOM_MAX, ZOOM_DEFAULT = 2.0, 6.0, 4.0
PLACES = ("tr", "tl", "br", "bl")  # corners only: no free place (owner 2026-12-10)
LOST_GRACE_S = 0.8  # nothing to search for (a click on plain ground) this long: the window closes
OUT_S = 2.0  # the target left the frame: «ціль за кадром» this long (back = taken up again), then released
RELEASE_RADIUS = 0.01  # a click at least this close to the held target (a part of the picture's width) releases it
SEND_GAP_S = 0.2  # through the agent's bridge (an older agent): the target at most this often, one HTTP request each
# An agent that takes type 6 (camera_agent.zone_target) gets the target with every tracked frame instead: one datagram,
# no answer, no queue, passed at once to the camera's uh_zone (owner 2026-12-10: the window keeps up with the target).
RESEND_S = 1.0  # an unchanged target is sent again this often while it moves (the camera extrapolates ≤ 0.3 s)
MOVE_MIN = 12  # units: a smaller change of the target is not sent
VEL_MAX = 40000  # units a second (as the camera's limit)
LEAD_S = 0.12  # the station sees the ground this much later than the camera's sensor (video delay): sent ahead
ARM_S = 1.0  # the camera's tracker is armed this often while the capture is on (it keeps its frames 3 s)
CAM_STALE_S = 1.0  # no answer of the camera's tracker this long: the station's own tracker leads again
# The camera's window is made of hardware (VPE port 1 + an RGN overlay) and taken down at every release. The owner's
# drone, 2.1.25 (2026-12-15): the capture switch flicked middle ↔ up made it 8 times in 20 s (plus «Авто» zooms) and the
# camera froze whole (its hardware watchdog restarted it, 46 s without video). So the window lives at least WINDOW_MIN_S
# after it opened and RELEASE_HOLD_S after a release (a new capture before that only moves it: a switch flicked up and
# back never rebuilds it) and opens again no sooner than REOPEN_S after it closed: at most one rebuild in 5 s.
WINDOW_MIN_S = 3.0
RELEASE_HOLD_S = 1.0
REOPEN_S = 2.0
CAM_WAIT_S = (
    0.6  # a lock the camera did not take up in this time (plain ground, busy port): the station's tracker leads
)

# Why the camera does not show the zone (uh_zone.c) → what the pilot reads in the zone's ⚙ (no second window).
PROBLEMS = {
    "usb-priority": "Камері не вистачає ресурсу на дві картинки: USB-камера в пріоритеті. Вимкніть USB-картинку",
    "usb-swap": "USB-картинка поміняна місцями й зайняла камеру. Поверніть її, щоб побачити зону",
    "port1-busy": "Камера зайнята стабілізацією або розпізнаванням: зону зараз не показати",
    "port1": "Камера не змогла вирізати зону",
    "port1-no-frames": "Камера не змогла вирізати зону",
    "mi-sys": "Камера не змогла вирізати зону",
    "overlay": "Камера не змогла накласти вікно зони",
    "debug-osd": "Вимкніть налагоджувальний OSD Waybeam: він займає накладку",
    "no-input": "Камера ще не знає розміру картинки",
    # Uhiles 0.2.16+: the window could not draw a picture for 2 s (it is taken off; another setting tries again)
    "no-picture": "Камера не змогла намалювати зону у відео. Змініть розмір або збільшення, щоб спробувати ще раз",
}
# The camera's firmware answers 404: an image before the zone.
NO_ZONE_TEXT = "Прошивка камери не має зони: оновіть Uhiles"
# A click that cannot open the window says why on the video (owner 2.1.13: «не запускається правою кнопкою»,
# nothing happened and nothing said why).
NOTICE_S = 4.0
NO_ANSWER_TEXT = "Зона: камера ще не відповіла — спробуйте за мить"


def problem_text(state: dict | None) -> str:
    code = str((state or {}).get("error") or "")
    if not code or code == "no-target":
        return ""
    return PROBLEMS.get(code, f"Камера не показує зону ({code})")


def nearest_corner(wx: int, wy: int, size_pct: int) -> str:
    """An older camera's dragged place (top-left ‰, width %): the corner its middle lies nearest to."""
    half = int(_clamp(size_pct, SIZE_MIN, SIZE_MAX)) * 5
    left, top = wx + half < 500, wy + half < 500
    return ("t" if top else "b") + ("l" if left else "r")


class CameraZone(QObject):
    changed = Signal()
    modeChanged = Signal(
        str
    )  # "camera" (shown by the camera), "problem" (wanted, the camera cannot: ⚙ says why), "off"
    trackingChanged = Signal()  # wants_tracking() changed (the tracker starts at aim_point() / stops)
    noticeChanged = Signal()
    _got = Signal(str, object, str, bool)  # camera id, the camera's state (or None), message, a target send

    def __init__(
        self,
        devices,
        connections,
        agent,
        tracker=None,
        run_async=True,
        poll_ms=POLL_MS,
        clock=time.monotonic,
        store_path: Path | None = None,
    ):
        super().__init__()
        self._clock = clock
        self._devices = devices
        self._connections = connections
        self._agent = agent
        self._tracker = tracker
        self._run_async = run_async
        self._camera = ""
        self._state: dict | None = None
        self._absent: dict[str, float] = {}
        self._busy = False  # a settings change waits for its answer
        self._polling = False
        self._sending = False  # a target waits for its answer
        self._misses = 0
        self._before: dict | None = None
        self._message = ""
        self._mode = "off"
        self._notice = ""  # why a click opened no window (shown on the video a moment)
        self._aim_point = (0.5, 0.5)  # the last capturing click (fractions of the main picture)
        self._has_target = False  # the pilot picked a target and it is not lost: only then is there a window
        self._tracking = False
        self._lost_since: float | None = None
        self._out = False  # lost because it left the frame
        self._fixed: tuple | None = None  # an older camera's out-of-range settings already corrected (once)
        # The target in the camera's coordinates (the whole field) and how it moves.
        self._target: tuple[float, float] | None = None
        self._vel = (0.0, 0.0)
        self._last_point: tuple[float, float, float] | None = None  # x, y, when (whole field)
        self._sent: tuple[int, int, int, int] | None = None
        self._sent_at = -1e9
        self._store_path = Path(store_path) if store_path else None
        self._auto_zoom = self._load().get("autoZoom", True) is not False  # the pilot's choice (default Авто)
        self._manual = False  # the pilot changed the zoom himself: no «Авто» until the next target
        self._auto = AutoZoom(clock)
        self._knob: float | None = None  # the remote's zoom knob, last half step
        self._pending_zoom: int | None = None  # a zoom (×10) asked while another setting was on its way
        self._zone_wanted = True  # target_look.zone: the camera's window opens at a capture (else only the mark)
        self._mark = 0.0  # the held target's mark, a part of the picture's width (target_look.sideFraction)
        self._capture_on = True  # «Захват цілі» (target_look.enabled): the camera's tracker is kept armed
        self._cam = False  # the camera's own tracker was asked to hold this target
        self._cam_held = False  # … and said it holds it (since the lock)
        self._cam_state = 0
        self._cam_at = -1e9  # its last answer (or the lock)
        self._cam_point: tuple[float, float, float] | None = None
        self._win_open_at: float | None = None  # the camera's window opened (the first target after none)
        self._win_closed_at = -1e9  # … and was last taken down (off=1)
        self._off_tracker = False  # a release waits for WINDOW_MIN_S: the camera's tracker lets go too
        self._got.connect(self._take)
        self._off_timer = QTimer(self)
        self._off_timer.setSingleShot(True)
        self._off_timer.timeout.connect(self._close_window)
        self._send_timer = QTimer(self)
        self._send_timer.setSingleShot(True)
        self._send_timer.timeout.connect(self._send_target)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.refresh)
        if poll_ms > 0:
            self._timer.start()
        self._lost_timer = QTimer(self)
        self._lost_timer.setSingleShot(True)
        self._lost_timer.timeout.connect(self._check_lost)
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.setInterval(int(NOTICE_S * 1000))
        self._notice_timer.timeout.connect(lambda: self._say(""))
        if tracker is not None:
            tracker.changed.connect(self._tracked)
        target_signal = getattr(agent, "cameraTarget", None)
        if target_signal is not None:
            target_signal.connect(self._camera_said)
        self._arm_timer = QTimer(self)
        self._arm_timer.setInterval(int(ARM_S * 1000))
        self._arm_timer.timeout.connect(self._arm)
        if poll_ms > 0:
            self._arm_timer.start()

    # --- what QML shows -----------------------------------------------------------------------
    def _s(self, key, default=None):
        return (self._state or {}).get(key, default)

    @Property(bool, notify=changed)
    def available(self):
        """Our firmware answers with a zone of its own (image v0.2.14+)."""
        return self._state is not None

    @Property(bool, notify=changed)
    def enabled(self):
        return bool(self._s("enabled"))

    @Property(int, notify=changed)
    def size(self):
        return int(_clamp(int(self._s("size") or SIZE_DEFAULT), SIZE_MIN, SIZE_MAX))

    @Property(float, notify=changed)
    def zoom(self):
        return _clamp(float(self._s("zoom") or ZOOM_DEFAULT * 10) / 10.0, ZOOM_MIN, ZOOM_MAX)

    @Property(str, notify=changed)
    def place(self):
        place = str(self._s("place") or "br")
        if place == "free":
            return nearest_corner(int(self._s("wx") or 0), int(self._s("wy") or 0), self.size)
        return place if place in PLACES else "br"

    @Property(bool, notify=changed)
    def active(self):
        """The window is in the stream now."""
        return bool(self._s("active"))

    @Property(bool, notify=changed)
    def showing(self):
        """The camera shows the zone (or will, as soon as it has a target)."""
        return self.mode == "camera"

    @Property(bool, notify=changed)
    def hasTarget(self):
        """A target is picked and followed: the window is there (or comes as soon as the camera shows it)."""
        return self._has_target

    @Property(bool, notify=changed)
    def searching(self):
        """The target is lost: the window stays on its last place while the station searches the frame for it."""
        return self._has_target and self._lost_since is not None

    @Property(bool, notify=changed)
    def outside(self):
        """The held target left the frame: «ціль за кадром» (released after OUT_S unless it comes back)."""
        return self.searching and self._out

    @Property(bool, notify=changed)
    def markOnly(self):
        """A target is held with the zone switched off: only its mark is on the video."""
        return self._has_target and not self._zone_wanted

    @Property(bool, notify=changed)
    def autoZoom(self):
        """«Збільшення: Авто» chosen (the pilot's setting, kept)."""
        return self._auto_zoom

    @Property(bool, notify=changed)
    def autoZoomNow(self):
        """The station picks the zoom now (Авто chosen and the pilot did not change it for this target)."""
        return self._auto_zoom and not self._manual

    @Property(str, notify=changed)
    def zoomText(self):
        """The window's zoom as the camera shows it, «×3,5»."""
        z10 = int(self._s("zoomNow") or 0) or int(round(self.zoom * 10))
        return f"×{z10 / 10:g}".replace(".", ",")

    @Property(str, notify=changed)
    def mode(self):
        return self._mode

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        if self._message:
            return self._message
        if self._state is None and self._camera and self._camera in self._absent:
            return NO_ZONE_TEXT
        return problem_text(self._state)

    @Property(str, notify=noticeChanged)
    def notice(self):
        """Why the last click opened no window (empty again after a moment)."""
        return self._notice

    def _say(self, text: str):
        if text:
            self._notice_timer.start()
        else:
            self._notice_timer.stop()
        if text != self._notice:
            self._notice = text
            self.noticeChanged.emit()

    @Slot(str, result="QVariantMap")
    def trackerFor(self, device_id):
        """The camera ⚙ «Трекер цілі»: {on: «Захват цілі» keeps the camera's tracker armed, holding: the camera's own
        tracker leads a target now, cpu: its share of the camera's CPU % (the agent's uh_zone «trk» line; None when not
        reported: only while it leads), here: this camera is the one the station follows}."""
        here = bool(device_id) and device_id == self._camera
        trk = (self._s("trk") or {}) if here else {}
        cpu = trk.get("cpu") if isinstance(trk, dict) else None
        holding = here and self._cam_live()
        return {
            "on": bool(self._capture_on),
            "holding": bool(holding),
            "cpu": float(cpu) if holding and isinstance(cpu, (int, float)) and cpu > 0 else None,
            "here": here,
        }

    @Property(str, notify=changed)
    def info(self):
        """A short line for the popup: the zoom really shown, the detail limit, the camera's cost."""
        parts = []
        trk = self._s("trk") or {}
        if self._cam_live():
            cpu = trk.get("cpu") if isinstance(trk, dict) else None
            text = "ціль веде камера"
            if isinstance(cpu, (int, float)) and cpu > 0:
                text += f" (процесор {cpu:.0f} %)"
            parts.append(text)
        if not self.active:
            return " · ".join(parts)
        now = int(self._s("zoomNow") or 0)
        native = int(self._s("native") or 0)
        if now:
            parts.append(f"зараз ×{now / 10:.1f}".replace(".", ","))
        if native:
            parts.append(f"без втрати чіткості до ×{native / 10:.1f}".replace(".", ","))
        cpu = self._s("cpu")
        if isinstance(cpu, (int, float)) and cpu > 0:
            parts.append(f"процесор камери {cpu:.0f} %")
        if now and native and now > native:
            parts.append("далі — лише збільшення, без нових деталей")
        if self._s("roiOn") is False:
            # Uhiles 0.2.17+ says whether the encoder took the window's ROI: without it the window gets the frame's
            # average bits and looks smeared (bench: VMAF 64 → 93–99 with it at 2–4 Mbit/s)
            parts.append("кодер не дав вікну більше бітів — воно може бути розмитим")
        return " · ".join(parts)

    @Property("QVariantMap", notify=changed)
    def window(self):
        """Where the camera's window is in the frame now (fractions x, y, w, h; valid)."""
        win, frame = self._s("win") or [], self._s("frame") or []
        try:
            fw, fh = float(frame[0]), float(frame[1])
            x, y, w, h = (float(v) for v in win[:4])
        except (IndexError, TypeError, ValueError):
            return {"valid": False, "x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0}
        if not self.active or fw <= 0 or fh <= 0 or w <= 0 or h <= 0:
            return {"valid": False, "x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0}
        return {"valid": True, "x": x / fw, "y": y / fh, "w": w / fw, "h": h / fh}

    def wants_tracking(self) -> bool:
        return self._has_target and (self._mode == "camera" or not self._zone_wanted)

    def _sends(self) -> bool:
        """The camera gets the target (its window follows it)."""
        return self._zone_wanted and self._mode == "camera" and self._has_target

    def aim_point(self) -> tuple[float, float]:
        return self._aim_point

    # --- actions ------------------------------------------------------------------------------
    @Slot(float, float)
    def aim(self, x, y):
        """A left click on the main video (fractions of its frame). On the held target: released. Anywhere else: the
        object there is captured and held, the window opens on it. With the zone off the click switches it on with
        this target in ONE request (owner 2.1.13: the click did nothing while the tile was off; maximum automation).
        When no window can come, the pilot reads why on the video (notice)."""
        try:
            x, y = _clamp(float(x), 0.0, 1.0), _clamp(float(y), 0.0, 1.0)
        except (TypeError, ValueError):
            return
        if self._on_target(x, y):
            self.clearTarget()
            return
        if not self._zone_wanted:
            self._capture(x, y, False)
            return
        if self._state is None:
            self._say(self.message or NO_ANSWER_TEXT)
            return
        switched = False
        if not self.enabled:
            if self._busy:
                self._say(NO_ANSWER_TEXT)
                return
            ux, uy = int(x * UNIT), int(y * UNIT)
            self._settings({"enabled": 1, "x": ux, "y": uy, "vx": 0, "vy": 0}, {"enabled": True})
            if not self.enabled:
                self._say(self.message or NO_ANSWER_TEXT)
                return
            self._sent = (ux, uy, 0, 0)  # the target went with the switch: not sent again
            self._sent_at = self._clock()
            self._window_opened()
            switched = True
        self._capture(x, y, switched)

    def _capture(self, x, y, switched):
        """The object at (x, y) is held from now on (the tracker starts there)."""
        self._say("" if self._mode != "problem" or not self._zone_wanted else self.message)
        self._aim_point = (x, y)
        self._lost_since = None
        self._out = False
        self._lost_timer.stop()
        self._manual = False  # a new target: «Авто» picks its zoom again
        self._auto.reset()
        self._last_point = None
        self._vel = (0.0, 0.0)
        if not switched:
            self._sent = None
        if self._off_timer.isActive():
            self._off_timer.stop()  # released a moment ago: the window still stands and only moves to the new target
        was = self._tracking
        self._has_target = True
        self._tell_tracking()
        if was and self._tracker is not None:
            self._tracker.aim(x, y)  # else the tracker starts there (startup_cameras, trackingChanged)
        if self.wants_tracking():
            self._target = (x, y)
            self._last_point = (*self._target, self._clock())
            self._update_shown()
            self._schedule()  # the camera opens the window at once
        self._lock_on_camera(x, y)
        self.changed.emit()

    # --- the camera's own tracker -------------------------------------------------------------------
    def _tracker_host(self) -> str | None:
        """The camera's address when its agent passes the camera's own tracker."""
        target = self._target_camera()
        if target is None:
            return None
        check = getattr(self._agent, "camera_tracker_at", None)
        return target[1] if check is not None and check(target[1]) else None

    def _age_ms(self) -> int:
        """How old the frame the pilot clicked is when the lock reaches the camera: the video's way down (LEAD_S) and
        half the agent's answer time up."""
        rtt = getattr(self._agent, "rtt_ms", lambda: None)()
        try:
            half = max(0.0, float(rtt)) / 2 if rtt is not None else 0.0
        except (TypeError, ValueError):
            half = 0.0
        return int(LEAD_S * 1000 + half)

    def _lock_on_camera(self, x, y):
        """The camera captures the ground at (x, y) on the frame the pilot saw and follows it itself."""
        self._cam = False
        self._cam_held = False
        self._cam_state = 0
        self._cam_point = None
        host = self._tracker_host()
        if host is None:
            return
        if self._agent.zone_target(host, int(x * UNIT), int(y * UNIT), flags=ZONE_LOCK, age_ms=self._age_ms()):
            self._cam = True
            self._cam_at = self._clock()

    def _cam_live(self) -> bool:
        """The camera's tracker leads now: it holds the target and keeps answering."""
        return self._cam and self._cam_held and self._clock() - self._cam_at < CAM_STALE_S

    @Slot(bool)
    def setCaptureOn(self, on):
        """«Захват цілі» on / off (target_look.enabled): the camera keeps its newest frames only while a click may come."""
        self._capture_on = bool(on)
        if self._capture_on:
            self._arm()

    def _arm(self):
        """Every ARM_S: the camera's tracker armed while the capture is on; a camera gone silent gives the lead back."""
        if self._cam and self._cam_held and not self._cam_live():
            self._camera_gone()
        elif self._cam and not self._cam_held and self._clock() - self._cam_at >= CAM_WAIT_S:
            self._cam = False  # never taken up: the station's tracker goes on alone
        if not self._capture_on or self._cam_live():
            return
        host = self._tracker_host()
        if host is not None:
            self._agent.zone_target(host, 0, 0, flags=ZONE_ARM)  # no place: «arm=1» alone

    def _camera_gone(self):
        """The camera's tracker stopped answering (the link) or went blind: the station's own tracker leads again."""
        self._cam = False
        self._cam_held = False
        tr = self._tracker
        if tr is not None and self._has_target and self._target is not None and getattr(tr, "lost", False):
            tr.aim(*self._target)  # its own lost the target meanwhile: it starts where the camera last held it
        self.changed.emit()

    def _camera_said(self, report):
        """A line of the camera's tracker (GUI thread): the held target's place and state."""
        if not self._cam or not self._has_target or not isinstance(report, dict):
            return
        now = self._clock()
        state = int(report.get("state") or 0)
        if state == 0:
            if self._cam_held:
                if self._cam_state == 3:
                    self.clearTarget()  # out of the frame 2 s: the camera let it go (as the station does)
                else:
                    self._camera_gone()
            elif now - self._cam_at >= CAM_WAIT_S:
                self._cam = False  # refused (plain ground, its port busy): the station's tracker goes on alone
            return
        self._cam_held = True
        self._cam_at = now
        self._cam_state = state
        x, y = _clamp(float(report.get("x", 0.0)), 0.0, 1.0), _clamp(float(report.get("y", 0.0)), 0.0, 1.0)
        if state == 1 and self._cam_point is not None:
            lx, ly, lt = self._cam_point
            dt = now - lt
            if 0.015 < dt < 0.5:
                vx, vy = (x - lx) / dt, (y - ly) / dt
                self._vel = (0.5 * vx + 0.5 * self._vel[0], 0.5 * vy + 0.5 * self._vel[1])
        elif state != 1:
            self._vel = (0.0, 0.0)
        self._cam_point = (x, y, now)
        was = (self._lost_since is not None, self._out)
        if state == 1:
            self._lost_since = None
            self._out = False
            self._lost_timer.stop()
        elif self._lost_since is None or self._out != (state == 3):
            self._lost_since = now
            self._out = state == 3
            if self._out:
                self._lost_timer.start(int(OUT_S * 1000) + 1)
            else:
                self._lost_timer.stop()  # lost inside the frame: searched for as long as it takes
        if was != (self._lost_since is not None, self._out):
            self.changed.emit()
        self._target = (x, y)
        self._last_point = (x, y, now)
        self._auto_step()
        self._update_shown()

    def _on_target(self, x, y) -> bool:
        """(x, y) lies on the held target as the pilot sees it: on its mark (never closer than RELEASE_RADIUS). A
        target searched for is not «on» anything: a click there captures anew."""
        if not self._has_target or self._target is None or self._lost_since is not None:
            return False
        frame = self._s("frame") or []
        try:
            aspect = float(frame[1]) / float(frame[0])
        except (IndexError, TypeError, ValueError, ZeroDivisionError):
            aspect = 9 / 16
        dx, dy = x - self._target[0], (y - self._target[1]) * aspect
        radius = max(RELEASE_RADIUS, self._mark)
        return dx * dx + dy * dy <= radius * radius

    @Slot(float)
    def setMarkSize(self, fraction):
        """The held target's mark (target_look.sideFraction): a click within it releases the target."""
        try:
            self._mark = _clamp(float(fraction), 0.0, 0.2)
        except (TypeError, ValueError):
            pass

    @Slot(bool)
    def setZoneWanted(self, on):
        """«Показувати зону (збільшення) при захваті» (target_look.zone). Off: the camera's window closes and stays
        closed, the held target stays (only its mark). On: a held target gets its window at once."""
        on = bool(on)
        if on == self._zone_wanted:
            return
        self._zone_wanted = on
        if not on:
            if self.enabled:
                self._settings({"enabled": 0}, {"enabled": False})
        elif self._has_target and self._target is not None and self._state is not None:
            if not self.enabled:
                ux, uy = int(self._target[0] * UNIT), int(self._target[1] * UNIT)
                # the target goes with the switch (noted first: the window's mode changes inside, nothing sent twice)
                self._sent = (ux, uy, 0, 0)
                self._sent_at = self._clock()
                self._settings({"enabled": 1, "x": ux, "y": uy, "vx": 0, "vy": 0}, {"enabled": True})
            else:
                self._sent = None
        self._tell_tracking()
        self._update_shown()
        self.changed.emit()
        if self._sends():
            self._schedule()

    @Slot()
    def clearTarget(self):
        """Released (a click on the held target or on the window, Esc, it stayed out of the frame): the window
        closes, the camera forgets the target."""
        self._lost_timer.stop()
        self._lost_since = None
        self._out = False
        if not self._has_target and self._target is None:
            return
        self._has_target = False
        self._target = None
        self._sent = None
        self._last_point = None
        self._vel = (0.0, 0.0)
        if self._tracker is not None:
            self._tracker.clearShown()
        self._tell_tracking()
        released = self._cam
        self._cam = self._cam_held = False
        self._cam_state = 0
        self._off_tracker = self._off_tracker or released
        opened = self._win_open_at
        wait = 0.0 if opened is None else max(RELEASE_HOLD_S, WINDOW_MIN_S - (self._clock() - opened))
        if wait > 0 and self._mode != "off":
            self._off_timer.start(int(wait * 1000) + 1)  # closed when it stood WINDOW_MIN_S (a capture before: moved)
        else:
            self._close_window()
        self.changed.emit()

    def _close_window(self):
        self._off_timer.stop()
        tracker, self._off_tracker = self._off_tracker, False
        if self._has_target:
            return  # captured again meanwhile
        self._forget_on_camera(tracker)

    def _window_opened(self):
        if self._win_open_at is None:
            self._win_open_at = self._clock()

    def _reopen_wait(self) -> float:
        """Seconds until the camera's window may be made again (0 = now, or it still stands)."""
        if self._win_open_at is not None:
            return 0.0
        return max(0.0, REOPEN_S - (self._clock() - self._win_closed_at))

    def _forget_on_camera(self, tracker=False):
        target = self._target_camera()
        if target is None:
            return
        camera, host = target
        if self._win_open_at is not None:
            self._win_open_at = None
            self._win_closed_at = self._clock()
        fast = getattr(self._agent, "zone_target", None)
        if self._mode == "off":
            if tracker and fast is not None:
                fast(host, 0, 0, off=True)  # the camera's tracker held it without a window: it lets it go too
            return
        if fast is not None:
            fast(host, 0, 0, off=True)  # at once, in order after the targets sent that way; the bridge says it too
        self._sending = True
        self._run(camera, lambda: self._agent.encoder_json(host, PATH + "?off=1"), "", True)

    def _tell_tracking(self):
        now = self.wants_tracking()
        if now != self._tracking:
            self._tracking = now
            self.trackingChanged.emit()

    def _limit(self) -> float | None:
        """How long a lost target is held: out of the frame OUT_S, nothing to look for LOST_GRACE_S, lost inside the
        frame for ever (None: «шукаю…» until it is found or the pilot lets it go)."""
        tr = self._tracker
        if self._out:
            return OUT_S
        if not getattr(tr, "searchable", True):
            return LOST_GRACE_S
        return None

    def _check_lost(self):
        tr = self._tracker
        if self._cam_live():
            if self._has_target and self._out and self._clock() - self._lost_since >= OUT_S:
                self.clearTarget()
            return
        if tr is None or not self._has_target or self._lost_since is None:
            return
        if not tr.lost:
            self._lost_since = None
            self._out = False
            self.changed.emit()
            return
        limit = self._limit()
        if limit is None:
            return
        left = limit - (self._clock() - self._lost_since)
        if left > 0:
            self._lost_timer.start(int(left * 1000) + 1)
        else:
            self.clearTarget()

    @Slot(bool)
    def setEnabled(self, on):
        if not on:
            self.clearTarget()
        # on: no target from before (the window opens only at a click on the video)
        self._settings({"enabled": 1, "off": 1} if on else {"enabled": 0}, {"enabled": bool(on)})

    @Slot()
    def toggle(self):
        self.setEnabled(not self.enabled)

    @Slot(int)
    def setSize(self, pct):
        pct = int(_clamp(int(pct), SIZE_MIN, SIZE_MAX))
        if pct != self.size:
            self._settings({"size": pct}, {"size": pct})

    @Slot(float)
    def setZoom(self, f):
        """The pilot's own zoom (the ⚙ slider, the wheel, the remote): «Авто» stops until the next target."""
        z10 = int(round(_clamp(float(f), ZOOM_MIN, ZOOM_MAX) * 10))
        if z10 != int(self._s("zoom") or 0) and self._auto_zoom and not self._manual:
            self._manual = True
            self.changed.emit()
        self._set_zoom(z10)

    def _set_zoom(self, z10: int):
        if self._busy and self._state is not None:
            # another setting is on its way (drone test 2.1.13: fast wheel steps were lost): this zoom goes right after
            self._pending_zoom = z10
            return
        self._pending_zoom = None
        if z10 != int(self._s("zoom") or 0):
            self._settings({"zoom": z10}, {"zoom": z10})

    @Slot(bool)
    def setAutoZoom(self, on):
        """«Збільшення: Авто / вручну» in the zone's ⚙ (kept). Авто again: it picks the zoom at once."""
        on = bool(on)
        if on == self._auto_zoom and not (on and self._manual):
            return
        self._auto_zoom = on
        self._manual = False
        self._auto.reset()
        self._save({"autoZoom": on})
        self.changed.emit()
        self._auto_step()

    def _auto_step(self):
        """«Авто»: the zoom that makes the target about a third of the window, moved slowly (zone_autozoom)."""
        tr = self._tracker
        if tr is None or not self._auto_zoom or self._manual or self._busy or not self._sends():
            return
        if not self.wants_tracking() or self._lost_since is not None:
            return
        speed = (self._vel[0] ** 2 + self._vel[1] ** 2) ** 0.5
        zoom = self._auto.step(float(getattr(tr, "size", 0.0) or 0.0), speed, self.zoom)
        if zoom is not None:
            self._set_zoom(int(round(_clamp(zoom, ZOOM_MIN, ZOOM_MAX) * 10)))

    def _load(self) -> dict:
        return json_store.read_json_dict(self._store_path) if self._store_path is not None else {}

    def _save(self, values: dict):
        if self._store_path is None:
            return
        try:
            json_store.write_json_atomic(self._store_path, {**self._load(), **values}, ensure_ascii=False, indent=1)
        except OSError:
            pass

    @Slot(float)
    def zoomBy(self, steps):
        """The mouse wheel over the window: half a step of zoom a notch."""
        base = self._pending_zoom / 10 if self._pending_zoom is not None else self.zoom
        self.setZoom(base + 0.5 * float(steps))  # every notch counts, also while the last one is on its way

    @Slot(float)
    def setZoomFraction(self, f):
        """The remote's zoom knob: 0..1 over ×2–×6, in half steps (sent only when that half step changed)."""
        z = round((ZOOM_MIN + _clamp(float(f), 0.0, 1.0) * (ZOOM_MAX - ZOOM_MIN)) * 2) / 2
        before, self._knob = self._knob, z
        if z == before or (before is None and self.autoZoomNow):
            return  # the knob did not move a half step / its position at the start is no choice: «Авто» keeps it
        self.setZoom(z)

    @Slot(str)
    def setPlace(self, place):
        if place in PLACES and place != self.place:
            self._settings({"place": place}, {"place": place})

    @Slot()
    def refresh(self):
        if self._busy or self._polling:
            return
        target = self._target_camera()
        if target is None:
            return
        camera, host = target
        if self._clock() - self._absent.get(camera, -1e9) < NO_ZONE_S:
            return
        if self._sending and self._clock() - self._sent_at < 2.0:
            return  # the target's answers carry the state
        self._polling = True
        self._run(camera, lambda: self._agent.encoder_json(host, PATH), "", False)

    # --- the target from the tracker ----------------------------------------------------------------
    def _tracked(self):
        """The tracker moved (GUI thread): the target in the whole field, how fast it goes, sent soon."""
        tr = self._tracker
        if tr is None or not self.wants_tracking():
            return
        if self._cam_live():
            return  # the camera's own tracker leads (this one runs beside it, ready to take over)
        x, y = _clamp(float(tr.x), 0.0, 1.0), _clamp(float(tr.y), 0.0, 1.0)
        now = self._clock()
        if tr.following and self._last_point is not None:
            lx, ly, lt = self._last_point
            dt = now - lt
            if 0.015 < dt < 0.5:
                vx, vy = (x - lx) / dt, (y - ly) / dt
                self._vel = (0.5 * vx + 0.5 * self._vel[0], 0.5 * vy + 0.5 * self._vel[1])
        else:
            self._vel = (0.0, 0.0)
        was = (self._lost_since is not None, self._out)
        if tr.lost:
            self._vel = (0.0, 0.0)  # the zone stands on the last good spot while the target is searched for
            out = bool(getattr(tr, "outside", False))
            if self._lost_since is None or out != self._out:
                self._lost_since = now  # (lost inside the frame, then gone out of it: its OUT_S from now)
                self._out = out
                limit = self._limit()
                if limit is None:
                    self._lost_timer.stop()
                else:
                    self._lost_timer.start(int(limit * 1000) + 1)
        else:
            self._lost_since = None
            self._out = False
            self._lost_timer.stop()
        if was != (self._lost_since is not None, self._out):
            self.changed.emit()  # «шукаю…» / «ціль за кадром» on / off
        self._auto_step()
        self._last_point = (x, y, now)
        self._target = (x, y)
        self._update_shown()
        self._schedule()

    def _schedule(self):
        if not self._sends() or self._cam_live():
            return  # the camera's own tracker places its window itself
        hold = self._reopen_wait()
        if hold > 0:
            if not self._send_timer.isActive():
                self._send_timer.start(int(hold * 1000) + 1)  # the window was taken down a moment ago
            return
        if self._send_fast():
            return
        if self._sending or self._send_timer.isActive():
            return
        wait = SEND_GAP_S - (self._clock() - self._sent_at)
        if wait <= 0:
            self._send_target()
        else:
            self._send_timer.start(int(wait * 1000) + 1)

    def _target_values(self) -> dict | None:
        """The target as the camera takes it: sent LEAD_S ahead along its speed (the station sees the ground late)."""
        if self._target is None:
            return None
        vx = int(_clamp(self._vel[0] * UNIT, -VEL_MAX, VEL_MAX))
        vy = int(_clamp(self._vel[1] * UNIT, -VEL_MAX, VEL_MAX))
        x = int(_clamp((self._target[0] + self._vel[0] * LEAD_S) * UNIT, 0, UNIT))
        y = int(_clamp((self._target[1] + self._vel[1] * LEAD_S) * UNIT, 0, UNIT))
        return {"x": x, "y": y, "vx": vx, "vy": vy}

    def _send_fast(self) -> bool:
        """Every tracked frame straight to the camera (type 6); False = an older agent: the bridge's way. The first
        target after a pick goes through the bridge too: its answer brings the window's state at once."""
        fast = getattr(self._agent, "zone_target", None)
        if fast is None or self._sent is None or not self._sends() or self._target is None:
            return False
        target = self._target_camera()
        if target is None or not self._agent.zone_fast_at(target[1]):
            return False
        query = self._target_values()
        if not fast(target[1], query["x"], query["y"], query["vx"], query["vy"]):
            return False
        self._sent = (query["x"], query["y"], query["vx"], query["vy"])
        self._sent_at = self._clock()
        self._window_opened()
        return True

    def _query_for_target(self) -> dict | None:
        values = self._target_values()
        if values is None:
            return None
        x, y, vx, vy = values["x"], values["y"], values["vx"], values["vy"]
        moving = vx != 0 or vy != 0
        if self._sent is not None:
            sx, sy, svx, svy = self._sent
            same = abs(x - sx) < MOVE_MIN and abs(y - sy) < MOVE_MIN and abs(vx - svx) < 200 and abs(vy - svy) < 200
            if same and not (moving and self._clock() - self._sent_at >= RESEND_S):
                return None
        return {"x": x, "y": y, "vx": vx, "vy": vy}

    def _send_target(self):
        if self._sending or not self._sends():
            return
        if self._reopen_wait() > 0:
            self._schedule()
            return
        query = self._query_for_target()
        if query is None:
            return
        target = self._target_camera()
        if target is None:
            return
        camera, host = target
        self._sending = True
        self._sent = (query["x"], query["y"], query["vx"], query["vy"])
        self._sent_at = self._clock()
        self._window_opened()
        path = PATH + "?" + urllib.parse.urlencode(query)
        self._run(camera, lambda: self._agent.encoder_json(host, path), "", True)

    def _update_shown(self):
        """The part of the picture the camera's window shows, round the target (its middle IS the target: the small box
        on the main video, ZoneBrackets, is drawn there; never moved inside the frame)."""
        tr = self._tracker
        if tr is None:
            return
        if not self.wants_tracking() or self._target is None:
            return
        w = h = 1.0 / self.zoom
        tr.setShown(self._target[0] - w / 2, self._target[1] - h / 2, w, h)

    # --- inside -------------------------------------------------------------------------------
    def _target_camera(self):
        camera = getattr(self._devices, "activeId", "") or ""
        host = self._connections.control_host(camera) if camera else ""
        if camera != self._camera:
            self._camera = camera
            self._state = None
            self._message = ""
            self._target = None
            self._sent = None
            self._has_target = False  # another camera: the old target means nothing there
            self._cam = self._cam_held = False
            self._fixed = None
            self._set_mode()
            self.changed.emit()
        if not host or not self._agent.runs_ours_at(host):
            if self._state is not None:
                self._state = None
                self._set_mode()
                self.changed.emit()
            return None
        return camera, host

    def _set_mode(self):
        if self._state is None or not self._state.get("enabled"):
            mode = "off"
        elif str(self._state.get("error") or "") in PROBLEMS:
            mode = "problem"
        else:
            mode = "camera"
        if mode != self._mode:
            old = self._mode
            self._mode = mode
            if self._zone_wanted and (mode == "off" or (mode == "camera" and old == "off" and not self._has_target)):
                # off: no target; on without a pick: the camera must not keep one from before (a station restart)
                self._has_target = False
                self._target = None
                if self._tracker is not None:
                    self._tracker.clearShown()
                if mode == "camera" and old == "off" and not self._busy:  # enabling sends off=1 itself
                    if self._run_async:
                        QTimer.singleShot(0, self._forget_on_camera)
                    else:
                        self._forget_on_camera()
            if mode == "camera" and self._tracker is not None and self._has_target:
                self._sent = None  # the camera gets the target again at once
                self._tell_tracking()
                self._tracked()
            self._tell_tracking()
            if mode == "problem" and self._has_target and self._zone_wanted:
                self._say(self.message)  # the pilot clicked a target, the camera then said it cannot
            self.modeChanged.emit(mode)

    def _settings(self, query: dict, optimistic: dict):
        if self._busy or self._state is None:
            return
        target = self._target_camera()
        if target is None:
            self._message = "Камера не на зв’язку"
            self.changed.emit()
            return
        camera, host = target
        if "x" in query:
            self._window_opened()  # the zone switched on with its target in one request
        elif query.get("enabled") == 0 or query.get("off") == 1:
            self._off_timer.stop()
            if self._win_open_at is not None:
                self._win_open_at, self._win_closed_at = None, self._clock()
        self._busy = True
        self._message = ""
        self._before = self._state
        self._state = {**self._state, **optimistic}
        self._set_mode()
        self.changed.emit()
        path = PATH + "?" + urllib.parse.urlencode(query)
        self._run(camera, lambda: self._agent.encoder_json(host, path), "Камера не відповіла. Спробуйте ще раз", False)

    def _run(self, camera, call, fail_text, target_send):
        def work():
            try:
                state = call()
            except Exception:
                state = None
            if state is not None and state.get("httpStatus") == 404:
                self._got.emit(camera, {"httpStatus": 404}, fail_text, target_send)
            elif state is not None and state.get("httpStatus") == 400:
                self._got.emit(camera, None, "Камера не прийняла це значення", target_send)
            elif state is None or not state.get("ok"):
                self._got.emit(camera, None, fail_text, target_send)
            else:
                self._got.emit(camera, state, "", target_send)

        if self._run_async:
            threading.Thread(target=work, name="camera-zone", daemon=True).start()
        else:
            work()

    def _take(self, camera, state, message, target_send):
        was_busy = self._busy and not target_send
        if target_send:
            self._sending = False
        else:
            self._busy = False
            self._polling = False
        if camera != self._camera:
            return
        if state is not None and state.get("httpStatus") == 404:
            self._absent[camera] = self._clock()
            self._state = None
            if was_busy:
                self._message = message
            self._set_mode()
            self.changed.emit()
            return
        if state is not None:
            self._state = state
            if not target_send:
                self._message = ""
            self._misses = 0
        elif was_busy:
            self._message = message
            self._state = self._before  # what the camera had before; asked again at once
            QTimer.singleShot(0, self.refresh)
        elif not target_send:
            # A poll without an answer: one lost packet keeps the controls, three in a row hide them.
            self._misses += 1
            if self._misses >= 3:
                self._state = None
        self._set_mode()
        if state is not None and not self._busy:
            self._fix_old_values()
        if state is not None and not self._busy and not self._zone_wanted and self.enabled:
            self._settings({"enabled": 0}, {"enabled": False})  # only the mark: the camera keeps no window
        self._update_shown()
        self.changed.emit()
        if self._sends() and not self._sending:
            self._schedule()  # a newer target came while this one was on its way
        if was_busy and self._pending_zoom is not None:
            pending, self._pending_zoom = self._pending_zoom, None
            if state is not None:  # refused: the steps on top of it are dropped too
                self._set_zoom(pending)

    def _fix_old_values(self):
        """A camera saved with older ranges (15 %, ×8, a dragged place; Uhiles ≤0.2.16 keeps them): put into the
        new ones once (owner 2026-12-10: size 20–50 %, ×2–×6, corners only; no «Поміняти місцями» any more: the zone
        full screen from before is put back)."""
        s = self._state or {}
        query = {}
        try:
            size, zoom = int(s.get("size") or SIZE_DEFAULT), int(s.get("zoom") or ZOOM_DEFAULT * 10)
        except (TypeError, ValueError):
            return
        if not SIZE_MIN <= size <= SIZE_MAX:
            query["size"] = int(_clamp(size, SIZE_MIN, SIZE_MAX))
        if not ZOOM_MIN * 10 <= zoom <= ZOOM_MAX * 10:
            query["zoom"] = int(_clamp(zoom, ZOOM_MIN * 10, ZOOM_MAX * 10))
        if str(s.get("place") or "br") not in PLACES:
            query["place"] = self.place
        if s.get("swap"):
            query["swap"] = 0
        key = tuple(sorted(query.items()))
        if not query or key == self._fixed:
            return
        self._fixed = key
        self._settings(query, dict(query))
