"""Waybeam, the video encoder of OUR own image (own_firmware; camera.py «uhyliant» mode), as the station uses it.

/etc/waybeam.json is its config, taken at every start (/etc/init.d/S95waybeam restart); it sends the video only by UDP
push to ``outgoing.server`` while ``outgoing.enabled`` is true. Its HTTP API is on the camera itself only
(127.0.0.1:80; the station reaches it through our agent):

GET /api/v1/set?video0.bitrate=3000   applied live ({"ok": true, ...}; 409 for a bad value or an unknown key)
GET /api/v1/get?video0.bitrate        {"ok": true, "key": ..., "value": ...}
GET /request/idr                      a full frame now

The file keeps the layout of ``json.dumps(indent=2)`` with two levels («section» → «key: value»), which is what the
``json_cli`` stand-in (rootfs.JSON_CLI) reads and writes.
"""

from __future__ import annotations

import copy
import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG = "/etc/waybeam.json"
START_FLAG = "/tmp/.vcam-waybeam"  # written by the waybeam stand-in at every start: the config is taken again
_SIZE = re.compile(r"\d{3,4}x\d{3,4}")


def default_config() -> dict:
    return {
        "outgoing": {"enabled": False, "server": ""},
        "video0": {"codec": "h265", "size": "1280x720", "fps": 60, "bitrate": 4096, "gop_size": 1.0, "rc_mode": "cbr"},
    }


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


# What /api/v1/set takes: key → check (raises ValueError for a bad value).
LIVE = {
    "video0.bitrate": lambda t: _int(t, 100, 50000),
    "video0.fps": lambda t: _int(t, 1, 120),
    "video0.gop_size": _gop,
    "video0.size": _size,
    "video0.max_qp": lambda t: _int(t, 0, 51),
    "video0.min_qp": lambda t: _int(t, 0, 51),
}


class Encoder:
    """What Waybeam runs with: taken from the file at its start, changed live by the API (not saved)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.live = load(self.path)

    def reload(self):
        with self._lock:
            self.live = load(self.path)

    def set(self, key: str, text: str) -> tuple[int, dict]:
        check = LIVE.get(key)
        if check is None:
            return 409, {"ok": False, "error": f"unknown key {key}"}
        try:
            value = check(text)
        except (TypeError, ValueError):
            return 409, {"ok": False, "error": f"bad value for {key}"}
        section, name = key.split(".", 1)
        with self._lock:
            self.live.setdefault(section, {})[name] = value
        return 200, {"ok": True, "key": key, "value": value}

    def get(self, key: str) -> tuple[int, dict]:
        section, _, name = key.partition(".")
        with self._lock:
            values = self.live.get(section)
            if not name or not isinstance(values, dict) or name not in values:
                return 404, {"ok": False, "error": f"unknown key {key}"}
            return 200, {"ok": True, "key": key, "value": values[name]}

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.live)

    def target(self):
        with self._lock:
            return target(self.live)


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
                answer = {}
                for key, value in pairs:
                    status, answer = encoder.set(key, value)
                    if status != 200:
                        return self._send(status, answer)
                return self._send(200, answer)
            if path == "/api/v1/get":
                return self._send(*encoder.get(urllib.parse.unquote(query.split("=", 1)[0])))
            return self._send(404, {"ok": False, "error": "not found"})

    return Waybeam


def serve(camera, host="127.0.0.1", port=80) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), handler(camera))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="waybeam-http", daemon=True).start()
    return server
