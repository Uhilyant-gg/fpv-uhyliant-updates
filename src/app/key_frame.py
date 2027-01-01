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

import thread_start

LOSS_PCT = 0.5  # the station's loss over the last seconds that counts as damage
# A full frame costs bits: not more often than this. Owner, 2026-12-05 («А + Г»): the relay hides every broken
# frame until a key frame comes, so it asks at once on a hidden frame (rtp_relay.DAMAGE) and again while the
# picture still waits (the request or the key frame itself may be lost).
MIN_GAP_S = 0.15  # the relay's own cadence decides (rtp_relay.START_ASK_S / KEY_ASK_S); this only stops a burst
# Asked this long and still no whole full frame (owner's drone 2026-12-10: the grey haze went at once when a preset
# change set the encoder's bitrate, nothing else changed): Waybeam is asked more firmly, its bitrate set one kbit/s
# aside and straight back (a new rate restarts the encoder's rate control; the rate ends as it was), then the usual
# /request/idr. Not more often than NUDGE_GAP_S.
ESCALATE_S = 1.5
NUDGE_GAP_S = 5.0
BITRATE_GET = "/api/v1/get?video0.bitrate"
BITRATE_SET = "/api/v1/set?video0.bitrate="


def damage_pct(details: dict) -> float:
    """What observe() is told of a second. After an outage too: its missing packets are no loss (rtp_relay.Outages), but the
    picture needs a full frame all the same."""
    return 100.0 if details.get("cutPackets") else details.get("lossPct", 0)


class KeyFrameRequester(QObject):
    def __init__(self, call, host, clock=time.monotonic, run_async=True, text=None):
        super().__init__()
        self._call = call  # (host, path) -> {"state": ...}
        self._text = text  # (host, path) -> (HTTP status, body): the encoder's answer (camera_agent.encoder_text)
        self._nudged = None
        self._host = host  # () -> the active camera's address for control, "" when none
        self._clock = clock
        self._run_async = run_async
        self._last = None
        self._busy = False
        self.asked = 0  # how many times the camera was asked (for tests and the flight log)
        self.nudges = 0  # how many times it was asked more firmly (the bitrate step)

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
    def damaged(self, waiting_s=0.0):
        """The video is damaged now (lost packets or a broken frame): ask for a full frame. ``waiting_s``: how long the
        picture has already waited for one (rtp_relay.key_wait_s); from ESCALATE_S Waybeam is asked more firmly."""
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
        try:
            waited = float(waiting_s or 0)
        except (TypeError, ValueError):
            waited = 0.0
        nudge = (
            self._text is not None
            and waited >= ESCALATE_S
            and (self._nudged is None or now - self._nudged >= NUDGE_GAP_S)
        )
        if nudge:
            self._nudged = now

        def work():
            try:
                if nudge:
                    self._nudge(host)
                self._call(host, "/request/idr")
            except Exception:  # noqa: BLE001 - a full frame is a help, never a failure
                pass
            finally:
                self._busy = False

        if self._run_async:
            thread_start.start(threading.Thread(target=work, name="key-frame", daemon=True), self._not_asked)
        else:
            work()
        return True

    def _not_asked(self):
        """No memory for its thread: asked again by the relay, for the camera of then."""
        self._busy = False

    def _nudge(self, host) -> bool:
        """Waybeam's bitrate one kbit/s aside and back; True when the encoder took it."""
        status, body = self._text(host, BITRATE_GET)
        if not 200 <= int(status or 0) < 300:
            return False
        try:
            import json

            answer = json.loads(body)
            kbps = int((answer.get("data") or answer)["value"])  # Waybeam: {"data": {"value"}}; older: {"value"}
        except (ValueError, KeyError, TypeError):
            return False
        if kbps <= 1:
            return False
        aside = self._text(host, BITRATE_SET + str(kbps - 1))[0]
        back = self._text(host, BITRATE_SET + str(kbps))[0]
        if not 200 <= int(back or 0) < 300:
            self._text(host, BITRATE_SET + str(kbps))  # the rate must end as it was
        self.nudges += 1
        return 200 <= int(aside or 0) < 300
