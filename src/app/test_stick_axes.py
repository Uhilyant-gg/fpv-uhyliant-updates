"""A radio whose channel order is not the controller's (radio audit 2026-12-28, fault 1): told by name, no false alarm."""

import itertools
import math
import random

import pytest

import fc_failsafe
import rc_readback
import stick_axes as sa
from stick_order import STICKS
from test_control_off import flight

MSP = {"link": {"protocol": "MSP", "fcVariant": "BTFL"}}
AETR = {"крен": 0, "тангаж": 1, "газ": 2, "рискання": 3}
FC_AXES = ("крен", "тангаж", "рискання", "газ")  # MSP_RC's order
REST = (0.0, 0.0, -1.0, 0.0)


class Bench:
    """A radio (stick → channel), the link and a controller that maps AETR, all by a clock of its own. The controller is
    asked for its channels once in ``every`` seconds, as the station does over MSP (msp_runtime.POLL_LIVE)."""

    def __init__(self, order=None, lag=0.4, scale=500, protocol="MSP", mix=None, noise=0, axes=None, seed=1, every=3.5):
        self.order, self.lag, self.scale, self.protocol = order or AETR, lag, scale, protocol
        self.mix, self.noise, self.random = mix, noise, random.Random(seed)
        self.axes = sa.axes_of(MSP) if axes is None else axes
        self.raw_order = axes is not None  # ArduPilot reports the radio's own order
        self.judge, self.taken, self.t = sa.StickAxes(), rc_readback.TakesJudge(), 0.0
        self.every, self.next_ask, self.answer = every, 1.0, (None, 0.0)
        self.trail, self.sent, self.next_look, self.told = [], [], 0.5, []

    def frame(self, sticks):
        out = [1500] * 4 + [1000, 1800, 1500, 1500]
        for name, value in zip(STICKS, sticks):
            out[self.order[name]] = round(1500 + value * self.scale) + self.random.randint(-self.noise, self.noise)
        return self.mix(out) if self.mix else out

    def reads(self, frame):
        seen = [rc_readback.fc_sees(v, self.protocol) for v in frame]
        return seen if self.raw_order else [seen[0], seen[1], seen[3], seen[2], *seen[4:]]

    def play(self, seconds, move):
        """``move(t)`` → the four sticks; the radio 20 times a second, the controller looked at twice a second."""
        for _ in range(round(seconds / 0.05)):
            self.t += 0.05
            sticks = move(self.t)
            self.trail = [(t, s) for t, s in self.trail if self.t - t <= 2.5] + [(self.t, sticks)]
            frame = self.frame(sticks)
            self.sent.append((self.t, frame))
            self.taken.note_sent(self.t, frame)
            if self.t >= self.next_ask:
                self.next_ask += self.every
                old = [f for t, f in self.sent if t <= self.t - self.lag] or [self.sent[0][1]]
                self.answer = (self.reads(old[-1]), self.t)
            if self.t < self.next_look:
                continue
            self.next_look += 0.5
            trail = [(self.t - t, s) for t, s in self.trail]
            read, came = self.answer
            self.judge.note(self.t, trail, self.taken.frames(), read, came, self.axes, self.protocol)
            self.told.append(self.judge.words())
        return self.judge.words()

    def one(self, name, seconds=16, travel=1.0):
        k = STICKS.index(name)
        start = self.t

        def move(t):
            sticks = list(REST)
            swing = math.sin((t - start) * 2.1) * travel
            sticks[k] = -1 + abs(swing) * 2 * travel if name == "газ" else swing
            return tuple(sticks)

        said = self.play(seconds, move)
        self.play(2.5, lambda _t: REST)
        return said


def order(*names):
    return {name: i for i, name in enumerate(names)}


def test_the_owners_old_radio_order_on_an_aetr_controller_is_named():
    bench = Bench(order("рискання", "тангаж", "газ", "крен"))
    assert bench.one("тангаж") == "" and bench.one("газ") == "", "those two are right"
    assert bench.one("крен") == "стік «крен» рухає «рискання»"
    assert bench.one("рискання") == "крен і рискання переплутані"
    line = bench.judge.line()
    assert line["level"] == "bad" and line["mayFly"] is True and "крен і рискання" in line["text"]


