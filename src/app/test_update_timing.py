"""update_timing: the estimate of each step of a camera's network flash and the time left on the bar."""

import json

import camera_add
import update_timing as ut
from test_camera_add import make_update


def test_no_history_uses_the_known_timings():
    times = ut.StepTimes()
    assert times.estimate("write") == ut.DEFAULT_S["write"]
    shown = ut.progress(30, times.estimate("write"))
    assert shown["fraction"] == round(30 / ut.DEFAULT_S["write"], 3) and shown["left"] == "~2 хв"


def test_history_is_the_median_of_the_newest_and_kept_in_a_file(tmp_path):
    path = tmp_path / "camera-update-times.json"
    times = ut.StepTimes(path)
    for seconds in (100, 120, 900):  # one slow update does not spoil the estimate
        times.record("write", seconds)
    times.record("write", 0.2)  # no measurement
    assert times.estimate("write") == 120
    again = ut.StepTimes(path)
    assert again.estimate("write") == 120 and json.loads(path.read_text(encoding="utf-8"))["write"] == [100, 120, 900]
    for seconds in range(20):
        again.record("send", 10 + seconds)
    assert len(json.loads(path.read_text(encoding="utf-8"))["send"]) == ut.KEEP


def test_broken_file_starts_from_the_defaults(tmp_path):
    path = tmp_path / "camera-update-times.json"
    path.write_text("{not json", encoding="utf-8")
    assert ut.StepTimes(path).estimate("reboot") == ut.DEFAULT_S["reboot"]


def test_overrun_never_shows_done_or_a_negative_time():
    shown = ut.progress(200, 150)
    assert shown["fraction"] == ut.MAX_FRACTION and shown["left"] == "ще трохи…"
    assert ut.progress(149, 150)["left"] == "ще трохи…"
    assert ut.progress(100, 100, percent=100)["fraction"] < 1


def test_the_cameras_own_percent_drives_the_send():
    shown = ut.progress(10, 60, percent=50)
    assert shown["fraction"] == 0.5 and shown["left"] == "~10 с"


def test_texts():
    assert ut.left_text(80) == "~1 хв 20 с" and ut.left_text(41) == "~45 с" and ut.left_text(58) == "~1 хв"
    assert ut.took_text(12) == "12 с" and ut.took_text(100) == "1 хв 40 с" and ut.took_text(180) == "3 хв"


def test_the_window_measures_each_step_and_the_next_update_starts_from_it(tmp_path):
    path = tmp_path / "camera-update-times.json"
    add, devices, prepare, reflash, now = make_update()
    add._times = ut.StepTimes(path)
    add.update("c1")
    add.confirm()
    now[0] = 12.0
    reflash.finish(state="working", step="write", text="Записую прошивку у флеш-пам’ять")
    now[0] = 72.0
    write = next(x for x in add.steps if x["key"] == "write")
    assert write["state"] == "work" and write["bar"] == round(60 / ut.DEFAULT_S["write"], 3)
    assert next(x for x in add.steps if x["key"] == "send")["title"] == "Прошивку передано на камеру · 12 с"
    now[0] = 112.0
    reflash.finish(state="done", text="Камеру прошито")
    assert add.phase == "reboot"
    assert next(x for x in add.steps if x["key"] == "write")["title"] == "Прошивку записано · 1 хв 40 с"
    now[0] = 112.0 + ut.DEFAULT_S["reboot"] + 30
    reboot = next(x for x in add.steps if x["key"] == "reboot")
    assert reboot["bar"] == ut.MAX_FRACTION and reboot["left"] == "ще трохи…", "past the estimate"
    assert json.loads(path.read_text(encoding="utf-8")) == {"send": [12.0], "write": [100.0]}
    assert ut.StepTimes(path).estimate("write") == 100.0


def test_a_failed_step_is_no_measurement(tmp_path):
    path = tmp_path / "camera-update-times.json"
    add, devices, prepare, reflash, now = make_update()
    add._times = ut.StepTimes(path)
    add.update("c1")
    add.confirm()
    now[0] = 5.0
    reflash.finish(state="failed", text="Камера не відповідає по мережі.")
    assert add.phase == "failed" and not path.exists()
    assert next(x for x in add.steps if x["state"] == "fail")["key"] == "send"
    assert not add.powerWarning and add.closeNote == ""


def test_steps_say_nothing_scary_or_english():
    for titles in camera_add.TITLES.values():
        for title in titles:
            assert "SSH" not in title and not any("a" <= ch.lower() <= "z" for ch in title)
