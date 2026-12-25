"""A stand-in for the rendezvous uh-meet (tools/meet_worker/worker.js) for the virtual camera's e2e.

Same three calls and rules (first token pins an id; 403 for another; an unchanged record is written again only after
6 h). The «public address» of a writer is what the test says (``public``: id -> address), since here everyone
connects from 127.0.0.1; with ``real_ip`` (net_move.py: network namespaces behind NATs) it is where the request came
from, as on Cloudflare. ``turn``: the TURN credentials /v1/turn/<id> gives the record's owner (None: 501, no key).
The cameras' own passes and removed stations (tools/meet_worker/camera.js, plan step 4): ``passes`` camera id ->
sha256 of its pass, ``removed`` camera id -> station keys; the same rules (first pass pins, a new one needs the old).
The mailbox of the direct tunnels (tools/meet_worker/box.js, ``POST /v1/look/<id>``): the id must come from the secret
and the key, a box takes letters only from the ids its owner wants, ``letters`` id -> sender -> letter. ``allowed``
(a camera's look id -> the stations' places in its group, set by the test) gives ``gone`` for what the camera says it
has (``said``), never all of them; ``words`` id -> the one-time word the camera sent (answered ``bound``).
"""

from __future__ import annotations

import hashlib
import http.server
import json
import re
import threading
import time

ID = re.compile(r"^/v1/where/([0-9a-f]{32})$")
ID_ONLY = re.compile(r"^[0-9a-f]{32}$")
CAM = re.compile(r"^/v1/cam/([0-9a-f]{32})/(pass|removed)$")
LOOK = re.compile(r"^/v1/look/([0-9a-f]{32})$")
WG_KEY = re.compile(r"^[A-Za-z0-9+/]{43}=$")
NODE = re.compile(r"^[0-9a-f]{10}$")
REFRESH_S = 6 * 3600
LETTER_LIFE_S = 3600


def look_id(secret: str, key: str) -> str:
    """The id a device's secret and WireGuard key give (box.js idFor, src/app/meet.py hub_id_for)."""
    return hashlib.sha256(f"uh-meet-hub-2\n{secret}\n{key}".encode()).hexdigest()[:32]


class MeetStandIn:
    def __init__(self, host="127.0.0.1", port=0, real_ip=False, turn=None):
        self.records: dict[str, dict] = {}
        self.turn = turn
        self.public: dict[str, str] = {}
        self.writes = 0
        self.passes: dict[str, str] = {}
        self.removed: dict[str, list] = {}
        self.wants: dict[str, list] = {}
        self.letters: dict[str, dict] = {}
        self.allowed: dict[str, list] = {}
        self.said: dict[str, list] = {}
        self.words: dict[str, str] = {}
        self.looks = 0
        self._lock = threading.Lock()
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

            def _look(self, box):
                auth = self.headers.get("authorization") or ""
                secret = auth[7:].strip() if auth.startswith("Bearer ") else ""
                raw = self.rfile.read(int(self.headers.get("content-length") or 0))
                if not 20 <= len(secret) <= 200:
                    return self._send(401, {"error": "token"})
                try:
                    body = json.loads(raw or b"{}")
                except ValueError:
                    return self._send(400, {"error": "json"})
                key = str(body.get("key") or "") if isinstance(body, dict) else ""
                if not WG_KEY.match(key):
                    return self._send(400, {"error": "bad request"})
                if look_id(secret, key) != box:
                    return self._send(403, {"error": "id"})
                rec, want, have = body.get("rec"), body.get("want"), body.get("have")
                ids = want is None or (
                    isinstance(want, list) and len(want) <= 32 and all(ID_ONLY.match(str(w)) for w in want)
                )
                nodes = have is None or (
                    isinstance(have, list) and len(have) <= 64 and all(NODE.match(str(n)) for n in have)
                )
                if not ids or not nodes or (rec is not None and not isinstance(rec, dict)):
                    return self._send(400, {"error": "bad request"})
                ip = self._from(box)
                now = int(time.time())
                with stand_in._lock:
                    stand_in.looks += 1
                    if want is not None:
                        stand_in.wants[box] = sorted({w for w in want if w != box})
                    mine = stand_in.wants.get(box, [])
                    kept = stand_in.letters.setdefault(box, {})
                    for sender in [s for s, one in kept.items() if s not in mine or now - one["at"] > LETTER_LIFE_S]:
                        del kept[sender]
                    if rec is not None:
                        for to in mine:
                            if box in stand_in.wants.get(to, []):
                                stand_in.letters.setdefault(to, {})[box] = {"rec": rec, "ip": ip, "at": now}
                    answer = {"ip": ip, "letters": [{"from": s, **one} for s, one in sorted(kept.items())]}
                    if body.get("word"):
                        stand_in.words[box] = str(body["word"])
                        answer["bound"] = True
                    if have is not None:
                        stand_in.said[box] = sorted(set(have))
                        allowed = stand_in.allowed.get(box)
                        gone = sorted(set(have) - set(allowed)) if allowed is not None else []
                        if gone and len(gone) < len(set(have)):
                            answer["gone"] = gone
                return self._send(200, answer)

            def do_POST(self):
                box = LOOK.match(self.path)
                if box:
                    return self._look(box.group(1))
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
