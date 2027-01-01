"""«Скільки ще летіти»: the flight time left before the pilot must turn home, from the battery.

One formula, three ways to know how fast the battery empties (best first):

* «current»: the flight controller's current sensor (A, averaged over AVERAGE_S) against what is left of the
  battery. What is left: the controller's own percent; the capacity behind it is found from the mAh used while the
  percent fell (capacity = mAh used / percent fallen), both since the motors were last off, so the pilot types nothing.
  Counted from the plug, a false sensor (12 A on a standing drone) filled that capacity on the ground, and a battery
  plugged in half full looked like a small one. A station opened in flight takes the battery for full at first; the
  next flight on the same battery starts with the capacity the last one gave.
* «percent»: no current sensor, but the controller gives a percent: how fast the percent drops (a straight line
  through the last SLOPE_S).
* «voltage»: neither: the charge read from the voltage per cell on a LiPo curve, how fast it drops. Rough: a
  battery under load sags, so the hint says so.

The battery is «empty» at the pilot's own warning threshold (OSD preset: «Напруга на банку нижче»; the percent
threshold «Заряд батареї нижче» was removed by the owner on 2026-12-10). From the time to empty the trip home is taken off: the
distance to home at the recent ground speed (RETURN_SPEED_DEFAULT when hovering), × HOME_MARGIN, + LANDING_S.
What is shown is what remains: minutes:seconds, amber under WARN_S, red under BAD_S.

Read-only: it only reads the normalized telemetry (telemetry_fields), never sends anything to the drone.
"""

from __future__ import annotations

import time
from collections import deque

from PySide6.QtCore import Property, QObject, QTimer, Signal
from flight_alerts import cells_from_voltage
from number_utils import finite_or_none as _num

AVERAGE_S = 10.0  # the current is averaged over this many seconds
SLOPE_S = 40.0  # the percent / voltage trend is drawn through this many seconds
MIN_SLOPE_S = 20.0  # less history = «рахую…»
SPEED_S = 30.0  # the ground speed of the way home: the mean over this many seconds
MIN_CURRENT_A = 1.0  # below this the drone is on the ground: no estimate
RETURN_SPEED_MIN = 3.0  # m/s; slower (hovering) = RETURN_SPEED_DEFAULT is assumed for the way home
RETURN_SPEED_DEFAULT = 10.0  # m/s, 36 km/h
HOME_MARGIN = 1.25  # the way home takes a quarter longer than the straight line at that speed (wind, turns)
MIN_DROP = 3.0  # the percent fell at least this much since the motors were off: the capacity can be told
SURE_DROP = (
    10.0  # until the fall is this big: the last flight's capacity, or (opened in flight) a battery full at the plug
)
MAH_PER_S = 100.0  # 360 A: no drone draws more
JUMP_SAMPLES = 3
LANDING_S = 20.0  # to come down and land at home
WARN_S = 120.0
BAD_S = 45.0
SHOW_MAX_S = 99 * 60 + 59
CELLS_FORGET_S = 5.0  # no telemetry this long = the guessed cell count starts over (a battery swap)

# A LiPo cell: volts → percent of its charge, between rest and a light load (an FPV battery's usual sag is
# in the trend's slope, not its level, which is why the «voltage» estimate is called rough).
LIPO_CURVE = (
    (3.27, 0.0),
    (3.61, 5.0),
    (3.69, 10.0),
    (3.71, 15.0),
    (3.73, 20.0),
    (3.75, 25.0),
    (3.77, 30.0),
    (3.79, 35.0),
    (3.80, 40.0),
    (3.82, 45.0),
    (3.84, 50.0),
    (3.85, 55.0),
    (3.87, 60.0),
    (3.91, 65.0),
    (3.95, 70.0),
    (3.98, 75.0),
    (4.02, 80.0),
    (4.08, 85.0),
    (4.11, 90.0),
    (4.15, 95.0),
    (4.20, 100.0),
)

BASIS_TEXT = {
    "current": "за струмом",
    "percent": "за відсотком заряду",
    "voltage": "за напругою, грубо",
}


