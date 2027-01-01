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

import gui_offload
from json_store import write_json_atomic
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer
from trial_driver import Later, Refused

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


def said(work) -> dict | Later:
    """What ``work`` gives, or why not."""
    try:
        got = work()
        return got if isinstance(got, Later) else {"ok": True} | got
    except Refused as refused:
        return {"ok": False, "why": str(refused)}
    except Exception as error:  # noqa: BLE001 - a fault of the test mode must never stop the station
        traceback.print_exc()
        return {"ok": False, "why": f"{type(error).__name__}: {error}"}


def one_line(answer) -> bytes:
    return json.dumps(answer, ensure_ascii=False).encode("utf-8") + b"\n"


class Server(QObject):
    _made = Signal(object, object)  # (the socket, the line for it), from the thread that made it

    def __init__(self, driver, folder, parent=None):
        super().__init__(parent)
        self._driver = driver
        self._secret = secrets.token_hex(32)
        self._sockets = set()
        self._waits = {}  # socket -> the answer it waits for
        self.path = Path(folder) / FILE
        self._tcp = QTcpServer(self)
        self._tcp.newConnection.connect(self._come)
        self._made.connect(self._send, Qt.ConnectionType.QueuedConnection)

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
            patience.setObjectName("patience")
            patience.setSingleShot(True)
            patience.timeout.connect(lambda s=socket: s.abort())
            patience.start(PATIENCE_MS)
            socket.bytesWritten.connect(lambda _, timer=patience: timer.start(PATIENCE_MS))  # a picture on its way

    def _gone(self, socket):
        self._sockets.discard(socket)
        if (later := self._waits.pop(socket, None)) is not None:
            later.unwanted = True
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
        if isinstance(answer, Later):
            socket.findChild(QTimer, "patience").stop()  # the station makes it wait, not the client
            self._waits[socket] = answer
            answer.ready.connect(lambda work: self._make(socket, answer, work))
        else:
            self._send(socket, one_line(answer))

    def _make(self, socket, later, work):
        self._waits.pop(socket, None)
        later.deleteLater()

        def run():
            line = one_line(said(work))
            try:
                self._made.emit(socket, line)
            except RuntimeError:  # the station closed meanwhile
                pass

        gui_offload.spawn(run)  # Thread.start() waits until Windows runs it: 1.4 s of a still screen (2026-12-28)

    def _send(self, socket, line):
        if socket not in self._sockets:  # the client went away
            return
        socket.findChild(QTimer, "patience").start(PATIENCE_MS)
        socket.write(line)
        socket.disconnectFromHost()

    def answer(self, line: bytes) -> dict | Later | None:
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
        return said(lambda: getattr(self._driver, method)(**{n: asked[n] for n in names if n in asked}))
