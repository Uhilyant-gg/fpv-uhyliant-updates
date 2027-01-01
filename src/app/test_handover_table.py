"""Who may take the drone: every row of the table in docs/notes/control-fc.md («WHO MAY TAKE THE DRONE»), played from the
controller's own bytes through the real readers and the provider's list of fields to «Прийняти» / «Забрати», and to the
pilot's own frames when his radio comes back."""

import itertools
import re
import struct
import time
from types import SimpleNamespace as N

import arm_block
import camera_agent as ca
import fc_switches
import pytest
from armed_changes import SinceArmed
from fc_switches import msp_arm_named
from mavlink_runtime import MavlinkRuntime, MavlinkWorker
from msp_runtime import MspRuntime
from pymavlink.dialects.v20 import ardupilotmega as mav
from PySide6.QtCore import QObject, Signal
from telemetry_provider import NORMALIZED_FIELDS, MavlinkProvider
from test_arm_after_restart import CONTROLLERS, Radio

ACCEPT, TAKE = ca.ACCEPT_KIND, ca.TAKE_KIND
LOW, UP = 988, 2012


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def answer(raw, provider, aux, kind, throttle=1000, stream="cam", state="failsafe"):
    """The station's word to a pilot whose radio gives ``aux`` from channel 5 on; ``state``: the agent's."""
    telemetry = {**{key: raw.get(key) for key in NORMALIZED_FIELDS}, "provider": provider}
    station = N(
        _device="cam",
        _status={"state": state},
        _fc_link=N(stream_device=stream),
        _actions=N(via="script"),
        _telemetry=N(telemetry=telemetry),
        _arm_apart_at=0.0,  # the switch and the arm state disagree for long: the 1.1 s of _arm_unsettled are over
        _channels_now=lambda: [1500, 1500, throttle, 1500, *aux],
    )
    station._arm_unsettled = lambda t: ca.CameraAgent._arm_unsettled(station, t)
    return ca.CameraAgent._ready_to_steer(station, kind)


class Q(str):
    """An expected answer that is a question: the second press takes the drone (arm_block.Ask)."""


def check(why, expected):
    assert (why == "") if expected == "" else (expected in why), why
    assert isinstance(why, arm_block.Ask) is isinstance(expected, Q), why
    assert "після посадки" not in why and "ніхто не давав" not in why


MODES = Q("там може бути перемикач режимів")
UNKNOWN = Q("там може бути ARM")
NO_CHANNELS = Q("Немає даних польотника про канали дрона")
NOT_TOLD = Q("Немає даних польотника: не видно, чи увімкнені мотори")


# --- Betaflight / INAV --------------------------------------------------------------------------------------------------
ARM, LINK = (0, 0, 32, 48), (0, 0, 0, 0)  # ARM on channel 5; ARM linked to another mode = an empty range
ANGLE, BEEPER = (1, 1, 32, 48), (13, 2, 32, 48)  # channels 6 and 7
WIDE, TOP = (0, 0, 20, 48), (1, 0, 36, 48)  # channel 5: ARM from 1400, ANGLE from 1800 on the same switch
PRE_TOP = (36, 0, 20, 48)  # PREARM in the place of that ARM
OWN = [1500] * 4  # what a Betaflight reads back with no pilot's radio
NO_ANSWER, REFUSED = "no answer", "refused"


def frame(cmd, payload, sign=b">"):
    check_sum = len(payload) ^ cmd
    for byte in payload:
        check_sum ^= byte
    return b"$M" + sign + bytes([len(payload), cmd]) + payload + bytes([check_sum])


def msp(ranges, armed, aux, clock, variant=b"BTFL"):
    reader = MspRuntime(clock=lambda: clock[0])
    reader.feed(frame(2, variant))
    if ranges == REFUSED:
        reader.feed(frame(34, b"", b"!"))
    elif ranges != NO_ANSWER:
        reader.feed(frame(34, b"".join(bytes(r) for r in ranges).ljust(80, b"\0")))
    if armed is not None:
        reader.feed(frame(101, struct.pack("<HHHIB", 250, 0, 1, int(armed), 0) + b"\0" * 5))
    reader.feed(frame(105, struct.pack("<8H", 1500, 1500, 1500, 1000, *aux)))
    return reader.telemetry


