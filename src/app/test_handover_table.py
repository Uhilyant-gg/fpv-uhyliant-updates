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


def answer(raw, provider, aux, kind, throttle=1000, stream="cam", state="failsafe", waited=10.0, link=None):
    """The station's word to a pilot whose radio gives ``aux`` from channel 5 on; ``state``: the agent's, ``waited``: for the
    names of the drone's switches."""
    telemetry = {**{key: raw.get(key) for key in NORMALIZED_FIELDS}, "provider": provider}
    station = N(
        _device="cam",
        _status={"state": state},
        _fc_link=N(stream_device=stream),
        _actions=N(via="script"),
        _telemetry=N(telemetry=telemetry),
        _unnamed_at=time.monotonic() - waited,
        _arm_apart_at=0.0,  # the switch and the arm state disagree for long: the 1.1 s of _arm_unsettled are over
        _channels_now=lambda: [1500, 1500, throttle, 1500, *aux],
    )
    station._this_drone = lambda: ca.CameraAgent._this_drone(station)
    station._fc_link_now = lambda: link
    station._fc_notices = lambda t: ca.CameraAgent._fc_notices(station, t)
    station._arm_unsettled = lambda t: ca.CameraAgent._arm_unsettled(station, t)
    return ca.CameraAgent._ready_to_steer(station, kind)


NO_DATA = "Немає даних польотника про канали дрона"  # «Прийняти» without a receiver, a name missing


class Q(str):
    """What the station does not know: «Забрати» is a question (arm_block.Ask), «Прийняти» a refusal: the pilot flies on."""


class OnlyTake(Q):
    """… and everything that was read is equal: «Прийняти» passes."""


def check(why, expected, kind=TAKE):
    if isinstance(expected, Q) and kind == ACCEPT:
        expected = "" if isinstance(expected, OnlyTake) else str(expected)
    assert (why == "") if expected == "" else (expected in why), why
    assert isinstance(why, arm_block.Ask) is isinstance(expected, Q), why
    assert "після посадки" not in why and "ніхто не давав" not in why


FALL = "Мотори можуть зупинитися, і дрон упаде."  # how every question begins, but the one about the flight modes only
UNKNOWN = Q("для чого — невідомо")
SAME = OnlyTake("для чого — невідомо")
ARM_LOW = Q("«ARM» (канал 5): у дрона внизу")  # the motors run, its ARM reads low, and nobody saw why
ARM_HELD_UP = "«ARM» (канал 5): у дрона вгорі (2012), у вас внизу (988)"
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


def msp(ranges, armed, aux, clock, variant=b"BTFL", version=(), throttle=1000):
    reader = MspRuntime(clock=lambda: clock[0])
    reader.feed(frame(2, variant))
    if version:
        reader.feed(frame(3, bytes(version)))
    if ranges == REFUSED:
        reader.feed(frame(34, b"", b"!"))
    elif ranges != NO_ANSWER:
        reader.feed(frame(34, b"".join(bytes(r) for r in ranges).ljust(80, b"\0")))
    if armed is not None:
        reader.feed(frame(101, struct.pack("<HHHIB", 250, 0, 1, int(armed), 0) + b"\0" * 5))
    reader.feed(frame(105, struct.pack("<8H", 1500, 1500, 1500, throttle, *aux)))
    return {**reader.telemetry, "truth": ("MSP", ranges if isinstance(ranges, list) else None, {})}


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
    ("air, named, ARM low", [ARM, ANGLE], True, [UP, UP, 1500, 1500], [LOW, UP, LOW, LOW], ARM_HELD_UP),
    ("air, named, mode apart", [ARM, ANGLE], True, [UP, UP, 1500, 1500], [UP, LOW, LOW, LOW], "канал 6"),
    ("air, failsafe reads ARM low", [ARM, ANGLE], True, [LOW, UP, 1500, 1500], [LOW, UP, LOW, LOW], ARM_LOW),
    ("air, failsafe, ARM up", [ARM, ANGLE], True, [LOW, UP, 1500, 1500], [UP, UP, LOW, LOW], ARM_LOW),
    ("air, a mode on the ARM switch", [WIDE, TOP], True, [UP, *OWN[1:]], [1500, *OWN[1:]], "канал 5"),
    ("air, a mode on the ARM switch, as the drone", [WIDE, TOP], True, [UP, *OWN[1:]], [UP, *OWN[1:]], ""),
    (
        "air, the same, failsafe reads ARM low",
        [WIDE, TOP],
        True,
        [LOW, *OWN[1:]],
        [UP, *OWN[1:]],
        Q("(канал 5): у дрона внизу"),
    ),
    ("ground, a mode on the ARM switch", [WIDE, TOP], False, [UP, *OWN[1:]], [LOW, *OWN[1:]], ""),
    (
        "air, a mode on the PREARM switch",
        [PRE_TOP, TOP, (0, 1, 32, 48)],
        True,
        [UP, UP, 0, 0],
        [1500, UP, 0, 0],
        Q("канал 5"),
    ),
    ("air, linked to BEEPER", [LINK, BEEPER], True, [1500, 1500, UP, 1500], [1500, 1500, LOW, 1500], "канал 7"),
    ("air, linked, as the drone", [LINK, BEEPER], True, [1500, 1500, UP, 1500], [1500, 1500, UP, 1500], SAME),
    ("air, list refused", REFUSED, True, [UP, LOW, LOW, LOW], [LOW, LOW, LOW, LOW], "канал 5"),
    ("air, list not here yet", NO_ANSWER, True, [UP, LOW, LOW, LOW], [LOW, LOW, LOW, LOW], "канал 5"),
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
    ("air, list refused, as the drone", REFUSED, True, [UP, LOW, LOW, LOW], [UP, LOW, LOW, LOW], SAME),
    ("air, the same, ARM up", NO_ANSWER, True, [LOW] * 4, [UP, LOW, LOW, LOW], UNKNOWN),
    ("not known, list not here yet, all low", NO_ANSWER, None, [LOW] * 4, [LOW] * 4, UNKNOWN),
    ("air, list refused, all low", REFUSED, True, [LOW] * 4, [LOW] * 4, UNKNOWN),  # no name will ever come
    ("not known, ARM low", [ARM, ANGLE], None, [LOW, LOW, 1500, 1500], [LOW, LOW, LOW, LOW], NOT_TOLD),
]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("ranges, armed, read, mine, expected", [r[1:] for r in MSP_ROWS], ids=[r[0] for r in MSP_ROWS])
def test_betaflight(clock, ranges, armed, read, mine, expected, kind):
    check(answer(msp(ranges, armed, read, clock), "MSP", mine, kind), expected, kind)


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
            feed(sender.rc_channels_encode(int(clock[0] * 1000), count, *channels, *[0] * (18 - len(channels)), 255))
    functions = {ch: n for ch, n in {arm: 153, **(more or {})}.items() if ch}
    truth = ("ArduPilot" if autopilot == 3 else "PX4", functions, {"modes": 6, "read": options})
    return {**worker._snapshot(), "truth": truth}


