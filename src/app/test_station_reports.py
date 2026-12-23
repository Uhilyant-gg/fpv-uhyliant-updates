"""«Польотні логи» → «Звіти»: the station writes its reports by itself (owner, 2026-12-05, «менше кнопок»)."""

import json

from PySide6.QtCore import QCoreApplication, QObject, Signal

import preflight_check as pc
from station_reports import StationReports

APP = QCoreApplication.instance() or QCoreApplication([])


class Diagnostics:
    def build(self):
        return {"network": {"ok": True}, "password": "secret-value"}


def reports(tmp_path, **kw):
    return StationReports(
        tmp_path / "reports", tmp_path / "crash-reports", diagnostics=Diagnostics(), version="2.0.49", **kw
    )


def test_crash_reports_are_listed_with_the_station_reports(tmp_path):
    crashes = tmp_path / "crash-reports"
    crashes.mkdir()
    (crashes / "20261205-101010-00-error.json").write_text(
        json.dumps(
            {"kind": "error", "version": "2.0.48", "time": "2026-12-05 10:10:10", "text": "Traceback\nValueError: x"}
        ),
        encoding="utf-8",
    )
    (crashes / "running.json").write_text("{}", encoding="utf-8")
    r = reports(tmp_path)
    r.write("link-problems", "Проблем: 1", {"lines": ["Обрив зв’язку 3 с"]}, problem=True)
    kinds = [item["kind"] for item in r.items]
    assert kinds == ["link-problems", "crash"], "newest first, running.json is not a report"
    crash = r.items[1]
    assert (
        crash["title"] == "Збій програми"
        and "помилка в програмі" in crash["detail"]
        and "ValueError" in crash["detail"]
    )
    saved = json.loads(open(r.items[0]["path"], encoding="utf-8").read())
    assert saved["diagnostics"]["network"] == {"ok": True}
    assert "secret-value" not in json.dumps(saved), "passwords never go in"


class Flash(QObject):
    changed = Signal()
    way = "uart"
    message = ""
    log = "U-Boot> sf write"
    backupPath = "C:/backup.bin"

    def __init__(self):
        super().__init__()
        self.steps = [{"key": "backup"}, {"key": "flash"}, {"key": "done"}]
        self.step, self.busy = 0, False

    def go(self, step, busy, message=""):
        self.step, self.busy, self.message = step, busy, message
        self.changed.emit()


def test_the_camera_before_and_after_flashing_through_an_adapter(tmp_path):
    r = reports(tmp_path)
    flash = Flash()
    r.watch_camera_flash(flash)
    flash.go(0, True)
    flash.go(1, False)
    assert r.items == [], "nothing until it writes"
    flash.go(1, True)
    flash.go(2, False, "Готово")
    kinds = sorted(i["kind"] for i in r.items)
    assert kinds == ["camera-after-flash", "camera-before-flash"]
    assert "записана" in next(i for i in r.items if i["kind"] == "camera-after-flash")["detail"]


class Box(QObject):
    changed = Signal()
    active = False


class Doctor(QObject):
    outageRecorded = Signal(str)


def test_a_link_report_only_after_a_flight_with_problems(tmp_path):
    r = reports(tmp_path)
    box, doctor = Box(), Doctor()
    r.watch_flight(box, doctor)
    for lines in ([], ["Обрив зв’язку 4 с · бік: дрон"]):
        box.active = True
        box.changed.emit()
        for line in lines:
            doctor.outageRecorded.emit(line)
        box.active = False
        box.changed.emit()
    assert [i["kind"] for i in r.items] == ["link-problems"]
    assert "Обрив" in r.items[0]["detail"]


