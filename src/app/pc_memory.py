"""The station keeps its memory while a camera is flown, also when the PC's memory runs out (bench 2.1.54-rc1, 2026-12-26).

The PC's free memory fell to 0.7–350 MB, Windows took the station's pages away (887 → 202 MB) and all of Python stood
while they were read back from the disk: whoever waits for a page may hold Python's lock, so no priority helps.

From «Почати політ» until «Вийти» (pc_power.setFlying) the process has a HARD minimum working set: Windows may not
take the station below it. Microsoft's words (SetProcessWorkingSetSizeEx): with the flag the working set «will not fall
below» the minimum; without it (the ordinary, soft minimum) it may, when memory is short, so a soft one is worth nothing here.

- No administrator: the right it needs («increase a process working set») belongs to every user.
- The minimum loads nothing, it only keeps what the station uses. So it follows the station: what it has now and
  HEADROOM_MB for what comes next, looked at every EVERY_S; it only grows during a flight.
- At most a quarter of the PC's memory (`limit_mb`): Windows and its drivers must live too, also on a small PC and also
  if the station ever leaks. More than Windows can promise is refused at once (error 1450): then a smaller step is asked.
- A maximum below what the process has takes its pages away AT ONCE, also in giving back (measured: 302 → 3 MB with
  Windows' default maximum of 1.4 MB). So the maximum always stays the whole memory, and never limits.

LIMITS: a program that empties working sets on purpose (EmptyWorkingSet, the «memory cleaners») goes past the minimum;
pages the station needs for the first time, and those of Windows and the video driver, may still wait for the disk.
Whatever Windows refuses is only written into the flight recorder; the flight goes on as before.
"""

from __future__ import annotations

import sys
import threading

MB = 1048576
HEADROOM_MB = 128
STEP_MB = 32  # a smaller growth is not worth a call
EVERY_S = 2.0
SHARE = 4  # at most 1/SHARE of the PC's memory
WINDOWS_MIN_MB = 0.2  # 50 pages, Windows' own default

NOT_ASKED, NO_THREAD = -1, -2  # `error` when it is not Windows' own number
HARD_MIN, SOFT_MIN, SOFT_MAX = 0x1, 0x2, 0x8  # QUOTA_LIMITS_HARDWS_*


class Windows:
    """The few calls of kernel32. ctypes gives Python's lock back while Windows answers."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        size = ctypes.c_size_t

        class Counters(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
                (name, size)
                for name in (
                    'PeakWorkingSetSize WorkingSetSize QuotaPeakPagedPoolUsage QuotaPagedPoolUsage '
                    'QuotaPeakNonPagedPoolUsage QuotaNonPagedPoolUsage PagefileUsage PeakPagefileUsage'
                ).split()
            ]

        class Memory(ctypes.Structure):
            _fields_ = [('dwLength', wintypes.DWORD), ('dwMemoryLoad', wintypes.DWORD)] + [
                (name, ctypes.c_uint64)
                for name in 'TotalPhys AvailPhys TotalPageFile AvailPageFile TotalVirtual AvailVirtual AvailExtended'.split()
            ]

        self._ctypes, self._counters, self._memory = ctypes, Counters, Memory
        k = self._k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        k.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        k.GlobalMemoryStatusEx.argtypes = [ctypes.c_void_p]
        k.GlobalMemoryStatusEx.restype = wintypes.BOOL
        k.SetProcessWorkingSetSizeEx.argtypes = [wintypes.HANDLE, size, size, wintypes.DWORD]
        k.SetProcessWorkingSetSizeEx.restype = wintypes.BOOL
        k.GetProcessWorkingSetSizeEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        k.GetProcessWorkingSetSizeEx.restype = wintypes.BOOL

    def total_mb(self) -> float:
        state = self._memory()
        state.dwLength = self._ctypes.sizeof(state)
        return state.TotalPhys / MB if self._k.GlobalMemoryStatusEx(self._ctypes.byref(state)) else 0.0

    def used_mb(self) -> float:
        """The station's memory that is in the PC's memory now."""
        state = self._counters()
        state.cb = self._ctypes.sizeof(state)
        ok = self._k.K32GetProcessMemoryInfo(self._k.GetCurrentProcess(), self._ctypes.byref(state), state.cb)
        return state.WorkingSetSize / MB if ok else 0.0

    def set_minimum(self, mb: float, hard: bool, maximum_mb: float) -> int:
        """0 = done, else Windows' error."""
        flags = (HARD_MIN if hard else SOFT_MIN) | SOFT_MAX
        if self._k.SetProcessWorkingSetSizeEx(self._k.GetCurrentProcess(), int(mb * MB), int(maximum_mb * MB), flags):
            return 0
        return self._ctypes.get_last_error() or -1

    def minimum(self) -> tuple[float, bool]:
        """The minimum in MB and whether it is a hard one."""
        low, high, flags = self._ctypes.c_size_t(), self._ctypes.c_size_t(), self._ctypes.c_uint32()
        self._k.GetProcessWorkingSetSizeEx(
            self._k.GetCurrentProcess(), *(self._ctypes.byref(v) for v in (low, high, flags))
        )
        return low.value / MB, bool(flags.value & HARD_MIN)


