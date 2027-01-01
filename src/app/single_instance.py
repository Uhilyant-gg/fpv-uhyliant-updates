"""One station per Windows user.

Found on the owner's PC on 2026-12-07: two stations ran at once (two windows «ФПВ Ухилянт 2.0.57»), both logging
into the same camera every few seconds — while one of them was flashing it. A second start now only brings the
running station's window to the front and quits.

The lock file (QLockFile, in the station's data folder) decides: it is released by Windows when the station dies, and
Qt takes over a lock whose process is gone. The local socket only carries «show» to the running station.
"""

from __future__ import annotations

import getpass
import re
import time
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SHOW = b"show\n"
OLD_STATION_S = 30.0  # a restarted station waits this long for the one it takes the place of


def server_name() -> str:
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - one name for all is still one station per PC
        user = "user"
    return "fpv-uhyliant-station-" + (re.sub(r"[^A-Za-z0-9_-]", "_", user) or "user")


def ask_to_show(name: str, timeout_ms: int = 1000) -> bool:
    """Tells the running station to come to the front. True when it got the message."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(timeout_ms):
        return False
    socket.write(SHOW)
    socket.flush()
    socket.waitForBytesWritten(timeout_ms)
    socket.disconnectFromServer()
    return True


class SingleInstance(QObject):
    """``acquire()`` False = another station runs (it was asked to show itself). ``show`` fires when a later start
    asks this one to come to the front."""

    show = Signal()

    def __init__(self, folder: Path, name: str | None = None):
        super().__init__()
        Path(folder).mkdir(parents=True, exist_ok=True)
        self._lock = QLockFile(str(Path(folder) / "station.lock"))
        self._lock.setStaleLockTime(0)  # only a lock whose process is gone is stale, never an old one that runs
        self._name = name or server_name()
        self._server = None
        self.answered = False  # the running station was there to come to the front

    def acquire(self, after: int = 0, wait_s: float = OLD_STATION_S) -> bool:
        """``after``: the pid of the old station when this start is its restart. The old one lets the lock go first, but
        Windows may keep the file a moment longer (an antivirus reading it), and with the old process still ending the
        lock looked like a running station's: the new one left at once and no station was left (fault O2)."""
        if not self._lock.tryLock(500) and not (after and self._after(after, wait_s)):
            self.answered = ask_to_show(self._name)
            return False
        QLocalServer.removeServer(self._name)  # a pipe left by a station that died
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_connection)
        self._server.listen(self._name)
        return True

    def _after(self, old: int, wait_s: float) -> bool:
        """Only for the old station's own lock; the lock still decides, so there are never two on the same data."""
        until = time.monotonic() + wait_s
        while time.monotonic() < until:
            if self._lock.tryLock(250):
                return True
            info = self._lock.getLockInfo()  # (pid, computer, program); nothing while the file is not there
            if info and info[0] and info[0] != old:
                return False  # another station was opened meanwhile
        return False

    def _on_connection(self):
        # Any connection is a later start of the station (only it knows this name): come to the front.
        while self._server is not None and self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            socket.disconnected.connect(socket.deleteLater)
            self.show.emit()

    def release(self):
        """Before a restart: the new process must find no station running."""
        if self._server is not None:
            self._server.close()
            self._server = None
        if self._lock.isLocked():
            self._lock.unlock()
