"""Two stations of one PC and one camera's video port (an installed station and a trial one, two Windows users).

A station at rest listens on the video port of its cameras, and another station that opens a flight then got controls
without a picture. So every station has a small desk on this PC only (127.0.0.1): the one that opens the video asks there
for the port, one at rest lets it go, one that flies keeps its camera's: nobody takes the video from who flies. The one that let
it go listens there again by itself once nobody flies and the port is free.
A station older than this has no desk: the journal says its port is held, as before."""

from __future__ import annotations

import socket
import time
from collections.abc import Callable

import push_video as pv

DESKS = (23571, 23572, 23573, 23574)  # as many stations of one PC hear each other
ASK_S = 0.3  # the longest wait, on the screen's thread: the port is held and a station that sits at a desk is silent
SILENT_S = 60  # such a station is still asked, but not waited for again so long
LOOK_MS, ANSWER_MS = 5000, 1000  # a port let go is looked at so often; who flies has so long to say it
ASK, GIVEN, KEPT = b"uh-video-port? ", b"uh-video-port given ", b"uh-video-port kept "
FLIES, YES = b"uh-video-flies?", b"uh-video-flies yes"


class VideoPortDesk:
    def __init__(self, connections, in_flight: Callable[[], bool], desks=DESKS, flown=lambda: []):
        """flown() -> the cameras this station flies now; an empty id or none while in flight = not known which."""
        self._connections, self._in_flight, self._desks, self._cameras = connections, in_flight, desks, flown
        self._sock = None
        self.port = 0
        self.kept = False  # the last ask(): a station that flies that camera keeps the port
        self._silent: dict[int, float] = {}  # desk -> when its station did not answer
        self._given: set[int] = set()  # ports let go, not listened on again yet
        self._flown = False
        self._look = None

    def open(self) -> bool:
        from PySide6.QtCore import QTimer
        from PySide6.QtNetwork import QHostAddress, QUdpSocket

        self._look = QTimer(self._connections)
        self._look.setInterval(LOOK_MS)
        self._look.timeout.connect(self._ask_who_flies)
        for port in self._desks:
            sock = QUdpSocket(self._connections)
            if sock.bind(QHostAddress(QHostAddress.LocalHost), port, QUdpSocket.DontShareAddress):
                sock.readyRead.connect(self._answer)
                self._sock, self.port = sock, port
                return True
            sock.deleteLater()
        return False

    def close(self):
        self._given.clear()
        if self._look is not None:
            self._look.stop()
        if self._sock is not None:
            self._sock.close()
            self._sock, self.port = None, 0

    def _answer(self):
        while self._sock is not None and self._sock.hasPendingDatagrams():
            asked = self._sock.receiveDatagram(64)
            data = bytes(asked.data())
            if data == YES:
                self._flown = True
            if data == FLIES and self._in_flight():
                self._sock.writeDatagram(YES, asked.senderAddress(), asked.senderPort())
            if not data.startswith(ASK) or not data[len(ASK) :].isdigit():
                continue
            number = data[len(ASK) :]
            kept = self._in_flight() and self._needs(int(number))
            if not kept:
                self._let_go(int(number))
            self._sock.writeDatagram((KEPT if kept else GIVEN) + number, asked.senderAddress(), asked.senderPort())

    def _needs(self, port: int) -> bool:
        """The video of a flown camera comes on this port (its relay, or the picture its pilot comes back to)."""
        cameras = [*self._cameras(), *self._connections._relays]
        return not all(cameras or [""]) or port in {self._connections.pushPortFor(camera) for camera in cameras}

    def _let_go(self, port: int):
        """Only this port: the other cameras are listened to as before."""
        listener = self._connections._sockets.pop(port, None)
        if listener is not None:
            listener.close()
            self._given.add(port)
            self._look.start()

    def _ask_who_flies(self):
        """The port is free for a moment also in flight, when the video is opened anew: never taken from who flies."""
        from PySide6.QtCore import QTimer
        from PySide6.QtNetwork import QHostAddress

        self._flown = False
        for desk in self._desks:
            if desk != self.port and self._sock is not None:
                self._sock.writeDatagram(FLIES, QHostAddress(QHostAddress.LocalHost), desk)
        QTimer.singleShot(ANSWER_MS, self._connections, self._listen_again)

    def _listen_again(self):
        if self._flown:
            return
        connections = self._connections
        if any(pv.port_free(port) for port in self._given):
            connections._sync_listeners()  # nothing while this station flies: the end of its flight does it
        wanted = {connections.pushPortFor(d) for d in connections._statuses}
        self._given = {port for port in self._given if port in wanted and port not in connections._sockets}
        if not self._given:
            self._look.stop()

    def url_for(self, device) -> str:
        """The flight's video opened (ConnectionsRuntime.push_url_for); before it the port asked of another station."""
        connections, device_id = self._connections, device.get("id", "")
        port = connections.pushPortFor(device_id)
        self.kept = False
        if port and not connections.push_port_held(device_id) and not pv.port_free(port):
            self.ask(port)
        connections.port_keeper = port if self.kept else 0
        return connections.push_url_for(device)

    def ask(self, port: int) -> bool:
        """Every other station of this PC asked to let the port go; True as soon as it is free."""
        number = str(int(port)).encode()
        self.kept = False
        taken = [desk for desk in self._desks if desk != self.port and not _empty(desk)]
        now = time.monotonic()
        waited = {desk for desk in taken if now - self._silent.get(desk, -SILENT_S) >= SILENT_S}
        until = time.monotonic() + ASK_S
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", 0))
            for desk in taken:
                try:
                    sock.sendto(ASK + number, ("127.0.0.1", desk))
                except OSError:  # Windows tells here that nobody sits at the desk before
                    pass
            while waited and (left := until - time.monotonic()) > 0:
                sock.settimeout(left)
                try:
                    answer, sender = sock.recvfrom(64)
                except TimeoutError:
                    break
                except OSError:
                    continue
                waited.discard(sender[1])
                self._silent.pop(sender[1], None)
                self.kept = self.kept or answer == KEPT + number
                if answer == GIVEN + number and pv.port_free(port):
                    self.kept = False
                    return True
        self._silent.update(dict.fromkeys(waited, now))
        return False


def _empty(desk: int) -> bool:
    """Nobody sits at this desk: there is no answer to wait for."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.bind(("127.0.0.1", desk))
        except OSError:
            return False
    return True
