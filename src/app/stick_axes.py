"""Does each stick move the axis it is named after? (radio audit 2026-12-28, fault 1)

``rc_readback`` takes the four sticks in ANY order: a radio whose channel order is not the flight controller's flew with
crossed axes while every line was green. Here one stick at a time is looked for among the channels the controller
itself reports. A warning only: nothing here switches, delays or changes the controls.

What the controller's channels mean:
* Betaflight / INAV (MSP_RC): always roll, pitch, yaw, throttle, after its own channel map;
* ArduPilot (RC_CHANNELS): the radio's own order; RCMAP_YAW says which one is the yaw. The other RCMAP_* are not asked by the
  camera's agent, so only the yaw is judged there;
* anything else: not known, nothing is said.

The controller's answer is new only every 3.5 s over MSP (msp_runtime.POLL_LIVE), so each NEW answer is judged by itself:
1. in the second before it came one stick moved alone (our script names the sticks before mixes, reverse and trims) and one
   channel of the frames sent moved with it: that is the channel this stick drives;
2. the answer is one of those frames (rc_readback's match), and in it that channel stood clearly away from the other
   three: the place of its value is the axis the stick moves.
Two such answers about one stick, between which the controller's channel moved and none between them that fits nothing, are a
verdict: one chance match says nothing. The stick seen on its own axis takes it back.
"""

from __future__ import annotations

from rc_readback import TOLERANCE_US, channels_match, fc_sees
from stick_order import STICKS  # the script's order: крен, тангаж, газ, рискання

MSP_AXES = {0: "крен", 1: "тангаж", 2: "рискання", 3: "газ"}
MSP_VARIANTS = ("BTFL", "INAV")
PLACES = 4  # the channels the sticks are matched in (rc_readback)
LAG_S = 1.0  # the answer shows a frame sent at most this long before it came (rc_readback.WINDOW_S)
EDGE_S = 0.15  # the sticks are read and the frames sent at slightly different moments
STICK_MOVED = 0.3  # of the stick's whole travel of 2
STICK_STILL = 0.1
MOVED_US = 45  # small travel (rates, limits) still counts
MIXED = 0.34  # a second channel moving this much of the first: a mix, whose channel it is is not known
APART_US = 60  # the stick's value is this far from the other three: no doubt which one it is
US_PER_STICK = 900  # a stick moves its channel at most this much per unit (150 % travel is 768): more is not its doing
FOLLOWS = 0.8  # how closely the channel goes with the stick (1 = exactly)
NEW_S = 0.25  # an answer this much later than the last one is a new one
SURE_S = 3.0  # the verdict needs a second answer about the same stick this much later, all between them fitting too …
FORGET_S = 60.0  # … and not later than this


def axes_of(telemetry) -> dict[int, str]:
    """Read-back channel (0-based) → the axis it moves, as far as this controller says; {} = not known."""
    telemetry = telemetry if isinstance(telemetry, dict) else {}
    link = telemetry.get("link")
    if isinstance(link, dict) and link.get("protocol") == "MSP":
        return dict(MSP_AXES) if link.get("fcVariant") in MSP_VARIANTS else {}
    yaw = telemetry.get("fcYawChannel")
    if isinstance(yaw, int) and not isinstance(yaw, bool) and 0 <= yaw < PLACES:
        return {yaw: "рискання"}
    return {}


def _spans(rows) -> list[float]:
    return [max(column) - min(column) for column in zip(*rows)]


def _between(timed, start, end) -> list:
    """The rows of [(when, row)] in the span, when they cover it without a hole; else []."""
    rows = [(t, row) for t, row in timed if start <= t <= end]
    times = [start, *(t for t, _row in rows), end]
    return [row for _t, row in rows] if all(b - a <= 0.3 for a, b in zip(times, times[1:])) else []


def lone_stick(sticks) -> int | None:
    """Which stick moved in these rows while the other three stood still."""
    spans = _spans(sticks)
    top = max(range(len(spans)), key=spans.__getitem__, default=None)
    if top is None or spans[top] < STICK_MOVED or any(s > STICK_STILL for i, s in enumerate(spans) if i != top):
        return None
    return top


def driven_channel(frames) -> int | None:
    """Which of the first four channels moved in these frames, alone."""
    spans = _spans([row[:PLACES] for row in frames])
    top = max(range(len(spans)), key=spans.__getitem__, default=None)
    if top is None or spans[top] < MOVED_US or any(s > spans[top] * MIXED for i, s in enumerate(spans) if i != top):
        return None
    return top


def follows(stick, channel, sticks, frames) -> bool:
    """Did this channel go with the stick (either way round)? ``sticks`` and ``frames``: [(when, row)]. A switch that
    jumped the throttle's channel while the yaw was moved a little did not."""
    pairs = [(row[stick], min(frames, key=lambda f, t=t: abs(f[0] - t))[1][channel]) for t, row in sticks]
    if len(pairs) < 4:
        return False
    a, b = ([float(v) for v in column] for column in zip(*pairs))
    if max(b) - min(b) > US_PER_STICK * (max(a) - min(a)):
        return False
    a, b = ([v - sum(c) / len(c) for v in c] for c in (a, b))
    size = (sum(v * v for v in a) * sum(v * v for v in b)) ** 0.5
    return size > 0 and abs(sum(x * y for x, y in zip(a, b))) / size >= FOLLOWS