A_LOW, A_UP, ZERO = [LOW, UP, LOW, LOW], [UP, UP, LOW, LOW], [0, 0, 0, 0]
BY_STICK = [(1, A_LOW), (0.5, OFF), (0.5, A_LOW), (0.5, ON), (0.2, A_LOW), (0.8, ON), (0.2, A_LOW)]
BY_SWITCH = [(1, A_LOW), (0.5, OFF), (0.3, A_UP), (0.5, ON), (0.2, A_UP), (0.8, ON), (0.2, A_UP)]
AUX_UP, AUX_LOW = "«AUX» (канал 5): у дрона вгорі", "«AUX» (канал 5): у дрона внизу"
STICK = "«ARM» (канал 5): у дрона внизу (988), у вас вгорі (2012)"
# name, story, options of mavlink(), the answer to ARM low, the answer to ARM up (the modes as the drone's)
MAV_ROWS = [
    ("ground, named", [(1, OFF), (0.2, A_LOW)], {}, "", "вимкніть його"),
    ("ground, no radio, zeros", [(1, OFF), (0.2, ZERO)], {}, "", "вимкніть його"),
    ("ground, all read, no ARM switch", [(1, OFF), (0.2, ZERO)], {"arm": None}, "", ""),
    ("ground, options still coming", [(1, OFF), (0.2, ZERO)], {"options": 3}, "ще читає", "ще читає"),
    ("ground, PX4 shows no channels", [(1, OFF)], {"options": 0, "autopilot": 12}, "не каже", "не каже"),
    ("air, by the switch", BY_SWITCH, {}, ARM_HELD_UP, ""),
    ("air, by the switch, then low", [*BY_SWITCH, (0.2, A_LOW), (0.6, ON), (0.2, A_LOW)], {}, ARM_LOW, ARM_LOW),
    ("air, by the switch, then zeros", [*BY_SWITCH, (0.2, ZERO), (0.6, ON), (0.2, ZERO)], {}, ARM_HELD_UP, ""),
    ("air, by the stick", BY_STICK, {}, "", STICK),
    ("air, by the stick, then zeros", [*BY_STICK, (0.2, ZERO)], {}, "", STICK),
    ("air, joined later", BY_STICK[3:], {}, ARM_LOW, ARM_LOW),
    ("air, joined later, ARM up", BY_SWITCH[3:], {}, ARM_HELD_UP, ""),
    ("air, no channels before the start", [(1, OFF), (0.5, ON), (0.2, A_LOW)], {}, ARM_LOW, ARM_LOW),
    ("air, a gap before the start", [(1, A_LOW), (3, OFF), (0.5, ON), (0.2, A_LOW)], {}, ARM_LOW, ARM_LOW),
    ("air, a gap in the channels", [*BY_STICK, (1, ON), (1, ON), (0.6, A_LOW)], {}, ARM_LOW, ARM_LOW),
    ("air, the channels are old", [*BY_STICK, (1, ON), (1, ON), (0.6, ON)], {}, ARM_LOW, ARM_LOW),
    ("air, no channels since the start", BY_STICK[:4], {}, ARM_LOW, ARM_LOW),
    ("air, no channels for 4 s", [*BY_SWITCH, (2, ON), (2, ON)], {}, NO_CHANNELS, NO_CHANNELS),
    ("another drone, its own start not seen", [*BY_STICK, (0.1, "other drone"), *BY_STICK[3:]], {}, ARM_LOW, ARM_LOW),
    ("air, options still coming, ARM read up", BY_SWITCH, {"options": 3}, AUX_UP, SAME),
    ("air, options still coming, by the stick", BY_STICK, {"options": 3}, SAME, AUX_LOW),
    ("air, options still coming, joined later", BY_STICK[3:], {"options": 3}, SAME, AUX_LOW),
    ("air, options still coming, zeros", [(1, ON), (0.2, ZERO)], {"options": 3}, UNKNOWN, UNKNOWN),
    ("air, options still coming, ARM came", BY_SWITCH, {"options": 5}, ARM_HELD_UP, ""),
    ("not known, options still coming, ARM read up", [(1, ON), (3, A_UP)], {"options": 3}, AUX_UP, SAME),
    ("not known, options still coming, ARM read low", [(1, ON), (3, A_LOW)], {"options": 3}, SAME, AUX_LOW),
    ("not known, ARM read up", [(1, OFF), (0.2, A_UP), (1.6, A_UP)], {}, ARM_HELD_UP, "Зачекайте"),
    ("not known, first word, ARM read up", [(0.2, A_UP)], {"options": 0}, AUX_UP, SAME),
    ("arm state not known", [(1, ON), (3, A_LOW)], {}, NOT_TOLD, NOT_TOLD),
]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("story, more, low, up", [r[1:] for r in MAV_ROWS], ids=[r[0] for r in MAV_ROWS])
def test_ardupilot(clock, story, more, low, up, kind):
    read = mavlink(story, clock, **more)
    check(answer(read, "MAVLink", A_LOW, kind), low, kind)
    check(answer(read, "MAVLink", A_UP, kind), up, kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "story, low",
    [
        ([(1, ON), (0.2, [LOW] * 4)], UNKNOWN),  # joined later: why ARM reads low was not seen
        ([(1, OFF), (0.3, [UP, LOW, LOW, LOW]), (0.5, ON), (0.2, [LOW] * 4)], UNKNOWN),  # a receiver's own low value
        ([(1, ON), (3, [LOW] * 4)], UNKNOWN),  # the arm state is gone
        ([(1, [LOW] * 4), (0.5, OFF), (0.5, [LOW] * 4), (0.5, ON), (0.2, [LOW] * 4)], SAME),  # by the stick, seen
    ],
)
def test_no_name_yet_and_no_switch_up_is_an_arm_read_low(clock, story, low, kind):
    """Whichever AUX is ARM, it reads low: the row «anything else» of the named one, until the names are here."""
    drone = mavlink(story, clock, options=3)
    check(answer(drone, "MAVLink", [LOW] * 4, kind), low, kind)
    check(answer(drone, "MAVLink", [UP, LOW, LOW, LOW], kind), AUX_LOW if low is SAME else low, kind)


NO_RECEIVER_ROWS = [  # the same answers as with a receiver: the values are in the message, only their count is 0
    ("ground, named", [(1, OFF), (0.2, A_LOW)], {}, "", "вимкніть його"),
    ("air, by the switch", BY_SWITCH, {}, ARM_HELD_UP, ""),
    ("air, by the switch, then low", [*BY_SWITCH, (0.2, A_LOW), (0.6, ON), (0.2, A_LOW)], {}, ARM_LOW, ARM_LOW),
    ("air, by the stick", [(1, OFF), *BY_STICK], {}, "", STICK),
    ("air, joined later", BY_STICK[3:], {}, ARM_LOW, ARM_LOW),
    ("air, options still coming", [(1, OFF), *BY_SWITCH], {"options": 3}, AUX_UP, SAME),
    ("not known, ARM read low", [(1, ON), (3, A_LOW)], {}, NOT_TOLD, NOT_TOLD),
    ("air, PX4 counts its channels itself", BY_SWITCH, {"options": 0, "autopilot": 12}, NO_CHANNELS, NO_CHANNELS),
]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "story, more, low, up", [r[1:] for r in NO_RECEIVER_ROWS], ids=[r[0] for r in NO_RECEIVER_ROWS]
)
def test_an_ardupilot_without_a_receiver(clock, story, more, low, up, kind):
    read = mavlink(story, clock, receiver=False, **more)
    if kind == ACCEPT and read["rcReceived"] == 0 and read["fcSwitchesKnown"] is False:
        low = up = NO_DATA  # PR 1092: a live pilot flies on until every switch has its name
    check(answer(read, "MAVLink", A_LOW, kind), low, kind)
    check(answer(read, "MAVLink", A_UP, kind), up, kind)


def given(aux):
    """Armed by the switch, only some AUX ever given to the drone (0 = never)."""
    return [(1, OFF), (0.3, [LOW, *aux[1:]]), (0.3, aux), (0.5, ON), (0.2, aux), (0.8, ON), (0.2, aux)]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("receiver", [True, False])
