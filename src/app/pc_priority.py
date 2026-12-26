"""The station goes before the PC's other programs while a camera is flown (bench 2.1.52, 2026-12-25 00:00–00:05).

Other programs took the whole processor: all of Python stood up to 6.2 s, the video was gone up to 7 s and the control
frames 1–3 s, four times. The thread of the controls alone cannot be saved by its own priority: it needs Python's lock,
and the thread that holds the lock is one of the station's ordinary ones, waiting for the processor behind the other
programs. So the whole process is raised from «Почати політ» until «Вийти» (pc_power.setFlying):

- the priority class «above normal» (never «realtime»: that one stops the mouse and the network of the PC). It needs no
  administrator. A higher class somebody set by hand stays, and a class changed during the flight is not touched after it.
- Windows' power throttling off for the process (EcoQoS: a window behind others gets the slow cores, and Windows 11
  forgets its 1-ms timer).

The programs the station starts (FFmpeg of the broadcast, wg) do not inherit «above normal»: Windows gives them the
normal class, so they stay behind the flight. The flight video is decoded in the station's own process.
It does not help against a call that keeps Python's lock while a Windows service answers: see pc_adapters.
Whatever Windows refuses is only written into the flight recorder; the flight goes on as before.
"""

from __future__ import annotations

import sys

IDLE = 0x40
BELOW_NORMAL = 0x4000
NORMAL = 0x20
ABOVE_NORMAL = 0x8000
HIGH = 0x80
REALTIME = 0x100
ORDER = (IDLE, BELOW_NORMAL, NORMAL, ABOVE_NORMAL, HIGH, REALTIME)
NAMES = dict(zip(ORDER, ('idle', 'below-normal', 'normal', 'above-normal', 'high', 'realtime')))
ALLOWED = (ABOVE_NORMAL, HIGH)

PROCESS_POWER_THROTTLING = 4  # PROCESS_INFORMATION_CLASS
EXECUTION_SPEED = 0x1
IGNORE_TIMER_RESOLUTION = 0x4  # Windows 11; an older Windows refuses the unknown bit


class Windows:
    """The few calls of kernel32 (their types given: a handle is 64 bits wide)."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class ThrottlingState(ctypes.Structure):
            _fields_ = [('Version', wintypes.ULONG), ('ControlMask', wintypes.ULONG), ('StateMask', wintypes.ULONG)]

        self._ctypes, self._state = ctypes, ThrottlingState
        k = self._k = ctypes.WinDLL('kernel32')
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.GetPriorityClass.argtypes = [wintypes.HANDLE]
        k.GetPriorityClass.restype = wintypes.DWORD
        k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.SetPriorityClass.restype = wintypes.BOOL
        k.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.SetProcessInformation.restype = wintypes.BOOL

    def priority(self) -> int:
        return int(self._k.GetPriorityClass(self._k.GetCurrentProcess()))

    def set_priority(self, value: int) -> bool:
        return bool(self._k.SetPriorityClass(self._k.GetCurrentProcess(), value))

    def full_speed(self, on: bool) -> bool:
        """on: never throttled; off: as Windows decides (its default)."""
        for mask in (EXECUTION_SPEED | IGNORE_TIMER_RESOLUTION, EXECUTION_SPEED) if on else (0,):
            state = self._state(1, mask, 0)
            if self._k.SetProcessInformation(
                self._k.GetCurrentProcess(),
                PROCESS_POWER_THROTTLING,
                self._ctypes.byref(state),
                self._ctypes.sizeof(state),
            ):
                return True
        return False


class FlightPriority:
    """take() at «Почати політ», give_back() at «Вийти»; neither ever fails."""

    def __init__(self, windows=None, level: int = ABOVE_NORMAL, platform: str | None = None):
        if level not in ALLOWED:
            raise ValueError(f'not a priority for the station: {level}')
        self.level = level
        if windows is None and (platform or sys.platform) == 'win32':
            try:
                windows = Windows()
            except (OSError, AttributeError):
                windows = None
        self._windows = windows
        self._before: int | None = None  # the class to give back; None = not raised by us
        self._taken = False
        self._told = {'raised': False, 'fullSpeed': False, 'before': '', 'now': ''}

    def take(self) -> dict:
        """What came of it, for the flight recorder."""
        if self._taken:
            return self._told
        self._taken = True
        before = self._call('priority') or 0
        raised = False
        if before in ORDER and ORDER.index(before) < ORDER.index(self.level):
            raised = bool(self._call('set_priority', self.level))
            if raised:
                self._before = before
        full_speed = bool(self._call('full_speed', True))
        now = self._call('priority') or 0
        self._told = {
            'raised': raised,
            'fullSpeed': full_speed,
            'before': NAMES.get(before, ''),
            'now': NAMES.get(now, ''),
        }
        return self._told

    def give_back(self):
        if not self._taken:
            return
        self._taken = False
        before, self._before = self._before, None
        if before is not None and self._call('priority') == self.level:
            self._call('set_priority', before)
        self._call('full_speed', False)

    def _call(self, name, *args):
        if self._windows is None:
            return None
        try:
            return getattr(self._windows, name)(*args)
        except Exception:  # noqa: BLE001 - the flight never waits for this
            return None