def place_of(channel, frames, read, protocol) -> int | None:
    """Where the value of this radio channel stands in the controller's answer; None = no frame fits, or in doubt."""
    places = set()
    for frame in frames:
        if not channels_match(frame, read, protocol):
            continue
        value = frame[channel]
        if any(abs(value - other) < APART_US for i, other in enumerate(frame[:PLACES]) if i != channel):
            return None
        seen = fc_sees(value, protocol)
        places.update(i for i in range(PLACES) if abs(int(read[i]) - seen) <= TOLERANCE_US)
    return places.pop() if len(places) == 1 else None


class StickAxes:
    """The verdict over time. ``wrong``: stick → the axis it moves instead ("" = not its own axis, whose is not known)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.wrong: dict[str, str] = {}
        # stick → (the wrong place, when first seen there, its value then, has the controller's channel moved since)
        self._found: dict[str, tuple[int, float, int, bool]] = {}
        self._answer_at = None  # when the last answer judged came

    def note(self, now: float, trail, frames, read, came, axes: dict[int, str], protocol: str = "") -> bool:
        """One look (twice a second). ``trail``: [(age s, four sticks)], ``frames``: [(when, channels)] sent, ``read``: the
        controller's channels that came at ``came``. True = the verdict changed. Nothing about the radio is remembered
        from one answer to the next: another model may be chosen on it at any moment."""
        if not axes or not read or len(read) < PLACES or not isinstance(came, (int, float)):
            return False
        if self._answer_at is not None and came - self._answer_at < NEW_S:
            return False  # the same answer again
        self._answer_at = came
        timed = [(t, f) for t, f in frames if came - LAG_S <= t <= came]
        sent = [f for _t, f in timed]
        if not any(channels_match(f, read, protocol) for f in sent):
            # A late or a foreign answer. Among such ones some fit by chance: what they said counts for nothing.
            self._found = {n: f for n, f in self._found.items() if n in self.wrong}
            return False
        # A controller that holds its last channels answers too, and one swept stick passes any value: only a channel that
        # moved there since the first proof makes a second one. A stick back in its middle is enough.
        self._found = {
            n: (p, t, v, moved or abs(int(read[p]) - v) > 2 * TOLERANCE_US)
            for n, (p, t, v, moved) in self._found.items()
        }
        sticks = [(now - a, s) for a, s in trail or [] if s and len(s) == len(STICKS)]
        moved = lone_stick(_between(sticks, came - LAG_S - EDGE_S, came))
        channel = driven_channel(sent) if moved is not None else None
        if channel is None or not follows(moved, channel, [s for s in sticks if came - LAG_S <= s[0] <= came], timed):
            return False
        place = place_of(channel, sent, read, protocol)
        return place is not None and self._judge(STICKS[moved], place, int(read[place]), axes, came)

    def _judge(self, stick, place, value, axes, came) -> bool:
        before = dict(self.wrong)
        axis = axes.get(place, "")
        own = axis == stick or (not axis and stick not in axes.values())
        # Its own axis (or one of ArduPilot's three whose places are not known, on a channel that is not the yaw): the
        # order was put right. And whoever was seen in this place before is not there now.
        gone = [n for n, (p, *_rest) in self._found.items() if (own and n == stick) or (p == place and n != stick)]
        for name in gone:
            self._found.pop(name)
            self.wrong.pop(name, None)
        if not own:
            first = self._found.get(stick)
            if first is None or first[0] != place or (stick not in self.wrong and came - first[1] > FORGET_S):
                self._found[stick] = (place, came, value, False)
                self.wrong.pop(stick, None)
            elif came - first[1] >= SURE_S and first[3]:
                self.wrong[stick] = axis
        return self.wrong != before

    def words(self) -> str:
        """«крен і рискання переплутані», «стік «крен» рухає «тангаж»»; "" = nothing wrong known."""
        for stick in STICKS:
            axis = self.wrong.get(stick)
            if axis and self.wrong.get(axis) == stick:
                return f"{stick} і {axis} переплутані"
        for stick in STICKS:
            if self.wrong.get(stick):
                return f"стік «{stick}» рухає «{self.wrong[stick]}»"
        return next((f"стік «{stick}» не рухає свою вісь" for stick in STICKS if stick in self.wrong), "")

    def line(self) -> dict:
        """The line of «Обладнання» and the flight bar (camera_agent.control_off), a warning: ``mayFly``."""
        words = self.words()
        if not words:
            return {}
        return {
            "key": "sticks: " + words,  # another pair is another message (control_notice)
            "level": "bad",
            "text": "Стіки пульта: " + words,
            "brief": words,
            "todo": "Не злітайте. Виправте порядок каналів на пульті або в польотнику (Betaflight / INAV: «Receiver» → "
            "«Channel Map»; ArduPilot: параметри RCMAP) і знову порухайте стіки по одному.",
            "mayFly": True,
        }
