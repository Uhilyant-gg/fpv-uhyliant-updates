"""The parts of a flight's record joined into one MP4 (dvr_join): the seam, the interrupted join, the crash, the disk.

The parts here are real MP4 files made with PyAV, laid out as dvr_runtime writes them: a part begins with a key frame
at the moment the journal says and holds every frame from there on; the part before repeats the first frames of the
next one (it was fed until the next encoder ran)."""

import os
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import pytest

import dvr_join

FRAME_US = 33_333
US = Fraction(1, 1_000_000)


def level(index):
    """The grey of frame ``index``: the picture itself says which frame it is."""
    return 16 + (index % 12) * 18


def write_part(path, indexes, times, zero, sound=False, size=(64, 48), options=None):
    """An MP4 with the frames ``indexes`` of a record whose frame times are ``times`` (µs); the file's own time
    starts at its first frame, as Qt's recorder does it."""
    with av.open(str(path), "w", format="mp4") as out:
        video = out.add_stream("libx264", rate=30)
        video.width, video.height = size
        video.pix_fmt = "yuv420p"
        video.options = dict({"bf": "0", "g": "10", "preset": "ultrafast"}, **(options or {}))
        video.codec_context.time_base = US
        audio = None
        if sound:
            audio = out.add_stream("aac", rate=48000)
            audio.layout = "mono"
        for index in indexes:
            picture = np.full((size[1], size[0], 3), level(index), np.uint8)
            frame = av.VideoFrame.from_ndarray(picture, format="rgb24")
            frame.pts = times[index] - zero
            frame.time_base = US
            out.mux(video.encode(frame))
        out.mux(video.encode(None))
        if audio is not None:
            length = (times[indexes[-1]] - zero) / 1_000_000 + 0.033
            samples, at = int(length * 48000), 0
            while at < samples:
                n = min(1024, samples - at)
                piece = av.AudioFrame.from_ndarray(np.zeros((1, n), np.int16), format="s16", layout="mono")
                piece.sample_rate, piece.pts, piece.time_base = 48000, at, Fraction(1, 48000)
                out.mux(audio.encode(piece))
                at += n
            out.mux(audio.encode(None))


def record(tmp_path, frames=90, starts=(0, 30, 60), overlap=5, **kwargs):
    """A parts folder of a record of ``frames`` frames whose parts begin at the frames ``starts``. Returns
    (the folder, the frame times)."""
    times = [i * FRAME_US + (i % 3) * 700 for i in range(frames)]  # a live source is never even
    directory = dvr_join.parts_dir(tmp_path / "FPV_cam_2026-12-23_10-00-00.mp4")
    directory.mkdir(parents=True)
    for number, first in enumerate(starts, 1):
        after = starts[number] + overlap if number < len(starts) else frames
        write_part(dvr_join.part_file(directory, number), range(first, after), times, times[first], **kwargs)
        dvr_join.note_part(directory, number, times[first])
    return directory, times


def frame_times(path):
    with av.open(str(path)) as container:
        video = container.streams.video[0]
        return [int(round(p.pts * video.time_base / US)) for p in container.demux(video) if p.pts is not None]


def shown(path):
    """The grey of every decoded frame, in the order they are shown."""
    with av.open(str(path)) as container:
        return [int(round(f.to_ndarray(format="gray").mean())) for f in container.decode(video=0)]


def test_the_seam_has_every_frame_once_by_its_time_and_by_its_picture(tmp_path):
    directory, times = record(tmp_path)
    sizes = sum(p.stat().st_size for p in directory.glob("*.mp4"))
    result = dvr_join.join(directory)
    assert result.ok and result.parts == 3 and result.left_out == 0, result
    final = tmp_path / "FPV_cam_2026-12-23_10-00-00.mp4"
    assert result.path == final and final.exists() and not directory.exists(), "one file, the parts are gone"
    got = frame_times(final)
    assert len(got) == len(times), "no frame twice, none lost"
    assert max(abs(a - b) for a, b in zip(got, times)) <= 100, "each frame stands at its own time of the record"
    pictures = shown(final)
    assert len(pictures) == len(times)
    assert all(abs(p - level(i)) <= 6 for i, p in enumerate(pictures)), "the pictures are the record's, in order"
    with av.open(str(final)) as container:
        assert abs(container.duration / 1e6 - (times[-1] + FRAME_US) / 1e6) < 0.1
    assert final.stat().st_size < sizes, "the repeated tails are not in the file"


