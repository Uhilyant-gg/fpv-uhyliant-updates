"""Does the flight controller really take the channels the station sends over IP? (its own RC read-back)

The station compares what it sent with the channels the flight controller reports (MSP_RC / MAVLink RC_CHANNELS).
2.1.12 on the owner's drone (CRSF on ttyS2, Betaflight) said «⚠ польотник не бере канали» while the throttle moved
the controller's channel: the plain «channel i = channel i, ±15 µs, right now» check was wrong three ways:

* order: the station sends the radio's channels as they are (the owner's TX16S: 1 = рискання, 2 = тангаж,
  3 = газ, 4 = крен), the flight controller reports them after its channel map (Betaflight / INAV `map`, ArduPilot
  RCMAP) in its own order (AETR). The four sticks are matched by value in any order; AUX channels keep their place
  (a map moving AUX channels is not a thing pilots do);
* CRSF: the agent sends 11-bit values kept to 172…1811, so the controller reads 988…2012 µs, ≈1 µs off;
* time: the read-back is a poll that comes up to a second late; a moving stick never matched «right now».

So a read-back is compared with every frame sent in the second before it, and the verdict needs clear evidence:
taken = the read-back matched while a stick moved (or matched for SURE_S); not taken = no match at all for
FAIL_S while the station kept sending. Until then: unknown (no line).

Only an ANSWER is evidence, once, against the frames sent in the second before it came (trial 2.1.54-rc1): the
telemetry keeps the last channels for 8 s, so in a cut they were compared with ever newer frames and an obeying drone
was called deaf. Answers that stop say nothing; a run of wrong ones is broken by a gap (ANSWER_GAP_S).
"""

from __future__ import annotations

import itertools
from collections import deque

COMPARED = 8  # the sticks and AUX 1…4: what every flight controller reports and maps
STICKS = 4
TOLERANCE_US = 15
CRSF_MIN, CRSF_MAX = 172, 1811
WINDOW_S = 1.0  # a read-back is compared with what was sent this long before it (the FC's poll + the link)
MOVE_US = 60  # a channel moved this much between two matched read-backs: proof it is followed
SURE_S = 2.0  # matched this long with the sticks still: taken
FAIL_S = 4.0  # not one match for this long while sending: not taken
KEEP_S = 2.5  # the frames remembered: WINDOW_S for the verdict here, the rest for stick_axes
ANSWER_GAP_S = 5.0  # wrong answers further apart than this are no run (MSP's slowest round is 3.5 s): a cut was between
LOST_MATCH_S = 1.0  # no match this long: the matched state to move from is forgotten


def fc_sees(us, protocol: str = "") -> int:
    """The µs the flight controller reads for what the station sent: CRSF goes as 11 bits kept to 172…1811
    (the agent's crsf_value), read back as Betaflight's 0.62477 · value + 881."""
    us = int(round(us))
    if str(protocol).upper() != "CRSF":
        return us
    d = (us - 1500) * 8
    value = 992 + (d + 2) // 5 if d >= 0 else 992 - (-d + 2) // 5
    value = max(CRSF_MIN, min(CRSF_MAX, value))
    return int(round(0.62477120195241 * value + 881))


def channels_match(sent, read, protocol: str = "") -> bool | None:
    """Do these read-back channels come from this sent frame? Sticks in any order, AUX in place. None: nothing to
    compare."""
    if not sent or not read:
        return None
    n = min(len(sent), len(read), COMPARED)
    expect = [fc_sees(v, protocol) for v in sent[:n]]
    got = [int(v) for v in read[:n]]
    if any(abs(expect[i] - got[i]) > TOLERANCE_US for i in range(STICKS, n)):
        return False
    sticks = min(n, STICKS)
    return any(
        all(abs(expect[order[i]] - got[i]) <= TOLERANCE_US for i in range(sticks))
        for order in itertools.permutations(range(sticks))
    )


def _moved(a, b) -> bool:
    n = min(len(a), len(b), COMPARED)
    return any(abs(int(a[i]) - int(b[i])) >= MOVE_US for i in range(n))


class TakesJudge:
    """The verdict over time: True taken, False not taken, None cannot tell yet."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.verdict = None
        self._sent = deque()  # (time, channels)
        self._matched = None  # (time, the sent frame it matched) since the last proof
        self._last_match = None
        self._miss_since = None
        self._miss_from_start = False  # the run is counted from the first frame sent, not from an answer
        self._miss_last = None  # when the newest wrong answer came
        self._sent_since = None  # sending without a break since
        self._answer = None  # when the last answer judged came
        self._answer_hit = False  # and it matched

    def note_sent(self, now: float, channels) -> None:
        if not self._sent or now - self._sent[-1][0] > WINDOW_S:
            self._sent_since = now
        self._sent.append((now, list(channels)))
        while self._sent and now - self._sent[0][0] > KEEP_S:
            self._sent.popleft()

    def frames(self) -> list:
        """[(when, channels)] sent in the last KEEP_S seconds (stick_axes looks at them)."""
        return list(self._sent)

    def note_read(self, now: float, read, protocol: str = "", came=None) -> bool | None:
        """One look at the flight controller's channels, which came at ``came`` (not known: now); returns the verdict."""
        if not read:
            return self.verdict
        came = now if came is None else min(came, now)
        old = came == self._answer
        if old and not self._answer_hit:
            return self._not_taken(now)  # the same wrong answer again: only the time goes on
        # An answer looked at again may still prove «taken» (it matches what is sent now), never the opposite.
        end = now if old else came
        recent = [c for t, c in self._sent if end - WINDOW_S <= t <= end]
        if not recent or now - end > KEEP_S - WINDOW_S:
            return self.verdict  # nothing sent then, or those frames are no longer all here: no evidence either way
        hit = next((c for c in reversed(recent) if channels_match(c, read, protocol)), None)
        if hit is None:
            if not old:
                self._answer, self._answer_hit = came, False
                self._wrong(came)
            return self._not_taken(now)
        self._answer, self._answer_hit = came, True
        self._miss_since = None
        self._last_match = now
        if self._matched is None:
            self._matched = (now, hit)
        elif _moved(hit, self._matched[1]) or now - self._matched[0] >= SURE_S:
            self.verdict = True
        return self.verdict

    def _wrong(self, came) -> None:
        """A new answer that matches nothing sent in the second before it."""
        if self._miss_since is None or came - self._miss_last > ANSWER_GAP_S:
            since = self._sent_since
            # Never matched since the sending began, a moment ago: wrong from the first frame on.
            self._miss_from_start = (
                self._last_match is None and self._miss_since is None and came - since <= ANSWER_GAP_S
            )
            self._miss_since = since if self._miss_from_start else came
        self._miss_last = came
        if self._last_match is None or came - self._last_match >= LOST_MATCH_S:
            self._matched = None

    def _not_taken(self, now) -> bool | None:
        """FAIL_S of wrong answers: the newest one well after the run began (one lone answer before a cut is no run)."""
        if self._miss_since is not None and now - self._miss_since >= FAIL_S:
            if self._miss_last - self._miss_since >= (WINDOW_S if self._miss_from_start else FAIL_S - WINDOW_S):
                self.verdict = False
        return self.verdict
