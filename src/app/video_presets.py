"""Video presets of the station. Key 1 is "Auto"; nine slots on the keys 2…0 go from the
weakest link (2) up.

The presets and the limits of «Авто» are the station's, one list for every camera (owner, 2026-12-05, option
«А», as the OSD presets): a camera (and each of its streams) keeps only what it uses now — the last preset
chosen, its bitrate and «Авто» on/off; when the camera connects the station sends that preset to it again.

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

«Захист від втрат» (owner, 2026-12-05): every preset says whether the camera adds spare packets to the video
(video_fec: «Авто», «Увімкнено», «Вимкнено»; the «Авто» mode has its own, kept with its limits). The spares take part of the
bitrate the pilot chose, never more: while they go, the main stream's encoder gets the bitrate minus their
share (setReserve), and everything shown here (presets, «ЗАРАЗ», the flight bar) stays the pilot's figure.
"""

from __future__ import annotations

import base64
import http.client
import json
import re
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

import camera_setup as cs
import video_fec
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
SAVER_KBPS, SAVER_GOP_S = 1024, 2
# The hardest the encoder may compress (majestic video<N>.maxQp; OpenIPC's default since 2026-09). Lower, a
# camera cannot keep to a low bitrate and sends several times more than set (OpenIPC measured 4× at 30),
# which chokes a weak link. The station raises a lower ceiling to it, once per camera, with its first preset.
MIN_MAX_QP = 42
LADDER_NAMES = (
    "Мінімум",
    "Дуже слабкий канал",
    "Ощадливий",
    "Нижче середнього",
    "Середній",
    "Добрий канал",
    "Високий",
    "Дуже високий",
    "Максимум",
)


# «Авто» is a mode of its own, not a choice among the presets (owner, 2026-12-03): the station moves the
# bitrate, the frames and the full-frame interval of each stream by itself, within the pilot's limits, to
# keep the ping to the drone under the target. The picture size never changes in it (no pause). One set of
# limits for all the camera's streams.
AUTO_LIMIT_DEFAULTS = {
    "maxKbps": 6144,
    "minKbps": 512,
    "maxFps": 60,
    "minFps": 15,
    "maxDelayMs": 150,
    "reaction": "normal",
    # «Захист від втрат» in the «Авто» mode (owner, «Тести 2.0.51»): the same choice as in every preset.
    "fec": "auto",
}
AUTO_KBPS_RANGE = (100, 12288)  # owner, 2026-12-03: the lowest bitrate may be 100 kbit/s
AUTO_FPS_RANGE = (5, 120)
AUTO_DELAY_RANGE = (30, 1000)
# Where the limits of «Авто» and the station's presets are kept in the presets file: not camera ids.
STATION_LIMITS = "_autoLimits"
STATION_SLOTS = "_slots"
STATION_KEYS = (STATION_LIMITS, STATION_SLOTS)
REACTIONS = ("slow", "normal", "fast")


def validate_limit(key, value):
    if key in ("maxKbps", "minKbps") and AUTO_KBPS_RANGE[0] <= int(value) <= AUTO_KBPS_RANGE[1]:
        return int(value)
    if key in ("maxFps", "minFps") and AUTO_FPS_RANGE[0] <= int(value) <= AUTO_FPS_RANGE[1]:
        return int(value)
    if key == "maxDelayMs" and AUTO_DELAY_RANGE[0] <= int(value) <= AUTO_DELAY_RANGE[1]:
        return int(value)
    if key == "reaction" and value in REACTIONS:
        return value
    if key == "fec" and value in video_fec.MODES:
        return value
    raise ValueError("limit")


