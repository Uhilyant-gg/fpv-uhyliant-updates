"""The door of the trial station's test mode: this computer only, with a secret made anew at every start.

One connection = one line of JSON with the secret and a command, one line back. No secret, a wrong one, a web page's
request or anything else that is not such a line: closed without a word. The port and the secret are in
``test-mode.json`` in the station's data folder, taken away when it closes.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import traceback
from pathlib import Path

from json_store import write_json_atomic
from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QHostAddress, QTcpServer
from trial_driver import Refused

FILE = "test-mode.json"
LONGEST = 4096
PATIENCE_MS = 3000
MOST = 8
# command -> (the driver's method, the arguments it may get)
COMMANDS = {
    "state": ("state", ()),
    "items": ("items", ()),
    "picture": ("picture", ()),
    "scrolled": ("scrolled", ("name",)),
    "press": ("press", ("name", "number")),
    "open": ("open", ("name",)),
    "close": ("close", ("name",)),
    "wheel": ("wheel", ("name", "notches")),
    "escape": ("escape", ()),
}


class Server(QObject):
    def __init__(self, driver, folder, parent=None):
        super().__init__(parent)
        self._driver = driver
        self._secret = secrets.token_hex(32)
        self._sockets = set()
        self.path = Path(folder) / FILE
        self._tcp = QTcpServer(self)
        self._tcp.newConnection.connect(self._come)

    def start(self) -> bool:
        if not self._tcp.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0):
            return False
        write_json_atomic(self.path, {"port": self._tcp.serverPort(), "secret": self._secret, "pid": os.getpid()})
        return True

    def stop(self):
        self._tcp.close()
        self.path.unlink(missing_ok=True)

    def _come(self):
        while self._tcp.hasPendingConnections():
            socket = self._tcp.nextPendingConnection()
            if len(self._sockets) >= MOST:
                socket.abort()
                socket.deleteLater()
                continue
            self._sockets.add(socket)
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(lambda s=socket: self._gone(s))
            patience = QTimer(socket)  # goes with the socket
            patience.setSingleShot(True)
            patience.timeout.connect(lambda s=socket: s.abort())
            patience.start(PATIENCE_MS)
            socket.bytesWritten.connect(lambda _, timer=patience: timer.start(PATIENCE_MS))  # a picture on its way

    def _gone(self, socket):
        self._sockets.discard(socket)
        socket.deleteLater()

    def _read(self, socket):
        if not socket.canReadLine():
            if socket.bytesAvailable() > LONGEST:
                socket.abort()
            return
        answer = self.answer(bytes(socket.readLine(LONGEST)))
        if answer is None:
            socket.abort()
            return
        socket.readyRead.disconnect()  # one line, one answer
        socket.write(json.dumps(answer, ensure_ascii=False).encode("utf-8") + b"\n")
        socket.disconnectFromHost()

    def answer(self, line: bytes) -> dict | None:
        """None = not ours: nothing is said back."""
        try:
            asked = json.loads(line)
            given = asked["secret"]
            if not hmac.compare_digest(given.encode("utf-8"), self._secret.encode("ascii")):
                return None
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return None
        command = asked.get("do")
        if not isinstance(command, str) or command not in COMMANDS:
            return {"ok": False, "why": f"такої команди немає; є: {', '.join(COMMANDS)}"}
        method, names = COMMANDS[command]
        if set(asked) - {"secret", "do", *names}:
            return {"ok": False, "why": "зайві поля в команді"}
        try:
            return {"ok": True} | getattr(self._driver, method)(**{n: asked[n] for n in names if n in asked})
        except Refused as refused:
            return {"ok": False, "why": str(refused)}
        except Exception as error:  # noqa: BLE001 - a fault of the test mode must never stop the station
            traceback.print_exc()
            return {"ok": False, "why": f"{type(error).__name__}: {error}"}
