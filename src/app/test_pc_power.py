"""The PC stays on for the flight (pc_power, keep_awake): the hold is taken and given back in every case."""

import sys

import pytest
from PySide6.QtCore import QCoreApplication

import keep_awake
import pc_power
from keep_awake import ES_CONTINUOUS, ES_DISPLAY_REQUIRED, ES_SYSTEM_REQUIRED, KeepAwake, PowerHold
from pc_power import WM_ENDSESSION, WM_QUERYENDSESSION, PcPowerRuntime

FLIGHT = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
BROADCAST = ES_CONTINUOUS | ES_SYSTEM_REQUIRED


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QCoreApplication.instance() or QCoreApplication([])


class FakeKernel32:
    """SetThreadExecutionState: remembers every request and the thread it came from."""

    def __init__(self, answer=1):
        self.calls: list[int] = []
        self.threads: list[str] = []
        self.answer = answer

    def __call__(self, flags):
        import threading

        self.calls.append(flags)
        self.threads.append(threading.current_thread().name)
        return self.answer


class FakeUser32:
    def __init__(self, ok=True):
        self.ok = ok
        self.blocked: dict[int, str] = {}

    def ShutdownBlockReasonCreate(self, hwnd, reason):
        if self.ok:
            self.blocked[hwnd] = reason
        return self.ok

    def ShutdownBlockReasonDestroy(self, hwnd):
        return self.blocked.pop(hwnd, None) is not None


class FakeFilters:
    def __init__(self):
        self.installed = []

    def installNativeEventFilter(self, f):
        self.installed.append(f)

    def removeNativeEventFilter(self, f):
        self.installed.remove(f)


class FakePriority:
    def __init__(self):
        self.calls = []

    def take(self):
        self.calls.append('take')
        return {'raised': True, 'fullSpeed': True, 'before': 'normal', 'now': 'above-normal'}

    def give_back(self):
        self.calls.append('back')


class FakeMemory:
    def __init__(self):
        self.calls = []

    def take(self):
        self.calls.append('take')
        return {'keptMb': 500, 'error': 0}

    def give_back(self):
        self.calls.append('give_back')
        return {'keptMb': 900, 'error': 0}


def runtime(kernel=None, user=None, pending=lambda: False, events=None, priority=None, memory=None):
    kernel = kernel or FakeKernel32()
    user = user or FakeUser32()
    events = events if events is not None else []
    hold = PowerHold(call=kernel, own_thread=False)
    filters = FakeFilters()
    rt = PcPowerRuntime(
        hold=hold,
        shutdown_block=pc_power.ShutdownBlock(user32=user),
        pending=pending,
        window=lambda: 4242,
        priority=priority or FakePriority(),
        memory=memory or FakeMemory(),
        event=lambda kind, text='', **data: events.append((kind, text, data)),
        defer=lambda fn: fn(),
        filters=filters,
    )
    return rt, kernel, user, events, hold, filters


def test_no_memory_for_the_guard_still_leaves_every_other_hold():
    class Broken(FakeMemory):
        def take(self):
            raise RuntimeError("can't start new thread")

    rt, _kernel, user, events, _hold, filters = runtime(memory=Broken())
    rt.setFlying(True)
    assert rt.held and rt.filter.blocking and filters.installed and user.blocked
    assert events[0][0] == 'pc-hold' and events[0][2]['memory'] == {}


def test_a_change_of_the_kept_memory_is_recorded_in_flight(monkeypatch):
    made = []
    monkeypatch.setattr(pc_power.pc_memory, 'FlightMemory', lambda on_change: made.append(on_change) or FakeMemory())
    events = []
    PcPowerRuntime(
        hold=PowerHold(call=lambda flags: 1, own_thread=False),
        shutdown_block=pc_power.ShutdownBlock(user32=FakeUser32()),
        priority=FakePriority(),
        event=lambda kind, text='', **data: events.append((kind, data)),
    )
    made[0]({'keptMb': 700, 'error': 1450})
    assert events == [('pc-memory', {'keptMb': 700, 'error': 1450})]