NOT_OWN = "не має власного тумблера"
MSP_ROWS = [
    # motors off: only ARM counts, when the list names it
    ("ground, named", [ARM, ANGLE], False, OWN, [LOW, UP, LOW, LOW], ""),
    ("ground, named, ARM up", [ARM, ANGLE], False, OWN, [UP, LOW, LOW, LOW], "вимкніть його"),
    ("ground, named, the last pilot's ARM kept", [ARM, ANGLE], False, [UP, *OWN[1:]], [UP, *OWN[1:]], "вимкніть його"),
    ("ground, linked to ANGLE", [LINK, ANGLE], False, OWN, [1500, UP, 1500, 1500], NOT_OWN),
    ("ground, linked, low is not off", [LINK, ANGLE], False, OWN, [1500, LOW, 1500, 1500], NOT_OWN),
    ("ground, linked, as the drone", [LINK, ANGLE], False, OWN, OWN, ""),
    ("ground, linked to BEEPER", [LINK, BEEPER], False, OWN, [1500, 1500, UP, 1500], "канал 7"),
    ("ground, a switch and a link", [ARM, LINK, ANGLE], False, OWN, [LOW, UP, 1500, 1500], "канал 6"),
    ("ground, a switch and a link, as the drone", [ARM, LINK, ANGLE], False, OWN, [LOW, 1500, 1500, 1500], ""),
    ("ground, no ARM at all", [ANGLE], False, OWN, [1500, UP, 1500, 1500], NOT_OWN),
    ("ground, nothing set", [], False, OWN, [UP, 1500, 1500, 1500], NOT_OWN),
    ("ground, list refused", REFUSED, False, OWN, [UP, 1500, 1500, 1500], "не каже"),
    ("ground, list not here yet", NO_ANSWER, False, OWN, [UP, 1500, 1500, 1500], "ще читає"),
    # motors on: ARM up, every mode as the drone's
    ("air, named", [ARM, ANGLE], True, [UP, UP, 1500, 1500], [UP, UP, LOW, LOW], ""),
    ("air, named, ARM low", [ARM, ANGLE], True, [UP, UP, 1500, 1500], [LOW, UP, LOW, LOW], "увімкніть"),
    ("air, named, mode apart", [ARM, ANGLE], True, [UP, UP, 1500, 1500], [UP, LOW, LOW, LOW], "канал 6"),
    ("air, failsafe reads ARM low", [ARM, ANGLE], True, [LOW, UP, 1500, 1500], [LOW, UP, LOW, LOW], "увімкніть"),
    ("air, failsafe, ARM up", [ARM, ANGLE], True, [LOW, UP, 1500, 1500], [UP, UP, LOW, LOW], ""),
    ("air, a mode on the ARM switch", [WIDE, TOP], True, [UP, *OWN[1:]], [1500, *OWN[1:]], "канал 5"),
    ("air, a mode on the ARM switch, as the drone", [WIDE, TOP], True, [UP, *OWN[1:]], [UP, *OWN[1:]], ""),
    ("air, the same, failsafe reads ARM low", [WIDE, TOP], True, [LOW, *OWN[1:]], [UP, *OWN[1:]], ""),
    ("ground, a mode on the ARM switch", [WIDE, TOP], False, [UP, *OWN[1:]], [LOW, *OWN[1:]], ""),
    (
        "air, a mode on the PREARM switch",
        [PRE_TOP, TOP, (0, 1, 32, 48)],
        True,
        [UP, UP, 0, 0],
        [1500, UP, 0, 0],
        "канал 5",
    ),
    ("air, linked to BEEPER", [LINK, BEEPER], True, [1500, 1500, UP, 1500], [1500, 1500, LOW, 1500], "канал 7"),
    ("air, linked, as the drone", [LINK, BEEPER], True, [1500, 1500, UP, 1500], [1500, 1500, UP, 1500], ""),
    ("air, list refused", REFUSED, True, [UP, LOW, LOW, LOW], [LOW, LOW, LOW, LOW], "канал 5"),
    ("air, list not here yet", NO_ANSWER, True, [UP, LOW, LOW, LOW], [LOW, LOW, LOW, LOW], UNKNOWN),
    ("air, list not here yet, as the drone", NO_ANSWER, True, [UP, LOW, LOW, LOW], [UP, LOW, LOW, LOW], UNKNOWN),
    (
        "air, list not here yet, an unused AUX in the middle",
        NO_ANSWER,
        True,
        [LOW, 1500, LOW, LOW],
        [LOW, 1500, LOW, LOW],
        UNKNOWN,
    ),
    ("air, list not here yet, failsafe reads all low", NO_ANSWER, True, [LOW] * 4, [LOW] * 4, UNKNOWN),
    ("air, the same, ARM up", NO_ANSWER, True, [LOW] * 4, [UP, LOW, LOW, LOW], UNKNOWN),
    ("not known, list not here yet, all low", NO_ANSWER, None, [LOW] * 4, [LOW] * 4, UNKNOWN),
    ("air, list refused, all low", REFUSED, True, [LOW] * 4, [LOW] * 4, UNKNOWN),  # no name will ever come
    ("not known, ARM low", [ARM, ANGLE], None, [LOW, LOW, 1500, 1500], [LOW, LOW, LOW, LOW], NOT_TOLD),
]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("ranges, armed, read, mine, expected", [r[1:] for r in MSP_ROWS], ids=[r[0] for r in MSP_ROWS])
def test_betaflight(clock, ranges, armed, read, mine, expected, kind):
    check(answer(msp(ranges, armed, read, clock), "MSP", mine, kind), expected)


def test_inav_has_no_links(clock):
    read = msp([ARM, LINK, ANGLE], False, OWN, clock, variant=b"INAV")
    check(answer(read, "MSP", [LOW, UP, LOW, LOW], ACCEPT), "")
    check(answer(msp([ANGLE], False, OWN, clock, variant=b"INAV"), "MSP", [1500, UP, 1500, 1500], ACCEPT), NOT_OWN)


@pytest.mark.parametrize(
    "ranges, variant, named",
    [
        ([ARM, ANGLE, LINK, LINK], "BTFL", True),  # empty slots after the used ones are unused
        ([ARM, LINK, ANGLE], "BTFL", False),
        ([ARM, LINK, ANGLE], "", False),  # who answers is not known yet
        ([ARM, LINK, ANGLE], "INAV", True),
        ([(0, 0, 0, 48), ANGLE], "BTFL", False),  # on at every place of the switch
        ([], "INAV", False),
    ],
)
def test_the_ranges_name_arm(ranges, variant, named):
    assert msp_arm_named(b"".join(bytes(r) for r in ranges), variant) is named


# --- ArduPilot / PX4 ----------------------------------------------------------------------------------------------------
OFF, ON = "motors off", "motors on"
RAISE = "увімкніть ARM"  # on an armed ArduPilot a raised ARM does nothing, a low one stops the motors


def mavlink(story, clock, options=16, arm=5, autopilot=3, more=None, receiver=True, mode=b"FLTMODE_CH"):
    """``story``: (seconds after the one before, OFF / ON = a heartbeat, a list = the AUX channels, None = only time)."""
    worker, sender, reader = MavlinkWorker("udpin:127.0.0.1:0", 115200), mav.MAVLink(None, 1, 1), mav.MAVLink(None)

    def feed(message):
        for parsed in reader.parse_buffer(message.pack(sender)) or []:
            worker._handle(parsed)

    def beat(armed):
        feed(sender.heartbeat_encode(2, autopilot, 128 if armed else 0, 0, 3))

    def names():
        for n in range(1, options + 1):
            feed(sender.param_value_encode(b"RC%d_OPTION" % n, float({arm: 153, **(more or {})}.get(n, 0)), 9, 1, 1))
        if options == 16 and mode:
            feed(sender.param_value_encode(mode, 6.0, 9, 1, 1))

    named = False
    for wait, what in story:
        clock[0] += wait
        if what == "other drone":
            worker.forget_controller()
            named = False
        elif what in (OFF, ON):
            beat(what == ON)
            if not named and options:
                names()
                named = True
        elif what is not None:
            channels = [1500, 1500, 1000, 1500, *what]
            count = len(channels) if receiver else 0  # ArduPilot counts only what its receiver gave
            feed(sender.rc_channels_encode(0, count, *channels, *[0] * (18 - len(channels)), 255))
    return worker._snapshot()


