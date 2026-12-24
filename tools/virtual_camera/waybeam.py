"""Waybeam, the video encoder of OUR own image (own_firmware; camera.py «uhyliant» mode), as the station uses it.

/etc/waybeam.json is its config, taken at every start (/etc/init.d/S95waybeam restart); it sends the video only by UDP
push to ``outgoing.server`` while ``outgoing.enabled`` is true. Its HTTP API is on the camera itself only
(127.0.0.1:80; the station reaches it through our agent):

GET /api/v1/set?video0.bitrate=3000   applied ({"ok": true, ...}; 409 for a bad value or an unknown key) and, like the
                                      real one, the whole running config saved to /etc/waybeam.json. Live keys
                                      (bitrate, fps, outgoing.server/enabled: the socket is re-pointed) change the
                                      running Waybeam; a key outside its live groups (video0.size, resilience,
                                      codec, audio.* but mute) makes it start itself again (fork+exec): answered
                                      with "reinit_pending": true and counted as a Waybeam start (camera.py
                                      «waybeamStarts»; e2e: the station never causes one it does not need).
GET /api/v1/get?video0.bitrate        {"ok": true, "key": ..., "value": ...}
GET /request/idr                      a full frame now
GET /api/v1/fps/live                  {"ok": true, "data": {"fps": 30}}: the frames really delivered. Like the real
                                      Waybeam, video0.fps keeps what was asked while the stream runs at most the
                                      sensor mode's (console `сенсор 30`; the owner's SSC30KQ: 60 asked, 30 given).
GET /metrics/isp                      the ISP's figures as text; «isp_fps 30» the same delivered frames.
GET /api/v1/intra/status              the intra refresh it runs (video0.resilience at its start: «uhyliant» = the
                                      «balanced» wave of our image 0.2.3+, else off), in Waybeam's numbers. The
                                      clip itself keeps its full frames: only the station's side is exercised.
GET /api/v1/pip?enabled=1&swap=0&size=30&corner=tr   picture-in-picture with a USB camera (our module in Waybeam): state, and
                                      changes (400 for a bad key/value); the USB camera is «plugged in» from the
                                      console (`usb yuyv|mjpg|h264|вимк`). The picture itself is not composed here.
GET /api/v1/picture?brightness=60&nr3d=auto   picture settings (our uh_picture, image 0.2.8+): state, and changes
                                      (0..100 / saturation 0..127 / nr3d, wdr, mono 0|1|on|off; each also auto), kept in
                                      /etc/uhpicture.conf; 400 for a bad value. Nothing is drawn differently here.
GET /api/v1/flicker?hz=off|50|60      anti-flicker (our uh_flicker), kept in /etc/uhflicker.conf (default 50).
GET /api/v1/get|set?isp.shutterMaxUs  the longest exposure in µs (0 = the camera's own).

The encoder never runs below its floor while video0.bitrate keeps the number asked for (Waybeam's VENC_BITRATE_MIN_KBPS):
1000 on an image up to v0.2.10; our image from v0.2.11 lowers it to FLOOR_KBPS and names it in FLOOR_FILE. Console
`кодер відмовляє 1000` = the SigmaStar encoder refuses rates under 1000: our Waybeam runs at 1000 and writes SEEN_FILE.

The file keeps the layout of ``json.dumps(indent=2)`` with two levels («section» → «key: value»), which is what the
``json_cli`` stand-in (rootfs.JSON_CLI) reads and writes.
"""

from __future__ import annotations

import copy
import json
import re
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG = "/etc/waybeam.json"
FLOOR_FILE = "/usr/share/uhyliant/venc-min-kbps"  # our image v0.2.11+ (firmware uh_venc_floor.h)
SEEN_FILE = "/tmp/uhvenc-floor"  # our Waybeam fell back to the old floor: the encoder refused a lower rate
FLOOR_KBPS = 64  # our image's floor
OLD_FLOOR_KBPS = 1000  # Waybeam's own, every image up to v0.2.10
# SigmaStar's /proc/mi_modules (the frames really delivered) as the agent reads them: /proc is the host's inside
# the chroot, so the virtual camera writes them here and the agent's config points there (rootfs.START_STOP).
MI_DIR = "/tmp/.vcam-mi"
UHFPS_FILE = "/tmp/uhfps"  # our Waybeam's frame-rate watcher (image v0.2.15+, uh_fps): «sensor N W kicks K»
START_FLAG = "/tmp/.vcam-waybeam"  # written by the waybeam stand-in at every start: the config is taken again
_SIZE = re.compile(r"\d{3,4}x\d{3,4}")


def default_config() -> dict:
    return {
        # Our image 0.2.13+ (firmware post-build.sh): unconnected UDP (the kernel picks the source address for every
        # packet: a connected socket kept the LAN source after the station pointed the video at the WireGuard tunnel,
        # and the hub dropped it) and a packet whole inside the tunnel (1360 + RTP 12 + UDP/IPv4 28 = 1400 ≤ 1420).
        "outgoing": {"enabled": False, "server": "", "audioPort": 0, "connectedUdp": False, "maxPayloadSize": 1360},
        # Our image 0.2.8+: the microphone's Opus in the video's own stream (audioPort 0; rtsp.AudioStreamer).
        "audio": {"enabled": True, "codec": "opus", "sampleRate": 48000, "channels": 1, "mute": False},
        "video0": {
            "codec": "h265",
            "size": "1280x720",
            "fps": 60,
            "bitrate": 4096,
            "gop_size": 1.0,
            "rc_mode": "cbr",
            # Our image's (firmware post-build.sh: intra refresh «uhyliant», a sharp full frame); Waybeam's own are
            # «off» and −12. The image sets them itself (S01uhforget + waybeam-image.conf), never the station.
            "resilience": "uhyliant",
            "qpDelta": 0,
        },
    }