def test_the_sound_goes_on_through_the_seams(tmp_path):
    directory, times = record(tmp_path, sound=True)
    result = dvr_join.join(directory)
    assert result.ok, result
    with av.open(str(result.path)) as container:
        audio = container.streams.audio[0]
        at = [(p.pts, p.duration) for p in container.demux(audio) if p.pts is not None and p.size]
        base = audio.time_base
    assert all(a[0] < b[0] for a, b in zip(at, at[1:])), "the sound's time only goes forward"
    gaps = [float((b[0] - a[0] - a[1]) * base) for a, b in zip(at, at[1:])]
    assert max(abs(g) for g in gaps) < 0.05, "a seam moves the sound by less than a 20th of a second"
    assert abs(float((at[-1][0] + at[-1][1]) * base) - times[-1] / 1e6) < 0.1
    assert len(frame_times(result.path)) == len(times)


def test_a_record_of_one_part_only_moves_to_its_name(tmp_path):
    directory, times = record(tmp_path, frames=20, starts=(0,))
    part = dvr_join.part_file(directory, 1)
    data = part.read_bytes()
    result = dvr_join.join(directory, free=lambda folder: 0)  # no second copy: no room is needed
    assert result.ok and result.path.read_bytes() == data and not directory.exists()


def test_an_interrupted_join_leaves_the_parts_and_the_next_one_finishes(tmp_path, monkeypatch):
    monkeypatch.setattr(dvr_join, "YIELD_EVERY", 10)
    directory, times = record(tmp_path)
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    asked = []
    result = dvr_join.join(directory, cancel=lambda: asked.append(1) or len(asked) >= 3)
    assert result.status == "cancelled" and result.parts == 3
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before, "nothing is lost, nothing half-made stays"
    assert not dvr_join.final_path(directory).exists()
    again = dvr_join.join(directory)
    assert again.ok and len(frame_times(again.path)) == len(times)


def test_a_join_that_takes_too_long_is_given_up(tmp_path, monkeypatch):
    monkeypatch.setattr(dvr_join, "YIELD_EVERY", 10)
    directory, _ = record(tmp_path)
    now = [0.0]

    def clock():
        now[0] += 1.0
        return now[0]

    result = dvr_join.join(directory, max_s=3.0, clock=clock)
    assert result.status == "timeout" and len(list(directory.glob("0*.mp4"))) == 3
    assert not (directory / dvr_join.JOINED).exists()


