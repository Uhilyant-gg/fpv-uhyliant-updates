import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QSettings

import flight_files
import flight_log as fl

APP = QCoreApplication.instance() or QCoreApplication([])
KEPT = []  # the runtimes of the test that runs now


def settle():
    """The journal is read in a thread that holds its runtime. Let go of earlier, the runtime (a Qt object) would be
    destroyed from that thread while the next test runs its events. The station keeps its one runtime until it ends."""
    until = time.monotonic() + 10
    while (
        any(lane.running for rt in KEPT if hasattr(rt, "_asks") for lane in rt._asks._lanes.values())
        and time.monotonic() < until
    ):
        APP.processEvents()  # a deletion ends, and the list is read again, in the test that asked for it
        time.sleep(0.01)
    for thread in threading.enumerate():
        if thread.name in ("flights-list", "flight-after", "flights-recount"):
            thread.join(10)
            assert not thread.is_alive(), thread.name
    KEPT.clear()


def recounted(rt):
    """The older figures of the list are counted again in a thread, after the list is shown."""
    until = time.monotonic() + 10
    while rt._recounts and time.monotonic() < until:
        APP.processEvents()
        time.sleep(0.005)
    assert not rt._recounts


@pytest.fixture(autouse=True)
def _settled():
    yield
    settle()


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make(tmp_path, samples):
    clock = Clock()
    times = {"now": datetime(2026, 11, 28, 10, 0, 0)}
    opened = []
    rt = fl.BlackBoxRuntime(
        lambda: samples[min(int(clock.t), len(samples) - 1)],
        lambda: {"camera": "Квадрик 7\"", "link": "Starlink IPv6"},
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat),
        default_folder=str(tmp_path / "box"),
        clock=clock,
        now=lambda: times["now"] + timedelta(seconds=clock.t),
        open_url=lambda url: opened.append(str(Path(url.toLocalFile()))) or True,
    )
    KEPT.append(rt)
    return rt, clock, opened


def fly(rt, clock, seconds):
    rt.setActive(True)
    for _ in range(seconds):
        clock.t += 1
        rt.tick()
    rt.setActive(False)


def wait_for(ready, seconds=10):
    until = time.monotonic() + seconds
    while not ready() and time.monotonic() < until:
        time.sleep(0.01)
    return ready()


