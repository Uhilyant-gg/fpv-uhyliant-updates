"""«Картинка» of a camera on our firmware Uhiles (owner, 2026-12-09): brightness, contrast, saturation, the longest
shutter, anti-flicker 50/60 Hz, 3D noise reduction, WDR — never mirror/flip.

All of it goes through our agent's encoder bridge (the camera's Waybeam listens on 127.0.0.1 only):
- ``/api/v1/picture`` (our firmware module uh_picture, image v0.2.8+): brightness, contrast 0..100 (50 = as shot),
  saturation 0..127 (32 = as shot), nr3d / wdr on/off; each also «auto» (the sensor bin's own);
- ``/api/v1/flicker`` (uh_flicker, v0.2.2+): off / 50 / 60;
- ``/api/v1/get|set?isp.shutterMaxUs`` (Waybeam itself): the longest exposure in µs, 0 = the camera's own.
What the camera does not answer is hidden (a firmware before v0.2.8 shows only the shutter and anti-flicker); when
nothing can be shown, ``stateFor`` gives the reason as one line (``reason``), never an empty block.

The operator's choices are kept per camera here (``camera-picture.json``) and are the truth: applied live while the
⚙ window is open, and checked again whenever the camera's agent comes back (power cycle, reflash, another station
changed it) — only what differs is sent. The camera keeps them too (/etc/uhpicture.conf, waybeam.json), so normally
nothing needs sending.

NOT verified on the real SSC30KQ (test day: each control changes the picture; «Авто» brings the camera's own look).
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import json_store

PICTURE = "/api/v1/picture"
FLICKER = "/api/v1/flicker"
SHUTTER_GET = "/api/v1/get?isp.shutterMaxUs"
SHUTTER_SET = "/api/v1/set?isp.shutterMaxUs="
PATHS = (PICTURE, FLICKER, SHUTTER_GET)  # what a look asks

LEVELS = ("brightness", "contrast", "saturation")  # a value or «auto»
SWITCHES = ("nr3d", "wdr")  # on/off or «auto»
KEYS = LEVELS + SWITCHES + ("flicker", "shutter")

SATURATION_ONE = 32  # the SDK's 1× (u8SatAllStr)
SATURATION_UI_MAX = 200  # % shown to the operator
SHUTTERS = (0, 8333, 4000, 2000, 1000)  # µs; 0 = the camera's own (≤ 1/fps)
FLICKERS = ("50", "60", "off")

POLL_MS = 5000  # the open ⚙ window's camera is asked this often; others only when their agent comes back
WATCH_POLL_S = 5.0
UNSUPPORTED_S = 300.0  # a path the firmware lacks (404) is asked again only after this


def saturation_to_camera(pct: int) -> int:
    return max(0, min(127, round(int(pct) * SATURATION_ONE / 100)))


def saturation_to_ui(value: int) -> int:
    return max(0, min(SATURATION_UI_MAX, round(int(value) * 100 / SATURATION_ONE)))


def clean(key: str, value):
    """The operator's choice as stored (None = invalid). Levels/switches: "auto" or a number; flicker: "50"/"60"/"off";
    shutter: one of SHUTTERS."""
    if key in LEVELS:
        if value == "auto":
            return "auto"
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        top = SATURATION_UI_MAX if key == "saturation" else 100
        return number if 0 <= number <= top else None
    if key in SWITCHES:
        if value == "auto":
            return "auto"
        if value in (True, 1, "1", "on"):
            return 1
        if value in (False, 0, "0", "off"):
            return 0
        return None
    if key == "flicker":
        value = str(value)
        return value if value in FLICKERS else None
    if key == "shutter":
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if number in SHUTTERS else None
    return None


def camera_value(key: str, value) -> str:
    """The stored choice as the camera's query value."""
    if value == "auto":
        return "auto"
    if key == "saturation":
        return str(saturation_to_camera(value))
    return str(int(value)) if key != "flicker" else str(value)


