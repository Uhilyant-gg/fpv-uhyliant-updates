"""Video presets of each camera. Key 1 is "Auto"; nine slots on the keys 2…0 go from the
weakest link (2) up.

A preset goes into the camera without a pause in the picture (owner, 2026-12-02):
- through majestic's own HTTP API (one request, only what differs from what the camera holds,
  applied by the running streamer, then a full frame is asked for); the old way — over SSH,
  ``cli -s`` and a reload of the video service — is kept as the fallback for firmware without it;
- in flight the picture size stays (1280×720 by default; a change of size rebuilds the encoder,
  a short pause, so such presets are marked and «Авто» never picks them): presets differ in
  bitrate, frames and full-frame interval, which the streamer changes on the fly;
- then the station reads back what the camera holds.
In flight this goes through a connection the station can log in to the camera on (local or
ZeroTier); over a static IP or Starlink's public address the camera sends video only.
Only fixed, validated values ever go into the commands.
"""

from __future__ import annotations

import base64
import http.client
import json
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import camera_setup as cs
from simulation import NOT_SIMULATED, Simulated

AUTO_KEY = "1"
KEYS = ("2", "3", "4", "5", "6", "7", "8", "9", "0")
SIZES = ("640x360", "960x540", "1280x720", "1920x1080")
FPS = (30, 60, 90, 120)
FLIGHT_SIZE = "1280x720"  # the picture the station's presets keep in flight (owner, 2026-12-02)
MAX_FPS_BY_SIZE = {"1920x1080": 60}  # the IMX335 sensor: 1080p up to 60, 720p up to 120 frames
GOPS = (0.5, 1, 2)
MIN_KBPS, MAX_KBPS = 256, 20000
BITRATE_STEPS = (512, 768, 1024, 1536, 2048, 2560, 3072, 4096, 6144)

# The automatic ladder: nine bitrates for the keys 2…0, all at 1280×720 (owner, 2026-12-02: the
# picture size does not change in flight, so switching presets never pauses the video); 30 fps on a
# weak link, 60 from 3 Mbit/s; the pilot may set 1920×1080 in a preset by hand.
# Starlink on the drone carries at most ~6 Mbit/s and works reliably up to ~2.5 Mbit/s
# (owner's measurements), so the ladder is dense below 2.5 and stops at 6.
LADDER_KBPS = (512, 768, 1024, 1536, 2048, 2560, 3072, 4096, 6144)
LADDER_NAMES = (
    "Мінімум",
    "Дуже слабкий канал",
    "Слабкий канал",
    "Нижче середнього",
    "Середній",
    "Добрий канал",
    "Високий",
    "Дуже високий",
    "Максимум",
)


# «Авто» works within the pilot's limits, set for each stream (owner decision): the highest bitrate,
# the fewest frames per second, the longest delay to the screen, and what matters more.
AUTO_LIMIT_DEFAULTS = {"maxKbps": 6144, "minFps": 30, "maxDelayMs": 150, "priority": "smooth"}
DELAY_CHOICES = (100, 150, 200, 300)
PRIORITIES = ("smooth", "detail")  # smoothness (the preset's frames) / detail (the fewest frames, more per frame)


def validate_limit(key, value):
    if key == "maxKbps" and int(value) in BITRATE_STEPS:
        return int(value)
    if key == "minFps" and int(value) in FPS:
        return int(value)
    if key == "maxDelayMs" and int(value) in DELAY_CHOICES:
        return int(value)
    if key == "priority" and value in PRIORITIES:
        return value
    raise ValueError("limit")


def auto_fps(preset: dict, size: str, min_fps: int = 30, priority: str = "smooth") -> int:
    """The frames «Авто» sends with a preset, the size kept: never under the pilot's fewest, the preset's
    own for smoothness, the fewest for detail (more data in every frame); within what the size allows."""
    fps = min_fps if priority == "detail" else max(int(preset["fps"]), min_fps)
    return min(fps, MAX_FPS_BY_SIZE.get(size, FPS[-1]))


def build_ladder() -> dict:
    """The camera's presets built by the station: no manual filling needed."""
    ladder = {}
    for key, kbps, name in zip(KEYS, LADDER_KBPS, LADDER_NAMES):
        # Short full-frame interval on weak links: a dropout heals faster there.
        ladder[key] = {
            "name": name,
            "size": FLIGHT_SIZE,
            "fps": 30 if kbps < 3072 else 60,
            "bitrateKbps": kbps,
            "gopS": 0.5 if kbps <= 2048 else 1,
            "auto": True,
        }
    return ladder


DEFAULTS = build_ladder()

MESSAGES = {
    "applied": "Пресет {key} «{name}» застосовано в камері",
    "bitrate": "Бітрейт {mbps} Мбіт/с застосовано в камері",
    "busy": "Камера ще застосовує попередню зміну",
    "no-camera": "Камеру не вибрано",
    "unreachable": "Камера недоступна для керування: потрібне підключення через локальну мережу або ZeroTier",
    "empty": "Цей слот порожній. Задайте пресет у налаштуваннях пресетів відео.",
    "invalid": "Перевірте значення пресета",
    "too-fast": "1920×1080 — щонайбільше 60 к/с (так уміє сенсор камери)",
}


# A thermal camera through a USB capture card: an analog picture, its modes from the card.
USB_SIZES = ("352x288", "640x480", "720x480", "720x576")
USB_FPS = (25, 50)


# The simulated capture card (an AV2USB adapter with a PAL thermal camera).
SIM_USB_MODES = ({"size": "352x288", "fps": 25}, {"size": "640x480", "fps": 25}, {"size": "720x576", "fps": 25})


USB_MAX_KBPS = 3072  # an analog picture through a capture card: more gives nothing


