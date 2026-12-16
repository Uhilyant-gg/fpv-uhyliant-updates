"""«Захват цілі» with the camera (owner 2026-12-16; `cameraZone` in QML, the camera's API is /api/v1/zone).

The pilot captures with the RIGHT mouse button on the main video (a click with a target held releases it; the left
button does nothing) or with the radio's «Захват цілі» switch (middle = capture at the screen's centre, up = release,
down = nothing). The switch has priority: while it stands in the middle or up the mouse changes nothing (controller
actions, `mouse_free`), and every move of the switch wins over the last click.

What a capture does is the pilot's choice (target_look.mode, «Що робить захват»):

- «Стежити за ціллю» (``track``, default): the camera's own tracker finds the clicked ground on the frame the pilot saw
  (lock, age) and follows it on its full-sensor frames; the frame on the video follows it, and the camera's encoder
  gives that place more bits (ROI). The station's tracker (zone_tracker) runs beside it and leads when the camera
  cannot (plain ground, the USB picture took its port, no answers for CAM_STALE_S); meanwhile the camera gets the
  station's place for its ROI (``pt``). While the capture is on, the camera is «armed» every ARM_S: it keeps its
  newest frames for a click to come. Lost inside the frame = «шукаю…» for as long as it takes; out of the frame
  OUT_S = released; a click on plain ground captures nothing (LOST_GRACE_S).
- «Точка на екрані» (``point``): the frame stays where the pilot clicked (the switch: the screen's centre); nothing is
  tracked, neither here nor on the camera (no lock, no arm); the camera's encoder gives that fixed place more bits
  (``pt=1&x&y``).

Released: ``off=1`` — the camera forgets its tracker's target and the ROI place.

The camera's old zoom window («Зона», removed by the owner 2026-12-16) is kept switched off: a camera whose firmware
still has it on from before gets ``enabled=0`` once.

NOT verified on the real SSC30KQ (test day: the ROI place on the drone, both modes, the switch's priority).
"""

from __future__ import annotations

import threading
import time
import urllib.parse

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from camera_agent import ZONE_ARM, ZONE_LOCK
from number_utils import clamp as _clamp

PATH = "/api/v1/zone"
POLL_MS = 3000
NO_ZONE_S = 300.0  # a firmware without /api/v1/zone (404) is asked again only after this
UNIT = 10000  # the camera's coordinates: the main picture's width / height
MODES = ("track", "point")
WORDS = {"track": "Ціль", "point": "Точка"}  # beside the frame on the video
LOST_GRACE_S = 0.8  # nothing to search for (a click on plain ground) this long: released
OUT_S = 2.0  # the target left the frame: «ціль за кадром» this long (back = taken up again), then released
SHOWN = 0.1  # the part of the picture the frame stands for (only its middle is drawn: TargetFrame.qml)
SEND_GAP_S = 0.2  # the ROI place through the agent's bridge at most this often (one HTTP request each)
MOVE_MIN = 60  # units: a smaller move of the place is not sent again
LEAD_S = 0.12  # the station sees the ground this much later than the camera's sensor (video delay)
ARM_S = 1.0  # the camera's tracker is armed this often while the capture is on (it keeps its frames 3 s)
CAM_STALE_S = 1.0  # no answer of the camera's tracker this long: the station's own tracker leads again
CAM_WAIT_S = 0.6  # a lock the camera did not take up in this time (plain ground, busy port): the station's leads


