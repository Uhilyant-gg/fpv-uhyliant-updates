import gzip
import json
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QSettings

import camera_logs
import flight_chart
import flight_log as fl
import flight_recorder as fr

APP = QCoreApplication.instance() or QCoreApplication([])


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_samples_keep_only_changes_and_load_gives_whole_rows(tmp_path):
    clock = Clock()
    rec = fr.Recorder(tmp_path, {"flight": {"camera": "K"}}, clock=clock, flush_s=0.05)
    for i in range(30):
        clock.t = i * 0.1
        rec.sample({"fps": 30 if i < 20 else 0, "lost": i >= 20, "vbat": 16.81234, "camTempC": None})
    clock.t = 5.0
    rec.event("camera-action", "stty -F /dev/ttyS3 115200", host="10.47.0.2")
    stats = rec.close()
    assert stats["lines"] == 3, "the first sample whole, then one line for the change, and the event"
    lines = fr.read_lines(tmp_path / fr.FILE)
    assert lines[0]["format"] == fr.FORMAT and "fps" in lines[0]["fields"]
    assert lines[1]["full"] == 1 and lines[1]["vbat"] == 16.81 and "camTempC" not in lines[1]
    assert lines[2] == {"t": 2.0, "fps": 0, "lost": 1}
    header, rows, events = fr.load(tmp_path / fr.FILE)
    assert header["flight"] == {"camera": "K"}
    assert rows[-1] == {"t": 2.0, "fps": 0, "lost": 1, "vbat": 16.81}
    assert events[0]["ev"] == "camera-action" and events[0]["host"] == "10.47.0.2"


def test_a_field_that_disappears_is_written_as_null_and_full_samples_repeat(tmp_path):
    clock = Clock()
    rec = fr.Recorder(tmp_path, clock=clock)
    rec.sample({"a": 1, "b": 2})
    clock.t = 1
    rec.sample({"a": 1})
    clock.t = fr.FULL_EVERY_S + 1
    rec.sample({"a": 1})
    rec.close()
    lines = fr.read_lines(tmp_path / fr.FILE)
    assert lines[2] == {"t": 1, "b": None} and lines[3]["full"] == 1
    _, rows, _ = fr.load(tmp_path / fr.FILE)
    assert rows[1] == {"t": 1, "a": 1}


def test_events_never_carry_secrets(tmp_path):
    fr.start(tmp_path)
    fr.event("error", "login failed password=hunter2", token="abc123", note="ok")
    fr.stop()
    text = gzip.open(tmp_path / fr.FILE, "rt", encoding="utf-8").read()
    assert "hunter2" not in text and "abc123" not in text and '"note":"ok"' in text


def test_module_event_does_nothing_without_a_flight(tmp_path):
    assert not fr.recording()
    fr.event("error", "nobody listens")  # no exception, nothing written


def test_a_file_cut_by_a_power_loss_still_reads_what_was_flushed(tmp_path):
    rec = fr.Recorder(tmp_path, flush_s=0.02)
    rec.sample({"fps": 30})
    time.sleep(0.2)  # flushed by the writer
    data = (tmp_path / fr.FILE).read_bytes()
    rec.close()
    cut = tmp_path / "cut.jsonl.gz"
    cut.write_bytes(data)  # no gzip trailer: as after a power cut
    lines = fr.read_lines(cut)
    assert lines[0]["format"] == fr.FORMAT and lines[1]["fps"] == 30


def _flight(root: Path, name: str, size: int) -> Path:
    folder = root / name
    folder.mkdir()
    (folder / fl.HEADER).write_text("{}", encoding="utf-8")
    (folder / fr.FILE).write_bytes(b"x" * size)
    (folder / "summary.json").write_text("{}", encoding="utf-8")
    return folder


