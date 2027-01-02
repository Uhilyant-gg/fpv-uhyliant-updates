"""One station per Windows user.

Found on the owner's PC on 2026-12-07: two stations ran at once (two windows «ФПВ Ухилянт 2.0.57»), both logging
into the same camera every few seconds — while one of them was flashing it. A second start now only brings the
running station's window to the front and quits.

The lock file (QLockFile, in the station's data folder) decides: it is released by Windows when the station dies, and
Qt takes over a lock whose process is gone; one left damaged by a power cut is taken over here. The local socket
only carries «show» to the running station.
"""

from __future__ import annotations

import getpass
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SHOW = b"show\n"
OLD_STATION_S = 30.0  # a restarted station waits this long for the one it takes the place of
REFUSED_S = 2.0
STEP_S = 1.0  # the most that one try counts for: a PC that slept meanwhile used none of the wait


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
        """``after``: the pid of the old station when this start is its restart. The old one holds the lock until its
        process is gone. Without the wait the new one took it for a running station and left at once (fault O2)."""
        if not self._lock.tryLock(500) and not self._take_abandoned() and not (after and self._after(after, wait_s)):
            # An old station that does not end has no window any more, but Windows still takes the message for it: the
            # new one left without a word, and the person had none (fault O2).
            closing = bool(after) and self._lock.getLockInfo()[0] == after
            self.answered = not closing and ask_to_show(self._name)
            return False
        QLocalServer.removeServer(self._name)  # a pipe left by a station that died
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_connection)
        self._server.listen(self._name)
        return True

    def _take_abandoned(self) -> bool:
        """A lock with no station behind it that Qt takes for a living one: empty or full of zeros after a power cut (the
        station never started again), or its pid now belongs to another process of the same name. Windows decides, not
        the text: a station keeps its lock file open from the moment it makes it, and an open one cannot be deleted.
        Elsewhere it can, so there nothing is taken."""
        if sys.platform != "win32" or self._lock.error() != QLockFile.LockError.LockFailedError:
            return False
        for _ in range(5):  # another start may be reading it just now, for a moment; a station's hold stays
            try:
                Path(self._lock.fileName()).unlink(missing_ok=True)
                break
            except OSError:
                time.sleep(0.02)
        else:
            return False
        return self._lock.tryLock(500)  # another start may have been quicker: then the lock is its own

    def _after(self, old: int, wait_s: float) -> bool:
        """Only for the old station's own lock; the lock still decides, so there are never two on the same data."""
        waited, before = 0.0, time.monotonic()
        while waited < wait_s:
            if self._lock.tryLock(250):
                return True
            # Not «locked» but refused: the folder cannot be written, or for a moment the old file, already deleted, is
            # still open in an antivirus. Waiting longer changes nothing.
            if self._lock.error() != QLockFile.LockError.LockFailedError and waited > REFUSED_S:
                return False
            info = self._lock.getLockInfo()  # (pid, computer, program); nothing while the file is not there
            if info and info[0] and info[0] != old:
                return False  # another station was opened meanwhile
            time.sleep(0.05)
            now = time.monotonic()
            waited, before = waited + min(now - before, STEP_S), now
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
