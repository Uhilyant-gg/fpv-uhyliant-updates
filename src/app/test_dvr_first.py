"""Every record in a process of its own from its first picture, and the search for the encoder too (dvr_first)."""

import json
import sys
import threading
from functools import partial
from types import SimpleNamespace

import pytest

import dvr_first
import dvr_own
import dvr_runtime
import dvr_spare
import own_encoder
import recorder_helper
from test_dvr_own import app, caught_up, fly, make, numbers, until  # noqa: F401 - make: the fixture

FIRST = "FPV_2026-12-24_12-00-00.mp4"
# A helper whose trial of the encoders named in argv[2:] does what argv[1] says.
SICK = r"""
import faulthandler, os, sys, time
import own_encoder, recorder_helper
real = own_encoder.trial
crash = faulthandler._read_null if sys.platform == "win32" else faulthandler._sigsegv
def trial(name, *rest):
    if name in sys.argv[2:]:
        {"crash": crash, "hang": lambda: os._exit(1), "killed": lambda: os._exit(15)}[sys.argv[1]]()
    return real(name, *rest)
own_encoder.trial = trial
recorder_helper.main()
"""


@pytest.fixture
def standby(make, monkeypatch):  # noqa: F811 - the fixture
    """The station's one, with a clean memory; gone after the test."""
    made = []

    def build(argv=None):
        made.append(dvr_first.Standby(argv))
        monkeypatch.setattr(dvr_first, "_standby", made[-1])
        return made[-1]

    build()
    yield build
    for one in made:
        one.let_go()


def recorder(make):  # noqa: F811 - the fixture's value
    runtime = make()
    runtime._own_factory = dvr_first.FirstRecorderPipeline
    return runtime


def warmed(standby, *picture):
    standby.warm(*(picture or (320, 180, 30, 12_000_000, "yuv420p")))
    over = threading.Event()
    standby._submit(over.set)  # the jobs go one after another
    assert until(over.is_set, 40)
    with standby._lock:
        return standby._process


def test_every_record_is_the_helpers_and_the_station_never_tries_an_encoder(make, standby, tmp_path, monkeypatch):  # noqa: F811
    def never(*_):
        raise AssertionError("an encoder ran in the station")

    monkeypatch.setattr(own_encoder, "trial", never)
    monkeypatch.setattr(dvr_own, "_picker", own_encoder.Picker(None, tester=never))
    process = warmed(dvr_first.standby())
    best = next(iter(dvr_own.picker()._passed))
    assert process.poll() is None and best in own_encoder.candidates()
    runtime = recorder(make)
    assert runtime.start()
    shown = fly(runtime, 0, 60, step=0.02)
    pipeline = runtime._pipeline
    assert (
        type(pipeline) is dvr_first.FirstRecorderPipeline and pipeline._process is process
    ), "the one that stood ready"
    assert until(lambda: caught_up(pipeline)) and pipeline.encoder == best, "the same choice as the station's own"
    runtime.stop()
    assert until(lambda: runtime.canStart)
    found, times = numbers(tmp_path / "rec" / FIRST)
    assert found == list(shown) == list(range(60))
    assert max(abs(a - b) for a, b in zip(times, shown.values())) <= 100
    dvr_first.standby().prepare()
    assert until(lambda: dvr_first.standby()._process not in (None, process)), "the next one stands ready"


def test_a_record_without_a_warm_helper_finds_its_encoder_itself(make, standby, tmp_path):  # noqa: F811
    runtime = recorder(make)
    assert runtime.start()
    fly(runtime, 0, 60, step=0.02)
    assert until(lambda: caught_up(runtime._pipeline))
    assert runtime._pipeline.encoder in own_encoder.candidates() and dvr_own.picker()._passed
    runtime.stop()
    assert until(lambda: runtime.canStart)
    assert numbers(tmp_path / "rec" / FIRST)[0] == list(range(60))


@pytest.mark.parametrize("how, remembered", [("crash", True), ("hang", True), ("killed", False)])
def test_an_encoder_that_takes_the_helper_down_in_its_trial(standby, tmp_path, monkeypatch, how, remembered):
    first, last = own_encoder.candidates()[0], own_encoder.candidates()[-1]
    path = tmp_path / "encoders.json"
    monkeypatch.setattr(dvr_own, "_picker", own_encoder.Picker(path))
    ready = standby([sys.executable, "-c", SICK, how, first])
    if not remembered:
        monkeypatch.setattr(dvr_first, "ended_in_trial", partial(check_forgets, dvr_first.ended_in_trial))
    process = warmed(ready)
    known = dvr_own.picker().known()
    assert (first in known["bad"]) == remembered
    if remembered:
        assert process.poll() is None and set(known["passed"]) & {*own_encoder.candidates()[1:], last}
    killers = json.loads(path.read_text())["killers"] if path.exists() else []
    assert (first in killers) == (how == "crash"), "only a crash is remembered after a restart"


def check_forgets(real, name, code):
    real(name, code)
    assert name not in dvr_own.picker().known()["bad"]


def test_a_crash_in_the_trial_during_a_record_costs_no_picture(make, standby, tmp_path):  # noqa: F811
    first = own_encoder.candidates()[0]
    standby([sys.executable, "-c", SICK, "crash", first])
    runtime = recorder(make)
    assert runtime.start()
    shown = fly(runtime, 0, 100, step=0.02)
    assert until(lambda: type(runtime._pipeline) is dvr_spare.SpareRecorderPipeline and caught_up(runtime._pipeline))
    assert first in dvr_own.picker().unfit()
    runtime.stop()
    assert until(lambda: runtime.canStart)
    assert numbers(tmp_path / "rec" / FIRST)[0] == list(shown) == list(range(100)), "one file, from the first picture"


def test_a_helper_that_died_while_it_stood_ready_is_replaced(standby):
    ready = standby()
    process = warmed(ready)
    process.kill()
    process.wait()
    again = ready.take()
    assert again is not process and again.poll() is None
    dvr_first.close(again)
    assert again.wait(10) is not None


def test_this_is_the_way_the_station_records():
    assert not dvr_runtime.OWN_RECORDER


def test_a_waiting_helper_is_not_behind_every_program(monkeypatch):
    """Lowered in the ordinary class it never ran on a full PC: no encoder was tried and REC wrote no file."""
    lowered = []
    monkeypatch.setattr(recorder_helper, "lower_this_thread", lambda: lowered.append(True))

    class Closed:
        def readinto(self, view):
            return 0

    recorder_helper.Helper(Closed(), None, lambda seconds: None).run()
    assert not lowered


@pytest.mark.parametrize(("its_class", "wanted"), [(0x20, []), (0x4000, []), (0x8000, [-1]), (0x80, [-1])])
def test_the_encoding_thread_is_lowered_only_in_the_stations_class(its_class, wanted):
    given = []
    kernel = SimpleNamespace(
        GetCurrentProcess=lambda: 1,
        GetCurrentThread=lambda: 2,
        GetPriorityClass=lambda process: its_class,
        SetThreadPriority=lambda thread, level: given.append(level),
    )
    recorder_helper.lower_this_thread("win32", kernel)
    assert given == wanted