def test_rotation_keeps_the_newest_detail_by_count_and_size_and_never_the_summary(tmp_path):
    flights = [_flight(tmp_path, f"2026-12-0{i}_10-00-00", 100) for i in range(1, 6)]
    fr.prune_detail(flights, keep=3, cap=10_000)
    assert [(f / fr.FILE).exists() for f in flights] == [False, False, True, True, True]
    assert all((f / "summary.json").exists() for f in flights)
    flights = [_flight(tmp_path, f"2026-12-1{i}_10-00-00", 100) for i in range(1, 4)]
    fr.prune_detail(flights, keep=50, cap=250)
    assert [(f / fr.FILE).exists() for f in flights] == [False, True, True]


def test_rotation_never_touches_the_flight_being_written(tmp_path):
    flights = [_flight(tmp_path, f"2026-12-0{i}_10-00-00", 100) for i in range(1, 4)]
    fr.prune_detail(flights, keep=1, cap=10_000, skip=flights[-1])
    assert [(f / fr.FILE).exists() for f in flights] == [False, True, True]


def test_chart_marks_outages_and_holds_and_lists_events(tmp_path):
    clock = Clock()
    rec = fr.Recorder(tmp_path, {"flight": {"camera": "K", "started": "2026-12-08 10:00:00"}}, clock=clock)
    for i in range(100):
        clock.t = i * 0.1
        rec.sample({"fps": 0 if 30 <= i < 50 else 30, "lost": 30 <= i < 50, "held": 70 <= i < 75, "vbat": 16 - i / 100})
    rec.event("camera-lost", "Камера не відповідає </script><b>")
    rec.close()
    assert flight_chart.write(tmp_path)
    page = (tmp_path / fr.CHART).read_text(encoding="utf-8")
    data = json.loads(page.split("const D = ", 1)[1].split(";\n", 1)[0])
    assert data["outages"] == [[3.0, 5.0]] and data["held"] == [[7.0, 7.5]]
    assert [lane["key"] for lane in data["lanes"]] == ["fps", "vbat"]
    assert data["events"][0]["kind"] == "Камера зникла"
    assert "<script>\"" not in page.split("const D = ", 1)[1].split(";\n", 1)[0]


def test_building_the_chart_in_the_background_lets_the_screen_in(tmp_path, monkeypatch):
    """Stall 1169 ms (bench 2.1.40): the «flight-after» thread held Python while it drew the chart, so every value the
    screen read back waited for it. Off the screen's thread the chart now pauses often; on it, it never sleeps."""
    recorder = fr.start(tmp_path, {"flight": {"started": "x"}})
    for i in range(50):
        recorder.sample({"fps": 30 + i % 2})
    fr.stop()
    naps = []
    monkeypatch.setattr(fr, "BUSY_S", 0.0)
    monkeypatch.setattr(fr.time, "sleep", lambda s: naps.append(threading.current_thread().name))

    assert flight_chart.write(tmp_path)
    assert not naps, "the screen's thread never sleeps"

    worker = threading.Thread(target=flight_chart.write, args=(tmp_path,), name="flight-after")
    worker.start()
    worker.join(10)
    assert naps.count("flight-after") > 10


def test_chart_keeps_spikes_when_thinning_long_flights():
    rows = [{"t": i / 10, "x": 5} for i in range(20000)]
    rows[12345]["x"] = 99
    points = flight_chart._series(rows, "x")
    assert len(points) <= flight_chart.MAX_POINTS + 2 and max(v for _, v in points) == 99


class Shell:
    def __init__(self, fail_times, calls):
        self.fail_times, self.calls = fail_times, calls

    def run(self, command):
        self.calls.append(command)
        return 0, "line password=secret\n" if "logread" in command else ""


def test_camera_logs_are_read_only_and_retried_until_the_camera_answers(tmp_path):
    calls, tries = [], []

    @contextmanager
    def shell_for(host):
        tries.append(host)
        if len(tries) < 3:
            raise OSError("no route")
        yield Shell(0, calls)

    assert camera_logs.pull(tmp_path, lambda: "10.47.0.2", shell_for, tries=4, sleep=lambda s: None)
    assert len(tries) == 3
    text = (tmp_path / fr.CAMERA_LOGS / "logread.txt").read_text(encoding="utf-8")
    assert "secret" not in text
    for command in calls:
        for word in ("rm ", "reboot", "killall", "stty", "fw_setenv", ">"):
            assert word not in command.replace("2>/dev/null", ""), command