def _px(size):
    w, h = (int(x) for x in size.split("x"))
    return w * h


def usb_mode(modes, size=None, fps=None):
    """The USB device's mode (size × frames) the station sends for a preset of ``size`` and ``fps`` (owner,
    2026-12-03): the preset's own when the device gives it, otherwise the largest the device gives that is
    not bigger (its smallest when all are), with the most frames up to the preset's. Without ``size``: the
    device's largest mode. None when its modes are not known."""
    modes = [m for m in (modes or []) if m.get("size") in USB_SIZES and int(m.get("fps", 0)) in FPS + USB_FPS]
    if not modes:
        return None
    sizes = sorted({m["size"] for m in modes}, key=_px)
    fits = [x for x in sizes if size is None or _px(x) <= _px(size)]
    pick = fits[-1] if fits else sizes[0]
    rates = sorted(int(m["fps"]) for m in modes if m["size"] == pick)
    slower = [f for f in rates if fps is None or f <= int(fps)]
    return {"size": pick, "fps": slower[-1] if slower else rates[0]}


def for_usb(preset: dict, modes) -> dict | None:
    """One of the shared presets for the USB device (the thermal camera on its capture card): the bitrate
    and full frames from the preset; the size and frames the preset's when the device gives them, else the
    nearest it allows (usb_mode). None when the preset asks for more than the device's picture can use."""
    if int(preset["bitrateKbps"]) > USB_MAX_KBPS:
        return None
    mode = usb_mode(modes, preset["size"], preset["fps"]) or {
        "size": "720x576",
        "fps": 25,
    }  # not known: only the bitrate
    return {**preset, **mode}


USB_UNAVAILABLE = "Тепловізор через USB-плату: щонайбільше 3 Мбіт/с, більше аналогова картинка не дає"


def validate(preset, usb: bool = False) -> dict:
    """A clean preset, or ValueError. Names are free text; numbers only from the allowed sets."""
    if not isinstance(preset, dict):
        raise ValueError("preset")
    name = str(preset.get("name", "")).strip()[:30]
    size = preset.get("size")
    fps = int(preset.get("fps", 0))
    kbps = int(preset.get("bitrateKbps", 0))
    gop = float(preset.get("gopS", 0))
    if (
        not name
        or size not in (USB_SIZES if usb else SIZES)
        or fps not in (FPS + USB_FPS if usb else FPS)
        or not MIN_KBPS <= kbps <= MAX_KBPS
        or gop not in GOPS
        or fps > MAX_FPS_BY_SIZE.get(size, fps)
    ):
        raise ValueError("preset")
    clean = {"name": name, "size": size, "fps": fps, "bitrateKbps": kbps, "gopS": int(gop) if gop == int(gop) else gop}
    if preset.get("auto"):
        clean["auto"] = True
    return clean


USB_CHANNEL = 2  # the thermal camera on the USB capture card, encoded by the same camera (majestic usbcam)
USB_CONTROLS = ("bitrate", "size", "fps", "gopSize")


def _brief(preset: dict) -> dict:
    """A preset in short, for the presets menu on the flight bar."""
    return {k: preset[k] for k in ("name", "size", "fps", "bitrateKbps") if k in preset}


def channel_of(channel) -> int:
    """0 the camera's main stream, 1 its second stream, 2 the USB device it encodes."""
    try:
        channel = int(channel)
    except (TypeError, ValueError):
        return 0
    return channel if channel in (0, 1, USB_CHANNEL) else 0


def _section(channel):
    return ".usbcam" if channel == USB_CHANNEL else f".video{int(channel)}"


def commands(preset: dict, channel: int = 0, usb_controls=USB_CONTROLS) -> list[str]:
    """majestic settings of one stream (video0 main, video1 second, usbcam the USB device) for a
    validated preset, then a reload of the video service. For the USB device only the settings the
    camera's firmware answers (usb_controls, read when the camera connects)."""
    v = _section(channel)
    lines = [
        ("rcMode", f"cli -s {v}.rcMode cbr"),  # an even stream: no bursts that choke the link
        ("size", f"cli -s {v}.size {preset['size']}"),
        ("fps", f"cli -s {v}.fps {int(preset['fps'])}"),
        ("bitrate", f"cli -s {v}.bitrate {int(preset['bitrateKbps'])}"),
        ("gopSize", f"cli -s {v}.gopSize {preset['gopS']}"),
    ]
    if channel == USB_CHANNEL:
        lines = [line for line in lines if line[0] in usb_controls]
    return [line for _, line in lines] + ["killall -1 majestic"]


READ_FIELDS = ("codec", "size", "fps", "bitrate", "gopSize")


def read_commands(channel: int = 0) -> list[str]:
    """What the camera's video service is set to for one stream, read back (never changes anything)."""
    v = _section(channel)
    return [f"cli -g {v}.{field}" for field in READ_FIELDS if not (channel == USB_CHANNEL and field == "codec")]


def bitrate_commands(kbps: int, channel: int = 0) -> list[str]:
    if not MIN_KBPS <= int(kbps) <= MAX_KBPS:
        raise ValueError("bitrate")
    return [f"cli -s {_section(channel)}.bitrate {int(kbps)}", "killall -1 majestic"]


API_FIELDS = (("size", "size"), ("fps", "fps"), ("bitrateKbps", "bitrate"), ("gopS", "gopSize"))


