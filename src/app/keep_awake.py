"""Keeping Windows awake while the station does something that must not be interrupted.

A broadcast must not stop because the PC went to sleep or turned its network off to save power, and a flight must
not lose its screen to sleep, a dimmed or switched-off display or the screen saver (owner, 2026-12-10: «ПК не засинає
в польоті»). Windows offers `SetThreadExecutionState` for exactly this.

One `PowerHold` for the whole station (`shared()`): every user holds it by its own name («broadcast», «flight») and
Windows is asked for what all the holders together want, so the broadcast stopping never lets the PC sleep while a
flight still runs, and the other way round. `SetThreadExecutionState` belongs to the thread that called it (a thread
that ends gives it back), so the shared hold makes every call from one thread of its own, whoever asks.
On other systems this does nothing.
"""

from __future__ import annotations

import queue
import sys
import threading

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

_WAIT_S = 2.0  # how long a caller waits for the hold's thread (the call itself takes microseconds)


def _default_call():
    if sys.platform != 'win32':
        return None
    try:
        import ctypes

        call = ctypes.windll.kernel32.SetThreadExecutionState
        call.argtypes = [ctypes.c_uint32]
        call.restype = ctypes.c_uint32
        return call
    except Exception:
        return None


class PowerHold:
    """Reference-counted by name: `hold(name, display)` while the work runs, `release(name)` after; safe to repeat.

    `call` is `SetThreadExecutionState` (a fake in tests); `own_thread` makes every call from one thread of its own.
    """

    def __init__(self, call=None, own_thread: bool = True):
        self._call = call if call is not None else _default_call()
        self._lock = threading.Lock()
        self._wants: dict[str, bool] = {}  # name -> also keep the display on
        self._applied = ES_CONTINUOUS  # what Windows was last told
        self.ok = True  # Windows took the last request
        self._queue: queue.Queue | None = None
        if own_thread and self._call is not None:
            self._queue = queue.Queue()
            threading.Thread(target=self._run, name='power-hold', daemon=True).start()

    @property
    def supported(self) -> bool:
        return self._call is not None

    def held(self, name: str) -> bool:
        with self._lock:
            return name in self._wants

    @property
    def flags(self) -> int:
        """What all the holders together want now."""
        with self._lock:
            wants = dict(self._wants)
        flags = ES_CONTINUOUS
        if wants:
            flags |= ES_SYSTEM_REQUIRED
        if any(wants.values()):
            flags |= ES_DISPLAY_REQUIRED
        return flags

    def hold(self, name: str, display: bool = False) -> bool:
        """Keep the PC (and with `display` its screen) awake for `name`. False = Windows did not take it."""
        with self._lock:
            self._wants[str(name)] = bool(display)
        return self._update()

    def release(self, name: str) -> bool:
        with self._lock:
            self._wants.pop(str(name), None)
        return self._update()

    def release_all(self) -> bool:
        with self._lock:
            self._wants.clear()
        return self._update()

    # --- telling Windows ------------------------------------------------------------------------------------------
    def _update(self) -> bool:
        flags = self.flags
        if flags == self._applied:
            return self.ok if self._call is not None else False
        if self._call is None:
            self._applied = flags
            return False
        if self._queue is None:
            ok = self._apply(flags)
        else:
            done = threading.Event()
            box: list[bool] = []
            self._queue.put((flags, done, box))
            ok = done.wait(_WAIT_S) and bool(box and box[0])
        return ok

    def _apply(self, flags: int) -> bool:
        try:
            ok = bool(self._call(flags))
        except Exception:
            ok = False
        self._applied = flags
        self.ok = ok
        return ok

    def _run(self):
        while True:
            flags, done, box = self._queue.get()
            box.append(self._apply(flags))
            done.set()


_shared: PowerHold | None = None
_shared_lock = threading.Lock()


def shared() -> PowerHold:
    """The station's one hold (made on first use)."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = PowerHold()
        return _shared


def release_shared():
    """The station quits: whatever is still held is given back (nothing is made when nobody held anything)."""
    if _shared is not None:
        _shared.release_all()


class KeepAwake:
    """The broadcast's part of the shared hold: `set(True)` while on air, `set(False)` after; safe to repeat.

    The screen may still turn off for a broadcast; only a flight keeps it on. `call` (tests) gives it a hold of its own.
    """

    NAME = 'broadcast'

    def __init__(self, call=None, hold: PowerHold | None = None):
        if hold is None:
            hold = PowerHold(call=call, own_thread=False) if call is not None else shared()
        self._hold = hold
        self.active = False

    @property
    def supported(self) -> bool:
        return self._hold.supported

    def set(self, active: bool) -> bool:
        active = bool(active)
        if active == self.active:
            return True
        self.active = active
        if active:
            return self._hold.hold(self.NAME, display=False)
        return self._hold.release(self.NAME)