@pytest.mark.parametrize(
    "aux, more, mine, expected",
    [
        ([UP, 0, 0, 0], {}, A_UP, Q("«режими польоту» (канал 6): у дрона невідомо, у вас місце 6 із 6")),
        ([UP, 0, 0, 0], {}, [UP, LOW, LOW, LOW], Q("місце 1 із 6")),
        ([UP, UP, 0, 0], {"more": {8: 4}}, [UP, UP, LOW, UP], Q("«RTL» (канал 8): у дрона невідомо, у вас вгорі")),
        ([UP, UP, 0, 0], {"more": {8: 4}}, A_UP, Q("«RTL» (канал 8): у дрона невідомо, у вас внизу")),
        ([UP, UP, 0, 0], {}, A_UP, ""),  # nothing stands on the channels that were not given
        ([UP, 0, UP, 0], {}, [UP, UP, UP, LOW], Q("канал 6")),  # a hole in the middle
        ([UP, 0, 0, 0], {}, A_LOW, ARM_HELD_UP),
    ],
)
def test_a_channel_never_given_to_the_drone_still_counts(clock, aux, more, mine, expected, receiver, kind):
    check(answer(mavlink(given(aux), clock, receiver=receiver, **more), "MAVLink", mine, kind), expected, kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("receiver", [True, False])
@pytest.mark.parametrize(
    "options, aux, mine, expected",
    [
        (
            7,
            [UP, UP, 0, 0],
            [UP, UP, LOW, UP],
            UNKNOWN,
        ),  # RTL on channel 8, not read yet: the first frame would start it
        (6, [UP, UP, 0, 0], [UP, UP, LOW, UP], UNKNOWN),
        (3, [UP, 0, 0, 0], [UP, UP, LOW, LOW], UNKNOWN),
        (0, [UP, 0, 0, 0], [UP, UP, LOW, UP], UNKNOWN),
        (7, [UP, UP, LOW, 0], [UP, UP, LOW, LOW], Q("канал 8 (для чого")),  # low is a place too (a flight mode)
        (7, [UP, UP, LOW, 0], [UP, UP, LOW, 0], ""),  # this radio gives none either: nothing changes
        (7, [UP, UP, LOW, LOW], [UP, UP, LOW, LOW], ""),
    ],
)
def test_a_channel_never_given_and_not_named_yet(clock, options, aux, mine, expected, receiver, kind):
    """Second review of PR 1085: a 0 was skipped as «nothing to compare», and the function behind it ran at once."""
    read = mavlink(given(aux), clock, options=options, receiver=receiver, more={8: 4})
    if kind == ACCEPT and not receiver:
        expected = NO_DATA  # PR 1092
    check(answer(read, "MAVLink", mine, kind), expected, kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("receiver", [True, False])
def test_the_answer_about_the_mode_channel_was_lost(clock, receiver, kind):
    """Every RCn_OPTION is here, the mode channel is not: any AUX without a name may be it."""
    for aux, mine, expected in (
        ([UP, 0, 0, 0], A_UP, UNKNOWN),
        (A_UP, [UP, LOW, LOW, LOW], "канал 6"),
        (A_UP, A_UP, ""),
    ):
        read = mavlink(given(aux), clock, receiver=receiver, mode=None)
        assert read["fcSwitchesKnown"] is False and read["fcArmNamed"] is True
        # fc_link asks again for what did not come
        assert MavlinkRuntime.switches_known.fget(N(_telemetry={**read, "fcFailsafe": "ok"})) is False
        check(answer(read, "MAVLink", mine, kind), expected if receiver or kind == TAKE else NO_DATA, kind)
        rover = mavlink(given(aux), clock, receiver=receiver, mode=b"MODE_CH")
        assert MavlinkRuntime.switches_known.fget(N(_telemetry={**rover, "fcFailsafe": "ok"})) is True
        named = "«режими польоту» (канал 6)"
        check(answer(rover, "MAVLink", [UP, LOW, LOW, LOW], kind), named if aux is A_UP else Q(named), kind)
    ground = mavlink([(1, OFF), (0.2, A_LOW)], clock, receiver=receiver, mode=None)
    check(answer(ground, "MAVLink", A_LOW, kind), "", kind)  # a mode does nothing there, and ARM is named
    check(answer(ground, "MAVLink", A_UP, kind), "вимкніть його", kind)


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
# In the air the same for every receiver, and when the last pilot's own channels have ended («ended»): «?» is not known, so
# «Забрати» asks and «Прийняти» refuses.
AIR = {
    "RTL": "??+-??-+",  # read, and a switch can be set so: no; the drone in the middle: a question
    "relay": "??+-??-+",
    "modes": "??+-??-+",
    "nothing": ANY,
    "not read": "??+-??-+",
    "no options": "???-??-?",  # ARM has no name: also what is equal is asked about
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
    air = AIR[name] if kind == TAKE else ("--+----+" if name != "nothing" else ANY)
    ground = GROUND[name][(0, 8, 16).index(received)]
    if (
        kind == ACCEPT and received == 0
    ):  # PR 1092: all named, a live pilot's values are switches on the ground too; else none
        if options < 16:
            air = "-" * 8
        elif name in ("RTL", "relay"):
            ground = AS_READ
    assert answers == (air if armed else ground)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "more, mode, channel, read, mine, words",
    [
        ({12: 4}, 6, 12, 0, UP, Q("«RTL» (канал 12): у дрона невідомо, у вас вгорі")),
        ({10: 4}, 6, 10, UP, LOW, "«RTL» (канал 10): у дрона вгорі"),  # the last pilot holds it up over IP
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
    check(answer(drone.telemetry(), "MAVLink", channels[4:], kind), words, kind)


def test_a_px4_that_tells_eight_channels(clock):
    """It gives the count of whoever flies it, and never what stands on a channel: one more of ours is not known."""
    read = mavlink([(1, ON), (0.2, A_UP)], clock, options=0, autopilot=12)
    check(answer(read, "MAVLink", A_UP, TAKE), SAME)
    check(answer(read, "MAVLink", [*A_UP, LOW], TAKE), Q("канал 9 (для чого"))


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
        check(answer(read(clock), "MSP" if mine == [UP] * 4 else "MAVLink", mine, kind), words, kind)


def test_a_place_a_switch_can_take_needs_no_such_words(clock):
    why = answer(msp(REFUSED, False, [LOW, UP, LOW, LOW], clock), "MSP", [UP] * 4, ACCEPT)
    assert "Поставте тумблери" in why and "не можна" not in why


# --- No receiver of its own: the channels come over IP only, RC_CHANNELS counts 0 and still carries their values ---------
NAMED_ROWS = [r for r in MAV_ROWS if not r[2] and "zeros" not in r[0] and "PX4" not in r[0]]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("name, story, more, low, up", NAMED_ROWS, ids=[r[0] for r in NAMED_ROWS])
def test_an_ardupilot_without_a_receiver_is_compared_as_any_other(clock, name, story, more, low, up, kind):
    if story[0][1] not in (OFF, ON):
        story = [(1, OFF), *story]  # whose channels they are is known from its first heartbeat on
    read = mavlink(story, clock, receiver=0, **more)
    check(answer(read, "MAVLink", A_LOW, kind), low, kind)
    check(answer(read, "MAVLink", A_UP, kind), up, kind)


@pytest.mark.parametrize("left", [1500, UP])
def test_on_the_ground_only_the_live_pilots_switches_are_compared(clock, left):
    """A relay's knob the pilot left up: «Забрати» as on main, nothing is read back. «Прийняти» as with a receiver: a raised
    function must stand as his."""
    drone = mavlink([(1, OFF), (0.2, [LOW, UP, left, LOW])], clock, receiver=0, more={7: RELAY})
    check(answer(drone, "MAVLink", [LOW, UP, LOW, LOW], TAKE), "")
    check(answer(drone, "MAVLink", [LOW, UP, left, LOW], TAKE), "спрацює")
    check(answer(drone, "MAVLink", [LOW, UP, LOW, LOW], ACCEPT), "як у дрона")
    check(answer(drone, "MAVLink", [LOW, UP, left, LOW], ACCEPT), "")


def test_a_live_pilot_hands_over_a_drone_without_a_receiver(clock):
    drone = mavlink(BY_SWITCH, clock, receiver=0)
    check(answer(drone, "MAVLink", A_UP, ACCEPT, state="active"), "")
    check(
        answer(drone, "MAVLink", [UP, LOW, LOW, LOW], ACCEPT),
        "«режими польоту» (канал 6): у дрона місце 6 із 6 (2012)",
    )
    check(answer(drone, "MAVLink", A_UP, ACCEPT, throttle=1400), "Газ")
    for apart, expected in ((200, ""), (300, "канал 6")):  # the mode switch's own places, as with a receiver
        check(answer(drone, "MAVLink", [UP, UP - apart, LOW, LOW], ACCEPT), expected)


RTL = 4


@pytest.mark.parametrize(
    "aux, more, mine, expected",
    [
        (A_UP, {"options": 7}, [UP, UP, LOW, UP], NO_DATA),  # what is on channel 8 is not read yet
        ([UP, UP, 0, 0], {"options": 7}, [UP, UP, LOW, UP], NO_DATA),  # nor was it ever given to the drone
        (A_UP, {"options": 0}, A_UP, NO_DATA),
        (A_UP, {"mode": None}, [UP, LOW, LOW, LOW], NO_DATA),  # the answer about the mode channel was lost
        (A_UP, {"mode": b"MODE_CH"}, [UP, LOW, LOW, LOW], "«режими польоту» (канал 6): у дрона місце 6"),  # a rover
        ([UP, UP, 0, 0], {"more": {8: RTL}}, [UP, UP, LOW, UP], "«RTL» (канал 8): у дрона невідомо, у вас вгорі"),
        ([UP, UP, 0, 0], {"more": {8: RTL}}, A_UP, "«RTL» (канал 8): у дрона невідомо, у вас внизу"),
        (A_UP, {"options": 0, "autopilot": 12}, A_UP, NO_DATA),  # PX4 counts its channels itself
    ],
)
def test_without_a_receiver_nothing_is_missed(clock, aux, more, mine, expected):
    """A live pilot hands over («Прийняти»): what is not named, or never came, is a refusal."""
    story = [(1, OFF), (0.3, [LOW, *aux[1:]]), (0.3, aux), (0.5, ON), (0.2, aux), (0.8, ON), (0.2, aux)]
    check(answer(mavlink(story, clock, receiver=0, **more), "MAVLink", mine, ACCEPT), expected)


@pytest.mark.parametrize(
    "count, raw, shown, receiver",
    [
        (0, [1500] * 16, [1500] * 16, ""),  # this station's own ones, in a message that calls the receiver healthy
        (0, [1500] * 8 + [65535] * 8, [1500] * 8 + [0] * 8, ""),
        (0, [0] * 16, [], ""),
        (8, [1500] * 16, [1500] * 16, "8 каналів"),
        (16, [1500] * 16, [1500] * 16, "16 каналів"),
    ],
)
def test_the_stations_own_channels_are_not_a_receiver(clock, count, raw, shown, receiver):
    health = 0x10000
    drone = Ardu()
    drone.heartbeat(False)
    drone.send(drone.out.rc_channels_encode(0, count, *raw, 0, 0, 255))
    drone.send(drone.out.sys_status_encode(health, health, health, 0, 16000, 100, 90, 0, 0, 0, 0, 0, 0))
    read = drone.telemetry()
    assert read["rcChannels"] == shown and read["rcReceived"] == count
    assert ca.own_receiver(read) == receiver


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
    check(answer(drone, "MAVLink", [LOW, mine, LOW, LOW], kind), expected, kind)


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
    check(answer(drone, "MAVLink", aux, ACCEPT, stream="the last one"), NO_CHANNELS, ACCEPT)
    dead = answer(mavlink([*BY_SWITCH, (9, None)], clock), "MAVLink", aux, TAKE)
    check(dead, NO_CHANNELS)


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
    # old: where its switches stand now nobody knows
    check(answer(mavlink([*BY_SWITCH, (9, ON)], clock), "MAVLink", A_LOW, TAKE), NO_CHANNELS)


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
        self.send(self.out.rc_channels_encode(int(time.monotonic() * 1000), received, *values, 255))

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


# --- In the air: what the drone is seen to hold is never changed, and nobody is locked out ----------------------------------
# The judge: what the drone itself does with a value, from what was really set in it (``truth``), written here from the
# firmwares' own sources and never from arm_block (eighth review of PR 1085: the helper agreed with the code's own fault).
def position(us):
    """ArduPilot, RC_Channel::read_3pos_switch."""
    return "low" if us < 1200 else "high" if us > 1800 else "middle"


def six_position(us):
    """ArduPilot, RC_Channel::read_6pos_switch."""
    return 0 if us < 1231 else 1 if us < 1361 else 2 if us < 1491 else 3 if us < 1621 else 4 if us < 1750 else 5


def px4_slot(us):
    """PX4, rc_update.cpp: mode_slot."""
    value, half = max(-1.0, min(1.0, (us - 1500) / 500)), 1 / 6
    return min(6, int(((value + 1.05) * 6 + half) / 2.1 + half + 1))


def boxes(ranges, aux, us):
    """Betaflight / INAV, isRangeActive: the modes that are on."""
    return {box for box, n, lo, hi in ranges if n == aux and 900 + 25 * lo <= max(900, min(2099, us)) < 900 + 25 * hi}


# ArduPilot's options that the station names and that are plain switches, by its sources: read_3pos_switch and nothing else.
SWITCHES = {41, 153, 154, 165, 31, 4, 18, 19, 44, 46, 22, 23, 81, 85, 172, 28, 34, 35, 36, 66, 67}


def alike(read, n, a, b, far=100):
    """Does the drone do the same with both values on AUX ``n`` (0 = channel 5)? Where nothing told the station what is there,
    they must be no further apart than main allowed (100 µs); so too what ArduPilot reads as a slider, or may."""
    who, what, more = read["truth"]
    if min(a, b) < 800:
        return a == b
    near = abs(a - b) <= far
    if who == "MSP":
        linked = what is None or LINK in what or not any(box == 0 and lo < hi for box, _n, lo, hi in what)
        return (not linked or near) and (what is None or boxes(what, n, a) == boxes(what, n, b))
    if abs(a - b) <= 25:
        return True
    if who == "PX4":
        return near and px4_slot(a) == px4_slot(b)
    same = (n + 5 not in what or position(a) == position(b)) and (
        n + 5 != more["modes"] or six_position(a) == six_position(b)
    )
    told = more["read"] >= 16 if n + 5 == more["modes"] else n + 5 <= more["read"] and n + 5 in what
    told = told and what.get(n + 5) in (None, *SWITCHES)
    return same and (told or near)


def arm_is_on(read, n, us):
    who, what, _more = read["truth"]
    if us < 800:
        return False
    return 0 in boxes(what, n, us) if who == "MSP" else us >= 1200


# What a real radio can send on one channel; no switch there = 1500 for ever.
TWO_WAY, THREE_WAY, SIX_WAY = (LOW, UP), (LOW, 1500, UP), (LOW, 1295, 1425, 1555, 1685, UP)
KNOB, KNOB_200 = (LOW, 1193, 1398, 1602, 1807, UP), (1000, 1200, 1400, 1600, 1800, 2000)  # six buttons, even steps
SHORT, SHORT_3 = (1200, 1800), (1200, 1500, 1800)  # end points limited in the radio
RADIOS = [
    (TWO_WAY, TWO_WAY, TWO_WAY, TWO_WAY),
    (TWO_WAY, SIX_WAY, TWO_WAY, (1500,)),
    (THREE_WAY, THREE_WAY, (1500,), TWO_WAY),
    (TWO_WAY, (1500,), THREE_WAY, (1500,)),
    ((1000, 2000), (1000, 1500, 2000), (1000, 2000), (1000, 2000)),
    (TWO_WAY, KNOB, KNOB_200, (1500,)),
    (TWO_WAY, KNOB_200, KNOB, (1500,)),
    (SHORT, SHORT, SHORT_3, SHORT),
]


def taken(read, provider, radio, aux, kind, **more):
    """Does what the station says, as far as this radio's switches go, until the drone may be taken. On the way: a switch the
    drone holds in another place gets no silent permission, and no question while an end of a switch is that place; a question
    names the fall first; no advice leads elsewhere than the drone holds it; «Забрати» never ends in a refusal."""
    kept = provider == "MAVLink"
    values = zip(list(read.get("rcChannels") or []) + [0] * 16, list(read.get("rcHeld") or []) + [0] * 16)
    holds = [now if now > 800 or not kept else last for now, last in values][4 : 4 + len(aux)]
    if time.monotonic() - (read.get("rcChannelsAt") or 0) > (3 if kept else 8):
        holds = [0] * len(aux)
    items = {item["channel"] - 4: item for item in read.get("fcSwitches") or []}
    unnamed = not read.get("fcArmNamed")
    tried = [{v} for v in aux]
    for _ in range(12):
        why = answer(read, provider, aux, kind, **more)
        asked = isinstance(why, arm_block.Ask)
        assert not (asked and kind == ACCEPT)
        plain = {n + 5 for n, item in items.items() if item["name"] == "режими польоту"}
        about = {int(ch) for group in re.findall(r"канали? (\d+(?:, \d+)*)", why) for ch in group.split(", ")}
        assert not asked or why.startswith(FALL) or (about and about <= plain), why
        if why == "" or asked:
            for n, (theirs, ours) in enumerate(zip(holds, aux)):
                item = items.get(n, {})
                arm = any(
                    name.startswith("ARM") for name in item.get("name", "").split(", ")
                )  # PREARM is let go in flight
                if not unnamed and (
                    not item and read.get("fcSwitchesKnown") is not False or item.get("kind") == "other"
                ):
                    continue  # it is known to do nothing
                if theirs >= 800 and kept and arm and 1200 <= ours <= 1800:
                    continue  # the middle of an ArduPilot's ARM does nothing
                known = theirs >= 800 and alike(read, n, theirs, ours)
                assert known or asked, (n + 5, theirs, ours, why)
                on = arm and [arm_is_on(read, n, us) for us in (theirs, ours, LOW, UP)]
                # No question where a switch can surely be set so; about 1200 and 1800 may be the very ends of this one.
                there = (ours <= 1225, ours >= 1775)
                if arm and on[0] and not on[1]:
                    assert not any(o and not t for o, t in zip(on[2:], there)), (n + 5, theirs, ours, why)
                ends = [alike(read, n, us, theirs) for us in (LOW, UP)]
                # Nobody named ARM and nothing reads up: it may be a failsafe's own low, which is no place to send ARM to.
                unsure = unnamed and not (kept and item) and max(holds) < 1200
                if asked and not known and theirs >= 800 and not arm and ours != 1500 and not unsure:
                    assert not any(e and not t for e, t in zip(ends, there)), (n + 5, theirs, ours, why)
                if kind == TAKE and not known and (arm or unnamed and not (kept and item)):
                    assert "мотори можуть запуститися" in why, why
            return why
        if kind == ACCEPT and "лишається в пілота" in why:
            return why
        advice = {int(ch) - 5: int(us) for ch, us in re.findall(r"\(канал (\d+)\): у дрона [^()]*\((\d+)\)", why)}
        for n, value in advice.items():
            assert value == holds[n], why
        if kind == ACCEPT and any(not any(alike(read, n, holds[n], v) for v in radio[n]) for n in advice):
            return why  # this radio cannot: the pilot flies on
        if advice:
            for n in advice:  # the nearest place of this radio's switch, then the next one
                left = set(radio[n]) - tried[n]
                if not left and not kept and radio[n] == (1500,) and "«ARM" in why:
                    return why  # no ARM switch on this radio at all: its first frame would stop the motors
                if not left and kind == ACCEPT and unnamed:
                    return why  # nobody said what is there, and an edge may lie between: the pilot flies on
                assert left, (radio, aux, why)
                aux = [*aux[:n], min(left, key=lambda v: abs(v - holds[n])), *aux[n + 1 :]]
                tried[n].add(aux[n])
        elif "до хвилини" in why:
            read = {**read, "armedSaid": None}
        else:
            raise AssertionError(why)
    raise AssertionError((radio, aux, why))


def every_radio():
    return [(radio, aux) for radio in RADIOS for aux in itertools.product(*radio)]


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
    for radio, aux in every_radio():
        taken(read, "MAVLink", radio, aux, kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("row", [r for r in MSP_ROWS if "ground" not in r[0]], ids=lambda r: r[0])
def test_every_refusal_in_the_air_has_its_way_out_on_betaflight(clock, row, kind):
    _name, ranges, armed, read, _mine, _expected = row
    said = msp(ranges, armed, read, clock)
    for radio, aux in every_radio():
        taken(said, "MSP", radio, aux, kind)


KINDS = {  # every kind of controller, on its channels 5-8 whatever the drone holds
    "Betaflight": lambda c, held: (msp([ARM, ANGLE, (13, 2, 32, 48)], True, held, c), "MSP"),
    "Betaflight, ARM from the middle": lambda c, held: (msp([WIDE, TOP, ANGLE], True, held, c), "MSP"),
    "Betaflight, ARM in the middle only": lambda c, held: (msp([(0, 0, 20, 32), ANGLE], True, held, c), "MSP"),
    "Betaflight, ARM at the low end": lambda c, held: (msp([(0, 0, 0, 16), ANGLE], True, held, c), "MSP"),
    "Betaflight, a linked ARM": lambda c, held: (msp([ARM, LINK, ANGLE], True, held, c), "MSP"),
    "Betaflight, the list refused": lambda c, held: (msp(REFUSED, True, held, c), "MSP"),
    "Betaflight, no list yet": lambda c, held: (msp(NO_ANSWER, True, held, c), "MSP"),
    "INAV": lambda c, held: (msp([ARM, ANGLE], True, held, c, variant=b"INAV"), "MSP"),
    "INAV, KILLSWITCH from 1900": lambda c, held: (msp([ARM, (38, 1, 40, 48)], True, held, c, variant=b"INAV"), "MSP"),
    "INAV, a mode up to 1100": lambda c, held: (msp([ARM, (1, 1, 0, 8)], True, held, c, variant=b"INAV"), "MSP"),
    "INAV, the list refused": lambda c, held: (msp(REFUSED, True, held, c, variant=b"INAV"), "MSP"),
    "ArduPilot": lambda c, held: (mavlink(given(held), c, more={7: 4}), "MAVLink"),
    "ArduPilot, a part of the names": lambda c, held: (mavlink(given(held), c, options=5), "MAVLink"),
    "ArduPilot, no names": lambda c, held: (mavlink(given(held), c, options=0), "MAVLink"),
    "PX4": lambda c, held: (mavlink(given(held), c, options=0, autopilot=12), "MAVLink"),
}


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("name", KINDS)
def test_whatever_the_drone_holds_nobody_is_locked_out(clock, name, kind):
    """Sixth review of PR 1085: a mode at 1425, a switch in the middle: no real switch of the new radio meets it."""
    for first in (0, LOW, 1300, 1500, 1700, UP):
        for second in (0, LOW, 1193, 1425, 1500, 1807, 1950, UP):
            clock[0] += 100
            read, provider = KINDS[name](clock, [first, second, 1500, LOW])
            for radio, aux in every_radio():
                taken(read, provider, radio, aux, kind)


def test_rtl_on_channel_12_after_the_pilots_station_died(clock):
    """Fourth review of PR 1085: a receiver of 8 that goes on, the overrides over, and every press was refused."""
    drone = Ardu()
    drone.heartbeat(False)
    drone.names({5: 153, 12: 4})
    flown = [1500, 1500, 1000, 1500, UP, LOW, *[LOW] * 10]
    drone.channels(flown, 8)
    drone.heartbeat(True)
    for _ in range(10):
        clock[0] += 2
        drone.channels(flown[:8], 8)
        drone.heartbeat(True)
    assert drone.telemetry()["rcChannels"][8:] == [0] * 8 and drone.telemetry()["rcHeld"] == flown
    check(answer(drone.telemetry(), "MAVLink", flown[4:], TAKE), "")
    raised = [*flown[4:11], UP, *flown[12:]]
    check(
        answer(drone.telemetry(), "MAVLink", raised, TAKE), "«RTL» (канал 12): у дрона внизу (988), у вас вгорі (2012)"
    )


def test_what_the_channels_held_is_of_this_drone_and_this_start(clock):
    drone = Ardu()
    drone.heartbeat(True)

    def channels(boot, *values, after=0.02):
        clock[0] += after
        drone.send(drone.out.rc_channels_encode(boot, 8, *values, *[0] * (18 - len(values)), 255))
        return drone.telemetry()["rcHeld"]

    assert channels(60000, *[1500] * 9) == [1500] * 9 + [0] * 7
    assert channels(60020, *[1600] * 8, 700) == [1600] * 8 + [1500] + [0] * 7  # below 800 a switch keeps its place
    assert channels(59900, *[1600] * 8)[8] == 1500  # a packet that came late
    assert channels(1000, *[1600] * 8)[8] == 0  # the controller started anew
    assert channels(61000, *[1500] * 9)[8] == 1500
    assert channels(63900, *[1500] * 8, after=2.9)[8] == 1500
    assert channels(67000, *[1500] * 8, after=3.1)[8] == 0  # what was in between nobody saw
    assert channels(68000, *[1500] * 9)[8] == 1500
    assert channels(68100, *[1500] * 8, after=2.9)[8] == 0  # it started anew in the gap: a clock that is behind
    assert channels(70000, *[1500] * 9)[8] == 1500
    assert channels(370000, *[1500] * 8, after=300)[8] == 0
    drone.worker.forget_controller()
    assert drone.telemetry()["rcHeld"] is None


# --- Fifth review of PR 1085 --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("arm", [153, 165])
def test_a_reversed_arm_is_left_where_the_drone_holds_it(clock, arm, kind):
    """RC5_REVERSED=1: on is low, and the station does not read it. «Увімкніть ARM» would have stopped the motors."""
    flown = [(1, [UP, UP, LOW, LOW]), (0.5, OFF), (0.3, [LOW, UP, LOW, LOW]), (0.5, ON), (0.2, [LOW, UP, LOW, LOW])]
    read = mavlink(flown, clock, arm=None, more={5: arm})
    for mine in (A_LOW, A_UP):
        why = answer(read, "MAVLink", mine, kind)
        check(why, Q("(канал 5): у дрона внизу"), kind)
        assert why.startswith(FALL) if kind == TAKE else "мотори зупиняться" in why
        assert ("мотори можуть запуститися" in why or "мотори запустяться" in why) and "вимкніть" not in why
    up = mavlink(BY_SWITCH, clock, arm=None, more={5: arm})
    check(answer(up, "MAVLink", A_LOW, kind), "(канал 5): у дрона вгорі (2012), у вас внизу (988)", kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
def test_an_arm_at_the_low_end_of_a_betaflight_switch(clock, kind):
    read = msp([(0, 0, 0, 16), ANGLE], True, [LOW, UP, 1500, 1500], clock)
    check(answer(read, "MSP", [UP, UP, 1500, 1500], kind), "«ARM» (канал 5): у дрона внизу (988), у вас вгорі", kind)
    check(answer(read, "MSP", [LOW, UP, 1500, 1500], kind), "", kind)
    check(answer(read, "MSP", [1100, UP, 1500, 1500], kind), "", kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "read, mine, expected",
    [
        (1300, 1420, Q("у дрона місце 2 із 6")),
        (1300, 1235, ""),  # 65 µs apart, one mode
        (1355, 1365, ""),  # a hair over the edge
        (LOW, 1100, ""),
        (UP, 1500, Q("у вас місце 4 із 6")),
    ],
)
def test_the_mode_channel_has_six_places(clock, read, mine, expected, kind):
    drone = mavlink(given([UP, read, 0, 0]), clock)
    check(answer(drone, "MAVLink", [UP, mine, LOW, LOW], kind), expected, kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "read, mine, expected", [(LOW, 1100, ""), (1100, LOW, ""), (1900, UP, ""), (LOW, 1300, "канал 8")]
)
def test_a_switch_is_compared_by_its_place(clock, read, mine, expected, kind):
    drone = mavlink(given([UP, UP, LOW, read]), clock, more={8: 4})
    check(answer(drone, "MAVLink", [UP, UP, LOW, mine], kind), expected, kind)


def test_a_radio_that_has_no_such_switch(clock):
    """It sends about 1500: asked, since nothing can be set there. A switch that is there is set as the drone's."""
    drone = mavlink(given([UP, UP, LOW, LOW]), clock, more={8: 4})
    for mine in (1480, 1500, 1520, 1525, UP):
        why = answer(drone, "MAVLink", [UP, UP, LOW, mine], TAKE)
        check(why, Q("«RTL» (канал 8)") if mine <= 1520 else "«RTL» (канал 8)")
        assert mine > 1520 or "спершу поставте його, як у дрона" in why  # … or it stands in the middle
        check(answer(drone, "MAVLink", [UP, UP, LOW, mine], ACCEPT), "«RTL» (канал 8)")
    for read in (msp(REFUSED, True, A_UP, clock), msp([ARM], True, A_UP, clock)):
        named = bool(read.get("fcSwitches"))  # a Betaflight's ARM in the middle stops the motors: no question
        check(
            answer(read, "MSP", [1500, *A_UP[1:]], TAKE),
            "«ARM» (канал 5): у дрона вгорі" if named else Q("канал 5 (для чого"),
        )


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("silent", [2.5, 4, 59])
def test_a_drone_that_has_just_said_disarmed_is_never_started(clock, silent, kind):
    """On the ground, its heartbeats lost: a question would start the motors by a second press."""
    for options in (16, 3, 0):
        read = mavlink([(1, [LOW] * 4), (0.5, OFF), (silent, [LOW] * 4)], clock, options=options)
        why = answer(read, "MAVLink", [UP, LOW, LOW, LOW], kind)
        assert "Щойно мотори були вимкнені" in why and not isinstance(why, arm_block.Ask), why
    read = msp([ARM, ANGLE], False, [LOW] * 4, clock)
    clock[0] += silent
    check(answer({**read, "armed": None}, "MSP", [UP, LOW, LOW, LOW], kind), "Щойно мотори були вимкнені")
    clock[0] += 61 - silent
    check(answer({**read, "armed": None}, "MSP", [UP, LOW, LOW, LOW], TAKE), NOT_TOLD)


def test_it_said_armed_after_that(clock):
    read = mavlink([(1, [LOW] * 4), (0.5, OFF), (0.5, [LOW] * 4), (0.5, ON), (4, [LOW] * 4)], clock)
    assert read["armed"] is None and read["armedSaid"] is True
    check(answer(read, "MAVLink", [UP, LOW, LOW, LOW], TAKE), NOT_TOLD)


@pytest.mark.parametrize("quiet", [4, 300])
def test_after_a_gap_nobody_knows_where_its_switches_stand(clock, quiet):
    """The last pilot may have moved them meanwhile."""
    drone = mavlink([*given(A_UP), (quiet, ON), (0.2, ZERO)], clock)
    for kind in (ACCEPT, TAKE):
        check(answer(drone, "MAVLink", A_UP, kind), Q("«ARM» (канал 5): у дрона невідомо"), kind)


def test_the_names_are_waited_for_a_few_seconds_only(clock):
    read = mavlink([(1, ON), (0.2, [LOW] * 4)], clock, options=3)
    for kind in (ACCEPT, TAKE):
        check(answer(read, "MAVLink", [LOW] * 4, kind, waited=4.9), "зачекайте кілька секунд")
    check(answer(read, "MAVLink", [LOW] * 4, TAKE, waited=5.1), UNKNOWN)
    up = mavlink(BY_SWITCH, clock, options=3)
    check(answer(up, "MAVLink", A_LOW, TAKE, waited=0), "(канал 5): у дрона вгорі")


def test_the_mode_it_flies_in_is_named(clock):
    """A failsafe's RTL goes on while the mode switch stands where it stood; another place ends it."""
    read = {**mavlink(given([UP, 0, 0, 0]), clock), "flightMode": "RTL"}
    why = answer(read, "MAVLink", A_UP, TAKE)
    assert "Зараз режим RTL" in why and "(місце 6 із 6)" in why
    check(answer({**mavlink(given(A_UP), clock), "flightMode": "RTL"}, "MAVLink", A_UP, TAKE), "")


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
def test_a_rover_armed_by_the_stick_with_todays_agent(clock, kind):
    """Its agent does not ask for MODE_CH: the list is never whole, but every switch that arms is in it."""
    read = mavlink(BY_STICK, clock, arm=None, mode=None)
    assert read["fcArmNamed"] is True and read["fcSwitchesKnown"] is False
    check(answer(read, "MAVLink", A_LOW, kind), "", kind)
    check(answer(read, "MAVLink", [LOW] * 4, kind), "канал 6", kind)
    joined = mavlink([(1, ON), (0.2, [LOW] * 4)], clock, arm=None, mode=None)
    check(answer(joined, "MAVLink", [LOW] * 4, kind), "", kind)


# --- Sixth review of PR 1085 --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
def test_the_middle_of_an_ardupilots_arm_switch_does_nothing(clock, kind):
    """do_aux_function_armdisarm: HIGH arms, LOW disarms, MIDDLE nothing."""
    check(answer(mavlink(given(A_UP), clock), "MAVLink", [1500, UP, LOW, LOW], kind), "", kind)
    middle = mavlink(given([1500, UP, LOW, LOW]), clock)
    check(answer(middle, "MAVLink", [1500, UP, LOW, LOW], kind), "", kind)
    check(answer(middle, "MAVLink", A_LOW, kind), "«ARM» (канал 5): у дрона посередині (1500), у вас внизу", kind)
    # High: nothing too, but a reversed switch (not read) would stop the motors: said, and the person decides.
    check(answer(middle, "MAVLink", A_UP, kind), Q("«ARM» (канал 5): у дрона посередині"), kind)
    check(answer(mavlink(BY_STICK, clock), "MAVLink", [1500, UP, LOW, LOW], kind), "", kind)


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("variant", [b"BTFL", b"INAV"])
def test_a_betaflight_arm_no_real_switch_can_meet(clock, variant, kind):
    middle = msp([(0, 0, 20, 32)], True, [1500] * 4, clock, variant)  # on from 1400 to 1700
    for mine in (LOW, UP):
        why = answer(middle, "MSP", [mine, *OWN[1:]], kind)
        check(why, Q("«ARM» (канал 5): у дрона посередині"), kind)
        assert kind == ACCEPT or why.startswith(FALL)
    wide = msp([(0, 0, 20, 48)], True, [1500] * 4, clock, variant)
    check(answer(wide, "MSP", [LOW, *OWN[1:]], TAKE), "«ARM» (канал 5): у дрона посередині (1500), у вас внизу (988)")
    check(answer(wide, "MSP", [UP, *OWN[1:]], kind), "", kind)  # on with both, and nothing else is there
    top = msp([(0, 0, 40, 48)], True, [UP, *OWN[1:]], clock, variant)  # from 1900: a radio whose top is 1890
    check(answer(top, "MSP", [1890, *OWN[1:]], kind), Q("(канал 5)"), kind)


@pytest.mark.parametrize(
    "read, provider",
    [
        (lambda c, tail: mavlink([(1, ON), (0.2, [UP, *tail])], c, options=0, autopilot=12), "MAVLink"),
        (lambda c, tail: mavlink([(1, ON), (0.2, [UP, *tail])], c, options=0), "MAVLink"),
        (lambda c, tail: mavlink([(1, ON), (0.2, [UP, *tail])], c, options=4), "MAVLink"),
        (lambda c, tail: msp(REFUSED, True, [UP, *tail][:4], c), "MSP"),
        (lambda c, tail: msp([LINK, ANGLE], True, [UP, *tail][:4], c), "MSP"),
    ],
    ids=["PX4", "ArduPilot, no names", "ArduPilot, a part", "Betaflight, refused", "Betaflight, linked"],
)
@pytest.mark.parametrize("zeros", [0, 8])
def test_a_channel_the_drone_never_had_is_never_taken_silently(clock, read, provider, zeros):
    """A kill switch on channel 12 of a PX4, flown by a radio of 8: «Прийняти» gave it to a radio of 16 without a word."""
    drone = read(clock, [LOW, LOW, LOW, *[0] * zeros])
    for kill in (LOW, 1500, UP):
        mine = [UP, LOW, LOW, LOW, *[LOW] * 3, kill, *[LOW] * 4]
        for kind in (ACCEPT, TAKE):
            check(answer(drone, provider, mine, kind), Q("у дрона невідомо"), kind)
    check(answer(drone, provider, [UP, LOW, LOW, LOW], ACCEPT), "")


# --- Seventh review of PR 1085 ------------------------------------------------------------------------------------------
def one_function(clock, variant, function, held):
    """A drone in the air with ``function`` on channel 7, held there at ``held``, and ARM on channel 5."""
    if variant == "ArduPilot":
        return mavlink(given([UP, UP, held, 0]), clock, more={7: function}), "MAVLink"
    return msp([ARM, (function, 2, 32, 48)], True, [UP, UP, held, LOW], clock, variant), "MSP"


DANGEROUS = [
    *(("ArduPilot", n) for n in (31, 81, 32, 22, 23, 179)),
    (b"INAV", 38),
    (b"INAV", 27),
    (b"BTFL", 27),
]


@pytest.mark.parametrize("variant, function", DANGEROUS)
def test_a_switch_that_stops_the_motors_is_never_just_a_question(clock, variant, function):
    """«Забрати» spoke of the flight mode only, whatever the function did. A Betaflight / INAV told its range, from 1700: its
    middle is as off as its low end."""
    told = variant != "ArduPilot"
    for held, mine, words in (
        (LOW, UP, "(канал 7): у дрона внизу (988), у вас вгорі (2012)"),
        (UP, LOW, "(канал 7): у дрона вгорі (2012), у вас внизу (988)"),
        (LOW, 2000, "(канал 7): у дрона внизу"),
        (UP, 1000, "(канал 7): у дрона вгорі"),
        (LOW, 1000, ""),
        (UP, 2000, ""),
        (LOW, 1500, "" if told else Q("(канал 7): у дрона внизу")),
        (UP, 1500, Q("(канал 7): у дрона вгорі")),
        (1500, LOW, "" if told else Q("(канал 7): у дрона посередині")),
        (1500, UP, "(канал 7): у дрона посередині (1500)" if told else Q("(канал 7): у дрона посередині")),
        (0, LOW, Q("(канал 7): у дрона невідомо, у вас внизу")),
        (0, UP, Q("(канал 7): у дрона невідомо, у вас вгорі")),
        (0, 1500, Q("(канал 7): у дрона невідомо")),
    ):
        read, provider = one_function(clock, variant, function, held)
        for kind in (ACCEPT, TAKE):
            why = answer({**read, "flightMode": "LOITER"}, provider, [UP, UP, mine, LOW], kind)
            check(why, words, kind)
            assert not isinstance(why, arm_block.Ask) or why.startswith(FALL + " "), why
    assert "«функція" not in str(read["fcSwitches"])


EVERY = {  # every number the station knows, and one it does not
    "ArduPilot": [*sorted({*fc_switches.ARDU_NAMES} | fc_switches.ARDU_ARM), 208, 250],
    b"BTFL": [*fc_switches.BTFL_BOXES, 99],
    b"INAV": [*fc_switches.INAV_BOXES, 99],
}


@pytest.mark.parametrize("variant, function", [(v, n) for v, numbers in EVERY.items() for n in numbers])
def test_every_function_has_its_way_out_and_says_what_may_happen(clock, variant, function):
    for held in (0, LOW, 1000, 1300, 1500, 1700, 2000, UP):
        clock[0] += 100
        read, provider = one_function(clock, variant, function, held)
        for radio, aux in every_radio():
            if aux[0] > 1900 and aux[1] > 1900:  # the switch on channel 7 alone; the others are the other tests'
                for kind in (ACCEPT, TAKE):
                    taken(read, provider, radio, aux, kind)


def test_the_flight_modes_alone_speak_of_the_mode(clock):
    """Another function on that channel, or a switch besides it: the fall first."""
    for more, drone, mine, fall in (
        ({}, [UP, 1425, LOW, LOW], [UP, LOW, LOW, LOW], False),
        ({}, [UP, UP, LOW, LOW], [UP, 1500, LOW, LOW], False),
        ({}, [UP, 0, LOW, LOW], [UP, UP, LOW, LOW], False),
        ({6: 31}, [UP, 1425, LOW, LOW], [UP, LOW, LOW, LOW], True),
        ({7: 31}, [UP, 1425, 1500, LOW], [UP, LOW, LOW, LOW], True),
    ):
        read = {**mavlink(given(drone), clock, more=more), "flightMode": "LOITER"}
        why = answer(read, "MAVLink", mine, TAKE)
        check(why, Q("Зараз режим LOITER"))
        assert why.startswith(FALL) is fall, why
    check(answer(mavlink(given(A_UP), clock), "MAVLink", [UP, LOW, LOW, LOW], TAKE), "місце 6 із 6 (2012)")


# --- Eighth review of PR 1085 -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("button_5, button_6", [(1807, UP), (1800, 2000)])
def test_the_next_button_of_a_knob_is_not_the_same_place(clock, button_5, button_6):
    """INAV's KILLSWITCH from 1900: the drone held button 5, the new radio stands on button 6, and nobody said a word."""
    drone = msp([ARM, (38, 2, 40, 48)], True, [UP, UP, button_5, LOW], clock, b"INAV")
    for kind in (ACCEPT, TAKE):
        why = answer(drone, "MSP", [UP, UP, button_6, LOW], kind)
        check(why, "«KILLSWITCH» (канал 7): у дрона ", kind)
        check(answer(drone, "MSP", [UP, UP, button_5, LOW], kind), "", kind)
    held = msp([ARM, (38, 2, 40, 48)], True, [UP, UP, button_6, LOW], clock, b"INAV")
    check(answer(held, "MSP", [UP, UP, button_5, LOW], ACCEPT), "«KILLSWITCH» (канал 7)")


def test_a_radio_with_short_end_points_is_not_locked_out(clock):
    """1800 is all its switch can give, and button 5 of a knob is there too: a question, which says to set it further."""
    drone = msp([ARM, (38, 2, 40, 48)], True, [UP, UP, UP, LOW], clock, b"INAV")
    why = answer(drone, "MSP", [UP, UP, 1800, LOW], TAKE)
    check(why, Q("«KILLSWITCH» (канал 7): у дрона вгорі, у вас посередині"))
    assert why.startswith(FALL) and "спершу поставте його, як у дрона" in why
    check(answer(drone, "MSP", [UP, UP, 1600, LOW], TAKE), "(канал 7): у дрона вгорі (2012), у вас посередині (1600)")


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "ranges, theirs, ours, same",
    [
        ((38, 2, 40, 48), 1850, 1950, False),  # within main's 100 µs, across 1900
        ((38, 2, 40, 48), 1850, LOW, True),  # off and off
        ((38, 2, 40, 48), 1899, 1900, False),
        ((1, 2, 0, 8), LOW, 1099, True),
        ((1, 2, 0, 8), 1099, 1100, False),
        ((1, 2, 32, 48), LOW, 1100, True),
        ((13, 2, 32, 48), LOW, UP, True),  # a beeper is no mode: as on main
    ],
)
def test_a_named_mode_is_compared_by_its_own_range(clock, ranges, theirs, ours, same, kind):
    drone = msp([ARM, ranges], True, [UP, UP, theirs, LOW], clock, b"INAV")
    why = answer(drone, "MSP", [UP, UP, ours, LOW], kind)
    assert (why == "") is same, why


def test_places_called_alike_say_their_values(clock):
    drone = msp([ARM, (38, 2, 40, 48)], True, [UP, UP, 1850, LOW], clock, b"INAV")
    assert "у дрона вгорі (1850), у вас вгорі (1950)" in answer(drone, "MSP", [UP, UP, 1950, LOW], ACCEPT)
    drone = msp([ARM, (38, 2, 40, 48)], True, [UP, UP, 2000, LOW], clock, b"INAV")
    assert "у дрона вгорі (2000), у вас вгорі (1850)" in answer(drone, "MSP", [UP, UP, 1850, LOW], TAKE)


@pytest.mark.parametrize("before, now, same", [(1500, 1525, True), (1500, 1526, False), (LOW, 1193, False)])
def test_an_answer_holds_while_no_switch_was_moved(before, now, same):
    assert arm_block.unmoved([1500] * 4 + [before], [1000] * 4 + [now]) is same


GRID = (*range(LOW, UP + 1, 32), 1193, 1199, 1200, 1230, 1231, 1398, 1602, 1750, 1800, 1801, 1807, 1899, 1900, 2000)
READS = {  # channel 7: what stands there, and how much of it the station was told
    "INAV, KILLSWITCH from 1900": lambda c, us: (
        msp([ARM, (38, 2, 40, 48)], True, [UP, UP, us, LOW], c, b"INAV"),
        "MSP",
    ),
    "INAV, up to 1100": lambda c, us: (msp([ARM, (1, 2, 0, 8)], True, [UP, UP, us, LOW], c, b"INAV"), "MSP"),
    "Betaflight, two modes": lambda c, us: (
        msp([ARM, (1, 2, 16, 28), (2, 2, 28, 48)], True, [UP, UP, us, LOW], c),
        "MSP",
    ),
    "Betaflight, a linked ARM": lambda c, us: (msp([LINK, (1, 2, 32, 48)], True, [UP, UP, us, LOW], c), "MSP"),
    "Betaflight, refused": lambda c, us: (msp(REFUSED, True, [UP, UP, us, LOW], c), "MSP"),
    "ArduPilot, RTL": lambda c, us: (mavlink(given([UP, UP, us, LOW]), c, more={7: 4}), "MAVLink"),
    "ArduPilot, flaps": lambda c, us: (mavlink(given([UP, UP, us, LOW]), c, more={7: 208}), "MAVLink"),
    "ArduPilot, not read": lambda c, us: (mavlink(given([UP, UP, us, LOW]), c, more={7: 31}, options=5), "MAVLink"),
    "PX4": lambda c, us: (mavlink(given([UP, UP, us, LOW]), c, options=0, autopilot=12), "MAVLink"),
}


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("name", READS)
def test_what_main_refused_for_another_value_is_never_silent(clock, name, kind):
    """Main refused what was more than 100 µs apart. Silent here is only what the drone takes for the very same, and that
    is looked at also within the 100 µs."""
    allowed = 0
    for theirs in GRID:
        clock[0] += 100
        read, provider = READS[name](clock, theirs)
        for ours in GRID:
            if answer(read, provider, [UP, UP, ours, LOW], kind) == "":
                allowed += 1
                assert alike(read, 2, theirs, ours), (theirs, ours)
    assert allowed >= len(GRID) or kind == TAKE, allowed


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
def test_another_function_on_the_mode_channel_has_its_own_places(clock, kind):
    """1160 and 1215 are one of the six flight modes, and two places of the motor stop that stands there too."""
    drone = mavlink(given([UP, 1160, LOW, LOW]), clock, more={6: 31})
    assert answer(drone, "MAVLink", [UP, 1215, LOW, LOW], kind) != ""
    check(answer(mavlink(given([UP, 1160, LOW, LOW]), clock), "MAVLink", [UP, 1215, LOW, LOW], kind), "", kind)


# --- The pilot is gone: an ArduPilot without a receiver goes on showing his last values, for ever -------------------------
def left_alone(clock, failsafe, throttle=1600, seconds=26, receiver=0, release=False, options=None, count=16):
    """He flew with ARM up at ``throttle`` and his frames ended. ``failsafe``: the parameter that says what it does then."""
    drone = Ardu()
    drone.heartbeat(False)
    drone.names({5: 153, **(options or {})}, count)
    for name, value in failsafe.items():
        drone.send(drone.out.param_value_encode(name.encode(), value, mav.MAV_PARAM_TYPE_INT16, 900, 1))
    flown = [1500, 1500, throttle, 1500, UP, *[LOW] * 11]
    for _ in range(seconds + 1):  # RC_Channels::read_input returns before it changes anything
        drone.channels(flown, receiver)
        drone.heartbeat(True)
        clock[0] += 1
    if release:  # Copter 4.0.7 after an override of 0: it reads a receiver it does not have
        drone.channels([0] * 16, receiver)
    return drone.telemetry(), flown[4:]


GAS = "останній у дрона (1600)"
GOES_ON = [{"FS_THR_ENABLE": 0}, {"THR_FAILSAFE": 0}, {"THR_FAILSAFE": 2}, {}]  # copter and rover, plane, not read
COMES_BACK = [{"FS_THR_ENABLE": 1}, {"FS_THR_ENABLE": 3}, {"THR_FAILSAFE": 1}]


@pytest.mark.parametrize("release", [False, True])
@pytest.mark.parametrize("failsafe", GOES_ON + COMES_BACK, ids=str)
def test_the_last_throttle_of_a_pilot_who_is_gone(clock, failsafe, release):
    """Review of PR 1092: with FS_THR_ENABLE 0 the copter flies on at 1600, and the new pilot's first frame gives it 1000."""
    read, aux = left_alone(clock, failsafe, release=release)
    assert read["rcReceived"] == 0 and read["fcArmNamed"] is True
    for mine, word in ((1000, "менше"), (1480, "менше"), (1520, ""), (1600, ""), (1690, ""), (1800, "більше")):
        why = answer(read, "MAVLink", aux, TAKE, throttle=mine)
        asked = bool(word) and failsafe in GOES_ON
        check(why, Q(GAS) if asked else "")
        assert not asked or (why.startswith(FALL) and word in why), why
        # Somebody still gives it those values («Тримати»): a throttle that can be met is asked for, as on main.
        for state in ("hold", "active"):
            check(answer(read, "MAVLink", aux, TAKE, throttle=mine, state=state), word and "Газ на вашому пульті")


OVERRIDE, OVERRIDE_ALWAYS, OVERRIDE_LINKED = (
    (50, 3, 32, 48),
    (50, 0, 0, 48),
    (50, 0, 0, 0),
)  # on channel 8; always; a link


@pytest.mark.parametrize(
    "variant, version, box, asked",
    [
        (b"BTFL", (4, 3, 2), OVERRIDE, True),
        (b"BTFL", (4, 5, 1), OVERRIDE, True),
        (b"BTFL", (25, 12, 5), OVERRIDE_ALWAYS, True),
        (b"BTFL", (), OVERRIDE, True),  # the version is not read yet
        (b"BTFL", (4, 5, 1), OVERRIDE_LINKED, True),  # on or not: nobody says
        (b"EMUF", (0, 4, 3), OVERRIDE, True),  # a firmware nobody knows
        (b"BTFL", (26, 6, 1), OVERRIDE, False),  # rxMspIsRcChannelFresh drops them after 300 ms
        (b"BTFL", (4, 5, 1), ANGLE, False),  # no such mode: its failsafe acts
        (b"INAV", (8, 0, 1), OVERRIDE, False),
    ],
)
def test_the_last_throttle_a_betaflight_keeps_by_msp_override(clock, variant, version, box, asked):
    """NEW 12: rxMspOverrideReadRawRc gives the last MSP value whatever its age: the drone flies on at 1600."""
    aux = [UP, LOW, LOW, UP]
    drone = msp([ARM, box, ANGLE], True, aux, clock, variant, version, throttle=1600)
    for mine, word in ((1000, "менше"), (1520, ""), (1690, ""), (1800, "більше")):
        why = answer(drone, "MSP", aux, TAKE, throttle=mine)
        check(why, Q(GAS) if word and asked else "")
        assert not (word and asked) or (why.startswith(FALL) and word in why), why
        # As on main: «Прийняти», and «Забрати» while the camera still gives the drone the last frame.
        check(answer(drone, "MSP", aux, ACCEPT, throttle=mine), word and "Газ на вашому пульті", ACCEPT)
        check(answer(drone, "MSP", aux, TAKE, throttle=mine, state="hold"), word and "Газ на вашому пульті")


def test_msp_override_says_nothing_where_the_channels_go_by_crsf(clock):
    """The same drone, its sticks through its CRSF input: a receiver that fell silent, its failsafe acts."""
    aux = [UP, LOW, LOW, UP]
    drone = msp([ARM, OVERRIDE, ANGLE], True, aux, clock, version=(4, 5, 1), throttle=1600)
    by_crsf = {
        "port": "/dev/ttyS3",
        "baud": 115200,
        "protocol": "MSP",
        "rc": {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"},
    }
    check(answer(drone, "MSP", aux, TAKE, link=by_crsf), "")
    check(answer(drone, "MSP", aux, TAKE, link={**by_crsf, "rc": None}), Q(GAS))


def test_the_last_throttle_is_asked_about_after_the_switches(clock):
    """Every switch that can be set comes first, and the names still on their way."""
    read, aux = left_alone(clock, {"FS_THR_ENABLE": 0})
    check(answer(read, "MAVLink", [LOW, *aux[1:]], TAKE, throttle=1000), "«ARM» (канал 5): у дрона вгорі")
    read, aux = left_alone(clock, {"FS_THR_ENABLE": 0}, options={6: 4}, count=6)
    check(answer(read, "MAVLink", aux, TAKE, throttle=1000, waited=0), "зачекайте кілька секунд")
    check(answer(read, "MAVLink", aux, TAKE, throttle=1000), Q(GAS))
    # The flight modes' channel alone speaks of the mode only; with the throttle it is a fall again.
    read, aux = left_alone(clock, {"FS_THR_ENABLE": 0})
    for throttle, fall in ((1600, False), (1000, True)):
        why = answer(read, "MAVLink", [aux[0], 1500, *aux[2:]], TAKE, throttle=throttle)
        check(why, Q("режими польоту"))
        assert why.startswith(FALL) is fall, why


def test_the_last_throttle_of_a_drone_with_its_own_receiver_is_its_own(clock):
    """There the values come from the receiver after the overrides end: as on main."""
    read, aux = left_alone(clock, {"FS_THR_ENABLE": 0}, receiver=16)
    check(answer(read, "MAVLink", aux, TAKE, throttle=1000), "")


def test_the_switches_of_a_pilot_who_is_gone_stay_where_he_left_them(clock):
    """The frozen values are the places themselves (read_aux, read_mode_switch), so they are compared like a live pilot's."""
    read, aux = left_alone(clock, {"FS_THR_ENABLE": 1}, options={12: 31})
    check(answer(read, "MAVLink", aux, TAKE, throttle=1000), "")
    stop = [*aux[:7], UP, *aux[8:]]
    check(answer(read, "MAVLink", stop, TAKE, throttle=1000), "(канал 12): у дрона внизу (988), у вас вгорі (2012)")


# --- Ninth review of PR 1085 --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind, receiver", [(ACCEPT, True), (TAKE, False)])
@pytest.mark.parametrize("function", [32, 45, 179, 201, 208, 209, 213, 219, 220, 250, 300, 311])
def test_a_slider_is_compared_by_its_value(clock, function, kind, receiver):
    """ArduPilot moves the flaps, the forward motor or the winch by every value: 1400 and 1790 are 40 % apart, though they are
    one place of a switch."""
    drone = mavlink(given([UP, UP, 1400, LOW]), clock, more={7: function}, receiver=receiver)
    for ours, place in ((1790, "посередині (1790)"), (1280, "посередині (1280)"), (UP, "вгорі (2012)")):
        why = answer(drone, "MAVLink", [UP, UP, ours, LOW], kind)
        words = f"(канал 7): у дрона посередині (1400), у вас {place}"
        check(why, words if kind == ACCEPT else Q(words), kind)
        assert kind == ACCEPT or "спершу поставте його, як у дрона" in why, why
    for ours in (1310, 1400, 1490):
        assert answer(drone, "MAVLink", [UP, UP, ours, LOW], kind) == ""


@pytest.mark.parametrize("kind, receiver", [(ACCEPT, True), (TAKE, False)])
def test_a_switch_is_still_compared_by_its_place(clock, kind, receiver):
    """RTL and the motor stop, 1400 and 1790; also together with the flight modes, where a slider may stand too."""
    drone = mavlink(given([UP, UP, 1400, 1100]), clock, more={7: 4, 8: 31}, receiver=receiver)
    assert answer(drone, "MAVLink", [UP, UP, 1790, LOW], kind) == ""
    for function, same in ((31, True), (208, False)):
        clock[0] += 100
        drone = mavlink(given([UP, 1240, LOW, LOW]), clock, more={6: function}, receiver=receiver)
        assert (answer(drone, "MAVLink", [UP, 1355, LOW, LOW], kind) == "") is same


@pytest.mark.parametrize(
    "knob, channel", [({"TUNE": 4}, 6), ({"TUNE_CHAN": 7}, 7), ({"ICE_START_CHAN": 7}, 7)], ids=str
)
@pytest.mark.parametrize("kind, receiver", [(ACCEPT, 16), (TAKE, 0)])
def test_a_knob_read_by_its_own_parameter_is_compared_by_its_value(clock, knob, channel, kind, receiver):
    """NEW 13: the new pilot's first frame would change a gain, or the engine, in the air."""
    drone, aux = left_alone(clock, {"FLTMODE_CH": 8, **knob}, receiver=receiver)
    assert drone["fcSwitchesKnown"] is True
    drone["rcChannels"][channel - 1] = 1400
    for ours, apart in ((1400, False), (1490, False), (1310, False), (1700, True), (1290, True), (UP, True)):
        mine = [*aux]
        mine[channel - 5] = ours
        why = answer(drone, "MAVLink", mine, kind, throttle=1600)
        assert (f"(канал {channel}): у дрона посередині (1400)" in why) is apart and bool(why) is apart, (ours, why)
        assert isinstance(why, arm_block.Ask) is apart, why


@pytest.mark.parametrize("held", [988, 1500])
@pytest.mark.parametrize("vehicle", [{"TUNE": 4}, {"TUNE_CHAN": 6}, {"ICE_START_CHAN": 6}], ids=str)
def test_a_radio_without_the_knob_can_take_the_drone(clock, vehicle, held):
    """Review of 98adfcdf: the knob at 1300, the new radio sends the same value for ever: «Прийняти» was refused for ever."""
    drone, aux = left_alone(clock, {"FLTMODE_CH": 8, **vehicle}, receiver=16)
    drone["rcChannels"][5] = 1300
    mine = [aux[0], held, *aux[2:]]
    why = answer(drone, "MAVLink", mine, ACCEPT, throttle=1600)
    assert isinstance(why, arm_block.Ask), why
    assert "(канал 6): у дрона посередині (1300), у вас" in why and "можуть змінитися" in why and "ще раз" in why
    assert why.what == {(5, drone["fcSwitches"][1]["name"])}
    # A switch that stands otherwise, or another throttle, refuses as ever, knob or no knob.
    for other, gas in (([LOW, *mine[1:]], 1600), (mine, 1000), ([*mine[:3], UP, *mine[4:]], 1600)):
        refused = answer(drone, "MAVLink", other, ACCEPT, throttle=gas)
        assert refused and not isinstance(refused, arm_block.Ask), refused
    drone["rcChannels"][5] = UP  # «Забрати»: nobody else steers, a question too
    check(answer({**drone, "rcReceived": 0}, "MAVLink", mine, TAKE, throttle=1600), Q("(канал 6): у дрона вгорі"))


@pytest.mark.parametrize("held, asked", [(988, False), (1500, True), (UP, True)])
@pytest.mark.parametrize("kind, word", [(ACCEPT, "прийняти"), (TAKE, "взяти")])
def test_the_engines_channel_on_the_ground(clock, kind, word, held, asked):
    """ICE_START_CHAN starts the engine with the motors off: said, and never a refusal without end."""
    drone, aux = left_alone(clock, {"FLTMODE_CH": 8, "ICE_START_CHAN": 6}, receiver=16)
    drone["armed"] = False
    drone["rcChannels"][4] = LOW
    why = answer(drone, "MAVLink", [LOW, held, *aux[2:]], kind)
    check(why, Q("Двигун може запуститися") if asked else "", TAKE)
    assert not asked or ("«запуск двигуна» (канал 6)" in why and f"Усе одно {word}" in why), why


def test_a_knobs_channel_whose_function_was_not_read_may_be_arm(clock):
    """RC6_OPTION is missing: it may be 153, and the knob's parameter takes nothing of that care away."""
    knob = {"channel": 5, "name": fc_switches.KNOB, "kind": "mode", "block": True, "slide": True, "knob": "only"}
    arm = {"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1800, 2101]]}
    flying, mine = [1500, 1500, 1000, 1500, LOW, LOW], [1500, 1500, 1000, 1500, LOW, UP]
    for armed in (False, True):
        drone = [*flying[:4], UP if armed else LOW, LOW]
        ours = [*mine[:4], drone[4], UP]
        about = {"whole": False, "kept": True, "arm_named": False}
        plain = arm_block.handover_why(ours, drone, [arm], armed, **about)
        assert plain and not isinstance(plain, arm_block.Ask)
        why = arm_block.handover_why(ours, drone, [arm, knob], armed, **about)
        assert why and not isinstance(why, arm_block.Ask), why


COPTER, PLANE, ROVER = {"FS_THR_ENABLE": 1}, {"THR_FAILSAFE": 1}, {"FS_THR_ENABLE": 1, "MODE_CH": 8}
WHAT_FOR = "(для чого — невідомо)"


@pytest.mark.parametrize(
    "vehicle, channel, options, asked",
    [
        (COPTER, 6, {}, True),  # TUNE up to 4.5: always channel 6, and only without an option there
        (COPTER, 6, {6: 4}, False),  # the channel has a function: compared by it (here the same place)
        ({**COPTER, "TUNE": 0}, 6, {}, False),  # read, and nobody turns anything there
        (COPTER, 9, {}, False),  # nobody turns anything there
        (PLANE, 9, {}, True),  # TUNE_CHAN, ICE_START_CHAN: any channel
        ({**PLANE, "TUNE_CHAN": 0}, 9, {}, True),
        ({**PLANE, "TUNE_CHAN": 0, "ICE_START_CHAN": 0}, 9, {}, False),
        (ROVER, 6, {}, False),
        ({}, 6, {}, False),  # which vehicle it is was not read
    ],
)
def test_a_knob_no_option_tells_of_is_asked_about(clock, vehicle, channel, options, asked):
    """NEW 13: a gain or the engine's start on a channel without an RCn_OPTION changes in the air by the first frame."""
    drone, aux = left_alone(clock, {**vehicle, "FLTMODE_CH": 8}, options=options)
    assert drone["fcSwitchesKnown"] is True and drone["fcArmNamed"] is True
    drone["rcChannels"][channel - 1] = 1400
    for ours, far in (
        (1400, False),
        (1490, False),
        (1310, False),
        (1700, True),
        (1290, True),
        (UP, True),
    ):
        mine = [*aux]
        mine[channel - 5] = ours
        why = answer(drone, "MAVLink", mine, TAKE, throttle=1600)
        words = f"канал {channel} {WHAT_FOR}: у дрона"
        if asked and far:
            check(why, Q(words))
            assert "спершу поставте його, як у дрона" in why and "перейти на режим" not in why, why
        elif not options:
            assert why == "", (ours, why)
        # «Прийняти» as before: a radio without that knob could never take a drone whose pilot hands it over.
        if not options:
            assert answer(drone, "MAVLink", mine, ACCEPT, throttle=1600) == "", ours


def test_every_named_option_is_a_switch_or_a_slider():
    """A new name in ARDU_NAMES must be looked up in ArduPilot: silent is only what was."""
    assert SWITCHES.isdisjoint(fc_switches.ARDU_SLIDERS)
    assert {*fc_switches.ARDU_NAMES} <= SWITCHES | fc_switches.ARDU_SLIDERS