# Our image's resilience presets with intra refresh: the wave's target in ms (Waybeam's intra_refresh.c).
WAVE_MS = {"uhyliant": 500}


def intra_status(config: dict) -> dict:
    """GET /api/v1/intra/status as Waybeam computes it (rows of 32 px; lines a frame for the mode's target)."""
    video = config.get("video0") or {}
    target_ms = WAVE_MS.get(str(video.get("resilience") or "off"), 0)
    if not target_ms:
        return {"ok": True, "data": {"mode": "off", "active": False, "total_rows": 0, "lines": {"effective": 0}}}
    height = int(str(video.get("size") or "1280x720").split("x")[1])
    fps = int(video.get("fps") or 30)
    rows = (height + 31) // 32
    frames = max(1, (fps * target_ms + 500) // 1000)
    lines = min(rows, max(1, (rows + frames - 1) // frames))
    data = {
        "mode": "balanced",
        "active": True,
        "target_ms": target_ms,
        "total_rows": rows,
        "lines": {"effective": lines},
    }
    return {"ok": True, "data": data}


def dump(config: dict) -> str:
    return json.dumps(config, indent=2) + "\n"


def load(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_config()
    return data if isinstance(data, dict) else default_config()


def target(config: dict):
    """(host, port) Waybeam sends to, or None."""
    outgoing = config.get("outgoing") or {}
    server = str(outgoing.get("server") or "")
    if outgoing.get("enabled") is not True or not server.startswith("udp://"):
        return None
    host, _, port = server[6:].rpartition(":")
    try:
        return (host.strip("[]"), int(port))
    except ValueError:
        return None


def _int(text, low, high):
    value = int(text)
    if not low <= value <= high:
        raise ValueError(text)
    return value


def _gop(text):
    value = float(text)
    if not 0.1 <= value <= 10:
        raise ValueError(text)
    return value


def _size(text):
    if not _SIZE.fullmatch(text):
        raise ValueError(text)
    return text


def _server(text):
    if text and not re.fullmatch(r"udp://(?:[A-Za-z0-9.-]+|\[[0-9a-fA-F:]+\]):\d{1,5}", text):
        raise ValueError(text)
    return text


def _bool(text):
    return {"true": True, "false": False}[str(text).lower()]


def _one_of(*values):
    def check(text):
        if text not in values:
            raise ValueError(text)
        return text

    return check


# What /api/v1/set takes: key → check (raises ValueError for a bad value).
LIVE = {
    "outgoing.server": _server,
    "outgoing.enabled": _bool,
    "video0.bitrate": lambda t: _int(t, 100, 50000),
    "video0.fps": lambda t: _int(t, 1, 120),
    "video0.gop_size": _gop,
    "video0.size": _size,
    # The SSC30KQ's driver takes CBR QP only in [12, 48] (0 = its default): Waybeam answers an error for 51.
    "video0.max_qp": lambda t: _int(t, 0, 48),
    "video0.min_qp": lambda t: _int(t, 0, 51),
    "isp.shutter_max_us": lambda t: _int(t, 0, 1000000),
    "audio.mute": _bool,
    "video0.resilience": _one_of("off", "uhyliant", "balanced", "low_latency"),
    "video0.codec": _one_of("h264", "h265"),
    "audio.enabled": _bool,
}
# Not in Waybeam's live groups: a /api/v1/set of any of them (even with the same value) restarts Waybeam
# (venc_api_request_reinit, «Reinit requested: cold restart via fork+exec»).
RESTART = {"video0.size", "video0.resilience", "video0.codec", "audio.enabled"}
# Waybeam's camelCase spellings of the same keys (its canonicalize_field_key).
ALIASES = {"isp.shutterMaxUs": "isp.shutter_max_us"}
# A key Waybeam knows but the file may not have: its built-in value.
BUILT_IN = {"isp.shutter_max_us": 0}


class Encoder:
    """What Waybeam runs with: taken from the file at its start, changed by the API (and saved, as the real one)."""

    def __init__(
        self,
        path: Path,
        sensor_fps=lambda: 0,
        floor_file: Path | None = None,
        seen_file: Path | None = None,
        start_flag: Path | None = None,
        mi_dir: Path | None = None,
        uhfps_file: Path | None = None,
    ):
        self.path = Path(path)
        self.mi_dir, self.uhfps_file = mi_dir, uhfps_file  # MI_DIR / UHFPS_FILE inside the camera
        # Console `сенсор повільно 5`: the sensor gives this many frames whatever is set (real SSC30KQ 2026-12-10: 5
        # after a watchdog reboot while Waybeam's API said 30); the watcher keeps trying (kicks), in vain here.
        self.sensor_slow = 0
        self.kicks = 0
        self._kick_at = 0.0
        self.start_flag = start_flag  # START_FLAG inside the camera: touched when Waybeam starts itself again
        self._lock = threading.Lock()
        self.live = load(self.path)
        self.sensor_fps = sensor_fps  # the sensor mode's most frames (0: no limit), the camera's (console `сенсор`)
        self.floor_file, self.seen_file = floor_file, seen_file  # FLOOR_FILE / SEEN_FILE inside the camera
        self.refuse_below = 0  # console `кодер відмовляє N`: the SigmaStar encoder takes no rate under N

    def floor(self) -> int:
        """The lowest bitrate this Waybeam encodes: the image's (FLOOR_FILE, else 1000), raised by a refusal."""

        def number(path):
            try:
                return int(Path(path).read_text().strip())
            except (OSError, TypeError, ValueError):
                return 0

        floor = number(self.floor_file) if self.floor_file else 0
        floor = floor if 64 <= floor <= OLD_FLOOR_KBPS else OLD_FLOOR_KBPS
        seen = number(self.seen_file) if self.seen_file else 0
        return max(floor, seen) if seen <= OLD_FLOOR_KBPS else floor

    def running_kbps(self) -> int:
        """What the encoder really sends at: video0.bitrate, never under the floor."""
        with self._lock:
            kbps = int((self.live.get("video0") or {}).get("bitrate") or 0)
        return max(kbps, self.floor())

    def live_fps(self) -> int:
        """The frames a second really delivered: video0.fps clamped to the sensor mode's most (Waybeam's apply_fps)."""
        with self._lock:
            fps = int((self.live.get("video0") or {}).get("fps") or 30)
        top = int(self.sensor_fps() or 0)
        return min(fps, top) if top > 0 else fps

    def delivered(self) -> tuple[float, int]:
        """(the encoder's frames a second, the sensor's): what SigmaStar's /proc says, not Waybeam's API."""
        if self.sensor_slow:
            return float(self.sensor_slow), self.sensor_slow
        fps = self.live_fps()
        top = int(self.sensor_fps() or 0)
        return float(fps), top or max(fps, 30)  # our image starts the sensor at its mode's most

    def publish_fps(self):
        """The mi_venc0 / mi_sensor0 lines and the watcher's status, as on the camera (written about once a second)."""
        if not self.mi_dir:
            return
        venc, sensor = self.delivered()
        want = int(self.sensor_fps() or 0) or max(self.live_fps(), 30)
        if self.sensor_slow and time.monotonic() - self._kick_at >= 5:
            self._kick_at = time.monotonic()
            self.kicks += 1
        files = {
            self.mi_dir / "mi_venc" / "mi_venc0": "  ChnId  Width Height  CODEC\n      0   1280    720   H265\n"
            f"  ChnId  State  Fps_1s  kbps  Fps10s\n      0      1    {venc:.2f}  {self.running_kbps()}    {venc:.2f}\n",
            self.mi_dir
            / "mi_sensor"
            / "mi_sensor0": f"  PadId  bEnable  fps  ResCnt\n      0        1    {sensor}       5\n",
        }
        if self.uhfps_file:
            files[self.uhfps_file] = (
                f"sensor {sensor} {want} kicks {self.kicks} venc {round(venc)} ir 2 {round(venc)}\n"
            )
        for path, text in files.items():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                part = path.with_name(path.name + ".part")
                part.write_text(text, encoding="utf-8", newline="\n")
                part.replace(path)
            except OSError:
                pass

    def reload(self):
        with self._lock:
            self.live = load(self.path)

    def set(self, key: str, text: str) -> tuple[int, dict]:
        """One key of /api/v1/set (see apply for several)."""
        return self.apply([(key, text)])

    def apply(self, pairs) -> tuple[int, dict]:
        """/api/v1/set with one or more keys: all checked first (a bad one changes nothing), applied, the whole
        running config saved to the file (the real Waybeam's venc_api_save_config_to_disk); a key outside the live
        groups = Waybeam starts itself again (the file is taken again at that start)."""
        checked = []
        for key, text in pairs:
            key = ALIASES.get(key, key)
            check = LIVE.get(key)
            if check is None:
                return 409, {"ok": False, "error": f"unknown key {key}"}
            try:
                checked.append((key, check(text)))
            except (TypeError, ValueError, KeyError):
                return 409, {"ok": False, "error": f"bad value for {key}"}
        with self._lock:
            for key, value in checked:
                section, name = key.split(".", 1)
                self.live.setdefault(section, {})[name] = value
            try:
                self.path.write_text(dump(self.live), encoding="utf-8")
            except OSError:
                pass
        for key, value in checked:
            if key == "video0.bitrate" and value < self.refuse_below and value < OLD_FLOOR_KBPS and self.seen_file:
                # Our Waybeam: the encoder refused it, so it runs at the old floor and says so before it answers.
                Path(self.seen_file).write_text(f"{OLD_FLOOR_KBPS}\n")
        restart = any(key in RESTART for key, _ in checked)
        if restart and self.start_flag:
            Path(self.start_flag).write_text("reinit\n")  # camera.py's watcher: a Waybeam start (reload, counted)
        key, value = checked[-1]
        answer = {"ok": True, "key": key, "value": value}
        if restart:
            answer["data"] = {"reinit_pending": True}
        return 200, answer

    def get(self, key: str) -> tuple[int, dict]:
        key = ALIASES.get(key, key)
        section, _, name = key.partition(".")
        with self._lock:
            values = self.live.get(section)
            if key in BUILT_IN and (not isinstance(values, dict) or name not in values):
                return 200, {
                    "ok": True,
                    "key": key,
                    "value": BUILT_IN[key],
                    "data": {"field": key, "value": BUILT_IN[key]},
                }
            if not name or not isinstance(values, dict) or name not in values:
                return 404, {"ok": False, "error": f"unknown key {key}"}
            return 200, {"ok": True, "key": key, "value": values[name], "data": {"field": key, "value": values[name]}}

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.live)

    def target(self):
        with self._lock:
            return target(self.live)

    def send_settings(self) -> tuple[bool, int]:
        """(connected UDP, the largest RTP payload) Waybeam sends the video with: outgoing.connectedUdp (taken at its
        start; Waybeam's default true) and outgoing.maxPayloadSize (its default 1400)."""
        with self._lock:
            outgoing = self.live.get("outgoing") or {}
            payload = outgoing.get("maxPayloadSize", 1400)
            return outgoing.get("connectedUdp", True) is not False, int(payload) if isinstance(payload, int) else 1400

    def audio_on(self) -> bool:
        """Waybeam sends the microphone's sound beside the video (audio.enabled, not muted, the video's own port)."""
        with self._lock:
            audio = self.live.get("audio") or {}
            port = (self.live.get("outgoing") or {}).get("audioPort", 0)
            return audio.get("enabled") is True and audio.get("mute") is not True and not port


PIP_CONFIG = "/etc/uhpip.conf"
PIP_USB = {
    "yuyv": {
        "name": "USB 2.0 Video Capture",
        "format": "YUYV",
        "width": 720,
        "height": 576,
        "fps": 25,
        "ok": True,
        "kind": "grabber",
        "id": "534d:2109",
        "why": "",
    },
    # The owner's own capture card: it calls itself only «USB Video» (its name and sizes tell nobody that it is a card).
    "card": {
        "name": "USB Video",
        "format": "YUYV",
        "width": 720,
        "height": 576,
        "fps": 25,
        "ok": True,
        "kind": "grabber",
        "id": "534d:0021",
        "why": "",
    },
    # The owner's thermal camera (2026-12-22): MJPG 640x512 at 50 fps and nothing else, decoded on the camera's CPU.
    "mjpg": {
        "name": "ircam-composite",
        "format": "MJPG",
        "width": 640,
        "height": 512,
        "fps": 50,
        "ok": True,
        "kind": "thermal",
        "id": "32c9:2004",
        "why": "",
        "offers": "MJPG 640x512@50",
    },
    # A device we cannot take.
    "h264": {
        "name": "HD Webcam",
        "format": "H264",
        "width": 1280,
        "height": 720,
        "fps": 30,
        "ok": False,
        "kind": "camera",
        "id": "046d:0825",
        "why": "h264",
        "offers": "H264 1280x720@30",
    },
}
# What the camera's CPU leaves for decoding an MJPG camera 2 (uh_mjpeg_gov): (pictures a second, what holds them).
# Slowed, never paused, for the processor and the link (owner 2026-12-24); only an overheated chip stops it.
MJPG_LOAD = {"": (25, ""), "busy": (13, "cpu"), "full": (5, "cpu"), "hot": (0, "heat")}
MJPG_LOAD_2150 = {**MJPG_LOAD, "full": (0, "cpu")}
PIP_CRAWL = (5, 64)  # frames/s and kbit/s at the link's level 0 (UH_USB_CRAWL_*)
PIP_PRESETS = ("auto", "min", "bal", "max")
PIP_PRESET_KBPS = {"auto": 400, "min": 150, "bal": 400, "max": 1000}


PIP_CORNERS = ("tl", "tr", "bl", "br")


class Pip:
    """The camera's picture-in-picture module (uh_pip.c), as the station sees it through the agent: the same
    answers, settings kept in /etc/uhpip.conf (default: on, not swapped, 30 %, top-right; corner: Uhiles 2.1.30+)."""

    def __init__(self, path: Path, usb=lambda: "", load=lambda: "", old=False):
        self.path = Path(path)
        self.usb = usb  # → "" or a key of PIP_USB: what is plugged into the camera's USB now
        self.load = load  # → a key of MJPG_LOAD: how busy the camera is now
        self.old = old  # Uhiles up to 2.1.50: a weak link and a busy processor pause camera 2, no «slow»
        self._lock = threading.Lock()
        self.settings = {"enabled": True, "swap": False, "size": 30, "corner": "tr", "preset": "auto", "dev": ""}
        # Not kept (uh_pip_core.c): the station asks for its own stream every time; the agent's link level; the port;
        # held while the station's window of camera 2 is closed.
        self.live = {"stream": False, "level": 3, "pdelta": 1, "hold": False, "cap": 0}
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                if key in ("enabled", "swap"):
                    self.settings[key] = value.strip() == "1"
                elif key == "size" and value.strip().isdigit():
                    self.settings["size"] = max(15, min(50, int(value)))
                elif key == "corner" and value.strip() in PIP_CORNERS:
                    self.settings["corner"] = value.strip()
                elif key == "preset" and value.strip() in PIP_PRESETS:
                    self.settings["preset"] = value.strip()
                elif key == "dev":
                    self.settings["dev"] = value.strip()
        except OSError:
            pass

    def _save(self):
        s = self.settings
        text = (
            f"enabled={int(s['enabled'])}\nswap={int(s['swap'])}\nsize={s['size']}\ncorner={s['corner']}\n"
            f"preset={s['preset']}\ndev={s['dev']}\n"
        )
        self.path.write_text(text, encoding="utf-8")

    def apply(self, query: str) -> tuple[int, dict]:
        with self._lock:
            new = dict(self.settings)
            live = dict(self.live)
            if "level=" in query:
                live["cap"] = 0  # a level without a cap: an agent that knows none
            for key, value in urllib.parse.parse_qsl(query, keep_blank_values=True):
                if key == "cap" and not self.old and value.isdigit() and (value == "0" or 64 <= int(value) <= 20000):
                    live["cap"] = int(value)
                    continue
                if key == "stream" and value in ("0", "1"):
                    live["stream"] = value == "1"
                    continue
                if key == "hold" and value in ("0", "1"):
                    live["hold"] = value == "1"
                    continue
                if key == "level" and value.isdigit() and 0 <= int(value) <= 3:
                    live["level"] = int(value)
                    continue
                if key == "pdelta" and value.lstrip("-").isdigit() and int(value) != 0 and abs(int(value)) <= 1000:
                    live["pdelta"] = int(value)
                    continue
                if key == "preset" and value in PIP_PRESETS:
                    new["preset"] = value
                    continue
                if key == "dev" and (value == "" or len(value) == 9):
                    new["dev"] = value
                    continue
                if key == "enabled" and value in ("0", "1", "true", "false", "on", "off"):
                    new["enabled"] = value in ("1", "true", "on")
                elif key == "swap" and value in ("0", "1", "true", "false", "on", "off", "toggle"):
                    new["swap"] = (not new["swap"]) if value == "toggle" else value in ("1", "true", "on")
                elif key == "size" and value.isdigit() and 15 <= int(value) <= 50:
                    new["size"] = int(value)
                elif key == "corner" and value in PIP_CORNERS:
                    new["corner"] = value
                else:
                    return 400, {"ok": False, "error": f"bad {key}"}
            self.live = live
            if new != self.settings:
                self.settings = new
                self._save()
        return 200, self.status()

    def _mjpg(self) -> dict:
        """What the camera says about decoding an MJPG camera 2 ({} = another one)."""
        if self.usb() != "mjpg":
            return {}
        fps, why = (MJPG_LOAD_2150 if self.old else MJPG_LOAD)[self.load()]
        return {"half": False, "fps": fps, "ms": 9.1, "bad": 0, "why": why}

    def stream_step(self) -> int:
        """The port step the USB camera's own stream goes to now (0: not sent: off, not asked, overheated)."""
        usb = PIP_USB.get(self.usb())
        with self._lock:
            s, live = dict(self.settings), dict(self.live)
        sending = bool(usb and usb["ok"] and s["enabled"] and live["stream"] and (live["level"] > 0 or not self.old))
        sending = sending and not live["hold"] and self._mjpg().get("fps") != 0
        return live["pdelta"] if sending else 0

    def status(self) -> dict:
        kind = self.usb()
        usb = PIP_USB.get(kind)
        with self._lock:
            s = dict(self.settings)
        with self._lock:
            live = dict(self.live)
        stream_on = bool(usb and usb["ok"] and s["enabled"] and live["stream"] and not live["hold"])
        active = bool(usb and usb["ok"] and s["enabled"]) and not live["stream"]
        error = "no-usb" if not usb else ("format" if not usb["ok"] else "")
        kbps = PIP_PRESET_KBPS[s["preset"]] // (2 if live["level"] == 2 else 1)
        if live["cap"] and s["preset"] == "auto":  # the agent's share of the channel (Uhiles after 2.1.51)
            kbps = min(kbps, live["cap"])
        mjpg = self._mjpg()
        crawl = (live["level"] == 0 or kbps <= PIP_CRAWL[1]) and not self.old
        paused = (live["level"] == 0 and self.old) or mjpg.get("fps") == 0
        fps = min(10 if live["level"] == 1 else 25, mjpg.get("fps", 25))
        if crawl:
            fps, kbps = min(fps, PIP_CRAWL[0]), PIP_CRAWL[1]
        extra = {"mjpg": mjpg} if mjpg else {}
        if not self.old:
            extra["cap"], extra["full"] = live["cap"], PIP_PRESET_KBPS[s["preset"]] if usb and usb["ok"] else 0
            extra["slow"] = "heat" if mjpg.get("why") == "heat" else "link" if crawl else mjpg.get("why", "")
        if usb and usb.get("offers"):
            extra["offers"] = {usb["id"]: usb["offers"]}
        return {
            "ok": True,
            **s,
            "usb": {
                "present": bool(usb),
                "supported": bool(usb and usb["ok"]),
                **{
                    k: (usb or {}).get(k, "" if k in ("name", "format") else 0)
                    for k in ("name", "format", "width", "height", "fps", "kind", "id")
                },
            },
            "active": active,
            "fps": (10.0 if s["swap"] else 15.0) if active else 0.0,
            "error": error,
            "stream": {
                "wanted": live["stream"],
                "on": stream_on,
                "pt": 99,
                "kbps": kbps if stream_on else 0,
                "fps": float(fps) if stream_on and not paused else 0.0,
                "kbpsReal": float(kbps) if stream_on and not paused else 0.0,
                "errors": 0,
                "error": "",
                "w": usb["width"] if stream_on else 0,
                "h": usb["height"] if stream_on else 0,
                "fpsSet": fps,
                "paused": stream_on and paused,
                "pdelta": live["pdelta"],
            },
            "preset": s["preset"],
            "dev": s["dev"],
            "level": live["level"],
            "hold": live["hold"],
            "devices": [
                {
                    "id": usb["id"],
                    "name": usb["name"],
                    "kind": usb["kind"],
                    "ok": usb["ok"],
                    "why": usb["why"],
                    "fmt": usb["format"],
                    "w": usb["width"],
                    "h": usb["height"],
                    "fps": usb["fps"],
                }
            ]
            if usb
            else [],
            **extra,
        }


ZONE_CONFIG = "/etc/uhzone.conf"
ZONE_FRAME = (1280, 720)  # the main picture Waybeam encodes
ZONE_INPUT = (2592, 1458)  # the IMX335's 16:9 field the camera crops the zone from (VPE input)
ZONE_PLACES = ("tr", "tl", "br", "bl")
ZONE_LIMITS = {"size": (20, 50), "zoom": (20, 60), "wx": (0, 1000), "wy": (0, 1000), "roi": (-12, 0)}
ZONE_UDP = ("127.0.0.1", 5771)  # uh_zone's fast path: the agent's type 6, one query text per datagram
ZONE_LOG = 600  # targets remembered with their arrival time (the e2e measures the rate and the lag)


def zone_corner(wx: int, wy: int, size: int) -> str:
    """An older conf's dragged place → the corner its middle is nearest to (uh_zone_core.c uh_zone_nearest_corner)."""
    half = max(20, min(50, size)) * 5
    return ("t" if wy + half < 500 else "b") + ("l" if wx + half < 500 else "r")


def zone_fit(s: dict) -> dict:
    """Into Uhiles 0.2.17's ranges (owner 2026-12-10: size 20–50 %, ×2–×6, corners only): clamped, free → a corner."""
    s = dict(s)
    for key, (lo, hi) in ZONE_LIMITS.items():
        s[key] = max(lo, min(hi, int(s[key])))
    if s["place"] not in ZONE_PLACES:
        s["place"] = zone_corner(s["wx"], s["wy"], s["size"])
    return s


class Zone:
    """Our zone module (uh_zone.c, image v0.2.14+) as the station sees it through the agent: the same keys and
        answers, settings in /etc/uhzone.conf (the target is never saved), the window in the pilot's corner as Uhiles 0.2.17
        does (flush against the frame's edges, never moved aside by itself; size 20–50 %, ×2–×6: an older value clamped,
        an older dragged place → the nearest corner). The USB picture wins: swapped,
        it takes the camera's second scaler («usb-swap»); console `зона відмова <код>` makes it refuse with any reason.
    The capture's ROI place (Uhiles 2.1.29+, owner 2026-12-16): ``pt=1&x&y`` = the encoder gives that place more bits (a
    fixed point, or the station's tracker leading), ``pt=0`` / ``off=1`` = none; the window stays off."""

    def __init__(self, path: Path, pip=None):
        self.path = Path(path)
        self.pip = pip  # Pip: the USB picture, which has priority
        self._lock = threading.Lock()
        self.settings = {
            "enabled": False,
            "swap": False,
            "size": 30,
            "zoom": 40,
            "place": "br",
            "wx": 0,
            "wy": 0,
            "roi": 0,  # Uhiles 2.1.31+: none (the ROI made the picture worse, uh_zone_core.h)
        }
        self.target = None  # (x, y, vx, vy) in 0..10000 of the main picture
        self.point = None  # (x, y): the capture's ROI place (pt=1)
        self.targets = 0  # targets taken since the start (the e2e counts them)
        self.arrivals: list = []  # [wall-clock time, "udp" | "http", x, y] of the newest ZONE_LOG targets
        self.fail = ""  # console: the reason it refuses now
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                value = value.strip()
                if key in ("enabled", "swap"):
                    self.settings[key] = value == "1"
                elif key == "place" and value in ZONE_PLACES + ("free",):
                    self.settings["place"] = value
                elif key in ("size", "zoom", "wx", "wy", "roi") and value.lstrip("-").isdigit():
                    self.settings[key] = int(value)
        except OSError:
            pass
        self.settings = zone_fit(self.settings)

    def _save(self):
        s = self.settings
        text = "".join(f"{k}={int(v) if isinstance(v, bool) else v}\n" for k, v in s.items())
        self.path.write_text(text, encoding="utf-8")

    def log(self) -> list:
        with self._lock:
            return list(self.arrivals)

    def apply(self, query: str, via: str = "http") -> tuple[int, dict]:
        at = time.time()
        with self._lock:
            new = dict(self.settings)
            target = list(self.target) if self.target else [5000, 5000, 0, 0]
            aimed = forget = False
            point = None  # pt: 1 set, 0 cleared
            for key, value in urllib.parse.parse_qsl(query, keep_blank_values=True):
                number = value.lstrip("-").isdigit()
                if key == "enabled" and value in ("0", "1"):
                    new["enabled"] = value == "1"
                elif key == "swap" and value in ("0", "1", "toggle"):
                    new["swap"] = (not new["swap"]) if value == "toggle" else value == "1"
                elif key in ZONE_LIMITS and number:
                    new[key] = int(value)  # clamped below, as uh_zone_core.c
                elif key == "place" and value in ZONE_PLACES + ("free",):
                    new["place"] = value
                elif key in ("x", "y") and value.isdigit() and int(value) <= 10000:
                    target[0 if key == "x" else 1] = int(value)
                    aimed = True
                elif key in ("vx", "vy") and number and abs(int(value)) <= 40000:
                    target[2 if key == "vx" else 3] = int(value)
                    aimed = True
                elif key == "off" and value == "1":
                    forget = True
                elif key == "pt" and value in ("0", "1"):
                    point = value == "1"
                else:
                    return 400, {"ok": False, "error": f"bad {key}"}
            new = zone_fit(new)
            if new != self.settings:
                self.settings = new
                self._save()
            if forget or point is False:
                self.point = None
            if point:
                self.point = (target[0], target[1])
            elif forget:
                self.target = None
            elif aimed:
                self.target = tuple(target)
                self.targets += 1
                self.arrivals = (self.arrivals + [[at, via, target[0], target[1]]])[-ZONE_LOG:]
        return 200, self.status()

    def _usb(self) -> dict:
        st = self.pip.status() if self.pip is not None else {}
        return {"active": bool(st.get("active")), "swap": bool(st.get("swap"))}

    def status(self) -> dict:
        fw, fh = ZONE_FRAME
        iw, ih = ZONE_INPUT
        with self._lock:
            s = dict(self.settings)
            target = self.target
            point = self.point
            fail = self.fail
        usb = self._usb()
        error = ""
        if s["enabled"]:
            if fail:
                error = fail
            elif usb["active"] and usb["swap"]:
                error = "usb-swap"
            elif target is None:
                error = "no-target"
        active = bool(s["enabled"] and not error)
        ww = fw * s["size"] // 100 // 16 * 16
        wh = ww * fh // fw // 2 * 2
        xmax, ymax = fw - ww, fh - wh
        corners = {
            "tl": (0, 0),
            "tr": (xmax // 16 * 16, 0),
            "bl": (0, ymax // 2 * 2),
            "br": (xmax // 16 * 16, ymax // 2 * 2),
        }
        spot = corners[s["place"]]
        native = iw * 10 // ww if ww else 0
        zoom_now = min(s["zoom"], iw * 10 // fw) if s["swap"] else s["zoom"]
        crop = [0, 0, 0, 0]
        if target is not None:
            cw, ch = iw * 10 // zoom_now // 2 * 2, ih * 10 // zoom_now // 2 * 2
            cx = min(max(target[0] * iw // 10000 - cw // 2, 0), iw - cw)
            cy = min(max(target[1] * ih // 10000 - ch // 2, 0), ih - ch)
            crop = [cx // 2 * 2, cy // 2 * 2, cw, ch]
        return {
            "ok": True,
            **s,
            "active": active,
            "target": target is not None,
            "usb": bool(usb["active"] and not usb["swap"]),
            "fps": 30.0 if active else 0.0,
            "cpu": 6.5 if active else 0.0,
            "win": [spot[0], spot[1], ww, wh] if active else [0, 0, 0, 0],
            "frame": [fw, fh],
            "in": [iw, ih],
            "native": native,
            "zoomNow": zoom_now,
            "crop": crop,
            "fmt": "rgb565",
            "roiOn": active and bool(s["roi"]),  # the window's only: the capture never asks for an ROI
            "pt": list(point) if point is not None else None,
            "error": error,
        }


PICTURE_CONFIG = "/etc/uhpicture.conf"
FLICKER_CONFIG = "/etc/uhflicker.conf"
PICTURE_LEVELS = {"brightness": 100, "contrast": 100, "saturation": 127}
PICTURE_SWITCHES = ("nr3d", "wdr", "mono")  # mono: night mode's colour-to-grey (image v0.2.13+)


class Picture:
    """Our picture module (uh_picture.c) and anti-flicker (uh_flicker.c) as the station sees them through the agent:
    the same answers, kept in /etc/uhpicture.conf and /etc/uhflicker.conf. The sensor bin's own: brightness/contrast
    50, saturation 32, 3DNR on, WDR off, colour (all «auto» until set)."""

    BIN = {"brightness": 50, "contrast": 50, "saturation": 32, "nr3d": 1, "wdr": 0, "mono": 0}

    def __init__(self, path: Path, flicker_path: Path):
        self.path = Path(path)
        self.flicker_path = Path(flicker_path)
        self._lock = threading.Lock()
        self.want: dict[str, int] = {}  # only what is not auto
        self.hz = "50"
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                parsed = self._parse(key, value.strip())
                if parsed not in (None, "auto"):
                    self.want[key] = parsed
        except OSError:
            pass
        try:
            hz = self.flicker_path.read_text(encoding="utf-8").strip().partition("=")[2]
            if hz in ("off", "50", "60"):
                self.hz = hz
        except OSError:
            pass

    @staticmethod
    def _parse(key, value):
        if value == "auto":
            return "auto"
        if key in PICTURE_SWITCHES:
            return {"on": 1, "off": 0, "1": 1, "0": 0}.get(value)
        if key in PICTURE_LEVELS and value.isdigit() and int(value) <= PICTURE_LEVELS[key]:
            return int(value)
        return None

    def apply(self, query: str) -> tuple[int, dict]:
        with self._lock:
            new = dict(self.want)
            for key, value in urllib.parse.parse_qsl(query, keep_blank_values=True):
                if key not in PICTURE_LEVELS and key not in PICTURE_SWITCHES:
                    continue  # never mirror/flip: unknown keys change nothing
                parsed = self._parse(key, value)
                if parsed is None:
                    return 400, {"ok": False, "error": f"{key}: auto or 0..{PICTURE_LEVELS.get(key, 1)}"}
                if parsed == "auto":
                    new.pop(key, None)
                else:
                    new[key] = parsed
            if new != self.want:
                self.want = new
                text = "".join(f"{k}={v}\n" for k, v in new.items())
                self.path.write_text(text, encoding="utf-8")
        return 200, self.status()

    def status(self) -> dict:
        with self._lock:
            want = dict(self.want)
        st: dict = {"ok": True}
        for key, top in PICTURE_LEVELS.items():
            st[key] = {"v": want.get(key, self.BIN[key]), "max": top, "auto": key not in want}
        for key in PICTURE_SWITCHES:
            st[key] = {"on": bool(want.get(key, self.BIN[key])), "auto": key not in want}
        return st

    def flicker(self, query: str) -> tuple[int, dict]:
        args = dict(urllib.parse.parse_qsl(query, keep_blank_values=True))
        if "hz" in args:
            if args["hz"] not in ("off", "0", "50", "60"):
                return 400, {"ok": False, "error": "hz must be off, 50 or 60"}
            with self._lock:
                hz = "off" if args["hz"] == "0" else args["hz"]
                if hz != self.hz:
                    self.hz = hz
                    self.flicker_path.write_text(f"hz={hz}\n", encoding="utf-8")
        return 200, {"ok": True, "hz": self.hz, "applied": self.hz}


def handler(camera):
    class Waybeam(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "waybeam/virtual"

        def log_message(self, *args):
            pass

        def _send(self, status, data: dict):
            body = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path, _, query = self.path.partition("?")
            camera.note_http(self.command, self.path)
            encoder = camera.encoder
            if path == "/request/idr":
                camera.request_idr()
                return self._send(200, {"ok": True})
            if path == "/api/v1/set":
                pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
                if not pairs:
                    return self._send(409, {"ok": False, "error": "nothing to set"})
                return self._send(*encoder.apply(pairs))
            if path == "/api/v1/fps/live":
                return self._send(200, {"ok": True, "data": {"fps": encoder.live_fps()}})
            if path == "/metrics/isp":
                body = f"# TYPE isp_fps gauge\nisp_fps {encoder.live_fps()}\n".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; version=0.0.4")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return None
            if path == "/api/v1/intra/status":
                return self._send(200, intra_status(encoder.snapshot()))
            if path == "/api/v1/pip" and camera.pip is not None:
                return self._send(*camera.pip.apply(query))
            if path == "/api/v1/zone" and getattr(camera, "zone", None) is not None:
                return self._send(*camera.zone.apply(query))
            if path == "/api/v1/picture" and camera.picture is not None:
                return self._send(*camera.picture.apply(query))
            if path == "/api/v1/flicker" and camera.picture is not None:
                return self._send(*camera.picture.flicker(query))
            if path == "/api/v1/get":
                return self._send(*encoder.get(urllib.parse.unquote(query.split("=", 1)[0])))
            return self._send(404, {"ok": False, "error": "not found"})

    return Waybeam


class ZoneUdp:
    """uh_zone.c's UDP thread: the agent's type 6 passed on as the same query text, one per datagram, from the camera
    itself only (127.0.0.1:5771). A port already taken (a second virtual camera on this PC) = none, as on an image
    without it: the station then keeps the bridge."""

    def __init__(self, zone: Zone, addr=ZONE_UDP):
        self.zone = zone
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(addr)
        except OSError:
            self.sock.close()
            self.sock = None
            return
        self.sock.settimeout(0.2)
        self._stop = threading.Event()
        threading.Thread(target=self._run, name="uh-zone-udp", daemon=True).start()

    def _run(self):
        while not self._stop.is_set():
            try:
                data, peer = self.sock.recvfrom(200)
            except socket.timeout:
                continue
            except OSError:
                return
            if peer[0] != "127.0.0.1":
                continue
            self.zone.apply(data.decode("ascii", "replace").strip(), via="udp")

    def close(self):
        if self.sock is not None:
            self._stop.set()
            self.sock.close()


def serve(camera, host="127.0.0.1", port=80) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), handler(camera))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="waybeam-http", daemon=True).start()
    return server
