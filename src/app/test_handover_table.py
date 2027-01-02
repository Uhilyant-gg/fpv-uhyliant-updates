"""Who may take the drone: every row of the table in docs/notes/control-fc.md («WHO MAY TAKE THE DRONE»), played from the
controller's own bytes through the real readers and the provider's list of fields to «Прийняти» / «Забрати», and to the
pilot's own frames when his radio comes back."""

import struct
import time
from types import SimpleNamespace as N

import arm_block
import camera_agent as ca
import pytest
from armed_changes import SinceArmed
from fc_switches import msp_arm_named
from mavlink_runtime import MavlinkWorker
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


def check(why, expected):
    assert (why == "") if expected == "" else (expected in why), why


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
    ("air, list not here yet", NO_ANSWER, True, [UP, LOW, LOW, LOW], [LOW, LOW, LOW, LOW], "зачекайте"),
    ("air, list not here yet, as the drone", NO_ANSWER, True, [UP, LOW, LOW, LOW], [UP, LOW, LOW, LOW], "зачекайте"),
    (
        "air, list not here yet, an unused AUX in the middle",
        NO_ANSWER,
        True,
        [LOW, 1500, LOW, LOW],
        [LOW, 1500, LOW, LOW],
        "зачекайте",
    ),
    ("air, list not here yet, failsafe reads all low", NO_ANSWER, True, [LOW] * 4, [LOW] * 4, "після посадки"),
    ("air, the same, ARM up", NO_ANSWER, True, [LOW] * 4, [UP, LOW, LOW, LOW], "після посадки"),
    ("not known, list not here yet, all low", NO_ANSWER, None, [LOW] * 4, [LOW] * 4, "зачекайте"),
    ("air, list refused, all low", REFUSED, True, [LOW] * 4, [LOW] * 4, ""),  # no name will ever come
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
WAIT = "що вмикають ваші тумблери: зачекайте"


def mavlink(story, clock, options=16, arm=5, autopilot=3, more=None, receiver=8, mode=b"FLTMODE_CH"):
    """``receiver``: how many channels the drone's own receiver gives (RC_CHANNELS.chancount).
    ``story``: (seconds after the one before, OFF / ON = a heartbeat, a list = the AUX channels, None = only time)."""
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
            feed(sender.rc_channels_encode(0, receiver, *channels, *[0] * (18 - len(channels)), 255))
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
    ("air, options still coming, ARM read up", BY_SWITCH, {"options": 3}, "у дрона 2012, у вас 988", ""),
    ("air, options still coming, by the stick", BY_STICK, {"options": 3}, "", "лишіть увімкненим"),
    ("air, options still coming, joined later", BY_STICK[3:], {"options": 3}, "", "лишіть увімкненим"),
    ("air, options still coming, zeros", [(1, ON), (0.2, ZERO)], {"options": 3}, WAIT, WAIT),
    ("air, options still coming, ARM came", BY_SWITCH, {"options": 5}, "увімкніть ARM", ""),
    ("not known, options still coming, ARM read up", [(1, ON), (3, A_UP)], {"options": 3}, "канал 5", ""),
    ("not known, options still coming, ARM read low", [(1, ON), (3, A_LOW)], {"options": 3}, "", "лишіть увімкненим"),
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


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "story, low",
    [
        ([(1, ON), (0.2, [LOW] * 4)], WAIT),  # joined later: why ARM reads low was not seen
        ([(1, OFF), (0.3, [UP, LOW, LOW, LOW]), (0.5, ON), (0.2, [LOW] * 4)], WAIT),  # a receiver's own low value
        ([(1, ON), (3, [LOW] * 4)], WAIT),  # the arm state is gone
        ([(1, [LOW] * 4), (0.5, OFF), (0.5, [LOW] * 4), (0.5, ON), (0.2, [LOW] * 4)], ""),  # by the stick, seen
    ],
)
def test_no_name_yet_and_no_switch_up_is_an_arm_read_low(clock, story, low, kind):
    """Whichever AUX is ARM, it reads low: the row «anything else» of the named one, until the names are here."""
    drone = mavlink(story, clock, options=3)
    check(answer(drone, "MAVLink", [LOW] * 4, kind), low)
    check(answer(drone, "MAVLink", [UP, LOW, LOW, LOW], kind), WAIT)


