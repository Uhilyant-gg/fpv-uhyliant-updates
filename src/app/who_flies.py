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

from camera_agent_wire import ANSWER_MAX_AGE
from camera_outgoing import PILOT_FRESH_S, PILOT_NOTE

WAIT_S = 12  # the longest wait for the word, from when the camera became reachable
# «Another station flies» holds this long, and longer each time a login hears it again at once: a flight takes minutes.
FLOWN_S = (150, 300, 600)
FREE_S = 35  # «nobody flies»: somebody may take off meanwhile. Over the 30 s round of the flight controller's search
MUTE_S = 600  # a camera that never has a word (another firmware, no way in) is not asked again sooner
SILENT_S = 45  # ... with our firmware: its agent does not run now, or is an old one the next pilot will replace
SILENT_TIMES = 3  # ... and after this many such answers in a row it is not asked sooner than any other (MUTE_S)
BACK_S = 90  # a camera that restarted in flight names nobody until its pilot's station has put its agent back
FLIGHT_S = 1200  # ... when it was flown this recently. A pilot silent this long flies no more, unless known armed
RETRY_S = 3  # a login that failed is tried again within the wait
LATER_S = 30  # ... and after it, when nobody waits for it any more
TEXT_S = 10  # the session file read in the same login is as good as read now for this long
START_S = 150  # ... the agent its image starts says «a flight screen is open» for the first 2 minutes whatever is true
CLEAR_S = 150  # a flash or a restart waits this long for a clear word, asking again every LOOK_S
LOOK_S = 5
SETTLED_S = 60  # the agent of a camera up this long has written its note, if it writes one

PAUSED = "/tmp/uhvideo.paused"  # the main video is paused: every station sits on its home screen (or a weak link)
COMMAND = (
    "echo w_now=$(cut -d. -f1 /proc/uptime); [ -x /usr/bin/uhagent ] && echo w_ours=1; "
    f"sed -e 's/^/w_/' {PILOT_NOTE} 2>/dev/null; "
    f"[ -e {PAUSED} ] && echo w_paused=1; true"
)


def flies(armed, heard, screen_open, steered=False) -> bool:
    """The one rule, for the note and for the answers of an agent this station reads: an armed drone is flown, even when
    its pilot's station has fallen silent, and so is one that was steered until then and cannot say whether it is armed
    (None: CRSF, or MSP, which the silent pilot was the one to ask); else a station that is heard flies while it steers
    or has its flight screen open (only its home screen pauses the video)."""
    return armed is True or bool((armed is None and steered) or (heard and (steered or screen_open)))


def holds(agent, camera):
    """Does this station hold the controls of ``camera``, as the camera's own agent has said just now (camera_agent)?
    True: it names this station its pilot. False: this station only reads it, another one is named. None: not known: no
    fresh answer, an older agent that names nobody, or the one the camera's image starts (it names who prepared it)."""
    named = agent._pilot().get("id") if camera and camera == agent._device and not agent._boot_agent else None
    if not named or time.monotonic() - agent._status_at > ANSWER_MAX_AGE:
        return None
    if named == agent.own_id():
        return True if agent.pilot_here(camera) else None
    return False if agent._reader and not agent._enabled else None


def _said(text) -> dict:
    said = {}
    for line in str(text or "").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep:
            said.setdefault(name, value.strip())
    return said


def may_say_soon(text) -> bool:
    """COMMAND's answer has no word about who flies, but the next one may: our firmware, or an answer cut off."""
    said = _said(text)
    return "w_now" not in said or "w_ours" in said or "w_at" in said


def _armed(said):
    return {"1": True, "0": False}.get(said.get("w_armed"))


def pilot_silent(text) -> bool:
    """The agent's note names no pilot: the last one's station is not heard."""
    return _said(text).get("w_pilot") == ""


def unsure(text) -> bool:
    """... and the note cannot say whether the drone is armed: «flown» then ends FLIGHT_S after the pilot was last heard."""
    return pilot_silent(text) and _armed(_said(text)) is None