class LinkTest(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.running, self.result = False, {}

    def start(self):
        self.running, self.result = True, {}
        self.changed.emit()

    def stop(self):
        self.running = False

    def finish(self, level, cause=""):
        self.running, self.result = False, {"level": level, "title": "Зв’язок " + level, "cause": cause}
        self.changed.emit()


def test_silent_check_puts_problems_on_the_flight_bar_blocks(tmp_path):
    r = reports(tmp_path)
    link = LinkTest()
    state = {"telemetry": {}, "starlink": {}}
    check = pc.PreflightCheck(link, telemetry=lambda: state["telemetry"], starlink=lambda: state["starlink"], reports=r)
    opened = []
    check.problemFound.connect(lambda: opened.append(1))
    check.start()
    assert check.running and link.running
    link.finish("ok")
    assert opened == [] and check.problems == [], "no flight controller is not a problem (owner)"
    check.start()
    state["starlink"] = {"blocked": True, "text": "антена оновлюється"}
    link.finish("bad")
    assert opened == [1] and [p["label"] for p in check.problems] == ["Зв’язок", "Starlink"]
    # No window (owner, 2026-12-08): «Зв’язок» shows the link, red; the dish's ban is its own group (audit 2026-12-19).
    assert [p["level"] for p in check.problemsFor("link")] == ["problem"]
    assert [p["label"] for p in check.problemsFor("starlink")] == ["Starlink"]
    assert check.problemsFor("hardware") == []
    # The dish is back: Starlink leaves the bar; the link stays red until a link test passes.
    state["starlink"] = {}
    check.recheck()
    assert [p["label"] for p in check.problems] == ["Зв’язок"]
    check.stop()  # the flight ended
    assert check.problems == []


def test_a_bad_link_is_tested_again_until_it_passes(tmp_path):
    """Owner 2026-12-09: «Краще не летіти» (and «ARM заборонено») stayed red the whole flight over a green chain."""
    link = LinkTest()
    check = pc.PreflightCheck(link, reports=reports(tmp_path))
    check.start()
    link.finish("bad", cause="відео зникало 6 с")
    assert check.retesting and not link.running
    assert (
        check.problems[0]["text"] == "відео зникало 6 с · перевіряю ще раз"
    ), "the exact cause, and that it is retried"
    check._start_retest()  # the 1-s pause between tests
    assert link.running and check.problems, "the old verdict stays while the new test runs"
    link.finish("bad", cause="відео зникало 4 с")
    assert check.problems[0]["text"] == "відео зникало 4 с · перевіряю ще раз" and check.retesting
    check._start_retest()
    link.finish("ok")
    assert check.problems == [] and not check.retesting, "the link passed: nothing red any more"
    check.stop()


def test_battery_and_gps_only_when_the_flight_controller_sends_them():
    fc = {"connected": True, "cellVoltage": 3.4, "gpsFix": 1, "provider": "MSP"}
    assert [p["label"] for p in pc.problems({}, fc, {})] == ["Батарея", "GPS"]
    assert [(p["group"], p["level"]) for p in pc.problems({}, fc, {})] == [
        ("hardware", "attention"),
        ("hardware", "attention"),
    ]
    assert pc.problems({}, dict(fc, health="stale"), {}) == []
    assert pc.problems({}, {"connected": True, "batteryRemaining": 55, "gpsFix": 3}, {}) == []
    assert [p["label"] for p in pc.problems({}, {"connected": True, "batteryRemaining": 12}, {})] == ["Батарея"]
    assert pc.problems({"level": "warning"}, {"connected": False, "cellVoltage": 3.0}, {}) == []


def test_the_copy_for_claude_has_no_passwords_or_keys(tmp_path):
    copied = []
    r = reports(tmp_path, clipboard=copied.append)
    path = r.write(
        "link-problems",
        "Проблем: 1",
        {
            "lines": ["wg: PrivateKey = aaaKEY= password=hunter2"],
            "cameraPassword": "hunter2",
            "file": r"C:\Users\Someone\x.log",
            "url": "file:///C:/Users/Someone/y.qml",
        },
        problem=True,
    )
    assert r.copyForClaude(path)
    text = copied[0]
    assert "Проблеми зі зв’язком у польоті" in text and "PrivateKey = [redacted]" in text
    assert "hunter2" not in text and "aaaKEY" not in text and "Someone" not in text
    assert r.details(path)["what"][1] == "wg: PrivateKey = [redacted] password=[redacted]"
    assert not r.copyForClaude(str(tmp_path / "other.json"))


def test_reports_are_listed_by_day(tmp_path):
    r = reports(tmp_path)
    r.write("camera-lost", "камера не відповідає", {"returned": {"gapSeconds": 12}}, problem=True)
    row = r.items[0]
    assert (row["day"], row["icon"]) == ("Сьогодні", "camera")
    assert r.details(row["path"])["handled"]["title"] == "Так: камера повернулась сама"


def test_a_refresh_reads_only_new_or_changed_reports(tmp_path, monkeypatch):
    # Bench 2026-12-18: writing one report froze the screen 1029 ms while every report was read again.
    import station_reports

    reports = StationReports(tmp_path / "reports", tmp_path / "crash")
    first = reports.write("camera-restart", "перша", problem=True)
    reads = []
    real = station_reports._read_json
    monkeypatch.setattr(station_reports, "_read_json", lambda path: reads.append(path.name) or real(path))
    reports.write("camera-restart", "друга")
    assert len(reads) == 1 and reads[0] != first
    assert [r["detail"] for r in reports.items].count("перша") == 1


def test_at_the_start_the_reports_are_read_off_the_screens_thread(tmp_path):
    # Audit 2.1.48, L16: 150 reports read before the window appeared took 2.9 s on a cold disk.
    import json
    import threading
    import time

    import station_reports
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    folder = tmp_path / "reports"
    folder.mkdir()
    for i in range(5):
        (folder / f"r{i}.json").write_text(
            json.dumps({"kind": "link", "time": "2026-12-23 10:0%d:00" % i}), encoding="utf-8"
        )
    readers = []
    real = station_reports._read_json

    def spy(path):
        readers.append(threading.get_ident())
        return real(path)

    station_reports._read_json = spy
    try:
        reports = StationReports(folder, tmp_path / "crash", background=True)
        assert reports.items == [], "the constructor does not wait for the disk"
        deadline = time.monotonic() + 5
        while len(reports.items) < 5 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
    finally:
        station_reports._read_json = real
    assert len(reports.items) == 5
    assert readers and threading.get_ident() not in readers, "every file was read in the background thread"
