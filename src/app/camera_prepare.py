"""«Підготовка камери» (owner, 2026-12-05: option «А»): right after a camera with OpenIPC is found — after flashing,
or any camera the station saved but has not prepared yet — the station prepares it by itself, in one go:

1. its own password (camera_passwords; skipped while the station is in a group: the group's other stations
   could not log in);
2. our agent's program on the camera (started per session by camera_agent, never at boot: its key lives in RAM);
3. the guard and the «forget at power-off» script (camera_guard);
4. checks that the camera's video answers (RTSP), then each part, and puts the camera on the home screen (owner: «пристрої з агентом автоматично додаються на
   головний екран»). The group's ZeroTier network is joined by the group's own flow once it is there.

Never while the drone is known armed; an agent already running on the camera (it may fly the drone) is left alone.
A camera reflashed later is prepared again: devices drops «prepared» when its firmware build changes, and every
5 minutes the station checks that a prepared camera still takes its own password (a camera reset to the factory
password is prepared again). «Обладнання» → «Камера» → «Підготувати ще раз» does it by hand.
"""

from __future__ import annotations

import hashlib
import ipaddress
import socket
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_agent
import camera_guard
import camera_setup

VERSION = 1
CHECK_MS = 10_000
RETRY_S = 60.0
RECHECK_S = 300.0
RTSP_PORT = 554
RTSP_PATH = "/stream=0"

TEXT = {
    "working": "Готую камеру: пароль, агент, сторож…",
    "failed": "Не вдалося підготувати камеру. Спробую ще раз за хвилину.",
    "no-video": "Камера не віддає відео. Спробую ще раз за хвилину.",
    "no-access": "Не вдалося увійти на камеру: пароль не заводський. Перепрошийте її або введіть пароль.",
}


def rtsp_answers(host, port=RTSP_PORT, path=RTSP_PATH, timeout=3.0) -> bool:
    """The camera's video service answers for its main stream: DESCRIBE gives a video description (or asks for a
    login, which also means the stream is there)."""
    url = f"rtsp://{'[' + host + ']' if ':' in host else host}:{port}{path}"
    request = f"DESCRIBE {url} RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\n\r\n".encode()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(request)
            data = b""
            while len(data) < 8192:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                if data.startswith(b"RTSP/1.0 401") or b"m=video" in data:
                    break
    except OSError:
        return False
    return data.startswith(b"RTSP/1.0 401") or (data.startswith(b"RTSP/1.0 200") and b"m=video" in data)


def _private(host) -> bool:
    try:
        return ipaddress.ip_address(str(host)).is_private
    except ValueError:
        return False


