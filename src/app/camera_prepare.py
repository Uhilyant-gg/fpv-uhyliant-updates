"""«Підготовка камери» (owner, 2026-12-05: option «А»): right after a camera with OpenIPC is found — after flashing,
or any camera the station saved but has not prepared yet — the station prepares it by itself, in one go:

1. its own password (camera_passwords; skipped while the station is in a group: the group's other stations
   could not log in);
2. our agent's program on the camera (started per session by camera_agent, never at boot: its key lives in RAM);
3. the guard and the «forget at power-off» script (camera_guard);
4. checks each part and puts the camera on the home screen (owner: «пристрої з агентом автоматично додаються на
   головний екран»). The group's ZeroTier network is joined by the group's own flow once it is there.

Never while the drone is known armed; an agent already running on the camera (it may fly the drone) is left alone.
A camera reflashed later is prepared again (devices drops «prepared» when its firmware build changes).
"""

from __future__ import annotations

import hashlib
import ipaddress
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_agent
import camera_guard
import camera_setup

VERSION = 1
CHECK_MS = 10_000
RETRY_S = 60.0

TEXT = {
    "working": "Готую камеру: пароль, агент, сторож…",
    "failed": "Не вдалося підготувати камеру. Спробую ще раз за хвилину.",
    "no-access": "Не вдалося увійти на камеру: пароль не заводський. Перепрошийте її або введіть пароль.",
}


def _private(host) -> bool:
    try:
        return ipaddress.ip_address(str(host)).is_private
    except ValueError:
        return False


class CameraPreparation(QObject):
    changed = Signal()
    _finished = Signal(str, "QVariantMap")

    def __init__(
        self,
        devices,
        passwords,
        shell,
        armed=lambda: None,
        group_active=lambda: False,
        binary=camera_agent.BINARY,
        clock=time.monotonic,
        run_async=True,
        timer=True,
    ):
        super().__init__()
        self._devices, self._passwords, self._shell = devices, passwords, shell
        self._armed, self._group_active = armed, group_active
        self._binary = binary
        self._clock = clock
        self._run_async = run_async
        self._busy = ""
        self._states = {}  # device id -> "working" / "failed" / "no-access"
        self._next = {}  # device id -> not before (after a failure)
        self._finished.connect(self._done)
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
            device_id, host = item.get("id", ""), str(item.get("host", "")).strip()
            if not self.needs(item) or not _private(host) or now < self._next.get(device_id, 0):
                continue
            self._busy = device_id
            self._states[device_id] = "working"
            self.changed.emit()
            if self._run_async:
                threading.Thread(target=self._work, args=(device_id, host), name="camera-prepare", daemon=True).start()
            else:
                self._work(device_id, host)
            return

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
                ok = result["agent"] and result["guard"] and result["password"] != "failed"
                result["state"] = "ready" if ok else "failed"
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
