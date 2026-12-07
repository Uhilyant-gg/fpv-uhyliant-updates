"""What the camera really sends (owner, 2.0.45): majestic's /metrics, read without a login.

The flight bar shows how many Mbit/s reach the station; with the camera's own number beside it the pilot
sees whether the bitrate is lost on the way («камера шле 4,0 — доходить 3,2»). majestic gives Prometheus
text such as `venc0_bitrate_kbps 4012` or `venc_bitrate_kbps{chn="0"} 4012`; the station reads any line
whose name says venc + bitrate, the channel from the name's digit or a label. Older firmware without
/metrics simply shows nothing. NOT verified on the real SSC30KQ (the exact names may differ).
"""

import http.client
import re
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot


POLL_MS = 2000
STALE_S = 8.0
AGENT_FRESH_S = 3.0  # the agent's numbers newer than this: no /metrics polling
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


def fetch(host, timeout=1.5):
    connection = http.client.HTTPConnection(host, 80, timeout=timeout)
    try:
        connection.request("GET", "/metrics")
        response = connection.getresponse()
        body = response.read(256 * 1024).decode("utf-8", "replace")
        return parse_sent(body) if response.status == 200 else {}
    finally:
        connection.close()


class CameraMetrics(QObject):
    """The active camera's sent bitrate per channel, polled in the background every 2 s."""

    changed = Signal()
    _fetched = Signal(str, object)

    def __init__(self, devices, connections, fetcher=fetch, run_async=True, clock=time.monotonic, every_ms=POLL_MS):
        super().__init__()
        self._devices, self._connections, self._fetcher = devices, connections, fetcher
        self._run_async, self._clock = run_async, clock
        self._sent, self._at, self._busy, self._polled = {}, 0.0, False, ""
        self._agent_at = -1e9  # when our agent on the camera last gave the numbers
        self._fetched.connect(self._on_fetched)
        self._timer = QTimer(self)
        self._timer.setInterval(every_ms)
        self._timer.timeout.connect(self.poll)

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def _host(self):
        device = getattr(self._devices, "activeId", "") or ""
        try:
            return self._connections.control_host(device) if device else ""
        except Exception:  # noqa: BLE001 - no address yet
            return ""

    def _ours(self) -> bool:
        device = getattr(self._devices, "activeId", "") or ""
        item = next((x for x in list(getattr(self._devices, "items", []) or []) if x.get("id") == device), {})
        return bool(((item.get("openipcIdentity") or {}).get("prepared") or {}).get("ours"))

    def take_agent_report(self, report):
        """Our agent on the camera reads /metrics there and sends the numbers with its status (2×/s): while it
        does, the station does not poll /metrics over the network."""
        sent = (report or {}).get("sent") or {}
        if not (report or {}).get("metricsOk") or not sent:
            return
        self._agent_at = self._clock()
        if sent != self._sent:
            self._sent, self._at = dict(sent), self._clock()
            self.changed.emit()
        else:
            self._at = self._clock()

    @Slot()
    def poll(self):
        if self._busy:
            return
        if self._clock() - self._agent_at < AGENT_FRESH_S:
            return  # the agent gives the numbers
        host = "" if self._ours() else self._host()  # Waybeam: no /metrics from the LAN, the agent counts it
        if host != self._polled:  # another camera: its numbers start afresh
            self._polled = host
            if self._sent:
                self._sent = {}
                self.changed.emit()
        if not host:
            self._on_fetched("", {})
            return
        self._busy = True

        def work():
            try:
                sent = self._fetcher(host)
            except Exception:  # noqa: BLE001 - no /metrics, no camera: nothing to show
                sent = {}
            self._fetched.emit(host, sent)

        if self._run_async:
            threading.Thread(target=work, name="camera-metrics", daemon=True).start()
        else:
            work()

    @Slot(str, object)
    def _on_fetched(self, host, sent):
        self._busy = False
        if host != self._polled:
            return  # an answer from the camera that was active before
        if sent:
            self._sent, self._at = dict(sent), self._clock()
        elif self._sent and self._clock() - self._at > STALE_S:
            self._sent = {}
        else:
            return
        self.changed.emit()

    @Property("QVariantMap", notify=changed)
    def sent(self):
        """{channel: kbps the camera sends}; empty when unknown."""
        return dict(self._sent)