def read_state(picture: dict | None, flicker: dict | None, shutter: dict | None) -> dict:
    """The camera's three answers → one state in the operator's units ({} where a part is missing)."""
    state: dict = {}
    for key in LEVELS:
        item = (picture or {}).get(key)
        if isinstance(item, dict):
            value = int(item.get("v") or 0)
            state[key] = "auto" if item.get("auto") else (saturation_to_ui(value) if key == "saturation" else value)
    for key in SWITCHES:
        item = (picture or {}).get(key)
        if isinstance(item, dict):
            state[key] = "auto" if item.get("auto") else (1 if item.get("on") else 0)
            state[key + "On"] = bool(item.get("on"))
    if flicker and flicker.get("ok") and str(flicker.get("hz")) in FLICKERS:
        state["flicker"] = str(flicker["hz"])
    if shutter and shutter.get("ok"):
        try:
            state["shutter"] = int((shutter.get("data") or {}).get("value") or 0)
        except (TypeError, ValueError):
            pass
    return state


def differs(key: str, wanted, have) -> bool:
    if key == "saturation" and wanted != "auto" and have != "auto" and have is not None:
        return saturation_to_camera(wanted) != saturation_to_camera(have)
    return wanted != have


class CameraPicture(QObject):
    changed = Signal()
    _got = Signal(str, object, str, bool)  # camera id, the camera's state (or None), message, the worker's last word

    def __init__(
        self, devices, connections, agent, store_path=None, run_async=True, poll_ms=POLL_MS, clock=time.monotonic
    ):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._agent = agent
        self._path = Path(store_path) if store_path else None
        self._saved: dict[str, dict] = {
            k: v for k, v in json_store.read_json_dict(self._path).items() if isinstance(v, dict)
        }
        self._run_async = run_async
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict[str, dict] = {}  # camera id → what the camera answered (operator's units)
        self._pending: dict[str, dict] = {}  # camera id → key → choice still to send
        self._busy: set[str] = set()  # a worker runs for this camera
        self._synced: set[str] = set()  # checked against the saved choices since its agent came
        self._missing: dict[tuple[str, str], float] = {}  # (camera, path) → when it answered 404
        self._message: dict[str, str] = {}
        self._unanswered: set[str] = set()  # the last look got no answer at all
        self._reason: dict[str, str] = {}  # the last reason told to QML (a change bumps the revision)
        self._had_host: dict[str, bool] = {}  # the camera's agent answered at the last tick
        self._partial: set[str] = set()  # read while the camera could not answer everything: read again
        self._watch = ""
        self._watched_at = -1e9
        self._revision = 0
        self.changed.connect(self._bump)
        self._got.connect(self._take)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.tick)
        if poll_ms > 0:
            self._timer.start()

    # --- what QML shows -----------------------------------------------------------------------
    @Slot(str, result="QVariant")
    def stateFor(self, camera):
        """{known, keys: what the camera has, <key>: value in the operator's units, busy, message}."""
        have = self._state.get(camera)
        if have is None:
            return {
                "known": False,
                "busy": camera in self._busy,
                "message": self._message.get(camera, ""),
                "reason": self.reason(camera),
            }
        shown = dict(have)
        shown.update(self._saved.get(camera, {}))
        shown.update(self._pending.get(camera, {}))
        shown["keys"] = [k for k in KEYS if k in have]
        shown["known"] = True
        shown["busy"] = camera in self._busy
        shown["message"] = self._message.get(camera, "")
        return shown

    @Property(int, notify=changed)
    def revision(self):
        """Grows at every change: QML bindings that call stateFor() read it to be told."""
        return self._revision

    @Property("QVariantList", constant=True)
    def shutters(self):
        return list(SHUTTERS)

    def reason(self, camera) -> str:
        """Why the «Камера» block shows no controls for this camera, as one line for the operator."""
        if not camera:
            return "Невідомо, з якої камери цей потік."
        if camera in self._busy:
            return "Читаю налаштування камери…"
        try:
            host = self._connections.control_host(camera)
        except Exception:  # noqa: BLE001 - no address yet
            host = ""
        if not host:
            return "Камера не на зв’язку: налаштування з’являться, коли вона відповість."
        if not self._agent.runs_ours_at(host):
            return "Агент камери ще не відповідає: налаштування з’являться, щойно він запрацює."
        now = self._clock()
        if all(now - self._missing.get((camera, p.split("?")[0]), -1e9) < UNSUPPORTED_S for p in PATHS):
            return "Прошивка камери не має цих налаштувань: оновіть Uhiles."
        if camera in self._unanswered:
            return "Камера не відповіла на запит налаштувань. Пробую ще раз…"
        return "Читаю налаштування камери…"

    # --- actions ------------------------------------------------------------------------------
    @Slot(str)
    def watch(self, camera):
        """The ⚙ window shows this camera: asked now and every few seconds while it stays open."""
        self._watch = camera or ""
        self._watched_at = -1e9
        if self._watch:
            self.tick()

    @Slot()
    def unwatch(self):
        self._watch = ""

    @Slot(str, str, "QVariant")
    def set(self, camera, key, value):
        choice = clean(key, value)
        if not camera or choice is None:
            return
        with self._lock:
            self._saved.setdefault(camera, {})[key] = choice
            self._pending.setdefault(camera, {})[key] = choice
        self._message.pop(camera, None)
        self._store()
        self.changed.emit()
        self._kick(camera)

    @Slot(str)
    def resetAll(self, camera):
        """Everything back to the camera's own look (anti-flicker to 50 Hz, the shutter to the camera's own)."""
        for key in LEVELS + SWITCHES:
            if key in (self._state.get(camera) or {}):
                self.set(camera, key, "auto")
        if "flicker" in (self._state.get(camera) or {}):
            self.set(camera, "flicker", "50")
        if "shutter" in (self._state.get(camera) or {}):
            self.set(camera, "shutter", 0)

    def forget(self, camera):
        with self._lock:
            self._saved.pop(camera, None)
            self._pending.pop(camera, None)
        self._state.pop(camera, None)
        self._synced.discard(camera)
        self._partial.discard(camera)
        self._had_host.pop(camera, None)
        self._store()
        self.changed.emit()

    @Slot()
    def tick(self):
        """The watched camera every few seconds; a camera with saved choices once each time its agent comes back."""
        if self._watch:
            reason = "" if self._watch in self._state else self.reason(self._watch)
            if reason != self._reason.get(self._watch):
                self._reason[self._watch] = reason
                self.changed.emit()  # the agent came or went: the open ⚙ says so
        for camera in self._cameras():
            host = self._host(camera)
            had = self._had_host.get(camera, False)
            self._had_host[camera] = bool(host)
            if not host:
                self._synced.discard(camera)
                continue
            if not had:
                # The agent came back (power-on, a reboot in flight): what it could not answer before is asked again
                # (2.1.5: read while the agent was missing, only the shutter and anti-flicker showed, for ever).
                for key in [k for k in self._missing if k[0] == camera]:
                    self._missing.pop(key, None)
                self._partial.add(camera)
            watched = camera == self._watch
            if watched and self._clock() - self._watched_at >= WATCH_POLL_S:
                self._watched_at = self._clock()
                self._kick(camera, look=True)
            elif camera not in self._synced and (self._saved.get(camera) or camera in self._partial):
                self._kick(camera, look=True)

    # --- inside -------------------------------------------------------------------------------
    def _bump(self):
        self._revision += 1

    def _cameras(self):
        ids = [self._watch] if self._watch else []
        ids += [c for c in self._saved if c not in ids]
        ids += [c for c in self._state if c not in ids]  # read once: looked at again when its agent comes back
        return ids

    def _host(self, camera) -> str:
        try:
            host = self._connections.control_host(camera)
        except Exception:  # noqa: BLE001 - no address yet
            return ""
        return host if host and self._agent.runs_ours_at(host) else ""

    def _store(self):
        if self._path is None:
            return
        with self._lock:
            data = {k: dict(v) for k, v in self._saved.items() if v}
        try:
            json_store.write_json_atomic(self._path, data, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def _kick(self, camera, look=False):
        if camera in self._busy:
            return
        host = self._host(camera)
        if not host:
            if not look:
                self._message[camera] = "Камера не на зв’язку"
                self.changed.emit()
            return
        self._busy.add(camera)
        self.changed.emit()

        def work():
            try:
                state = self._read(camera, host)
                if state is None:
                    with self._lock:
                        waiting = bool(self._pending.get(camera))
                    self._got.emit(camera, None, "Камера не відповіла. Спробуйте ще раз" if waiting else "", True)
                    return
                self._got.emit(camera, dict(state), "", False)  # shown at once, before anything is sent
                message, sent = self._send(camera, host, state)
                if sent and not message:
                    state = self._read(camera, host) or state
                self._got.emit(camera, state, message, True)
            except Exception:  # noqa: BLE001 - a worker never takes the station down
                self._got.emit(camera, None, "Камера не відповіла. Спробуйте ще раз", True)

        if self._run_async:
            threading.Thread(target=work, name="camera-picture", daemon=True).start()
        else:
            work()

    def _ask(self, camera, host, path):
        if self._clock() - self._missing.get((camera, path.split("?")[0]), -1e9) < UNSUPPORTED_S:
            return None
        answer = self._agent.encoder_json(host, path)
        if answer is not None and answer.get("httpStatus") == 404:
            self._missing[(camera, path.split("?")[0])] = self._clock()
            return None
        return answer

    def _read(self, camera, host):
        picture = self._ask(camera, host, PICTURE)
        flicker = self._ask(camera, host, FLICKER)
        shutter = self._ask(camera, host, SHUTTER_GET)
        if picture is None and flicker is None and shutter is None:
            return None
        # A part that did not answer (no 404: the camera was busy or still starting) is asked again at the next tick.
        whole = all(
            answer is not None or self._clock() - self._missing.get((camera, path.split("?")[0]), -1e9) < UNSUPPORTED_S
            for answer, path in ((picture, PICTURE), (flicker, FLICKER), (shutter, SHUTTER_GET))
        )
        with self._lock:
            if whole and (picture is None or picture.get("ok")):
                self._partial.discard(camera)
            else:
                self._partial.add(camera)
        return read_state(picture if picture and picture.get("ok") else None, flicker, shutter if shutter else None)

    def _send(self, camera, host, state) -> tuple[str, bool]:
        """Every saved choice the camera does not hold (pending first, then the rest): one request each.
        (message, anything sent)."""
        sent = False
        while True:
            with self._lock:
                pending = self._pending.get(camera) or {}
                key = next(iter(pending), None)
                if key is None:
                    wanted = {
                        k: v
                        for k, v in (self._saved.get(camera) or {}).items()
                        if k in state and differs(k, v, state.get(k))
                    }
                    if not wanted:
                        return "", sent
                    key = next(iter(wanted))
                    value = wanted[key]
                else:
                    value = pending.pop(key)
            if key not in state:
                continue  # this firmware has no such control: kept for a camera that has it
            if key == "shutter":
                path = SHUTTER_SET + str(int(value))
            elif key == "flicker":
                path = FLICKER + "?hz=" + camera_value(key, value)
            else:
                path = PICTURE + "?" + key + "=" + camera_value(key, value)
            answer = self._agent.encoder_json(host, path)
            sent = True
            if answer is None:
                return "Камера не відповіла. Спробуйте ще раз", sent
            if not answer.get("ok") or answer.get("httpStatus", 200) >= 400:
                return "Камера не прийняла це значення", sent
            state[key] = value  # held now; the next look reads it back

    def _take(self, camera, state, message, final):
        if state is not None:
            self._state[camera] = state
            self._unanswered.discard(camera)
        elif final:
            self._unanswered.add(camera)
        if message:
            self._message[camera] = message
        if final:
            self._busy.discard(camera)
            with self._lock:
                again = bool(self._pending.get(camera))
            if state is not None and not message:
                self._message.pop(camera, None)
                if not again and camera not in self._partial:
                    self._synced.add(camera)
            if again and not message:
                QTimer.singleShot(0, lambda c=camera: self._kick(c))
        self.changed.emit()