A_LOW, A_UP, ZERO = [LOW, UP, LOW, LOW], [UP, UP, LOW, LOW], [0, 0, 0, 0]
BY_STICK = [(1, A_LOW), (0.5, OFF), (0.5, A_LOW), (0.5, ON), (0.2, A_LOW), (0.8, ON), (0.2, A_LOW)]
BY_SWITCH = [(1, A_LOW), (0.5, OFF), (0.3, A_UP), (0.5, ON), (0.2, A_UP), (0.8, ON), (0.2, A_UP)]
# name, story, options of mavlink(), the answer to ARM low, the answer to ARM up (the modes as the drone's)
MAV_ROWS = [
    ("ground, named", [(1, OFF), (0.2, A_LOW)], {}, "", "вимкніть його"),
    ("ground, no radio, zeros", [(1, OFF), (0.2, ZERO)], {}, "", "вимкніть його"),
    ("ground, all read, no ARM switch", [(1, OFF), (0.2, ZERO)], {"arm": None}, "", ""),
    ("ground, options still coming", [(1, OFF), (0.2, ZERO)], {"options": 3}, "ще читає", "ще читає"),
    ("ground, PX4 shows no channels", [(1, OFF)], {"options": 0, "autopilot": 12}, "не каже", "не каже"),
    ("air, by the switch", BY_SWITCH, {}, "увімкніть", ""),
    ("air, by the switch, then low", [*BY_SWITCH, (0.2, A_LOW), (0.6, ON), (0.2, A_LOW)], {}, RAISE, ""),
    ("air, by the switch, then zeros", [*BY_SWITCH, (0.2, ZERO), (0.6, ON), (0.2, ZERO)], {}, RAISE, ""),
    ("air, by the stick", BY_STICK, {}, "", "вимкніть його"),
    ("air, by the stick, then zeros", [*BY_STICK, (0.2, ZERO)], {}, "", "вимкніть його"),
    ("air, joined later", BY_STICK[3:], {}, RAISE, ""),
    ("air, joined later, ARM up", BY_SWITCH[3:], {}, "увімкніть", ""),
    ("air, no channels before the start", [(1, OFF), (0.5, ON), (0.2, A_LOW)], {}, RAISE, ""),
    ("air, a gap before the start", [(1, A_LOW), (3, OFF), (0.5, ON), (0.2, A_LOW)], {}, RAISE, ""),
    ("air, a gap in the channels", [*BY_STICK, (1, ON), (1, ON), (0.6, A_LOW)], {}, RAISE, ""),
    ("air, the channels are old", [*BY_STICK, (1, ON), (1, ON), (0.6, ON)], {}, RAISE, ""),
    ("air, no channels since the start", BY_STICK[:4], {}, RAISE, ""),
    ("another drone, its own start not seen", [*BY_STICK, (0.1, "other drone"), *BY_STICK[3:]], {}, RAISE, ""),
    ("air, options still coming, ARM read up", BY_SWITCH, {"options": 3}, "у дрона 2012, у вас 988", ""),
    ("air, options still coming, by the stick", BY_STICK, {"options": 3}, "", "(канал 5): у дрона 988"),
    ("air, options still coming, joined later", BY_STICK[3:], {"options": 3}, UNKNOWN, UNKNOWN),
    ("air, options still coming, zeros", [(1, ON), (0.2, ZERO)], {"options": 3}, UNKNOWN, UNKNOWN),
    ("air, options still coming, ARM came", BY_SWITCH, {"options": 5}, "увімкніть ARM", ""),
    ("not known, options still coming, ARM read up", [(1, ON), (3, A_UP)], {"options": 3}, "канал 5", UNKNOWN),
    ("not known, options still coming, ARM read low", [(1, ON), (3, A_LOW)], {"options": 3}, UNKNOWN, UNKNOWN),
    ("not known, ARM read up", [(1, OFF), (0.2, A_UP), (1.6, A_UP)], {}, "увімкніть", "Зачекайте"),
    ("not known, first word, ARM read up", [(0.2, A_UP)], {"options": 0}, "канал 5", ""),
    ("arm state not known", [(1, ON), (3, A_LOW)], {}, NOT_TOLD, NOT_TOLD),
]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("story, more, low, up", [r[1:] for r in MAV_ROWS], ids=[r[0] for r in MAV_ROWS])
def test_ardupilot(clock, story, more, low, up, kind):
    read = mavlink(story, clock, **more)
    check(answer(read, "MAVLink", A_LOW, kind), low)
    check(answer(read, "MAVLink", A_UP, kind), up)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "story, low",
    [
        ([(1, ON), (0.2, [LOW] * 4)], UNKNOWN),  # joined later: why ARM reads low was not seen
        ([(1, OFF), (0.3, [UP, LOW, LOW, LOW]), (0.5, ON), (0.2, [LOW] * 4)], UNKNOWN),  # a receiver's own low value
        ([(1, ON), (3, [LOW] * 4)], UNKNOWN),  # the arm state is gone
        ([(1, [LOW] * 4), (0.5, OFF), (0.5, [LOW] * 4), (0.5, ON), (0.2, [LOW] * 4)], ""),  # by the stick, seen
    ],
)
def test_no_name_yet_and_no_switch_up_is_an_arm_read_low(clock, story, low, kind):
    """Whichever AUX is ARM, it reads low: the row «anything else» of the named one, until the names are here."""
    drone = mavlink(story, clock, options=3)
    check(answer(drone, "MAVLink", [LOW] * 4, kind), low)
    check(answer(drone, "MAVLink", [UP, LOW, LOW, LOW], kind), low or "(канал 5): у дрона 988")


NO_RECEIVER_ROWS = [  # the same answers as with a receiver: the values are in the message, only their count is 0
    ("ground, named", [(1, OFF), (0.2, A_LOW)], {}, "", "вимкніть його"),
    ("air, by the switch", BY_SWITCH, {}, "увімкніть", ""),
    ("air, by the switch, then low", [*BY_SWITCH, (0.2, A_LOW), (0.6, ON), (0.2, A_LOW)], {}, RAISE, ""),
    ("air, by the stick", [(1, OFF), *BY_STICK], {}, "", "вимкніть його"),
    ("air, joined later", BY_STICK[3:], {}, RAISE, ""),
    ("air, options still coming", [(1, OFF), *BY_SWITCH], {"options": 3}, "у дрона 2012, у вас 988", ""),
    ("not known, ARM read low", [(1, ON), (3, A_LOW)], {}, NOT_TOLD, NOT_TOLD),
    ("air, PX4 counts its channels itself", BY_SWITCH, {"options": 0, "autopilot": 12}, NO_CHANNELS, NO_CHANNELS),
]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "story, more, low, up", [r[1:] for r in NO_RECEIVER_ROWS], ids=[r[0] for r in NO_RECEIVER_ROWS]
)
def test_an_ardupilot_without_a_receiver(clock, story, more, low, up, kind):
    read = mavlink(story, clock, receiver=False, **more)
    check(answer(read, "MAVLink", A_LOW, kind), low)
    check(answer(read, "MAVLink", A_UP, kind), up)


def given(aux):
    """Armed by the switch, only some AUX ever given to the drone (0 = never)."""
    return [(1, OFF), (0.3, [LOW, *aux[1:]]), (0.3, aux), (0.5, ON), (0.2, aux), (0.8, ON), (0.2, aux)]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("receiver", [True, False])
