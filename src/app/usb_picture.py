"""Camera 2's picture settings (owner 2026-12-17): the rows of the main camera's «Картинка», adapted to the USB device.

Camera 2 may be a capture card (E3822A: 534d:0021 «USB Video», an analogue thermal core behind it) or a UVC camera.
Our firmware Uhiles reads the device's own standard V4L2 controls (``/api/v1/usbctl`` through the agent's encoder
bridge, firmware module uh_usbctl): ``{"id": "534d:0021", "c": {"br": [value, min, max, step, default], …}}``. The
station shows only what the device has, with Ukrainian names; a maker's own controls never come. «Авто» = the
device's own default; for white balance, exposure and focus «Авто» = the device's automatic mode (its switch on) and
a value switches it off. Applied on the camera → in the recording and the broadcast. Power-line frequency the camera
sets to 50 Hz itself.

The pilot's choices are kept here per camera and device (``usb-picture.json``: camera id → "vvvv:pppp" → key → value)
and are the truth: sent at once, and checked again whenever the camera's agent comes back or another device is
plugged in (only what differs is sent). The camera keeps them too (/etc/uhusbctl.conf, per device).

When the device has no brightness / contrast / saturation, those three are done by THIS PC's video card for camera 2's window (``pcKeys``; values in extra_windows' display, PictureEffect) — marked
«лише на цьому ПК · не в записі», never doubling a control the device has. A firmware without /api/v1/usbctl gets
no half-working mode: «оновіть до Uhiles X» (owner's universality rule, PR #742: only checked station↔Uhiles pairs).

NOT verified on the drone (test day: each row changes camera 2's picture, «Авто» brings the device's own back).
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import encoder_access
import json_store
from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

PATH = "/api/v1/usbctl"
MAX_PATH = 64  # the agent's encoder bridge passes paths up to this (camera_agent.ENCODER_PATH_MAX)
POLL_MS = 3000
WATCH_POLL_S = 3.0
NOTFOUND_TIMES = 3  # «this firmware has no such path» only after this many 404s with the agent answering
UNSUPPORTED_S = 300.0  # …and then asked again only this often

# key → (label, hint); the order is the window's order.
LABELS = {
    "br": ("Яскравість", "Світліше чи темніше все зображення камери 2. «Авто» — як задумав виробник пристрою."),
    "co": ("Контраст", "Різниця між світлим і темним. «Авто» — як задумав виробник пристрою."),
    "sa": ("Насиченість", "Сила кольорів. Для тепловізора зазвичай не потрібна. «Авто» — як задумав виробник."),
    "hu": ("Відтінок", "Зсув кольорів (якщо картинка зеленкувата чи рожева). «Авто» — як задумав виробник."),
    "sh": ("Різкість", "Підкреслення дрібних деталей. Більше — чіткіше, але більше шуму. «Авто» — як у пристрою."),
    "ga": ("Гамма", "Світліші чи темніші середні тони, не чіпаючи чорне й біле. «Авто» — як у пристрою."),
    "gn": ("Підсилення", "Посилення сигналу: світліше в темряві, але більше шуму. «Авто» — як у пристрою."),
    "bl": ("Компенсація засвітки", "Витягує темний предмет на тлі яскравого неба. «Авто» — як у пристрою."),
    "wbt": ("Баланс білого", "Температура кольору. «Авто» — пристрій підбирає сам."),
    "ex": ("Витримка", "Час кадру. Коротша — менше змазування в русі, але темніше. «Авто» — пристрій підбирає сам."),
    "fo": ("Фокус", "Відстань різкості. «Авто» — пристрій фокусується сам."),
    "zo": ("Зум", "Наближення самого пристрою. «Авто» — як було при ввімкненні."),
    "wba": ("Баланс білого авто", "Пристрій сам підбирає баланс білого."),
    "ea": ("Витримка авто", "Пристрій сам підбирає витримку."),
    "fa": ("Фокус авто", "Пристрій фокусується сам."),
}
PAIRS = {"wbt": "wba", "ex": "ea", "fo": "fa"}  # a value row → the device's automatic switch it frees
SWITCHES = ("wba", "ea", "fa")
ORDER = ("br", "co", "sa", "hu", "sh", "ga", "gn", "bl", "wbt", "wba", "ex", "ea", "fo", "fa", "zo")
SEND_ORDER = ("br", "co", "sa", "hu", "sh", "ga", "gn", "bl", "wba", "wbt", "ea", "ex", "fa", "fo", "zo")
PC_FOR = {"br": "pcBrightness", "co": "pcContrast", "sa": "pcSaturation"}  # done on this PC when the device lacks it


def dev_ok(dev) -> bool:
    dev = str(dev or "")
    return len(dev) == 9 and dev[4] == ":" and all(c in "0123456789abcdef" for i, c in enumerate(dev) if i != 4)


def parse(answer) -> dict | None:
    """The camera's answer → {"id": str, "c": {key: {v, min, max, step, def}}} (None: not a usable answer)."""
    if not isinstance(answer, dict) or not answer.get("ok"):
        return None
    controls = {}
    raw = answer.get("c") if isinstance(answer.get("c"), dict) else {}
    for key, item in raw.items():
        if key not in LABELS or not isinstance(item, list) or len(item) != 5:
            continue
        try:
            v, lo, hi, step, default = (int(x) for x in item)
        except (TypeError, ValueError):
            continue
        if lo > hi:
            continue
        controls[key] = {"v": v, "min": lo, "max": hi, "step": max(1, step), "def": default}
    dev = str(answer.get("id") or "")
    return {"id": dev if dev_ok(dev) else "", "c": controls}


