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

    What this station flies itself is ours always. A camera it opened only to watch (only_watches) is another pilot's,
    also after «Вийти»; not known whether it steered = it did. That flight of his ends when the drone is seen disarmed,
    when a list of the group from after the watching names nobody, or LONGEST_S after it. After «Вийти» our own stays
    ours until the group says another pilot took it since: a list from before, or a lock on the flight given before,
    says nothing (a takeover the group has not followed yet). For any other camera: the camera's own fresh word, and the
    group's list while it is fresh."""

    def __init__(self, account, devices, group, clock=time.monotonic):
        self._account, self._devices, self._group, self._clock = account, devices, group, clock
        # only_watches(camera) -> this station opened it and another one is known to fly it (camera_agent, startup_cameras)
        self.only_watches = lambda camera: False
        # flown_elsewhere(camera) -> the camera itself has said just now that another station flies it (camera_agent). Not
        # asked for one this station flew last: its armed drone without a pilot looks the same there.
        self.flown_elsewhere = lambda camera: False
        self._flown = ""  # the camera open in flight now
        self._ours = {}  # each camera opened in flight -> when we last flew it, None = last time we only watched
        self._watched_at = {}  # ... and when that was
        self._landed = set()  # cameras whose last word was «disarmed»

    def __call__(self, camera) -> bool:
        flown = self._devices.activeId if self._account.inFlight else ""
        if self._ours.get(self._flown) is not None:
            self._ours[self._flown] = self._clock()
        if self._flown:
            self._watched_at[self._flown] = self._clock()  # open until this moment, as far as is known
        if flown:
            self._ours[flown] = None if self._asks(self.only_watches, flown) else self._clock()
            self._watched_at[flown] = self._clock()
        self._flown = flown
        # Asked from the screen's thread and from workers: each word is read once, the other one may take it away meanwhile.
        ours = self._ours.get(camera, "")  # "" = not opened here
        if camera != flown and ours is None and self._his_flight_ended(camera):
            self._ours.pop(camera, None)
            ours = ""
        if ours is None:
            return True
        if ours != "":
            return camera != flown and bool(self._group.flown_since(camera, ours))
        return bool(self._group.flying_now(camera)) or self._asks(self.flown_elsewhere, camera)

    def heard(self, camera, armed):
        """The flight controller's word about this camera's drone; not known says nothing."""
        if armed is True:
            self._landed.discard(camera)
        elif armed is False:
            self._landed.add(camera)

    def _his_flight_ended(self, camera) -> bool:
        if self._asks(self.flown_elsewhere, camera):
            return False
        at = self._watched_at.get(camera, self._clock())
        return (
            camera in self._landed or self._clock() - at > LONGEST_S or bool(self._group.nobody_flies_since(camera, at))
        )

    @staticmethod
    def _asks(word, camera) -> bool:
        try:
            return bool(word(camera))
        except Exception:  # noqa: BLE001 - in doubt the drone is ours
            return False


def of_station(telemetry, account, devices, group, clock=time.monotonic):
    """The memory as the station uses it (startup_cameras)."""

    def name(camera):
        return next((str(x.get("name") or "") for x in devices.items if x.get("id") == camera), "")

    return ArmedMemory(telemetry, lambda: devices.activeId, Elsewhere(account, devices, group, clock), clock, name=name)


class ArmedMemory:
    def __init__(self, telemetry, whose, elsewhere, clock=time.monotonic, name=lambda camera: ""):
        """telemetry: what the flight controller says; whose() -> the camera whose controller is heard now, "" = not
        known; elsewhere(camera) -> another station flies it; name(camera), for the person."""
        self._name = name
        self._telemetry, self.whose, self.elsewhere, self._clock = telemetry, whose, elsewhere, clock
        self._seen = None  # (camera, when it was last seen armed)
        self._camera, self._since = "", None  # the last whose(), and since when it is another one
        self._source = ""  # the camera whose word the last one was
        self._heard = False  # seen armed by the last word, not only remembered
        self._down = {}  # camera -> when its drone was last heard disarmed, if that was its last word
        self._lost = {}  # camera open in flight -> since when its flight controller is heard no more
        self._opened = whose
        # After that only these tell an unplugged battery from a drone that may have been armed unheard (startup_cameras):
        self.arm_on = lambda camera: False  # steered from here with the radio's ARM switch on
        self.alive_at = lambda camera: float("-inf")  # when the camera's agent answered last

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
        hear = getattr(self.elsewhere, "heard", None)
        if self._source and hear is not None:
            hear(self._source, armed)
        if self._source and armed is False:
            self._down[self._source] = self._clock()
        elif armed is True:
            self._down.pop(self._source, None)
        if armed is not None:
            self._lost.pop(self._source, None)
        elif self._source and self._source == self._opened():  # after «Вийти» the data end by themselves
            self._lost.setdefault(self._source, self._clock())
        self._doubt(self._source)
        # Asked at every word, not only an armed one: so it learns when our own flight ended.
        elsewhere = bool(self._source and self.elsewhere(self._source))
        theirs = armed is True and elsewhere
        self._heard = armed is True and not theirs
        if self._heard:
            self._seen = (self._source, self._clock())
        elif (theirs or armed is False) and self._source == self.device():
            self._seen = None

    def _doubt(self, camera):
        """«Disarmed» is no longer known: the data ended in flight, yet the battery is on or the ARM switch too. Only
        while the camera is open: the home screen may read a landed one again, with a new battery."""
        lost = self._lost.get(camera) if camera == self._opened() else None
        if lost is not None and (self.arm_on(camera) or self.alive_at(camera) > lost + 1):
            self._down.pop(camera, None)

    def device(self) -> str:
        """The camera of the armed drone, "" = none or not known."""
        return self._seen[0] if self._seen else ""

    def flies(self) -> bool:
        self.note()
        if self._seen is None:
            return False
        device, at = self._seen
        if self._clock() - at > LONGEST_S or (device and self.elsewhere(device)):
            self._seen = None
        return self._seen is not None

    def over(self, camera, since) -> bool:
        """This station's flight with the camera, begun at ``since``, is known to be over: the last word about its motors
        in it, or after it, was «disarmed» (an unplugged battery takes nothing back, _doubt), or another station flies it. Armed
        or never heard = not known: the drone may still fly."""
        self.note()
        self._doubt(camera)
        return self._down.get(camera, float("-inf")) >= since or bool(self.elsewhere(camera))

    def silent(self) -> str:
        """It flies only by what was last heard: «вимкніть мотори» does not help, this text does. "" = no such drone."""
        return silent_text(self._name(self.device())) if self.flies() and not self._heard else ""
