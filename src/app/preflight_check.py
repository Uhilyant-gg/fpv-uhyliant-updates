"""The daily checks at «Почати політ», silently (owner, 2026-12-05, «менше кнопок», option А): the link test (20 s),
the battery, GPS and Starlink. The flight starts at once and there is no window (owner, 2026-12-08: «Передпольотна
перевірка» removed): each problem found shows on the flight bar's «Обладнання» (battery, GPS) or «Зв’язок» (link,
Starlink) with its reason, amber or red, until the flight ends or the problem clears (battery, GPS and Starlink are
judged again every few seconds). A «bad» link verdict is not kept for the whole flight (owner 2026-12-09: «Краще не
летіти» and «ARM заборонено» stayed red over a green chain): the 20-s test runs again, one after another, until the link
passes; each problem names its exact cause («відео зникало 6 с») and says «перевіряю ще раз».

A low battery is only amber and never blocks ARM (owner 2026-12-21).

A camera without a flight controller flies too (owner): no flight-controller data means no battery or GPS to judge,
never a problem by itself.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from flight_alerts import battery_cell_volts

CELL_LOW_V = 3.5  # the default of the warning threshold (flight_alerts); the station gives the one in force
LEFT_LOW_PCT = 20
RECHECK_MS = 3000  # battery, GPS and Starlink judged again this often while a problem is shown
RETEST_GAP_MS = 1000  # a «bad» link: the next 20-s test starts this long after the last one ended
RETESTING = "перевіряю ще раз"
SHORT_MAX = (
    30  # «short»: the flight bar's one line, «<що>: <стан>» (owner 2026-12-09: «скороти опис, тільки конкретика»)
)


def _fit(text: str, fallback: str) -> str:
    return text if text and len(text) <= SHORT_MAX else fallback


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN = unknown


def problems(
    link: dict,
    telemetry: dict,
    starlink: dict,
    retesting: bool = False,
    gps_quiet: bool = False,
    gps: dict | None = None,
    cell_low: float = CELL_LOW_V,
) -> list[dict]:
    """[{label, text, short, group, level, detail?}] of what should stop the pilot; [] = fly. group: the flight bar's
    block that shows it ("link" = «Зв’язок», "hardware" = «Обладнання»); level: "problem" (red) / "attention" (amber).
    text: the exact cause (panels, hover hint); short: the bar's one line ≤ SHORT_MAX, only the facts; detail: the
    whole verdict for the panels."""
    out = []
    link = dict(link or {})
    if link.get("level") == "bad":
        cause = str(link.get("cause") or link.get("title") or "зв’язок поганий")
        text = cause + (" · " + RETESTING if retesting else "")
        detail = " ".join([str(link.get("title") or "")] + [str(x) for x in link.get("lines") or []]).strip()
        short = _fit(cause, "зв’язок поганий")  # the bar's caption already says «Зв’язок»
        out.append(
            {"label": "Зв’язок", "text": text, "short": short, "group": "link", "level": "problem", "detail": detail}
        )
    t = dict(telemetry or {})
    if t.get("connected") is True and t.get("health") != "stale":
        cell, left = _number(t.get("cellVoltage")), _number(t.get("batteryRemaining"))
        others = t.get("otherBatteries") or ()  # a drone may fly on two: the emptiest counts
        lefts = [left, *(_number(b.get("batteryRemaining")) for b in others)]
        left = min((x for x in lefts if x is not None and x >= 0), default=left)
        cells = [cell, *(battery_cell_volts(b, t.get("cellCount")) for b in others)]
        cell = min((x for x in cells if x is not None and x > 0), default=cell)
        if cell is not None and 0 < cell < cell_low:
            volts = f"{cell:.2f} В/банку".replace(".", ",")
            text = volts + " — низька"
            short = "Батарея: " + volts
            out.append({"label": "Батарея", "text": text, "short": short, "group": "hardware", "level": "attention"})
        elif left is not None and 0 <= left < LEFT_LOW_PCT:
            text = f"залишок {round(left)} % — низький"
            short = f"Батарея: {round(left)} %"
            out.append({"label": "Батарея", "text": text, "short": short, "group": "hardware", "level": "attention"})
        fix = _number(t.get("gpsFix"))
        verdict = dict(gps or {})
        if verdict.get("gpsLevel"):
            # gps_source.verdict: the same decision «Обладнання» shows (the last answer held through a late poll).
            if verdict["gpsLevel"] == "warn":
                short = str(verdict.get("gpsBrief") or "GPS: фікс втрачено")
                text = short.removeprefix("GPS: ") + ": дрон не знає, де він, «додому» не повернеться"
                out.append({"label": "GPS", "text": text, "short": short, "group": "hardware", "level": "attention"})
        # gps_quiet (gps_source.py): a drone without GPS, «Не вважати за проблему», or the position from Starlink.
        elif fix is not None and fix <= 1 and t.get("provider") != "CRSF" and not gps_quiet:
            text = "немає фіксу: дрон не знає, де він, «додому» не повернеться"
            short = "GPS: немає фіксу"
            out.append({"label": "GPS", "text": text, "short": short, "group": "hardware", "level": "attention"})
    s = dict(starlink or {})
    if s.get("blocked") is True:
        text = str(s.get("text") or "антена оновлюється або перезапускається")
        short = _fit("Starlink: " + str(s["short"]) if s.get("short") else text, "Starlink: ARM заборонено")
        out.append({"label": "Starlink", "text": text, "short": short, "group": "starlink", "level": "problem"})
    return out


class PreflightCheck(QObject):
    """Runs the link test once the flight screen opens and judges everything at its end; the flight bar shows what
    it found (problems), no window."""

    changed = Signal()
    problemFound = Signal()

    def __init__(
        self,
        link_test,
        telemetry=lambda: {},
        starlink=lambda: {},
        reports=None,
        gps_quiet=lambda: False,
        gps=lambda: None,
        cell_low=lambda: CELL_LOW_V,
    ):
        super().__init__()
        self._gps_quiet = gps_quiet
        self._cell_low = cell_low  # () -> the battery message's own threshold (V a cell, 0 = off)
        self._gps = gps  # () -> gps_source's state (its verdict), None without one
        self._link_test = link_test
        self._telemetry, self._starlink = telemetry, starlink
        self._reports = reports
        self._running = False
        self._result: dict = {}
        link_test.changed.connect(self._link_changed)
        # A problem that clears (battery swapped, GPS fix, the dish back) leaves the bar by itself.
        self._recheck = QTimer(self)
        self._recheck.setInterval(RECHECK_MS)
        self._recheck.timeout.connect(self.recheck)
        # A «bad» link is tested again until it passes (its verdict then leaves the bar and lifts «ARM заборонено»).
        self._retesting = False
        self._retest = QTimer(self)
        self._retest.setSingleShot(True)
        self._retest.setInterval(RETEST_GAP_MS)
        self._retest.timeout.connect(self._start_retest)

    @Property(bool, notify=changed)
    def running(self):
        return self._running

    @Property("QVariantList", notify=changed)
    def problems(self):
        return list(self._result.get("problems") or [])

    @Slot(str, result="QVariantList")
    def problemsFor(self, group):
        """The problems the flight bar's «Зв’язок» ("link") or «Обладнання» ("hardware") block shows. The dish's update
        ban is group "starlink": it is shown only in the «Starlink» window (audit 2026-12-19: one event, one place)."""
        return [p for p in self.problems if p.get("group") == group]

    @Property(bool, notify=changed)
    def retesting(self):
        """A «bad» link is being tested again (the problem stays until a test passes)."""
        return self._retesting or self._retest.isActive()

    @Slot()
    def start(self):
        self._result = {}
        self._running = True
        self._recheck.stop()
        self._retest.stop()
        self._retesting = False
        self._link_test.start()
        self.changed.emit()

    @Slot()
    def stop(self):
        """The flight ended: nothing is shown any more."""
        self._recheck.stop()
        self._retest.stop()
        had = self._running or bool(self._result)
        if self._running or self._retesting:
            self._running = self._retesting = False
            self._link_test.stop()
        self._result = {}
        if had:
            self.changed.emit()

    @Slot()
    def recheck(self):
        """Battery, GPS and Starlink judged again (the link test's verdict stays for the flight)."""
        if self._running or not self._result:
            self._recheck.stop()
            return
        found = self._judge(self._result.get("link") or {})
        if found != self._result.get("problems"):
            self._result = dict(self._result, problems=found)
            self.changed.emit()
        if not found:
            self._recheck.stop()

    def _judge(self, link):
        retest = (link or {}).get("level") == "bad"
        return problems(
            link,
            self._telemetry(),
            self._starlink(),
            retesting=retest,
            gps_quiet=bool(self._gps_quiet()),
            gps=self._gps(),
            cell_low=self._cell_low(),
        )

    def _start_retest(self):
        self._retest.stop()
        if not self._result or self._running:
            return
        self._retesting = True
        self._link_test.start()

    def _link_changed(self):
        if self._retesting:
            self._retest_done()
            return
        if not self._running or self._link_test.running or not self._link_test.result:
            return
        self._running = False
        link = dict(self._link_test.result)
        found = self._judge(link)
        self._result = {"link": link, "problems": found}
        if self._reports is not None:
            self._reports.notePreflight(self._result)
        if link.get("level") == "bad":
            self._retest.start()
        self.changed.emit()
        if found:
            self._recheck.start()
            self.problemFound.emit()

    def _retest_done(self):
        if self._link_test.running or not self._link_test.result:
            return
        self._retesting = False
        link = dict(self._link_test.result)
        found = self._judge(link)
        self._result = dict(self._result, link=link, problems=found)
        if link.get("level") == "bad":
            self._retest.start()
        elif found and not self._recheck.isActive():
            self._recheck.start()
        self.changed.emit()