def api_changes(preset: dict, channel: int = 0, now=None, rc_set: bool = False) -> dict:
    """A preset for majestic's HTTP API: only what differs from what the camera holds (so an unchanged
    size never rebuilds the encoder); the even rate (cbr) once per camera. Never empty."""
    now = now or {}
    out = {} if rc_set else {"rcMode": "cbr"}
    for key, field in API_FIELDS:
        value = preset.get(key)
        if value is None:
            continue
        held = now.get(key)
        same = held is not None and (held == value if key == "size" else float(held) == float(value))
        if not same:
            out[field] = value
    if not out:
        out["bitrate"] = int(preset.get("bitrateKbps") or now.get("bitrateKbps") or 0) or 2048
    return {f"video{int(channel)}": out}


class CameraApi:
    """majestic's HTTP API on the camera: one request applies a stream's settings in the running streamer
    (and saves them), then a full frame is asked for so the picture heals at once. The connection and the
    login that worked are kept, so a change in flight costs one request. Never raises.

    "applied", "failed" (the camera refused a value) or "unsupported" (no such API: use the old way)."""

    def __init__(self, connect=None, timeout=3.0):
        self._connect = connect or (lambda host: http.client.HTTPConnection(host, 80, timeout=timeout))
        self._conns = {}
        self._logins = {}
        self._lock = threading.Lock()

    def _request(self, host, method, path, body, login):
        headers = {"Authorization": "Basic " + base64.b64encode(f"{login[0]}:{login[1]}".encode()).decode()}
        if body is not None:
            headers["Content-Type"] = "application/json"
        for attempt in (0, 1):  # a kept connection the camera closed: once more on a fresh one
            conn = self._conns.get(host) or self._connect(host)
            self._conns[host] = conn
            try:
                conn.request(method, path, body, headers)
                response = conn.getresponse()
                response.read()
                return response.status
            except (OSError, http.client.HTTPException):
                conn.close()
                self._conns.pop(host, None)
                if attempt:
                    raise
        return 0

    def apply(self, host, credentials, changes) -> dict:
        body = json.dumps(changes).encode()
        with self._lock:
            logins = [self._logins[host]] if host in self._logins else []
            logins += [c for c in credentials if c[1] and c not in logins]
            for login in logins:
                try:
                    status = self._request(host, "POST", "/api/v1/config", body, login)
                except (OSError, http.client.HTTPException):
                    return {"state": "unsupported"}
                if status in (401, 403):
                    continue
                if status == 400:
                    return {"state": "failed", "message": "Камера не прийняла це значення"}
                if not 200 <= status < 300:
                    return {"state": "unsupported"}
                self._logins[host] = login
                try:  # a full frame now: not every firmware has it, and it is not needed for success
                    self._request(host, "GET", "/request/idr", None, login)
                except (OSError, http.client.HTTPException):
                    pass
                return {"state": "applied"}
            return {"state": "unsupported"}


# A reload's exit code, or a setting an older majestic does not know, is not a failure.
OPTIONAL_COMMANDS = ("killall", "cli -s .video0.rcMode", "cli -s .video1.rcMode")


def run_on_camera(host, credentials, shell, lines) -> dict:
    """Send the commands; never raises. The reload's own exit code is not an error."""

    def action(session):
        read = {}
        for line in lines:
            code, output = session.run(line)
            if line.startswith("cli -g "):
                # A read-back: what the camera holds now (a setting it does not know stays out).
                read[line.rsplit(".", 1)[-1]] = output if code == 0 else ""
                continue
            if code != 0 and not line.startswith(OPTIONAL_COMMANDS):
                return {"state": "failed", "message": cs.MESSAGES["failed"]}
        result = {"state": "applied"}
        if read:
            import camera_inspect as ci

            result["read"] = ci.parse_video(*(read.get(f, "") for f in READ_FIELDS))
        return result

    return cs.with_camera(host, credentials, shell, action)


class VideoPresetStore:
    def __init__(self, path: Path):
        self._path = Path(path)

    def load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, data: dict):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self._path)


