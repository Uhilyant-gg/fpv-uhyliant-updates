"""The flight controller as a port on this PC (owner, 2026-12-03): Betaflight Configurator, INAV
Configurator or Mission Planner connect to tcp://127.0.0.1:5760 and talk to the flight controller
through the camera, with no cable and no driver. Only this PC can connect (127.0.0.1).

The bytes go through the station's own SSH session to the camera (fc_link): nothing is opened on the
camera. While a configurator is connected the station stops its own questions to the flight controller.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtNetwork import QHostAddress, QTcpServer

PORT = 5760
RETRY_MS = 5000  # a port another program held is tried again this often (it is often free a moment later)


class FcPortBridge(QObject):
    changed = Signal()

    def __init__(self, fc_link, port=PORT):
        super().__init__()
        self._fc = fc_link
        self._port = port
        self._clients = []
        # While the station flies the drone through the camera agent, a configurator must not drive the
        # flight controller too (audit 2026-12-04): its connection is refused.
        self.agent_on = lambda: False
        self._server = QTcpServer(self)
        self._server.newConnection.connect(self._accept)
        self._listening = False
        # Another program (often the station's own previous copy still closing) may hold the port at start: tried
        # again until it is free, so «зайнятий» never stays after the port was let go (owner 2026-12-09).
        self._retry = QTimer(self)
        self._retry.setInterval(RETRY_MS)
        self._retry.timeout.connect(self._listen)
        self._listen()
        fc_link.rawData.connect(self._from_fc)

    def _listen(self):
        if self._listening:
            self._retry.stop()
            return
        self._listening = self._server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), self._port)
        if self._listening:
            self._retry.stop()
            self.changed.emit()
        elif not self._retry.isActive():
            self._retry.start()

    @Property(str, notify=changed)
    def address(self):
        return f"tcp://127.0.0.1:{self._port}" if self._listening else ""

    @Property(int, notify=changed)
    def clients(self):
        return len(self._clients)

    @Property(str, notify=changed)
    def text(self):
        if not self._listening:
            return f"порт {self._port} на цьому ПК зайнятий іншою програмою, пробую ще"
        if self.agent_on():
            return "недоступно, поки дроном керують через станцію"
        if self._clients:
            return f"підключено програму налаштування · {self.address}"
        return f"для Configurator / Mission Planner: {self.address}"

    def _accept(self):
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if self.agent_on():
                client.close()
                client.deleteLater()
                continue
            self._clients.append(client)
            client.readyRead.connect(lambda c=client: self._to_fc(c))
            client.disconnected.connect(lambda c=client: self._gone(c))
        if self._clients:
            self._fc.setExternal(True)
        self.changed.emit()

    def _to_fc(self, client):
        data = bytes(client.readAll())
        if data:
            self._fc.write(data)

    def _from_fc(self, data):
        for client in list(self._clients):
            client.write(data)

    def _gone(self, client):
        if client in self._clients:
            self._clients.remove(client)
            client.deleteLater()
        if not self._clients:
            self._fc.setExternal(False)
        self.changed.emit()

    @Slot()
    def close(self):
        for client in list(self._clients):
            client.close()
        self._server.close()