@pytest.mark.parametrize("names", list(itertools.permutations(STICKS)))
def test_every_channel_order_is_judged_right(names):
    """Any radio: every stick that moves another axis is found, none that moves its own."""
    bench = Bench(order(*names), seed=3, noise=3)
    lands = {name: ("крен", "тангаж", "газ", "рискання")[i] for i, name in enumerate(names)}
    for name in STICKS:
        bench.one(name)
    assert bench.judge.wrong == {a: b for a, b in lands.items() if a != b}


@pytest.mark.parametrize(
    "protocol, scale, noise", [("MSP", -500, 0), ("CRSF", 512, 2), ("MSP", 150, 3), ("CRSF", -200, 0)]
)
def test_reverse_small_travel_and_crsf_change_nothing(protocol, scale, noise):
    good = Bench(protocol=protocol, scale=scale, noise=noise)
    bad = Bench(order("тангаж", "крен", "газ", "рискання"), protocol=protocol, scale=scale, noise=noise)
    for name in STICKS:
        assert good.one(name) == ""
        bad.one(name)
    assert set(good.told) == {""}
    assert bad.judge.words() == "крен і тангаж переплутані"


def steps(k, levels, hold=1.0):
    """The stick goes to each level, there in 0.15 s, and stays; the throttle low, the others at rest."""

    def move(t):
        n, part = int(t / hold), (t % hold) / 0.15
        a, b = levels[(n - 1) % len(levels)], levels[n % len(levels)]
        return tuple((a + (b - a) * min(1.0, part)) if i == k else REST[i] for i in range(4))

    return move


@pytest.mark.parametrize("scale, protocol", [(500, "MSP"), (500, "CRSF"), (-500, "MSP")])
@pytest.mark.parametrize("levels", [(1.0, -1.0), (0.0, 1.0), (0.0, 1.0, 0.0, -1.0)])
def test_a_swap_is_named_when_the_sticks_are_pushed_to_their_stops(levels, scale, protocol):
    """The natural way to check a radio: the same value every time, answers only every 3.5 s."""
    named = 0
    for seed in range(20):
        right = Bench(scale=scale, protocol=protocol, seed=seed)
        bad = Bench(order("рискання", "тангаж", "газ", "крен"), scale=scale, protocol=protocol, seed=seed)
        for bench in (right, bad):
            bench.next_ask = 0.17 * seed
            for k in (0, 3) * 5:
                bench.play(6, steps(k, levels))
        assert set(right.told) == {""}
        assert all(w in ("", "крен і рискання переплутані") or w.startswith("стік «") for w in bad.told)
        named += any(bad.told)
    assert named >= 16


def test_a_swap_with_very_small_travel_is_named():
    named = 0
    for seed in range(20):
        bench = Bench(order("рискання", "тангаж", "газ", "крен"), scale=100, protocol="CRSF", seed=seed)
        bench.next_ask = 0.17 * seed
        for name in ("крен", "рискання") * 5:
            bench.one(name, seconds=6)
        named += any(bench.told)
    assert named >= 14


def test_putting_the_order_right_takes_the_warning_away():
    bench = Bench(order("рискання", "тангаж", "газ", "крен"))
    bench.one("крен"), bench.one("рискання")
    assert bench.judge.words()
    bench.order = AETR
    assert bench.one("крен") == "", "the roll moves the roll: the yaw cannot move it any more"