def test_each_flight_gets_its_own_folder_with_seconds_events_and_summary(tmp_path):
    good = {
        "fps": 30,
        "lost": False,
        "latencyMs": 60,
        "lossPct": 0,
        "preset": "720p30",
        "armed": True,
        "verdictLevel": "ok",
        "verdictText": "",
    }
    lost = {
        "fps": 0,
        "lost": True,
        "latencyMs": None,
        "lossPct": 100,
        "preset": "720p30",
        "armed": True,
        "verdictLevel": "lost",
        "verdictText": "Starlink: перешкода в небі",
    }
    samples = [dict(good, armed=False)] + [good] * 10 + [lost] * 3 + [dict(good, fps=24, preset="540p30")] * 20
    rt, clock, opened = make(tmp_path, samples)
    finished = []
    rt.finished.connect(lambda: finished.append(1))
    fly(rt, clock, 34)
    folders = list((tmp_path / "box").iterdir())
    names = [f.name for f in folders]
    assert names == ["2026-11-28_10-00-00 Квадрик 7"], "date, time and camera; no quotes in the name"
    folder = folders[0]
    assert len((folder / "seconds.jsonl").read_text(encoding="utf-8").splitlines()) == 35
    events = [json.loads(x)["text"] for x in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events == [
        "Мотори увімкнено",
        "Відео зникло",
        "Причина: Starlink: перешкода в небі",
        "Відео повернулося",
        "Пресет відео: 540p30",
    ], events
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert (summary["outages"], summary["longestOutageS"], summary["durationS"]) == (1, 3, 34)
    assert summary["fpsMin"] == 24 and summary["causes"] == ["Starlink: перешкода в небі"]
    assert finished == [1], "a summary is shown after a real flight"
    text = (folder / "Підсумок.txt").read_text(encoding="utf-8")
    assert "Тривалість: 34 с" in text and "Без відео: 3 с (зв’язок зникав 1 раз)" in text
    assert "10:00 — Starlink: перешкода в небі (без відео 3 с)" in text, text
    assert rt.lastVerdict["level"] == "warn"
    assert [t["label"] for t in rt.lastTiles] == ["Тривалість", "Без відео", "Кадри", "Затримка"]
    rt.openLastFlight()
    assert opened == [str(folder)]


def test_a_short_visit_without_arming_leaves_nothing_in_the_journal(tmp_path):
    rt, clock, _ = make(tmp_path, [{"fps": 30, "lost": False}])
    finished = []
    rt.finished.connect(lambda: finished.append(1))
    fly(rt, clock, 5)
    flight_files.settle(5)  # its folder goes in a thread: leaving does not wait for the disk
    assert list((tmp_path / "box").iterdir()) == [] and rt.flights == []
    # …but its summary window still opens (owner 2026-12-12: after EVERY exit from the flight screen).
    assert finished == [1] and rt.lastSummary["short"] is True and rt.lastSummary["folder"] == ""
    assert rt.lastVerdict["level"] == "ok" and not rt.lastHasChart and not rt.openLastFlight()


def test_a_short_armed_flight_is_kept_and_shows_its_summary(tmp_path):
    rt, clock, _ = make(tmp_path, [{"fps": 30, "lost": False, "armed": True}])
    finished = []
    rt.finished.connect(lambda: finished.append(1))
    fly(rt, clock, 5)
    assert finished == [1] and len(list((tmp_path / "box").iterdir())) == 1 and "short" not in rt.lastSummary


def test_own_folder_setting(tmp_path):
    rt, clock, _ = make(tmp_path, [{"fps": 30}])
    assert rt.folderIsDefault and rt.folder == str(tmp_path / "box")
    assert rt.setFolder(str(tmp_path / "mine"))
    assert not rt.folderIsDefault
    root = tmp_path / "mine"
    fly(rt, clock, 30)
    assert [p.parent for p in root.glob("*/summary.json")] and not (tmp_path / "box").exists()
    rt.resetFolder()
    assert rt.folderIsDefault


def test_unwritable_folder_is_told_not_crashed(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    rt, clock, _ = make(tmp_path, [{"fps": 30}])
    rt._folder = str(blocker / "box")
    seen = []
    rt.finished.connect(lambda: seen.append(1))
    rt.setActive(True)
    assert rt.active
    clock.t += 30
    rt.tick()
    assert wait_for(lambda: rt._log.files.stuck)
    rt.tick()
    assert rt.notice == fl.JOURNAL_WAITS == rt.error, "said in flight, not only in «Звіти»"
    rt.setActive(False)
    assert seen == [1] and rt.notice == "", "the summary window opens after every flight"
    assert rt.lastSummary["durationS"] == 30 and rt.lastSummary["folder"] == ""
    assert fl.JOURNAL_LOST in [c["text"] for c in rt.lastVerdict["causes"]] and rt.error == fl.JOURNAL_LOST


def test_durations_in_plain_words():
    assert fl.format_duration(42) == "42 с"
    assert fl.format_duration(125) == "2 хв 05 с"
    assert fl.format_duration(3725) == "1 год 02 хв"
    assert fl.safe_name('a/b:c*"d"') == "a b c d"


def test_the_journal_lists_flights_newest_first_grouped_by_day(tmp_path):
    rt, clock, opened = make(tmp_path, [{"fps": 30, "lost": False, "verdictText": ""}])
    root = tmp_path / "box"
    for name, summary in (
        ("2026-11-26_09-15-00 Крило", {"durationS": 600, "outages": 2, "camera": "Крило"}),
        ("2026-11-27_18-40-10 Квадрик", {"durationS": 125, "outages": 0, "camera": "Квадрик"}),
        ("2026-11-28_08-05-00 Квадрик", None),
    ):
        (root / name).mkdir(parents=True)
        (root / name / fl.HEADER).write_text(json.dumps({"camera": name.split(" ")[1], "link": "Starlink IPv6"}))
        if summary:
            (root / name / "summary.json").write_text(json.dumps(summary))
    (root / "2026-11-27_18-40-10 Квадрик" / "events.jsonl").write_text(
        json.dumps({"time": "18:41:02", "text": "Відео зникло"}) + "\nbroken\n", encoding="utf-8"
    )
    (root / "not a flight").mkdir()
    rt.refresh()
    flights = rt.flights
    assert [f["day"] for f in flights] == ["Сьогодні", "Вчора", "26 листопада 2026"]
    assert [(f["time"], f["duration"], f["breaks"]) for f in flights] == [
        ("08:05", "", 0),
        ("18:40", "2 хв 05 с", 0),
        ("09:15", "10 хв 00 с", 2),
    ]
    assert not flights[0]["finished"]
    details = rt.flightDetails(flights[1]["path"])
    assert [e["text"] for e in details["events"]] == ["відео зникло"]
    assert details["tiles"][0]["value"] == "2 хв 5 с"
    assert details["latency"] == {"values": [], "lost": []}, "no seconds file: «немає даних»"
    assert rt.flightDetails(flights[0]["path"])["card"]["title"] == "Станцію закрито під час польоту"
    assert rt.flightDetails(str(tmp_path)) == {}, "only folders of this black box"
    assert not rt.deleteFlight(str(root / "not a flight"))
    assert rt.deleteFlight(flights[2]["path"])
    assert len(rt.flights) == 2 and (root / "not a flight").exists()
    assert wait_for(lambda: not Path(flights[2]["path"]).exists()), "its files go in a thread"
    rt.openFlight(rt.flights[0]["path"])
    assert opened == [rt.flights[0]["path"]]


def test_outage_sides_in_the_summary():
    from flight_log import summarize, summary_lines

    events = [
        {"kind": "outage", "text": "Обрив зв’язку 12 с · бік: тарілка · перешкода"},
        {"kind": "outage", "text": "Обрив зв’язку 3 с · бік: тарілка"},
        {"kind": "outage", "text": "Обрив зв’язку 5 с · бік: станція · Пропав інтернет на ПК пілота"},
        {"kind": "note", "text": "інше"},
    ]
    summary = summarize([], events, "", "", 60)
    assert summary["outageSides"] == {"тарілка": 2, "станція": 1}
    # Owner (2026-12-08): «Де обривався зв’язок» left the summary; the cause lines tell it.
    assert not any(line.startswith("Де обривався") for line in summary_lines(summary))


def test_alerts_camera_and_preflight_become_causes_of_the_summary(tmp_path):
    hot = {"camera-hot": {"level": "warning", "text": "Камера гаряча: 84 °C · стежте"}}
    samples = [{"fps": 30, "lost": False, "armed": True, "alerts": {}}] * 5
    samples += [{"fps": 30, "lost": False, "armed": True, "alerts": hot}] * 30
    rt, clock, _ = make(tmp_path, samples)
    rt.setActive(True)
    rt.notePreflight([{"label": "Батарея", "text": "3,4 В на банку"}])
    for _ in range(34):
        clock.t += 1
        rt.tick()
    rt.noteCamera("lost", {"host": "10.0.0.5"})
    rt.noteCamera("ignored", {"host": "10.0.0.5"})
    rt.setActive(False)
    verdict = rt.lastVerdict
    texts = [c["text"] for c in verdict["causes"]]
    assert verdict["level"] == "bad", "a camera that stopped answering is serious"
    assert texts[0] == "10:00 — перед польотом: Батарея — 3,4 В на банку", texts
    assert any(t.endswith("камера гаряча: 84 °C") for t in texts), "said once, not every second"
    assert any(
        t.endswith("камера перестала відповідати (зависла або вимкнулась) і до кінця польоту не повернулась")
        for t in texts
    ), texts


def test_leaving_the_flight_screen_reads_the_journal_off_the_gui_thread(tmp_path):
    """«Вийти» stalled the screen 1.2 s (2026-12-10): every flight's JSON was read on the GUI thread."""
    samples = [{"fps": 30, "lost": False, "armed": True, "verdictLevel": "ok", "verdictText": ""}]
    rt, clock, _ = make(tmp_path, samples)
    readers = []
    real = fl.list_flights
    fl.list_flights = lambda root, today: readers.append(threading.current_thread().name) or real(root, today)
    # What earlier test files left for the event loop goes first: on the Windows runner that tail took over 3 s in ONE
    # processEvents() call (2026-12-24: the loop below ran once, the list was read in 0 s and never handed over).
    QCoreApplication.processEvents()
    try:
        fly(rt, clock, fl.SHORT_FLIGHT_S + 5)
        deadline = time.monotonic() + 15
        while not rt.flights and time.monotonic() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.01)
    finally:
        fl.list_flights = real
    assert readers == ["flights-list"], readers
    assert len(rt.flights) == 1


def test_the_answer_of_an_outage_is_not_the_flights_delay():
    """Bench 2.1.50: «Затримка 1014 мс найбільша» from a second in the middle of an outage (the flight had 3-13 ms)."""
    from flight_log import summarize

    good = {"fps": 30, "lost": False, "latencyMs": 9, "lossPct": 0}
    away = {"fps": 0, "lost": True, "latencyMs": None, "lossPct": 100}
    samples = [dict(good, t=i) for i in range(20)]
    samples += [dict(away, t=20 + i) for i in range(4)] + [
        dict(away, t=24, latencyMs=1014),
        dict(away, t=25, latencyMs=11),
    ]
    samples += [dict(good, t=26 + i, latencyMs=13) for i in range(20)]
    summary = summarize(samples, [], "2026-12-23T22:42:47", "2026-12-23T22:43:33", 46)
    assert summary["latencyMaxMs"] == 13 and summary["latencyAvgMs"] == 11


def rows_of(count, **fields):
    return [{"t": i, "fps": 30, "lost": False, "armed": True, **fields} for i in range(count)]


def test_the_sleep_of_the_pc_is_no_flight_time():
    samples = rows_of(200)
    for s in samples[100:]:
        s["t"] += 1200
    summary = fl.summarize(samples, [], "2026-12-31 10:00:00", "2026-12-31 10:23:20", 1400)
    assert summary["durationS"] == 200 and summary["sleptS"] == 1200
    assert summary["verdict"]["title"] == "Були збої"
    assert "ПК спав" in summary["verdict"]["causes"][0]["text"]


def test_an_old_summary_loses_its_sleep_once(tmp_path):
    folder = tmp_path / "2026-12-31_10-00-00"
    folder.mkdir()
    samples = rows_of(200)
    for s in samples[100:]:
        s["t"] += 1200
    (folder / "seconds.jsonl").write_text("".join(json.dumps(s) + "\n" for s in samples), encoding="utf-8")
    old = {"v": 4, "started": "2026-12-31 10:00:00", "ended": "2026-12-31 10:23:20", "durationS": 1400}
    for _ in range(2):  # the second time as a later version would count it
        (folder / "summary.json").write_text(json.dumps(old), encoding="utf-8")
        old = {**fl.recount(folder), "v": 4}
        assert old["durationS"] == 200, old


def test_one_bad_second_of_the_position_is_no_record():
    """Audit 2026-12-31, 9: «12 000 м» and «5400 км від дому» from one second; −30 m as the highest point."""
    samples = rows_of(60, altitude=20, homeDistance=100)
    samples[30].update(altitude=12000, homeDistance=5_400_000)
    samples[0].update(altitude=900)
    summary = fl.summarize(samples, [], "", "", 60)
    assert (summary["maxAltM"], summary["maxDistM"]) == (20, 100)
    fast = [dict(s, altitude=i * 60, homeDistance=i * 120) for i, s in enumerate(rows_of(60))]
    summary = fl.summarize(fast, [], "", "", 60)
    assert (summary["maxAltM"], summary["maxDistM"]) == (59 * 60, 59 * 120), "a fast drone is no bad reading"
    gap = [dict(s, homeDistance=100 if i < 30 else 5000) for i, s in enumerate(rows_of(60))]
    for s in gap[15:30]:
        del s["homeDistance"]
    assert fl.summarize(gap[:33], [], "", "", 60)["maxDistM"] == 100
    for s in gap[30:]:
        s["t"] += 20  # silent for 36 s: it really flew that far
    assert fl.summarize(gap, [], "", "", 60)["maxDistM"] == 5000
    below = fl.summarize(rows_of(60, altitude=-30), [], "", "", 60)
    assert below["maxAltM"] == 0
    none = fl.summarize(rows_of(60), [], "", "", 60)
    assert none["maxAltM"] is None and none["maxDistM"] is None


def test_the_average_loss_is_of_the_time_with_a_link():
    """Audit 2026-12-31, 10: 100 s of an outage made «33 % in average» of a clean link."""
    samples = rows_of(300, lossPct=0)
    for s in samples[100:200]:
        s.update(lost=True, lossPct=100)
    assert fl.summarize(samples, [], "2026-12-31 10:00:00", "", 300)["lossAvgPct"] == 0


def test_the_loss_that_broke_the_video_is_the_largest_one_and_contradicts_nothing():
    """Review of PR 1094: 70 % in the break became 0 %; «0 % · макс 70» would look like an error."""
    import flight_journal

    def told(samples):
        summary = fl.summarize(samples, [], "", "", 60)
        tile = next(t for t in flight_journal.tiles(summary) if t["label"] == "Втрати, середні")
        return summary["lossAvgPct"], summary["lossMaxPct"], f"{tile['value']} {tile['unit']}"

    samples = rows_of(60, lossPct=0)
    assert told(samples) == (0, 0, "0 % · макс 0")
    samples[20].update(lossPct=6)
    assert told(samples) == (0.1, 6, "0,1 % · макс 6")
    samples[30].update(lossPct=70, lost=True)
    assert told(samples) == (0.1, 70, "0,1 % · в обриві до 70")
    assert told([dict(s, lossPct=None) for s in samples])[2].strip() == "—"