def test_camera_logs_try_every_known_address_of_the_camera(tmp_path):
    # 2026-12-09: after a hang the camera came back at another address; the live connection knew none.
    tries = []

    @contextmanager
    def shell_for(host):
        tries.append(host)
        if host != "192.0.2.10":
            raise OSError("no route")
        yield Shell(0, [])

    hosts = camera_logs.candidates("", "10.47.1.0", "192.0.2.10", "8.8.8.8", "10.47.1.0")
    assert hosts == ["10.47.1.0", "192.0.2.10"], "own networks only, each once"
    assert camera_logs.pull(tmp_path, lambda: hosts, shell_for, tries=2, sleep=lambda s: None)
    assert tries == ["10.47.1.0", "192.0.2.10"]
    assert "192.0.2.10" in (tmp_path / fr.CAMERA_LOGS / "README.txt").read_text(encoding="utf-8")


def test_camera_logs_say_which_addresses_were_tried(tmp_path):
    @contextmanager
    def shell_for(host):
        raise OSError("no route")
        yield

    assert not camera_logs.pull(tmp_path, lambda: ["10.47.1.0"], shell_for, tries=2, sleep=lambda s: None)
    text = (tmp_path / fr.CAMERA_LOGS / "README.txt").read_text(encoding="utf-8")
    assert "пробував: 10.47.1.0" in text and "невідома" not in text


def test_a_viewer_who_leaves_takes_no_logs_from_the_pilots_camera(tmp_path):
    """Bench, 2027-01-01: the logs read after a viewer's «Вийти» cost the pilot's second video its frames."""
    tries, there = [], [False, True]

    @contextmanager
    def shell_for(host):
        tries.append(host)
        raise OSError("no route")
        yield

    def pull(folder, elsewhere):
        return camera_logs.pull(
            folder, lambda: "192.0.2.10", shell_for, tries=4, sleep=lambda s: None, elsewhere=elsewhere
        )

    assert not pull(tmp_path / "a", lambda: True) and tries == []
    assert "інша станція" in (tmp_path / "a" / fr.CAMERA_LOGS / "README.txt").read_text(encoding="utf-8")
    assert not pull(tmp_path / "b", lambda: there.pop(0)) and len(tries) == 1, "somebody took the drone between tries"


def test_the_logs_of_an_own_flight_without_telemetry_wait_until_nobody_flies(tmp_path):
    """A viewer looked on as the pilot left: the drone is his within a second, and armed or not was never known."""
    now, mine, tries = [0.0], [True], []
    seat = camera_logs.Seat(lambda device: not mine[0], clock=lambda: now[0])
    seat.note("c1", None)
    mine[0] = False
    assert seat.waits("c1") and not seat.waits("c2") and not seat.waits("") and seat.leave_alone("c1")

    @contextmanager
    def shell_for(host):
        tries.append(now[0])
        yield Shell(0, [])

    def sleep(seconds):
        now[0] += seconds

    def pull(name, free, folder=True):
        now[0] = 0.0
        tries.clear()
        path = tmp_path / name
        if folder:
            path.mkdir()
        elsewhere = lambda: seat.leave_alone("c1")  # noqa: E731
        done = camera_logs.pull(path, lambda: "192.0.2.10", shell_for, sleep=sleep, elsewhere=elsewhere, free=free)
        return done, path

    done, path = pull("a", lambda: now[0] >= 300)
    assert done and tries == [300.0], "not one login before"
    assert (path / fr.CAMERA_LOGS / "logread.txt").exists()
    done, path = pull("b", lambda: False)
    assert not done and tries == [] and now[0] == camera_logs.LATER_S, "not for ever"
    assert "не стало відомо" in (path / fr.CAMERA_LOGS / "README.txt").read_text(encoding="utf-8")

    def deleted():
        import shutil

        shutil.rmtree(tmp_path / "c")
        return False

    done, path = pull("c", deleted)
    assert not done and not path.exists(), "a deleted flight does not come back"


