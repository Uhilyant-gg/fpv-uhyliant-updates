"""«Зона» composed on the camera (owner, 2026-12-10): a window INTO the main video, like the USB picture.

The camera (Uhiles, Waybeam module uh_zone, image v0.2.14+) cuts the chosen ground from the sensor at its full
resolution with its second scaler and lays it into the frame before encoding, with more bits for it (ROI). ONE
stream: the zone is in the recording and the broadcast too, and it is far sharper than the PC's own enlargement
of the 720p picture. The station keeps choosing the target (right click) and following it (zone_tracker); this
sends the camera where the target is, how it moves and the window's settings: on/off, zoom ×2–×6, size 20–50 %, one
of the 4 corners, «Поміняти місцями» (the zone full screen, the whole field small).

The zone shows ONLY a target (owner 2026-12-10): a right click on the main video picks it, the window opens; a right
click on the window or Esc clear it and the window closes (the camera forgets it: off=1). No target, no window. The
«Зона» tile (or the Z key) switches the whole feature. The tracker losing it (out of the frame, no match): the window
stays on the last good place for SEARCH_S («шукаю ціль…», amber on screen) while the tracker searches the whole frame;
found again, it goes on by itself, else it closes (a click on plain ground, nothing to search for: LOST_GRACE_S).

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

NOT verified on the real SSC30KQ (test day: the detail at 4–8×, CPU and MMA with the USB picture too).
"""

from __future__ import annotations

import threading
import time
import urllib.parse
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import json_store
from zone_autozoom import AutoZoom

PATH = "/api/v1/zone"
POLL_MS = 3000
NO_ZONE_S = 300.0  # a firmware without the zone (404) is asked again only after this
UNIT = 10000  # the camera's coordinates: the main picture's width / height
SIZE_MIN, SIZE_MAX, SIZE_DEFAULT = 20, 50, 30  # owner 2026-12-10
ZOOM_MIN, ZOOM_MAX, ZOOM_DEFAULT = 2.0, 6.0, 4.0
PLACES = ("tr", "tl", "br", "bl")  # corners only: no free place (owner 2026-12-10)
LOST_GRACE_S = 0.8  # nothing to search for (a click on plain ground) this long: the window closes
SEARCH_S = 5.0  # a lost target is searched for this long (the window stays, amber), then the window closes
SEND_GAP_S = 0.2  # through the agent's bridge (an older agent): the target at most this often, one HTTP request each
# An agent that takes type 6 (camera_agent.zone_target) gets the target with every tracked frame instead: one datagram,
# no answer, no queue, passed at once to the camera's uh_zone (owner 2026-12-10: the window keeps up with the target).
RESEND_S = 1.0  # an unchanged target is sent again this often while it moves (the camera extrapolates ≤ 0.3 s)
MOVE_MIN = 12  # units: a smaller change of the target is not sent
VEL_MAX = 40000  # units a second (as the camera's limit)
LEAD_S = 0.12  # the station sees the ground this much later than the camera's sensor (video delay): sent ahead
REAIM_S = 0.4  # after a swap / zoom change in swap: the tracker starts anew on the new picture after this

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
# A right click that cannot open the window says why on the video (owner 2.1.13: «не запускається правою кнопкою»,
# nothing happened and nothing said why).
NOTICE_S = 4.0
NO_ANSWER_TEXT = "Зона: камера ще не відповіла — спробуйте за мить"


