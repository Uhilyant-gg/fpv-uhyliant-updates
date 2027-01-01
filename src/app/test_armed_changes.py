"""Every time the station heard that the motors were on is in the flight journal (trial 2.1.54-rc4, fault I)."""

import json
import time
import struct

import pytest
from PySide6.QtCore import QObject, QSettings, Signal
from pymavlink import mavutil

import mavlink_runtime
import msp_runtime
import telemetry_provider
from armed_changes import ArmedChanges
from test_flight_log import KEPT, Clock, fl, settle


@pytest.fixture(autouse=True)
def _settled():
    yield
    settle()


def journal(tmp_path, clock, take, armed_of=lambda: None):
    rt = fl.BlackBoxRuntime(
        lambda: {"fps": 30, "lost": False, "armed": armed_of()},
        lambda: {"camera": "Квадрик"},
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat),
        default_folder=str(tmp_path / "box"),
        clock=clock,
        armed_changes=take,
    )
    KEPT.append(rt)
    return rt


def armed_events(rt):
    log = rt._log
    return [(e["t"], e["text"]) for e in log.events if e["kind"] == "armed"]


class Flight:
    """The journal's looks once a second, the controller's words whenever they come."""

    def __init__(self, tmp_path, start=100.0):
        self.clock = Clock()
        self.clock.t = start
        self.start = start
        self.source = ArmedChanges()
        self.rt = journal(tmp_path, self.clock, lambda: self.source.take(), lambda: self.source.last)

    def say(self, t, armed):
        self.clock.t = self.start + t
        self.source.note(armed, self.clock.t)

    def look(self, t):
        self.clock.t = self.start + t
        self.rt.tick()

    def open(self):
        self.clock.t = self.start
        self.rt.setActive(True)


