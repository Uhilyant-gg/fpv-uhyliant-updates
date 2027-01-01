"""«Скільки ще летіти»: the flight time left before the pilot must turn home, from the battery.

ONE RULE: a figure is shown only from a rate measured between two moments of this flight that the station saw itself: by how
much the percent fell for the mAh drawn. Until then «рахую».
* Everything is forgotten when the motors are off, when the camera or the controller is another one, after a long gap in
  the telemetry and when the percent rises: it may be another battery. The rate never comes from the controller's own mAh:
  they count the standing too, and what was flown before the station was opened.
* The percent is a whole number, so the rate is measured from one of its steps down to another, MIN_STEPS of them at least,
  over the last few and over the last STEPS; the faster one counts.
* Only a percent COUNTED FROM THE mAh is used. One made from the voltage (no capacity set in the controller) falls up to
  nine times slower than the charge. ArduPilot only ever counts, PX4 always mixes the voltage in ("percentCounted"). The
  others: percent and the controller's own mAh must give one and the same capacity for PROOF % of the flight (_fits).
* Any other percent, or none (Betaflight, INAV over MSP): the charge read from the voltage per cell on a LiPo curve, its
  slow fall over VOLTAGE_S. Rough, the hint says so, never coloured and never under VOLTAGE_SHOW_S: the voltage alarm warns
  there. Only when the controller says that the motors run: nothing else tells the flight from the ground.

The battery is «empty» at the pilot's own warning threshold (OSD preset: «Напруга на банку нижче»; the percent
threshold «Заряд батареї нижче» was removed by the owner on 2026-12-10). From the time to empty the trip home is taken off: the
distance to home at the recent ground speed (RETURN_SPEED_DEFAULT when hovering), × HOME_MARGIN, + LANDING_S.
What is shown is what remains: minutes:seconds, amber under WARN_S, red under BAD_S, both COLOUR_EARLY times sooner.

Read-only: it only reads the normalized telemetry (telemetry_fields), never sends anything to the drone.
"""

from __future__ import annotations

import time
from collections import deque

from PySide6.QtCore import Property, QObject, QTimer, Signal
from flight_alerts import cells_from_voltage
from number_utils import finite_or_none as _num

AVERAGE_S = 10.0  # the current is averaged over this many seconds
TAKE_OFF = (
    2.0  # before the percent's first step the current grew this many times over its mean: a take-off, not a punch
)
MIN_STEPS = 3  # the percent's whole steps between the first and the last step the rate is measured on
STEPS = 10
PROOF = 10  # % fallen in sight of the station with one and the same capacity: the percent is counted from the mAh
ODD = 2  # so many samples in a row that do not fit it: it is not (one may be wrong)
STANDING_RATE = 100 / 90 / 60  # % per s: a slower fall is a drone that stands, where nothing tells its arm state
JUMP = 5.0  # % in one sample, over what the rate explains: another battery
NEAR_END = 10.0  # %: from here the lower of what a whole number may mean
VOLTAGE_S = 600.0  # the fall of the voltage is measured over the last so many seconds of the flight
VOLTAGE_MIN_S = 120.0  # at least
VOLTAGE_FALL = 10.0  # % at least
VOLTAGE_SHOW_S = 120.0  # less than this is not shown: under load it says 0:00 minutes too early
VOLTAGE_PART_S = 30.0  # its first and last value: the middle one over so long
SPEED_S = 30.0  # the ground speed of the way home: the mean over this many seconds
MIN_CURRENT_A = 1.0  # below this the drone is on the ground: no estimate
RETURN_SPEED_MIN = 3.0  # m/s; slower (hovering) = RETURN_SPEED_DEFAULT is assumed for the way home
RETURN_SPEED_DEFAULT = 10.0  # m/s, 36 km/h
HOME_MARGIN = 1.25  # the way home takes a quarter longer than the straight line at that speed (wind, turns)
LANDING_S = 20.0  # to come down and land at home
WARN_S = 120.0
BAD_S = 45.0
COLOUR_EARLY = 1.2  # the figure may be this much too long: its colour comes earlier by as much, never late
SHOW_MAX_S = 99 * 60 + 59
CELLS_FORGET_S = 5.0  # no telemetry this long = everything starts over (a battery swap)
GAP_S = 15.0  # a figure that is known lives through a gap this long when the percent goes on from where it was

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


