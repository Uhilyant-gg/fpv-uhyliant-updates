"""How much the camera amplifies its sensor now, and how strongly «Чіткість відео» may sharpen (Тести 2.1.3, item 17).

The owner saw «invisible worms» on a still wall in a dark room: sensor noise at a gain of ≈85× (isp_again ≈ 86780).
Pixels changing between frames 1 s apart, «Чіткість відео» off / on: 0.2 / 1.0 % at 100 kbit/s, 11.6 / 17.6 % at
2 Mbit/s, 18.9 / 37.5 % at 4 Mbit/s — the sharpening roughly doubled the noise. So the sharpening follows the gain:
full up to FULL_GAIN (daylight, a lit room), nothing from NONE_GAIN (dark), evenly on a log scale between.

The gain comes from Waybeam's own AE report (``/api/v1/ae``, through our agent's encoder bridge: Waybeam listens on
127.0.0.1 only). The agent passes back ≤600 bytes of an answer that is longer, so it is read as text: the first
part holds ``exposure_info.long_sensor_gain_x1024`` and ``long_isp_gain_x1024`` (the AE's exposure now), else
``sensor_plane.sensor_gain_x1024`` × ``comp_gain_x1024``. Only the active camera, only Uhiles, every POLL_S; an
image whose Waybeam has no AE report answers 404/501 and is asked again only after UNSUPPORTED_S. Unknown gain =
full sharpening, as before.
NOT verified on the real SSC30KQ (the AE report's first 600 bytes there, the thresholds against the owner's eye).
"""

from __future__ import annotations

import math
import re
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

AE = "/api/v1/ae"
POLL_S = 5.0
UNSUPPORTED_S = 300.0
FULL_GAIN = 8.0  # × (sensor × ISP): up to here the sharpening is whole
NONE_GAIN = 64.0  # from here none: what it would sharpen is mostly noise
STEP = 0.1  # the strength moves in tenths: the shader is not told every small change

_LONG = re.compile(r'"long_sensor_gain_x1024"\s*:\s*(\d+)\s*,\s*"long_isp_gain_x1024"\s*:\s*(\d+)')
_PLANE = re.compile(r'"sensor_gain_x1024"\s*:\s*(\d+)\s*,\s*"comp_gain_x1024"\s*:\s*(\d+)')


def parse_gain(text: str) -> float:
    """The total gain (×) from the AE report's text (cut short or whole); 0 = not in it."""
    text = str(text or "")
    for pattern in (_LONG, _PLANE):
        match = pattern.search(text)
        if match:
            sensor, isp = (int(v) for v in match.groups())
            if sensor > 0:
                return sensor / 1024.0 * max(isp, 1024) / 1024.0
    return 0.0


def sharpen_for(gain: float) -> float:
    """How much of «Чіткість відео» suits this gain: 1 (all) … 0 (none); unknown gain (0) = 1."""
    if not gain or gain <= FULL_GAIN:
        return 1.0
    if gain >= NONE_GAIN:
        return 0.0
    share = (math.log(NONE_GAIN) - math.log(gain)) / (math.log(NONE_GAIN) - math.log(FULL_GAIN))
    return round(round(share / STEP) * STEP, 2)


class CameraGain(QObject):
    changed = Signal()
    _read = Signal(str, float, int)  # device, gain, HTTP status (from the worker)

    def __init__(self, devices, connections, agent, run_async=True, poll_ms=int(POLL_S * 1000), clock=time.monotonic):
        super().__init__()
        self._devices = devices
        self._connections = connections
        self._agent = agent
        self._run_async = run_async
        self._clock = clock
        self._gain = 0.0
        self._device = ""
        self._busy = False
        self._unsupported_until: dict[str, float] = {}
        self._read.connect(self._apply)
        self._timer = QTimer(self)
        self._timer.setInterval(max(poll_ms, 1))
        self._timer.timeout.connect(self.tick)
        if poll_ms > 0:
            self._timer.start()

    @Property(float, notify=changed)
    def gain(self):
        """The camera's total gain now (×); 0 = not known."""
        return self._gain

    @Property(float, notify=changed)
    def sharpen(self):
        """«Чіткість відео»'s strength for this picture, 0…1 (1 when the gain is not known)."""
        return sharpen_for(self._gain)

    @Property(str, notify=changed)
    def note(self):
        """One line under the switch: said only while the sharpening is held back."""
        share = sharpen_for(self._gain)
        if share >= 1.0:
            return ""
        what = "вимкнено" if share <= 0 else f"послаблено до {round(share * 100)} %"
        return f"Зараз {what}: темно, камера підсилює сигнал у {round(self._gain)} разів — підкреслювався б шум"

    @Slot()
    def tick(self):
        device = getattr(self._devices, "activeId", "") or ""
        if device != self._device:
            self._device = device
            if self._gain:
                self._gain = 0.0
                self.changed.emit()
        if not device or self._busy or self._clock() < self._unsupported_until.get(device, 0.0):
            return
        try:
            host = self._connections.control_host(device)
        except Exception:  # noqa: BLE001 - no address yet
            host = ""
        text_of = getattr(self._agent, "encoder_text", None)
        if not host or text_of is None or not self._agent.runs_ours_at(host):
            return
        self._busy = True

        def work():
            status, gain = 0, 0.0
            try:
                status, body = text_of(host, AE)
                gain = parse_gain(body) if 200 <= status < 300 else 0.0
            except Exception:  # noqa: BLE001 - asked again at the next tick
                status = 0
            self._read.emit(device, gain, int(status or 0))

        if self._run_async:
            threading.Thread(target=work, name="camera-gain", daemon=True).start()
        else:
            work()

    def _apply(self, device, gain, status):
        self._busy = False
        if status in (404, 501):
            self._unsupported_until[device] = self._clock() + UNSUPPORTED_S
        if device != (getattr(self._devices, "activeId", "") or "") or not status:
            return  # another camera now, or no answer: the last known gain stays
        # An answer without a gain (an error, another Waybeam): not known, full sharpening.
        if abs(gain - self._gain) >= 0.05 * max(self._gain, 1.0) or (gain == 0.0) != (self._gain == 0.0):
            self._gain = gain
            self.changed.emit()
