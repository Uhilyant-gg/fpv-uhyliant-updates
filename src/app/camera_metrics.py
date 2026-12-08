"""What the camera really sends (owner, 2.0.45): the encoder's bitrate the camera's agent reports.

The flight bar shows how many Mbit/s reach the station; with the camera's own number beside it the pilot
sees whether the bitrate is lost on the way («камера шле 4,0 — доходить 3,2»). The agent on the camera counts
what Waybeam sends and puts Prometheus-like lines such as `venc0_bitrate_kbps 4012` into its status answer
(camera_agent); the station reads any line whose name says venc + bitrate, the channel from the name's digit or a
label. No answer from the agent for STALE_S = the number goes.
"""

import re
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot


POLL_MS = 2000
STALE_S = 8.0
_LINE = re.compile(r"^([A-Za-z_:][\w:]*)(\{[^}]*\})?\s+([-+0-9.eE]+)\s*$")


def parse_sent(text):
    """{channel (str): kbps} from Prometheus text; empty when nothing fits."""
    sent = {}
    for raw in str(text or "").splitlines():
        match = _LINE.match(raw.strip())
        if not match:
            continue
        name, labels, value = match.group(1).lower(), match.group(2) or "", match.group(3)
        if "venc" not in name or "bitrate" not in name:
            continue
        label = re.search(r'(?:chn|channel|ch|venc|stream)\s*=\s*"(\d+)"', labels)
        digit = re.search(r"venc_?(\d+)", name)
        channel = label.group(1) if label else (digit.group(1) if digit else "0")
        try:
            kbps = float(value)
        except ValueError:
            continue
        if "bps" in name and "kbps" not in name and "mbps" not in name:
            kbps /= 1000.0
        elif "mbps" in name:
            kbps *= 1000.0
        if kbps >= 0:
            sent[channel] = int(round(kbps))
    return sent


class CameraMetrics(QObject):
    """The active camera's sent bitrate per channel, from its agent's reports; a timer forgets a stale number."""

    changed = Signal()

    def __init__(self, devices, connections, clock=time.monotonic, every_ms=POLL_MS):
        super().__init__()
        self._devices, self._connections, self._clock = devices, connections, clock
        self._sent, self._at, self._camera = {}, 0.0, ""
        self._timer = QTimer(self)
        self._timer.setInterval(every_ms)
        self._timer.timeout.connect(self.poll)

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def take_agent_report(self, report):
        """Our agent on the camera reads the encoder's numbers there and sends them with its status (2×/s)."""
        sent = (report or {}).get("sent") or {}
        if not (report or {}).get("metricsOk") or not sent:
            return
        self._check_camera()
        if sent != self._sent:
            self._sent, self._at = dict(sent), self._clock()
            self.changed.emit()
        else:
            self._at = self._clock()

    def _check_camera(self):
        camera = getattr(self._devices, "activeId", "") or ""
        if camera != self._camera:  # another camera: its numbers start afresh
            self._camera = camera
            if self._sent:
                self._sent = {}
                self.changed.emit()

    @Slot()
    def poll(self):
        self._check_camera()
        if self._sent and self._clock() - self._at > STALE_S:
            self._sent = {}
            self.changed.emit()

    @Property("QVariantMap", notify=changed)
    def sent(self):
        """{channel: kbps the camera sends}; empty when unknown."""
        return dict(self._sent)
