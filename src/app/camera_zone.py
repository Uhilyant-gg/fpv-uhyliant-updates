"""«Зона» composed on the camera (owner, 2026-12-10): a window INTO the main video, like the USB picture.

The camera (Uhiles, Waybeam module uh_zone, image v0.2.14+) cuts the chosen ground from the sensor at its full
resolution with its second scaler and lays it into the frame before encoding, with more bits for it (ROI). ONE
stream: the zone is in the recording and the broadcast too, and it is far sharper than the PC's own enlargement
of the 720p picture. The station keeps choosing the target (right click) and following it (zone_tracker); this
sends the camera where the target is, how it moves and the window's settings: on/off, zoom 2–8×, size 15–50 %, a
corner or a place dragged while arranging the OSD, «Поміняти місцями» (the zone full screen, the whole field small).
The camera moves the window aside by itself when it would cover the target or the USB picture.

The camera answers GET /api/v1/zone (any of enabled swap size zoom place wx wy x y vx vy) with its state, through
our agent's encoder bridge. When it cannot show the zone (the USB picture took its scaler — «USB в пріоритеті» —,
no overlay left, …) or its firmware has no zone (older image), the station's own zone window is used as before.

NOT verified on the real SSC30KQ (test day: the detail at 4–8×, CPU and MMA with the USB picture too).
"""

from __future__ import annotations

import threading
import time
import urllib.parse

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

PATH = "/api/v1/zone"
POLL_MS = 3000
NO_ZONE_S = 300.0  # a firmware without the zone (404) is asked again only after this
UNIT = 10000  # the camera's coordinates: the main picture's width / height
SIZE_MIN, SIZE_MAX, SIZE_DEFAULT = 15, 50, 30
ZOOM_MIN, ZOOM_MAX, ZOOM_DEFAULT = 2.0, 8.0, 4.0
PLACES = ("tr", "tl", "br", "bl", "free")
SEND_GAP_S = 0.2  # the target goes to the camera at most this often (the agent's bridge: one HTTP request each)
RESEND_S = 1.0  # an unchanged target is sent again this often while it moves (the camera extrapolates ≤ 0.3 s)
MOVE_MIN = 12  # units: a smaller change of the target is not sent
VEL_MAX = 40000  # units a second (as the camera's limit)
LEAD_S = 0.12  # the station sees the ground this much later than the camera's sensor (video delay): sent ahead
REAIM_S = 0.4  # after a swap / zoom change in swap: the tracker starts anew on the new picture after this

# Why the camera does not show the zone (uh_zone.c) → what the pilot reads; the ones that need the station's
# own zone window instead.
PROBLEMS = {
    "usb-priority": "Камері не вистачає ресурсу на дві картинки: USB-камера в пріоритеті, зона — у вікні станції",
    "usb-swap": "USB-картинка поміняна місцями й зайняла камеру: зона — у вікні станції",
    "port1-busy": "Камера зайнята стабілізацією або розпізнаванням: зона — у вікні станції",
    "port1": "Камера не змогла вирізати зону: зона — у вікні станції",
    "port1-no-frames": "Камера не змогла вирізати зону: зона — у вікні станції",
    "mi-sys": "Камера не змогла вирізати зону: зона — у вікні станції",
    "overlay": "Камера не змогла накласти вікно зони: зона — у вікні станції",
    "debug-osd": "Вимкніть налагоджувальний OSD Waybeam: він займає накладку. Зона — у вікні станції",
    "no-input": "Камера ще не знає розміру картинки: зона — у вікні станції",
    # Uhiles 0.2.16+: the window could not draw a picture for 2 s (0.2.14 left it black over the video instead)
    "no-picture": "Камера не змогла намалювати зону у відео: зона — у вікні станції",
}
FALLBACK = frozenset(PROBLEMS)


def problem_text(state: dict | None) -> str:
    code = str((state or {}).get("error") or "")
    if not code or code == "no-target":
        return ""
    return PROBLEMS.get(code, f"Камера не показує зону ({code}): зона — у вікні станції")


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


