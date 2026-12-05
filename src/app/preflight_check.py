"""The daily checks at «Почати політ», silently (owner, 2026-12-05, «менше кнопок», option А): the link test (20 s),
the battery, GPS and Starlink. No window while everything is fine; «Передпольотна перевірка» opens only on a problem.

A camera without a flight controller flies too (owner): no flight-controller data means no battery or GPS to judge,
never a problem by itself.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

CELL_LOW_V = 3.5  # the same limits as «Обладнання» → «Живлення» (amber below)
LEFT_LOW_PCT = 20


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN = unknown


def problems(link: dict, telemetry: dict, starlink: dict) -> list[dict]:
    """[{label, text}] of what should stop the pilot; [] = fly."""
    out = []
    link = dict(link or {})
    if link.get("level") == "bad":
        out.append({"label": "Зв’язок", "text": str(link.get("title") or "зв’язок поганий")})
    t = dict(telemetry or {})
    if t.get("connected") is True and t.get("health") != "stale":
        cell, left = _number(t.get("cellVoltage")), _number(t.get("batteryRemaining"))
        if cell is not None and 0 < cell < CELL_LOW_V:
            out.append(
                {"label": "Батарея", "text": f"{cell:.2f} В на банку".replace(".", ",") + " — замало для польоту"}
            )
        elif left is not None and 0 <= left < LEFT_LOW_PCT:
            out.append({"label": "Батарея", "text": f"залишок {round(left)}% — замало для польоту"})
        fix = _number(t.get("gpsFix"))
        if fix is not None and fix <= 1 and t.get("provider") != "CRSF":
            out.append({"label": "GPS", "text": "немає фіксу: дрон не знає, де він, «додому» не повернеться"})
    s = dict(starlink or {})
    if s.get("blocked") is True:
        out.append({"label": "Starlink", "text": str(s.get("text") or "антена оновлюється або перезавантажується")})
    return out


class PreflightCheck(QObject):
    """Runs the link test once the flight screen opens and judges everything at its end."""

    changed = Signal()
    problemFound = Signal()

    def __init__(self, link_test, telemetry=lambda: {}, starlink=lambda: {}, reports=None):
        super().__init__()
        self._link_test = link_test
        self._telemetry, self._starlink = telemetry, starlink
        self._reports = reports
        self._running = False
        self._result: dict = {}
        link_test.changed.connect(self._link_changed)

    @Property(bool, notify=changed)
    def running(self):
        return self._running

    @Property("QVariantList", notify=changed)
    def problems(self):
        return list(self._result.get("problems") or [])

    @Slot()
    def start(self):
        self._result = {}
        self._running = True
        self._link_test.start()
        self.changed.emit()

    @Slot()
    def stop(self):
        if self._running:
            self._running = False
            self._link_test.stop()
            self.changed.emit()

    def _link_changed(self):
        if not self._running or self._link_test.running or not self._link_test.result:
            return
        self._running = False
        link = dict(self._link_test.result)
        found = problems(link, self._telemetry(), self._starlink())
        self._result = {"link": link, "problems": found}
        if self._reports is not None:
            self._reports.notePreflight(self._result)
        self.changed.emit()
        if found:
            self.problemFound.emit()
