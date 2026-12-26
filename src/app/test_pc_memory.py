"""Windows may not take the station's memory away while a camera is flown (pc_memory): trial 2.1.54-rc1, 2026-12-26, the
PC's memory ran out, the station went 887 -> 202 MB and all of Python stood while it was read back from the disk."""

import sys
import threading
import time

import pc_memory
import pytest
from pc_memory import HEADROOM_MB, MB, STEP_MB, FlightMemory

windows = pytest.mark.skipif(sys.platform != 'win32', reason="Windows' own calls")
NEVER = 3600.0


class FakeWindows:
    def __init__(self, used=400, total=16000, grants=10**9):
        self.used, self.total, self.grants = used, total, grants
        self.calls = []

    def total_mb(self):
        return self.total

    def used_mb(self):
        return self.used

    def set_minimum(self, mb, hard, maximum_mb):
        self.calls.append((mb, hard, maximum_mb))
        return 0 if mb <= self.grants else 1450


@pytest.fixture
def flight():
    """A flight whose thread never looks by itself; ended after the test."""
    made = []

    def make(pc):
        made.append(FlightMemory(pc, every_s=NEVER))
        return made[-1]

    yield make
    for m in made:
        m.give_back()


def test_a_hard_minimum_in_flight_and_none_after_it(flight):
    pc = FakeWindows(used=400)
    m = flight(pc)
    assert m.take() == {'keptMb': 400 + HEADROOM_MB, 'error': 0}
    assert pc.calls == [(400 + HEADROOM_MB, True, 16000)]
    m.take()  # repeated: nothing new asked
    assert len(pc.calls) == 1
    m.give_back()
    assert pc.calls[-1] == (pc_memory.WINDOWS_MIN_MB, False, 16000)
    calls = list(pc.calls)
    m.give_back()
    m.look()  # a late look of the thread after «Вийти»
    assert pc.calls == calls


def test_it_follows_the_station_and_never_goes_down_in_flight(flight):
    pc = FakeWindows(used=400)
    m = flight(pc)
    m.take()
    pc.used = 900  # the video, the map
    m.look()
    assert m.kept_mb == 900 + HEADROOM_MB
    calls = len(pc.calls)
    for pc.used in (900 + STEP_MB - 1, 200, 0):
        m.look()
    assert m.kept_mb == 900 + HEADROOM_MB and len(pc.calls) == calls


@pytest.mark.parametrize('total', [2000, 4000, 8000])
def test_a_small_pc_keeps_most_of_its_memory(flight, total):
    pc = FakeWindows(used=5000, total=total)
    m = flight(pc)
    m.take()
    assert m.kept_mb == total // 4


def test_a_refusal_asks_for_less_and_is_told(flight):
    pc = FakeWindows(used=400, grants=300)
    m = flight(pc)
    assert m.take() == {'keptMb': 264, 'error': 1450}  # half of what was wanted
    pc.grants = 10**9  # memory is free again: the whole is asked by itself
    m.look()
    assert m.kept_mb == 400 + HEADROOM_MB


def test_no_maximum_ever_takes_memory_away(flight):
    """A maximum below what the process has empties it at once: 302 -> 3 MB, measured with Windows' own default."""
    pc = FakeWindows(used=400, grants=300)
    m = flight(pc)
    m.take()
    m.give_back()
    assert pc.calls and all(maximum == pc.total for _mb, _hard, maximum in pc.calls)


@pytest.mark.parametrize('broken', ['refuse', 'raise', 'none'])
def test_a_refusal_breaks_nothing(flight, broken):
    class Raises:
        def __getattr__(self, name):
            raise OSError('no')

    m = {
        'refuse': lambda: flight(FakeWindows(grants=0)),
        'raise': lambda: flight(Raises()),
        'none': lambda: FlightMemory(platform='linux'),
    }[broken]()
    told = m.take()
    assert told['keptMb'] == 0 and told['error'] == (1450 if broken == 'refuse' else pc_memory.NOT_ASKED)
    m.look()
    m.give_back()


def test_the_thread_follows_by_itself_and_ends_with_the_flight(flight):
    pc = FakeWindows(used=400)
    others = set(threading.enumerate())
    said = []
    m = FlightMemory(pc, every_s=0.01, on_change=said.append)
    m.take()
    pc.used = 900
    until = time.monotonic() + 10
    while m.kept_mb < 900 and time.monotonic() < until:
        time.sleep(0.01)
    assert m.kept_mb == 900 + HEADROOM_MB
    ours = [t for t in threading.enumerate() if t.name == 'pc-memory' and t not in others]
    m.give_back()
    for t in ours:
        t.join(10)
    assert ours and not any(t.is_alive() for t in ours)
    assert said == [{'keptMb': 900 + HEADROOM_MB, 'error': 0}], 'told in flight, once'


def test_no_memory_for_a_thread_does_not_break_the_start(flight, monkeypatch):
    def no(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, 'start', no)
    m = flight(FakeWindows(used=400))
    assert m.take() == {'keptMb': 400 + HEADROOM_MB, 'error': pc_memory.NO_THREAD}


@windows
def test_windows_really_grants_it_and_nothing_is_lost_at_the_end():
    pc = pc_memory.Windows()
    block = bytearray(64 * MB)
    block[::4096] = b'x' * (len(block) // 4096)  # really used
    before = pc.used_mb()
    assert before > 64
    m = FlightMemory(pc, every_s=NEVER)
    try:
        told = m.take()
        assert told['error'] == 0 and told['keptMb'] >= min(before, m.limit_mb) - 1
        low, hard = pc.minimum()
        assert hard and abs(low - told['keptMb']) < 1
    finally:
        m.give_back()
    low, hard = pc.minimum()
    assert not hard and low < 1
    assert pc.used_mb() > before - 32, 'giving back must not empty the station'
    assert len(block) == 64 * MB