def test_a_failed_try_and_a_moment_of_not_known_do_not_end_the_wait(tmp_path):
    """Review of PR 1098: after one failed try «being asked» counted as another pilot, and the logs were given up."""
    now, tries = [0.0], []

    @contextmanager
    def shell_for(host):
        tries.append(now[0])
        if len(tries) < 3:
            raise OSError("no answer")
        yield Shell(0, [])

    def sleep(seconds):
        now[0] += seconds

    free = lambda: now[0] >= 120 and now[0] not in (150.0, 180.0)  # noqa: E731 - asked again for two looks
    done = camera_logs.pull(tmp_path, lambda: "192.0.2.10", shell_for, sleep=sleep, elsewhere=lambda: True, free=free)
    assert done and tries == [120.0, 210.0, 240.0]
    assert "logread.txt" in [p.name for p in (tmp_path / fr.CAMERA_LOGS).iterdir()]


def test_waiting_for_the_logs_asks_only_what_is_known_already():
    now, told = [1000.0], [None]
    known = {"flown_by_other": False, "being_asked": False, "flown_unsure": False}

    class Agent:
        def __getattr__(self, name):
            return lambda _device: known[name]  # leave_alone, which may log in, is not there

    free = camera_logs.Free(Agent(), lambda _c, since: told[0] is not None and told[0] > since, lambda: now[0])
    assert not free("c1"), "no word of anybody is not «nobody»"
    told[0] = 1001.0
    assert free("c1")
    for word in known:
        known[word] = True
        now[0] += 10
        assert not free("c1")
        known[word] = False
        assert not free("c1"), "the group's word is from before it"
        told[0] = now[0] + 1
        assert free("c1")


def test_a_pilot_alone_without_telemetry_gets_his_logs_at_once(tmp_path):
    """As ever: nobody else flew the camera, so nothing is waited for."""
    seat = camera_logs.Seat(lambda device: False)
    seat.note("c1", None)

    def never(*_a):
        raise AssertionError("waited")

    @contextmanager
    def shell_for(host):
        yield Shell(0, [])

    assert seat.waits("c1")
    elsewhere = lambda: seat.leave_alone("c1")  # noqa: E731
    assert camera_logs.pull(tmp_path, lambda: "192.0.2.10", shell_for, sleep=never, elsewhere=elsewhere, free=never)


def test_only_an_own_flight_waits_for_its_logs():
    for armed, theirs in ((None, True), (True, False), (False, False)):
        seat = camera_logs.Seat(lambda device, t=theirs: t)
        seat.note("c1", armed)
        assert not seat.waits("c1")


