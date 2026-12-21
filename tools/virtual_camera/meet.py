"""A stand-in for the rendezvous uh-meet (tools/meet_worker/worker.js) for the virtual camera's e2e.

Same three calls and rules (first token pins an id; 403 for another; an unchanged record is written again only after
6 h). The «public address» of a writer is what the test says (``public``: id -> address), since here everyone
connects from 127.0.0.1; with ``real_ip`` (net_move.py: network namespaces behind NATs) it is where the request came
from, as on Cloudflare. ``turn``: the TURN credentials /v1/turn/<id> gives the record's owner (None: 501, no key).
The cameras' own passes and removed stations (tools/meet_worker/camera.js, plan step 4): ``passes`` camera id ->
sha256 of its pass, ``removed`` camera id -> station keys; the same rules (first pass pins, a new one needs the old).
"""

from __future__ import annotations

import hashlib
import http.server
import json
import re
import threading
import time

ID = re.compile(r"^/v1/where/([0-9a-f]{32})$")
CAM = re.compile(r"^/v1/cam/([0-9a-f]{32})/(pass|removed)$")
REFRESH_S = 6 * 3600


class MeetStandIn:
    def __init__(self, host="127.0.0.1", port=0, real_ip=False, turn=None):
        self.records: dict[str, dict] = {}
        self.turn = turn
        self.public: dict[str, str] = {}
        self.writes = 0
        self.passes: dict[str, str] = {}
        self.removed: dict[str, list] = {}
        stand_in = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _from(self, key):
                return self.client_address[0] if real_ip else stand_in.public.get(key, "")

            def _cam(self, method):
                match = CAM.match(self.path)
                auth = self.headers.get("authorization") or ""
                token = auth[7:].strip() if auth.startswith("Bearer ") else ""
                body = self.rfile.read(int(self.headers.get("content-length") or 0)) if method == "PUT" else b""
                if not match:
                    return self._send(404, {"error": "not found"})
                if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
                    return self._send(401, {"error": "token"})
                cam, what = match.groups()
                th = hashlib.sha256(token.encode()).hexdigest()
                held = stand_in.passes.get(cam)
                try:
                    data = json.loads(body or b"{}")
                except ValueError:
                    return self._send(400, {"error": "json"})
                if what == "pass" and method == "PUT":
                    old = str(data.get("old") or "")
                    if held and held != th and hashlib.sha256(old.encode()).hexdigest() != held:
                        return self._send(403, {"error": "taken"})
                    stand_in.passes[cam] = th
                    return self._send(200, {"ok": True})
                if held != th:
                    return self._send(403, {"error": "token"})
                if method == "GET":
                    return self._send(200, {"removed": list(stand_in.removed.get(cam, []))})
                stand_in.removed[cam] = sorted(set(data.get("removed") or []))
                return self._send(200, {"ok": True})

            def do_GET(self):
                if self.path.startswith("/v1/cam/"):
                    return self._cam("GET")
                if self.path == "/v1/ip":
                    return self._send(200, {"ip": self._from("station")})
                match = ID.match(self.path)
                stored = stand_in.records.get(match.group(1)) if match else None
                if not stored:
                    return self._send(404, {"error": "unknown"})
                return self._send(200, {"rec": stored["rec"], "ip": stored["ip"], "at": stored["at"], "you": ""})

            def do_PUT(self):
                if self.path.startswith("/v1/cam/"):
                    return self._cam("PUT")
                match = ID.match(self.path)
                if not match:
                    return self._send(404, {"error": "not found"})
                auth = self.headers.get("authorization") or ""
                token = auth[7:].strip() if auth.startswith("Bearer ") else ""
                if not 20 <= len(token) <= 200:
                    return self._send(401, {"error": "token"})
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                if len(body) > 2048:
                    return self._send(413, {"error": "too big"})
                try:
                    rec = json.loads(body)
                except ValueError:
                    return self._send(400, {"error": "json"})
                if not isinstance(rec, dict):
                    return self._send(400, {"error": "json"})
                key = match.group(1)
                th = hashlib.sha256(token.encode()).hexdigest()
                ip = self._from(key)
                now = int(time.time())
                stored = stand_in.records.get(key)
                if stored and stored["th"] != th:
                    return self._send(403, {"error": "taken"})
                if stored and stored["ip"] == ip and stored["rec"] == rec and now - stored["at"] < REFRESH_S:
                    return self._send(200, {"ok": True, "ip": ip, "written": False})
                stand_in.records[key] = {"th": th, "rec": rec, "ip": ip, "at": now}
                stand_in.writes += 1
                return self._send(200, {"ok": True, "ip": ip, "written": True})

            def do_POST(self):
                match = re.match(r"^/v1/turn/([0-9a-f]{32})$", self.path)
                stored = stand_in.records.get(match.group(1)) if match else None
                auth = self.headers.get("authorization") or ""
                token = auth[7:].strip() if auth.startswith("Bearer ") else ""
                self.rfile.read(int(self.headers.get("content-length") or 0))
                if not stored or stored["th"] != hashlib.sha256(token.encode()).hexdigest():
                    return self._send(403, {"error": "not yours"})
                if stand_in.turn is None:
                    return self._send(501, {"error": "no TURN key"})
                return self._send(200, {"iceServers": stand_in.turn})

        self._server = http.server.ThreadingHTTPServer((host, port), Handler)
        self.url = f"http://{host}:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, name="meet-stand-in", daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()