class CameraZone(QObject):
    changed = Signal()
    modeChanged = Signal(str)  # "camera" (shown by the camera), "fallback" (the station's window), "off"
    _got = Signal(str, object, str, bool)  # camera id, the camera's state (or None), message, a target send
    _reaim = Signal()

    def __init__(
        self, devices, connections, agent, tracker=None, run_async=True, poll_ms=POLL_MS, clock=time.monotonic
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
        return int(self._s("size") or SIZE_DEFAULT)

    @Property(float, notify=changed)
    def zoom(self):
        return _clamp(float(self._s("zoom") or ZOOM_DEFAULT * 10) / 10.0, ZOOM_MIN, ZOOM_MAX)

    @Property(str, notify=changed)
    def place(self):
        place = str(self._s("place") or "br")
        return place if place in PLACES else "br"

    @Property(bool, notify=changed)
    def active(self):
        """The window is in the stream now."""
        return bool(self._s("active"))

    @Property(bool, notify=changed)
    def showing(self):
        """The camera shows the zone (or will, as soon as it has a target): the station's window is not needed."""
        return self.mode == "camera"

    @Property(str, notify=changed)
    def mode(self):
        return self._mode

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        return self._message or problem_text(self._state)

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

    def takes_zone(self) -> bool:
        """The camera shows the zone: a right click must not open the station's zone window."""
        return self._mode == "camera"

    def wants_tracking(self) -> bool:
        return self._mode == "camera"

    # --- actions ------------------------------------------------------------------------------
    @Slot(bool)
    def setEnabled(self, on):
        self._settings({"enabled": 1 if on else 0}, {"enabled": bool(on)})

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
        z10 = int(round(_clamp(float(f), ZOOM_MIN, ZOOM_MAX) * 10))
        if z10 != int(self._s("zoom") or 0):
            self._settings({"zoom": z10}, {"zoom": z10})

    @Slot(str)
    def setPlace(self, place):
        if place in PLACES and place != "free" and place != self.place:
            self._settings({"place": place}, {"place": place})

    @Slot(float, float)
    def setFree(self, fx, fy):
        """Dragged while arranging the OSD: the window's top-left corner, fractions of the frame."""
        wx, wy = int(round(_clamp(fx, 0.0, 1.0) * 1000)), int(round(_clamp(fy, 0.0, 1.0) * 1000))
        optimistic = {"place": "free", "wx": wx, "wy": wy}
        win, frame = self._s("win"), self._s("frame")
        if isinstance(win, list) and len(win) == 4 and isinstance(frame, list) and len(frame) == 2:
            optimistic["win"] = [int(frame[0] * wx / 1000), int(frame[1] * wy / 1000), win[2], win[3]]
        self._settings({"place": "free", "wx": wx, "wy": wy}, optimistic)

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
        if tr is None or self._mode != "camera" or self._hold or self._reaim_pending:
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
        if tr.lost:
            self._vel = (0.0, 0.0)  # the zone stands on the last good spot, as the station's own
        self._last_point = (x, y, now)
        self._target = (x, y)
        self._update_shown()
        self._schedule()

    def _schedule(self):
        if self._sending or self._send_timer.isActive():
            return
        wait = SEND_GAP_S - (self._clock() - self._sent_at)
        if wait <= 0:
            self._send_target()
        else:
            self._send_timer.start(int(wait * 1000) + 1)

    def _query_for_target(self) -> dict | None:
        if self._target is None:
            return None
        vx = int(_clamp(self._vel[0] * UNIT, -VEL_MAX, VEL_MAX))
        vy = int(_clamp(self._vel[1] * UNIT, -VEL_MAX, VEL_MAX))
        x = int(_clamp((self._target[0] + self._vel[0] * LEAD_S) * UNIT, 0, UNIT))
        y = int(_clamp((self._target[1] + self._vel[1] * LEAD_S) * UNIT, 0, UNIT))
        moving = vx != 0 or vy != 0
        if self._sent is not None:
            sx, sy, svx, svy = self._sent
            same = abs(x - sx) < MOVE_MIN and abs(y - sy) < MOVE_MIN and abs(vx - svx) < 200 and abs(vy - svy) < 200
            if same and not (moving and self._clock() - self._sent_at >= RESEND_S):
                return None
        return {"x": x, "y": y, "vx": vx, "vy": vy}

    def _send_target(self):
        if self._sending or self._mode != "camera":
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
        if self._mode != "camera" or self.swapped or self._target is None:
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
        if self._tracker is None or self._target is None or self._mode != "camera":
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
        elif str(self._state.get("error") or "") in FALLBACK:
            mode = "fallback"
        else:
            mode = "camera"
        if mode != self._mode:
            self._mode = mode
            if mode == "camera" and self._tracker is not None:
                self._sent = None  # the camera gets the target again at once
                self._tracked()
            elif self._tracker is not None and mode == "off":
                self._tracker.clearShown()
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
        if self._mode == "camera" and not self._sending:
            self._schedule()  # a newer target came while this one was on its way
