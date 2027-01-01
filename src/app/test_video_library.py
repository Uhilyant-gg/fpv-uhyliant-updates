"""«Польотні логи» → «Відео» (owner 2026-12-16): recordings by day, their flight, how long the disk lasts."""

import json
import os
from datetime import date, datetime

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
