"""«Польотні логи» → «Відео» (owner 2026-12-16): recordings by day, their flight, how long the disk lasts."""

import json
import os
import threading
import time
from datetime import date, datetime

import pytest

import video_library as vl


def recording(folder, stamp, end, size=1000):
    path = folder / f"FPV_CDA2F2_{stamp}.mp4"
    path.write_bytes(b"v" * size)
    at = datetime.fromisoformat(end).timestamp()
    os.utime(path, (at, at))
    return path


def flight(box, name, ended, breaks):
    folder = box / name
    folder.mkdir(parents=True)
    (folder / "flight.json").write_text(json.dumps({"camera": "Крило"}), encoding="utf-8")
    summary = {"v": 2, "ended": ended, "breaks": breaks, "camera": "Крило"}
    (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return folder


def scan(tmp_path):
    videos, box = tmp_path / "videos", tmp_path / "box"
    videos.mkdir()
    box.mkdir()
    recording(videos, "2026-12-16_10-46-00", "2026-12-16 10:50:00")
    recording(videos, "2026-12-15_09-00-00", "2026-12-15 09:05:00")
    recording(videos, "2026-11-28_12-00-00", "2026-11-28 12:01:00", size=3000)
    first = flight(box, "2026-12-16_10-45-34 Крило", "2026-12-16 10:56:10", 1)
    second = flight(box, "2026-12-15_08-59-00 Крило", "2026-12-15 09:10:00", 0)
    items, used = vl.scan(str(videos), str(box), date(2026, 12, 16))
    return items, used, first, second


def test_recordings_are_grouped_by_day_newest_first(tmp_path):
    items, used, _, _ = scan(tmp_path)
    assert [i["day"] for i in items] == ["Сьогодні", "Вчора", "28 листопада 2026"]
    assert [i["time"] for i in items] == ["10:46", "09:00", "12:00"]
    assert used == 5000


def test_a_recording_knows_its_flight_and_its_breaks(tmp_path):
    items, _, first, second = scan(tmp_path)
    assert [(i["flight"], i["breaks"], i["camera"]) for i in items] == [
        (str(first), 1, "Крило"),
        (str(second), 0, "Крило"),
        ("", -1, "CDA2F2"),
    ]


def test_the_disk_estimate_follows_the_recording_quality():
    gb = 1024**3
    high = vl.disk_estimate(2 * gb, 100 * gb, 200 * gb, "high")
    low = vl.disk_estimate(2 * gb, 100 * gb, 200 * gb, "low")
    assert high["text"] == "Зайнято записами 2,0 ГБ · вільного місця на ~20 год запису"
    assert low["text"].endswith("~91 год запису")
    assert not high["low"] and high["filled"] == 0.5
    full = vl.disk_estimate(2 * gb, 3 * gb, 200 * gb, "high")
    assert full["low"] and full["text"].endswith("~35 хв запису")


def test_a_record_still_in_parts_is_one_line_with_a_plain_note(tmp_path):
    """Owner 2026-12-23: parts while flying, one file after. Until it is joined the list has one calm line for it."""
    import dvr_join

    videos, box = tmp_path / "videos", tmp_path / "box"
    box.mkdir()
    made = {}
    for stamp in ("2026-12-16_10-46-00", "2026-12-16_09-00-00", "2026-12-16_08-00-00"):
        directory = videos / f"FPV_CDA2F2_{stamp}.parts"
        directory.mkdir(parents=True)
        for number in (1, 2, 3):
            dvr_join.part_file(directory, number).write_bytes(b"x" * 1000)
        made[stamp] = directory
    states = {
        os.path.normcase(str(made["2026-12-16_10-46-00"])): "recording",
        os.path.normcase(str(made["2026-12-16_09-00-00"])): "joining",
    }
    items, used = vl.scan(str(videos), str(box), date(2026, 12, 16), states=states)
    assert sorted(((i["time"], i["note"], i["path"]) for i in items), reverse=True) == [
        ("09:00", "запис збирається…", str(made["2026-12-16_09-00-00"])),
        ("08:00", "запис у 3 частинах", str(made["2026-12-16_08-00-00"])),
    ], "the record being written now is not listed"
    assert used == 9000, "the parts take room on the disk too"
    assert vl.scan(str(videos), str(box), date(2026, 12, 16))[0][0]["note"] == "запис у 3 частинах"


def test_a_recording_that_went_to_a_spare_folder_is_listed_with_its_flight(tmp_path):
    """Audit 2026-12-31, finding 15. Camera 2's file goes with it; what else lies there is not shown."""
    videos, spare, box = tmp_path / "usb", tmp_path / "spare", tmp_path / "box"
    for folder in (videos, spare, box):
        folder.mkdir()
    moved = recording(spare, "2026-12-16_10-46-00", "2026-12-16 10:50:00")
    second = moved.with_name(moved.stem + " — USB.mp4")
    second.write_bytes(b"v")
    second.with_name(second.name + ".mend.tmp").write_bytes(b"v")  # being mended: not a video
    moved.with_name(moved.stem + "_thermal.mp4.mend.tmp").write_bytes(b"v")
    recording(spare, "2026-12-16_10-46-00_2", "2026-12-16 10:50:00")
    recording(spare, "2026-12-15_09-00-00", "2026-12-15 09:05:00")
    own = flight(box, "2026-12-16_10-45-34 Крило", "2026-12-16 10:56:10", 1)
    lists = [str(moved), str(tmp_path / "gone" / "a.mp4")]
    items, used = vl.scan(str(videos), str(box), date(2026, 12, 16), moved=lists)
    assert {i["path"] for i in items} == {str(moved), str(second)} and used == 1001
    assert next(i for i in items if i["path"] == str(moved))["flight"] == str(own)
    assert len(vl.scan(str(spare), str(box), date(2026, 12, 16), moved=lists)[0]) == 4, "each once"


def test_a_flight_that_was_never_ended_lasts_to_its_last_second(tmp_path):
    """It lasted three hours, so it took the videos of the flights after it."""
    box = tmp_path / "box"
    for name, lines in (
        ("2026-12-16_10-00-00 A", '{"t": 1}\n{"t": 600.5}\n{"t": 60'),  # the last line was cut by the crash
        ("2026-12-16_11-00-00 B", ""),
        ("2026-12-16_12-00-00 C", None),
    ):
        (box / name).mkdir(parents=True)
        (box / name / "flight.json").write_text("{}", encoding="utf-8")
        if lines is not None:
            (box / name / "seconds.jsonl").write_text(lines, encoding="utf-8")
    spans = vl.flight_spans(box)
    assert [(s["path"][-1], s["end"]) for s in spans] == [("A", datetime(2026, 12, 16, 10, 10, 0, 500000))]
    at = [datetime(2026, 12, 16, 10, 5), datetime(2026, 12, 16, 10, 50), datetime(2026, 12, 16, 12, 1)]
    assert [vl.match_flight(spans, t, t) is not None for t in at] == [True, False, False]


def clip(path, codec="mpeg4"):
    import av
    import numpy as np

    with av.open(str(path), "w") as out:
        stream = out.add_stream(codec, rate=10)
        stream.width, stream.height = 640, 360
        stream.pix_fmt = "yuvj420p" if codec == "mjpeg" else "yuv420p"
        for _ in range(20):
            frame = av.VideoFrame.from_ndarray(np.full((360, 640, 3), (200, 40, 40), np.uint8), format="rgb24")
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    return str(path)


@pytest.fixture
def previews(tmp_path):
    from PySide6.QtCore import QCoreApplication, QTimer

    app = QCoreApplication.instance() or QCoreApplication([])
    asks = vl.FolderAsks(timer=QTimer())
    previewer = vl.Previewer(tmp_path / "cache", asks)
    got = []
    previewer.done.connect(lambda *answer: got.append(answer))

    def until(true, seconds=10.0):
        end = time.monotonic() + seconds
        while not true() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.002)
        return true()

    return previewer, asks, got, until


