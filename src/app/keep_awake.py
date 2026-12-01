"""Keeping Windows awake while the station does something that must not be interrupted.

A broadcast must not stop because the PC went to sleep or turned its network off to save power.
Windows offers `SetThreadExecutionState` for exactly this: the station asks "the system is in use"
while a broadcast runs and gives the request back when it stops. The screen may still turn off;
nothing else changes. On other systems this does nothing.
"""

from __future__ import annotations

import sys

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _default_call():
    if sys.platform != 'win32':
        return None
    try:
        import ctypes

        return ctypes.windll.kernel32.SetThreadExecutionState
    except Exception:
        return None


class KeepAwake:
    """`set(True)` while the work runs, `set(False)` after; safe to repeat."""

    def __init__(self, call=None):
        self._call = call if call is not None else _default_call()
        self.active = False

    @property
    def supported(self) -> bool:
        return self._call is not None

    def set(self, active: bool) -> bool:
        active = bool(active)
        if active == self.active:
            return True
        self.active = active
        if self._call is None:
            return False
        flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED if active else ES_CONTINUOUS
        try:
            return bool(self._call(flags))
        except Exception:
            return False