@pytest.mark.parametrize(
    "aux, more, mine, expected",
    [
        (
            [UP, 0, 0, 0],
            {},
            A_UP,
            Q("«режими польоту» (канал 6): станція не знає, який режим зараз. Дрон увімкне режим №6 із 6"),
        ),  # the mode channel was never given
        ([UP, 0, 0, 0], {}, [UP, LOW, LOW, LOW], Q("режим №1 із 6")),
        (
            [UP, UP, 0, 0],
            {"more": {8: 4}},
            [UP, UP, LOW, UP],
            "«RTL» (канал 8) спрацює, щойно ви візьмете дрон: опустіть",
        ),
        ([UP, UP, 0, 0], {"more": {8: 4}}, A_UP, ""),  # a low RTL acts only in RTL itself
        ([UP, UP, 0, 0], {}, A_UP, ""),  # nothing stands on the channels that were not given
        ([UP, 0, UP, 0], {}, [UP, UP, UP, LOW], Q("канал 6")),  # a hole in the middle
        ([UP, 0, 0, 0], {}, A_LOW, "увімкніть"),
    ],
)
def test_a_channel_never_given_to_the_drone_still_counts(clock, aux, more, mine, expected, receiver, kind):
    check(answer(mavlink(given(aux), clock, receiver=receiver, **more), "MAVLink", mine, kind), expected)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("receiver", [True, False])
@pytest.mark.parametrize(
    "options, aux, mine, expected",
    [
        (7, [UP, UP, 0, 0], [UP, UP, LOW, UP], MODES),  # RTL on channel 8, not read yet: the first frame would start it
        (6, [UP, UP, 0, 0], [UP, UP, LOW, UP], MODES),
        (3, [UP, 0, 0, 0], [UP, UP, LOW, LOW], UNKNOWN),
        (0, [UP, 0, 0, 0], [UP, UP, LOW, UP], UNKNOWN),
        (7, [UP, UP, LOW, 0], [UP, UP, LOW, LOW], Q("для чого канал 8")),  # low is a place too (a flight mode)
        (7, [UP, UP, LOW, 0], [UP, UP, LOW, 0], ""),  # this radio gives none either: nothing changes
        (7, [UP, UP, LOW, LOW], [UP, UP, LOW, LOW], ""),
    ],
)
def test_a_channel_never_given_and_not_named_yet(clock, options, aux, mine, expected, receiver, kind):
    """Second review of PR 1085: a 0 was skipped as «nothing to compare», and the function behind it ran at once."""
    read = mavlink(given(aux), clock, options=options, receiver=receiver, more={8: 4})
    check(answer(read, "MAVLink", mine, kind), expected)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("receiver", [True, False])
def test_the_answer_about_the_mode_channel_was_lost(clock, receiver, kind):
    """Every RCn_OPTION is here, the mode channel is not: any AUX without a name may be it."""
    for aux, mine, expected in (
        ([UP, 0, 0, 0], A_UP, MODES),
        (A_UP, [UP, LOW, LOW, LOW], "канал 6"),
        (A_UP, A_UP, ""),
    ):
        read = mavlink(given(aux), clock, receiver=receiver, mode=None)
        assert read["fcSwitchesKnown"] is False and read["fcArmNamed"] is True
        # fc_link asks again for what did not come
        assert MavlinkRuntime.switches_known.fget(N(_telemetry={**read, "fcFailsafe": "ok"})) is False
        check(answer(read, "MAVLink", mine, kind), expected)
        rover = mavlink(given(aux), clock, receiver=receiver, mode=b"MODE_CH")
        assert MavlinkRuntime.switches_known.fget(N(_telemetry={**rover, "fcFailsafe": "ok"})) is True
        named = "«режими польоту» (канал 6)"
        check(answer(rover, "MAVLink", [UP, LOW, LOW, LOW], kind), Q(named) if 0 in aux else named)
    ground = mavlink([(1, OFF), (0.2, A_LOW)], clock, receiver=receiver, mode=None)
    check(answer(ground, "MAVLink", A_LOW, kind), "")  # a mode does nothing there, and ARM is named
    check(answer(ground, "MAVLink", A_UP, kind), "вимкніть його")


# One AUX, channel 12, in every combination. An entry: what stands there, then by the receiver's channels (none, 8, 16) the
# answers for the drone's value 0, 988, 1500, 2012, each to this radio's low and high: «+» may take, «-» may not.
CHANNEL_12 = {  # the RCn_OPTION read, the functions, the mode channel
    "RTL": (16, {12: 4}, 6),
    "relay": (16, {12: 28}, 6),
    "modes": (16, {}, 12),
    "nothing": (16, {}, 6),
    "not read": (7, {}, 6),
    "no options": (0, {}, 6),
}
ANY = "++++++++"
LOW_ONLY = "+-+-+-+-"  # on the ground a low switch starts nothing, and what the last pilot sent over IP is no switch
AS_READ = "+-+----+"  # … its own receiver's raised one is: the same place
GROUND = {
    "RTL": (LOW_ONLY, LOW_ONLY, AS_READ),
    "relay": (LOW_ONLY, LOW_ONLY, AS_READ),
    "modes": (ANY, ANY, ANY),
    "nothing": (ANY, ANY, ANY),
    "not read": (LOW_ONLY, LOW_ONLY, AS_READ),
    "no options": (LOW_ONLY, LOW_ONLY, AS_READ),
}
# In the air the same for every receiver, and when the last pilot's own channels have ended («ended»): «?» asks.
AIR = {
    "RTL": "+-+----+",
    "relay": "??+----+",  # its first value switches it, whichever way
    "modes": "??+----+",
    "nothing": ANY,
    "not read": "??+----+",
    "no options": "????---?",  # ARM may be one of those read low
}
# Before PR 1085: GROUND the same; in the air no receiver = never, 8 = always (the fault), 16 = a refusal where «?» is now.


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("name", CHANNEL_12)
@pytest.mark.parametrize("received", [0, 8, 16])
@pytest.mark.parametrize("armed, ended", [(False, False), (True, False), (True, True)])
def test_one_switch_in_every_combination(clock, armed, ended, received, name, kind):
    """On the ground nothing is harder than on main; in the air a channel the receiver does not give counts too (third
    review of PR 1085: RTL on channel 12 of a drone with a receiver of 8 started with the first frame), also when it reads 0
    because the last pilot is silent: «Забрати» comes after 20 s, his channels end after 3 (fourth review)."""
    options, more, mode = CHANNEL_12[name]
    arm, answers = UP if armed else LOW, ""
    for value in (0, LOW, 1500, UP):
        drone = Ardu()
        drone.heartbeat(False)
        drone.names({5: 153, **more}, options, mode)
        flown = [1500, 1500, 1000, 1500, arm, *[LOW] * 6, value, *[LOW] * 4]
        drone.channels(flown, received)
        drone.heartbeat(armed)
        if ended:
            drone.channels(flown[:received], received)
        for mine in (LOW, UP):
            why = answer(drone.telemetry(), "MAVLink", [arm, *[LOW] * 6, mine, *[LOW] * 4], kind)
            answers += "?" if isinstance(why, arm_block.Ask) else "-" if why else "+"
    assert answers == (AIR[name] if armed else GROUND[name][(0, 8, 16).index(received)])


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "more, mode, channel, read, mine, words",
    [
        ({12: 4}, 6, 12, 0, UP, "«RTL» (канал 12) спрацює, щойно ви візьмете дрон: опустіть"),
        ({10: 4}, 6, 10, UP, LOW, "«RTL» (канал 10): у дрона 2012"),  # the last pilot holds it up over IP
        ({}, 9, 9, LOW, UP, "«режими польоту» (канал 9)"),
        ({}, 9, 9, UP, UP, ""),
    ],
)
def test_a_switch_beyond_the_receivers_channels(clock, more, mode, channel, read, mine, words, kind):
    drone = Ardu()
    drone.heartbeat(True)
    drone.names({5: 153, **more}, 16, mode)
    channels = [1500, 1500, 1000, 1500, UP, *[LOW] * 11]
    channels[channel - 1] = read
    drone.channels(channels, 8)
    channels[channel - 1] = mine
    check(answer(drone.telemetry(), "MAVLink", channels[4:], kind), words)