def test_the_first_picture_and_the_length_are_read_from_the_file(tmp_path, previews):
    from PySide6.QtGui import QImage

    previewer, _, got, until = previews
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video" * 100)
    files = [clip(tmp_path / "a.mp4"), str(broken), str(tmp_path / "gone.mp4"), clip(tmp_path / "b.mkv", "mjpeg")]
    previewer.ask([(f"k{number}", path) for number, path in enumerate(files)])
    assert until(lambda: len(got) == 4), got
    assert [(key, bool(picture), round(seconds)) for key, picture, seconds in got] == [
        ("k0", True, 2),
        ("k1", False, 0),
        ("k2", False, 0),
        ("k3", True, 2),
    ]
    image = QImage(got[0][1])
    assert (image.width(), image.height()) == (vl.THUMB_WIDTH, 108)
    colour = image.pixelColor(90, 50)
    assert colour.red() > 150 and colour.blue() < 90, "the colours are in their places"
    assert json.loads((tmp_path / "cache" / "k0.json").read_text("utf-8"))["seconds"] == pytest.approx(2, abs=0.2)
    assert not (tmp_path / "cache" / "k1.json").exists(), "one not read is looked at again another time"


def test_a_preview_on_a_disk_that_hangs_never_holds_the_screen(tmp_path, previews, monkeypatch):
    """Letting go of the file (a deletion, the next list) was done on the screen's thread by Qt's player."""
    previewer, asks, got, until = previews
    goes_on, asked = threading.Event(), []

    def hangs(path, picture, stop):
        asked.append((path, threading.current_thread() is threading.main_thread()))
        if "usb" in path:
            goes_on.wait(20)
        return False, 1.0

    monkeypatch.setattr(vl, "first_picture", hangs)
    monkeypatch.setattr(vl, "PREVIEW_S", 0.1)
    video, other = str(tmp_path / "usb" / "a.mp4"), str(tmp_path / "well" / "b.mp4")
    try:
        previewer.ask([("a", video), ("a2", video), ("b", other)])
        assert until(lambda: asked)
        began = time.monotonic()
        previewer.release(video)
        assert time.monotonic() - began < 0.5
        assert until(lambda: got == [("b", "", 1.0)]), "the disk that is well does not wait for it"
        assert asked == [(video, False), (other, False)]
    finally:
        goes_on.set()
    assert until(lambda: not asks.silent(tmp_path / "usb") and len(asked) == 2)