def test_black_box_records_ten_times_a_second_and_offers_the_chart(tmp_path):
    clock = Clock()
    shown, opened = [], []
    asked = []

    def sample(slow):
        asked.append(slow)
        out = {"fps": 30, "lost": False, "armed": True}
        if slow:
            out["camTempC"] = 61
        return out

    rt = fl.BlackBoxRuntime(
        lambda: {"fps": 30, "lost": False, "armed": True},
        lambda: {"camera": "K", "cameraId": "abc"},
        settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat),
        default_folder=str(tmp_path / "box"),
        clock=clock,
        now=lambda: datetime(2026, 12, 8, 10, 0, 0) + timedelta(seconds=clock.t),
        open_url=lambda url: opened.append(Path(url.toLocalFile()).name) or True,
        recorder_sample=sample,
        after_flight=lambda folder, header: shown.append(header["cameraId"]),
        run_async=False,
        show_file=lambda path: shown.append(path.name) or True,
    )
    rt.setActive(True)
    for _ in range(25):
        clock.t += 1
        rt.tick()
        for _ in range(10):
            rt.record()
    rt._fast_at = time.monotonic() - 2.5  # the screen thread stood still 2,5 s (2026-12-09 17:49)
    rt.record()
    clock.t += 1
    rt.tick()
    assert 2300 <= rt._log.samples[-1]["guiLagMs"] <= 2600, "the 1-s sample keeps the stall for the summary"
    rt.tick()
    assert "guiLagMs" not in rt._log.samples[-1]
    rt.setActive(False)
    assert asked[:11] == [True] + [False] * 9 + [True]
    folder = next((tmp_path / "box").iterdir())
    _, rows, _ = fr.load(folder / fr.FILE)
    assert rows and all(r.get("camTempC") == 61 for r in rows), "slow values stay between their samples"
    assert rt.lastHasChart and (folder / fr.CHART).exists()
    assert rt.openLastChart() and opened == [fr.CHART]
    assert rt.showLastFile() and shown == ["abc", fr.FILE]
    assert rt.lastSummary["recorder"]["bytes"] > 0
    assert not fr.recording()


def test_overhead_is_negligible(tmp_path):
    """A 10-minute flight at 10 samples a second: the writer's CPU and the file size stay small."""
    clock = Clock()
    rec = fr.Recorder(tmp_path, clock=clock)
    began = time.perf_counter()
    for i in range(6000):
        clock.t = i / 10
        rec.sample(
            {
                "fps": 30 - (i % 3),
                "ctrlAgeMs": 10 + i % 17,
                "roll": (i % 90) - 45.5,
                "pitch": (i % 40) - 20.25,
                "vbat": 16.8 - i / 6000,
                "lq": 100 - i % 5,
                "decodeMs": 3.2 + (i % 7) / 10,
                "lateFrames": i % 2,
                "cpuPct": 12.5,
            }
        )
    put_s = time.perf_counter() - began
    stats = rec.close(timeout=30)
    assert put_s / 6000 < 0.0002, "the GUI thread only queues a dict"
    assert stats["bytes"] < 1_500_000, stats
    assert stats["writerCpuS"] < 6, stats


# --- audit 2.1.48, S17: a full or vanished disk must not end the record silently -----------------------------------
class _FullDisk:
    """The recorder's file once the disk is full: every write fails, as Windows does."""

    def write(self, text):
        raise OSError(28, "No space left on device")

    def flush(self):
        raise OSError(28, "No space left on device")

    def close(self):
        pass


def test_a_full_disk_moves_the_record_to_the_spare_folder_and_says_so(tmp_path):
    spare = tmp_path / "Запасна" / "flight-1"
    rec = fr.Recorder(tmp_path / "logs", {"flight": {"camera": "K"}}, flush_s=0.02, spare=spare)
    rec.sample({"fps": 30})
    time.sleep(0.1)
    rec._file = _FullDisk()
    for fps in (29, 28, 27):
        rec.sample({"fps": fps})
    rec.event("camera-lost", "Камера зникла")
    result = rec.close()
    assert result["movedTo"] == str(spare) and "No space left" in result["error"]
    header, rows, events = fr.load(spare / fr.FILE)
    assert header["movedFrom"] == str(tmp_path / "logs") and header["flight"] == {"camera": "K"}
    assert [r["fps"] for r in rows] == [29, 28, 27], "nothing after the failure is lost"
    assert [e["ev"] for e in events] == ["camera-lost"]
    _, before, _ = fr.load(tmp_path / "logs" / fr.FILE)
    assert [r["fps"] for r in before] == [30], "what was written before stays readable"


def test_a_folder_that_cannot_be_written_at_the_start_uses_the_spare_one(tmp_path):
    blocker = tmp_path / "logs"
    blocker.write_text("a file where the folder should be")
    rec = fr.Recorder(blocker / "flight-1", spare=tmp_path / "spare")
    rec.sample({"fps": 30})
    assert rec.close()["movedTo"] == str(tmp_path / "spare")
    assert [r["fps"] for r in fr.load(tmp_path / "spare" / fr.FILE)[1]] == [30]