def test_a_px4_that_tells_eight_channels(clock):
    """It gives the count of whoever flies it, and never what stands on a channel: one more of ours is not known."""
    read = mavlink([(1, ON), (0.2, A_UP)], clock, options=0, autopilot=12)
    check(answer(read, "MAVLink", A_UP, TAKE), "")
    check(answer(read, "MAVLink", [*A_UP, LOW], TAKE), Q("для чого канал 9"))


def test_a_mode_on_a_channel_this_radio_does_not_have(clock):
    read = mavlink(given([UP, UP, 0, 0]), clock, receiver=False, more={12: 4})
    check(answer(read, "MAVLink", A_UP, TAKE), "")  # not sent, so not changed; eight channels here, sixteen there


def test_the_channels_not_given_are_shown_as_zeros(clock):
    for raw, shown in (
        ([1500] * 5, [1500] * 5 + [0] * 11),
        ([1500] * 4 + [65535] * 4, [1500] * 4 + [0] * 12),
        ([1500] * 17, [1500] * 16),  # an ArduPilot has sixteen
        ([65535] * 18, []),
    ):
        drone = Ardu()
        drone.heartbeat(False)
        drone.send(drone.out.rc_channels_encode(0, 0, *raw, *[0] * (18 - len(raw)), 255))
        assert drone.telemetry()["rcChannels"] == shown


def test_the_rssi_of_a_drone_without_a_receiver_is_no_receivers(clock):
    """RSSI_TYPE may take it from a channel or a pin: with no receiver's channel ever heard it is not a receiver's."""
    for count, heard, shown in ((0, "", 90), (8, "RSSI 200", 200)):
        drone = Ardu()
        drone.heartbeat(False)
        drone.send(drone.out.radio_status_encode(90, 80, 100, 0, 0, 0, 0))
        drone.send(drone.out.rc_channels_encode(0, count, *[1500] * 16, 0, 0, 200))
        read = drone.telemetry()
        assert ca.own_receiver(read) == heard and read["rssi"] == shown


def test_an_ardupilot_that_got_no_channels_at_all_shows_none(clock):
    drone = Ardu()
    drone.heartbeat(False)
    drone.send(drone.out.rc_channels_encode(0, 0, *[0] * 18, 255))
    assert not drone.telemetry()["rcChannels"]
    drone.heartbeat(True)
    check(answer(drone.telemetry(), "MAVLink", A_UP, TAKE), NO_CHANNELS)


def test_the_stations_own_channels_are_not_a_receiver(clock):
    """SYS_STATUS calls the receiver healthy while the channels come over IP: the controls must not go off for it."""
    health = 0x10000
    for count, heard in ((0, ""), (8, "8 каналів"), (16, "16 каналів")):
        drone = Ardu()
        drone.heartbeat(False)
        drone.send(drone.out.rc_channels_encode(0, count, *[1500] * 16, 0, 0, 255))
        drone.send(drone.out.sys_status_encode(health, health, health, 0, 16000, 100, 90, 0, 0, 0, 0, 0, 0))
        read = drone.telemetry()
        assert ca.own_receiver(read) == heard and read["rcChannels"] == [1500] * 16 and read["rcReceived"] == count


@pytest.mark.parametrize(
    "read, mine, words",
    [
        # no sure ARM switch and the controller's own 1500: no two-position switch stands there
        (lambda c: msp([ANGLE], False, OWN, c), [UP] * 4, "окремий тумблер"),
        (lambda c: msp(REFUSED, False, OWN, c), [UP] * 4, "на землі не можна"),
        (lambda c: mavlink([(1, OFF), (0.2, [1500] * 4)], c, options=0, autopilot=12), [UP] * 4, "на землі не можна"),
        # an ArduPilot that answers nothing: 0 is no switch's place
        (lambda c: mavlink([(1, OFF), (0.2, ZERO)], c, options=0), [LOW] * 4, "на землі не можна"),
        (lambda c: mavlink([(1, OFF)], c, options=0), [LOW] * 4, "на землі не можна"),
        # a part of the names and no channels: a low switch arms nothing, so these two are the way out
        (lambda c: mavlink([(1, OFF)], c, options=6), [LOW, LOW, UP, 1500], "на каналах 7, 8: вимкніть"),
        # nothing read back in the air
        (lambda c: mavlink([(1, ON)], c), A_UP, NO_CHANNELS),
    ],
)
def test_a_refusal_that_stays_says_why_and_does_not_wait_for_ever(clock, read, mine, words):
    for kind in (ACCEPT, TAKE):
        check(answer(read(clock), "MSP" if mine == [UP] * 4 else "MAVLink", mine, kind), words)


def test_a_place_a_switch_can_take_needs_no_such_words(clock):
    why = answer(msp(REFUSED, False, [LOW, UP, LOW, LOW], clock), "MSP", [UP] * 4, ACCEPT)
    assert "Поставте тумблери" in why and "не можна" not in why