def test_after_a_crash_the_whole_parts_are_joined_and_the_broken_last_one_is_left_out(tmp_path):
    directory, times = record(tmp_path)
    last = dvr_join.part_file(directory, 3)
    last.write_bytes(last.read_bytes()[: last.stat().st_size // 2])  # cut by the power: its index was never written
    (directory / dvr_join.JOINED).write_bytes(b"half a join")  # and a join the power cut too
    with pytest.raises(Exception):
        av.open(str(last)).close()
    result = dvr_join.join(directory)
    assert result.ok and result.parts == 2 and result.left_out == 1, result
    got = frame_times(result.path)
    assert len(got) == 65, "parts 1 and 2 whole: the tail of part 2 is kept, nothing follows it"
    assert max(abs(a - b) for a, b in zip(got, times)) <= 100
    left = sorted(path.name for path in directory.iterdir())
    assert left == [
        "0003.mp4",
        dvr_join.JOURNAL,
    ], "a part that does not open may be one the disk did not read: it stays"


def test_a_crash_in_the_first_minute_leaves_its_part_where_it_is(tmp_path):
    directory, _ = record(tmp_path, frames=20, starts=(0,))
    part = dvr_join.part_file(directory, 1)
    part.write_bytes(part.read_bytes()[:200])
    result = dvr_join.join(directory)
    assert result.status == "failed" and result.left_out == 1 and part.stat().st_size == 200
    assert not dvr_join.final_path(directory).exists()
    part.write_bytes(b"")  # without a byte there is nothing to keep
    assert dvr_join.join(directory).status == "empty" and not directory.exists()


@pytest.mark.parametrize("which", ((1,), (2,), (3,), (2, 3), (1, 2, 3)))
def test_a_part_whose_index_the_disk_did_not_read_stays_and_its_pictures_come_back(tmp_path, monkeypatch, which):
    """Third review of PR 1086: FFmpeg calls it «invalid data» (a ValueError), and the part went with its pictures."""
    directory, _ = record(tmp_path)
    bad = {str(dvr_join.part_file(directory, number)) for number in which}
    real = av.open

    def unreadable(path, *args, **kwargs):
        if str(path) in bad:
            raise av.error.InvalidDataError(1094995529, "Invalid data found when processing input", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(av, "open", unreadable)
    result = dvr_join.join(directory)
    monkeypatch.undo()
    assert result.left_out == len(which) and result.status == ("failed" if len(which) == 3 else "done")
    assert {str(path) for path in directory.glob("*.mp4")} == bad
    again = dvr_join.join(directory)
    assert again.ok and not directory.exists(), "the next start: the disk reads"
    frames = sum(len(frame_times(path)) for path in tmp_path.glob("*.mp4"))
    assert frames >= 90, "no picture of the record is missing (a tail beside a hole is there twice)"


@pytest.mark.parametrize("starts", ((0,), (0, 30, 60)), ids=("one part", "three parts"))
def test_a_joined_record_never_takes_the_place_of_one_that_is_there(tmp_path, monkeypatch, starts):
    directory, _ = record(tmp_path, starts=starts)
    other = dvr_join.final_path(directory)
    other.write_bytes(b"another flight")
    real = Path.exists
    monkeypatch.setattr(Path, "exists", lambda self, **kwargs: self != other and real(self, **kwargs))  # a wrong answer
    result = dvr_join.join(directory)
    assert result.ok and result.path.name == other.stem + "_2.mp4" and len(frame_times(result.path)) == 90
    assert other.read_bytes() == b"another flight"


@pytest.mark.parametrize("what", ("the sizes", "the parts", "the journal"))
def test_a_disk_that_does_not_read_removes_no_part(tmp_path, monkeypatch, what):
    """Second review of PR 1086: a part whose ``stat`` failed was «empty», and a record of such parts was removed."""
    directory, _ = record(tmp_path)
    before = {path.name: path.stat().st_size for path in directory.iterdir()}

    def fails(real, whose):
        def ask(self, *args, **kwargs):
            if whose(Path(self)):
                raise OSError(1117, "the device gave an input/output error")
            return real(self, *args, **kwargs)

        return ask

    def part(path):
        return path.parent == directory and path.suffix == ".mp4"

    if what == "the sizes":
        monkeypatch.setattr(Path, "stat", fails(Path.stat, part))
    elif what == "the parts":
        monkeypatch.setattr(av, "open", fails(av.open, part))
    else:
        monkeypatch.setattr(Path, "read_text", fails(Path.read_text, lambda path: path.name == dvr_join.JOURNAL))
    assert dvr_join.join(directory).status == "failed"
    monkeypatch.undo()
    assert {path.name: path.stat().st_size for path in directory.iterdir()} == before
    assert dvr_join.join(directory).ok, "the next time the disk reads: joined"


def test_a_hole_where_a_middle_part_is_broken_keeps_the_times_of_the_rest(tmp_path):
    directory, times = record(tmp_path)
    dvr_join.part_file(directory, 2).write_bytes(b"not a video")
    result = dvr_join.join(directory)
    assert result.ok and result.left_out == 1
    got = frame_times(result.path)
    assert got[:35] == pytest.approx(times[:35], abs=100), "part 1 with its tail"
    assert got[35:] == pytest.approx(times[60:], abs=100), "part 3 where it was in the record"


def test_without_room_for_a_second_copy_the_parts_stay(tmp_path):
    directory, times = record(tmp_path)
    before = {p.name: p.stat().st_size for p in directory.iterdir()}
    result = dvr_join.join(directory, free=lambda folder: 1000)
    assert result.status == "no-space" and result.parts == 3
    assert {p.name: p.stat().st_size for p in directory.iterdir()} == before
    assert dvr_join.join(directory).ok, "joined by itself once there is room"


def test_a_disk_that_fills_up_while_joining_leaves_the_parts(tmp_path, monkeypatch):
    directory, _ = record(tmp_path)

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(dvr_join, "_copy", full)
    result = dvr_join.join(directory)
    assert result.status == "no-space" and len(list(directory.glob("0*.mp4"))) == 3


def test_a_joined_file_that_does_not_check_out_is_thrown_away_not_the_parts(tmp_path, monkeypatch):
    directory, _ = record(tmp_path)
    monkeypatch.setattr(dvr_join, "_check", lambda *args: "length")
    result = dvr_join.join(directory)
    assert result.status == "failed" and result.reason == "length"
    assert len(list(directory.glob("0*.mp4"))) == 3 and not (directory / dvr_join.JOINED).exists()
    assert not dvr_join.final_path(directory).exists()


def test_the_check_reads_the_joined_file_itself(tmp_path):
    directory, times = record(tmp_path)
    path = tmp_path / "x.mp4"
    write_part(path, range(0, 30), times, 0)
    payload = path.stat().st_size - 2000
    assert dvr_join._check(av, path, 30, times[29], payload) == ""
    assert dvr_join._check(av, path, 31, times[29], payload) == "frames"
    assert dvr_join._check(av, path, 30, times[29] + 5_000_000, payload) == "length"
    assert dvr_join._check(av, path, 30, times[29], payload * 3) == "size"


def test_frames_stored_out_of_order_are_not_cut_the_parts_stay(tmp_path):
    """B-frames: a frame shown before the cut is stored after one shown later, so a tail cannot be cut by copying."""
    directory, _ = record(tmp_path, options={"bf": "2", "g": "30", "preset": "medium"})
    result = dvr_join.join(directory)
    assert result.status == "failed" and len(list(directory.glob("0*.mp4"))) == 3


def test_parts_of_another_picture_size_are_not_joined(tmp_path):
    directory, times = record(tmp_path, starts=(0, 30))
    write_part(dvr_join.part_file(directory, 2), range(30, 90), times, times[30], size=(96, 64))
    result = dvr_join.join(directory)
    assert result.status == "failed" and result.reason == "different-picture"
    assert len(list(directory.glob("0*.mp4"))) == 2


def test_parts_whose_encoder_wrote_another_header_still_play_as_one(tmp_path):
    directory, times = record(tmp_path, starts=(0, 30))
    write_part(
        dvr_join.part_file(directory, 2), range(30, 90), times, times[30], options={"profile": "main", "level": "4.1"}
    )
    with av.open(str(dvr_join.part_file(directory, 1))) as a, av.open(str(dvr_join.part_file(directory, 2))) as b:
        assert a.streams.video[0].codec_context.extradata != b.streams.video[0].codec_context.extradata
    result = dvr_join.join(directory)
    assert result.ok, result
    pictures = shown(result.path)
    assert len(pictures) == 90 and all(abs(p - level(i)) <= 6 for i, p in enumerate(pictures))


def test_the_joined_file_keeps_the_time_the_flight_was_recorded(tmp_path):
    directory, _ = record(tmp_path)
    for path in directory.glob("0*.mp4"):
        os.utime(path, (1_700_000_000, 1_700_000_000))
    os.utime(dvr_join.part_file(directory, 3), (1_700_000_120, 1_700_000_120))
    result = dvr_join.join(directory)
    assert abs(result.path.stat().st_mtime - 1_700_000_120) < 2, "the flight summary finds the video by this time"


def test_the_journal_survives_a_line_cut_by_the_power(tmp_path):
    directory = tmp_path / "a.parts"
    directory.mkdir()
    dvr_join.note_part(directory, 1, 0)
    dvr_join.note_part(directory, 2, 60_000_000)
    with open(directory / dvr_join.JOURNAL, "a", encoding="utf-8") as out:
        out.write('{"part": 3, "start_')
    assert [(n, p.name, s) for n, p, s in dvr_join.read_journal(directory)] == [
        (1, "0001.mp4", 0),
        (2, "0002.mp4", 60_000_000),
    ]


def test_names_and_the_folders_left_to_join(tmp_path):
    final = tmp_path / "FPV_cam_2026-12-23_10-00-00.mp4"
    directory = dvr_join.parts_dir(final)
    assert directory.name == "FPV_cam_2026-12-23_10-00-00.parts" and dvr_join.final_path(directory) == final
    assert dvr_join.unique_final(tmp_path, final.name) == final
    directory.mkdir()
    assert dvr_join.unique_final(tmp_path, final.name).name == "FPV_cam_2026-12-23_10-00-00_2.mp4"
    (tmp_path / "not.parts.txt").write_text("x")
    (tmp_path / ".parts").mkdir()
    assert dvr_join.leftovers([tmp_path, tmp_path, tmp_path / "none"]) == [directory]
    dvr_join.part_file(directory, 1).write_bytes(b"12345")
    dvr_join.part_file(directory, 2).write_bytes(b"")
    assert dvr_join.describe(directory)["parts"] == 1 and dvr_join.describe(directory)["bytes"] == 5
    assert dvr_join.parts_text(20) == "запис у 20 частинах"
    (directory / "keep.txt").write_text("somebody's file")
    dvr_join.clear(directory, [dvr_join.part_file(directory, 1)])
    assert [p.name for p in directory.iterdir()] == ["keep.txt"], "only the station's own files go"