def test_the_station_keeps_its_memory_from_start_to_exit():
    """Trial 2.1.54-rc1: Windows took the station's memory in flight (pc_memory)."""
    memory = FakeMemory()
    rt, _kernel, _user, events, _hold, _filters = runtime(memory=memory)
    rt.setFlying(True)
    assert memory.calls == ['take']
    rt.setFlying(False)
    assert memory.calls == ['take', 'give_back']
    assert events[0][2]['memory'] == {'keptMb': 500, 'error': 0}
    rt.setFlying(True)
    rt.shutdown()  # quit in mid-flight
    assert memory.calls[-1] == 'give_back'


def test_flight_holds_sleep_and_screen_and_gives_them_back():
    rt, kernel, user, events, hold, filters = runtime()
    rt.setFlying(True)
    assert kernel.calls == [FLIGHT]
    assert rt.held and rt.level == 'ok'
    assert rt.text == 'не засне й не перезапуститься під час польоту'
    assert user.blocked == {4242: 'Іде політ'}
    assert filters.installed == [rt.filter] and rt.filter.blocking
    rt.setFlying(True)  # repeated: nothing new asked
    assert kernel.calls == [FLIGHT]
    rt.setFlying(False)
    assert kernel.calls == [FLIGHT, ES_CONTINUOUS]
    assert user.blocked == {} and filters.installed == [] and not rt.filter.blocking
    assert not rt.held and rt.level == 'off'
    assert [e[0] for e in events] == ['pc-hold', 'pc-release']
    assert events[0][2]['held'] is True and events[0][2]['restartBlocked'] is True


def test_the_station_goes_first_only_while_flying():
    priority, events = FakePriority(), []
    rt, *_ = runtime(priority=priority, events=events)
    assert priority.calls == []
    rt.setFlying(True)
    assert priority.calls == ['take']
    assert events[0][2]['priority'] == {'raised': True, 'fullSpeed': True, 'before': 'normal', 'now': 'above-normal'}
    rt.setFlying(False)
    assert priority.calls == ['take', 'back']
    rt.setFlying(True)
    rt.shutdown()  # quit in flight
    assert priority.calls == ['take', 'back'] * 2


def test_flight_start_that_fails_still_gives_everything_back():
    # Windows refuses the request (SetThreadExecutionState returns 0) and no window handle yet.
    rt, kernel, user, events, hold, filters = runtime(kernel=FakeKernel32(answer=0), user=FakeUser32(ok=False))
    rt.setFlying(True)
    assert not rt.held and rt.level == 'warn'
    assert 'може заснути' in rt.text and rt.brief == 'ПК: може заснути'
    assert events[0][0] == 'pc-hold' and events[0][2]['held'] is False
    rt.setFlying(False)  # «Вийти» right after a start that went wrong
    assert kernel.calls[-1] == ES_CONTINUOUS
    assert hold.flags == ES_CONTINUOUS and filters.installed == []


def test_station_exit_mid_flight_gives_everything_back():
    rt, kernel, user, events, hold, filters = runtime()
    rt.setFlying(True)
    rt.shutdown()
    assert kernel.calls[-1] == ES_CONTINUOUS
    assert user.blocked == {} and filters.installed == [] and not rt.flying


def test_broadcast_and_flight_never_release_each_other():
    kernel = FakeKernel32()
    hold = PowerHold(call=kernel, own_thread=False)
    broadcast = KeepAwake(hold=hold)
    rt = PcPowerRuntime(
        hold=hold,
        shutdown_block=pc_power.ShutdownBlock(user32=FakeUser32()),
        priority=FakePriority(),
        pending=lambda: False,
        event=lambda *a, **k: None,
        defer=lambda fn: fn(),
        filters=FakeFilters(),
    )
    broadcast.set(True)
    rt.setFlying(True)
    broadcast.set(False)  # the broadcast stops mid-flight: the flight still holds the PC and its screen
    assert kernel.calls == [BROADCAST, FLIGHT]
    broadcast.set(True)
    rt.setFlying(False)  # the flight ends while on air: the PC still may not sleep (the screen may)
    assert kernel.calls[-1] == BROADCAST
    broadcast.set(False)
    assert kernel.calls[-1] == ES_CONTINUOUS