RELAY, TURTLE, ICE = 28, 151, 179
# the function on channel 6, what the drone reads back there, the new radio's channel 6, the answer (motors off, ARM low)
GROUND_SWITCHES = [
    (ICE, 0, UP, "спрацює"),
    (ICE, 0, 1500, "спрацює"),
    (ICE, 0, LOW, ""),
    (ICE, LOW, UP, "спрацює"),
    (ICE, 1900, UP, ""),  # another radio's «high»
    (ICE, 1900, LOW, "як у дрона"),
    (ICE, 1500, UP, "як у дрона"),
    (TURTLE, 0, UP, "спрацює"),
    (RELAY, 1900, LOW, "як у дрона"),  # it may feed the ignition
    (RELAY, 0, UP, "спрацює"),
    (RELAY, 0, LOW, ""),
]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("options", [16, 6])
@pytest.mark.parametrize("function, read, mine, expected", GROUND_SWITCHES)
def test_on_the_ground_no_switch_acts_by_the_handover_itself(clock, function, read, mine, expected, options, kind):
    story = [(1, OFF), (0.2, [0, read, 0, 0])]
    drone = mavlink(story, clock, options=options, more={6: function})
    check(answer(drone, "MAVLink", [LOW, mine, LOW, LOW], kind), expected)


@pytest.mark.parametrize("read, mine, expected", [(1900, LOW, "ще читає"), (0, UP, "ще читає"), (0, LOW, "")])
def test_a_function_not_named_yet(clock, read, mine, expected):
    drone = mavlink([(1, OFF), (0.2, [0, 0, 0, read])], clock, options=6)
    check(answer(drone, "MAVLink", [LOW, LOW, LOW, mine], ACCEPT), expected)


@pytest.mark.parametrize(
    "throttle, expected",
    [(988, ""), (1040, ""), (1050, "Опустіть газ"), (1150, "Опустіть газ"), (1700, "Опустіть газ")],
)
def test_an_inav_wing_that_arms_by_the_throttle(clock, throttle, expected):
    drone = msp([ARM, ANGLE], False, OWN, clock, variant=b"INAV")
    check(answer(drone, "MSP", [LOW] * 4, ACCEPT, throttle=throttle), expected)
    ardupilot = mavlink([(1, OFF), (0.2, A_LOW)], clock)
    check(answer(ardupilot, "MAVLink", A_LOW, ACCEPT, throttle=1500), "")  # a throttle stick that rests in the middle


@pytest.mark.parametrize("aux", [A_LOW, A_UP])
def test_another_cameras_drone_and_a_dead_link_say_nothing(clock, aux):
    drone = mavlink(BY_SWITCH, clock)
    check(answer(drone, "MAVLink", A_UP, ACCEPT), "")
    check(answer(drone, "MAVLink", aux, ACCEPT, stream="the last one"), NO_CHANNELS)
    dead = answer(mavlink([*BY_SWITCH, (9, None)], clock), "MAVLink", aux, TAKE)
    check(dead, NO_CHANNELS if aux is A_UP else RAISE)  # its ARM was up when last heard


def test_an_engine_switch_without_a_channel_read_back(clock):
    drone = mavlink([(1, OFF)], clock, more={6: ICE})
    check(answer(drone, "MAVLink", [LOW, UP, LOW, LOW], ACCEPT), "спрацює")
    check(answer(drone, "MAVLink", A_LOW[:1] + [LOW, LOW, LOW], ACCEPT), "")


def test_the_last_drones_channels_are_forgotten(clock):
    """The new ArduPilot shows none: it is not compared with the one before."""
    drone = mavlink([(1, OFF), (0.2, A_UP), (0.2, "other drone"), (0.2, OFF)], clock)
    assert not drone.get("rcChannels") and drone["rcChannelsAt"] is None and drone["rcSinceArmed"] is None


def test_armed_by_the_stick_the_modes_and_the_throttle_still_count(clock):
    read = mavlink(BY_STICK, clock)
    check(answer(read, "MAVLink", [LOW, LOW, LOW, LOW], ACCEPT), "канал 6")
    check(answer(read, "MAVLink", A_LOW, ACCEPT, throttle=1600), "Газ")


def test_a_hint_never_says_switch_arm_off_when_the_reason_is_not_seen(clock):
    for story in (BY_STICK[3:], [*BY_SWITCH, (0.2, A_LOW), (0.6, ON), (0.2, A_LOW)]):
        for aux in (A_LOW, A_UP):
            assert "вимкніть" not in answer(mavlink(story, clock), "MAVLink", aux, ACCEPT)
    for story in (BY_STICK, BY_STICK[3:], BY_SWITCH, [(1, ON), (0.2, ZERO)]):
        for aux in (A_LOW, A_UP):
            assert "вимкніть" not in answer(mavlink(story, clock, options=3), "MAVLink", aux, ACCEPT)


@pytest.mark.parametrize("state, expected", [("active", "Газ"), ("hold", "Газ"), ("failsafe", "")])
def test_a_takeover_while_the_agent_still_holds_compares_the_throttle(clock, state, expected):
    """«Тримати» longer than the pilot's silence: the drone flies on his throttle until the new one's first frame."""
    drones = (mavlink(BY_SWITCH, clock), "MAVLink", A_UP), (msp([ARM, ANGLE], True, A_UP, clock), "MSP", A_UP)
    for drone in drones:
        check(answer(*drone, TAKE, throttle=1400, state=state), expected)
        check(answer(*drone, TAKE, throttle=1000, state=state), "")


def test_old_channels_do_not_lock_a_named_drone_on_the_ground(clock):
    drone = mavlink([(1, OFF), (0.2, A_UP), (60, OFF)], clock)
    check(answer(drone, "MAVLink", A_LOW, ACCEPT), "")
    check(answer(drone, "MAVLink", A_UP, ACCEPT), "вимкніть")
    check(answer(mavlink([*BY_SWITCH, (9, ON)], clock, options=3), "MAVLink", A_UP, TAKE), NO_CHANNELS)
    # old, but this drone's: the last ones still tell what is apart
    check(answer(mavlink([*BY_SWITCH, (9, ON)], clock), "MAVLink", A_LOW, TAKE), RAISE)
    check(answer(mavlink([*BY_SWITCH, (9, ON)], clock), "MAVLink", [UP, LOW, LOW, LOW], TAKE), "канал 6")


