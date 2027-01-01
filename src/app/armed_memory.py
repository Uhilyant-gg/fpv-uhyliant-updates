"""«The drone is armed», also when it is heard no more.

After «Вийти» with the motors on the flight controller's data end, and about 3 s later ``armed`` is not known. Not
known is not disarmed: as Main.qml's mayBeArmed(), a drone last seen armed still flies. Until it is seen disarmed or
another station of the group flies it, and not for ever: LONGEST_S after it was last seen armed it is let go (it landed
out of sight or its battery is off)."""

from __future__ import annotations

import time

LONGEST_S = 3600  # longer than a battery's flight


class ArmedMemory:
    def __init__(self, telemetry, active, elsewhere, clock=time.monotonic):
        """telemetry: what the flight controller says; active() -> the camera on the screen now, "" at home;
        elsewhere(camera) -> another station flies it."""
        self._telemetry, self._active, self._elsewhere, self._clock = telemetry, active, elsewhere, clock
        self._seen = None  # (camera, when it was last seen armed)

    def note(self):
        """At every word of the flight controller."""
        armed = (self._telemetry.telemetry or {}).get("armed")
        device = self._active() or self.device()
        if armed is True:
            self._seen = (device, self._clock())
        elif armed is False and device == self.device():
            self._seen = None

    def device(self) -> str:
        """The camera of the armed drone, "" = none or not known."""
        return self._seen[0] if self._seen else ""

    def flies(self) -> bool:
        self.note()
        if self._seen is None or (self._telemetry.telemetry or {}).get("armed") is True:
            return self._seen is not None
        device, at = self._seen
        if self._clock() - at > LONGEST_S or (device and self._elsewhere(device)):
            self._seen = None
        return self._seen is not None
