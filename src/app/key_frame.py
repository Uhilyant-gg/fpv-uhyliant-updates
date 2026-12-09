"""A full frame from the camera when the video is damaged (owner, 2026-12-05).

The camera sends a full picture only every so often (the presets' full-frame interval, 1 s);
the frames in between carry only what changed. A lost packet spoils the picture until the next full one.
So when the station sees packets lost on the way, it asks the camera for a full frame at once (/request/idr
to Waybeam through the camera's agent): the picture heals in a frame instead of seconds, and the presets may keep a long interval,
which leaves more bits for the picture. At most every MIN_GAP_S; never raises.
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Slot

LOSS_PCT = 0.5  # the station's loss over the last seconds that counts as damage
# A full frame costs bits: not more often than this. Owner, 2026-12-05 («А + Г»): the relay hides every broken
# frame until a key frame comes, so it asks at once on a hidden frame (rtp_relay.DAMAGE) and again while the
# picture still waits (the request or the key frame itself may be lost).
MIN_GAP_S = 0.4


class KeyFrameRequester(QObject):
    def __init__(self, call, host, clock=time.monotonic, run_async=True):
        super().__init__()
        self._call = call  # (host, path) -> {"state": ...}
        self._host = host  # () -> the active camera's address for control, "" when none
        self._clock = clock
        self._run_async = run_async
        self._last = None
        self._busy = False
        self.asked = 0  # how many times the camera was asked (for tests and the flight log)

    def observe(self, loss_pct, waiting=False):
        """Once a second: the loss the station measured on the video, and whether packets come while no picture does
        (``waiting``: the player opened again or its decoder waits for a full frame). Owner's drone, 2026-12-09: the
        picture stayed away 5 minutes while the video kept coming; our firmware sends a full frame only when asked,
        and nothing asked while the link counted as lost. Now it is asked every time until the picture is back."""
        if waiting:
            return self.damaged()
        try:
            loss = float(loss_pct or 0)
        except (TypeError, ValueError):
            return False
        return self.damaged() if loss >= LOSS_PCT else False

    @Slot(result=bool)
    def damaged(self):
        """The video is damaged now (lost packets or a broken frame): ask for a full frame."""
        if self._busy:
            return False
        now = self._clock()
        if self._last is not None and now - self._last < MIN_GAP_S:
            return False
        host = self._host()
        if not host:
            return False
        self._last, self._busy = now, True
        self.asked += 1

        def work():
            try:
                self._call(host, "/request/idr")
            except Exception:  # noqa: BLE001 - a full frame is a help, never a failure
                pass
            finally:
                self._busy = False

        if self._run_async:
            threading.Thread(target=work, name="key-frame", daemon=True).start()
        else:
            work()
        return True