class TimeLeftEstimator:
    """Feed it the telemetry once a second (feed), ask it the estimate (estimate). Pure: the clock is passed in."""

    def __init__(self):
        self._cells_guess = 0  # the most cells the voltage ever showed for this battery (no count from the controller)
        self._fed_at = self._source = None
        self._unknown = self._unknown_from = None  # the arm state is not told; when that changed
        self._forget()

    def reset(self):
        self.__init__()

    def _forget(self):
        """What was measured so far says nothing of what comes now."""
        self._samples: deque = deque()  # (t, current A, percent, cell percent from volts, ground speed m/s)
        self._home_m = self._armed = self._amps = None
        self._draw_from = None  # the take-off, when only the current tells it
        self._mah = 0.0  # drawn since then, by the current
        self._told = None  # the controller's kind says whether its percent is counted from the mAh
        self._capacity = None  # what its mAh and its percent give: (least, most, the percent at the start)
        self._fits_now, self._odd = False, 0
        self._start_measure(None)

    def _start_measure(self, point):
        self._points: deque = deque(maxlen=STEPS + 1)  # the percent's steps down: (t, mAh, percent)
        self._top = self._last = point  # where the measure began, and the sample before
        self._rate = None  # measured: percent per mAh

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

    def feed(self, telemetry: dict, now: float, cell_count_hint: float = 0, source=None) -> None:
        """``source``: whose telemetry it is (the camera); another one or another provider = another drone."""
        tel = telemetry or {}
        if tel.get("connected") is not True:
            return
        source = (source, tel.get("provider"))
        gap = CELLS_FORGET_S + GAP_S if self._fed_at is None else now - self._fed_at
        armed, self._told = tel.get("armed"), tel.get("percentCounted")
        if self._unknown is None or (armed is None) == self._unknown:
            self._unknown, self._unknown_from = armed is None, None
        elif self._unknown_from is None:
            self._unknown_from = now  # one late answer of the controller is not another drone
        other = self._unknown_from is not None and now - self._unknown_from >= CELLS_FORGET_S
        if (
            other
            or source != self._source
            or False in (armed, self._armed)
            or gap > (CELLS_FORGET_S if self._rate is None else GAP_S)
        ):
            self._cells_guess, self._source = 0, source  # the drone was off or stands disarmed: maybe another battery
            self._forget()
            self._unknown, self._unknown_from = armed is None, None
        elif self._unknown_from is not None and armed is not False:
            armed = self._armed
        passed = gap if self._samples else 0.0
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
        self._home_m = fresh_num("homeDistance")
        self._armed = armed
        if current is not None:
            self._mah += current * passed / 3.6
            before = [a for _, a in self._recent(1, AVERAGE_S, now)]
            if before and not self._points and current > TAKE_OFF * max(MIN_CURRENT_A, sum(before) / len(before)):
                self._draw_from = now
        self._measure(now, current, percent, gap > CELLS_FORGET_S)
        self._samples.append((now, current, percent, None if cell is None else lipo_percent(cell), speed))
        self._fit(percent, fresh_num("consumedMah"))
        keep = max(SPEED_S, AVERAGE_S, VOLTAGE_S) + 2
        while self._samples and self._samples[0][0] < now - keep:
            self._samples.popleft()

    def _measure(self, now, current, percent, after_gap):
        if percent is None or current is None or self._armed is False or (percent == 0 and self._rate is None):
            return  # 0 from the start is a controller without a capacity
        point, last = (now, self._mah, percent), self._last
        low = self._points[-1] if self._points else self._top
        self._last = point
        if low is None:
            self._top = point
            return
        rose = percent - low[2]
        fell = last[2] - percent - 3 * (self._rate or 0.0) * (self._mah - last[1])
        if rose >= 2 or fell > JUMP:
            self._start_measure(point)
        elif rose > 0 and (after_gap or not self._points) or (self._armed is None and current < MIN_CURRENT_A):
            self._start_measure(point)
        elif rose <= -1:
            self._points.append(point)
            steps = [p for p in self._points if p[2] - percent >= MIN_STEPS and p[1] < self._mah]
            if steps:
                self._rate = max((p[2] - percent) / (self._mah - p[1]) for p in (steps[0], steps[-1]))

    def _fit(self, percent, used):
        """A controller that counts says 100 - 100 * mAh / capacity, a whole number: each sample gives the capacity within
        about 1 %. One that makes the percent from the voltage soon leaves every capacity it began with."""
        if percent is None or used is None or used <= 0 or not 0 < percent < 99:
            return
        least, most = (used / (1 - p / 100) for p in (percent - 0.5, percent + 1))
        if self._capacity is not None:
            least, most = max(least, self._capacity[0]), min(most, self._capacity[1])
        if least > most:
            self._odd += 1
            self._fits_now = self._fits_now and self._odd < ODD
            return
        if self._odd < ODD:
            self._odd = 0
            self._capacity = (least, most, percent if self._capacity is None else self._capacity[2])
            self._fits_now = self._capacity[2] - percent >= PROOF

    def _counted(self):
        """True: the percent is counted from the mAh, False: made from the voltage, None: it cannot be told yet."""
        if self._told is not None:
            return self._told
        return True if self._fits_now else (False if self._odd >= ODD else None)

    def _left(self):
        """The percent now, between its steps too: whole numbers hide up to one of it."""
        _, mah, percent = self._last
        if not self._points or not self._rate:
            return percent, None
        gone = self._rate * (mah - self._points[-1][1])
        return max(percent - 0.5, min(percent, percent + 0.5 - gone)), self._rate

    def _left_by_voltage(self, now):
        """The same from the voltage: the middle values of the first and of the last VOLTAGE_PART_S of this flight (of its
        last VOLTAGE_S), so that no punch and no noise counts."""
        series = self._recent(3, VOLTAGE_S, now)
        since, percent = series[0][0], series[-1][1]
        if now - since < VOLTAGE_MIN_S:
            return percent, None
        first = sorted(p for t, p in series if t <= since + VOLTAGE_PART_S)
        last = sorted(p for t, p in series if t >= now - VOLTAGE_PART_S)
        percent = last[len(last) // 2]
        fell, passed = first[len(first) // 2] - percent, now - since - VOLTAGE_PART_S
        if fell < VOLTAGE_FALL:
            return percent, None
        return max(0.0, percent - fell / passed * VOLTAGE_PART_S / 2), fell / passed

    def _recent(self, index, seconds, now):
        since = now - seconds if index != 1 or self._draw_from is None else max(now - seconds, self._draw_from)
        return [(s[0], s[index]) for s in self._samples if s[0] >= since and s[index] is not None]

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
        amps = None
        if currents:
            flying = [a for a in currents if a >= MIN_CURRENT_A]  # a glide with the motor off is no longer flight
            if self._armed is not True and sum(currents) / len(currents) < MIN_CURRENT_A:
                return _unavailable("дрон не летить (струм менший за 1 А)")
            amps = self._amps = sum(flying) / len(flying) if flying else self._amps
        has_percent = bool(self._recent(2, AVERAGE_S, now))
        by_voltage = not (has_percent and amps and self._last and self._counted())
        if by_voltage and not (has_percent or self._recent(3, AVERAGE_S, now)):
            return _unavailable("немає ні струму, ні заряду, ні напруги")
        if by_voltage and self._armed is not True:
            return _unavailable(
                "рахую (перевіряю, чи відсоток рахується зі струму)"
                if self._counted() is None
                else "відсоток тут рахується з напруги, а чи ввімкнені мотори, польотник не каже"
            )
        if by_voltage and not self._recent(3, AVERAGE_S, now):
            standing = currents and amps is None
            return _unavailable("дрон не летить (струм менший за 1 А)" if standing else "немає струму або напруги")
        percent, rate = self._left_by_voltage(now) if by_voltage else self._left()
        per_second = rate if by_voltage or rate is None else rate * amps / 3.6
        if per_second is None or (self._armed is None and per_second < STANDING_RATE):
            return _unavailable(
                "рахую (напруга має падати рівно)" if by_voltage else "рахую (заряд має впасти на 3–4 %)"
            )
        left = percent - floor
        if left < NEAR_END:
            left -= 0.5
        flight_s = max(0.0, left) / per_second
        if by_voltage:
            basis = "voltage"
            missing.append("немає датчика струму" if amps is None else "є струм, але польотник не дає відсоток заряду")
            if has_percent:
                missing[-1] = "відсоток польотника може рахуватись із напруги"
            elif amps is None:
                missing[-1] = "немає датчика струму і відсотка заряду"
            detail = f"≈ {percent:.0f} % заряду"
        else:
            basis = "current"
            detail = f"{amps:.1f} А".replace(".", ",") + f", заряд {percent:.0f} %"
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
        rough = basis == "voltage"
        if rough and left < VOLTAGE_SHOW_S:
            return _unavailable("час уже не порахувати: дивіться на напругу")
        level = "bad" if left < BAD_S * COLOUR_EARLY else ("warn" if left < WARN_S * COLOUR_EARLY else "")
        if rough:
            level = ""  # the voltage alarm warns there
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

    def __init__(self, telemetry, thresholds=None, clock=time.monotonic, parent=None, source=None):
        super().__init__(parent)
        self._telemetry = telemetry
        self._thresholds = thresholds or (lambda: {})
        self._clock = clock
        self._source = source or (lambda: None)  # the camera whose drone the telemetry is of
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
        self._estimator.feed(telemetry, now, limits.get("cellCount") or 0, self._source())
        state = self._estimator.estimate(now, 0.0, _num(limits.get("cellVoltageMin")) or 0.0)
        if state != self._state:
            self._state = state
            self.changed.emit()
