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


def silent_text(name="") -> str:
    """SILENT with the camera's name, as on the home screen, where it is known."""
    if not name:
        return SILENT
    return SILENT.replace("мотори дрона", f"мотори дрона «{name}»").replace("цю камеру", f"камеру «{name}»")


class Elsewhere:
    """elsewhere(camera): does another station fly it? In doubt it does not: our own armed drone counts as flying.

    What this station flies itself is ours always. After «Вийти» it stays ours until the group says another pilot took it
    since: a list from before, or a lock on the flight given before, says nothing (a takeover the group has not followed
    yet). For any other camera: the group's list while it is fresh."""

    def __init__(self, account, devices, group, clock=time.monotonic):
        self._account, self._devices, self._group, self._clock = account, devices, group, clock
        self._flown, self._ours = "", {}  # the camera flown by us now; each camera -> when we last flew it

    def __call__(self, camera) -> bool:
        flown = self._devices.activeId if self._account.inFlight else ""
        for mine in filter(None, (self._flown, flown)):
            self._ours[mine] = self._clock()
        self._flown = flown
        if camera == flown:
            return False
        if camera in self._ours:
            return bool(self._group.flown_since(camera, self._ours[camera]))
        return bool(self._group.flying_now(camera))


def of_station(telemetry, account, devices, group, clock=time.monotonic):
    """The memory as the station uses it (startup_cameras)."""

    def name(camera):
        return next((str(x.get("name") or "") for x in devices.items if x.get("id") == camera), "")

    return ArmedMemory(
        telemetry, lambda: devices.activeId, Elsewhere(account, devices, group, clock), clock, name=name
    )


class ArmedMemory:
    def __init__(self, telemetry, whose, elsewhere, clock=time.monotonic, name=lambda camera: ""):
        """telemetry: what the flight controller says; whose() -> the camera whose controller is heard now, "" = not
        known; elsewhere(camera) -> another station flies it; name(camera), for the person."""
        self._name = name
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
        # Asked at every word, not only an armed one: so it learns when our own flight ended.
        elsewhere = bool(self._source and self._elsewhere(self._source))
        theirs = armed is True and elsewhere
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

    def silent(self) -> str:
        """It flies only by what was last heard: «вимкніть мотори» does not help, this text does. "" = no such drone."""
        return silent_text(self._name(self.device())) if self.flies() and not self._heard else ""
