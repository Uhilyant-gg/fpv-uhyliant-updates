"""«Супровід об'єкта» (till 2026-12-25 «Захват цілі») with the camera (owner 2026-12-16; `cameraZone` in QML, the camera's API is /api/v1/zone).

The pilot captures with the RIGHT mouse button on the main video (a click with a target held releases it; the left
button does nothing) or with the radio's «Захват цілі» switch (middle = capture at the screen's centre, up = release,
down = nothing). The mouse works in ANY steady position of the switch; the switch's priority is that every MOVE of it
wins over the last click (owner 2026-12-16, «тумблер в верхньому положенні, а права кнопка все одно не робить
захват»): into the middle = capture at the centre, up = release, down = nothing. A target the mouse captured with the
switch up stays until a right click releases it or the switch moves.

What a capture does is the pilot's choice (target_look.mode, «Що робить захват»):

- «Вести об'єкт» (``track``, default; till 2026-12-25 «Стежити за ціллю»): the STATION follows the target on every
  decoded frame of the big view — the ground clicked, or the object itself once it moves against the ground
  (object_tracker.TargetTracker inside zone_tracker's runtime, owner 2026-12-25) — and the frame on the video and the zoom window take its place in the very frame on the screen (owner
  2026-12-17, «Б»: the camera's place came ≤5×/s, ahead of the picture by the video's delay, the zoom window jerked; its
  tracker kept the camera's processor busy, ~50 % of it while armed at 84–87 °C). The camera is then neither armed nor
  asked to track. Only where the station gets no frames of the big view (``can_track``: no numpy, its decoder stopped)
  the camera's own tracker is the fallback: armed every ARM_S, locked at the capture (the frame the pilot saw: lock,
  age), leading while it answers; frames back = the station takes over and the camera lets go. Lost inside the frame =
  «шукаю…» for as long as it takes; out of the frame OUT_S = released; a click on plain ground captures nothing
  (LOST_GRACE_S).
- «Точка на екрані» (``point``): the frame stays where the pilot clicked (the switch: the screen's centre); nothing is
  tracked, neither here nor on the camera (no lock, no arm); the camera is told nothing.

Released: ``off=1`` — the camera forgets its tracker's target.

Which camera (owner 2026-12-28, «клік супроводу на меншому екрані, наприклад камера 2, ставить супровід саме на ній»):
the object is followed on the camera whose picture was right-clicked, small or big, also with the cameras swapped
(TargetSource.qml keeps which one; its player feeds zone_tracker); one object at a time, a click on another camera
moves the capture there. The radio's switch captures at the centre of the big picture. On a second camera
(«Камера 2 · USB» or any other stream; setSecond) the station's own tracker follows it and the main camera's tracker is
not asked (it sees only its own sensor). Swapping the pictures changes nothing for a held object: its mark and zoom
window stay with its camera (till 2026-12-28 the swap let it go).

No picture (noPicture): the followed camera's frames stopped (FRAMES_STALE_S) and no camera's tracker leads — always
so on a second camera, which has none: the object counts as lost («шукаю…», amber) and a line says so, the mark never
goes over to another camera; frames back = the station goes on from where it was.

A stale target (owner 2026-12-16, «Автоперевірка 2.1.31»: the camera kept tracking a target of an earlier flight while
the station showed none): whenever the camera says it holds a target the station does not, the station releases it —
checked on the first answer at flight start and after every reconnect, and on every poll after. The radio's switch
has priority: standing in the middle («захват») at flight start / a reconnect, the camera's target is the switch's —
kept and shown where the camera holds it.

No «more quality in the frame» (the encoder's ROI): on the owner's drone E3822A (2026-12-16, «захват робить перешкоди
в районі цілі») every QP change in the frame (-2…-6, 100 kbit/s … 3.7 Mbit/s) made it grainy and flickering and froze
the rest of the picture (the encoder pays for the frame with the whole picture's quality). The frame only marks the
target, so the station no longer sends the camera the frame's place (``pt``); a camera whose firmware still has a QP
change saved (``roi`` ≠ 0, Uhiles up to 2.1.30) gets ``roi=0`` once.

The camera's old zoom window («Зона», removed by the owner 2026-12-16) is kept switched off: a camera whose firmware
still has it on from before gets ``enabled=0`` once.

NOT verified on the real SSC30KQ (test day: both modes, the switch's priority). The picture with the frame on: E3822A
2026-12-16, same as without it.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from camera_agent import ZONE_ARM, ZONE_LOCK
from number_utils import clamp as _clamp

PATH = "/api/v1/zone"
POLL_MS = 3000
NO_ZONE_S = 300.0  # a firmware without /api/v1/zone (404) is asked again only after this
UNIT = 10000  # the camera's coordinates: the main picture's width / height
MODES = ("track", "point")
LOST_GRACE_S = 0.8  # nothing to search for (a click on plain ground) this long: released
OUT_S = 2.0  # the target left the frame: «ціль за кадром» this long (back = taken up again), then released
SHOWN = 0.1  # the part of the picture the frame stands for (only its middle is drawn: TargetFrame.qml)
LEAD_S = 0.12  # the station sees the ground this much later than the camera's sensor (video delay)
ARM_S = 1.0  # the camera's tracker is armed this often while the capture is on (it keeps its frames 3 s)
CAM_STALE_S = 1.0  # no answer of the camera's tracker this long: the station's own tracker leads again
CAM_WAIT_S = 0.6  # a lock the camera did not take up in this time (plain ground, busy port): the station's leads


class CameraZone(QObject):
    changed = Signal()
    trackingChanged = Signal()  # wants_tracking() changed (the station's tracker starts at aim_point() / stops)
    _got = Signal(str, object, bool)  # camera id, the camera's state (or None), a change (not a poll)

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
        self.switch_holds = lambda: False  # the radio's switch stands in «захват» (controller_actions)
        self._on_second = (
            False  # the object is followed on another camera's picture (not the main one): the station tracks
        )
        self._blind = False  # the followed camera's frames stopped and no camera's tracker leads (noPicture)
        self._cam_refused = False  # the camera's tracker was asked for this object and did not take it
        self._fresh = True  # the next answer is the first one of this camera / since it was gone: reconcile
        self._camera = ""
        self._state: dict | None = None
        self._absent: dict[str, float] = {}
        self._polling = False
        self._sending = False  # a request waits for its answer
        self._misses = 0
        self._mode = "track"  # target_look.mode
        self._aim_point = (0.5, 0.5)  # the last capture (fractions of the main picture)
        self._has_target = False
        self._kind = "track"  # what the held target is (the mode at its capture, or the mode switched to)
        self._tracking = False
        self._lost_since: float | None = None
        self._out = False  # lost because it left the frame
        self._target: tuple[float, float] | None = None
        self._sent_at = -1e9  # the last request that changes the camera (its answer brings the state)
        self._capture_on = True  # «Захват цілі» (target_look.enabled): the camera's tracker is kept armed
        self._cam = False  # the camera's own tracker was asked to hold this target
        self._cam_held = False  # … and said it holds it (since the lock)
        self._cam_state = 0
        self._cam_at = -1e9  # its last answer (or the lock)
        self._got.connect(self._take)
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

    @Property(bool, notify=changed)
    def searching(self):
        """The followed target is lost: the frame stays on its last place while it is searched for."""
        return self._has_target and (self._lost_since is not None or self._blind)

    @Property(bool, notify=changed)
    def noPicture(self):
        """The followed object's camera gives no frames (and no camera's own tracker holds it): it is lost until they
        come back. Said in a line by the flight screen."""
        return self._has_target and self._blind

    @Property(bool, notify=changed)
    def outside(self):
        """The held target left the frame: «ціль за кадром» (released after OUT_S unless it comes back)."""
        return self._has_target and self._lost_since is not None and self._out

    @Property(str, notify=changed)
    def info(self):
        """A short line for the «Захват цілі» ⚙: who leads the target (no ROI: the frame only marks it)."""
        parts = []
        trk = self._s("trk") or {}
        if self._station_leads() and self._has_target and self._kind == "track":
            parts.append("об’єкт веде станція")
        elif self._cam_live():
            cpu = trk.get("cpu") if isinstance(trk, dict) else None
            text = "об’єкт веде камера"
            if isinstance(cpu, (int, float)) and cpu > 0:
                text += f" (процесор {cpu:.0f} %)"
            parts.append(text)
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
        In any position of the radio's switch (only its next move wins over the click)."""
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
        self._blind = False
        self._cam_refused = False
        self._lost_timer.stop()
        was = self._tracking
        self._has_target = True
        self._kind = self._mode
        self._target = (x, y)
        self._tell_tracking()
        if was and self._tracking and self._tracker is not None:
            self._tracker.aim(x, y)  # else the tracker starts there (startup_cameras, trackingChanged)
        self._update_shown()
        if self._kind == "track":
            self._lock_on_camera(x, y)
        else:
            self._cam = self._cam_held = False
        self.changed.emit()

    @Slot(str)
    def setMode(self, mode):
        """«Що робить захват» (target_look.mode). A held target goes on in the new mode where it is now."""
        if mode not in MODES or mode == self._mode:
            return
        self._mode = mode
        if self._has_target and self._target is not None:
            if mode == "point" and self._cam:
                self._release_on_camera()  # the camera's tracker lets go
            self.aim(*self._target)
        self.changed.emit()

    @Slot()
    def clearTarget(self):
        """Released (a right click, the radio's switch up, Esc, out of the frame too long, the capture switched off):
        the camera forgets the target."""
        self._lost_timer.stop()
        self._lost_since = None
        self._out = False
        self._blind = False
        if not self._has_target:
            return
        self._has_target = False
        self._target = None
        if self._tracker is not None:
            self._tracker.clearShown()
        self._tell_tracking()
        self._cam = self._cam_held = False
        self._cam_state = 0
        self._release_on_camera()
        self.changed.emit()

    # --- the camera's own tracker -------------------------------------------------------------------
    @Slot(bool)
    def setSecond(self, on):
        """The camera the object is (or will be) followed on is another one than the main camera (on; «Камера 2 · USB»,
        any other stream) or the main one again (owner 2026-12-28: the camera whose picture was clicked). There the
        station's own tracker follows it; the main camera's tracker sees only its own sensor: not asked, and let go if
        it held the object. A held object is NOT let go here: who moves it to another camera aims anew (aim)."""
        on = bool(on)
        if on == self._on_second:
            return
        self._on_second = on
        if on and self._cam:
            self._cam = self._cam_held = False
            self._cam_state = 0
            self._release_on_camera()
        self.changed.emit()

    @Property(bool, notify=changed)
    def onSecond(self):
        return self._on_second

    def _tracker_host(self) -> str | None:
        """The camera's address when its agent passes the camera's own tracker (never for a second camera's picture)."""
        if self._on_second:
            return None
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
        """The camera captures the ground at (x, y) on the frame the pilot saw and follows it itself — only where the
        station cannot follow it (no frames of the big view reach its tracker)."""
        self._cam = False
        self._cam_held = False
        self._cam_state = 0
        if self._station_leads():
            return
        host = self._tracker_host()
        if host is None:
            return
        if self._agent.zone_target(host, int(x * UNIT), int(y * UNIT), flags=ZONE_LOCK, age_ms=self._age_ms()):
            self._cam = True
            self._cam_at = self._clock()

    def _release_on_camera(self):
        """The camera forgets its tracker's target (off=1): at once by the agent's fast path, and by
        the bridge (its answer brings the state)."""
        target = self._target_camera()
        if target is None:
            return
        camera, host = target
        fast = getattr(self._agent, "zone_target", None)
        if fast is not None:
            fast(host, 0, 0, off=True)
        self._sending = True
        self._sent_at = self._clock()
        self._run(camera, lambda: self._agent.encoder_json(host, PATH + "?off=1"), True)

    def _station_leads(self) -> bool:
        """The station follows the target itself (frames of the big view reach its tracker): the camera is not asked."""
        check = getattr(self._tracker, "can_track", None)
        try:
            return bool(check()) if check is not None else False
        except Exception:  # noqa: BLE001 - a doubt: the old way (the camera's tracker beside the station's)
            return False

    def _no_frames(self) -> bool:
        """The station's tracker says the followed camera's frames do not reach it (a tracker that cannot tell: no)."""
        check = getattr(self._tracker, "can_track", None)
        try:
            return check is not None and not check()
        except Exception:  # noqa: BLE001 - a doubt: not said
            return False

    def _see_picture(self):
        """Every ARM_S: a followed object whose camera gives no frames, with no camera's tracker holding or taking it
        (a second camera has none), is lost; frames back = the station's tracker goes on."""
        frames = not self._no_frames()
        if frames or self._cam_held:
            self._cam_refused = False
        waited = self._cam and not self._cam_held and not self._cam_refused  # asked, its answer not due yet
        blind = self._has_target and self._kind == "track" and not frames and not self._cam_live() and not waited
        if blind != self._blind:
            self._blind = blind
            self.changed.emit()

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
        """Every ARM_S: the camera's tracker armed while a followed capture may come — only where the station cannot
        follow a target itself; a camera gone silent gives the lead back; the station's frames back = it takes over
        (the camera lets go), gone while a target is held = the camera's tracker takes it where it is."""
        if self._station_leads():
            if self._cam:
                self._station_takes_over()
            self._see_picture()
            return
        if self._has_target and self._kind == "track" and not self._cam and self._target is not None:
            self._lock_on_camera(*self._target)  # the station lost its frames: the camera's tracker, if it has one
        if self._cam and self._cam_held and not self._cam_live():
            self._camera_gone()
        elif self._cam and not self._cam_held and self._clock() - self._cam_at >= CAM_WAIT_S:
            self._cam = False  # never taken up: the station's tracker goes on alone
            self._cam_refused = True
        self._see_picture()
        if not self._capture_on or self._mode != "track" or self._cam_live():
            return
        host = self._tracker_host()
        if host is not None:
            self._agent.zone_target(host, 0, 0, flags=ZONE_ARM)  # no place: «arm=1» alone

    def _station_takes_over(self):
        """The station's frames came back while the camera's tracker led: the station follows the target from where
        the camera held it, the camera lets go (its processor freed)."""
        self._cam = self._cam_held = False
        self._cam_state = 0
        tr = self._tracker
        if tr is not None and self._has_target and self._target is not None:
            tr.aim(*self._target)
        self._release_on_camera()
        self.changed.emit()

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
                self._cam_refused = True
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

    def _update_shown(self):
        """The frame on the main video stands on the target (TargetFrame.qml draws it at the middle of `shown`)."""
        tr = self._tracker
        if tr is None or not self._has_target or self._target is None:
            return
        tr.setShown(self._target[0] - SHOWN / 2, self._target[1] - SHOWN / 2, SHOWN, SHOWN)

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
            return  # its answer carries the state
        self._polling = True
        self._run(camera, lambda: self._agent.encoder_json(host, PATH), False)

    def _target_camera(self):
        camera = getattr(self._devices, "activeId", "") or ""
        host = self._connections.control_host(camera) if camera else ""
        if camera != self._camera:
            self._camera = camera
            self._state = None
            self._fresh = True
            if self._has_target:
                self._has_target = False  # another camera: the old target means nothing there
                self._target = None
                self._cam = self._cam_held = False
                self._tell_tracking()
            self.changed.emit()
        if not host or not self._agent.runs_ours_at(host):
            self._fresh = True  # gone (the link, the agent): its first answer back is a reconnect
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

    def _run(self, camera, call, change):
        def work():
            try:
                state = call()
            except Exception:
                state = None
            if state is not None and state.get("httpStatus") in (400, 404):
                self._got.emit(camera, {"httpStatus": state.get("httpStatus")}, change)
            elif state is None or not state.get("ok"):
                self._got.emit(camera, None, change)
            else:
                self._got.emit(camera, state, change)

        if self._run_async:
            threading.Thread(target=work, name="camera-zone", daemon=True).start()
        else:
            work()

    def _take(self, camera, state, change):
        if change:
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
            self.changed.emit()
            return
        if state is not None:
            self._state = state
            self._misses = 0
        elif not change:
            # A poll without an answer: one lost packet keeps the state, three in a row forget it.
            self._misses += 1
            if self._misses >= 3:
                self._state = None
                self._fresh = True
        if state is not None and (state.get("enabled") or state.get("swap") or state.get("roi")):
            self._window_off(camera)
        elif state is not None and not change:
            self._reconcile(state)
        self.changed.emit()

    def _reconcile(self, state):
        """The camera's own tracker holds a target the station does not show (a stale one): released — unless, at
        flight start / a reconnect, the radio's switch stands in «захват»: then it is the switch's target, shown."""
        fresh, self._fresh = self._fresh, False
        trk = state.get("trk") if isinstance(state.get("trk"), dict) else {}
        try:
            held = int(trk.get("s") or 0)
        except (TypeError, ValueError):
            held = 0
        if self._has_target and self._kind == "track" and not self._on_second:
            return  # the station holds one too: the camera's is it
        if not held and not state.get("target"):
            return
        if fresh and not self._has_target and held and self.switch_holds() and not self._on_second:
            try:
                x, y = float(trk.get("x", 0)) / UNIT, float(trk.get("y", 0)) / UNIT
            except (TypeError, ValueError):
                x, y = 0.5, 0.5
            self.aim(x, y)  # the switch's: shown where the camera holds it
            return
        if self._sending:
            return
        self._cam = self._cam_held = False
        self._release_on_camera()

    def _window_off(self, camera):
        """The camera's old zoom window («Зона», removed 2026-12-16) on from before, or a QP change (ROI) saved: both
        off (kept so on flash). The ROI made the picture worse in and round the frame (module docstring)."""
        if self._sending:
            return
        target = self._target_camera()
        if target is None or target[0] != camera:
            return
        host = target[1]
        self._sending = True
        self._sent_at = self._clock()
        self._run(camera, lambda: self._agent.encoder_json(host, PATH + "?enabled=0&swap=0&roi=0"), True)
