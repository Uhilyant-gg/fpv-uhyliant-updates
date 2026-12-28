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
1. which channel of the radio a stick drives is seen in the frames sent here (our script names the sticks before mixes,
   reverse and trims): that stick moved alone and one channel moved with it;
2. the answer is one of the frames sent in the second before it came (rc_readback's match), and in it that stick stood
   clearly away from the other three, which were still: the place of its value is the axis it moves.
Two such answers with none between them that fits nothing are a verdict: one chance match says nothing. The stick seen on its own axis takes it back.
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
NEW_S = 0.25  # an answer this much later than the last one is a new one
SURE_S = 3.0  # the verdict needs a second answer this much later, all between them fitting too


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
        self._drives: dict[int, int] = {}  # stick → the radio's channel it was seen to drive
        self._found: dict[str, int] = {}  # stick → the wrong place it was last seen in
        self._since = None  # when the first answer that said so came
        self._answer_at = None  # when the last answer judged came

    def note(self, now: float, trail, frames, read, came, axes: dict[int, str], protocol: str = "") -> bool:
        """One look (twice a second). ``trail``: [(age s, four sticks)], ``frames``: [(when, channels)] sent, ``read``: the
        controller's channels that came at ``came``. True = the verdict changed."""
        sticks = [(now - a, s) for a, s in trail or [] if s and len(s) == len(STICKS)]
        moved = lone_stick(_between(sticks, now - LAG_S, now))
        if moved is not None:
            channel = driven_channel([f for t, f in frames if now - LAG_S + EDGE_S <= t <= now])
            if channel is None:
                self._drives.pop(moved, None)
            else:
                self._drives[moved] = channel
        if not axes or not read or len(read) < PLACES or not isinstance(came, (int, float)):
            return False
        if self._answer_at is not None and came - self._answer_at < NEW_S:
            return False  # the same answer again
        self._answer_at = came
        sent = [f for t, f in frames if came - LAG_S <= t <= came]
        if not any(channels_match(f, read, protocol) for f in sent):
            # A late or a foreign answer. Among such ones some fit by chance: what they said counts for nothing.
            if not self.wrong:
                self._found, self._since = {}, None
            return False
        near = _between(sticks, came - LAG_S - EDGE_S, came)
        if not near:
            return False
        spans = _spans(near)
        changed = False
        for index, channel in self._drives.items():
            if all(s <= STICK_STILL for i, s in enumerate(spans) if i != index):
                place = place_of(channel, sent, read, protocol)
                changed = (place is not None and self._judge(STICKS[index], place, axes, came)) or changed
        return changed

    def _judge(self, stick, place, axes, came) -> bool:
        before = dict(self.wrong)
        axis = axes.get(place, "")
        if axis == stick or (not axis and stick not in axes.values()):
            # Its own axis; or one of ArduPilot's three whose places are not known, on a channel that is not the yaw.
            for name in [n for n, p in self._found.items() if n == stick or p == place]:
                del self._found[name]  # nobody else moves this axis then: the order was put right
            self.wrong = {n: a for n, a in self.wrong.items() if n in self._found}
            if not self._found:
                self._since = None
        else:
            for name in [n for n, p in self._found.items() if p == place and n != stick]:
                del self._found[name]
            self._found[stick] = place
            self._since = came if self._since is None else self._since
            if self.wrong or came - self._since >= SURE_S:
                self.wrong = {n: axes.get(p, "") for n, p in self._found.items()}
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
            "key": "sticks",
            "level": "bad",
            "text": "Стіки пульта: " + words,
            "brief": words,
            "todo": "Не злітайте. Виправте порядок каналів на пульті або в польотнику (Betaflight / INAV: «Receiver» → "
            "«Channel Map»; ArduPilot: параметри RCMAP) і знову порухайте стіки по одному.",
            "mayFly": True,
        }