def test_a_deletion_waits_until_the_preview_lets_go_of_the_file(tmp_path, previews, monkeypatch):
    import av

    import dvr_runtime

    previewer, asks, got, until = previews
    path, gone, opened = clip(tmp_path / "a.mp4"), [], threading.Event()

    def slow(path, picture, stop):
        with av.open(path):
            opened.set()
            stop.wait(10)
            time.sleep(0.4)
        return None, 0.0

    monkeypatch.setattr(vl, "first_picture", slow)
    previewer.ask([("a", path)])
    assert until(opened.is_set)
    previewer.release(path)
    asks.ask(tmp_path, lambda: dvr_runtime._to_bin(path, threading.Event()), gone.append, 10, slow=True)
    assert until(lambda: gone) and gone == [True] and not os.path.exists(path)
    assert got == []


def test_a_video_that_takes_long_does_not_make_its_disk_silent(tmp_path, previews, monkeypatch):
    """Review of PR 1095: a long cut file hid the videos of a healthy disk and nothing could be deleted there."""
    previewer, asks, got, until = previews
    goes_on, out = threading.Event(), []
    monkeypatch.setattr(vl, "PREVIEW_S", 0.1)
    monkeypatch.setattr(vl, "first_picture", lambda *_: (goes_on.wait(20), 1.0))
    previewer.ask([("a", str(tmp_path / "a.mp4"))])
    try:
        until(lambda: False, 0.3)
        for slow in (True, False):
            asks.ask(tmp_path, lambda: "answers", out.append, 5, slow=slow)
        assert until(lambda: len(out) == 2) and out == ["answers", "answers"]
    finally:
        goes_on.set()
    until(lambda: not any(lane.running for lane in asks._lanes.values()))


def test_an_unfinished_video_is_not_opened_for_a_preview(tmp_path, previews, monkeypatch):
    import av

    previewer, asks, got, until = previews
    path = tmp_path / "a.mp4"
    path.write_bytes(b"\0\0\0\x1cftyp" + bytes(20) + b"\0\0\0\x08free\0\0\0\x08free\0\0\0\x10moov" + bytes(500))
    opened = []
    monkeypatch.setattr(av, "open", lambda *a, **k: opened.append(a))
    previewer.ask([("a", str(path))])
    assert until(lambda: got) and got == [("a", "", 0.0)] and not opened
    assert not (tmp_path / "cache").exists(), "it is looked at again when it is mended"


def test_a_disk_that_wakes_slowly_still_gives_the_picture(tmp_path, previews, monkeypatch):
    """Review of PR 1095: the time ran from before the file was opened, and «no picture» was kept for ever."""
    import av

    previewer, asks, got, until = previews
    path, real = clip(tmp_path / "a.mp4"), av.open
    monkeypatch.setattr(vl, "PICTURE_S", 0.3)
    monkeypatch.setattr(av, "open", lambda *a, **k: time.sleep(0.5) or real(*a, **k))
    previewer.ask([("a", path)])
    assert until(lambda: got) and got[0][1]


def test_a_picture_there_was_no_time_for_is_looked_for_again(tmp_path, previews, monkeypatch):
    previewer, asks, got, until = previews
    path = clip(tmp_path / "a.mp4")
    monkeypatch.setattr(vl, "PICTURE_S", -1.0)
    previewer.ask([("a", path)])
    assert until(lambda: got) and got[0][1] == "" and round(got[0][2]) == 2
    assert not (tmp_path / "cache" / "a.json").exists()


def test_no_new_previews_in_flight_while_recording_or_when_the_page_is_left(tmp_path, previews, monkeypatch):
    from PySide6.QtCore import QObject, Signal

    class Source(QObject):
        changed = Signal()
        recordingChanged = Signal()
        recordingsChanged = Signal()

    _, asks, _, until = previews
    dvr, box, looked = Source(), Source(), []
    dvr.recording, dvr.asks, box.active = False, asks, True
    monkeypatch.setattr(vl, "first_picture", lambda path, *_: looked.append(path[-1]) or (False, 1.0))
    library = vl.VideoLibrary(dvr, box, cache=tmp_path / "cache")
    library._opened = True

    def show(*names):
        rows = [{"key": name, "path": str(tmp_path / name), "note": ""} for name in names]
        library._show(rows, {}, {})
        until(lambda: False, 0.1)

    show("1")
    assert looked == [], "a flight is on"
    dvr.recording, box.active = True, False
    box.changed.emit()
    show("1")
    assert looked == [], "a recording is on"
    dvr.recording = False
    dvr.recordingChanged.emit()
    assert until(lambda: looked == ["1"])
    box.active = True
    show("2")
    library.leave()
    box.active = False
    box.changed.emit()
    show("2")
    assert looked == ["1"], "the page is left"