def build_ladder() -> dict:
    """The camera's presets built by the station: no manual filling needed."""
    ladder = {}
    for key, kbps, name in zip(KEYS, LADDER_KBPS, LADDER_NAMES):
        # Short full-frame interval on weak links: a dropout heals faster there. «Ощадливий» (owner,
        # 2026-12-05: the best picture for the fewest bits): a full frame every 2 s leaves more bits for the
        # picture; a loss still heals at once, because the station asks the camera for a full frame then.
        ladder[key] = {
            "name": name,
            "size": FLIGHT_SIZE,
            "fps": 30 if kbps < 3072 else 60,
            "bitrateKbps": kbps,
            "gopS": SAVER_GOP_S if kbps == SAVER_KBPS else (0.5 if kbps <= 2048 else 1),
            "fec": "auto",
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
    clean["fec"] = preset.get("fec") if preset.get("fec") in video_fec.MODES else "auto"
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


RESERVE_MAX = 0.35  # the spares never take more of the bitrate than this
RESERVE_STEP = 0.03  # a smaller change of their share is not worth a request to the camera


def scaled_kbps(kbps, reserve) -> int:
    """The encoder's bitrate when the spares take ``reserve`` of the pilot's bitrate."""
    return max(MIN_KBPS, int(round(int(kbps) * (1.0 - float(reserve)))))


def scaled_changes(changes: dict, reserve: float) -> tuple[dict, bool]:
    """The main stream's bitrate in an API request made room for the spares; (changes, bitrate was in them)."""
    section = changes.get("video0")
    if not reserve or not isinstance(section, dict) or "bitrate" not in section:
        return changes, isinstance(section, dict) and "bitrate" in section
    return {**changes, "video0": {**section, "bitrate": scaled_kbps(section["bitrate"], reserve)}}, True


def scaled_lines(lines, reserve) -> tuple[list, bool]:
    """The same for the SSH way (cli -s .video0.bitrate N)."""
    out, found = [], False
    for line in lines:
        match = re.fullmatch(r"cli -s \.video0\.bitrate (\d+)", line)
        if match:
            found = True
            if reserve:
                line = f"cli -s .video0.bitrate {scaled_kbps(match.group(1), reserve)}"
        out.append(line)
    return out, found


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

    "applied", "failed" (the camera refused a value or did not answer in time) or "unsupported" (no such API:
    use the old way). "unsupported" only when the camera says so (HTTP 404/405) or refuses the connection
    outright, and never for a camera whose API has already worked: a timeout on a lossy link is a failure,
    not a reason to reload the camera's video service over SSH in flight."""

    NOT_THERE = (404, 405)

    def __init__(self, connect=None, timeout=3.0):
        self._connect = connect or (lambda host: http.client.HTTPConnection(host, 80, timeout=timeout))
        self._conns = {}
        self._logins = {}
        self._worked = set()  # hosts whose API has answered: never "unsupported" again
        self._lock = threading.Lock()

    def _request(self, host, method, path, body, login, with_body=False):
        headers = {"Authorization": "Basic " + base64.b64encode(f"{login[0]}:{login[1]}".encode()).decode()}
        if body is not None:
            headers["Content-Type"] = "application/json"
        for attempt in (0, 1):  # a kept connection the camera closed: once more on a fresh one
            conn = self._conns.get(host) or self._connect(host)
            self._conns[host] = conn
            try:
                conn.request(method, path, body, headers)
                response = conn.getresponse()
                data = response.read()
                return (response.status, data) if with_body else response.status
            except (OSError, http.client.HTTPException):
                conn.close()
                self._conns.pop(host, None)
                if attempt:
                    raise
        return 0

    def _absent(self, host, error=None) -> dict:
        """No API on this camera — unless it has worked before (then it is only a bad moment)."""
        if host in self._worked:
            return {"state": "failed", "message": "Камера не відповіла. Спробуйте ще раз"}
        if error is not None and not isinstance(error, ConnectionRefusedError):
            # A timeout or a dropped connection says nothing about the firmware.
            return {"state": "failed", "message": "Камера не відповіла. Спробуйте ще раз"}
        return {"state": "unsupported"}

    def _ceiling(self, host, login, changes):
        """The first preset for a camera (it carries rcMode): a compression ceiling under MIN_MAX_QP is raised
        to it. Only a number the camera gave is changed; a firmware without the key is left alone."""
        sections = [k for k, v in changes.items() if isinstance(v, dict) and "rcMode" in v and "maxQp" not in v]
        if not sections:
            return changes
        try:
            status, data = self._request(host, "GET", "/api/v1/config.json", None, login, with_body=True)
            config = json.loads(data) if 200 <= status < 300 else {}
        except (OSError, http.client.HTTPException, ValueError):
            return changes
        out = dict(changes)
        for section in sections:
            held = (config.get(section) or {}).get("maxQp") if isinstance(config, dict) else None
            if isinstance(held, (int, float)) and not isinstance(held, bool) and held < MIN_MAX_QP:
                out[section] = {**changes[section], "maxQp": MIN_MAX_QP}
        return out

    def apply(self, host, credentials, changes) -> dict:
        with self._lock:
            logins = [self._logins[host]] if host in self._logins else []
            logins += [c for c in credentials if c[1] and c not in logins]
            for login in logins:
                try:
                    body = json.dumps(self._ceiling(host, login, changes)).encode()
                    status = self._request(host, "POST", "/api/v1/config", body, login)
                except (OSError, http.client.HTTPException) as error:
                    return self._absent(host, error)
                if status in (401, 403):
                    continue
                if status == 400:
                    self._worked.add(host)
                    return {"state": "failed", "message": "Камера не прийняла це значення"}
                if status in self.NOT_THERE:
                    return self._absent(host)
                if not 200 <= status < 300:
                    return {"state": "failed", "message": "Камера не прийняла зміну"}
                self._logins[host] = login
                self._worked.add(host)
                try:  # a full frame now: not every firmware has it, and it is not needed for success
                    self._request(host, "GET", "/request/idr", None, login)
                except (OSError, http.client.HTTPException):
                    pass
                return {"state": "applied"}
            return self._absent(host)

    def call(self, host, credentials, path) -> dict:
        """One GET to majestic (e.g. /night/on): "applied", "failed" or "unsupported". Never raises."""
        with self._lock:
            logins = [self._logins[host]] if host in self._logins else []
            logins += [c for c in credentials if c[1] and c not in logins]
            for login in logins:
                try:
                    status = self._request(host, "GET", path, None, login)
                except (OSError, http.client.HTTPException) as error:
                    if isinstance(error, ConnectionRefusedError):
                        return {"state": "unsupported"}
                    return {"state": "failed", "message": "Камера не відповіла. Спробуйте ще раз"}
                if status in (401, 403):
                    continue
                if 200 <= status < 300:
                    self._logins[host] = login
                    return {"state": "applied"}
                return {"state": "unsupported" if status == 404 else "failed"}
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
        # «Авто» of each stream of each camera: (camera id, stream) -> AutoRegulator. Kept apart so another
        # camera never starts from this one's state (a drastic drop it never needed).
        self._autos = {}
        self._auto_reason = ""  # the last «Авто» switch and why, for the flight log
        self._store = store
        self._devices = devices
        self._connections = connections
        self._apply = apply  # (host, command lines) -> result dict
        self._run_async = run_async
        self._data = store.load()
        if self._migrate():
            store.save(self._data)
        self._reapplied = set()  # stream ids whose last preset was sent again since the station started
        self._busy = False
        self._message = ""
        self._ok = True
        # Which of the camera's streams the presets window shows: 0 main, 1 second.
        self._channel = 0
        self._stream_name = ""
        # What each stream is set to in the camera, read back by the station: device id -> {video, at}.
        self._now = {}
        self._read_tries = {}  # device id -> when the station last read the stream by itself
        self._auto_read = {}  # device id -> when «Авто» last read the stream back over SSH
        self._sim_regs = {}  # «Польотний екран з симуляцією»: «Авто» of each stream on the simulated link
        self._sim_now = {}  # «Польотний екран з симуляцією»: a stream set by hand, for show only
        self._reserve = 0.0  # the spares' share of the main stream's bitrate wanted now (video_fec)
        self._reserve_sent = {}  # device id -> the share the camera's encoder was last given
        self._done.connect(self._finish)
        if hasattr(devices, "changed"):
            devices.changed.connect(self.changed)
            devices.changed.connect(self._reapply)
        if hasattr(connections, "changed"):
            connections.changed.connect(self._reapply)

    def forget(self, device_id):
        """A camera deleted from the archive: its streams' last choices go (the presets are the station's)."""
        gone = [k for k in self._data if k == device_id or k.startswith(f"{device_id}#")]
        for key in gone:
            self._data.pop(key, None)
            self._reapplied.discard(key)
        if gone:
            self._store.save(self._data)

    # --- the station's presets ---------------------------------------------------
    def _migrate(self) -> bool:
        """Before 2.0.52 every camera had its own presets: the station keeps those of the camera worked with
        most recently (else the active one, else its own ladder); the cameras' own copies are dropped."""
        data, moved = self._data, False
        if not isinstance(data.get(STATION_SLOTS), dict):
            source = self._data.get(self._migration_source() or "") or {}
            slots = source.get("slots") if isinstance(source.get("slots"), dict) else DEFAULTS
            data[STATION_SLOTS] = {k: dict(v) for k, v in slots.items() if k in KEYS and isinstance(v, dict)}
            if not isinstance(data.get(STATION_LIMITS), dict) and isinstance(source.get("autoLimits"), dict):
                data[STATION_LIMITS] = dict(source["autoLimits"])  # the limits of 2.0.39, kept per camera then
            moved = True
        for key, record in list(data.items()):
            if key in STATION_KEYS or not isinstance(record, dict):
                continue
            for old in ("slots", "autoLimits"):
                if old in record:
                    record.pop(old)
                    moved = True
        return moved

    def _migration_source(self) -> str:
        """The camera whose old presets become the station's: the one seen most recently, else the active one."""
        with_slots = {k for k, v in self._data.items() if isinstance(v, dict) and isinstance(v.get("slots"), dict)}
        items = [i for i in (getattr(self._devices, "items", None) or []) if isinstance(i, dict)]
        seen = sorted(
            (i for i in items if i.get("id") in with_slots and int(i.get("lastObservedAt") or 0) > 0),
            key=lambda i: -int(i.get("lastObservedAt") or 0),
        )
        if seen:
            return seen[0]["id"]
        active = self._camera_id()
        return active if active in with_slots else ""

    def _slots_map(self) -> dict:
        """The station's presets (key -> preset). Its own ladder follows the present one (1280×720 since 2.0.38);
        the pilot's presets stay as they are."""
        slots = self._data.get(STATION_SLOTS)
        if not isinstance(slots, dict):
            slots = self._data[STATION_SLOTS] = {k: dict(v) for k, v in DEFAULTS.items()}
        for key, preset in list(slots.items()):
            if isinstance(preset, dict) and preset.get("auto") and key in DEFAULTS:
                slots[key] = dict(DEFAULTS[key])
        return slots

    def _reapply(self):
        """A camera connected: each of its streams gets its last preset again, once per station run (another
        station or a reflash may have changed the camera, the preset itself may have been edited meanwhile).
        Only what differs from what the camera holds is sent; «Авто» starts by itself with the first second."""
        if self.simulating or self._busy:
            return
        camera = self._camera_id()
        if not camera or not self._connections.control_host(camera):
            return
        for channel in (0, 1, USB_CHANNEL):
            device_id = camera if channel == 0 else f"{camera}#video{channel}"
            if device_id in self._reapplied:
                continue
            self._reapplied.add(device_id)
            record = self._data.get(device_id)
            key = record.get("active") if isinstance(record, dict) and not record.get("auto") else ""
            if key and self._on(channel, lambda k=key: self._slot(k)) is not None:
                self._on(channel, lambda k=key: self.apply(k, quiet=True))
                return  # the next stream after this one is done (_finish)

    # --- state -----------------------------------------------------------------
    def _camera_id(self):
        return getattr(self._devices, "activeId", "") or ""

    def _device_id(self):
        """Where this stream's presets are kept: the camera, plus the stream after the first."""
        camera = self._camera_id()
        return camera if not camera or self._channel == 0 else f"{camera}#video{self._channel}"

    def _reg(self):
        """«Авто» of the shown stream of the active camera."""
        key = (self._camera_id(), self._channel)
        reg = self._autos.get(key)
        if reg is None:
            reg = self._autos[key] = AutoRegulator()
        return reg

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
        """One stream's state: its last preset, «Авто» on/off and bitrate (the presets are the station's)."""
        device_id = device_id or self._device_id()
        camera = self._data.get(device_id)
        if not isinstance(camera, dict):
            camera = {"active": "", "bitrateKbps": 0}
        camera.pop("slots", None)  # before 2.0.52 a camera had its own presets
        return camera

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
        preset = self._slots_map().get(key)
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
        if self.auto and not self.simulating and self._reg().kbps:
            return "Авто · " + self._reg().brief()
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
        self._autos[(self._camera_id(), self._channel)] = AutoRegulator()
        self._say(
            "Авто: станція сама регулює бітрейт і кадри цього потоку в межах, які ви задали" if on else "Авто вимкнено",
            True,
        )

    # --- the limits of «Авто», for the stream shown in the presets window ------------------
    @Property("QVariantMap", notify=changed)
    def autoLimits(self):
        return self._limits()

    def _limits(self):
        # Station-wide since 2.0.40 (the same limits for every camera, kept even with no camera picked,
        # as in the simulation); a camera's own record from 2.0.39 moved here (_migrate).
        saved = self._data.get(STATION_LIMITS)
        out = dict(AUTO_LIMIT_DEFAULTS)
        for key, value in (saved or {}).items():
            try:
                out[key] = validate_limit(key, value)
            except (KeyError, ValueError, TypeError):
                pass  # an old limit (the «priority» before 2.0.39) or a bad value
        out["minKbps"] = min(out["minKbps"], out["maxKbps"])
        out["minFps"] = min(out["minFps"], out["maxFps"])
        return out

    @Slot(str, "QVariant", result=bool)
    def setAutoLimit(self, key, value):
        """The limits of «Авто», one set for all the cameras and their streams."""
        try:
            value = validate_limit(key, value)
        except (ValueError, TypeError):
            return False
        limits = {**self._limits(), key: value}
        # A lower limit moved over the upper one takes it along, and the other way round.
        for low, high in (("minKbps", "maxKbps"), ("minFps", "maxFps")):
            if limits[low] > limits[high]:
                if key == low:
                    limits[high] = limits[low]
                else:
                    limits[low] = limits[high]
        self._data[STATION_LIMITS] = limits
        self._store.save(self._data)
        self.changed.emit()
        return True

    @Property("QVariantMap", constant=True)
    def autoRanges(self):
        """The sliders' ends in the «AUTO» section."""
        return {
            "kbps": list(AUTO_KBPS_RANGE),
            "fps": list(AUTO_FPS_RANGE),
            "delayMs": list(AUTO_DELAY_RANGE),
            "reactions": list(REACTIONS),
        }

    @Slot("QVariantMap")
    def observe(self, sample):
        """Once a second in flight: how the link behaves. Each stream in «Авто» is regulated on its own."""
        for channel in (0, 1, USB_CHANNEL):
            self._on(channel, lambda: self._observe(sample))

    def _on(self, channel, action):
        saved = self._channel
        self._channel = channel_of(channel)
        try:
            return action()
        finally:
            self._channel = saved

    def _fps_cap(self):
        """The most frames this stream may get in «Авто»; None: its frames are not changed (the USB device:
        only one of its own modes)."""
        if self._channel == USB_CHANNEL:
            return None
        return MAX_FPS_BY_SIZE.get(self._held_size() or FLIGHT_SIZE, FPS[-1])

    def _kbps_cap(self):
        return USB_MAX_KBPS if self._channel == USB_CHANNEL else AUTO_KBPS_RANGE[1]

    def _observe(self, sample):
        if self.simulating:
            return self._observe_sim(sample)
        if not self._device_id() or not self.auto or self._busy:
            return
        reg = self._reg()
        now = self.cameraNow
        undo = reg.snapshot()
        if reg.kbps is None:
            reg.start(self._limits(), now.get("bitrateKbps"), now.get("fps"), self._fps_cap(), self._kbps_cap())
            self._auto_send(reg, undo)
            return
        step = reg.update(dict(sample), self._clock(), self._limits(), self._fps_cap(), self._kbps_cap())
        if step:
            stream = {0: "основний потік", 1: "другий потік"}.get(self._channel, "USB-камера")
            self._auto_reason = f"{stream}: {'нижче' if step < 0 else 'вище'}, {reg.brief()} — {reg.reason}"
            self._auto_send(reg, undo)

    def _sim_reg(self, channel):
        """«Авто» of a stream in the simulation: starts from the station's «Високий» preset."""
        reg = self._sim_regs.get(channel)
        if reg is None:
            reg = self._sim_regs[channel] = AutoRegulator()
            usb = channel == USB_CHANNEL
            start = DEFAULTS["8"]
            reg.start(
                self._limits(),
                start["bitrateKbps"],
                None if usb else start["fps"],
                None if usb else FPS[-1],
                USB_MAX_KBPS if usb else AUTO_KBPS_RANGE[1],
            )
        return reg

    def _observe_sim(self, sample):
        """The simulation: «Авто» regulates on the simulated link, nothing goes to a camera."""
        channel = self._channel
        if self._sim_keys.get(channel, AUTO_KEY) != AUTO_KEY:
            return
        reg = self._sim_reg(channel)
        usb = channel == USB_CHANNEL
        caps = (None, USB_MAX_KBPS) if usb else (FPS[-1], AUTO_KBPS_RANGE[1])
        if reg.update(dict(sample), self._clock(), self._limits(), *caps):
            self.changed.emit()

    def _auto_send(self, reg, undo=None):
        """What «Авто» decided, into the camera: only what differs from what it holds, the size kept.
        When it does not get there, the regulator goes back to ``undo`` (what the camera still holds), so the
        flight bar never shows a bitrate the camera never got."""
        now = self.cameraNow
        want = {
            "size": now.get("size") or FLIGHT_SIZE,
            "fps": reg.fps or now.get("fps") or 30,
            "bitrateKbps": reg.kbps,
            "gopS": reg.gop,
        }
        changes = api_changes(
            {k: v for k, v in want.items() if k != "size" and (k != "fps" or reg.fps)}, self._channel, now, True
        )
        if self._device_id() not in self._rc_set:
            changes[f"video{self._channel}"]["rcMode"] = "cbr"
        # Over a weak link every request counts: the camera's own answer confirms a step, the full read-back
        # over SSH comes at most every 30 s (and at once after anything went wrong).
        device_id = self._device_id()
        read_back = self._clock() - self._auto_read.get(device_id, -1e9) >= AUTO_READ_BACK_S
        if read_back:
            self._auto_read[device_id] = self._clock()
        controls = ("bitrate", "gopSize") if self._channel == USB_CHANNEL else ("rcMode", "fps", "bitrate", "gopSize")
        lines = commands(want, self._channel, controls)
        if self._channel != USB_CHANNEL:
            lines = [line for line in lines if ".size " not in line]
        started = self._start(
            {"auto": True, "bitrateKbps": reg.kbps, "want": want, "reg": reg, "undo": undo},
            lines + read_commands(self._channel),
            "",
            changes,
            read_back=read_back,
            # Never the SSH way (cli -s + reload of the video service) as a fallback in flight; the USB
            # device has no API, so the SSH way is its only one.
            fallback=self._channel == USB_CHANNEL,
        )
        if not started and undo is not None:
            reg.restore(undo)
        return started

    @Slot(int, result="QVariantMap")
    def autoStateFor(self, channel):
        """For «ЗАРАЗ»: what «Авто» holds for one stream and why («auto» false when the stream is not in it)."""
        if self.simulating:
            c = self.sim_choice(channel)
            reg = self._sim_regs.get(channel_of(channel))
            reason = (reg.reason if reg else "") or "канал добрий"
            return {
                "auto": c["auto"],
                "kbps": c["kbps"],
                "fps": c["fps"],
                "reason": reason,
                "trend": reg.trend if reg else "",
            }

        def state():
            if not self.auto:
                return {"auto": False}
            reg = self._reg()
            return {"auto": True, "kbps": reg.kbps or 0, "fps": reg.fps or 0, "reason": reg.reason, "trend": reg.trend}

        return dict(self._on(channel, state) or {})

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

    def _start(self, what, lines, text="Застосовую в камері…", changes=None, read_back=True, fallback=True):
        """Into the camera: through its HTTP API when ``changes`` are given (then read back over SSH unless
        ``read_back`` is off: the camera's answer confirms it), else — or when the firmware has no such
        API and ``fallback`` allows it — the SSH ``lines``. A camera that did not answer is a failure, never
        a reason for the SSH way (it reloads the video service)."""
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
        if not what.get("reserve") and not what.get("again"):
            self._say(text, True)
        reserve = self._reserve if self._channel == 0 else 0.0
        if self._channel == 0:
            # The spares take part of the main stream's bitrate: the encoder gets the rest (never more in all).
            lines, sent_lines = scaled_lines(lines, reserve)
            sent_api = False
            if changes:
                changes, sent_api = scaled_changes(changes, reserve)
            if sent_lines or sent_api:
                what = {**what, "reserveUsed": reserve}
        api = self._api if changes and self._channel != USB_CHANNEL else None
        read_lines = read_commands(self._channel)
        unscale = self._unscale_read

        def work():
            try:
                if not api:  # no API path here (the USB device): the SSH way is the only one
                    result = self._apply(host, lines)
                else:
                    result = api(host, changes)
                    if result.get("state") == "applied" and not read_back:
                        result = {"state": "applied", "via": "api", "confirmed": True}
                    elif result.get("state") == "applied":
                        read = self._apply(host, read_lines)
                        result = {**(read if read.get("state") == "applied" else {"state": "applied"}), "via": "api"}
                    elif result.get("state") == "unsupported" and fallback:
                        result = self._apply(host, lines)
                    elif result.get("state") == "unsupported":
                        result = {"state": "failed", "message": "Ця прошивка камери не дає змінювати потік на льоту"}
            except Exception:
                result = {"state": "failed", "message": cs.MESSAGES["failed"]}
            if isinstance(result.get("read"), dict):
                result = {**result, "read": unscale(device_id, what, result["read"])}
            self._done.emit(device_id, what, result)

        if self._run_async:
            threading.Thread(target=work, name="video-preset", daemon=True).start()
        else:
            work()
        return True

    def _unscale_read(self, device_id, what, read):
        """What the camera's main stream holds, as the pilot's bitrate (the spares' share given back)."""
        if device_id != self._camera_id() or not read.get("bitrateKbps"):
            return read
        reserve = what.get("reserveUsed", self._reserve_sent.get(device_id, 0.0))
        if not reserve:
            return read
        held = int(read["bitrateKbps"])
        want = what.get("bitrateKbps")
        if want and held == scaled_kbps(want, reserve):
            return {**read, "bitrateKbps": int(want)}
        return {**read, "bitrateKbps": int(round(held / (1.0 - reserve)))}

    # --- the spares' share of the bitrate (video_fec) ----------------------------------------
    @Property(str, notify=changed)
    def fecMode(self):
        """«Захист від втрат» of the main stream now: the active preset's, «auto» in the «Авто» mode."""
        return self._main(self._fec_mode)

    def _fec_mode(self):
        if self.auto:
            return self._limits()["fec"]  # «Авто»: its own choice, kept with its limits
        key = self.activeKey
        preset = self._preset(key) if key else None
        return (preset or {}).get("fec", "auto")

    @Property("QVariantList", constant=True)
    def fecChoices(self):
        return [{"value": m, "label": video_fec.MODE_LABELS[m]} for m in video_fec.MODES]

    def setReserve(self, fraction):
        """Once a second from video_fec: the spares' share of the main stream's bitrate. The encoder is given
        the pilot's bitrate minus it, so the total never grows; a small change is not sent."""
        try:
            fraction = round(max(0.0, min(RESERVE_MAX, float(fraction))), 2)
        except (TypeError, ValueError):
            return
        self._reserve = fraction
        if self.simulating:
            return
        device_id = self._camera_id()
        if not device_id or self._busy:
            return  # tried again with the next second
        if abs(self._reserve_sent.get(device_id, 0.0) - fraction) < RESERVE_STEP and not (
            fraction == 0.0 and self._reserve_sent.get(device_id, 0.0) > 0.0
        ):
            return
        kbps = self._main(lambda: self.cameraNow.get("bitrateKbps") or self.bitrateKbps)
        if not kbps:
            return
        self._main(
            lambda: self._start(
                {"reserve": True, "bitrateKbps": int(kbps)},
                bitrate_commands(int(kbps), 0),
                "",
                {"video0": {"bitrate": int(kbps)}},
                read_back=False,
                fallback=False,
            )
        )

    @Slot(str, result=bool)
    def choose(self, key):
        """A key or a click by the pilot. 1 turns Auto on; any preset key turns it off."""
        if self.simulating:
            self._sim_now.pop(self._channel, None)
            return self.chooseFor(self._channel, key)
        if key == AUTO_KEY:
            self.setAuto(True)
            reg = self._reg()
            now = self.cameraNow
            undo = reg.snapshot()
            reg.start(self._limits(), now.get("bitrateKbps"), now.get("fps"), self._fps_cap(), self._kbps_cap())
            return self._auto_send(reg, undo)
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
    def apply(self, key, quiet=False):
        preset = self._slot(key)
        if preset is None:
            self._say(self._unavailable(key) or MESSAGES["empty"], False)
            return False
        what = {"key": key, "bitrateKbps": preset["bitrateKbps"], "want": preset}
        if quiet:
            what["again"] = True  # sent again on connect: the pilot's messages stay
        return self._start(
            what,
            commands(preset, self._channel, self._usb_controls()) + read_commands(self._channel),
            "" if quiet else "Застосовую в камері…",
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
            return {**video, "at": "приклад", "known": True}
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
            self._say("Налаштування екрана: лише для вигляду, у камеру нічого не записано", True)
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
                self._sim_regs.pop(channel_of(channel), None)  # «Авто» starts afresh
                self.changed.emit()
                return True
            return False
        return bool(self._on(channel, lambda: self.choose(key)))

    # --- «Польотний екран з симуляцією» ---------------------------------------------
    def simulate(self, values):
        if values is None:
            self._sim_keys = {}
            self._sim_regs = {}
        super().simulate(values)

    def sim_choice(self, channel):
        """The simulated preset of one stream; in «Авто» what it holds on the simulated link."""
        channel = channel_of(channel)
        if self._sim_keys.get(channel, AUTO_KEY) == AUTO_KEY:
            reg = self._sim_reg(channel)
            mode = usb_mode(SIM_USB_MODES) if channel == USB_CHANNEL else {"size": FLIGHT_SIZE, "fps": reg.fps}
            return {
                "auto": True,
                "key": "",
                "name": "Авто",
                "kbps": reg.kbps,
                "fps": reg.fps or mode["fps"],
                "size": mode["size"],
            }
        if channel == USB_CHANNEL:
            ladder = {k: p for k, p in ((k, for_usb(v, SIM_USB_MODES)) for k, v in DEFAULTS.items()) if p}
        else:
            ladder = DEFAULTS
        key = self._sim_keys[channel]
        preset = ladder[key]
        return {
            "auto": False,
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
        if result.get("state") == "applied" and "reserveUsed" in what:
            self._reserve_sent[device_id] = what["reserveUsed"]
        if what.get("again"):
            # A preset sent again on connect: what the camera holds is noted, nothing else changes or is said.
            if result.get("state") == "applied" and "read" in result:
                import time as _time

                self._now[device_id] = {"video": dict(result["read"]), "at": _time.strftime("%H:%M:%S")}
            if result.get("via") == "api":
                self._rc_set.add(device_id)
            self.changed.emit()
            self._reapply()  # the camera's next stream
            return
        if what.get("reserve"):
            self.changed.emit()  # quiet: the pilot's own messages stay; a failure is tried again next second
            return
        if result.get("state") != "applied":
            self._auto_read.pop(device_id, None)  # read it back with the next step
            if what.get("auto") and what.get("undo") is not None:
                what["reg"].restore(what["undo"])  # the camera did not get it: show what it still holds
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
        if what.get("auto"):
            if result.get("confirmed") and device_id in self._now:
                # Not read back this time: the camera confirmed what it was sent.
                want = what["want"]
                video = {**self._now[device_id]["video"], "bitrateKbps": want["bitrateKbps"], "gopS": want["gopS"]}
                if not device_id.endswith(f"#video{USB_CHANNEL}"):
                    video["fps"] = want["fps"]
                self._now[device_id] = {**self._now[device_id], "video": video}
            differ = self._differs(what.get("want"), result.get("read"))
            camera = self._camera(device_id)
            camera["bitrateKbps"] = what["bitrateKbps"]
            self._data[device_id] = camera
            self._store.save(self._data)
            self._say("Камера тримає інше: " + differ if differ else "", not differ)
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
        if key not in KEYS:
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
        self._slots_map()[key] = clean
        self._store.save(self._data)
        self._say(f"Слот {key} збережено", True)
        return True

    @Slot(result=bool)
    def rebuildLadder(self):
        """Back to the station's own presets (edited ones are replaced too)."""
        self._data[STATION_SLOTS] = {k: dict(v) for k, v in build_ladder().items()}
        self._store.save(self._data)
        self._say("Стандартні пресети відновлено", True)
        return True

    @Slot(str, result=bool)
    def clearSlot(self, key):
        if key not in KEYS:
            return False
        self._slots_map().pop(key, None)
        for record_id, record in self._data.items():  # no stream of any camera points at it any more
            if record_id not in STATION_KEYS and isinstance(record, dict) and record.get("active") == key:
                record["active"] = ""
        self._store.save(self._data)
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


AUTO_READ_BACK_S = 30
FPS_STEPS = (5, 10, 15, 20, 25, 30, 45, 60, 90, 120)
# How fast «Авто» reacts: bad seconds before a step down and its size, good seconds before a step up and its size.
REACTION_STEPS = {"slow": (4, 0.85, 20, 1.05), "normal": (2, 0.75, 10, 1.10), "fast": (1, 0.65, 5, 1.15)}


class AutoRegulator:
    """«Авто» of one stream: holds the ping to the drone under the pilot's target.

    A bad link (ping over the target, losses or uneven arrival) for a few seconds: the bitrate goes down in
    a step, and once it is at the pilot's lowest, the frames. A good link for a while: back up, the frames
    first, then the bitrate. Full frames come every 0.5 s while packets are lost (the picture heals faster),
    every second otherwise. Never while the video is lost (the cause is elsewhere then)."""

    def __init__(self):
        self.kbps = None
        self.fps = None
        self.gop = 1
        self.reason = ""
        self.trend = ""  # "down", "up" or "" (holding)
        self._bad = 0
        self._good = 0

    @staticmethod
    def _round(kbps):
        return int(round(kbps / 64.0) * 64)

    def snapshot(self) -> dict:
        return dict(vars(self))

    def restore(self, state: dict):
        vars(self).update(state)

    def start(self, limits, kbps, fps, fps_cap, kbps_cap):
        """From what the camera holds, within the limits (the middle when it is not known)."""
        low, high = limits["minKbps"], min(limits["maxKbps"], kbps_cap)
        self.kbps = self._round(min(max(int(kbps or (low + high) / 2), low), high))
        self.fps = (
            None
            if fps_cap is None
            else min(max(int(fps or limits["maxFps"]), limits["minFps"]), limits["maxFps"], fps_cap)
        )
        self.gop = 1
        self.reason, self.trend = "увімкнено", ""
        self._bad = self._good = 0

    def brief(self):
        text = f"{mbps(self.kbps)} Мбіт/с"
        return text + (f" · {self.fps} к/с" if self.fps else "")

    @staticmethod
    def _why_bad(s, target):
        parts = []
        if s.get("latencyMs") is not None and float(s["latencyMs"]) > target:
            parts.append(f"пінг {round(float(s['latencyMs']))} мс")
        if float(s.get("lossPct") or 0) >= 2:
            parts.append(f"втрати {float(s.get('lossPct')):g}%")
        if float(s.get("jitterMs") or 0) >= 30:
            parts.append(f"нерівність {round(float(s.get('jitterMs')))} мс")
        return ", ".join(parts)

    def update(self, s, now, limits, fps_cap, kbps_cap) -> int:
        """One second of the link: -1 stepped down, +1 up, 0 held."""
        if s.get("lost") or self.kbps is None:
            self._bad = self._good = 0
            return 0
        target = limits["maxDelayMs"]
        bad_for, down, good_for, up = REACTION_STEPS.get(limits.get("reaction"), REACTION_STEPS["normal"])
        why = self._why_bad(s, target)
        ping = s.get("latencyMs")
        good = (
            not why
            and float(s.get("lossPct") or 0) < 0.5
            and float(s.get("jitterMs") or 0) < 15
            and (ping is None or float(ping) < target * 0.8)
        )
        self._bad = self._bad + 1 if why else 0
        self._good = self._good + 1 if good else 0
        low, high = limits["minKbps"], min(limits["maxKbps"], kbps_cap)
        fps_low = limits["minFps"]
        fps_high = None if fps_cap is None else min(limits["maxFps"], fps_cap)
        lossy = float(s.get("lossPct") or 0) >= 2
        # The pilot may have moved the limits: keep inside them at once.
        clamped = self._clamp(low, high, fps_low, fps_high)
        if self._bad >= bad_for:
            self._bad = 0
            before = (self.kbps, self.fps, self.gop)
            # Rounding could give the same value back near the lowest limit (128 × 0.75 → 128: «Авто» stuck,
            # never reaching the frames): then at least the 64 kbit/s step below.
            stepped = self._round(self.kbps * down)
            if stepped >= self.kbps:
                stepped = (self.kbps - 1) // 64 * 64
            stepped = max(low, stepped) if self.kbps > low else self.kbps
            if stepped < self.kbps:
                self.kbps = stepped
            elif self.fps and self.fps > fps_low:
                self.fps = max([f for f in FPS_STEPS if f < self.fps and f >= fps_low] or [fps_low])
            if lossy:
                self.gop = 0.5
            self.reason, self.trend = why, "down"
            if (self.kbps, self.fps, self.gop) != before:
                return -1
            self.reason = why + " — уже на найнижчих межах"
            return 1 if clamped else 0
        if self._good >= good_for:
            self._good = 0
            before = (self.kbps, self.fps, self.gop)
            if self.fps and fps_high and self.fps < fps_high:
                self.fps = min([f for f in FPS_STEPS if f > self.fps and f <= fps_high] or [fps_high])
            elif self.kbps < high:
                stepped = self._round(self.kbps * up)
                if stepped <= self.kbps:  # the same rounding trap on the way up
                    stepped = self.kbps // 64 * 64 + 64
                self.kbps = min(high, stepped)
            self.gop = 1
            self.reason, self.trend = "канал добрий", "up"
            if (self.kbps, self.fps, self.gop) != before:
                return 1
            self.reason, self.trend = "канал добрий, на найвищих межах", ""
        return 1 if clamped else 0

    def _clamp(self, low, high, fps_low, fps_high) -> bool:
        before = (self.kbps, self.fps)
        self.kbps = min(max(self.kbps, low), high)
        if self.fps and fps_high:
            self.fps = min(max(self.fps, fps_low), fps_high)
        if (self.kbps, self.fps) != before:
            self.reason, self.trend = "нові межі", ""
            return True
        return False