def judge(text, me: str):
    """COMMAND's answer → (does another station fly it; None = the camera cannot say, its uptime or None). An agent's note
    names its pilot while that station is heard."""
    said = _said(text)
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
    return flies(_armed(said), pilot, "w_paused" not in said, said.get("w_fly") == "1"), up


def nobody_yet(text, up) -> bool:
    """Our firmware names no pilot, but it has started only now: the station of one in the air may not have put its agent
    back yet, and «nobody» is no clear word before that. Another firmware has no agent to wait for."""
    said = _said(text)
    return "w_ours" in said and not said.get("w_pilot") and up is not None and up < BACK_S


def says_flown(shell, me: str) -> bool:
    """The same in one login, with nothing remembered of the camera: a silent pilot flies too."""
    return bool(judge(shell.run(COMMAND)[1], me)[0])


def settle(ask, waiting, sleep, clock):
    """For work that takes the camera away: ``ask``'s answer, asked again while it is None (not known yet: the camera has
    only just started), at most CLEAR_S. None: still not known, and the work is refused. ``waiting``: says so meanwhile.

    The one rule for a flash («Оновити», standard firmware), a restart from the camera's ⚙ and a confirmed restart
    (test_the_whole_table walks it). Being opened here is no proof of anything: only an agent that answers as its own is.

    what is known                              | flash, standard, restart | confirmed restart
    -------------------------------------------+--------------------------+----------------------------------------
    motors run, by this station's own data     | refuse                   | go; armed only during the wait: refuse
    a fresh «armed» note of another station    | refuse                   | not asked (the pilot himself may)
    the group lists another station's flight   | refuse                   | refuse
    the camera names another pilot now         | refuse                   | refuse, be the agent this station's own too
    answers this station as its own            | go                       | go, also on an error
    the camera's last word «flown», no word now| refuse                   | refuse
    «flown» only by a fresh start, or the group| wait, refuse at the end  | wait, refuse at the end
      not heard yet                            |                          |
    nobody is named, up less than BACK_S       | wait                     | wait
      (our firmware; not after the flash's own |                          |
      restart, right after a clear «nobody»)   |                          |
    nothing known, the question fails          | refuse (no answer)       | wait, refuse at the end
    ... camera just opened here, or this       | restart: wait; flash:    | wait, refuse at the end
      station's old session not answered yet   |   refuse (no answer)     |
    a wait began and the question fails        | restart: wait; flash:    | wait, refuse at the end
                                               |   refuse (no answer)     |
    an empty answer, nothing known             | wait, refuse at the end  | wait, refuse at the end
    an agent before 2.1.54 of another station  | as its armed note says   | refuse
    a clear «nobody», or not our firmware      | go                       | go
    """
    end = clock() + CLEAR_S
    answer = ask()
    while answer is None and clock() < end:
        waiting()
        sleep(LOOK_S)
        answer = ask()
    return answer


