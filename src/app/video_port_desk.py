"""Two stations of one PC and one camera's video port (an installed station and a trial one, two Windows users).

A station at rest listens on the video port of its cameras, and another station that opens a flight then got controls
without a picture. So every station has a small desk on this PC only (127.0.0.1): the one that opens the video asks there
for the port, one at rest lets it go, one that flies keeps it: nobody takes the video from who flies.
A station older than this has no desk: the journal says its port is held, as before."""

from __future__ import annotations

import socket
import time
from collections.abc import Callable

import push_video as pv

DESKS = (23571, 23572, 23573, 23574)  # as many stations of one PC hear each other
ASK_S = 0.3  # asked only when the port is held: the opening of the video waits no longer
ASK, GIVEN, KEPT = b"uh-video-port? ", b"uh-video-port given ", b"uh-video-port kept "


class VideoPortDesk:
    def __init__(self, connections, in_flight: Callable[[], bool], desks=DESKS):
        self._connections, self._in_flight, self._desks = connections, in_flight, desks
        self._sock = None
        self.port = 0

    def open(self) -> bool:
        from PySide6.QtNetwork import QHostAddress, QUdpSocket

        for port in self._desks:
            sock = QUdpSocket(self._connections)
            if sock.bind(QHostAddress(QHostAddress.LocalHost), port, QUdpSocket.DontShareAddress):
                sock.readyRead.connect(self._answer)
                self._sock, self.port = sock, port
                return True
            sock.deleteLater()
        return False

    def close(self):
        if self._sock is not None:
            self._sock.close()
            self._sock, self.port = None, 0

    def _answer(self):
        while self._sock is not None and self._sock.hasPendingDatagrams():
            asked = self._sock.receiveDatagram(64)
            data = bytes(asked.data())
            if not data.startswith(ASK) or not data[len(ASK) :].isdigit():
                continue
            number = data[len(ASK) :]
            kept = self._in_flight()
            if not kept:
                self._connections._close_listeners()  # they come back at the next look, when the port is free again
            self._sock.writeDatagram((KEPT if kept else GIVEN) + number, asked.senderAddress(), asked.senderPort())

    def url_for(self, device) -> str:
        """The flight's video opened (ConnectionsRuntime.push_url_for); before it the port asked of another station."""
        connections, device_id = self._connections, device.get("id", "")
        port = connections.pushPortFor(device_id)
        if port and not connections.push_port_held(device_id) and not pv.port_free(port):
            self.ask(port)
        return connections.push_url_for(device)

    def ask(self, port: int) -> bool:
        """Every other station of this PC asked to let the port go; True as soon as it is free."""
        number = str(int(port)).encode()
        until = time.monotonic() + ASK_S
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", 0))
            for desk in self._desks:
                if desk != self.port:
                    try:
                        sock.sendto(ASK + number, ("127.0.0.1", desk))
                    except OSError:  # Windows tells here that nobody sits at the desk before
                        pass
            while (left := until - time.monotonic()) > 0:
                sock.settimeout(left)
                try:
                    answer = sock.recvfrom(64)[0]
                except TimeoutError:
                    break
                except OSError:
                    continue
                if answer == GIVEN + number and pv.port_free(port):
                    return True
        return False