def test_a_sleeping_spare_disk_does_not_hold_the_screen_when_the_flight_opens(tmp_path, monkeypatch):
    """Its own folder refuses and the spare disk takes its time: the writer waits for it, no line is lost."""
    (tmp_path / "logs").write_text("a file where the folder should be")
    awake, asked, opened = threading.Event(), [], fr._open_packed

    def slow(path):
        asked.append(threading.current_thread() is threading.main_thread())
        awake.wait(20)
        return opened(path)

    monkeypatch.setattr(fr, "_open_packed", slow)
    began = time.monotonic()
    recorder = fr.Recorder(tmp_path / "logs" / "f", {"flight": {"camera": "K"}}, spare=tmp_path / "spare" / "f")
    recorder.event("first", "the flight began")
    recorder.sample({"fps": 30})
    recorder.sample({"fps": 29})
    assert time.monotonic() - began < 2
    awake.set()
    result = recorder.close()
    assert asked == [False] and result["movedTo"] == str(tmp_path / "spare" / "f") and result["dropped"] == 0
    head, rows, events = fr.load(tmp_path / "spare" / "f" / fr.FILE)
    assert head["flight"] == {"camera": "K"} and head["movedFrom"] == str(tmp_path / "logs" / "f")
    assert [row["fps"] for row in rows] == [30, 29] and [e["ev"] for e in events] == ["first"]


def test_the_next_spare_folder_is_taken_when_the_first_cannot_be(tmp_path):
    (tmp_path / "logs").write_text("a file where the folder should be")
    rec = fr.Recorder(tmp_path / "logs" / "f", spare=[tmp_path / "logs" / "g", tmp_path / "other"])
    rec.sample({"fps": 30})
    assert rec.close()["movedTo"] == str(tmp_path / "other")


def test_without_a_spare_folder_the_error_is_reported_not_swallowed(tmp_path):
    rec = fr.Recorder(tmp_path, flush_s=0.02)
    rec._file = _FullDisk()
    rec.sample({"fps": 30})
    result = rec.close()
    assert "No space left" in result["error"] and "movedTo" not in result


def test_the_pilot_is_told_after_the_flight(tmp_path):
    import flight_log

    text = flight_log.recorder_trouble_text({"movedTo": str(tmp_path / "Запасна")})
    assert str(tmp_path / "Запасна") in text and text.endswith(".") and "OSError" not in text
    assert "обірвався" in flight_log.recorder_trouble_text({"error": "OSError: [Errno 28]"})
    source = Path(flight_log.__file__).read_text(encoding="utf-8")
    at = source.index('if trouble.get("movedTo") or trouble.get("error"):')
    assert 'verdict["causes"]' in source[at : at + 600], "it goes into the window that opens after every flight"


def test_the_shape_of_a_video_loss_reaches_the_record():
    # A key written differently in one of the three places would silently record nothing (review of the J change).
    source = (Path(__file__).parent / "startup_flight.py").read_text(encoding="utf-8")
    keys = "cutPackets videoPackets lostRun lostInFrame lostGapMs relayRefused relayFailed relayCopies videoVia".split()
    for key in keys:
        assert key in fr.FIELDS and key in fl._SLOW_KEYS and f"'{key}': " in source, key


def test_the_record_names_the_way_the_video_came():
    from connections_runtime import video_via

    assert video_via("10.47.1.1") == "tunnel" and video_via("10.64.0.2") == "tunnel"
    assert video_via("192.168.1.10") == "direct" and video_via("fe80::1%5") == "direct"
    assert video_via(None) is None and video_via("") is None