def test_the_next_flight_starts_a_new_history():
    seen = SinceArmed()
    seen.note_channels([1500, 2000], 1.0)
    seen.note_armed(False, 1.1)
    seen.note_armed(True, 1.5)
    seen.note_channels([1500, 1000], 1.6)
    assert seen.get(1.7) == {"low": [1500, 1000], "high": [1500, 2000]}
    seen.note_armed(False, 2.0)
    assert seen.get(2.0) is None
    seen.note_armed(True, 3.0)
    seen.note_channels([1500, 1000], 3.1)
    assert seen.get(3.2) == {"low": [1500, 1000], "high": [1500, 1000]}


# --- The pilot's own station: his radio comes back, his controls end ---------------------------------------------------
PILOT = "ArduPilot, reversed on channel 12"


class Runtime(QObject):
    changed = Signal()
    error = ""
    telemetry = None


class Ardu:
    """The drone's side: packs the messages, the station's own reader and provider take them."""

    def __init__(self):
        self.worker = MavlinkWorker("udpin:127.0.0.1:0", 115200)
        self.runtime = Runtime()
        self.provider = MavlinkProvider(self.runtime)
        self.out = mav.MAVLink(None, srcSystem=1, srcComponent=1)
        self.into = mav.MAVLink(None)

    def send(self, message):
        self.out.seq = (self.out.seq + 1) % 256
        for got in self.into.parse_buffer(message.pack(self.out)) or []:
            self.worker._handle(got)

    def names(self, options, count=16, mode=6):
        """RCn_OPTION, the first ``count`` of the 16; the rest have not come yet."""
        values = {"FLTMODE_CH": mode, "ARMING_RUDDER": 0}
        values |= {f"RC{n}_OPTION": options.get(n, 0) for n in range(1, count + 1)}
        for name, value in values.items():
            self.send(self.out.param_value_encode(name.encode(), value, mav.MAV_PARAM_TYPE_INT16, 900, 1))

    def heartbeat(self, armed):
        self.send(self.out.heartbeat_encode(2, 3, 128 if armed else 0, 0, 4 if armed else 3))

    def channels(self, values, received=16):
        values = [int(v) for v in values] + [0] * (18 - len(values))
        self.send(self.out.rc_channels_encode(0, received, *values, 255))

    def telemetry(self):
        self.runtime.telemetry = self.worker._snapshot()
        return self.provider.telemetry


class ArduRadio(Radio):
    """The flight of test_arm_after_restart with an ArduPilot that really speaks (the ARM option on channel 12)."""

    drone = None

    def says(self, armed):
        if self.drone is None:
            self.drone = Ardu()
            self.drone.names({12: 153})
        if armed is not None:
            self.drone.heartbeat(armed)
            self.drone.channels(self.actions.channels)
        self.telemetry.telemetry = self.drone.telemetry()


@pytest.fixture
def ardu(monkeypatch):
    # ArduPilot's own range; the reversed one of the table cannot come from RCn_OPTION.
    arm = [{"channel": 11, "name": "ARM", "kind": "arm", "block": True, "armUs": [arm_block.ARDU_ARM_US]}]
    monkeypatch.setitem(CONTROLLERS, PILOT, ("MAVLink", None, arm, 2000, 1000))


def test_arm_raised_while_the_radio_was_away_waits(ardu, tmp_path, monkeypatch):
    fly = ArduRadio(tmp_path, monkeypatch, PILOT)
    seen = fly.telemetry.telemetry
    assert seen["armed"] is False and seen["armedAt"] == fly.now and seen["fcSwitchesKnown"] is True
    assert fly.frame() is False
    fly.gap(before=lambda: fly.switch(True))
    assert fly.frame() is None and fly.go(10) == {None}
    fly.switch(False)
    assert fly.frame() is False
    fly.switch(True)
    assert fly.frame() is True


def test_in_flight_the_radio_gives_the_drone_back_at_once(ardu, tmp_path, monkeypatch):
    fly = ArduRadio(tmp_path, monkeypatch, PILOT, armed=True)
    fly.gap(5)
    assert fly.frame() is True
    fly.gap(20, lambda: setattr(fly, "answers", False))  # its heartbeats went with the radio
    fly.telemetry.telemetry = fly.drone.telemetry()
    assert fly.telemetry.telemetry["armed"] is None and fly.frame() is True


def test_armed_after_its_last_heartbeat_is_not_the_ground(ardu, tmp_path, monkeypatch):
    """The word «disarmed» is still shown (3 s), the ARM that went out is newer: ``armedAt`` must say so."""
    fly = ArduRadio(tmp_path, monkeypatch, PILOT)
    fly.switch(True)
    assert fly.frame() is True
    fly.answers = False
    fly.gap(1.5)
    assert fly.telemetry.telemetry["armed"] is False and fly.frame() is True


def test_armed_by_the_stick_with_a_refused_switch_up_may_fly(ardu, tmp_path, monkeypatch):
    """ARM up and refused for long, then armed by the yaw stick; its last heartbeat is older than that."""
    fly = ArduRadio(tmp_path, monkeypatch, PILOT)
    out = fly.drone.out
    fly.drone.send(out.param_value_encode(b"ARMING_RUDDER", 2, mav.MAV_PARAM_TYPE_INT16, 900, 1))
    fly.switch(True)
    assert fly.go(10) == {True}
    assert fly.telemetry.telemetry["rudderArm"] and fly.telemetry.telemetry["armed"] is False
    fly.actions.channels[3] = 2000
    fly.go(2)
    fly.answers = False
    fly.actions.channels[3] = 1500
    fly.gap(1.5)
    assert fly.telemetry.telemetry["armed"] is False and fly.frame() is True


def test_an_old_ban_does_not_outlive_the_controls(ardu, tmp_path, monkeypatch):
    fly = ArduRadio(tmp_path, monkeypatch, PILOT)
    hold = fly.agent.arm_hold = arm_block.ArmHold(lambda: "відео втрачено")
    fly.switch(True)
    assert fly.frame() is False and hold.holding
    fly.agent._stop_claim()
    assert not hold.holding
    fly.says(True)
    fly.agent._ask_status()
    fly.agent._control_on(live=True)
    assert fly.frame() is True, "ARM as it is: low here stops the motors in the air"


# --- In the air nobody is locked out: every refusal names the place of a switch that ends it ------------------------------
TUMBLER = re.compile(r"\(канал (\d+)\)|на каналі (\d+)")


def told(why, aux):
    """The radio's switches after the pilot did what the refusal says."""
    aux, apart = list(aux), re.findall(r"\(канал (\d+)\): у дрона (\d+)", why)
    for channel, value in apart:
        aux[int(channel) - 5] = int(value)
    if not apart:
        channel = next(int(a or b) for a, b in TUMBLER.findall(why))
        ups, downs = ("увімкніть ARM", "підніміть"), ("вимкніть його", "опустіть")
        assert any(w in why for w in ups) is not any(w in why for w in downs), why
        aux[channel - 5] = UP if any(w in why for w in ups) else LOW
    return aux