def problem_text(state: dict | None) -> str:
    code = str((state or {}).get("error") or "")
    if not code or code == "no-target":
        return ""
    return PROBLEMS.get(code, f"Камера не показує зону ({code})")


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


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
    _reaim = Signal()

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
        self._notice = ""  # why a right click opened no window (shown on the video a moment)
        self._aim_point = (0.5, 0.5)  # the last right click (fractions of the main picture)
        self._has_target = False  # the pilot picked a target and it is not lost: only then is there a window
        self._tracking = False
        self._lost_since: float | None = None
        self._fixed: tuple | None = None  # an older camera's out-of-range settings already corrected (once)
        # The target in the camera's coordinates (the whole field) and how it moves.
        self._target: tuple[float, float] | None = None
        self._vel = (0.0, 0.0)
        self._last_point: tuple[float, float, float] | None = None  # x, y, when (whole field)
        self._sent: tuple[int, int, int, int] | None = None
        self._sent_at = -1e9
        self._swap_shown = False  # the picture the tracker follows is the zone itself (swap confirmed)
        self._picture = (False, 0)  # what the main picture shows: (swapped, zoom × 10 while swapped)
        self._reaim_pending = False
        # A swap (or the zoom while swapped) was asked: the picture the tracker follows changes under it, so no target
        # is sent until the tracker starts anew on the new picture (else the crop would jump to a wrong place).
        self._hold = False
        self._store_path = Path(store_path) if store_path else None
        self._auto_zoom = self._load().get("autoZoom", True) is not False  # the pilot's choice (default Авто)
        self._manual = False  # the pilot changed the zoom himself: no «Авто» until the next target
        self._auto = AutoZoom(clock)
        self._knob: float | None = None  # the remote's zoom knob, last half step
        self._pending_zoom: int | None = None  # a zoom (×10) asked while another setting was on its way
        self._got.connect(self._take)
        self._reaim.connect(self._do_reaim)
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

    @Property(bool, notify=changed)
    def swapped(self):
        return bool(self._s("swap"))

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
        """Why the last right click opened no window (empty again after a moment)."""
        return self._notice

    def _say(self, text: str):
        if text:
            self._notice_timer.start()
        else:
            self._notice_timer.stop()
        if text != self._notice:
            self._notice = text
            self.noticeChanged.emit()

    @Property(str, notify=changed)
    def info(self):
        """A short line for the popup: the zoom really shown, the detail limit, the camera's cost."""
        if not self.active:
            return ""
        parts = []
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
        return self._mode == "camera" and self._has_target

    def aim_point(self) -> tuple[float, float]:
        return self._aim_point

    # --- actions ------------------------------------------------------------------------------
    @Slot(float, float)
    def aim(self, x, y):
        """A right click on the main video (fractions of its frame): the target. The window opens on it and the zone
        follows that ground. With the zone off a right click switches it on with this target in ONE request (owner
        2.1.13: the click did nothing while the tile was off; maximum automation). When no window can come, the pilot
        reads why on the video (notice)."""
        try:
            x, y = _clamp(float(x), 0.0, 1.0), _clamp(float(y), 0.0, 1.0)
        except (TypeError, ValueError):
            return
        if self._state is None:
            self._say(self.message or NO_ANSWER_TEXT)
            return
        switched = False
        if not self.enabled:
            if self._busy:
                self._say(NO_ANSWER_TEXT)
                return
            fx, fy = self._picture_to_field(x, y)
            ux, uy = int(_clamp(fx, 0.0, 1.0) * UNIT), int(_clamp(fy, 0.0, 1.0) * UNIT)
            self._settings({"enabled": 1, "x": ux, "y": uy, "vx": 0, "vy": 0}, {"enabled": True})
            if not self.enabled:
                self._say(self.message or NO_ANSWER_TEXT)
                return
            self._sent = (ux, uy, 0, 0)  # the target went with the switch: not sent again
            self._sent_at = self._clock()
            switched = True
        self._say("" if self._mode != "problem" else self.message)
        self._aim_point = (x, y)
        self._lost_since = None
        self._lost_timer.stop()
        self._manual = False  # a new target: «Авто» picks its zoom again
        self._auto.reset()
        self._last_point = None
        self._vel = (0.0, 0.0)
        if not switched:
            self._sent = None
        was = self._tracking
        self._has_target = True
        self._tell_tracking()
        if was and self._tracker is not None:
            self._tracker.aim(x, y)  # else the tracker starts there (startup_cameras, trackingChanged)
        if self.wants_tracking() and not self._hold:
            fx, fy = self._picture_to_field(x, y)
            self._target = (_clamp(fx, 0.0, 1.0), _clamp(fy, 0.0, 1.0))
            self._last_point = (*self._target, self._clock())
            self._update_shown()
            self._schedule()  # the camera opens the window at once
        self.changed.emit()

    @Slot()
    def clearTarget(self):
        """No target any more (a right click on the window, Esc, the tracker lost it): the window closes, the camera
        forgets the target."""
        self._lost_timer.stop()
        self._lost_since = None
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
        self._forget_on_camera()
        self.changed.emit()

    def _forget_on_camera(self):
        target = self._target_camera()
        if target is None or self._mode == "off":
            return
        camera, host = target
        fast = getattr(self._agent, "zone_target", None)
        if fast is not None:
            fast(host, 0, 0, off=True)  # at once, in order after the targets sent that way; the bridge says it too
        self._sending = True
        self._run(camera, lambda: self._agent.encoder_json(host, PATH + "?off=1"), "", True)

    def _tell_tracking(self):
        now = self.wants_tracking()
        if now != self._tracking:
            self._tracking = now
            self.trackingChanged.emit()

    def _check_lost(self):
        tr = self._tracker
        if tr is None or not self._has_target or self._lost_since is None:
            return
        if not tr.lost:
            self._lost_since = None
            self.changed.emit()
            return
        limit = SEARCH_S if getattr(tr, "searchable", True) else LOST_GRACE_S
        left = limit - (self._clock() - self._lost_since)
        if left > 0:
            self._lost_timer.start(int(left * 1000) + 1)
        else:
            self.clearTarget()

    @Slot(bool)
    def setEnabled(self, on):
        if not on:
            self.clearTarget()
        # on: no target from before (the window opens only at a right click)
        self._settings({"enabled": 1, "off": 1} if on else {"enabled": 0}, {"enabled": bool(on)})

    @Slot()
    def toggle(self):
        self.setEnabled(not self.enabled)

    @Slot()
    def swap(self):
        self._settings({"swap": 0 if self.swapped else 1}, {"swap": not self.swapped})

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
        if tr is None or not self._auto_zoom or self._manual or self._busy or self.swapped:
            return
        if not self.wants_tracking() or self._lost_since is not None or self._hold:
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
    def _picture_to_field(self, px, py) -> tuple[float, float]:
        """A point of the main picture (fractions) → the whole field (fractions). Swapped, the main picture is the
        zone: its middle is where the camera's crop stands (the target sent, kept inside the field)."""
        if not self._swap_shown or self._target is None:
            return px, py
        z = max(1.0, float(self._s("zoomNow") or self._s("zoom") or 10) / 10.0)
        half = 0.5 / z
        cx = _clamp(self._target[0], half, 1 - half)
        cy = _clamp(self._target[1], half, 1 - half)
        return cx + (px - 0.5) / z, cy + (py - 0.5) / z

    def _field_to_picture(self, fx, fy) -> tuple[float, float]:
        if not self.swapped:
            return fx, fy
        z = max(1.0, float(self._s("zoomNow") or self._s("zoom") or 10) / 10.0)
        half = 0.5 / z
        cx, cy = _clamp(fx, half, 1 - half), _clamp(fy, half, 1 - half)
        return 0.5 + (fx - cx) * z, 0.5 + (fy - cy) * z

    def _tracked(self):
        """The tracker moved (GUI thread): the target in the whole field, how fast it goes, sent soon."""
        tr = self._tracker
        if tr is None or not self.wants_tracking() or self._hold or self._reaim_pending:
            return
        x, y = self._picture_to_field(float(tr.x), float(tr.y))
        x, y = _clamp(x, 0.0, 1.0), _clamp(y, 0.0, 1.0)
        now = self._clock()
        if tr.following and self._last_point is not None:
            lx, ly, lt = self._last_point
            dt = now - lt
            if 0.015 < dt < 0.5:
                vx, vy = (x - lx) / dt, (y - ly) / dt
                self._vel = (0.5 * vx + 0.5 * self._vel[0], 0.5 * vy + 0.5 * self._vel[1])
        else:
            self._vel = (0.0, 0.0)
        was_searching = self._lost_since is not None
        if tr.lost:
            self._vel = (0.0, 0.0)  # the zone stands on the last good spot while the target is searched for
            if self._lost_since is None:
                self._lost_since = now
                limit = SEARCH_S if getattr(tr, "searchable", True) else LOST_GRACE_S
                self._lost_timer.start(int(limit * 1000) + 1)
        else:
            self._lost_since = None
        if was_searching != (self._lost_since is not None):
            self.changed.emit()  # «шукаю ціль…» on / off
        self._auto_step()
        self._last_point = (x, y, now)
        self._target = (x, y)
        self._update_shown()
        self._schedule()

    def _schedule(self):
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
        if fast is None or self._sent is None or not self.wants_tracking() or self._target is None:
            return False
        target = self._target_camera()
        if target is None or not self._agent.zone_fast_at(target[1]):
            return False
        query = self._target_values()
        if not fast(target[1], query["x"], query["y"], query["vx"], query["vy"]):
            return False
        self._sent = (query["x"], query["y"], query["vx"], query["vy"])
        self._sent_at = self._clock()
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
        if self._sending or not self.wants_tracking():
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
        path = PATH + "?" + urllib.parse.urlencode(query)
        self._run(camera, lambda: self._agent.encoder_json(host, path), "", True)

    def _update_shown(self):
        """The corner marks on the main video lie on the part the camera's window shows (not while swapped: the
        main picture is the zone itself)."""
        tr = self._tracker
        if tr is None:
            return
        if not self.wants_tracking() or self.swapped or self._target is None:
            return
        z = self.zoom
        w = h = 1.0 / z
        x = _clamp(self._target[0] - w / 2, 0.0, 1.0 - w)
        y = _clamp(self._target[1] - h / 2, 0.0, 1.0 - h)
        tr.setShown(x, y, w, h)

    def _picture_now(self) -> tuple[bool, int]:
        if not self.swapped:
            return (False, 0)
        return (True, int(self._s("zoomNow") or self._s("zoom") or 0))

    def _do_reaim(self):
        """The main picture changed what it shows (swap on/off, zoom while swapped): the tracker starts anew on the
        target where it now lies in the picture."""
        self._reaim_pending = False
        self._hold = False
        self._picture = self._picture_now()
        self._swap_shown = self.swapped
        if self._tracker is None or self._target is None or not self.wants_tracking():
            return
        px, py = self._field_to_picture(*self._target)
        self._last_point = None
        self._vel = (0.0, 0.0)
        self._tracker.aim(_clamp(px, 0.0, 1.0), _clamp(py, 0.0, 1.0))
        if self.swapped:
            self._tracker.clearShown()
        else:
            self._update_shown()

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
            if mode == "off" or (mode == "camera" and old == "off" and not self._has_target):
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
            if mode == "problem" and self._has_target:
                self._say(self.message)  # the pilot right-clicked, the camera then said it cannot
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
        self._busy = True
        self._hold = "swap" in query or ("zoom" in query and self.swapped)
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
        if state is not None and self._picture_now() != self._picture and not self._reaim_pending:
            # the camera now shows another picture big: the tracker starts anew once that picture is on screen
            self._reaim_pending = True
            if self._run_async:
                QTimer.singleShot(int(REAIM_S * 1000), self._reaim.emit)
            else:
                self._do_reaim()
        else:
            if was_busy:
                self._hold = False  # refused, or nothing changed on the screen
            self._update_shown()
        self.changed.emit()
        if self.wants_tracking() and not self._sending:
            self._schedule()  # a newer target came while this one was on its way
        if was_busy and self._pending_zoom is not None:
            pending, self._pending_zoom = self._pending_zoom, None
            if state is not None:  # refused: the steps on top of it are dropped too
                self._set_zoom(pending)

    def _fix_old_values(self):
        """A camera saved with older ranges (15 %, ×8, a dragged place; Uhiles ≤0.2.16 keeps them): put into the
        new ones once (owner 2026-12-10: size 20–50 %, ×2–×6, corners only)."""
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
        key = tuple(sorted(query.items()))
        if not query or key == self._fixed:
            return
        self._fixed = key
        self._settings(query, dict(query))