@pytest.mark.parametrize("every", [0.25, 3.5])
@pytest.mark.parametrize("lag", [0.0, 0.4, 0.9, 1.6, 2.5, 4.0])
def test_a_right_radio_is_never_blamed_however_it_is_moved(lag, every):
    """Sticks one after another without a pause, two together, full flicks, holds; read-backs late by seconds."""
    for seed in range(12):
        pick = random.Random(seed)
        bench = Bench(lag=lag, noise=2, seed=seed, every=every)
        plan = []
        for _ in range(40):
            which = pick.sample(range(4), pick.choice((1, 1, 1, 2, 3)))
            plan.append((which, pick.choice((0.5, 1, 2, 4)), pick.uniform(0.5, 6), pick.choice(("sine", "flick"))))
        for which, seconds, speed, shape in plan:

            def move(t, which=which, speed=speed, shape=shape):
                swing = math.sin(t * speed)
                swing = (swing > 0.3) - (swing < -0.3) if shape == "flick" else swing
                return tuple(float(swing) if i in which else REST[i] for i in range(4))

            bench.play(seconds, move)
        assert set(bench.told) == {""}, (lag, seed)


def test_another_model_chosen_with_the_sticks_at_rest_says_nothing():
    """Flicks on a wrong model, then the right one with nothing touched: nothing of the first is held against the second."""
    for seed in range(30):
        bench = Bench(order("рискання", "тангаж", "крен", "газ"), seed=seed)
        bench.next_ask = 0.1 * seed
        for name in STICKS:
            bench.play(0.4, lambda t, k=STICKS.index(name): tuple(1.0 if i == k else REST[i] for i in range(4)))
        bench.order = AETR
        bench.play(20, lambda _t: REST)
        assert bench.judge.words() == "", seed


def test_the_verdict_does_not_outlive_the_controls(tmp_path):
    """«Вийти», another radio, «Почати політ»: the new one is not blamed for the old one."""
    agent, _sock, _telemetry, actions = flight(tmp_path)
    actions.channels[4] = 1000
    agent._ask_status()
    agent._axes_of, agent._axes.wrong = agent._device, {"крен": "рискання"}
    assert agent.enabled and agent.controlOff
    agent.setEnabled(False)
    agent.setEnabled(True)
    assert agent.enabled and agent.controlOff == {}


def test_the_message_over_the_video_follows_the_verdict():
    from control_notice import ControlNotice

    axes, noted = sa.StickAxes(), []

    class Agent:
        def control_health(self):
            return "ok", ""

        def control_off(self):
            return axes.line()

    notice = ControlNotice(Agent(), lambda: "", record=lambda _level, text: noted.append(text), timer=False)
    axes.wrong = {"крен": "рискання"}
    notice.tick(), notice.tick()
    axes.wrong = {"крен": "рискання", "рискання": "крен"}
    notice.tick(), notice.tick()
    assert "переплутані" in notice.message["text"] and len([t for t in noted if "Стіки" in t]) == 2


@pytest.mark.parametrize("every", [0.25, 0.5, 3.5])
@pytest.mark.parametrize("held", [(1700, 1500, 1500, 1000), (1500, 1500, 1500, 1000), (1300, 1650, 1500, 1200)])
def test_a_controller_that_holds_its_last_channels_is_no_proof(held, every):
    """Its answers are new, its channels are not; one swept stick passes any held value."""
    for k, speed in itertools.product(range(4), (1.0, 2.1, 5.0)):
        for rest in (REST, (0.0, 0.0, 0.0, 0.0), (0.4, 0.0, -1.0, 0.0)):
            bench = Bench(every=every)
            bench.reads = lambda _frame: [*held, 1000, 1800, 1500, 1500]
            bench.play(20, lambda t, k=k, w=speed, r=rest: tuple(math.sin(t * w) if i == k else r[i] for i in range(4)))
            assert set(bench.told) == {""}, (k, speed, rest)


def test_a_switch_on_the_throttle_channel_is_not_taken_for_the_stick():
    bench = Bench(every=0.25)

    def cut(frame):
        frame[2] = 1000 if int(bench.t) % 2 else 1800
        return frame

    bench.mix = cut
    bench.play(40, lambda t: (0.0, 0.0, -1.0, 0.2 * math.sin(t * 3)))
    assert set(bench.told) == {""}


