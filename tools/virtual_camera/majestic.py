"""majestic's settings (/etc/majestic.yaml) and its web API on port 80, as the station uses them.

GET  /api/v1/config.json   every setting (what the station reads, also to recognise an OpenIPC camera)
POST /api/v1/config        {"video0": {"bitrate": 4096, ...}}: applied at once and saved (400 for a bad value)
GET  /request/idr          a full frame now
GET  /night/on|off|toggle  night mode
GET  /metrics              Prometheus text, no login (venc bitrate, isp, load)
GET  /cgi-bin/status.cgi   the OpenIPC web page's status (chip, sensor, firmware)

/etc/majestic.yaml keeps two levels («section:» then «  key: value»), which is all ``cli`` and the station need.
"""

from __future__ import annotations

import base64
import json
import random
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def default_config() -> dict:
    return {
        "system": {"webPort": 80, "httpsPort": 443, "logLevel": "error", "buffer": 1024},
        "isp": {"sensorConfig": "/etc/sensors/imx335_fpv.bin", "exposure": 7, "antiFlicker": "disabled"},
        "video0": {
            "enabled": True,
            "codec": "h265",
            "size": "1920x1080",
            "fps": 60,
            "bitrate": 4096,
            "rcMode": "cbr",
            "gopSize": 1,
            "maxQp": 48,
        },
        "video1": {"enabled": False, "codec": "h264", "size": "704x576", "fps": 15},
        "audio": {"enabled": False, "volume": 30, "srate": 8000},
        "rtsp": {"enabled": True, "port": 554},
        "outgoing": {"enabled": False, "server": "udp://127.0.0.1:5600"},
        "fpv": {"enabled": True, "noiseLevel": 0},
        "night": {"enabled": False},
        "watchdog": {"enabled": True, "timeout": 10},
    }


def value_of(text: str):
    text = text.strip()
    if text in ("true", "false"):
        return text == "true"
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d+", text):
        return float(text)
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    return text


def text_of(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def parse(text: str) -> dict:
    config: dict = {}
    section = None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" ") and line.rstrip().endswith(":"):
            section = config.setdefault(line.rstrip()[:-1], {})
        elif section is not None and line.startswith("  ") and ":" in line:
            key, _, value = line.strip().partition(":")
            section[key.strip()] = value_of(value)
    return config


def dump(config: dict) -> str:
    lines = []
    for section, values in config.items():
        lines.append(f"{section}:")
        for key, value in (values or {}).items():
            lines.append(f"  {key}: {text_of(value)}")
    return "\n".join(lines) + "\n"


CHECKS = {
    "bitrate": lambda v: isinstance(v, int) and not isinstance(v, bool) and 64 <= v <= 30000,
    "fps": lambda v: isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 120,
    "size": lambda v: isinstance(v, str) and re.fullmatch(r"\d{3,4}x\d{3,4}", v) is not None,
    "gopSize": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0.1 <= v <= 20,
    "rcMode": lambda v: v in ("cbr", "vbr", "avbr", "fixqp"),
    "codec": lambda v: v in ("h264", "h265"),
    "maxQp": lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 51,
    "enabled": lambda v: isinstance(v, bool),
}


def check(changes) -> str:
    """'' when majestic takes these changes, else what it refuses."""
    if not isinstance(changes, dict) or not changes:
        return "body"
    for section, values in changes.items():
        if not isinstance(values, dict):
            return section
        for key, value in values.items():
            test = CHECKS.get(key)
            if test is not None and not test(value):
                return f"{section}.{key}"
    return ""