class CameraPreparation(QObject):
    changed = Signal()
    _finished = Signal(str, "QVariantMap")
    _rechecked = Signal(str, str)

    def __init__(
        self,
        devices,
        passwords,
        shell,
        armed=lambda: None,
        group_active=lambda: False,
        binary=camera_agent.BINARY,
        host_for=None,
        video_check=rtsp_answers,
        clock=time.monotonic,
        run_async=True,
        timer=True,
    ):
        super().__init__()
        self._devices, self._passwords, self._shell = devices, passwords, shell
        self._armed, self._group_active = armed, group_active
        self._binary = binary
        self._host_for, self._video_check = host_for, video_check
        self._clock = clock
        self._checked = {}  # device id -> when its own password was last checked
        self._run_async = run_async
        self._busy = ""
        self._states = {}  # device id -> "working" / "failed" / "no-access"
        self._next = {}  # device id -> not before (after a failure)
        self._finished.connect(self._done)
        self._rechecked.connect(self._recheck_done)
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self.check)
        if timer:
            self._timer.start()
            QTimer.singleShot(3000, self.check)
        devices.changed.connect(self._soon)

    @Property("QVariantMap", notify=changed)
    def states(self):
        return dict(self._states)

    @Slot(str, result=str)
    def stateText(self, device_id):
        return TEXT.get(self._states.get(device_id, ""), "")

    @Slot(str, result="QVariantMap")
    def preparedFor(self, device_id):
        """What «Підготовка камери» put on this camera (for «Обладнання»)."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        return dict((item.get("openipcIdentity") or {}).get("prepared") or {})

    @Slot(str, result="QVariantMap")
    def blockFor(self, device_id):
        """Why «Почати політ» waits for this camera (owner, 2026-12-05 «менше кнопок»: the flight screen only gets
        a prepared camera). {} = nothing to wait for: prepared, or a camera the station does not prepare (not in
        its own network, no agent in this build). Otherwise {state: "working" / "failed" / "no-video" /
        "no-access", text, problem}. A flight controller is never needed for this."""
        device_id = str(device_id or "")
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or not self.needs(item) or not _private(self._host(item)) or not self._binary.is_file():
            return {}
        state = self._states.get(device_id, "") or "working"
        if state == "working":
            return {"state": state, "text": "Готую камеру…", "problem": False}
        return {"state": state, "text": TEXT.get(state, TEXT["failed"]), "problem": True}

    @Slot(str)
    def again(self, device_id):
        """«Підготувати ще раз»."""
        self._next.pop(device_id, None)
        self._devices.unprepare(device_id)
        self._soon()

    def _host(self, item) -> str:
        host = self._host_for(item.get("id", "")) if self._host_for is not None else ""
        return host or str(item.get("host", "")).strip()

    def needs(self, item) -> bool:
        prepared = (item.get("openipcIdentity") or {}).get("prepared") or {}
        return item.get("deviceGroup") == "01" and not item.get("archived") and prepared.get("v") != VERSION

    def _soon(self):
        if not self._busy:
            QTimer.singleShot(500, self.check)

    @Slot()
    def check(self):
        if self._busy or self._armed() is True or not self._binary.is_file():
            return
        now = self._clock()
        for item in self._devices.items:
            device_id, host = item.get("id", ""), self._host(item)
            if not self.needs(item) or not _private(host) or now < self._next.get(device_id, 0):
                continue
            self._busy = device_id
            self._states[device_id] = "working"
            self.changed.emit()
            self._start(self._work, device_id, host)
            return
        # Prepared cameras: does each still take its own password? (reset or reflashed = prepared again)
        for item in self._devices.items:
            device_id, host = item.get("id", ""), self._host(item)
            if item.get("archived") or self.needs(item) or not _private(host):
                continue
            if not self._passwords.has_own(device_id) or now - self._checked.get(device_id, -1e9) < RECHECK_S:
                continue
            self._busy = device_id
            self._checked[device_id] = now
            self._start(self._recheck, device_id, host)
            return

    def _start(self, work, device_id, host):
        if self._run_async:
            threading.Thread(target=work, args=(device_id, host), name="camera-prepare", daemon=True).start()
        else:
            work(device_id, host)

    def _recheck(self, device_id, host):
        state = "unreachable"
        try:
            state = self._passwords.own_state(device_id, host)
        finally:
            self._rechecked.emit(device_id, state)

    def _recheck_done(self, device_id, state):
        self._busy = ""
        if state == "refused":
            self._devices.unprepare(device_id)

    def _work(self, device_id, host):
        result = {"v": VERSION}
        try:
            # 1. The camera's own password (logs in with the factory one the first time).
            if self._group_active():
                result["password"] = "group"
            else:
                result["password"] = "own" if self._passwords.ensure_now(device_id, host) else "failed"
            binary = self._binary.read_bytes()
            binary_md5 = hashlib.md5(binary).hexdigest()

            def apply(session):
                # 2. Our agent's program, unless an agent runs there now (it may be flying the drone).
                code, _ = session.run("pidof uhagent >/dev/null")
                running = code == 0
                if not running:
                    _, out = session.run(f"md5sum {camera_agent.AGENT} 2>/dev/null | cut -d' ' -f1")
                    if str(out).strip() != binary_md5:
                        session.put(camera_agent.AGENT, binary, 0o755)
                _, out = session.run(f"md5sum {camera_agent.AGENT} 2>/dev/null | cut -d' ' -f1")
                # A running agent is there; camera_agent brings it to this version when it restarts it.
                agent = running or str(out).strip() == binary_md5
                # 3. The guard and the «forget at power-off» script.
                for line in camera_guard.install_commands():
                    session.run(line)
                _, out = session.run(f"md5sum {camera_guard.GUARD} {camera_guard.FORGET} 2>/dev/null | cut -d' ' -f1")
                rows = str(out).split()
                guard = rows == [camera_guard.SCRIPT_MD5, camera_guard.FORGET_MD5]
                return {"state": "done", "agent": agent, "guard": guard}

            answer = camera_setup.with_camera(host, self._passwords.logins(host), self._shell, apply)
            if answer.get("state") == "no-access":
                result["state"] = "no-access"
            else:
                result.update(agent=bool(answer.get("agent")), guard=bool(answer.get("guard")))
                # 4. The video answers.
                result["video"] = bool(self._video_check(host))
                ok = result["agent"] and result["guard"] and result["password"] != "failed"
                result["state"] = ("ready" if result["video"] else "no-video") if ok else "failed"
        except Exception:  # noqa: BLE001 - said in «Пристрої», tried again in a minute
            result["state"] = "failed"
        self._finished.emit(device_id, result)

    def _done(self, device_id, result):
        self._busy = ""
        result = dict(result)
        state = result.pop("state", "failed")
        if state == "ready":
            result["at"] = int(time.time())
            self._devices.mark_prepared(device_id, result)
            self._states.pop(device_id, None)
            self._next.pop(device_id, None)
        else:
            self._states[device_id] = state
            self._next[device_id] = self._clock() + RETRY_S
        self.changed.emit()
        self._soon()