def clean(control: dict | None, key: str, value):
    """A choice as kept ("auto" or a number in the device's range), None = not valid."""
    if value == "auto":
        return "auto"
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    if key in SWITCHES:
        return number if number in (0, 1) else None
    if control is None:
        return None
    return max(control["min"], min(control["max"], number))


def wanted_now(saved: dict, controls: dict) -> dict:
    """The device values the choices mean ({key: value}); a value under an automatic switch that is on is left out."""
    out = {}
    for key in SEND_ORDER:
        if key not in saved or key not in controls:
            continue
        auto_key = PAIRS.get(key)
        if auto_key and auto_key in controls and saved.get(auto_key, None) not in (0, None):
            continue  # «Авто» on: the value is the device's own
        value = saved[key]
        out[key] = controls[key]["def"] if value == "auto" else int(value)
    return out


def chunks(values: dict, room: int = MAX_PATH - len(PATH) - 1) -> list[dict]:
    """The changes in requests the agent passes (≤ MAX_PATH bytes of path), in the order given (switches first)."""
    out: list[dict] = []
    size = 0
    for key, value in values.items():
        item = len(f"{key}={value}")
        if not out or size + 1 + item > room:
            out.append({})
            size = -1
        out[-1][key] = value
        size += 1 + item
    return out


def update_text() -> str:
    try:
        import firmware_pin

        version = next(iter(firmware_pin.OWN.values()))["version"]
    except Exception:  # noqa: BLE001 - no pin readable: the line without the number
        version = ""
    target = f"Uhiles {version}" if version else "Uhiles"
    return (
        f"Прошивка камери ще не вміє налаштовувати пристрій камери 2: оновіть її до {target} («Пристрої» → «Оновити»)."
    )


def exposure_text(value: int) -> str:
    """UVC exposure (units of 100 µs) as the pilot reads it."""
    if value <= 0:
        return "—"
    per = 10000 / value
    return f"1/{round(per)}" if per >= 1.5 else f"{value / 10000:.1f} с".replace(".", ",")