class FlightMemory:
    """take() at «Почати політ», give_back() at «Вийти»; neither ever fails.

    `on_change(told)` comes from its own thread whenever the minimum or the refusal changed after take()."""

    def __init__(self, windows=None, platform: str | None = None, every_s: float = EVERY_S, on_change=None):
        if windows is None and (platform or sys.platform) == 'win32':
            try:
                windows = Windows()
            except (OSError, AttributeError):
                windows = None
        self._windows = windows
        self._every_s = every_s
        self._on_change = on_change
        self._lock = threading.Lock()  # a last look of the thread must not come after give_back
        self._stop: threading.Event | None = None  # of this flight; None = not taken
        self._total = 0.0
        self.kept_mb = 0  # the minimum Windows has granted
        self.error = 0  # the last refusal in this flight; 0 = none, below 0 = not Windows' answer

    @property
    def limit_mb(self) -> float:
        return self._total / SHARE

    def take(self) -> dict:
        """What came of it, for the flight recorder."""
        if self._stop is None:
            self._stop = threading.Event()
            self.kept_mb = self.error = 0
            self.look()
            try:
                threading.Thread(target=self._follow, args=(self._stop,), name='pc-memory', daemon=True).start()
            except (RuntimeError, MemoryError):  # no memory for a thread: what is kept now stays kept
                self.error = NO_THREAD
        return self.told()

    def told(self) -> dict:
        return {'keptMb': self.kept_mb, 'error': self.error}

    def look(self):
        """The minimum follows what the station uses now."""
        with self._lock:
            if self._stop is None:
                return
            self._total = self._total or self._call('total_mb') or 0.0
            used = self._call('used_mb') or 0.0
            if not used or not self._total:
                self.error = NOT_ASKED
                return
            wanted = int(min(used + HEADROOM_MB, self.limit_mb))
            if wanted < self.kept_mb + STEP_MB:
                return
            grow = wanted - self.kept_mb
            for part in (1.0, 0.75, 0.5, 0.25):
                ask = int(self.kept_mb + grow * part)
                error = self._call('set_minimum', ask, True, self._total)
                if error == 0:
                    self.kept_mb = ask
                    return
                self.error = error if error is not None else NOT_ASKED

    def give_back(self) -> dict:
        """What the flight had, for the flight recorder."""
        if self._stop is not None:
            self._stop.set()
            with self._lock:
                self._stop = None
                if self.kept_mb:
                    self._call('set_minimum', WINDOWS_MIN_MB, False, self._total)
        return self.told()

    def _follow(self, stop):
        said = self.told()
        while not stop.wait(self._every_s):
            self.look()
            now = self.told()
            if now != said and self._on_change is not None:
                said = now
                try:
                    self._on_change(now)
                except Exception:  # noqa: BLE001 - a record must not end the watch
                    pass

    def _call(self, name, *args):
        if self._windows is None:
            return None
        try:
            return getattr(self._windows, name)(*args)
        except Exception:  # noqa: BLE001 - the flight never waits for this
            return None