def test_shared_hold_calls_windows_from_one_thread_of_its_own():
    kernel = FakeKernel32()
    hold = PowerHold(call=kernel, own_thread=True)
    assert hold.hold('flight', display=True)
    assert hold.release('flight')
    assert kernel.calls == [FLIGHT, ES_CONTINUOUS]
    assert kernel.threads == ['power-hold', 'power-hold']


def test_release_shared_gives_back_whatever_is_left(monkeypatch):
    kernel = FakeKernel32()
    monkeypatch.setattr(keep_awake, '_shared', PowerHold(call=kernel, own_thread=False))
    keep_awake.shared().hold('flight', display=True)
    keep_awake.release_shared()
    assert kernel.calls == [FLIGHT, ES_CONTINUOUS]


def test_windows_restart_refused_only_while_flying():
    assert pc_power.answer(WM_QUERYENDSESSION, blocking=True) == 0
    assert pc_power.answer(WM_QUERYENDSESSION, blocking=False) is None
    assert pc_power.answer(WM_ENDSESSION, blocking=True, wparam=1) is None
    assert pc_power.answer(0x0200, blocking=True) is None  # any other message: Qt's own


def test_refused_restart_and_forced_end_are_recorded():
    rt, kernel, user, events, hold, filters = runtime()
    rt.setFlying(True)
    rt.filter._on_refused(1)
    rt.filter._on_ending()
    kinds = [e[0] for e in events]
    assert 'pc-restart-refused' in kinds and 'pc-ending' in kinds
    rt.setFlying(False)
    assert events[-1][0] == 'pc-release' and events[-1][2]['refusals'] == 1


def test_restart_pending_is_shown_and_recorded_in_flight():
    state = {'pending': False}
    rt, kernel, user, events, hold, filters = runtime(pending=lambda: state['pending'])
    rt.checkPending()
    assert not rt.restartPending and rt.pendingText == ''
    state['pending'] = True
    rt.checkPending()  # on the ground: the home screen says it, nothing recorded
    assert rt.restartPending
    assert rt.pendingText == 'Windows чекає перезапуску — краще перезапустіть ПК до польоту'
    assert events == []
    state['pending'] = False
    rt.checkPending()
    rt.setFlying(True)
    state['pending'] = True
    rt.checkPending()
    assert rt.level == 'warn' and rt.brief == 'ПК: чекає перезапуску'
    assert ('pc-restart-pending', 'Windows чекає перезапуску', {}) in events


REAL_WINDOW = r"""
import ctypes, sys
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QGuiApplication, QWindow
import pc_power
from keep_awake import PowerHold
app = QGuiApplication(sys.argv)
window = QWindow(); window.resize(40, 40); window.show(); app.processEvents()
rt = pc_power.PcPowerRuntime(hold=PowerHold(call=lambda flags: 1, own_thread=False), pending=lambda: False,
                             window=lambda: window.winId(), event=lambda *a, **k: None, defer=lambda fn: fn())
send = ctypes.windll.user32.SendMessageW
send.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
send.restype = ctypes.c_ssize_t
rt.setFlying(True)
flying = send(int(window.winId()), pc_power.WM_QUERYENDSESSION, 0, 0)
rt.setFlying(False)
print('answers', flying)
"""


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows messages')
def test_real_window_answers_windows_no_while_flying():
    import subprocess
    from pathlib import Path

    result = subprocess.run(
        [sys.executable, '-c', REAL_WINDOW],
        cwd=Path(__file__).resolve().parent,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'answers 0' in result.stdout, result.stdout + result.stderr