def test_another_drones_controller_is_not_judged_and_another_drone_starts_anew(tmp_path):
    agent, _sock, _telemetry, actions = flight(tmp_path)
    actions.channels[4] = 1000
    agent._ask_status()
    actions.stickTrail = lambda: [(0.0, REST)]
    looks = []
    agent._axes.note = lambda *a: looks.append(a) or False
    agent._fc_link.stream_device = "another"
    agent._judge_read()
    assert looks == [], "the last camera's controller"
    agent._fc_link.stream_device = agent._device
    agent._axes_of, agent._axes.wrong = "another", {"крен": "рискання"}
    agent._judge_read()
    assert len(looks) == 1 and agent._axes.wrong == {}


def test_two_sticks_together_a_mix_and_a_still_stick_say_nothing():
    swapped = order("рискання", "тангаж", "газ", "крен")
    bench = Bench(swapped)
    bench.play(8, lambda t: (math.sin(t * 2), math.sin(t * 2), -1.0, 0.0))
    assert set(bench.told) == {""}

    def rudder_mix(frame):  # one stick on two channels: which axis it is for is not known
        frame[1] = 1500 + (frame[3] - 1500) // 2
        return frame

    bench = Bench(swapped, mix=rudder_mix)
    bench.one("крен")
    bench.play(5, lambda _t: REST)
    assert set(bench.told) == {""}


def test_a_stale_or_foreign_read_back_says_nothing():
    bench = Bench(order("рискання", "тангаж", "газ", "крен"))
    bench.reads = lambda _frame: [1500, 1500, 1500, 1000, 1000, 1800, 1500, 1500]  # the last one, held
    bench.one("крен", 8)
    foreign = Bench()  # the drone's own receiver steers: its yaw moves while the roll is moved here
    foreign.reads = lambda _frame: [
        1500,
        1500,
        1500 + round(400 * math.sin(foreign.t * 3)),
        1000,
        1000,
        1800,
        1500,
        1500,
    ]
    foreign.one("крен", 8)
    assert set(bench.told) == set(foreign.told) == {""}


def test_ardupilot_is_judged_by_its_yaw_channel_only():
    yaw_last = {3: "рискання"}
    right, wrong = Bench(axes=yaw_last), Bench(order("рискання", "тангаж", "газ", "крен"), axes=yaw_last)
    own_map = Bench(order("рискання", "тангаж", "газ", "крен"), axes={0: "рискання"})  # RCMAP_YAW = 1 fits that radio
    other = Bench(
        order("тангаж", "крен", "газ", "рискання"), axes=yaw_last
    )  # roll and pitch: their places are not read
    for bench in (right, wrong, own_map, other):
        for name in STICKS:
            bench.one(name)
    assert set(right.told) == set(own_map.told) == set(other.told) == {""}
    assert wrong.judge.wrong == {"крен": "рискання", "рискання": ""}


@pytest.mark.parametrize(
    "telemetry",
    [
        None,
        {},
        {"link": {"protocol": "MSP", "fcVariant": None}},
        {"link": {"protocol": "MSP", "fcVariant": "XXXX"}},
        {"link": {"protocol": "CRSF"}},
        {"link": {"protocol": "MAVLINK"}},
        {"fcYawChannel": None},
        {"fcYawChannel": 12},
    ],
)
def test_an_unknown_controller_is_not_judged(telemetry):
    assert sa.axes_of(telemetry) == {}
    bench = Bench(order("рискання", "тангаж", "газ", "крен"))
    bench.axes = sa.axes_of(telemetry)
    bench.one("крен")
    assert set(bench.told) == {""}


def test_ardupilots_yaw_channel_comes_from_its_parameter():
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    from mavlink_runtime import MavlinkWorker

    worker, out = MavlinkWorker("udp:0", 0), []
    worker.telemetry.connect(out.append)
    msg = mavlink.MAVLink_param_value_message(b"RCMAP_YAW", 2.0, 9, 900, 0)
    msg.pack(mavlink.MAVLink(None, srcSystem=1, srcComponent=1))
    worker._handle(msg)
    assert sa.axes_of(out[-1]) == {1: "рискання"}
    worker.forget_controller()
    assert "fcYawChannel" not in worker._data