def test_an_arm_between_two_looks_is_written_with_its_time_and_length(tmp_path):
    f = Flight(tmp_path)
    f.say(-0.3, False)
    f.open()
    f.say(0.2, False)
    f.look(1)
    f.say(1.2, True)
    f.say(1.7, False)
    f.look(2)
    f.look(3)
    assert armed_events(f.rt) == [(1.2, "Мотори увімкнено"), (1.7, "Мотори вимкнено (були увімкнені близько 0,5 с)")]
    log = f.rt._log
    assert log.events[-1]["data"] == {"seconds": 0.5}

    # In the files too, and the same text once in the journal's window.
    # (a thread writes them: flight_files.py)
    def written():
        lines = [json.loads(x) for x in (log.folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        return [x["t"] for x in lines if x["kind"] == "armed"]

    until = time.monotonic() + 10
    while written() != [1.2, 1.7] and time.monotonic() < until:
        time.sleep(0.01)
    assert written() == [1.2, 1.7]


def test_two_short_arms_in_one_second_are_two(tmp_path):
    f = Flight(tmp_path)
    f.say(0, False)
    f.open()
    for t, armed in ((0.1, True), (0.3, False), (0.6, True), (0.8, False)):
        f.say(t, armed)
    f.look(1)
    assert [t for t, _ in armed_events(f.rt)] == [0.1, 0.3, 0.6, 0.8]


def test_repeated_late_and_missing_telemetry_invent_nothing(tmp_path):
    f = Flight(tmp_path)
    f.say(0, False)
    f.open()
    f.say(0.5, True)
    f.look(1)
    f.say(1.0, True)
    f.say(1.5, True)
    f.look(2)
    f.look(9)  # silence: unknown is not «off»
    f.look(10)
    f.say(10.5, True)
    f.look(11)
    assert armed_events(f.rt) == [(0.5, "Мотори увімкнено")]
    f.say(40.5, False)  # after half a minute of silence: when they stopped nobody knows
    f.look(41)
    assert armed_events(f.rt)[1:] == [(40.5, "Мотори вимкнено (були увімкнені не довше 40 с)")]


def test_motors_already_on_when_the_flight_opens(tmp_path):
    f = Flight(tmp_path)
    f.say(-50, False)
    f.say(-5, True)
    f.say(-0.2, True)
    f.open()
    f.say(2.5, False)
    f.look(3)
    assert armed_events(f.rt) == [
        (0.0, "Мотори вже були увімкнені"),
        (2.5, "Мотори вимкнено (були увімкнені щонайменше 2,5 с)"),
    ]


def test_an_old_answer_before_the_flight_says_nothing(tmp_path):
    f = Flight(tmp_path)
    f.say(-60, True)  # the drone was unplugged armed a minute ago
    f.open()
    f.look(1)
    f.say(1.5, False)
    f.look(2)
    assert armed_events(f.rt) == []


def test_another_controller_starts_from_nothing(tmp_path):
    f = Flight(tmp_path)
    f.say(0, True)
    f.open()
    f.source.forget()
    f.say(0.5, False)
    f.look(1)
    assert armed_events(f.rt) == [(0.0, "Мотори вже були увімкнені")]


def test_a_short_visit_with_a_short_arm_stays_in_the_journal(tmp_path):
    f = Flight(tmp_path)
    f.say(0, False)
    f.open()
    f.look(1)
    f.say(1.3, True)
    f.say(1.6, False)  # and the flight screen closes before the next look
    log = f.rt._log
    f.rt.setActive(False)
    assert [e["t"] for e in log.events if e["kind"] == "armed"] == [1.3, 1.6]
    assert log.folder.is_dir()
    settle()


def test_a_broken_source_never_stops_the_journal(tmp_path):
    clock = Clock()

    def broken():
        raise RuntimeError("x")

    rt = journal(tmp_path, clock, broken)
    rt.setActive(True)
    clock.t = 1
    rt.tick()
    assert len(rt._log.samples) == 2


def status(armed):
    payload = struct.pack("<HHHIB", 0, 0, 0, int(armed), 0)
    body = bytes((len(payload), msp_runtime.MSP_STATUS)) + payload
    crc = 0
    for b in body:
        crc ^= b
    return b"$M>" + body + bytes((crc,))


def test_msp_tells_an_arm_shorter_than_the_screens_refresh():
    clock = Clock()
    msp = msp_runtime.MspRuntime(clock=clock)
    router = telemetry_provider.TelemetryRouter(
        [telemetry_provider.MspProvider(msp)], active="MSP", settings=Settings()
    )
    for t, armed in ((1.0, False), (1.5, True), (1.52, True), (1.54, False)):
        clock.t = t
        msp.feed(status(armed))
    changes, last, seen = router.take_armed()
    assert [(c.at, c.armed) for c in changes] == [(1.0, False), (1.5, True), (1.54, False)]
    assert (last, seen) == (False, 1.54)
    assert router.take_armed()[0] == []
    msp.start_polling(same_controller=False)
    assert router.take_armed()[1] is None


class Settings:
    def value(self, _key, default=None):
        return default

    def setValue(self, *_):
        pass

    def sync(self):
        pass


def test_mavlink_tells_every_heartbeats_change_and_forgets_another_drone(monkeypatch):
    mav = mavlink_runtime.MavlinkRuntime(auto_start=False)
    worker = mavlink_runtime.MavlinkWorker("udp:x", 0, armed_changes=mav.armed_changes)
    link = mavutil.mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    link.robust_parsing = True

    def beat(armed):
        mode = mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED if armed else 0
        raw = mavutil.mavlink.MAVLink_heartbeat_message(2, 3, mode, 0, 4, 3).pack(link)
        worker._handle(link.parse_char(raw))

    for armed in (False, True, True, False):
        beat(armed)
    changes, last, _ = mav.armed_changes.take()
    assert [c.armed for c in changes] == [False, True, False] and last is False
    mav.start_polling(same_controller=False)
    assert mav.armed_changes.take()[1] is None


def test_only_the_chosen_protocol_speaks_and_one_without_arming_is_silent():
    class Runtime(QObject):
        changed = Signal()
        telemetry, error = {}, ""

    one, two, crsf = Runtime(), Runtime(), Runtime()
    one.armed_changes, two.armed_changes = ArmedChanges(), ArmedChanges()
    P = telemetry_provider.TelemetryProvider
    router = telemetry_provider.TelemetryRouter(
        [P("A", one), P("B", two), P("C", crsf)], active="A", settings=Settings()
    )
    two.armed_changes.note(True, 1.0)
    assert router.take_armed() == ([], None, None)
    router.select("B")
    # What it said while nobody listened is no news, what it says now is known.
    assert router.take_armed() == ([], True, 1.0)
    router.select("C")
    assert router.take_armed() == ([], None, None)


def test_the_station_gives_the_journal_its_armed_changes():
    from pathlib import Path

    text = (Path(__file__).parent / "startup_flight.py").read_text(encoding="utf-8")
    assert "armed_changes=telemetry.take_armed" in text


def test_a_silence_in_the_middle_of_an_arm_makes_its_length_inexact(tmp_path):
    f = Flight(tmp_path)
    f.say(0, False)
    f.open()
    f.say(0.5, True)
    f.look(1)
    f.say(30.5, True)  # half a minute of silence: a disarm and a new ARM may have been in it
    f.look(31)
    f.say(31.0, False)
    f.look(32)
    assert armed_events(f.rt) == [(0.5, "Мотори увімкнено"), (31.0, "Мотори вимкнено (були увімкнені не довше 30 с)")]
    assert "data" not in f.rt._log.events[-1]


def test_the_recorder_and_its_chart_have_the_arm_at_its_own_time_even_in_the_last_second(tmp_path):
    import time

    import flight_recorder

    source = ArmedChanges()
    source.note(False, time.monotonic())
    rt = fl.BlackBoxRuntime(
        lambda: {"fps": 30},
        lambda: {"camera": "Квадрик"},
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat),
        default_folder=str(tmp_path / "box"),
        recorder_sample=lambda slow: {"fps": 30},
        run_async=False,
        armed_changes=source.take,
    )
    KEPT.append(rt)
    rt.setActive(True)
    folder = rt._log.folder
    time.sleep(0.6)
    now = time.monotonic()
    source.note(True, now - 0.4)
    source.note(False, now - 0.1)
    rt.setActive(False)  # no look in between: the last second of the flight
    _, _, events = flight_recorder.load(folder / flight_recorder.FILE)
    on, off = (e for e in events if e["ev"] == "flight-armed")
    assert on["text"] == "Мотори увімкнено" and off["text"].startswith("Мотори вимкнено")
    assert off["t"] - on["t"] == pytest.approx(0.3, abs=0.03)
    journal_t = [json.loads(x)["t"] for x in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert journal_t == pytest.approx([on["t"], off["t"]], abs=0.2)


def test_the_journal_window_shows_arms_in_their_order_and_each_of_them():
    import flight_journal

    def event(t, clock, kind, text):
        return {"t": t, "time": clock, "kind": kind, "text": text}

    on, off = "Мотори увімкнено", "Мотори вимкнено (були увімкнені близько 0,3 с)"
    written = [  # as in the file: the note came before the look that wrote the ARMs
        event(2.9, "10:00:03", "note", "Нотатка"),
        event(2.0, "10:00:02", "armed", on),
        event(2.3, "10:00:02", "armed", off),
        event(2.5, "10:00:02", "armed", on),
        event(2.8, "10:00:02", "armed", off),
    ]
    rows = flight_journal.plain_events(written)
    assert [row["time"] for row in rows] == ["10:00:02", "10:00:03"]
    assert rows[0]["text"].count("увімкнено") == 2 and rows[0]["text"].count("вимкнено") == 2
    assert [e["t"] for e in fl.in_time(written)] == [2.0, 2.3, 2.5, 2.8, 2.9]


@pytest.mark.parametrize(
    ("last_word", "text"),
    [(True, "Мотори вже були увімкнені"), (False, "Мотори увімкнено")],
)
def test_a_flight_opened_in_a_silence_tells_an_old_arm_from_a_new_one(tmp_path, last_word, text):
    f = Flight(tmp_path)
    f.say(-10, last_word)
    f.open()
    f.look(1)
    f.say(2.0, True)
    f.look(3)
    assert armed_events(f.rt) == [(2.0, text)]
    f.say(3.5, True)
    f.say(4.0, False)
    f.look(5)
    assert armed_events(f.rt)[1:] == [(4.0, "Мотори вимкнено (були увімкнені щонайменше 2,0 с)")]