def lipo_percent(cell_volts: float) -> float:
    """Percent of a LiPo cell's charge at this voltage (straight lines between LIPO_CURVE's points)."""
    v = float(cell_volts)
    if v <= LIPO_CURVE[0][0]:
        return 0.0
    for (v0, p0), (v1, p1) in zip(LIPO_CURVE, LIPO_CURVE[1:]):
        if v <= v1:
            return p0 + (p1 - p0) * (v - v0) / (v1 - v0)
    return 100.0


def clock_text(seconds: float) -> str:
    """«4:05»; at most 99:59."""
    s = int(max(0, min(SHOW_MAX_S, round(seconds))))
    return f"{s // 60}:{s % 60:02d}"


def _slope(points):
    """Least-squares slope of [(t, y)], per second; None with too few points or no time spread."""
    if len(points) < 3:
        return None
    n = len(points)
    mt = sum(t for t, _ in points) / n
    my = sum(y for _, y in points) / n
    den = sum((t - mt) ** 2 for t, _ in points)
    if den <= 0:
        return None
    return sum((t - mt) * (y - my) for t, y in points) / den


class TimeLeftEstimator:
    """Feed it the telemetry once a second (feed), ask it the estimate (estimate). Pure: the clock is passed in."""

    def __init__(self):
        self._samples: deque = deque()  # (t, current A, percent, cell percent from volts, ground speed m/s)
        self._consumed = self._percent_now = self._home_m = self._armed = None
        self._cells_guess = 0  # the most cells the voltage ever showed for this battery (no count from the controller)
        self._fed_at = None
        # _start: (percent, mAh), the last ones with the motors off, or the first ones seen. _stood: the motors were seen off
        # (or the mAh count started anew), so _start is the flight's own. _mah_before: the last mAh taken, _jump: those not
        # yet. _flown: this flight's _measured(), _learned: the capacity the flights before it on this battery gave.
        self._forget_battery()

    def reset(self):
        self._samples.clear()
        self._forget_battery()
        self._cells_guess, self._fed_at = 0, None

    def _guess_cells(self, volts) -> int:
        """The cell count when the controller gives none: the fewest cells the voltage can be (flight_alerts, the same
        count as the voltage warning; volts / 3.9 rounded made a full 7S, 8S or 12S pack into 8, 9, 13: audit 2.1.48),
        kept at the most it ever was for this battery. Guessed afresh on every sample, a pack that sags looks like a
        smaller, full one (audit 2.1.37: 6S under 21.45 V became «5S at 4.28 V» = 100 %, exactly when it was low)."""
        guess = cells_from_voltage(volts)
        if self._cells_guess and volts / self._cells_guess < 3.0:
            self._cells_guess = 0  # no flying LiPo is that low: a smaller battery was put in
        self._cells_guess = max(self._cells_guess, guess)
        return self._cells_guess

    def feed(self, telemetry: dict, now: float, cell_count_hint: float = 0) -> None:
        tel = telemetry or {}
        if tel.get("connected") is not True:
            return
        if self._fed_at is None or now - self._fed_at > CELLS_FORGET_S or tel.get("armed") is False:
            self._cells_guess = 0  # the drone was off or stands disarmed: maybe another battery
        passed = 0.0 if self._fed_at is None else now - self._fed_at
        if passed > CELLS_FORGET_S and False in (self._armed, tel.get("armed")):
            self._forget_battery()  # maybe another one; a gap in the air is the same one
        if self._armed is False and tel.get("armed") is not False:
            self._samples.clear()  # what the drone drew standing says nothing of the flight
        self._fed_at = now
        fresh = tel.get("freshness") or {}

        def fresh_num(name):
            return None if fresh.get(name) is False else _num(tel.get(name))

        current = fresh_num("current")
        percent = fresh_num("batteryRemaining")
        if percent is not None and not 0 <= percent <= 100:
            percent = None
        cell = fresh_num("cellVoltage")
        if cell is None or not 2.5 <= cell <= 4.5:
            volts = fresh_num("batteryVoltage")
            cells = _num(tel.get("cellCount")) or _num(cell_count_hint) or 0
            if volts is not None and volts > 0 and cells < 1:
                cells = self._guess_cells(volts)
            cell = volts / cells if volts is not None and cells >= 1 else None
            if cell is not None and not 2.5 <= cell <= 4.5:
                cell = None
        speed = fresh_num("groundSpeed")
        if speed is not None and tel.get("provider") == "CRSF":
            speed /= 3.6  # CRSF sends km/h, the others m/s
        self._samples.append((now, current, percent, None if cell is None else lipo_percent(cell), speed))
        self._consumed = self._mah(fresh_num("consumedMah"), passed)
        self._percent_now = percent
        self._home_m = fresh_num("homeDistance")
        self._armed = tel.get("armed")
        self._note_start()
        keep = max(SLOPE_S, SPEED_S, AVERAGE_S) + 2
        while self._samples and self._samples[0][0] < now - keep:
            self._samples.popleft()

    def _mah(self, value, passed):
        """The controller's mAh without a lone wrong sample: one that went down, or up faster than any drone draws, counts
        only after JUMP_SAMPLES different ones in a row (the same message is looked at more than once)."""
        if value is None or self._mah_before is None or -10 <= value - self._mah_before <= MAH_PER_S * (passed + 1):
            self._jump = []
            self._mah_before = self._mah_before if value is None else value
            return value
        self._jump += [value] if value not in self._jump[-1:] else []
        if len(self._jump) < JUMP_SAMPLES:
            return self._mah_before
        if value < self._mah_before:
            self._forget_battery()  # the controller counts anew
            self._stood = True
        self._start, self._mah_before, self._jump = None, value, []
        return value

    def _forget_battery(self):
        self._start, self._stood, self._mah_before, self._jump = None, False, None, []
        self._flown = self._learned = None

    def _note_start(self):
        standing = self._armed is False
        self._stood = self._stood or standing
        if standing and self._flown is not None:
            if self._learned is None or self._flown[1] >= SURE_DROP:
                self._learned = self._flown[0]  # the same battery's next flight
            self._flown = None
        if self._percent_now is None or self._consumed is None:
            return
        if standing and self._start is not None and self._percent_now > self._start[0] + 20:
            self._learned = None  # charged on the ground: another battery
        if self._start is None or standing:
            self._start = (self._percent_now, self._consumed)
        else:
            self._flown = self._measured() or self._flown

    def _measured(self):
        """(the battery's mAh, the fall of the percent it was measured on), None while too little was used."""
        fell, used = self._start[0] - self._percent_now, self._consumed - self._start[1]
        if fell < (MIN_DROP if self._stood else SURE_DROP) or used < 30:
            return None
        return used * 100.0 / fell, fell

    def _capacity(self):
        """The battery's mAh by the controller's own figures, None while not known."""
        if self._start is None or self._percent_now is None or self._consumed is None:
            return None
        measured = self._measured()
        if self._learned is not None and (measured is None or measured[1] < SURE_DROP):
            return self._learned
        if measured is not None:
            return measured[0]
        fell, used = 100.0 - self._percent_now, self._consumed
        return used * 100.0 / fell if not self._stood and fell >= MIN_DROP and used >= 30 else None

    def _recent(self, index, seconds, now):
        return [(s[0], s[index]) for s in self._samples if s[0] >= now - seconds and s[index] is not None]

    def estimate(self, now: float, floor_percent: float = 20.0, floor_cell_volts: float = 3.5) -> dict:
        """{available, seconds, text, osdText, level, basis, hint, homeSeconds}. seconds = time left after the trip
        home (≤ 0 = turn back now)."""
        if not self._samples or self._samples[-1][0] < now - 5:
            return _unavailable("немає даних з польотника")
        if self._armed is False:
            return _unavailable("дрон не летить (мотори вимкнено)")
        floor = max(
            0.0,
            float(floor_percent or 0),
            lipo_percent(floor_cell_volts) if floor_cell_volts else 0.0,
        )
        missing = []
        currents = [a for _, a in self._recent(1, AVERAGE_S, now)]
        percent = self._percent_now
        flight_s = None
        basis = ""
        detail = ""
        if currents:
            amps = sum(currents) / len(currents)
            capacity = self._capacity()
            if amps < MIN_CURRENT_A:
                return _unavailable("дрон не летить (струм менший за 1 А)")
            if capacity is not None:
                usable_mah = capacity * max(0.0, percent - floor) / 100.0
                flight_s = usable_mah / (amps * 1000.0 / 3600.0)
                basis = "current"
                detail = f"{amps:.1f} А".replace(".", ",") + f", заряд {percent:.0f} %"
            elif percent is None:
                missing.append("є струм, але польотник не дає відсоток заряду")
            else:
                missing.append("витрачено ще замало, щоб рахувати за струмом")
        else:
            missing.append("немає датчика струму")
        if flight_s is None:
            percents = self._recent(2, SLOPE_S, now)
            series, level_now, which = (percents, percent, "percent") if percents else ([], None, "")
            if not series:
                series = self._recent(3, SLOPE_S, now)
                level_now = series[-1][1] if series else None
                which = "voltage"
            if not series:
                return _unavailable("немає ні струму, ні заряду, ні напруги")
            if series[-1][0] - series[0][0] < MIN_SLOPE_S:
                return _unavailable("рахую (потрібно ще кілька секунд польоту)")
            rate = -(_slope(series) or 0.0)  # percent per second, positive while emptying
            if rate <= 0.002:
                return _unavailable("рахую (заряд ще не падає)")
            flight_s = max(0.0, level_now - floor) / rate
            basis = which
            if which == "voltage" and percent is None and "немає датчика струму" in missing:
                missing[missing.index("немає датчика струму")] = "немає датчика струму і відсотка заряду"
            detail = f"заряд {level_now:.0f} %" if which == "percent" else f"≈ {level_now:.0f} % заряду"
        speeds = [v for _, v in self._recent(4, SPEED_S, now)]
        mean_speed = sum(speeds) / len(speeds) if speeds else 0.0
        home_m = self._home_m
        if home_m is None:
            home_s = 0.0
            missing.append("немає відстані додому (GPS) — без запасу на дорогу назад")
        else:
            speed = mean_speed if mean_speed >= RETURN_SPEED_MIN else RETURN_SPEED_DEFAULT
            home_s = home_m / speed * HOME_MARGIN + LANDING_S
        left = flight_s - home_s
        level = "bad" if left < BAD_S else ("warn" if left < WARN_S else "")
        rough = basis == "voltage"
        lead = [m for m in missing if "додому" not in m]
        hint = " — ".join(["; ".join(lead), "оцінка " + BASIS_TEXT[basis]]) if lead else "оцінка " + BASIS_TEXT[basis]
        hint += " (" + detail + ")"
        if home_m is not None:
            hint += f"; запас на дорогу додому {clock_text(home_s)} ({home_m:.0f} м)"
        hint = "; ".join([hint] + [m for m in missing if "додому" in m])
        text = clock_text(left)
        return {
            "available": True,
            "seconds": round(left, 1),
            "text": text,
            "osdText": "ЛЕТІТИ " + text + ("?" if rough else ""),
            "level": level,
            "basis": basis,
            "rough": rough,
            "hint": hint[0].upper() + hint[1:],
            "homeSeconds": round(home_s, 1),
        }