def taken(read, provider, aux, kind):
    """The answers until the drone may be taken, at once or by the second press on the same question."""
    for _ in range(8):
        why = answer(read, provider, aux, kind)
        if why == "" or isinstance(why, arm_block.Ask) and why == answer(read, provider, aux, kind):
            return aux, why
        aux = told(why, aux)
    raise AssertionError(why)


AIR_ROWS = {name: story_more for name, *story_more, _low, _up in MAV_ROWS + NO_RECEIVER_ROWS if "ground" not in name}


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("ended", [False, True])
@pytest.mark.parametrize("receiver", [True, False])
@pytest.mark.parametrize("name", AIR_ROWS)
def test_every_refusal_in_the_air_has_its_way_out(clock, name, receiver, ended, kind):
    story, more = AIR_ROWS[name]
    read = mavlink([*story, *([(0.2, ZERO)] if ended else [])], clock, receiver=receiver, **more)
    if read["armed"] is False:
        read["armed"] = None  # an «off» of a moment ago: the station waits until it is old, 3 s
    for aux in itertools.product((LOW, 1500, UP), repeat=4):
        taken(read, "MAVLink", aux, kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("row", [r for r in MSP_ROWS if "ground" not in r[0]], ids=lambda r: r[0])
def test_every_refusal_in_the_air_has_its_way_out_on_betaflight(clock, row, kind):
    _name, ranges, armed, read, _mine, _expected = row
    said = msp(ranges, armed, read, clock)
    for aux in itertools.product((LOW, 1500, UP), repeat=4):
        taken(said, "MSP", aux, kind)


def test_rtl_on_channel_12_after_the_pilots_station_died(clock):
    """Fourth review of PR 1085: a receiver of 8 that goes on, the overrides over, and every press was refused."""
    drone = Ardu()
    drone.heartbeat(False)
    drone.names({5: 153, 12: 4})
    flown = [1500, 1500, 1000, 1500, UP, LOW, *[LOW] * 10]
    drone.channels(flown, 8)
    drone.heartbeat(True)
    clock[0] += 20
    drone.channels(flown[:8], 8)
    drone.heartbeat(True)
    assert drone.telemetry()["rcChannels"][8:] == [0] * 8 and drone.telemetry()["rcHeld"] == flown
    check(answer(drone.telemetry(), "MAVLink", flown[4:], TAKE), "")
    raised = [*flown[4:11], UP, *flown[12:]]
    check(answer(drone.telemetry(), "MAVLink", raised, TAKE), "«RTL» (канал 12): у дрона 988, у вас 2012")


def test_what_the_channels_held_is_of_this_drone_and_this_start(clock):
    drone = Ardu()
    drone.heartbeat(True)

    def channels(boot, *values):
        drone.send(drone.out.rc_channels_encode(boot, 8, *values, *[0] * (18 - len(values)), 255))
        return drone.telemetry()["rcHeld"]

    assert channels(60000, *[1500] * 9) == [1500] * 9 + [0] * 7
    assert channels(60020, *[1600] * 8, 700) == [1600] * 8 + [1500] + [0] * 7  # below 800 a switch keeps its place
    assert channels(59900, *[1600] * 8)[8] == 1500  # a packet that came late
    assert channels(1000, *[1600] * 8)[8] == 0  # the controller started anew
    drone.worker.forget_controller()
    assert drone.telemetry()["rcHeld"] is None


PLACES = {"low": LOW, "middle": 1500, "high": UP}
ALL_CODES = sorted(
    {code for _place, _why, codes in fc_switches.FIRST_IN_FLIGHT for code in codes} | {28, 47, 85, 96, 300, 999}
)


@pytest.mark.parametrize("code", ALL_CODES)
def test_the_first_place_of_every_function(clock, code):
    """A channel never seen, on a drone in the air: the harmless place goes, the other one is refused and told, and a
    function without such a place, or not known, is asked about, never let through silently."""
    first = fc_switches.first_in_flight(code)
    drone = Ardu()
    drone.heartbeat(True)
    drone.names({5: 153, 9: code})
    drone.channels([1500, 1500, 1000, 1500, UP, *[LOW] * 3], 8)
    read = drone.telemetry()
    for at, value in PLACES.items():
        aux = [UP, LOW, LOW, LOW, value]
        why = answer(read, "MAVLink", aux, TAKE)
        if at == first or code in fc_switches.ARDU_ARM and value >= 1200:
            assert why == "", (at, why)
        elif first in ("low", "high"):
            assert why and not isinstance(why, arm_block.Ask) and "(канал 9)" in why, (at, why)
        else:
            check(why, Q("(канал 9): станція не знає, як цей тумблер стоїть у дрона"))
        end, why = taken(read, "MAVLink", aux, TAKE)
        assert end[4] == (PLACES[first] if first in ("low", "high") and aux != end else value)


def test_every_function_is_once_in_the_table():
    codes = [code for _place, _why, codes in fc_switches.FIRST_IN_FLIGHT for code in codes]
    assert len(codes) == len(set(codes)) and {place for place, *_ in fc_switches.FIRST_IN_FLIGHT} == set(PLACES)
    assert fc_switches.first_in_flight(28) == fc_switches.first_in_flight(999) == "ask"  # a relay; not in the table
    assert {fc_switches.first_in_flight(code) for code in fc_switches.ARDU_ARM} == {"high"}


def test_an_arm_that_is_a_motor_stop_too_is_asked_about(clock):
    """Option 165 read low with «armed»: standing with the stop on, a raised switch starts the motors."""
    read = mavlink(BY_SWITCH[3:] + [(0.2, A_LOW)], clock, arm=None, more={5: 165})
    check(answer(read, "MAVLink", A_LOW, TAKE), RAISE)
    check(answer(read, "MAVLink", A_UP, TAKE), Q("стоп моторів"))


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
def test_a_rover_armed_by_the_stick_with_todays_agent(clock, kind):
    """Its agent does not ask for MODE_CH: the list is never whole, but every switch that arms is in it."""
    read = mavlink(BY_STICK, clock, arm=None, mode=None)
    assert read["fcArmNamed"] is True and read["fcSwitchesKnown"] is False
    check(answer(read, "MAVLink", A_LOW, kind), "")
    check(answer(read, "MAVLink", [LOW] * 4, kind), "(канал 6): у дрона 2012")
    joined = mavlink([(1, ON), (0.2, [LOW] * 4)], clock, arm=None, mode=None)
    check(answer(joined, "MAVLink", [LOW] * 4, kind), "")