class VideoPresetsRuntime(Simulated, QObject):
    changed = Signal()
    _done = Signal(str, object, object)  # device id, what was applied, result

    def __init__(self, store, devices, connections, apply, run_async=True, clock=None, usb_info=None, api=None):
        super().__init__()
        # majestic's HTTP API, (host, changes) -> result: a preset without a pause; None = the old way only.
        self._api = api
        self._rc_set = set()  # device ids already set to an even rate (cbr) through the API
        # What the camera told about the USB device (camera_features «usb»): what the firmware lets the
        # station set (controls) and the capture card's modes (size × frames).
        self._usb_info = usb_info or (lambda: {"controls": list(USB_CONTROLS), "modes": []})
        # «Польотний екран з симуляцією»: the presets only look real (per stream; "1" = «Авто»).
        self._sim_keys = {}
        import time

        self._clock = clock or time.monotonic
        self._autos = {0: AutoDecider(), 1: AutoDecider(), USB_CHANNEL: AutoDecider()}
        self._auto_reason = ""  # the last «Авто» switch and why, for the flight log
        self._store = store
        self._devices = devices
        self._connections = connections
        self._apply = apply  # (host, command lines) -> result dict
        self._run_async = run_async
        self._data = store.load()
        self._busy = False
        self._message = ""
        self._ok = True
        # Which of the camera's streams the presets window shows: 0 main, 1 second.
        self._channel = 0
        self._stream_name = ""
        # What each stream is set to in the camera, read back by the station: device id -> {video, at}.
        self._now = {}
        self._read_tries = {}  # device id -> when the station last read the stream by itself
        self._sim_now = {}  # «Польотний екран з симуляцією»: a stream set by hand, for show only
        self._done.connect(self._finish)
        if hasattr(devices, "changed"):
            devices.changed.connect(self.changed)

    # --- state -----------------------------------------------------------------
    def _camera_id(self):
        return getattr(self._devices, "activeId", "") or ""

    def _device_id(self):
        """Where this stream's presets are kept: the camera, plus the stream after the first."""
        camera = self._camera_id()
        return camera if not camera or self._channel == 0 else f"{camera}#video{self._channel}"

    def _main(self, action):
        """Keys, Auto and the flight bar always act on the main stream."""
        saved = self._channel
        self._channel = 0
        try:
            return action()
        finally:
            self._channel = saved

    @Slot(int, str)
    def editStream(self, channel, name):
        """The presets window for one stream: 0 the main one, 1 the camera's second stream."""
        self._channel = channel_of(channel)
        self._stream_name = str(name or "")
        self._message = ""
        self.changed.emit()

    @Property(int, notify=changed)
    def channel(self):
        return self._channel

    @Property(str, notify=changed)
    def streamName(self):
        return self._stream_name if self._channel else "Основний потік"

    def _camera(self, device_id=None):
        """One stream's state (its preset, «Авто», bitrate); the main stream's record also keeps the presets."""
        device_id = device_id or self._device_id()
        if device_id == self._camera_id():
            return self._shared()
        camera = self._data.get(device_id)
        if not isinstance(camera, dict):
            camera = {"active": "", "bitrateKbps": 0}
        camera.pop("slots", None)  # before 2.0.39 every stream had its own presets
        return camera

    def _shared(self):
        """The camera's presets, one list for all its streams (owner, 2026-12-03): set up in the presets
        window, chosen for each stream on the flight bar. Kept in the main stream's record."""
        camera = self._data.get(self._camera_id())
        if not isinstance(camera, dict):
            return {"slots": {k: dict(v) for k, v in DEFAULTS.items()}, "active": "", "bitrateKbps": 0}
        if not isinstance(camera.get("slots"), dict):
            camera["slots"] = {k: dict(v) for k, v in DEFAULTS.items()}
        # The station's own presets follow its present ladder (1280×720 since 2.0.38); the pilot's stay.
        for key, preset in list(camera["slots"].items()):
            if isinstance(preset, dict) and preset.get("auto") and key in DEFAULTS:
                camera["slots"][key] = dict(DEFAULTS[key])
        return camera

    def _save_shared(self, camera):
        self._data[self._camera_id()] = camera
        self._store.save(self._data)

    def _usb(self):
        try:
            return dict(self._usb_info() or {})
        except (AttributeError, TypeError):
            return {}

    def _usb_controls(self):
        """What may be sent for the USB device: the size and frames only as one of the card's own modes."""
        info = self._usb()
        controls = list(info.get("controls") or [])
        if not info.get("modes"):
            controls = [c for c in controls if c not in ("size", "fps")]
        return tuple(controls)

    def _preset(self, key):
        """A shared preset as it is set up (None when the slot is empty)."""
        preset = self._shared()["slots"].get(key)
        try:
            return validate(preset) if preset else None
        except (ValueError, TypeError):
            return None

    def _slot(self, key):
        """A preset as this stream takes it: for the thermal camera the card's size and frames; None when
        empty or not for this stream (see _unavailable)."""
        preset = self._preset(key)
        if preset is None or self._channel != USB_CHANNEL:
            return preset
        return for_usb(preset, self._usb_modes())

    def _usb_modes(self):
        return self._usb().get("modes") or (SIM_USB_MODES if self.simulating else [])

    def _unavailable(self, key):
        """Why this stream cannot take a filled preset, in words; empty when it can."""
        preset = self._preset(key)
        if preset is None or self._slot(key) is not None:
            return ""
        return USB_UNAVAILABLE

    @Property("QVariantList", notify=changed)
    def slots(self):
        rows = []
        for key in KEYS:
            preset = self._preset(key)
            rows.append({"key": key, "empty": preset is None, **(preset or {})})
        return rows

    @Property(str, notify=changed)
    def activeKey(self):
        if self.simulating:
            c = self.sim_choice(self._channel)
            return "" if c["auto"] else c["key"]
        return self._camera().get("active", "") if self._device_id() else ""

    @Property(int, notify=changed)
    def bitrateKbps(self):
        return int(self._camera().get("bitrateKbps") or 0) if self._device_id() else 0

    @Property(str, notify=changed)
    def label(self):
        """For the flight bar (the main stream): "3 · Баланс · 4 Мбіт/с", * after a change by hand."""
        if (v := self.simulated('label')) is not NOT_SIMULATED:
            return v
        return self._main(self._label_now)

    @Property(str, notify=changed)
    def streamLabel(self):
        """The same for the stream shown in the presets window."""
        return self._label_now()

    def _label_now(self):
        key = self.activeKey
        preset = self._slot(key) if key else None
        if preset is None:
            return "Авто · як у камері" if self.auto else "Як у камері"
        kbps = self.bitrateKbps or preset["bitrateKbps"]
        mark = "*" if kbps != preset["bitrateKbps"] else ""
        head = f"Авто · {key}" if self.auto else key
        return f"{head} · {preset['name']}{mark} · {mbps(kbps)} Мбіт/с"

    @Property(bool, notify=changed)
    def auto(self):
        if self.simulating:
            return self.sim_choice(self._channel)["auto"]
        return bool(self._camera().get("auto")) if self._device_id() else False

    @Slot(bool)
    def setAuto(self, on):
        """The "Auto" preset: the station moves between this camera's own presets by itself."""
        if self.simulating:
            c = self.sim_choice(self._channel)
            self._sim_keys[self._channel] = AUTO_KEY if on else c["key"]
            self._sim_now.pop(self._channel, None)
            self.changed.emit()
            return
        device_id = self._device_id()
        if not device_id:
            return
        camera = self._camera()
        camera["auto"] = bool(on)
        self._data[device_id] = camera
        self._store.save(self._data)
        self._autos[self._channel] = AutoDecider()
        self._say(
            "Авто: станція сама підбирає якість цього потоку в межах, які ви задали" if on else "Авто вимкнено", True
        )

    # --- the limits of «Авто», for the stream shown in the presets window ------------------
    @Property("QVariantMap", notify=changed)
    def autoLimits(self):
        return self._limits()

    def _limits(self):
        saved = self._shared().get("autoLimits") if self._camera_id() else None
        out = dict(AUTO_LIMIT_DEFAULTS)
        for key, value in (saved or {}).items():
            try:
                out[key] = validate_limit(key, value)
            except (KeyError, ValueError, TypeError):
                pass
        return out

    @Slot(str, "QVariant", result=bool)
    def setAutoLimit(self, key, value):
        """The limits of «Авто», one set for all the camera's streams (like the presets)."""
        if not self._camera_id():
            return False
        try:
            value = validate_limit(key, value)
        except (ValueError, TypeError):
            return False
        camera = self._shared()
        camera["autoLimits"] = {**self._limits(), key: value}
        self._save_shared(camera)
        self.changed.emit()
        return True

    @Property("QVariantList", constant=True)
    def bitrateChoices(self):
        return list(BITRATE_STEPS)

    @Property("QVariantList", constant=True)
    def delayChoices(self):
        return list(DELAY_CHOICES)

    @Slot("QVariantMap")
    def observe(self, sample):
        """Once a second in flight: how the link behaves. Each stream in «Авто» may step once."""
        for channel in (0, 1):
            self._on(channel, lambda: self._observe(sample))

    def _on(self, channel, action):
        saved = self._channel
        self._channel = channel_of(channel)
        try:
            return action()
        finally:
            self._channel = saved

    def _auto_keys(self):
        """The presets «Авто» may use: within the pilot's highest bitrate. apply() keeps the picture size in
        «Авто», so no preset ever pauses the video there."""
        limit = self._limits()["maxKbps"]
        keys = [k for k in KEYS if self._slot(k) is not None and self._slot(k)["bitrateKbps"] <= limit]
        return keys or [k for k in KEYS if self._slot(k) is not None][:1]

    def _observe(self, sample):
        if not self.auto or self._busy:
            return
        decider = self._autos[self._channel]
        decider.target_ms = self._limits()["maxDelayMs"]
        step = decider.update(dict(sample), self._clock())
        if not step:
            return
        allowed = self._auto_keys()
        if not allowed:
            return
        current = self.activeKey if self.activeKey in allowed else allowed[-1]
        index = max(0, min(len(allowed) - 1, allowed.index(current) + step))
        if allowed[index] != current or self.activeKey not in allowed:
            target = allowed[index]
            stream = {0: "основний потік", 1: "другий потік"}.get(self._channel, "тепловізор (USB)")
            direction = "нижче" if step < 0 else "вище"
            name = (self._slot(target) or {}).get("name", "")
            self._auto_reason = f"{stream}: {direction}, на {target} «{name}» — {decider.why(dict(sample), step)}"
            self.apply(target)

    @Property(str, notify=changed)
    def autoReason(self):
        return self._auto_reason

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(bool, notify=changed)
    def messageOk(self):
        return self._ok

    # --- actions ---------------------------------------------------------------
    def _say(self, text, ok):
        self._message, self._ok = text, ok
        self.changed.emit()

    def _start(self, what, lines, text="Застосовую в камері…", changes=None):
        """Into the camera: through its HTTP API when ``changes`` are given (then read back over SSH),
        else — or when the firmware has no such API — the SSH ``lines``."""
        device_id = self._device_id()
        if not device_id:
            self._say(MESSAGES["no-camera"], False)
            return False
        if self._busy:
            self._say(MESSAGES["busy"], False)
            return False
        host = self._connections.control_host(self._camera_id())
        if not host:
            self._say(MESSAGES["unreachable"], False)
            return False
        self._busy = True
        self._say(text, True)
        api = self._api if changes and self._channel != USB_CHANNEL else None
        read_lines = read_commands(self._channel)

        def work():
            try:
                result = api(host, changes) if api else {"state": "unsupported"}
                if result.get("state") == "applied":
                    read = self._apply(host, read_lines)
                    result = {**(read if read.get("state") == "applied" else {"state": "applied"}), "via": "api"}
                elif result.get("state") == "unsupported":
                    result = self._apply(host, lines)
            except Exception:
                result = {"state": "failed", "message": cs.MESSAGES["failed"]}
            self._done.emit(device_id, what, result)

        if self._run_async:
            threading.Thread(target=work, name="video-preset", daemon=True).start()
        else:
            work()
        return True

    @Slot(str, result=bool)
    def choose(self, key):
        """A key or a click by the pilot. 1 turns Auto on; any preset key turns it off."""
        if self.simulating:
            self._sim_now.pop(self._channel, None)
            return self.chooseFor(self._channel, key)
        if key == AUTO_KEY:
            self.setAuto(True)
            filled = [k for k in KEYS if self._slot(k) is not None]
            if filled and self.activeKey not in filled:
                return self.apply(filled[len(filled) // 2])  # start from the middle
            return True
        if self.auto:
            self.setAuto(False)
        return self.apply(key)

    @Slot(str, result=bool)
    def chooseMain(self, key):
        return self._main(lambda: self.choose(key))

    @Slot(int, result=bool)
    def stepBitrateMain(self, direction):
        return self._main(lambda: self.stepBitrate(direction))

    @Slot(str, result=bool)
    def apply(self, key):
        preset = self._slot(key)
        if preset is None:
            self._say(self._unavailable(key) or MESSAGES["empty"], False)
            return False
        if self.auto:
            # «Авто» keeps the picture size (no pause) and the pilot's limits: the fewest frames, what matters more.
            limits = self._limits()
            size = self._held_size() or preset["size"]
            preset = {**preset, "size": size, "fps": auto_fps(preset, size, limits["minFps"], limits["priority"])}
        return self._start(
            {"key": key, "bitrateKbps": preset["bitrateKbps"], "want": preset},
            commands(preset, self._channel, self._usb_controls()) + read_commands(self._channel),
            changes=self._changes(preset),
        )

    def _held_size(self):
        now = self.cameraNow
        return now.get("size", "") if now.get("known") else ""

    def _changes(self, preset):
        return api_changes(preset, self._channel, self.cameraNow, self._device_id() in self._rc_set)

    def _heavy(self, preset):
        """A preset that changes the picture size: the encoder is rebuilt, a short pause in the video."""
        held = self._held_size()
        return bool(held) and preset.get("size") != held

    # --- «Зараз у камері»: the stream's settings in the camera, read back and set one by one --------
    @Property("QVariantMap", notify=changed)
    def cameraNow(self):
        """{size, fps, bitrateKbps, gopS, codec, at, known}: what the camera holds for this stream."""
        if self.simulating:
            c = self.sim_choice(self._channel)
            video = {"size": c["size"], "fps": c["fps"], "bitrateKbps": c["kbps"], "gopS": 1}
            if self._channel != USB_CHANNEL:
                video["codec"] = "h265"
            video.update(self._sim_now.get(self._channel, {}))
            return {**video, "at": "симуляція", "known": True}
        device_id = self._device_id()
        now = self._now.get(device_id)
        if now:
            return {**now["video"], "at": now["at"], "known": bool(now["video"])}
        if self._channel == 0:
            facts = (getattr(self._connections, "cameraFacts", None) or {}).get(self._camera_id()) or {}
            video = dict(facts.get("video") or {})
            if video:
                return {**video, "at": "під час підключення", "known": True}
        return {"known": False, "at": ""}

    @Slot(result=bool)
    def readNow(self):
        """Read the stream's settings from the camera (when the window opens or a stream is picked)."""
        if self.simulating:
            self.changed.emit()
            return True
        return self._start({"read": True}, read_commands(self._channel), "Читаю налаштування з камери…")

    @Slot(str, "QVariant", result=bool)
    def setNow(self, field, value):
        """One setting of this stream changed by the pilot: written into the camera at once, read back.
        A choice by hand turns «Авто» off for this stream."""
        now = self.cameraNow
        active = self._slot(self.activeKey) if self.activeKey else None
        base = {
            "name": "Вручну",
            "size": now.get("size")
            or (active or {}).get("size")
            or ("720x576" if self._channel == USB_CHANNEL else "1280x720"),
            "fps": now.get("fps") or (active or {}).get("fps") or (25 if self._channel == USB_CHANNEL else 30),
            "bitrateKbps": now.get("bitrateKbps") or (active or {}).get("bitrateKbps") or 2048,
            "gopS": now.get("gopS") or (active or {}).get("gopS") or 1,
        }
        key = {"bitrate": "bitrateKbps", "gopSize": "gopS"}.get(field, field)
        if key not in ("size", "fps", "bitrateKbps", "gopS"):
            return False
        base[key] = value
        if base["gopS"] not in GOPS:
            base["gopS"] = min(GOPS, key=lambda g: abs(g - float(base["gopS"])))
        try:
            preset = validate(base, self._channel == USB_CHANNEL)
        except (ValueError, TypeError):
            self._say(MESSAGES["invalid"], False)
            return False
        if self.simulating:
            c = self.sim_choice(self._channel)
            self._sim_keys[self._channel] = c["key"]  # by hand: «Авто» off
            self._sim_now[self._channel] = {k: preset[k] for k in ("size", "fps", "bitrateKbps", "gopS")}
            self._say("Симуляція: лише для вигляду, у камеру нічого не записано", True)
            return True
        if self.auto:
            self.setAuto(False)
        return self._start(
            {"manual": True, "bitrateKbps": preset["bitrateKbps"], "want": preset},
            commands(preset, self._channel, self._usb_controls()) + read_commands(self._channel),
            changes=self._changes(preset),
        )

    # --- the flight bar: one row per stream ---------------------------------------------
    @Slot(int, result=str)
    def shortLabelFor(self, channel):
        """«Авто», a preset's name, or «Як у камері», for the stream's row on the flight bar."""
        if self.simulating:
            c = self.sim_choice(channel)
            return "Авто" if c["auto"] else c["name"]
        return self._on(channel, self._short_label)

    def _short_label(self):
        if not self._device_id():
            return ""
        if self.auto:
            return "Авто"
        preset = self._slot(self.activeKey) if self.activeKey else None
        return preset["name"] if preset else "Як у камері"

    @Slot(int, result=bool)
    def autoFor(self, channel):
        if self.simulating:
            return self.sim_choice(channel)["auto"]
        return bool(self._on(channel, lambda: self.auto))

    @Slot(int, result="QVariantList")
    def presetsFor(self, channel):
        """Every filled preset for one stream's menu, as the stream takes it; one it cannot take is greyed
        with ⚠ and why («unavailable»)."""
        if self.simulating:
            c = self.sim_choice(channel)
            usb = channel_of(channel) == USB_CHANNEL
            out = []
            for k in KEYS:
                preset = for_usb(DEFAULTS[k], SIM_USB_MODES) if usb else DEFAULTS[k]
                out.append(
                    {
                        **_brief(preset or DEFAULTS[k]),
                        "key": k,
                        "active": k == c["key"] and not c["auto"],
                        "heavy": bool(preset) and preset["size"] != c["size"],
                        "unavailable": "" if preset else USB_UNAVAILABLE,
                    }
                )
            return out

        def rows():
            out = []
            for k in KEYS:
                preset = self._slot(k)
                if preset is None and self._preset(k) is None:
                    continue
                out.append(
                    {
                        **_brief(preset or self._preset(k)),
                        "key": k,
                        "active": k == self.activeKey and not self.auto and preset is not None,
                        "heavy": bool(preset) and self._heavy(preset),
                        "unavailable": self._unavailable(k),
                    }
                )
            return out

        return self._on(channel, rows)

    @Slot(int, result="QVariantMap")
    def nowFor(self, channel):
        """What the camera holds for one stream (read back), for its row on the flight bar."""
        return dict(self._on(channel, lambda: self.cameraNow) or {})

    @Slot(int, result="QVariantMap")
    def wantFor(self, channel):
        """The preset the stream should hold (empty when none): what differs from it is marked on the bar."""
        if self.simulating:
            c = self.sim_choice(channel)
            return {"size": c["size"], "fps": c["fps"], "bitrateKbps": c["kbps"]}

        def want():
            preset = self._slot(self.activeKey) if self._device_id() and self.activeKey else None
            if not preset:
                return {}
            return {**_brief(preset), "bitrateKbps": self.bitrateKbps or preset["bitrateKbps"]}

        return dict(self._on(channel, want) or {})

    @Slot(int, result="QVariantMap")
    def autoLimitsFor(self, channel):
        return dict(self._on(channel, self._limits) or {})

    @Slot(int, result=bool)
    def readFor(self, channel):
        """The station reads a stream's settings by itself when it does not know them yet (once a minute
        at most per stream), so the flight bar shows what is really in the camera."""
        if self.simulating or self._busy:
            return False

        def read():
            device_id = self._device_id()
            if not device_id or self.cameraNow.get("known"):
                return False
            now = self._clock()
            if now - self._read_tries.get(device_id, -1e9) < 60:
                return False
            self._read_tries[device_id] = now
            return self._start({"read": True}, read_commands(self._channel), "Читаю налаштування з камери…")

        return bool(self._on(channel, read))

    @Slot(int, str, result=bool)
    def chooseFor(self, channel, key):
        if self.simulating:
            usb = channel_of(channel) == USB_CHANNEL
            if key == AUTO_KEY or (key in DEFAULTS and (not usb or for_usb(DEFAULTS[key], SIM_USB_MODES))):
                self._sim_keys[channel_of(channel)] = key
                self.changed.emit()
                return True
            return False
        return bool(self._on(channel, lambda: self.choose(key)))

    # --- «Польотний екран з симуляцією» ---------------------------------------------
    def simulate(self, values):
        if values is None:
            self._sim_keys = {}
        super().simulate(values)

    def sim_choice(self, channel):
        """The simulated preset of one stream: «Авто» picks by the simulated link (autoKey)."""
        channel = channel_of(channel)
        if channel == USB_CHANNEL:
            ladder = {k: p for k, p in ((k, for_usb(v, SIM_USB_MODES)) for k, v in DEFAULTS.items()) if p}
        else:
            ladder = DEFAULTS
        key = self._sim_keys.get(channel, AUTO_KEY)
        auto = key == AUTO_KEY
        if auto:
            picked = self.simulated("autoKey")
            key = picked if picked is not NOT_SIMULATED and picked in ladder else "8"
            key = key if key in ladder else list(ladder)[-1]
        preset = ladder[key]
        return {
            "auto": auto,
            "key": key,
            "name": preset["name"],
            "kbps": preset["bitrateKbps"],
            "fps": preset["fps"],
            "size": preset["size"],
        }

    @Slot(int, int, result=bool)
    def stepBitrateFor(self, channel, direction):
        if self.simulating:
            return False
        return bool(self._on(channel, lambda: self.stepBitrate(direction)))

    @Slot(int, result=bool)
    def setBitrate(self, kbps):
        try:
            lines = bitrate_commands(kbps, self._channel)
        except (ValueError, TypeError):
            self._say(MESSAGES["invalid"], False)
            return False
        return self._start(
            {"bitrateKbps": int(kbps)},
            lines,
            changes={f"video{self._channel}": {"bitrate": int(kbps)}},
        )

    @Slot(int, result=bool)
    def stepBitrate(self, direction):
        """The quick − / + on the flight bar: the next step from the current bitrate."""
        current = self.bitrateKbps or (self._slot(self.activeKey) or {}).get("bitrateKbps") or 4096
        if direction > 0:
            target = next((s for s in BITRATE_STEPS if s > current), BITRATE_STEPS[-1])
        else:
            target = next((s for s in reversed(BITRATE_STEPS) if s < current), BITRATE_STEPS[0])
        return self.setBitrate(target)

    def _finish(self, device_id, what, result):
        self._busy = False
        if result.get("state") != "applied":
            self._say(result.get("message") or cs.MESSAGES["failed"], False)
            return
        import time as _time

        if "read" in result:
            self._now[device_id] = {"video": dict(result["read"]), "at": _time.strftime("%H:%M:%S")}
        if result.get("via") == "api" and what.get("want"):
            self._rc_set.add(device_id)
        if what.get("read"):
            self._say("", True)
            return
        differ = self._differs(what.get("want"), result.get("read"))
        camera = self._camera(device_id)
        if "key" in what:
            camera["active"] = what["key"]
        camera["bitrateKbps"] = what["bitrateKbps"]
        self._data[device_id] = camera
        self._store.save(self._data)
        if what.get("manual"):
            camera["active"] = ""
            self._data[device_id] = camera
            self._store.save(self._data)
        if differ:
            self._say("Камера тримає інше: " + differ, False)
        elif what.get("manual"):
            self._say("Застосовано в камері й перевірено ✓", True)
        elif "key" in what:
            preset = self._slot(what["key"]) or {"name": ""}
            self._say(MESSAGES["applied"].format(key=what["key"], name=preset["name"]), True)
        else:
            self._say(MESSAGES["bitrate"].format(mbps=mbps(what["bitrateKbps"])), True)

    @staticmethod
    def _differs(want, read) -> str:
        """What the camera holds otherwise than was sent, in words; empty when it matches or was not read."""
        if not want or not read:
            return ""
        out = []
        if read.get("size") and want.get("size") and read["size"] != want["size"]:
            out.append("розмір " + read["size"].replace("x", "×"))
        if read.get("fps") and want.get("fps") and int(read["fps"]) != int(want["fps"]):
            out.append(f"{read['fps']} к/с")
        if read.get("bitrateKbps") and want.get("bitrateKbps") and int(read["bitrateKbps"]) != int(want["bitrateKbps"]):
            out.append(f"{mbps(read['bitrateKbps'])} Мбіт/с")
        return ", ".join(out)

    @Slot(str, "QVariantMap", result=bool)
    def saveSlot(self, key, preset):
        if key not in KEYS or not self._camera_id():
            return False
        try:
            clean = validate(dict(preset))
        except (ValueError, TypeError):
            fast = str(preset.get("size")) in MAX_FPS_BY_SIZE and int(preset.get("fps") or 0) > MAX_FPS_BY_SIZE.get(
                str(preset.get("size")), 999
            )
            self._say(MESSAGES["too-fast" if fast else "invalid"], False)
            return False
        clean.pop("auto", None)  # edited by the pilot: the station leaves it as it is
        camera = self._shared()
        camera["slots"][key] = clean
        self._save_shared(camera)
        self._say(f"Слот {key} збережено", True)
        return True

    @Slot(result=bool)
    def rebuildLadder(self):
        """Back to the station's own presets for this camera (edited ones are replaced too)."""
        if not self._camera_id():
            return False
        camera = self._shared()
        camera["slots"] = {k: dict(v) for k, v in build_ladder().items()}
        if camera.get("active") not in camera["slots"]:
            camera["active"] = ""
        self._save_shared(camera)
        self._say("Стандартні пресети відновлено", True)
        return True

    @Slot(str, result=bool)
    def clearSlot(self, key):
        if key not in KEYS or not self._camera_id():
            return False
        camera = self._shared()
        camera["slots"].pop(key, None)
        if camera.get("active") == key:
            camera["active"] = ""
        self._save_shared(camera)
        self._say(f"Слот {key} очищено", True)
        return True

    @Property("QVariantList", constant=True)
    def sizes(self):
        return list(SIZES)

    @Property("QVariantList", constant=True)
    def fpsChoices(self):
        return list(FPS)

    @Property("QVariantList", constant=True)
    def gopChoices(self):
        return list(GOPS)


def mbps(kbps) -> str:
    value = round(int(kbps) / 1024, 1)
    return (f"{value:g}").replace(".", ",")


class AutoDecider:
    """Chooses one preset step down or up from how the link behaves, with patience.

    Down: the link has been bad for 3 s in a row (loss, uneven arrival or latency over
    the target) and the last change was at least 10 s ago. Up: good for 30 s. Never while
    the video is lost (the camera may not be reachable then, and the cause is elsewhere).
    """

    BAD_FOR_S = 3
    GOOD_FOR_S = 30
    DOWN_GAP_S = 10
    UP_GAP_S = 30

    # Camera encoding plus decoding and showing on the PC, on top of the one-way network delay.
    PIPELINE_MS = 60

    def __init__(self, target_ms=150):
        self.target_ms = target_ms
        self._bad = 0
        self._good = 0
        self._changed_at = None

    def glass_to_glass(self, s):
        """Estimated delay from the camera to the pilot's screen, from the round trip."""
        rtt = s.get("latencyMs")
        return None if rtt is None else rtt / 2 + self.PIPELINE_MS + float(s.get("smoothingMs") or 0)

    def bad(self, s):
        delay = self.glass_to_glass(s)
        return (
            float(s.get("lossPct") or 0) >= 2
            or float(s.get("jitterMs") or 0) >= 30
            or (delay is not None and delay > self.target_ms)
        )

    def good(self, s):
        delay = self.glass_to_glass(s)
        return (
            float(s.get("lossPct") or 0) < 0.5
            and float(s.get("jitterMs") or 0) < 15
            and (delay is None or delay < self.target_ms * 0.8)
        )

    def why(self, s, step):
        """Why «Авто» stepped, in plain words (for the flight log)."""
        if step > 0:
            return "канал добрий 30 с"
        parts = []
        if float(s.get("lossPct") or 0) >= 2:
            parts.append(f"втрати {float(s.get('lossPct')):g}%")
        if float(s.get("jitterMs") or 0) >= 30:
            parts.append(f"нерівність {round(float(s.get('jitterMs')))} мс")
        delay = self.glass_to_glass(s)
        if delay is not None and delay > self.target_ms:
            parts.append(f"затримка до екрана {round(delay)} мс")
        return ", ".join(parts) or "канал погіршився"

    def update(self, sample: dict, now: float) -> int:
        if sample.get("lost"):
            self._bad = self._good = 0
            return 0
        self._bad = self._bad + 1 if self.bad(sample) else 0
        self._good = self._good + 1 if self.good(sample) else 0
        since = now - self._changed_at if self._changed_at is not None else 1e9
        if self._bad >= self.BAD_FOR_S and since >= self.DOWN_GAP_S:
            self._changed_at, self._bad, self._good = now, 0, 0
            return -1
        if self._good >= self.GOOD_FOR_S and since >= self.UP_GAP_S:
            self._changed_at, self._bad, self._good = now, 0, 0
            return 1
        return 0
