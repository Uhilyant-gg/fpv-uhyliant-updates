"""The camera's intra refresh, for the station's clean picture (owner, 2026-12-07: the best option for the 1 Hz stutter).

Our firmware's Waybeam (resilience «uhyliant») sends no periodic full frames: a stripe of intra blocks sweeps the
picture instead, and a full frame comes only at the start and when the station asks. The relay (rtp_relay) heals
a lost packet with that wave only when it knows how many frames one wave takes; this asks the active camera
(GET /api/v1/intra/status through our agent's encoder bridge) every few seconds and tells the active video's relay.
A camera without it (majestic, our firmware before 0.2.3, intra refresh off) keeps the old way: the relay waits for
a full frame. NOT verified on the real SSC30KQ (test day: «Тести»).
"""

from __future__ import annotations

import math
import threading
import time

import encoder_access
from PySide6.QtCore import QObject, QTimer, Signal

PATH = "/api/v1/intra/status"
POLL_MS = 10_000
KNOWN_S = 60.0
KEEP = "keep"  # the camera did not answer: what was known stays  # a wave once known changes only with the camera's settings: asked again once a minute


def wave_frames(answer) -> int | None:
    """Frames one wave takes, from the camera's answer; None when intra refresh is off or the answer is odd."""
    data = (answer or {}).get("data") if isinstance(answer, dict) else None
    if not isinstance(data, dict) or not data.get("active") or str(data.get("mode") or "off") == "off":
        return None
    try:
        rows = int(data.get("total_rows") or 0)
        lines = int(((data.get("lines") or {}).get("effective")) or 0)
    except (TypeError, ValueError):
        return None
    if rows <= 0 or lines <= 0:
        return None
    return max(1, math.ceil(rows / lines))


class CameraRefresh(QObject):
    _got = Signal(str, object)  # camera id, frames per wave (or None)

    def __init__(self, devices, connections, agent, run_async=True, poll_ms=POLL_MS, clock=time.monotonic):
        super().__init__()
        self._clock = clock
        self._asked: dict[str, tuple[float, int]] = {}
        self._devices = devices
        self._connections = connections
        self._agent = agent
        self._run_async = run_async
        self._frames: dict[str, int | None] = {}
        self._busy = False
        self._got.connect(self._take)
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.refresh)
        if poll_ms > 0:
            self._timer.start()

    def refresh(self):
        camera = getattr(self._devices, "activeId", "") or ""
        self._apply(camera)
        if self._busy or not camera:
            return
        host = self._connections.control_host(camera)
        if not encoder_access.may_ask(self._agent, host):
            # The agent is silent (the camera restarts, owner's drone 2026-12-10): its wave stays as last known, so
            # the relay keeps healing the picture by it the moment the video comes back; asked again then.
            return
        relay = id(self._connections.relay_for(camera))  # a new video (reconnect) is asked again at once
        at, seen = self._asked.get(camera, (-1e9, None))
        if self._frames.get(camera) is not None and seen == relay and self._clock() - at < KNOWN_S:
            return
        self._asked[camera] = (self._clock(), relay)
        self._busy = True

        def work():
            try:
                answer = self._agent.encoder_json(host, PATH)
            except Exception:  # noqa: BLE001 - no answer
                answer = None
            # No answer (the camera still starting, the bridge busy): the last known wave stays, asked again in
            # POLL_MS. Only the camera's own answer changes it (404 of an older image, intra refresh off: the old way).
            self._got.emit(camera, KEEP if answer is None else wave_frames(answer))

        if self._run_async:
            threading.Thread(target=work, name="camera-refresh", daemon=True).start()
        else:
            work()

    def _take(self, camera, frames):
        self._busy = False
        if frames == KEEP:
            if self._frames.get(camera) is not None:
                self._asked[camera] = (-1e9, None)  # known, but not confirmed: asked again at the next poll
                self._apply(camera)
                return
            frames = None
        self._frames[camera] = frames
        self._apply(camera)

    def _apply(self, camera):
        """The active camera's video relay gets its wave (a new relay after a reconnect too)."""
        if not camera or camera != (getattr(self._devices, "activeId", "") or ""):
            return
        relay = self._connections.relay_for(camera)
        if relay is not None and hasattr(relay, "set_refresh"):
            frames = self._frames.get(camera)
            if getattr(relay, "refresh_frames", None) != frames:
                relay.set_refresh(frames)
