"""Where the drone's coordinates come from, and whether «GPS: немає фіксу» is a problem at all (owner 2026-12-10,
«А + Б + Starlink»).

- А: a drone WITHOUT a GPS is told by the station itself: the flight controller's own sensor list says no GPS
  (MSP_STATUS sensors bit 3, MAVLink SYS_STATUS sensor 0x20), or its data have no GPS part at all (CRSF without a GPS
  frame), or MAVLink says «NO_GPS» (fix type 0) the whole time. Then there is no amber «GPS: немає фіксу» and the map
  does not wait for the flight controller's coordinates. Once a GPS shows up (sensor, satellites, a fix) it is
  watched again for the rest of the connection.
- Б: «Не вважати за проблему» beside the GPS warning in «Обладнання»: for this drone only, kept (ACCOUNT_DATA/
  gps-ignore.json); given back in the camera's ⚙.
- Starlink: no GPS fix but the Starlink dish on the drone gives its position → the drone and its take-off point on
  the map come from it (flight_track.fallback), no warning, «джерело: Starlink» beside the coordinates. Neither →
  one plain line why, and what might help.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

# The flight controller's data must have come this long before «no GPS» is said (its sensor list may come late).
DECIDE_AFTER_S = 5.0
TICK_MS = 1000
NO_GPS_TEXT = "дрон без GPS"


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None


def gps_seen(tel: dict) -> bool:
    """Something of a GPS is there: the controller lists it, sees satellites or has a fix."""
    fix, sats = _num(tel.get("gpsFix")), _num(tel.get("satellites"))
    return tel.get("gpsPresent") is True or (fix is not None and fix >= 2) or (sats is not None and sats > 0)


def says_no_gps(tel: dict) -> bool:
    """This sample says «there is no GPS» (not merely «no fix yet»)."""
    present = tel.get("gpsPresent")
    if present is False:
        return True
    if present is None and tel.get("gpsFix") is None:
        return True  # no GPS part in the data at all (CRSF without a GPS frame, MSP/MAVLink not sending it)
    # MAVLink GPS_FIX_TYPE_NO_GPS = 0 (1 = a GPS without a fix)
    return present is None and tel.get("provider") == "MAVLink" and _num(tel.get("gpsFix")) == 0


def has_fix(tel: dict) -> bool:
    fix = _num(tel.get("gpsFix"))
    return (
        fix is not None
        and fix >= 2
        and _num(tel.get("latitude")) is not None
        and _num(tel.get("longitude")) is not None
        and (tel.get("freshness") or {}).get("latitude") is not False
    )


class GpsSource(QObject):
    changed = Signal()

    def __init__(
        self,
        telemetry,
        devices,
        starlink_position,
        starlink_seen=lambda: False,
        path: Path | None = None,
        clock=time.monotonic,
        timer=True,
    ):
        super().__init__()
        self._telemetry = telemetry  # () -> the normalized telemetry dict
        self._devices = devices
        self._starlink_position = starlink_position  # () -> {lat, lon, alt} or {}
        self._starlink_seen = starlink_seen  # () -> a dish answers on this drone
        self._path = path
        self._clock = clock
        self._ignored = self._load()
        self._device = ""
        self._since = None  # when the flight controller's data first came in this connection
        self._seen = False  # a GPS was seen in this connection: watched again for good
        self._no_gps = False
        self._state = {}
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()

    # --- storage -------------------------------------------------------------------------------------------------
    def _load(self) -> set:
        if not self._path or not Path(self._path).exists():
            return set()
        try:
            data = json.loads(Path(self._path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        return {str(x) for x in (data.get("ignored") or []) if x}

    def _save(self):
        if not self._path:
            return
        try:
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            tmp = Path(str(self._path) + ".tmp")
            tmp.write_text(json.dumps({"ignored": sorted(self._ignored)}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._path)
        except OSError:
            pass

    # --- judging -------------------------------------------------------------------------------------------------
    def _active(self) -> str:
        return str(getattr(self._devices, "activeId", "") or "")

    def tick(self):
        device = self._active()
        if device != self._device:
            self._device, self._since, self._seen, self._no_gps = device, None, False, False
        tel = dict(self._telemetry() or {})
        live = tel.get("connected") is True and tel.get("health") != "stale"
        if not live:
            self._since = None if tel.get("connected") is not True else self._since
        else:
            if self._since is None:
                self._since = self._clock()
            if gps_seen(tel):
                self._seen = True
            self._no_gps = (not self._seen and self._clock() - self._since >= DECIDE_AFTER_S and says_no_gps(tel)) or (
                tel.get("gpsPresent") is False and not has_fix(tel)
            )
        state = self.judge(tel, live)
        if state != self._state:
            self._state = state
            self.changed.emit()
        return state

    def judge(self, tel: dict, live: bool) -> dict:
        dish = dict(self._starlink_position() or {})
        dish_ok = _num(dish.get("lat")) is not None and _num(dish.get("lon")) is not None
        fix = live and has_fix(tel)
        ignored = bool(self._device) and self._device in self._ignored
        if fix:
            source = "gps"
        elif dish_ok:
            source = "starlink"
        else:
            source = ""
        # The GPS warnings stay quiet: no GPS on this drone, the pilot said so, or Starlink gives the position.
        quiet = self._no_gps or ignored or source == "starlink"
        if source == "starlink":
            text = ("дрон без GPS" if self._no_gps else "GPS без фіксу") + " · координати — від антени Starlink"
        elif self._no_gps:
            if self._starlink_seen():
                text = (
                    "дрон без GPS; антена Starlink координат не дає — можливо, треба дозволити розташування "
                    "в локальній мережі в додатку Starlink"
                )
            else:
                text = "дрон без GPS: координат немає — потрібен GPS-модуль на польотнику або антена Starlink на дроні"
        elif ignored and not fix:
            text = "GPS не вважається проблемою для цього дрона"
        else:
            text = ""
        return {
            "noGps": self._no_gps,
            "ignored": ignored,
            "source": source,
            "quiet": quiet,
            "text": text,
            "lat": _num(dish.get("lat")) if source == "starlink" else None,
            "lon": _num(dish.get("lon")) if source == "starlink" else None,
        }

    def fallback(self):
        """(lat, lon) from Starlink while the drone has no GPS fix (flight_track's trail and take-off point)."""
        s = self._state or {}
        return (s["lat"], s["lon"]) if s.get("source") == "starlink" and s.get("lat") is not None else None

    # --- QML -----------------------------------------------------------------------------------------------------
    @Property(bool, notify=changed)
    def noGps(self):
        return bool(self._state.get("noGps"))

    @Property(bool, notify=changed)
    def ignored(self):
        return bool(self._state.get("ignored"))

    @Property(bool, notify=changed)
    def quiet(self):
        return bool(self._state.get("quiet"))

    @Property(str, notify=changed)
    def source(self):
        return str(self._state.get("source") or "")

    @Property(str, notify=changed)
    def text(self):
        return str(self._state.get("text") or "")

    @Slot(str, result=bool)
    def ignoredFor(self, device_id):
        return str(device_id) in self._ignored

    @Slot(str, bool)
    def setIgnoredFor(self, device_id, on):
        device_id = str(device_id or "")
        if not device_id or (device_id in self._ignored) == bool(on):
            return
        if on:
            self._ignored.add(device_id)
        else:
            self._ignored.discard(device_id)
        self._save()
        self.tick()
        self.changed.emit()

    @Slot(bool)
    def setIgnored(self, on):
        """«Не вважати за проблему» for the drone in flight."""
        self.setIgnoredFor(self._active(), on)

    def forget(self, device_id):
        self.setIgnoredFor(device_id, False)
