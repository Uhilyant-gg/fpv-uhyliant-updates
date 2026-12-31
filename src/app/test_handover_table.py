"""Who may take the drone: every row of the table in docs/notes/control-fc.md («WHO MAY TAKE THE DRONE»), played from the
controller's own bytes through the real readers and the provider's list of fields to «Прийняти» / «Забрати»."""

import struct
import time
from types import SimpleNamespace as N

import camera_agent as ca
import pytest
from armed_changes import SinceArmed
from fc_switches import msp_arm_named
from mavlink_runtime import MavlinkWorker
from msp_runtime import MspRuntime
from pymavlink.dialects.v20 import ardupilotmega as mav
from telemetry_provider import NORMALIZED_FIELDS

ACCEPT, TAKE = ca.ACCEPT_KIND, ca.TAKE_KIND
LOW, UP = 988, 2012


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def answer(raw, provider, aux, kind, throttle=1000, stream="cam"):
    """The station's word to a pilot whose radio gives ``aux`` from channel 5 on."""
    telemetry = {**{key: raw.get(key) for key in NORMALIZED_FIELDS}, "provider": provider}
    station = N(
        _device="cam",
        _fc_link=N(stream_device=stream),
        _actions=N(via="script"),
        _telemetry=N(telemetry=telemetry),
        _arm_apart_at=0.0,  # the switch and the arm state disagree for long: the 1.1 s of _arm_unsettled are over
        _channels_now=lambda: [1500, 1500, throttle, 1500, *aux],
    )
    station._arm_unsettled = lambda t: ca.CameraAgent._arm_unsettled(station, t)
    return ca.CameraAgent._ready_to_steer(station, kind)


def check(why, expected):
    assert (why == "") if expected == "" else (expected in why), why


# --- Betaflight / INAV --------------------------------------------------------------------------------------------------
ARM, LINK = (0, 0, 32, 48), (0, 0, 0, 0)  # ARM on channel 5; ARM linked to another mode = an empty range
ANGLE, BEEPER = (1, 1, 32, 48), (13, 2, 32, 48)  # channels 6 and 7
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
    ("air, linked to BEEPER", [LINK, BEEPER], True, [1500, 1500, UP, 1500], [1500, 1500, LOW, 1500], "канал 7"),
    ("air, linked, as the drone", [LINK, BEEPER], True, [1500, 1500, UP, 1500], [1500, 1500, UP, 1500], ""),
    ("air, list refused", REFUSED, True, [UP, LOW, LOW, LOW], [LOW, LOW, LOW, LOW], "канал 5"),
    ("not known, ARM low", [ARM, ANGLE], None, [LOW, LOW, 1500, 1500], [LOW, LOW, LOW, LOW], "Зачекайте"),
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
NEITHER = "не бачила"


def mavlink(story, clock, options=16, arm=5, autopilot=3, more=None):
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
        if options == 16:
            feed(sender.param_value_encode(b"FLTMODE_CH", 6.0, 9, 1, 1))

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
            feed(sender.rc_channels_encode(0, len(channels), *channels, *[0] * (18 - len(channels)), 255))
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
    ("air, by the switch, then low", [*BY_SWITCH, (0.2, A_LOW), (0.6, ON), (0.2, A_LOW)], {}, NEITHER, NEITHER),
    ("air, by the switch, then zeros", [*BY_SWITCH, (0.2, ZERO), (0.6, ON), (0.2, ZERO)], {}, NEITHER, NEITHER),
    ("air, by the stick", BY_STICK, {}, "", "вимкніть його"),
    ("air, by the stick, then zeros", [*BY_STICK, (0.2, ZERO)], {}, NEITHER, NEITHER),
    ("air, joined later", BY_STICK[3:], {}, NEITHER, NEITHER),
    ("air, joined later, ARM up", BY_SWITCH[3:], {}, "увімкніть", ""),
    ("air, no channels before the start", [(1, OFF), (0.5, ON), (0.2, A_LOW)], {}, NEITHER, NEITHER),
    ("air, a gap before the start", [(1, A_LOW), (3, OFF), (0.5, ON), (0.2, A_LOW)], {}, NEITHER, NEITHER),
    ("air, a gap in the channels", [*BY_STICK, (1, ON), (1, ON), (0.6, A_LOW)], {}, NEITHER, NEITHER),
    ("air, the channels are old", [*BY_STICK, (1, ON), (1, ON), (0.6, ON)], {}, NEITHER, NEITHER),
    ("air, no channels since the start", BY_STICK[:4], {}, NEITHER, NEITHER),
    ("another drone, its own start not seen", [*BY_STICK, (0.1, "other drone"), *BY_STICK[3:]], {}, NEITHER, NEITHER),
    ("not known, ARM read up", [(1, OFF), (0.2, A_UP), (1.6, A_UP)], {}, "увімкніть", "Зачекайте"),
    ("not known, first word, ARM read up", [(0.2, A_UP)], {"options": 0}, "канал 5", ""),
    ("arm state not known", [(1, ON), (3, A_LOW)], {}, "Зачекайте", "Зачекайте"),
]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("story, more, low, up", [r[1:] for r in MAV_ROWS], ids=[r[0] for r in MAV_ROWS])
def test_ardupilot(clock, story, more, low, up, kind):
    read = mavlink(story, clock, **more)
    check(answer(read, "MAVLink", A_LOW, kind), low)
    check(answer(read, "MAVLink", A_UP, kind), up)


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
    check(answer(drone, "MAVLink", aux, ACCEPT, stream="the last one"), "Зачекайте даних")
    check(answer(mavlink([*BY_SWITCH, (9, None)], clock), "MAVLink", aux, TAKE), "Зачекайте даних")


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