def test_leaving_the_flight_never_waits_for_a_writer_that_is_gone(tmp_path, monkeypatch):
    """Audit 2026-12-31, finding 4: its disk and the spare folder failed, its line filled up: «Вийти» froze the station."""
    monkeypatch.setattr(fr, "QUEUE_MAX", 5)
    rec = fr.Recorder(tmp_path, flush_s=0.02)
    rec._file = _FullDisk()
    rec.sample({"fps": 1})
    rec._thread.join(10)
    for fps in range(10):
        rec.sample({"fps": fps})
    assert rec._queue.full()
    done = threading.Thread(target=rec.close, daemon=True)
    done.start()
    done.join(5)
    assert not done.is_alive()


def test_leaving_the_flight_waits_only_so_long_for_a_disk_that_stands_still(tmp_path):
    rec = fr.Recorder(tmp_path, flush_s=0.02)
    hold, real = threading.Event(), rec._file

    class Still:
        def write(self, text):
            hold.wait(20)
            return real.write(text)

        flush, close = real.flush, real.close

    rec._file = Still()
    for fps in range(300):
        rec.sample({"fps": fps})
    began = time.monotonic()
    result = rec.close(timeout=0.3)
    assert time.monotonic() - began < 5 and result["error"] and result["late"]
    assert "ще дописується" in fl.recorder_trouble_text(result)
    hold.set()
    rec._thread.join(10)
    assert not rec._thread.is_alive()
    assert len(fr.load(tmp_path / fr.FILE)[1]) == 300, "what waited is written once the disk answers"


@pytest.mark.parametrize("end", [bytes(4096), b"\xff\x17rubbish" * 400, b"\x05" * 900])
def test_a_file_with_a_damaged_end_reads_up_to_it(tmp_path, end):
    rec = fr.Recorder(tmp_path, flush_s=0.02)
    for fps in (30, 29, 28):
        rec.sample({"fps": fps})
    time.sleep(0.2)
    rec._flush()
    data = (tmp_path / fr.FILE).read_bytes()
    rec.close()
    (tmp_path / fr.FILE).write_bytes(data + end)
    assert [r["fps"] for r in fr.load(tmp_path / fr.FILE)[1]] == [30, 29, 28]


@pytest.mark.parametrize(
    "again",
    [
        [{"t": 0.3, "fps": 29}, {"t": 0.3, "ev": "x"}, {"t": 0.3, "fps": 28}],  # in turns
        [{"fps": 28}],  # without a time
        [{"t": 0.1, "fps": 30}],  # time goes back
    ],
)
def test_lines_that_rubbish_says_again_end_the_flight(tmp_path, again):
    head = {"format": fr.FORMAT}
    flight = [{"t": 0.1, "full": 1, "fps": 30}, {"t": 0.3, "fps": 29}, {"t": 0.3, "ev": "x"}, {"t": 0.3, "fps": 28}]
    text = "".join(json.dumps(line) + "\n" for line in [head, *flight, *(again * 300)])
    (tmp_path / fr.FILE).write_bytes(gzip.compress(text.encode()))
    _, rows, events = fr.load(tmp_path / fr.FILE)
    assert [row["fps"] for row in rows] == [30, 29, 28] and len(events) == 1


def test_rubbish_at_the_end_never_costs_a_real_line_and_adds_only_a_few(tmp_path):
    rec = fr.Recorder(tmp_path, flush_s=0.05)
    for number in range(400):
        rec.sample({"fps": number % 61, "n": number})
        time.sleep(0.001)
    path = tmp_path / fr.FILE
    rec.close()
    data = path.read_bytes()
    for cut in range(len(data) // 3, len(data), len(data) // 40):
        path.write_bytes(data[:cut])
        plain = fr.load(path)[1]
        for end in (bytes(3000), b"\xff" * 3000, bytes(range(256)) * 12):
            path.write_bytes(data[:cut] + end)
            rows = fr.load(path)[1]
            assert rows[: len(plain)] == plain
            # The line cut by the damage, and seldom one or two that the rubbish makes up; it was +1434.
            assert len(rows) <= len(plain) + 5