class UsbPicture(QObject):
    changed = Signal()
    _got = Signal(str, object, str, bool)  # camera, parsed state (or None), message, final

    def __init__(self, pip, connections, agent, store_path=None, run_async=True, poll_ms=POLL_MS, clock=time.monotonic):
        super().__init__()
        self._pip = pip
        self._connections = connections
        self._agent = agent
        self._path = Path(store_path) if store_path else None
        self._saved: dict[str, dict] = {
            c: {d: dict(v) for d, v in devs.items() if dev_ok(d) and isinstance(v, dict)}
            for c, devs in json_store.read_json_dict(self._path).items()
            if isinstance(devs, dict)
        }
        self._run_async = run_async
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict[str, dict] = {}  # camera → parsed answer
        self._busy: set[str] = set()
        self._again: set[str] = set()  # a click came while a worker ran: it runs once more
        self._synced: set[tuple[str, str]] = set()  # (camera, device) checked against the choices since heard
        self._applying: dict[str, set] = {}
        self._failed: dict[str, dict] = {}
        self._message: dict[str, str] = {}
        self._notfound: dict[str, list] = {}  # camera → [first 404, last 404, how many]
        self._watching = False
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
    @Property(int, notify=changed)
    def revision(self):
        return self._revision

    def _camera(self) -> str:
        return str(getattr(self._pip, "cameraId", "") or "") if getattr(self._pip, "available", False) else ""

    def _read(self, camera) -> dict:
        """What was read of the device in use; {} while another one was there at the last read (swapped a moment ago)."""
        state = self._state.get(camera) or {}
        dev = str(getattr(self._pip, "deviceId", "") or "")
        return state if not dev or state.get("id") == dev else {}

    def _choices(self, camera, dev) -> dict:
        with self._lock:
            return dict((self._saved.get(camera) or {}).get(dev) or {})

    @Slot(result="QVariant")
    def view(self):
        """{known, old (firmware without it), rows: [{key, label, hint, kind: level|switch, min, max, step, value,
        auto, text, applying, failed}], pcKeys: ["pcBrightness", …], message}."""
        camera = self._camera()
        out = {"known": False, "old": False, "rows": [], "pcKeys": [], "message": "", "busy": camera in self._busy}
        if not camera:
            return out
        out["message"] = self._message.get(camera, "")
        if self._gone(camera):
            # Only checked station↔Uhiles pairs (owner's universality rule, PR #742): no half-working mode on an older
            # firmware, the pilot is told to update it.
            out.update(known=True, old=True, message=update_text())
            return out
        state = self._read(camera)
        if not state:
            return out
        controls, dev = state["c"], state["id"]
        saved = self._choices(camera, dev)
        applying = self._applying.get(camera, set())
        failed = self._failed.get(camera, {})
        rows = []
        for key in ORDER:
            if key not in controls:
                continue
            if key in SWITCHES and any(PAIRS[v] == key and v in controls for v in PAIRS):
                continue  # shown as the «Авто» of its value row
            ctl = controls[key]
            auto_key = PAIRS.get(key) if PAIRS.get(key) in controls else None
            row = {
                "key": key,
                "label": LABELS[key][0],
                "hint": LABELS[key][1],
                "kind": "switch" if key in SWITCHES else "level",
                "min": ctl["min"],
                "max": ctl["max"],
                "step": ctl["step"],
                "autoKey": auto_key or "",
                "applying": key in applying or (auto_key or "") in applying,
                "failed": failed.get(key) or failed.get(auto_key or "") or "",
            }
            if auto_key:
                on = saved.get(auto_key, controls[auto_key]["v"])
                on = controls[auto_key]["def"] if on == "auto" else on
                row["auto"] = bool(on)
                value = saved.get(key, ctl["v"])
                row["value"] = ctl["v"] if value == "auto" or row["auto"] else int(value)
            else:
                choice = saved.get(key)
                row["auto"] = choice == "auto" or (choice is None and ctl["v"] == ctl["def"])
                row["value"] = ctl["def"] if choice == "auto" else (int(choice) if choice is not None else ctl["v"])
            row["text"] = exposure_text(row["value"]) if key == "ex" else str(row["value"])
            rows.append(row)
        out.update(known=True, rows=rows, pcKeys=[pc for key, pc in PC_FOR.items() if key not in controls])
        return out

    # --- actions ------------------------------------------------------------------------------
    @Slot(bool)
    def watch(self, on):
        """Camera 2's ⚙ is open: asked now and every few seconds."""
        self._watching = bool(on)
        self._watched_at = -1e9
        if on:
            self.tick()

    @Slot(str, "QVariant")
    def set(self, key, value):
        """A row's value; for a row with an automatic switch, a value switches it off and «auto» switches it on."""
        camera = self._camera()
        state = self._read(camera)
        controls, dev = state.get("c") or {}, state.get("id") or ""
        if not camera or not dev or key not in controls:
            return
        auto_key = PAIRS.get(key) if PAIRS.get(key) in controls else None
        changes = {}
        if auto_key and value == "auto":
            changes[auto_key] = 1
        else:
            choice = clean(controls[key], key, value)
            if choice is None:
                return
            if auto_key:
                changes[auto_key] = 0
            changes[key] = choice
        with self._lock:
            mine = self._saved.setdefault(camera, {}).setdefault(dev, {})
            mine.update(changes)
            if auto_key and value == "auto":
                mine.pop(key, None)
            self._applying.setdefault(camera, set()).update(changes)
            for k in changes:
                self._failed.get(camera, {}).pop(k, None)
        self._synced.discard((camera, dev))
        self._message.pop(camera, None)
        self._store()
        self.changed.emit()
        self._kick(camera)

    @Slot()
    def resetAll(self):
        """Everything back to the device's own: every value «Авто», every automatic switch on its default."""
        camera = self._camera()
        state = self._read(camera)
        dev = state.get("id") or ""
        if not camera or not dev:
            return
        with self._lock:
            mine = self._saved.setdefault(camera, {}).setdefault(dev, {})
            mine.clear()
            mine.update({k: "auto" for k in state.get("c") or {}})
            self._applying.setdefault(camera, set()).update(mine)
            self._failed.pop(camera, None)
        self._synced.discard((camera, dev))
        self._store()
        self.changed.emit()
        self._kick(camera)

    def forget(self, camera):
        with self._lock:
            self._saved.pop(camera, None)
        self._state.pop(camera, None)
        self._store()
        self.changed.emit()

    @Slot()
    def tick(self):
        camera = self._camera()
        if not camera:
            return
        host = self._host(camera)
        if not host:
            self._synced = {s for s in self._synced if s[0] != camera}
            self._notfound.pop(camera, None)
            return
        dev = str(getattr(self._pip, "deviceId", "") or "")
        if self._watching and self._clock() - self._watched_at >= WATCH_POLL_S:
            self._watched_at = self._clock()
            self._kick(camera)
        elif dev and ((camera, dev) not in self._synced or not self._read(camera)):
            self._kick(camera)

    # --- inside -------------------------------------------------------------------------------
    def _bump(self):
        self._revision += 1

    def _host(self, camera) -> str:
        try:
            host = self._connections.control_host(camera)
        except Exception:  # noqa: BLE001 - no address yet
            return ""
        return host if encoder_access.may_ask(self._agent, host) else ""

    def _gone(self, camera) -> bool:
        seen = self._notfound.get(camera)
        return bool(seen) and seen[2] >= NOTFOUND_TIMES

    def _store(self):
        if self._path is None:
            return
        with self._lock:
            data = {c: {d: dict(v) for d, v in devs.items() if v} for c, devs in self._saved.items()}
        data = {c: devs for c, devs in data.items() if devs}
        try:
            json_store.write_json_atomic(self._path, data, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def _ask(self, camera, host, query=""):
        if self._gone(camera) and self._clock() - self._notfound[camera][1] < UNSUPPORTED_S:
            return None, False
        answer = self._agent.encoder_json(host, PATH + ("?" + query if query else ""))
        if answer is not None and answer.get("httpStatus") == 404:
            now = self._clock()
            seen = self._notfound.setdefault(camera, [now, now, 0])
            seen[1], seen[2] = now, seen[2] + 1
            return None, False
        if answer is not None:
            self._notfound.pop(camera, None)
        refused = answer is not None and (not answer.get("ok") or answer.get("httpStatus", 200) >= 400)
        return parse(answer), refused

    def _kick(self, camera):
        if camera in self._busy:
            self._again.add(camera)
            return
        host = self._host(camera)
        if not host:
            return
        self._busy.add(camera)

        def work():
            try:
                state, _ = self._ask(camera, host)
                if state is None:
                    self._got.emit(camera, None, "", True)
                    return
                self._got.emit(camera, state, "", False)
                saved = self._choices(camera, state["id"])
                want = wanted_now(saved, state["c"])
                diff = {k: v for k, v in want.items() if state["c"][k]["v"] != v}
                message = ""
                for part in chunks(diff):
                    after, refused = self._ask(camera, host, "&".join(f"{k}={v}" for k, v in part.items()))
                    if refused or after is None:
                        message = "камера 2 не прийняла це значення" if refused else "камера не відповіла"
                        self._got.emit(camera, {"_failed": list(part), "_why": message}, "", False)
                        if after is None and not refused:
                            break  # no answer: the rest waits for the next look
                        continue
                    if after["id"] != state["id"]:
                        state = after  # swapped right now: the rest was the other one's
                        break
                    state = after
                if message and diff:
                    state = self._ask(camera, host)[0] or state
                self._got.emit(camera, state, message, True)
            except Exception:  # noqa: BLE001 - a worker never takes the station down
                self._got.emit(camera, None, "Камера не відповіла. Спробуйте ще раз", True)

        if self._run_async:
            threading.Thread(target=work, name="usb-picture", daemon=True).start()
        else:
            work()

    def _take(self, camera, state, message, final):
        if isinstance(state, dict) and "_failed" in state:
            with self._lock:
                for key in state["_failed"]:
                    self._failed.setdefault(camera, {})[key] = state["_why"]
        elif state is not None:
            if (self._state.get(camera) or state).get("id") != state.get("id"):
                self._failed.pop(camera, None)  # another device: the old one's refusals are not its
                self._message.pop(camera, None)
            self._state[camera] = state
            if final and camera not in self._again:
                if not message:
                    self._failed.pop(camera, None)
                    if state.get("id"):
                        self._synced.add((camera, state["id"]))
        if final:
            self._busy.discard(camera)
            if camera in self._again:
                self._again.discard(camera)
                QTimer.singleShot(0, self, lambda c=camera: self._kick(c))
                self.changed.emit()
                return
            with self._lock:
                self._applying.pop(camera, None)
            if message:
                self._message[camera] = message
            else:
                self._message.pop(camera, None)
        self.changed.emit()