# --- No receiver of its own: the channels come over IP only, RC_CHANNELS counts 0 and still carries their values ---------
NO_DATA = "Немає даних польотника про канали дрона"
NAMED_ROWS = [r for r in MAV_ROWS if not r[2] and "zeros" not in r[0] and "PX4" not in r[0]]


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize("name, story, more, low, up", NAMED_ROWS, ids=[r[0] for r in NAMED_ROWS])
def test_an_ardupilot_without_a_receiver_is_compared_as_any_other(clock, name, story, more, low, up, kind):
    if story[0][1] not in (OFF, ON):
        story = [(1, OFF), *story]  # whose channels they are is known from its first heartbeat on
    read = mavlink(story, clock, receiver=0, **more)
    if kind == TAKE and not name.startswith("ground"):
        # Main's answers to these rows: the channels of a gone pilot stay as he left them, and say nothing.
        low, up = NO_DATA, "Зачекайте" if up == "Зачекайте" else NO_DATA  # a lost heartbeat comes before the channels
    check(answer(read, "MAVLink", A_LOW, kind), low)
    check(answer(read, "MAVLink", A_UP, kind), up)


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
    check(answer(drone, "MAVLink", [UP, LOW, LOW, LOW], ACCEPT), "«режими польоту» (канал 6): у дрона 2012, у вас 988")
    check(answer(drone, "MAVLink", A_UP, ACCEPT, throttle=1400), "Газ")
    for apart, expected in ((95, ""), (105, "канал 6")):  # the same 100 µs as with a receiver
        check(answer(drone, "MAVLink", [UP, UP - apart, LOW, LOW], ACCEPT), expected)


RTL = 4


@pytest.mark.parametrize("kind", [ACCEPT, TAKE])
@pytest.mark.parametrize(
    "aux, more, mine, expected",
    [
        (A_UP, {"options": 7}, [UP, UP, LOW, UP], NO_DATA),  # what is on channel 8 is not read yet
        ([UP, UP, 0, 0], {"options": 7}, [UP, UP, LOW, UP], NO_DATA),  # nor was it ever given to the drone
        (A_UP, {"options": 0}, A_UP, NO_DATA),
        (A_UP, {"mode": None}, [UP, LOW, LOW, LOW], NO_DATA),  # the answer about the mode channel was lost
        (A_UP, {"mode": b"MODE_CH"}, [UP, LOW, LOW, LOW], NO_DATA),  # a rover: this station does not read it
        ([UP, UP, 0, 0], {"more": {8: RTL}}, [UP, UP, LOW, UP], "«RTL» (канал 8): у дрона 0, у вас 2012"),
        ([UP, UP, 0, 0], {"more": {8: RTL}}, A_UP, "«RTL» (канал 8): у дрона 0, у вас 988"),
        (A_UP, {"options": 0, "autopilot": 12}, A_UP, NO_DATA),  # PX4 counts its channels itself
    ],
)
def test_without_a_receiver_nothing_is_missed(clock, aux, more, mine, expected, kind):
    story = [(1, OFF), (0.3, [LOW, *aux[1:]]), (0.3, aux), (0.5, ON), (0.2, aux), (0.8, ON), (0.2, aux)]
    check(
        answer(mavlink(story, clock, receiver=0, **more), "MAVLink", mine, kind), NO_DATA if kind == TAKE else expected
    )


@pytest.mark.parametrize("state", ["failsafe", "hold", "active"])
@pytest.mark.parametrize("release", [None, 0])
@pytest.mark.parametrize("throttle", [1600, 1000, 1400])
def test_the_pilots_station_is_gone_and_the_drone_has_no_receiver(clock, throttle, release, state):
    """ArduPilot does not clear the channels when they end: RC_Channels::read_input returns at once, and RC_CHANNELS shows the
    last ones for ever. With FS_THR_ENABLE 0 the copter flies on at 1600, and a throttle at 1000 would drop it. Refused, as
    on main (PR 1085 is for that); a release (0 on every channel) gives zeros on a Copter 4.0: the same."""
    drone = Ardu()
    drone.names({5: 153})
    drone.heartbeat(False)
    last = [1500, 1500, 1000, 1500, LOW, UP, *[LOW] * 10, 0, 0]
    drone.send(drone.out.rc_channels_encode(0, 0, *last, 255))
    last[2], last[4] = 1600, UP
    for second in range(26):
        clock[0] += 1
        shown = [0] * 18 if second and release == 0 else last
        drone.heartbeat(True)
        drone.send(drone.out.rc_channels_encode(0, 0, *shown, 255))
    read = drone.telemetry()
    assert read["armed"] is True and read["rcReceived"] == 0
    assert read["rcChannels"] == ([] if release == 0 else last[:16])
    for aux in ([UP, UP, *[LOW] * 10], [LOW] * 12):
        check(answer(read, "MAVLink", aux, TAKE, throttle=throttle, state=state), NO_DATA)


@pytest.mark.parametrize(
    "count, raw, shown, receiver",
    [
        (0, [1500] * 16, [1500] * 16, ""),  # this station's own ones, in a message that calls the receiver healthy
        (0, [1500] * 8 + [65535] * 8, [1500] * 8 + [0] * 8, ""),
        (0, [0] * 16, [], ""),
        (8, [1500] * 16, [1500] * 8, "8 каналів"),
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
    check(answer(mavlink([*BY_SWITCH, (9, ON)], clock, options=3), "MAVLink", A_UP, TAKE), "Зачекайте даних")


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

    def channels(self, values):
        values = [int(v) for v in values] + [0] * (18 - len(values))
        self.send(self.out.rc_channels_encode(0, 16, *values, 255))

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
