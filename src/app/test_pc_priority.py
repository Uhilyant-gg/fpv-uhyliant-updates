"""The station goes before the PC's other programs while a camera is flown (pc_priority), and the thread of the controls
really gets its own priority (fine_timer): bench 2.1.52, 2026-12-25, a busy PC held all of Python for up to 6 s."""

import ctypes
import sys
import threading

import fine_timer
import pc_priority
import pytest
from pc_priority import ABOVE_NORMAL, HIGH, IDLE, NORMAL, FlightPriority

windows = pytest.mark.skipif(sys.platform != 'win32', reason="Windows' own calls")


class FakeWindows:
    def __init__(self, current=NORMAL, refuse=False, throttling=True):
        self.current, self.refuse, self.throttling = current, refuse, throttling
        self.calls = []

    def priority(self):
        return self.current

    def set_priority(self, value):
        self.calls.append(value)
        if self.refuse:
            return False
        self.current = value
        return True

    def full_speed(self, on):
        self.calls.append(('speed', on))
        return self.throttling


def test_raised_in_flight_and_given_back_after_it():
    pc = FakeWindows()
    p = FlightPriority(pc)
    assert p.take() == {'raised': True, 'fullSpeed': True, 'before': 'normal', 'now': 'above-normal'}
    assert pc.current == ABOVE_NORMAL
    p.take()  # repeated: what was before is not forgotten
    p.give_back()
    assert pc.current == NORMAL and pc.calls[-1] == ('speed', False)
    calls = list(pc.calls)
    p.give_back()
    assert pc.calls == calls, 'nothing to give back twice'


def test_never_lowers_what_the_pilot_set_and_never_realtime():
    pc = FakeWindows(current=HIGH)
    p = FlightPriority(pc)
    assert not p.take()['raised']
    p.give_back()
    assert pc.current == HIGH and ABOVE_NORMAL not in pc.calls
    assert pc_priority.REALTIME not in pc_priority.ALLOWED
    with pytest.raises(ValueError):
        FlightPriority(pc, level=pc_priority.REALTIME)


def test_a_priority_changed_in_flight_by_somebody_else_is_left_alone():
    pc = FakeWindows()
    p = FlightPriority(pc)
    p.take()
    pc.current = HIGH  # the pilot, in the Task Manager
    p.give_back()
    assert pc.current == HIGH


def test_a_low_priority_is_raised_too():
    pc = FakeWindows(current=IDLE)
    p = FlightPriority(pc)
    assert p.take()['before'] == 'idle' and pc.current == ABOVE_NORMAL
    p.give_back()
    assert pc.current == IDLE


@pytest.mark.parametrize('broken', ['refuse', 'raise', 'none'])
def test_a_refusal_breaks_nothing(broken):
    class Raises:
        def __getattr__(self, name):
            raise OSError('no')

    pc = {'refuse': FakeWindows(refuse=True, throttling=False), 'raise': Raises(), 'none': None}[broken]
    p = FlightPriority(pc) if pc is not None else FlightPriority(platform='linux')
    told = p.take()
    assert told['raised'] is False and told['fullSpeed'] is False
    p.give_back()


@windows
def test_windows_really_raises_and_gives_back():
    pc = pc_priority.Windows()
    before = pc.priority()
    p = FlightPriority(pc)
    try:
        told = p.take()
        assert told['fullSpeed']
        if before in (NORMAL, IDLE, pc_priority.BELOW_NORMAL):
            assert told['raised'] and pc.priority() == ABOVE_NORMAL
    finally:
        p.give_back()
    assert pc.priority() == before


@windows
def test_windows_really_raises_the_thread_of_the_controls():
    """The thread's handle was cut to 32 bits: Windows refused it (error 6) and the controls never had a priority."""
    seen = []

    def work():
        kernel32 = ctypes.WinDLL('kernel32')
        kernel32.GetCurrentThread.restype = ctypes.c_void_p
        kernel32.GetThreadPriority.argtypes = [ctypes.c_void_p]
        seen.append(fine_timer.raise_this_thread())
        seen.append(kernel32.GetThreadPriority(kernel32.GetCurrentThread()))

    thread = threading.Thread(target=work)
    thread.start()
    thread.join(10)
    assert seen == [True, fine_timer.THREAD_PRIORITY_HIGHEST]
