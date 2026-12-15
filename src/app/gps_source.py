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

import time
from pathlib import Path

from json_store import read_json_dict, write_json_atomic

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

# The flight controller's data must have come this long before «no GPS» is said (its sensor list may come late).
DECIDE_AFTER_S = 5.0
# The GPS values a live controller sent last are kept this long when a sample lacks them (a polled answer came late):
# the GPS state never flickers to «no data» between two answers (owner's drone 2026-12-10: amber ↔ green).
HOLD_S = 10.0
GPS_KEYS = ("gpsFix", "satellites", "hdop", "gpsPresent", "latitude", "longitude")
TICK_MS = 1000
NO_GPS_TEXT = "немає модуля GPS"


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


def _fix_words(tel: dict) -> str:
    """«немає фіксу · супутників 0 · точність HDOP 1,2» — what the controller says of its GPS, for the line's value."""
    fix = _num(tel.get("gpsFix"))
    if fix is None:
        return "польотник не надсилає дані GPS"
    parts = ["немає фіксу" if fix <= 1 else ("2D" if fix == 2 else "3D-фікс")]
    sats, hdop = _num(tel.get("satellites")), _num(tel.get("hdop"))
    if sats is not None and sats >= 0:
        parts.append(f"супутників {int(sats)}")
    if hdop is not None and hdop >= 0:
        parts.append(f"точність HDOP {hdop:.1f}".replace(".", ","))
    return " · ".join(parts)


def verdict(
    tel: dict, live: bool, quiet: bool, source: str, text: str = "", had_fix: bool = False, ignored: bool = False
) -> dict:
    """THE one decision on the drone's GPS: «Обладнання» (line, dot, the «Дрон» header), the flight bar, the
    preflight check and «ARM» all take it from here. level: ok (green) / warn (amber) / off (grey); brief: the bar's
    words; value: the line's text.

    Owner 2026-12-10: no GPS module, or no fix on the ground (indoors, 0 satellites) = steady GREY, never a warning.
    Amber only for a real problem: the fix this drone had in this connection is lost, or it flies (armed) without a
    fix. «Не вважати за проблему» silences those too."""
    fix = _num(tel.get("gpsFix")) if live else None
    value = text or (_fix_words(tel) if live else "польотник не надсилає дані GPS")
    if fix is not None and fix >= 3:
        return {"level": "ok", "brief": "", "value": value}
    if live and not ignored and source != "starlink":
        if had_fix and (fix is not None or tel.get("gpsPresent") is False):
            return {"level": "warn", "brief": "GPS: фікс втрачено", "value": "фікс втрачено · " + _fix_words(tel)}
        if tel.get("armed") is True and not quiet:
            return {"level": "warn", "brief": "GPS: політ без фіксу", "value": value}
    return {"level": "ok" if quiet and source == "starlink" else "off", "brief": "", "value": value}


class GpsSource(QObject):
    changed = Signal()

    def __init__(
        self,
        telemetry,
        devices,
        starlink_position,
        starlink_seen=lambda: False,
        starlink_help=lambda: "",
        path: Path | None = None,
        clock=time.monotonic,
        timer=True,
    ):
        super().__init__()
        self._telemetry = telemetry  # () -> the normalized telemetry dict
        self._devices = devices
        self._starlink_position = starlink_position  # () -> {lat, lon, alt} or {}
        self._starlink_seen = starlink_seen  # () -> a dish answers on this drone
        self._starlink_help = starlink_help  # () -> how to let the dish give its position («» = nothing known)
        self._path = path
        self._clock = clock
        self._ignored = self._load()
        self._device = ""
        self._since = None  # when the flight controller's data first came in this connection
        self._seen = False  # a GPS was seen in this connection: watched again for good
        self._no_gps = False
        self._state = {}
        self._held = {}  # key -> (the GPS value the controller sent last in this connection, when)
        self._had_fix = False  # a 3D fix was seen in this connection: losing it is a warning
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        if timer:
            self._timer.start()

    # --- storage -------------------------------------------------------------------------------------------------
    def _load(self) -> set:
        if not self._path or not Path(self._path).exists():
            return set()
        data = read_json_dict(self._path)
        return {str(x) for x in (data.get("ignored") or []) if x}

    def _save(self):
        if not self._path:
            return
        try:
            write_json_atomic(self._path, {"ignored": sorted(self._ignored)}, ensure_ascii=False)
        except OSError:
            pass

    # --- judging -------------------------------------------------------------------------------------------------
    def _active(self) -> str:
        return str(getattr(self._devices, "activeId", "") or "")

    def tick(self):
        device = self._active()
        if device != self._device:
            self._device, self._since, self._seen, self._no_gps = device, None, False, False
            self._held, self._had_fix = {}, False
        tel = dict(self._telemetry() or {})
        live = tel.get("connected") is True and tel.get("health") != "stale" and tel.get("provider") != "setup"
        if not live:
            self._since = None if tel.get("connected") is not True else self._since
            if tel.get("connected") is not True:
                self._held, self._had_fix = {}, False
        else:
            tel = self._hold(tel)
            if self._since is None:
                self._since = self._clock()
            if gps_seen(tel):
                self._seen = True
            if (_num(tel.get("gpsFix")) or 0) >= 3:
                self._had_fix = True
            self._no_gps = (not self._seen and self._clock() - self._since >= DECIDE_AFTER_S and says_no_gps(tel)) or (
                tel.get("gpsPresent") is False and not has_fix(tel)
            )
        state = self.judge(tel, live)
        if state != self._state:
            self._state = state
            self.changed.emit()
        return state

    def _hold(self, tel: dict) -> dict:
        """Each GPS value the controller sent last stands in for a sample that lacks it, ≤ HOLD_S: one late answer is
        no change (MSP_STATUS's «GPS module present» and RAW_GPS's fix come in different answers)."""
        now = self._clock()
        out = dict(tel)
        for key in GPS_KEYS:
            if tel.get(key) is not None:
                self._held[key] = (tel[key], now)
            elif key in self._held:
                value, at = self._held[key]
                if now - at <= HOLD_S:
                    out[key] = value
                else:
                    del self._held[key]
        return out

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
            text = ("немає модуля GPS" if self._no_gps else "GPS без фіксу") + " · координати — від антени Starlink"
        elif self._no_gps:
            help_ = str(self._starlink_help() or "") if self._starlink_seen() else ""
            if help_:
                text = "немає модуля GPS; " + help_
            elif self._starlink_seen():
                text = (
                    "немає модуля GPS; антена Starlink координат не дає — можливо, треба дозволити розташування "
                    "в локальній мережі в додатку Starlink"
                )
            else:
                text = "немає модуля GPS: координат немає (їх може дати GPS-модуль на польотнику або антена Starlink на дроні)"
        elif ignored and not fix:
            text = (_fix_words(tel) if live else "польотник не надсилає дані GPS") + " · не вважається проблемою"
        else:
            text = ""
        return {
            **{
                "gps" + k.capitalize(): v
                for k, v in verdict(tel, live, quiet, source, text, self._had_fix, ignored).items()
            },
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

    @Property(str, notify=changed)
    def level(self):
        """ok / warn / off — the one GPS verdict (verdict())."""
        return str(self._state.get("gpsLevel") or "off")

    @Property(str, notify=changed)
    def brief(self):
        return str(self._state.get("gpsBrief") or "")

    @Property(str, notify=changed)
    def value(self):
        return str(self._state.get("gpsValue") or "польотник не надсилає дані GPS")

    @property
    def state(self) -> dict:
        return dict(self._state)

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