def _unavailable(reason: str) -> dict:
    return {
        "available": False,
        "seconds": None,
        "text": "—",
        "osdText": "ЛЕТІТИ -",
        "level": "",
        "basis": "",
        "rough": False,
        "hint": reason[0].upper() + reason[1:],
        "homeSeconds": None,
    }


class FlightTimeLeftRuntime(QObject):
    """QML's «flightTimeLeft»: the estimate once a second (state)."""

    changed = Signal()

    def __init__(self, telemetry, thresholds=None, clock=time.monotonic, parent=None):
        super().__init__(parent)
        self._telemetry = telemetry
        self._thresholds = thresholds or (lambda: {})
        self._clock = clock
        self._estimator = TimeLeftEstimator()
        self._state = _unavailable("немає даних з польотника")
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.tick)
        self._timer.start()

    @Property("QVariantMap", notify=changed)
    def state(self):
        return dict(self._state)

    def tick(self):
        try:
            limits = dict(self._thresholds() or {})
        except Exception:
            limits = {}
        now = self._clock()
        telemetry = dict(getattr(self._telemetry, "telemetry", {}) or {})
        self._estimator.feed(telemetry, now, limits.get("cellCount") or 0)
        state = self._estimator.estimate(now, 0.0, _num(limits.get("cellVoltageMin")) or 0.0)
        if state != self._state:
            self._state = state
            self.changed.emit()
