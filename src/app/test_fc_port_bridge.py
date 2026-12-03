"""A configurator on this PC reaches the flight controller through the station's link to the camera."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from PySide6.QtCore import QCoreApplication, QObject, Signal
from PySide6.QtNetwork import QTcpSocket
from fc_port_bridge import FcPortBridge

app = QCoreApplication(sys.argv)

class Fc(QObject):
    rawData = Signal(bytes)
    def __init__(self):
        super().__init__()
        self.sent, self.external = [], []
    def write(self, data):
        self.sent.append(data); return True
    def setExternal(self, on):
        self.external.append(on)

fc = Fc()
bridge = FcPortBridge(fc, port=0)
port = bridge._server.serverPort()
assert bridge._server.serverAddress().toString() == "127.0.0.1", "only this PC"
client = QTcpSocket()
client.connectToHost("127.0.0.1", port)
assert client.waitForConnected(2000)
for _ in range(20):
    app.processEvents()
assert bridge.clients == 1 and fc.external == [True], "the station stops its own questions"
client.write(b"$M<\x00\x64\x64"); client.flush()
for _ in range(50):
    app.processEvents()
    if fc.sent: break
assert fc.sent == [b"$M<\x00\x64\x64"]
fc.rawData.emit(b"$M>answer")
for _ in range(50):
    app.processEvents()
    if client.waitForReadyRead(20): break
assert bytes(client.readAll()) == b"$M>answer"
client.disconnectFromHost()
for _ in range(50):
    app.processEvents()
assert bridge.clients == 0 and fc.external[-1] is False
print("ok")
"""


def test_configurator_reaches_the_flight_controller():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
