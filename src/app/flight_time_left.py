"""«Скільки ще летіти»: the flight time left before the pilot must turn home, from the battery.

ONE RULE: a figure is shown only from a rate measured between two moments of this flight that the station saw itself: by how
much the percent fell for the mAh drawn (no current sensor: for the seconds flown). Until then «рахую».
* Everything is forgotten when the motors are off, when the camera or the controller is another one, after a gap in the
  telemetry and when the percent rises: it may be another battery. The controller's own mAh are not used: they count the
  standing too, and what was flown before the station was opened.
* The percent is a whole number, so the rate is measured from one of its steps down to another, MIN_STEPS of them at least,
  over the last few and over the last STEPS; the faster one counts.
* A percent made from the voltage sags with the current. How much is seen from sample to sample, and taken off; a jump that
  is left begins the measure anew. Steps in a punch are compared only with steps at a like current.
* No percent (Betaflight, INAV over MSP): the charge read from the voltage per cell on a LiPo curve, its slow fall over
  VOLTAGE_S. Rough, the hint says so, and never coloured: the voltage alarm warns there.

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
UNSTEADY = 2.0  # the mAh of one step this many times another's
SAG_MIN_A = 3.0  # a change of the current this big from one sample to the next shows the sag
SAG_MAX = 2.0  # % per A
LIKE = 0.3  # two steps are compared when their currents differ by no more than this part
JUMP = 5.0  # % in one sample: no battery is emptied so fast
NEAR_END = 10.0  # %: from here the lower of what a whole number may mean
VOLTAGE_S = 600.0  # the fall of the voltage is measured over the last so many seconds of the flight
VOLTAGE_MIN_S = 120.0  # at least
VOLTAGE_FALL = 8.0  # % at least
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


class TimeLeftEstimator:
    """Feed it the telemetry once a second (feed), ask it the estimate (estimate). Pure: the clock is passed in."""

    def __init__(self):
        self._cells_guess = 0  # the most cells the voltage ever showed for this battery (no count from the controller)
        self._fed_at = self._source = None
        self._forget()

    def reset(self):
        self.__init__()

    def _forget(self):
        """What was measured so far says nothing of what comes now."""
        self._samples: deque = deque()  # (t, current A, percent, cell percent from volts, ground speed m/s)
        self._home_m = self._armed = None
        self._draw_from = None  # the take-off, when only the current tells it
        self._mah = 0.0  # drawn since then, by the current
        self._points: deque = deque(maxlen=STEPS + 1)  # the percent's steps down: (t, mAh, percent, A)
        self._top = self._last = None  # where the measure began, and the sample before
        self._rates = {}  # measured: percent per mAh ("current") and per second ("time")
        self._sag = [0.0, 0.0]  # sums: fall of the percent × rise of the current, rise²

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
        if self._fed_at is None or now - self._fed_at > CELLS_FORGET_S or False in (tel.get("armed"), self._armed):
            self._cells_guess = 0  # the drone was off or stands disarmed: maybe another battery
            self._forget()
        source = (source, tel.get("provider"), tel.get("armed") is None)
        if source != self._source:
            self._cells_guess, self._source = 0, source
            self._forget()
        passed = now - self._fed_at if self._samples else 0.0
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
        self._home_m = fresh_num("homeDistance")
        self._armed = tel.get("armed")
        if current is not None:
            self._mah += current * passed / 3.6
            before = [a for _, a in self._recent(1, AVERAGE_S, now)[:-1]]
            if before and not self._points and current > TAKE_OFF * max(MIN_CURRENT_A, sum(before) / len(before)):
                self._draw_from = now
        self._measure(now, current, percent)
        keep = max(SPEED_S, AVERAGE_S, VOLTAGE_S) + 2
        while self._samples and self._samples[0][0] < now - keep:
            self._samples.popleft()

    def _rest(self, point):
        """The percent without the sag of its current."""
        rise = self._sag[1]
        sag = min(SAG_MAX, max(0.0, self._sag[0] / rise)) if rise else 0.0
        return point[2] + sag * (point[3] or 0.0)

    def _measure(self, now, current, percent):
        if percent is None or self._armed is False:
            return
        point, last = (now, self._mah, percent, current), self._last
        self._last = point
        if last is not None and None not in (current, last[3]) and abs(current - last[3]) >= SAG_MIN_A:
            if abs(last[2] - percent) >= 2:  # one may be the whole number's own step
                self._sag[0] += (last[2] - percent) * (current - last[3])
            self._sag[1] += (current - last[3]) ** 2
        low = self._points[-1] if self._points else self._top
        fell = 0.0 if low is None else self._rest(low) - self._rest(point)
        standing = current is not None and current < MIN_CURRENT_A
        rose = fell < (-2 if self._points else -0.5)
        if standing or rose:
            self._rates = {}
        if standing or rose or low is None or self._rest(last) - self._rest(point) >= JUMP:
            self._points.clear()
            self._top = point
            return
        if fell < 0.9:
            return
        self._points.append(point)
        like = max(SAG_MIN_A, LIKE * (current or 0.0))  # a step in a punch is compared with one in a punch
        steps = [
            p
            for p in self._points
            if self._rest(p) - self._rest(point) >= MIN_STEPS - 0.1
            and (None in (p[3], current) or abs(p[3] - current) <= like)
        ]
        for name, index in (("current", 1), ("time", 0)):
            found = [
                (self._rest(p) - self._rest(point)) / (point[index] - p[index])
                for p in steps[:1] + steps[-1:]
                if point[index] > p[index]
            ]
            if found:
                self._rates[name] = max(found)
        if self._armed is None:  # CRSF: a sudden change may be the take-off after a long standing with a false current
            last = list(self._points)[-MIN_STEPS - 1 :]
            drawn = [(b[1] - a[1]) / max(0.5, self._rest(a) - self._rest(b)) for a, b in zip(last, last[1:])]
            if drawn and max(drawn) > UNSTEADY * min(drawn):
                self._rates = {}

    def _left(self, amps):
        """The percent now at the draw of now, between its steps too: whole numbers hide up to one of it."""
        t, mah, percent, current = self._last
        percent = self._rest(self._last) - (self._rest((0, 0, 0.0, amps)) if current is not None else 0.0)
        name = "time" if amps is None else "current"
        rate = self._rates.get(name)
        if not self._points or not rate:
            return percent, rate
        step = self._points[-1]
        gone = rate * (mah - step[1] if name == "current" else t - step[0])
        return max(percent - 0.5, min(percent, percent + 0.5 - gone)), rate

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
        amps = sum(currents) / len(currents) if currents else None
        by_voltage = self._last is None or self._last[0] < now - AVERAGE_S
        if amps is not None and amps < MIN_CURRENT_A:
            if not by_voltage or self._armed is not True:
                return _unavailable("дрон не летить (струм менший за 1 А)")
            amps = None  # a Betaflight without the sensor says 0 A
        if by_voltage and not self._recent(3, AVERAGE_S, now):
            return _unavailable("немає ні струму, ні заряду, ні напруги")
        percent, rate = self._left_by_voltage(now) if by_voltage else self._left(amps)
        by_current = amps is not None and not by_voltage
        if rate is None or (amps is None and self._armed is None):  # nothing tells the flight from the ground
            return _unavailable(
                "рахую (напруга має падати рівно)" if by_voltage else "рахую (заряд має впасти на 3–4 %)"
            )
        left = percent - floor
        if left < NEAR_END:
            left -= 0.5
        flight_s = max(0.0, left) / (rate * (amps / 3.6 if by_current else 1.0))
        if by_current:
            basis = "current"
            detail = f"{amps:.1f} А".replace(".", ",") + f", заряд {percent:.0f} %"
        else:
            basis = "voltage" if by_voltage else "percent"
            missing.append("немає датчика струму" if amps is None else "є струм, але польотник не дає відсоток заряду")
            if amps is None and basis == "voltage":
                missing[-1] = "немає датчика струму і відсотка заряду"
            detail = f"заряд {percent:.0f} %" if basis == "percent" else f"≈ {percent:.0f} % заряду"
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
