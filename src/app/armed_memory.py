"""«The drone is armed», also when it is heard no more.

After «Вийти» with the motors on the flight controller's data end, and about 3 s later ``armed`` is not known. Not
known is not disarmed: as Main.qml's mayBeArmed(), a drone last seen armed still flies. Until it is seen disarmed or
another station of the group flies it, and not for ever: LONGEST_S after it was last seen armed it is let go (it landed
out of sight or its battery is off)."""

from __future__ import annotations

import time

LONGEST_S = 3600  # longer than a battery's flight
# Said wherever such a drone holds something back (update, account, server, group): both ways out of it.
SILENT = (
    "Востаннє мотори дрона були увімкнені, а тепер він мовчить. Якщо він уже на землі, відкрийте цю камеру ще раз з "
    "вимкненими моторами або закрийте й відкрийте станцію"
)


class ArmedMemory:
    def __init__(self, telemetry, whose, elsewhere, clock=time.monotonic):
        """telemetry: what the flight controller says; whose() -> the camera whose controller is heard now, "" = not
        known; elsewhere(camera) -> another station flies it."""
        self._telemetry, self.whose, self._elsewhere, self._clock = telemetry, whose, elsewhere, clock
        self._seen = None  # (camera, when it was last seen armed)
        self._camera, self._since = "", None  # the last whose(), and since when it is another one
        self._source = ""  # the camera whose word the last one was
        self._heard = False  # seen armed by the last word, not only remembered

    def note(self):
        """At every word of the flight controller."""
        words = self._telemetry.telemetry or {}
        armed, at = words.get("armed"), words.get("armedAt")
        camera = self.whose()
        if camera and camera != self._camera:
            self._since = self._clock() if self._camera else None
            self._camera = camera
        if at is None or self._since is None or at > self._since:  # else still the last word of the camera before
            self._source = self._camera
        theirs = armed is True and bool(self._source and self._elsewhere(self._source))
        self._heard = armed is True and not theirs
        if self._heard:
            self._seen = (self._source, self._clock())
        elif (theirs or armed is False) and self._source == self.device():
            self._seen = None

    def device(self) -> str:
        """The camera of the armed drone, "" = none or not known."""
        return self._seen[0] if self._seen else ""

    def flies(self) -> bool:
        self.note()
        if self._seen is None:
            return False
        device, at = self._seen
        if self._clock() - at > LONGEST_S or (device and self._elsewhere(device)):
            self._seen = None
        return self._seen is not None

    def silent(self) -> bool:
        """It flies only by what was last heard: «вимкніть мотори» does not help, SILENT does."""
        return self.flies() and not self._heard
