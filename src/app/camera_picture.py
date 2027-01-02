"""«Картинка» of a camera on our firmware Uhiles (owner, 2026-12-09): brightness, contrast, saturation, the longest
shutter, anti-flicker 50/60 Hz, 3D noise reduction, WDR — never mirror/flip.

All of it goes through our agent's encoder bridge (the camera's Waybeam listens on 127.0.0.1 only):
- ``/api/v1/picture`` (our firmware module uh_picture, image v0.2.8+): brightness, contrast 0..100 (50 = as shot),
  saturation 0..127 (32 = as shot), nr3d / wdr on/off; each also «auto» (the sensor bin's own);
- ``/api/v1/flicker`` (uh_flicker, v0.2.2+): off / 50 / 60;
- ``/api/v1/get|set?isp.shutterMaxUs`` (Waybeam itself): the longest exposure in µs, 0 = the camera's own.
What the camera does not have is hidden (a firmware before v0.2.8 shows only the shutter and anti-flicker); when
nothing can be shown, ``stateFor`` gives the reason as one line (``reason``), never an empty block.

The window never jumps (owner's recording, 2.1.5, 2026-12-10: rows came and went every few seconds, the buttons moved
under the mouse and clicks landed on the wrong value): what a camera has is remembered once seen (``_capabilities`` in
``camera-picture.json``) and dropped only when its path answers 404 (another firmware), never because one look failed
(the encoder bridge's 503 «busy»). A look that got only some answers keeps the rest of what was known.

Anti-flicker is no choice any more (owner, 2026-12-10: «мерехтіння лампи не потрібна функція, просто вистав 50 і
прибери налаштування на станції»): the station puts 50 Hz on every camera of ours whenever its agent comes (``FIXED``),
a stored 60/off is dropped.

The pilot's last click is what shows, at once: the row says «застосовую…» until the camera took it, a refusal says why
on that row and the choice stays (sent again at the next look); a late or stale answer never flips it back.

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

import encoder_access
import json_store
from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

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
FIXED = {"flicker": "50"}  # set on every camera by the station itself, never by the pilot (Ukraine's mains: 50 Hz)
# The station's own choice until the pilot makes one (owner 2026-12-10, «А»): 3DNR off. The camera's 3DNR (ISP, the
# IMX335 bin's temporal filter) left whole blocks of an older picture on fast motion — the «мозаїка» of 2.1.12: big
# square blocks of stale content over half the frame, healed a moment later. Raw captures of the camera's own stream
# (tools/test_day/video_capture.py, fan + fast turns, 40 s each): with 3DNR «Авто» 4–6 % of 32-px blocks bit-exact
# copies of the frame before while everything moved, and mosaic at slice QP 26–27 (not a starved encoder), the same
# with the zone off, the software decoder = D3D11VA; with 3DNR off 2.5 % (the truly still parts) and no mosaic.
# The pilot may switch it on again (less grain at dusk): «Картинка» says what that can bring.
DEFAULTS = {"nr3d": 0}

CAPABILITIES = "_capabilities"  # camera-picture.json: camera id → the keys its firmware has (never a camera id)
PATH_KEYS = {PICTURE: LEVELS + SWITCHES, FLICKER: ("flicker",), SHUTTER_GET.split("?")[0]: ("shutter",)}

POLL_MS = 5000  # the open ⚙ window's camera is asked this often; others only when their agent comes back
WATCH_POLL_S = 5.0
UNSUPPORTED_S = 300.0  # a path the firmware lacks (404) is asked again only after this
# «Not here» is believed only when it lasts: a 404 at least NOTFOUND_TIMES looks over NOTFOUND_SPAN_S with the agent
# answering (test session on the real drone, 2.1.5: read just after a boot, /api/v1/picture was not there yet and the
# rows never came back although the camera has them). Until then the path is asked at every look.
NOTFOUND_TIMES = 3
NOTFOUND_SPAN_S = 60.0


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
        stored = json_store.read_json_dict(self._path)
        self._saved: dict[str, dict] = {
            k: {key: value for key, value in v.items() if key not in FIXED}
            for k, v in stored.items()
            if isinstance(v, dict) and not k.startswith("_")
        }
        caps = stored.get(CAPABILITIES) if isinstance(stored.get(CAPABILITIES), dict) else {}
        # camera id → the keys its firmware has: once seen, kept (a failed look never hides a row)
        self._caps: dict[str, list[str]] = {
            c: [k for k in KEYS if k in v] for c, v in caps.items() if isinstance(v, list) and c
        }
        self._run_async = run_async
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict[str, dict] = {}  # camera id → what the camera answered (operator's units)
        self._pending: dict[str, dict] = {}  # camera id → key → choice still to send
        self._applying: dict[str, set] = {}  # camera id → keys clicked and not yet taken by the camera
        self._failed: dict[str, dict] = {}  # camera id → key → why the camera did not take it (the choice stays)
        self._busy: set[str] = set()  # a worker runs for this camera
        self._synced: set[str] = set()  # checked against the saved choices since its agent came
        self._notfound: dict[tuple[str, str], list] = {}  # (camera, path) → [first 404, last 404, how many]
        self._message: dict[str, str] = {}
        self._unanswered: set[str] = set()  # the last look got no answer at all
        self._reason: dict[str, str] = {}  # the last reason told to QML (a change bumps the revision)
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
        """{known, keys: what the camera has, <key>: value in the operator's units (the pilot's choice first), busy,
        message, applying: keys not yet taken, failed: key → why not}."""
        keys = self.keys(camera)
        if not keys:
            return {
                "known": False,
                "busy": camera in self._busy,
                "message": self._message.get(camera, ""),
                "reason": self.reason(camera),
            }
        shown = dict(self._state.get(camera) or {})
        with self._lock:
            shown.update(DEFAULTS)
            shown.update(self._saved.get(camera, {}))
            shown.update(self._pending.get(camera, {}))
            applying = [k for k in KEYS if k in self._applying.get(camera, ())]
            failed = dict(self._failed.get(camera) or {})
        shown["keys"] = keys
        shown["known"] = True
        shown["busy"] = camera in self._busy
        shown["message"] = self._message.get(camera, "")
        shown["applying"] = applying
        shown["failed"] = failed
        return shown

    def keys(self, camera) -> list[str]:
        """What this camera's firmware has: everything it ever answered, until a path answers «not here» (404)."""
        have = set(self._caps.get(camera) or ()) | set((self._state.get(camera) or {}).keys())
        return [k for k in KEYS if k in have]

    @Property(int, notify=changed)
    def revision(self):
        """Grows at every change: QML bindings that call stateFor() read it to be told."""
        return self._revision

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
            return "Прошивка камери ще не відповідає: налаштування з’являться, щойно вона запрацює."
        if encoder_access.only_looks(self._agent):
            return str(getattr(self._agent, "readOnlyWhy", "") or "") or "Камерою керує інша станція."
        if all((camera, p.split("?")[0]) in self._notfound for p in PATHS):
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
        if not camera or choice is None or key in FIXED:
            return
        with self._lock:
            self._saved.setdefault(camera, {})[key] = choice
            self._pending.setdefault(camera, {})[key] = choice
            self._applying.setdefault(camera, set()).add(key)
            (self._failed.get(camera) or {}).pop(key, None)
        self._message.pop(camera, None)
        self._store()
        self.changed.emit()
        self._kick(camera)

    @Slot(str)
    def resetAll(self, camera):
        """Everything back to the camera's own look (anti-flicker to 50 Hz, the shutter to the camera's own), except
        what the station sets itself (3DNR off, ``DEFAULTS``)."""
        keys = self.keys(camera)
        for key in LEVELS + SWITCHES:
            if key in keys:
                self.set(camera, key, DEFAULTS.get(key, "auto"))
        if "shutter" in keys:
            self.set(camera, "shutter", 0)

    def forget(self, camera):
        with self._lock:
            self._saved.pop(camera, None)
            self._pending.pop(camera, None)
            self._applying.pop(camera, None)
            self._failed.pop(camera, None)
        self._state.pop(camera, None)
        self._caps.pop(camera, None)
        self._partial.discard(camera)
        self._synced.discard(camera)
        self._store()
        self.changed.emit()

    @Slot()
    def tick(self):
        """The watched camera every few seconds; a camera with saved choices once each time its agent comes back."""
        if self._watch:
            reason = "" if self.keys(self._watch) else self.reason(self._watch)
            if reason != self._reason.get(self._watch):
                self._reason[self._watch] = reason
                self.changed.emit()  # the agent came or went: the open ⚙ says so
        for camera in self._cameras():
            host = self._host(camera)
            if not host:
                self._synced.discard(camera)
                self._forget_notfound(camera)  # its agent comes back: everything is asked afresh
                continue
            watched = camera == self._watch
            if watched and self._clock() - self._watched_at >= WATCH_POLL_S:
                self._watched_at = self._clock()
                self._kick(camera, look=True)
            elif camera not in self._synced:
                self._kick(camera, look=True)

    # --- inside -------------------------------------------------------------------------------
    def _bump(self):
        self._revision += 1

    def _cameras(self):
        """The watched camera first, then every saved camera (FIXED and DEFAULTS go to all of ours, choices or not)."""
        ids = [self._watch] if self._watch else []
        known = [getattr(self._devices, "activeId", "") or ""]
        try:
            known += [x.get("id", "") for x in list(getattr(self._devices, "items", []) or []) if not x.get("archived")]
        except Exception:  # noqa: BLE001 - a store without a list: the active camera only
            pass
        ids += [c for c in known + list(self._saved) + list(self._state) if c and c not in ids]
        return ids

    def _host(self, camera) -> str:
        try:
            host = self._connections.control_host(camera)
        except Exception:  # noqa: BLE001 - no address yet
            return ""
        return host if encoder_access.may_ask(self._agent, host) else ""

    def _store(self):
        if self._path is None:
            return
        with self._lock:
            data: dict = {k: dict(v) for k, v in self._saved.items() if v}
            caps = {k: list(v) for k, v in self._caps.items() if v}
        if caps:
            data[CAPABILITIES] = caps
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
        known = set(self.keys(camera))

        def work():
            try:
                state = self._read(camera, host)
                if state is None:
                    with self._lock:
                        waiting = bool(self._pending.get(camera))
                    self._got.emit(camera, None, "Камера не відповіла. Спробуйте ще раз" if waiting else "", True)
                    return
                self._got.emit(camera, dict(state), "", False)  # shown at once, before anything is sent
                message, sent = self._send(camera, host, state, known)
                if sent and not message:
                    state = self._read(camera, host) or state
                self._got.emit(camera, state, message, True)
            except Exception:  # noqa: BLE001 - a worker never takes the station down
                self._got.emit(camera, None, "Камера не відповіла. Спробуйте ще раз", True)

        if self._run_async:
            threading.Thread(target=work, name="camera-picture", daemon=True).start()
        else:
            work()

    def _forget_notfound(self, camera):
        for key in [k for k in self._notfound if k[0] == camera]:
            self._notfound.pop(key, None)

    def _gone(self, camera, path) -> bool:
        """This firmware really has no such path: «not here» for long enough (one 404 after a boot is not enough)."""
        seen = self._notfound.get((camera, path))
        return bool(seen) and seen[2] >= NOTFOUND_TIMES and seen[1] - seen[0] >= NOTFOUND_SPAN_S

    def _ask(self, camera, host, path):
        base = path.split("?")[0]
        if self._gone(camera, base) and self._clock() - self._notfound[(camera, base)][1] < UNSUPPORTED_S:
            return None
        answer = self._agent.encoder_json(host, path)
        if answer is not None and answer.get("httpStatus") == 404:
            now = self._clock()
            seen = self._notfound.setdefault((camera, base), [now, now, 0])
            seen[1], seen[2] = now, seen[2] + 1
            return None
        if answer is not None:
            self._notfound.pop((camera, base), None)
        return answer

    def _read(self, camera, host):
        """What the camera answered (only the parts that answered; «_gone»: keys of paths it does not have)."""
        picture = self._ask(camera, host, PICTURE)
        flicker = self._ask(camera, host, FLICKER)
        shutter = self._ask(camera, host, SHUTTER_GET)
        gone = [k for path, keys in PATH_KEYS.items() if self._gone(camera, path) for k in keys]
        # A part that did not answer or said «not here» not yet for long (the camera busy or still starting) is asked
        # again at the next tick, window open or not (2.1.5: read while the agent was starting, never read again).
        whole = all(
            answer is not None or self._gone(camera, path.split("?")[0])
            for answer, path in ((picture, PICTURE), (flicker, FLICKER), (shutter, SHUTTER_GET))
        )
        with self._lock:
            if whole and (picture is None or picture.get("ok")):
                self._partial.discard(camera)
            else:
                self._partial.add(camera)
        if picture is None and flicker is None and shutter is None:
            return {"_gone": gone} if gone else None
        state = read_state(picture if picture and picture.get("ok") else None, flicker, shutter if shutter else None)
        if gone:
            state["_gone"] = gone
        return state

    def _send(self, camera, host, state, known=()) -> tuple[str, bool]:
        """Every saved choice the camera does not hold (pending first, then the rest): one request each; a key this
        look got no answer for is still sent when the camera is known to have it. (message, anything sent)."""
        sent = False
        known = set(known) | {k for k in state if k in KEYS}
        known -= set(state.get("_gone") or ())
        tried: set[str] = set()  # a refused saved choice is tried again at the next look, not in a loop now
        while True:
            with self._lock:
                pending = self._pending.get(camera) or {}
                key = next(iter(pending), None)
                if key is None:
                    wanted = {
                        k: v
                        for k, v in {**DEFAULTS, **(self._saved.get(camera) or {}), **FIXED}.items()
                        if k in state and k not in tried and differs(k, v, state.get(k))
                    }
                    if not wanted:
                        return "", sent
                    key = next(iter(wanted))
                    value = wanted[key]
                else:
                    value = pending.pop(key)
            if key not in known:
                with self._lock:
                    self._applying.get(camera, set()).discard(key)
                continue  # this firmware has no such control: kept for a camera that has it
            if key == "shutter":
                path = SHUTTER_SET + str(int(value))
            elif key == "flicker":
                path = FLICKER + "?hz=" + camera_value(key, value)
            else:
                path = PICTURE + "?" + key + "=" + camera_value(key, value)
            answer = self._agent.encoder_json(host, path)
            sent = True
            tried.add(key)
            if answer is None:
                why = "камера не відповіла, пробую ще раз"
            elif not answer.get("ok") or answer.get("httpStatus", 200) >= 400:
                why = (
                    "камера зайнята, пробую ще раз"
                    if answer.get("httpStatus") == 503
                    else "камера не прийняла це значення"
                )
            else:
                why = ""
            with self._lock:
                newer = key in (self._pending.get(camera) or {})
                if not newer:
                    self._applying.get(camera, set()).discard(key)
                if why:
                    self._failed.setdefault(camera, {})[key] = why
                else:
                    (self._failed.get(camera) or {}).pop(key, None)
            if answer is None:
                return "Камера не відповіла. Спробуйте ще раз", sent  # the rest waits for the next look
            if why:
                continue  # refused: said on its row, the choice stays; the other clicks still go
            state[key] = value  # held now; the next look reads it back

    def _take(self, camera, state, message, final):
        if state is not None:
            state = dict(state)
            gone = set(state.pop("_gone", None) or ())
            # Only what this look answered is new; the rest of what was known stays (no row hides for one failure).
            merged = {k: v for k, v in (self._state.get(camera) or {}).items() if k.removesuffix("On") not in gone}
            merged.update(state)
            self._state[camera] = merged
            caps = [k for k in KEYS if (k in merged or k in (self._caps.get(camera) or ())) and k not in gone]
            if caps != (self._caps.get(camera) or []):
                self._caps[camera] = caps
                self._store()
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
                QTimer.singleShot(0, self, lambda c=camera: self._kick(c))
        self.changed.emit()