class Store:
    """/etc/majestic.yaml (saved, what ``cli`` changes) and what majestic runs with (live: taken at a reload)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.live = self.saved()

    def saved(self) -> dict:
        try:
            return parse(self.path.read_text(encoding="utf-8"))
        except OSError:
            return default_config()

    def reload(self):
        self.live = self.saved()

    def apply(self, changes: dict):
        """The web API: saved and live at once."""
        with self._lock:
            config = self.saved()
            for section, values in changes.items():
                config.setdefault(section, {}).update(values)
            tmp = self.path.with_name(self.path.name + ".api")
            tmp.write_text(dump(config), encoding="utf-8", newline="\n")
            tmp.replace(self.path)
            for section, values in changes.items():
                self.live.setdefault(section, {}).update(values)

    def get(self, section, key, default=None):
        return (self.live.get(section) or {}).get(key, default)


def status_page() -> str:
    return (
        "<html><head><title>OpenIPC</title></head><body><h1>OpenIPC (virtual camera)</h1><table>"
        "<tr><td>Platform:</td><td>ssc30kq</td></tr>"
        "<tr><td>SoC:</td><td>ssc30kq</td></tr>"
        "<tr><td>Sensor:</td><td>imx335</td></tr>"
        "<tr><td>Firmware:</td><td>2.6.virtual</td></tr>"
        "<tr><td>Majestic:</td><td>virtual</td></tr>"
        "</table></body></html>"
    )


def metrics_text(camera) -> str:
    """What majestic's /metrics shows: the encoder's real bitrate wobbles a little around the setting."""
    kbps = int(camera.store.get("video0", "bitrate", 4096) or 0)
    sent = round(kbps * random.uniform(0.96, 1.03)) if camera.video_running() else 0
    load = "0.00 0.00 0.00"
    try:
        load = Path("/proc/loadavg").read_text().split(" ", 3)[:3]
        load = " ".join(load)
    except OSError:
        pass
    one, five, fifteen = (load.split() + ["0", "0", "0"])[:3]
    return (
        "# HELP venc0_bitrate_kbps Bitrate of the main stream\n"
        "# TYPE venc0_bitrate_kbps gauge\n"
        f"venc0_bitrate_kbps {sent}\n"
        f"venc0_fps {int(camera.store.get('video0', 'fps', 60) or 0)}\n"
        f"isp_again {1024 if not camera.night else 8192}\n"
        f"isp_exposure {camera.store.get('isp', 'exposure', 7)}\n"
        f"node_load1 {one}\nnode_load5 {five}\nnode_load15 {fifteen}\n"
    )


def handler(camera):
    class Majestic(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "majestic/virtual"

        def log_message(self, *args):
            pass

        def _send(self, status, body=b"", kind="application/json"):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            if status == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="majestic"')
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self, change: bool) -> bool:
            mode = camera.http_auth
            if mode == "none" or (mode == "writes" and not change):
                return True
            header = self.headers.get("Authorization", "")
            if not header.startswith("Basic "):
                return False
            try:
                user, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
            except ValueError:
                return False
            return user == "root" and password == camera.password()

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            camera.note_http(self.command, path)
            if path == "/metrics":
                return self._send(200, metrics_text(camera), "text/plain; version=0.0.4")
            change = path.startswith(("/request/", "/night/"))
            if not self._authorized(change):
                return self._send(401, b'{"error":"unauthorized"}')
            if path == "/api/v1/config.json":
                return self._send(200, json.dumps(camera.store.saved()))
            if path == "/request/idr":
                camera.request_idr()
                return self._send(200, b'{"ok":true}')
            if path in ("/night/on", "/night/off", "/night/toggle"):
                camera.night = {"on": True, "off": False}.get(path[7:], not camera.night)
                return self._send(200, json.dumps({"night": camera.night}))
            if path == "/cgi-bin/status.cgi":
                return self._send(200, status_page(), "text/html")
            if path == "/":
                return self._send(200, "<html><body>Majestic (virtual camera)</body></html>", "text/html")
            return self._send(404, b'{"error":"not found"}')

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            camera.note_http(self.command, path)
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            if not self._authorized(True):
                return self._send(401, b'{"error":"unauthorized"}')
            if path != "/api/v1/config":
                return self._send(404, b'{"error":"not found"}')
            try:
                changes = json.loads(body or b"{}")
            except ValueError:
                return self._send(400, b'{"error":"json"}')
            bad = check(changes)
            if bad:
                return self._send(400, json.dumps({"error": f"bad value: {bad}"}))
            camera.store.apply(changes)
            return self._send(200, b'{"ok":true}')

    return Majestic


def serve(camera, host="", port=80) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), handler(camera))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="majestic-http", daemon=True).start()
    return server