def test_the_station_warns_and_changes_nothing_in_the_controls(tmp_path):
    agent, sock, telemetry, actions = flight(tmp_path)
    actions.channels[4] = 1000
    agent._ask_status()
    assert agent.enabled
    actions.stickTrail = lambda: [(0.0, REST)]
    agent._judge_read()
    agent._axes.wrong = {"крен": "рискання", "рискання": "крен"}
    off = agent.controlOff
    assert off["key"].startswith("sticks") and off["mayFly"] is True and off["brief"] == "крен і рискання переплутані"
    telemetry.telemetry["fcFailsafe"] = fc_failsafe.FS_THR
    both, hole = agent.controlOff, fc_failsafe.line(fc_failsafe.FS_THR)
    assert both["brief"] == off["brief"] and hole["text"] in both["todo"] and hole["todo"] in both["todo"]
    telemetry.telemetry["fcFailsafe"] = "ok"
    before = len(sock.sent)
    agent._send()
    assert agent.enabled and len(sock.sent) > before, "the frames go on"
    assert agent.auto_reason() == "" and agent.control_health()[0] != "off"
    telemetry.telemetry["armed"] = True
    assert agent.controlOff == {}, "in the air nothing new is said here"
    telemetry.telemetry["armed"] = False
    actions.stickTrail = lambda: []
    agent._judge_read()
    assert agent.controlOff == {}, "the radio went: another one is looked at anew"


def test_the_radio_reader_remembers_the_sticks_for_a_moment(tmp_path):
    from controller_actions import ControllerActions

    now, device = [10.0], {}

    class Source:
        def poll(self):
            return [dict(device)] if device else []

    device.update(vendorId=1, productId=2, name="r", via="script", unit="us", channels=[1500] * 8, sticks=[0, 0, -1, 0])
    actions = ControllerActions(Source(), tmp_path / "a.json", clock=lambda: now[0])
    for _ in range(100):
        now[0] += 0.05
        actions.poll()
    trail = actions.stickTrail()
    assert 40 <= len(trail) <= 52 and trail[-1] == (0.0, (0, 0, -1, 0))
    device["via"] = "joystick"
    actions.poll()
    assert actions.stickTrail() == []


@pytest.mark.parametrize("swapped", [True, False])
def test_through_the_real_reader_and_its_slow_round_of_questions(tmp_path, swapped):
    """MspRuntime's own schedule (a new answer about the channels every 3.5 s) → the provider → the camera agent."""
    import struct

    import msp_runtime as msp
    from telemetry_provider import MspProvider

    now = [1000.0]
    runtime = msp.MspRuntime(clock=lambda: now[0])

    def answer(command, payload=b""):
        body = bytes([len(payload), command]) + payload
        crc = 0
        for byte in body:
            crc ^= byte
        runtime.feed(b"$M>" + body + bytes([crc]))

    radio = Bench(order("рискання", "тангаж", "газ", "крен") if swapped else None)
    agent, _sock, _telemetry, actions = flight(tmp_path)
    actions.channels[4] = 1000
    agent._ask_status()
    provider = MspProvider(runtime)
    trail, sent, said = [], [], []
    actions.stickTrail = lambda: [(now[0] - t, s) for t, s in trail]
    agent._telemetry = provider
    agent._judge.reset()
    for k in range(20 * 45):
        now[0] += 0.05
        name = ("крен", "рискання")[k // 300 % 2]
        sticks = list(REST)
        sticks[STICKS.index(name)] = math.sin(now[0] * 4)
        trail = [(t, s) for t, s in trail if now[0] - t <= 2.5] + [(now[0], tuple(sticks))]
        sent.append(radio.frame(sticks))
        agent._judge.note_sent(now[0], sent[-1])
        if k % 5 == 0:
            command = runtime.next_question()
            if command == msp.MSP_STATUS:
                answer(command, bytes(11))
            elif command == msp.MSP_FC_VARIANT:
                answer(command, b"BTFL")
            elif command == msp.MSP_RC:
                answer(command, struct.pack("<8H", *radio.reads(sent[-3:][0])))
        if k % 10 == 0:
            agent._judge_read(now[0])
            said.append(agent._axes.words())
    assert said[-1] == ("крен і рискання переплутані" if swapped else "") and (swapped or set(said) == {""})