@dataclass
class _Camera:
    flown: bool = False
    until: float = 0.0  # the answer holds until then
    since: float | None = None  # when the wait for the next answer began
    way: bool = False  # the station had an address for it when last asked
    asking: bool = False
    next_ask: float = 0.0
    flown_at: float | None = None  # when it was last known to be flown
    told_at: float = 0.0  # when «flown» was last said, a restart in flight included
    pilot_at: float | None = None  # when its pilot was last heard (or the drone known to be armed)
    times: int = 0  # logins in a row that heard «flown»
    mute: int = 0  # answers in a row without a word, from our firmware
    nobody_at: float | None = None  # when it last said clearly that nobody flies it, and nothing else since
    guess: bool = False  # «flown» only because the camera has just started: nobody is named, nothing is steered
    young_until: float = 0.0  # ... and «nobody» is no word before this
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

    def nobody_since(self, device, moment) -> bool:
        """The camera itself has said after ``moment`` that nobody flies it, and that still holds; asks nothing."""
        with self._lock:
            c = self._cameras.get(device)
            return bool(c and c.nobody_at is not None and c.nobody_at > moment and time.monotonic() < c.until)

    def unclear(self, device) -> bool:
        """«Flown» stood on nothing but the camera's fresh start, be its time over or not: no clear answer has come since.
        Asks nothing."""
        with self._lock:
            c = self._cameras.get(device)
            return bool(c and c.guess)

    def stale(self, device) -> bool:
        """«Flown» was last said longer ago than a camera without notes may be left; asks nothing."""
        with self._lock:
            c = self._cameras.get(device)
            return bool(c and c.flown and time.monotonic() - c.told_at >= FLOWN_S[0])

    def ask_again(self, device) -> bool:
        """A person wants in: an old «flown» is asked again now, though it still holds for everybody else until the
        answer. → a question is out (its end is told by whoever makes the login)."""
        now = time.monotonic()
        try:
            host = self._way(device)
        except Exception:  # noqa: BLE001 - no address now
            host = ""
        with self._lock:
            c = self._cameras.get(device)
            held = bool(c and now < c.until)
            if held:
                if not c.flown or now - c.told_at < FLOWN_S[0]:
                    return False
                if c.asking or not host:
                    return c.asking
                c.asking = True
        if not held:
            return self.word(device) is None
        self._ask(device, host)
        return True

    def asking(self, device) -> bool:
        """The question is out and its answer is waited for; asks nothing."""
        now = time.monotonic()
        with self._lock:
            c = self._cameras.get(device)
            return bool(c and now >= c.until and c.since is not None and now - c.since < WAIT_S)

    def heard(self, device, flown, up=None, text="", at=None, soon=False, unsure=None, guess=False):
        """The answer (``judge``); ``at``: when it was true, for one that came without a login; ``soon``: a camera that
        cannot say now may say so soon (``may_say_soon``); ``unsure``: flown only as far as is known, by a pilot silent for
        this many seconds (0: not known how long); ``guess``: flown only because the camera has just
        started. → flown, or not any more: FLIGHT_S after he was last heard."""
        now = time.monotonic()
        with self._lock:
            c = self._cameras.setdefault(device, _Camera())
            asked = at is None
            if asked:
                c.asking = False
            at = now if at is None else at
            if guess:  # nobody was heard
                c.young_until = at + BACK_S - (up or 0)
            elif flown and unsure is None:
                c.pilot_at = at
            elif flown:
                c.pilot_at = at - unsure if unsure or c.pilot_at is None else c.pilot_at
                flown = now < c.pilot_at + FLIGHT_S
            else:
                c.pilot_at = None
            c.mute = c.mute + 1 if flown is None and soon else 0
            restarted = (
                not flown
                and up is not None
                and up < BACK_S
                and c.flown_at is not None
                and c.flown_at < now - up
                and now - c.flown_at < FLIGHT_S
            )
            if restarted:
                c.young_until = max(c.young_until, now + BACK_S - up)
            c.guess = bool(guess or (not flown and up is not None and now < c.young_until))
            if c.guess and not flown:
                c.flown, c.until, c.told_at = True, c.young_until, at
            elif guess:
                c.flown, c.until, c.told_at = True, at + FLOWN_S[0], at
            elif flown:
                again = c.flown and now - c.until < FLOWN_S[0]
                c.times = (c.times if again else 0) + asked
                hold = FLOWN_S[min(max(c.times, 1), len(FLOWN_S)) - 1]
                c.flown, c.until, c.flown_at, c.told_at = True, at + hold, at, at
                if unsure is not None:
                    c.until = min(c.until, c.pilot_at + FLIGHT_S)
                c.text, c.text_at = text, at
            else:
                hold = FREE_S if flown is not None else SILENT_S if 0 < c.mute < SILENT_TIMES else MUTE_S
                c.flown, c.until, c.flown_at, c.times = False, at + hold, None, 0
            c.nobody_at = at if flown is False and not c.flown else None
            c.since = None
            return flown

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
