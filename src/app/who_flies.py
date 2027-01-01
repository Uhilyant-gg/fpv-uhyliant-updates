"""Who flies a camera: one answer per camera, asked with one cheap SSH login before the station's other ones.

The camera's single core is nearly full in flight, and every login costs the pilot's second video some frames (bench
2.1.54-rc15: the start of a station outside the group, 9 logins in 5 s, took it down to 1-6 fps for 10 s). So whoever
wants to log in by itself to a camera not opened here asks ``word`` first; the first one makes the one login, the rest
wait for its answer. Nobody wants in = nobody asks: this never looks at a camera by itself.

The answer is the camera agent's own note (camera_outgoing.PILOT_NOTE, agents from 2.1.54). It is kept through a silent
link and a restart of the camera. No note (another firmware, an older agent) or a refused login = as before, at once.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from camera_outgoing import PILOT_FRESH_S, PILOT_NOTE

WAIT_S = 12  # the longest wait for the word, from when the camera became reachable
FLOWN_S = (
    150  # «another station flies» holds this long; less than the 180 s after which a camera without notes restarts
)
FREE_S = 30  # «nobody flies» holds this long: somebody may take off meanwhile
MUTE_S = 600  # a camera that has nothing to say (another firmware, an older agent, no way in) is not asked again sooner
BACK_S = 90  # a camera that restarted in flight names nobody until its pilot's station has put its agent back
FLIGHT_S = 600  # ... when it was flown this recently
RETRY_S = 3  # a login that failed is tried again within the wait
LATER_S = 30  # ... and after it, when nobody waits for it any more
TEXT_S = 10  # the session file read in the same login is as good as read now for this long
SETTLED_S = 60  # the agent of a camera up this long has written its note, if it writes one

PAUSED = "/tmp/uhvideo.paused"  # the main video is paused: every station sits on its home screen (or a weak link)
COMMAND = (
    f"echo w_now=$(cut -d. -f1 /proc/uptime); sed -e 's/^/w_/' {PILOT_NOTE} 2>/dev/null; "
    f"[ -e {PAUSED} ] && echo w_paused=1; true"
)


def judge(text, me: str):
    """COMMAND's answer → (does another station fly it; None = the camera cannot say, its uptime or None).

    An agent's note names its pilot while that station is heard. It flies when the drone is armed or steered; with the
    drone on the ground (or not known) while its flight screen is open, which is when the video is not paused."""
    said = {}
    for line in str(text or "").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep:
            said.setdefault(name, value.strip())
    try:
        up = int(said["w_now"])
    except (KeyError, ValueError):
        return None, None
    try:
        age = up - int(said["w_at"])
    except (KeyError, ValueError):
        return (None if up >= SETTLED_S else False), up
    if "w_pilot" not in said:
        return None, up  # an agent before 2.1.54
    pilot = said["w_pilot"]
    if not -1 <= age <= PILOT_FRESH_S or (me and pilot == me):
        return False, up
    if said.get("w_armed") == "1":
        return True, up  # in the air, even when its pilot's station has just fallen silent
    return bool(pilot) and (said.get("w_fly") == "1" or "w_paused" not in said), up


@dataclass
class _Camera:
    flown: bool = False
    until: float = 0.0  # the answer holds until then
    since: float | None = None  # when the wait for the next answer began
    way: bool = False  # the station had an address for it when last asked
    asking: bool = False
    next_ask: float = 0.0
    flown_at: float | None = None  # when it was last known to be flown
    text: str = ""  # the camera's session file, read in the same login
    text_at: float = 0.0


class WhoFlies:
    """``way(device)``: the camera's address now, "" = none. ``ask(device, host)``: makes the login on its own thread and
    ends it with ``heard`` or ``missed``. Called from any thread."""

    def __init__(self, way, ask):
        self._way, self._ask = way, ask
        self._lock = threading.Lock()
        self._cameras: dict[str, _Camera] = {}

    def word(self, device):
        """True: another station flies it. False: log in as ever. None: being asked, wait (never over WAIT_S)."""
        try:
            host = self._way(device)
        except Exception:  # noqa: BLE001 - no address now
            host = ""
        now = time.monotonic()
        with self._lock:
            c = self._cameras.setdefault(device, _Camera())
            if now < c.until:
                return c.flown
            if c.since is None or (host and not c.way):
                c.since, c.next_ask = now, 0.0
            c.way = bool(host)
            ask = bool(host) and not c.asking and now >= c.next_ask
            if ask:
                c.asking = True
        if ask:
            self._ask(device, host)
        with self._lock:
            if now < c.until:
                return c.flown
            return None if now - c.since < WAIT_S else False

    def flown(self, device) -> bool:
        """What is known now; asks nothing."""
        with self._lock:
            c = self._cameras.get(device)
            return bool(c and c.flown and time.monotonic() < c.until)

    def heard(self, device, flown, up=None, text="", at=None):
        """The answer (``judge``); ``at``: when it was true, for one that came without a login."""
        now = time.monotonic()
        with self._lock:
            c = self._cameras.setdefault(device, _Camera())
            if at is None:
                c.asking = False
            at = now if at is None else at
            restarted = (
                not flown
                and up is not None
                and up < BACK_S
                and c.flown_at is not None
                and c.flown_at < now - up
                and now - c.flown_at < FLIGHT_S
            )
            if restarted:
                c.flown, c.until = True, now + BACK_S - up
            elif flown:
                c.flown, c.until, c.flown_at = True, at + FLOWN_S, at
                c.text, c.text_at = text, at
            else:
                c.flown, c.until, c.flown_at = False, at + (MUTE_S if flown is None else FREE_S), None
            c.since = None

    def missed(self, device):
        """The camera did not answer the login."""
        now = time.monotonic()
        with self._lock:
            c = self._cameras.setdefault(device, _Camera())
            c.asking = False
            c.next_ask = now + (RETRY_S if c.since is None or now - c.since < WAIT_S else LATER_S)

    def take_text(self, device) -> str:
        """The session file of a camera another station flies, once, while it is as good as read now."""
        with self._lock:
            c = self._cameras.get(device)
            if c is None or not c.text:
                return ""
            text, c.text = c.text, ""
            return text if time.monotonic() - c.text_at <= TEXT_S else ""