class CameraZone(QObject):
    changed = Signal()
    trackingChanged = Signal()  # wants_tracking() changed (the station's tracker starts at aim_point() / stops)
    _got = Signal(str, object, bool)  # camera id, the camera's state (or None), a place send

    def __init__(
        self,
        devices,
        connections,
        agent,
        tracker=None,
        run_async=True,
        poll_ms=POLL_MS,
        clock=time.monotonic,
    ):
        super().__init__()
        self._clock = clock
        self._devices = devices
        self._connections = connections
        self._agent = agent
        self._tracker = tracker
        self._run_async = run_async
        self.mouse_free = lambda: True  # the radio's switch lets the mouse capture (controller_actions)
        self._camera = ""
        self._state: dict | None = None
        self._absent: dict[str, float] = {}
        self._polling = False
        self._sending = False  # a request waits for its answer
        self._misses = 0
        self._no_point: set[str] = set()  # cameras whose firmware refused ``pt`` (older Uhiles): no ROI place there
        self._mode = "track"  # target_look.mode
        self._aim_point = (0.5, 0.5)  # the last capture (fractions of the main picture)
        self._has_target = False
        self._kind = "track"  # what the held target is (the mode at its capture, or the mode switched to)
        self._tracking = False
        self._lost_since: float | None = None
        self._out = False  # lost because it left the frame
        self._target: tuple[float, float] | None = None
        self._sent: tuple[int, int] | None = None  # the ROI place the camera has
        self._sent_at = -1e9
        self._capture_on = True  # «Захват цілі» (target_look.enabled): the camera's tracker is kept armed
        self._cam = False  # the camera's own tracker was asked to hold this target
        self._cam_held = False  # … and said it holds it (since the lock)
        self._cam_state = 0
        self._cam_at = -1e9  # its last answer (or the lock)
        self._got.connect(self._take)
        self._send_timer = QTimer(self)
        self._send_timer.setSingleShot(True)
        self._send_timer.timeout.connect(self._send_point)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.refresh)
        if poll_ms > 0:
            self._timer.start()
        self._lost_timer = QTimer(self)
        self._lost_timer.setSingleShot(True)
        self._lost_timer.timeout.connect(self._check_lost)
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
        """Our firmware answers /api/v1/zone (Uhiles 0.2.14+)."""
        return self._state is not None

    @Property(bool, notify=changed)
    def hasTarget(self):
        return self._has_target

    @Property(str, notify=changed)
    def kind(self):
        """What the held target is: "track" (followed) or "point" (a fixed place on the screen)."""
        return self._kind

    @Property(str, notify=changed)
    def word(self):
        """The short word beside the frame on the video: «Ціль» / «Точка» ("" with nothing held)."""
        return WORDS[self._kind] if self._has_target else ""

    @Property(bool, notify=changed)
    def searching(self):
        """The followed target is lost: the frame stays on its last place while it is searched for."""
        return self._has_target and self._lost_since is not None

    @Property(bool, notify=changed)
    def outside(self):
        """The held target left the frame: «ціль за кадром» (released after OUT_S unless it comes back)."""
        return self.searching and self._out

    @Property(str, notify=changed)
    def info(self):
        """A short line for the «Захват цілі» ⚙: who leads the target and whether the encoder gives it more bits."""
        parts = []
        trk = self._s("trk") or {}
        if self._cam_live():
            cpu = trk.get("cpu") if isinstance(trk, dict) else None
            text = "ціль веде камера"
            if isinstance(cpu, (int, float)) and cpu > 0:
                text += f" (процесор {cpu:.0f} %)"
            parts.append(text)
        if self._has_target and self._state is not None:
            if self._camera in self._no_point and not self._cam_live():
                parts.append("прошивка камери не покращує якість у рамці: оновіть Uhiles")
            elif self._s("roiOn") is True:
                parts.append("камера дає рамці більше якості")
            elif self._s("roiOn") is False and self._clock() - self._sent_at > 1.0:
                parts.append("кодер камери не дав рамці більше якості")
        return " · ".join(parts)

    def wants_tracking(self) -> bool:
        """The station's own tracker runs: a followed target is held."""
        return self._has_target and self._kind == "track"

    def aim_point(self) -> tuple[float, float]:
        return self._aim_point

    # --- actions ------------------------------------------------------------------------------
    @Slot(float, float)
    def click(self, x, y):
        """A RIGHT click on the main video (fractions of its frame): nothing held = capture there; held = release.
        Nothing while the radio's switch holds the capture (middle) or the release (up)."""
        if not self.mouse_free():
            return
        if self._has_target:
            self.clearTarget()
        else:
            self.aim(x, y)

    @Slot(float, float)
    def aim(self, x, y):
        """Capture at (x, y) (fractions of the main picture), whatever was held before: the mouse (click) or the radio's
        switch (the screen's centre)."""
        try:
            x, y = _clamp(float(x), 0.0, 1.0), _clamp(float(y), 0.0, 1.0)
        except (TypeError, ValueError):
            return
        self._aim_point = (x, y)
        self._lost_since = None
        self._out = False
        self._lost_timer.stop()
        was = self._tracking
        self._has_target = True
        self._kind = self._mode
        self._target = (x, y)
        self._sent = None
        self._tell_tracking()
        if was and self._tracking and self._tracker is not None:
            self._tracker.aim(x, y)  # else the tracker starts there (startup_cameras, trackingChanged)
        self._update_shown()
        if self._kind == "track":
            self._lock_on_camera(x, y)
        else:
            self._cam = self._cam_held = False
        self._schedule()
        self.changed.emit()

    @Slot(str)
    def setMode(self, mode):
        """«Що робить захват» (target_look.mode). A held target goes on in the new mode where it is now."""
        if mode not in MODES or mode == self._mode:
            return
        self._mode = mode
        if self._has_target and self._target is not None:
            if mode == "point" and self._cam:
                self._release_on_camera()  # the camera's tracker lets go; the place below keeps the ROI there
            self.aim(*self._target)
        self.changed.emit()

    @Slot()
    def clearTarget(self):
        """Released (a right click, the radio's switch up, Esc, out of the frame too long, the capture switched off):
        the camera forgets the target and the ROI place."""
        self._lost_timer.stop()
        self._lost_since = None
        self._out = False
        if not self._has_target:
            return
        self._has_target = False
        self._target = None
        self._sent = None
        self._send_timer.stop()
        if self._tracker is not None:
            self._tracker.clearShown()
        self._tell_tracking()
        self._cam = self._cam_held = False
        self._cam_state = 0
        self._release_on_camera()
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
        host = self._tracker_host()
        if host is None:
            return
        if self._agent.zone_target(host, int(x * UNIT), int(y * UNIT), flags=ZONE_LOCK, age_ms=self._age_ms()):
            self._cam = True
            self._cam_at = self._clock()

    def _release_on_camera(self):
        """The camera forgets its tracker's target and the ROI place (off=1): at once by the agent's fast path, and by
        the bridge (its answer brings the state)."""
        target = self._target_camera()
        if target is None:
            return
        camera, host = target
        fast = getattr(self._agent, "zone_target", None)
        if fast is not None:
            fast(host, 0, 0, off=True)
        self._sending = True
        self._run(camera, lambda: self._agent.encoder_json(host, PATH + "?off=1"), True)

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
        """Every ARM_S: the camera's tracker armed while a followed capture may come; a camera gone silent gives the
        lead back."""
        if self._cam and self._cam_held and not self._cam_live():
            self._camera_gone()
        elif self._cam and not self._cam_held and self._clock() - self._cam_at >= CAM_WAIT_S:
            self._cam = False  # never taken up: the station's tracker goes on alone
            self._schedule()
        if not self._capture_on or self._mode != "track" or self._cam_live():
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
        self._schedule()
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
                self._schedule()
            return
        self._cam_held = True
        self._cam_at = now
        self._cam_state = state
        x, y = _clamp(float(report.get("x", 0.0)), 0.0, 1.0), _clamp(float(report.get("y", 0.0)), 0.0, 1.0)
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
        self._update_shown()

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
        if tr is None or not self.wants_tracking() or self._lost_since is None:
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

    # --- the target from the station's tracker ----------------------------------------------------------
    def _tracked(self):
        """The station's tracker moved (GUI thread): the frame follows it unless the camera's own tracker leads."""
        tr = self._tracker
        if tr is None or not self.wants_tracking():
            return
        if self._cam_live():
            return  # the camera's own tracker leads (this one runs beside it, ready to take over)
        x, y = _clamp(float(tr.x), 0.0, 1.0), _clamp(float(tr.y), 0.0, 1.0)
        now = self._clock()
        was = (self._lost_since is not None, self._out)
        if tr.lost:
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
        self._target = (x, y)
        self._update_shown()
        self._schedule()

    def _update_shown(self):
        """The frame on the main video stands on the target (TargetFrame.qml draws it at the middle of `shown`)."""
        tr = self._tracker
        if tr is None or not self._has_target or self._target is None:
            return
        tr.setShown(self._target[0] - SHOWN / 2, self._target[1] - SHOWN / 2, SHOWN, SHOWN)

    # --- the ROI place: the camera's encoder gives it more bits ------------------------------------------
    def _sends_point(self) -> bool:
        """The camera gets the place for its ROI from the station: a fixed point, or a followed target while the
        station's own tracker leads (the camera's tracker places its ROI itself)."""
        if not self._has_target or self._target is None or self._camera in self._no_point:
            return False
        return self._kind == "point" or not self._cam

    def _schedule(self):
        if not self._sends_point() or self._sending:
            return
        wait = SEND_GAP_S - (self._clock() - self._sent_at)
        if wait <= 0:
            self._send_timer.stop()
            self._send_point()
        elif not self._send_timer.isActive():
            self._send_timer.start(int(wait * 1000) + 1)

    def _send_point(self):
        if self._sending or not self._sends_point():
            return
        ux, uy = int(self._target[0] * UNIT), int(self._target[1] * UNIT)
        if self._sent is not None and abs(ux - self._sent[0]) < MOVE_MIN and abs(uy - self._sent[1]) < MOVE_MIN:
            return
        target = self._target_camera()
        if target is None:
            return
        camera, host = target
        self._sending = True
        self._sent = (ux, uy)
        self._sent_at = self._clock()
        path = PATH + "?" + urllib.parse.urlencode({"pt": 1, "x": ux, "y": uy})
        self._run(camera, lambda: self._agent.encoder_json(host, path), True)

    # --- the camera's state ---------------------------------------------------------------------------
    @Slot()
    def refresh(self):
        if self._polling:
            return
        target = self._target_camera()
        if target is None:
            return
        camera, host = target
        if self._clock() - self._absent.get(camera, -1e9) < NO_ZONE_S:
            return
        if self._sending and self._clock() - self._sent_at < 2.0:
            return  # the place's answer carries the state
        self._polling = True
        self._run(camera, lambda: self._agent.encoder_json(host, PATH), False)

    def _target_camera(self):
        camera = getattr(self._devices, "activeId", "") or ""
        host = self._connections.control_host(camera) if camera else ""
        if camera != self._camera:
            self._camera = camera
            self._state = None
            if self._has_target:
                self._has_target = False  # another camera: the old target means nothing there
                self._target = None
                self._sent = None
                self._cam = self._cam_held = False
                self._tell_tracking()
            self.changed.emit()
        if not host or not self._agent.runs_ours_at(host):
            if self._state is not None:
                self._state = None
                self.changed.emit()
            return None
        return camera, host

    def _tell_tracking(self):
        now = self.wants_tracking()
        if now != self._tracking:
            self._tracking = now
            self.trackingChanged.emit()

    def _run(self, camera, call, place_send):
        def work():
            try:
                state = call()
            except Exception:
                state = None
            if state is not None and state.get("httpStatus") in (400, 404):
                self._got.emit(camera, {"httpStatus": state.get("httpStatus")}, place_send)
            elif state is None or not state.get("ok"):
                self._got.emit(camera, None, place_send)
            else:
                self._got.emit(camera, state, place_send)

        if self._run_async:
            threading.Thread(target=work, name="camera-zone", daemon=True).start()
        else:
            work()

    def _take(self, camera, state, place_send):
        if place_send:
            self._sending = False
        else:
            self._polling = False
        if camera != self._camera:
            return
        status = (state or {}).get("httpStatus")
        if status == 404:
            self._absent[camera] = self._clock()
            self._state = None
            self.changed.emit()
            return
        if status == 400:
            if place_send:
                self._no_point.add(camera)  # an Uhiles before the ROI place: refused ``pt``; the capture goes on
            self.changed.emit()
            return
        if state is not None:
            self._state = state
            self._misses = 0
        elif place_send:
            self._sent = None  # not delivered: sent again
        else:
            # A poll without an answer: one lost packet keeps the state, three in a row forget it.
            self._misses += 1
            if self._misses >= 3:
                self._state = None
        if state is not None and (state.get("enabled") or state.get("swap")):
            self._window_off(camera)
        self.changed.emit()
        self._schedule()  # a newer place came while this one was on its way

    def _window_off(self, camera):
        """The camera's old zoom window («Зона», removed 2026-12-16) on from before: switched off (kept so on flash)."""
        if self._sending:
            return
        target = self._target_camera()
        if target is None or target[0] != camera:
            return
        host = target[1]
        self._sending = True
        self._run(camera, lambda: self._agent.encoder_json(host, PATH + "?enabled=0&swap=0"), True)
