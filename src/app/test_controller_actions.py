import json

from controller_actions import ControllerActions, pick_moved_channel, position

RADIO = "tx16s 00000000000000aa"  # which radio it is: the actions are kept by it (test_radio_own_actions)


def saved(path, **actions):
    """The station's file with this radio's actions."""
    path.write_text(json.dumps({"last": RADIO, "radios": {RADIO: {"actions": actions}}}), encoding="utf-8")


class Source:
    def __init__(self):
        self.channels = [0.0, 0.0, -1.0, 0.0]

    def poll(self):
        return [
            {
                "name": "Radiomaster",
                "vendorId": 0x1209,
                "productId": 0x4F54,
                "serial": "A1",
                "radio": RADIO,
                "channels": list(self.channels),
            }
        ]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make(tmp_path):
    source, clock = Source(), Clock()
    actions = ControllerActions(source, tmp_path / "actions.json", clock=clock)
    swaps = []
    actions.swapRequested.connect(lambda: swaps.append(clock.now))
    return actions, source, clock, swaps


def test_position_and_moved_channel():
    assert [position(v, -1, 1) for v in (-1, -0.1, 0.1, 1)] == [2, 1, 1, 0], "EdgeTX: a switch up is the low end"
    assert pick_moved_channel([0, 0, -1, 0], [0.02, 0, 1, 0.01]) == 2
    assert pick_moved_channel([0, 0], [0.002, 0.001]) is None, "noise is not a flip"
    assert pick_moved_channel([-1, -1], [1, 0.8]) is None, "a stick moved too: not clear"
    assert pick_moved_channel([0, 1000], [10, 2000]) == 1, "raw ranges work too"


def test_assign_by_flipping_the_switch(tmp_path):
    actions, source, clock, swaps = make(tmp_path)
    assert actions.swapText == "не призначено"
    actions.learnSwap()
    assert actions.learning
    for _ in range(3):
        actions.poll()
    source.channels[2] = 1.0
    for _ in range(3):
        actions.poll()
    assert not actions.learning and actions.swapText == "канал 3"
    assert actions.message == "Потоки міняє канал 3"
    again = ControllerActions(Source(), tmp_path / "actions.json")
    assert again.swapText == "канал 3", "remembered"


def test_each_flip_swaps_the_streams_in_flight_only(tmp_path):
    actions, source, clock, swaps = make(tmp_path)
    actions.learnSwap()
    for value in (-1.0, -1.0, 1.0, 1.0, 1.0, 1.0):
        source.channels[2] = value
        actions.poll()
    source.channels[2] = -1.0
    actions.poll()
    actions.poll()
    assert swaps == [], "not in flight: nothing happens"
    actions.setActive(True)
    actions.poll()
    source.channels[2] = 1.0
    actions.poll()
    assert swaps == [], "a single sample may be a glitch"
    actions.poll()
    assert len(swaps) == 1
    source.channels[2] = 0.0  # middle of a three-position switch
    actions.poll()
    actions.poll()
    assert len(swaps) == 2


def test_learning_waits_until_a_switch_moves(tmp_path):
    """The drone, 2.1.25: 10 s were too short when someone else holds the radio. «Призначити» listens until a switch
    moves (or «Скасувати»)."""
    actions, source, clock, swaps = make(tmp_path)
    actions.learnSwap()
    actions.poll()
    clock.now += 600
    actions.poll()
    assert actions.learning and actions.message == ""
    actions.cancelLearning()
    assert not actions.learning
    actions.clearSwap()
    assert not actions.assigned


def flip(actions, source, channel, values):
    for value in values:
        source.channels[channel] = value
        actions.poll()


def test_old_file_with_only_the_swap_switch_is_dropped(tmp_path):
    """It does not say on which radio (bench 2026-12-28, fault H)."""
    (tmp_path / "controller-actions.json").write_text(
        '{"swap": {"channel": 2, "low": -1, "high": 1}}', encoding="utf-8"
    )
    actions = ControllerActions(Source(), tmp_path / "controller-radios.json")
    actions.poll()
    assert actions.swapText == "не призначено" and "Призначте" in actions.message


def test_a_stick_channel_is_refused(tmp_path):
    source = Source()
    actions = ControllerActions(
        source, tmp_path / "a.json", clock=Clock(), sticks=lambda cid: {"throttle": {"channel": 2, "reversed": False}}
    )
    actions.learn("ircut")
    flip(actions, source, 2, (-1.0, -1.0, 1.0, 1.0, 1.0))
    assert not actions.learning and actions.textFor("ircut") == "не призначено"
    assert actions.message.startswith("Канал 3 — це стік (газ)")


def test_one_switch_does_one_thing(tmp_path):
    actions, source, clock, swaps = make(tmp_path)
    actions.learnSwap()
    flip(actions, source, 2, (-1.0, -1.0, 1.0, 1.0, 1.0))
    actions.learn("rec")
    flip(actions, source, 2, (-1.0, -1.0, 1.0, 1.0, 1.0))
    assert actions.textFor("rec") == "не призначено" and "уже керує «Поміняти потоки місцями»" in actions.message


def test_switch_positions_and_the_zoom_knob_in_flight(tmp_path):
    source, clock = Source(), Clock()
    actions = ControllerActions(source, tmp_path / "a.json", clock=clock)
    events, values = [], []
    actions.actionRequested.connect(lambda key, pos: events.append((key, pos)))
    actions.actionValue.connect(lambda key, v: values.append((key, round(v, 2))))
    actions.learn("preset")
    flip(actions, source, 2, (-1.0, -1.0, 1.0, 1.0, 1.0))
    actions.learn("zoom")
    flip(actions, source, 3, (-1.0, -1.0, 1.0, 1.0, 1.0))
    assert actions.textFor("preset") == "канал 3" and actions.textFor("zoom") == "канал 4"
    actions.setActive(True)
    source.channels[2], source.channels[3] = -1.0, 0.0
    actions.poll()
    flip(actions, source, 2, (0.0, 0.0))
    assert events == [("preset", 1)], events
    assert values == [], "the knob resting where it is at the flight's start is not a zoom"
    source.channels[3] = 0.5
    actions.poll()
    assert values == [("zoom", 0.75)], values
    actions.clear("preset")
    assert actions.textFor("preset") == "не призначено"


def test_the_knob_zoom_is_in_the_flight_record(tmp_path, monkeypatch):
    """Тести 2.1.3: the zoom went 1,5× → 1× by itself; the record now says the remote did it, without its jitter."""
    import controller_actions

    noted = []
    monkeypatch.setattr(
        controller_actions.flight_recorder, "event", lambda kind, text="", **d: noted.append((kind, text, d))
    )
    source, clock = Source(), Clock()
    actions = ControllerActions(source, tmp_path / "a.json", clock=clock)
    actions.learn("zoom")
    flip(actions, source, 3, (-1.0, -1.0, 1.0, 1.0, 1.0))
    actions.setActive(True)
    for v in (-0.86, -0.85, -0.84, -0.7, -1.0):  # rests at 0,07 (≈1,5×), jitter, turned to 0,15, then the bottom (1×)
        source.channels[3] = v
        actions.poll()
    assert [t for _k, t, _d in noted] == ["Пульт, канал 4: зум 2,1×", "Пульт, канал 4: зум 1,0×"], noted
    assert noted[0][0] == "remote-zoom" and noted[0][2]["channel"] == 4


def test_a_flight_starts_at_1x_with_the_zoom_knob_resting(tmp_path):
    """Owner 2.1.25: «при заході в політ камера зумиться автоматично на 1.5». His knob (channel 16, learnt 1462…2012)
    rests at 1500 = ≈1,5×: entering the flight it zoomed the video by itself. Now only turning the knob zooms."""
    source, clock = Source(), Clock()
    actions = ControllerActions(source, tmp_path / "a.json", clock=clock)
    values = []
    actions.actionValue.connect(lambda key, v: values.append((key, round(v, 2))))
    source.channels = [0.0, 0.0, 0.0, 1500.0, 1500.0]
    actions.poll()
    actions._config = {
        "zoom": {"channel": 3, "low": 1462.0, "high": 2012.0},
        "rec": {"channel": 4, "low": 988.0, "high": 2012.0},
    }
    for flight in range(2):  # every flight start, not only the first
        actions.setActive(True)
        for _ in range(5):
            source.channels[3], source.channels[4] = 1500.0, 1500.0
            actions.poll()
            source.channels[3], source.channels[4] = 1505.0, 1495.0  # the idle channel's jitter
            actions.poll()
        assert values == [], f"flight {flight + 1}: a resting knob zoomed the video: {values}"
        actions.setActive(False)
    actions.setActive(True)
    source.channels[3] = 1500.0
    actions.poll()
    source.channels[3] = 1737.0  # the pilot turns it to the middle
    actions.poll()
    assert values == [("zoom", 0.5)], values


def test_channels_for_the_panel_in_1000_2000():
    from controller_actions import to_us

    assert to_us([-1, 0, 1]) == [1000, 1500, 2000]
    assert to_us([0, 32767.5, 65535]) == [1000, 1500, 2000]
    assert to_us([1000, 1500, 2000]) == [1000, 1500, 2000]


class ScriptRadio:
    """Our radio script: every channel in µs."""

    def __init__(self):
        self.channels = [1500, 1500, 1000, 1500, 1000, 1000]

    def poll(self):
        return [
            {
                "vendorId": 0x0483,
                "productId": 0x5740,
                "name": "TX16S",
                "channels": list(self.channels),
                "unit": "us",
                "via": "script",
            }
        ]


def test_through_the_script_the_sticks_are_aetr(tmp_path):
    actions = ControllerActions(ScriptRadio(), tmp_path / "a.json", clock=Clock())
    actions.poll()
    assert actions.via == "script"
    assert actions.sticks == {"крен": 0, "тангаж": 1, "газ": 2, "рискання": 3}
    assert actions.channelRoles[:4] == ["крен", "тангаж", "газ", "рискання"]


def test_channels_age_for_the_camera_agent(tmp_path):
    """The agent sends the drone only channels read just now; it keeps the reading going itself."""
    from PySide6.QtCore import QCoreApplication

    _app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841 - timers need it
    actions, source, clock, swaps = make(tmp_path)
    assert actions.channelsAge() is None, "never read"
    actions.setActive(True)
    actions.poll()
    clock.now = 0.1
    assert abs(actions.channelsAge() - 0.1) < 1e-9
    actions.setActive(False)
    assert actions.channelsAge() is None, "nobody reads the radio: the old channels have no age"
    actions.setFeeding(True)
    assert actions._timer.isActive(), "the agent keeps the radio read"
    actions.poll()
    source.channels = None  # the radio is gone
    source.poll = lambda: []
    actions.poll()
    assert actions.channelsAge() is None
    actions.setFeeding(False)
    assert not actions._timer.isActive()


def test_script_sticks_teach_the_channel_order(tmp_path):
    """Owner's radio (2026-12-08): RETA. The script sends the sticks; the station learns, saves, no choice."""
    import math as _m

    class RetaRadio:
        def __init__(self):
            self.step = 0

        def poll(self):
            self.step += 1
            v = _m.sin(self.step / 5.0)
            ch = [1500.0] * 16
            ch[3] = 1500 + v * 400  # крен on CH4
            return [
                {
                    "vendorId": 0x0483,
                    "productId": 0x5740,
                    "name": "Пульт",
                    "channels": ch,
                    "sticks": [v, 0.0, -1.0, 0.0],
                    "unit": "us",
                    "via": "script",
                    "radio": RADIO,
                }
            ]

    path = tmp_path / "a.json"
    actions = ControllerActions(RetaRadio(), path, clock=Clock())
    for _ in range(80):
        actions.poll()
    assert actions.sticksKnown
    assert actions.sticks["крен"] == 3
    assert actions.channelRoles[3] == "крен"
    again = ControllerActions(RetaRadio(), path, clock=Clock())
    again.poll()
    assert again.sticks["крен"] == 3


# --- «Пульт» 2026-12-10: the controller's ARM / mode switches, two actions on one switch, live positions, status --
ARM_ON_5 = {
    "fcSwitches": [
        {"channel": 4, "name": "ARM", "kind": "arm", "block": True},
        {"channel": 6, "name": "BEEPER", "kind": "other", "block": False},
    ]
}


def five_channel_source():
    source = Source()
    source.channels = [0.0, 0.0, -1.0, 0.0, -1.0, -1.0, -1.0]
    return source


def test_the_fc_arm_switch_is_refused(tmp_path):
    source = five_channel_source()
    actions = ControllerActions(source, tmp_path / "a.json", clock=Clock())
    assert not actions.fcKnown
    actions.noteFcTelemetry(ARM_ON_5)
    assert actions.fcKnown and actions.fcSwitches[0]["name"] == "ARM"
    actions.learn("rec")
    flip(actions, source, 4, (-1.0, -1.0, 1.0, 1.0, 1.0))
    assert actions.textFor("rec") == "не призначено"
    assert actions.message.startswith("Канал 5 — ARM польотника"), actions.message
    actions.setWatching(True)
    actions.poll()
    assert actions.channelRoles[4] == "ARM · польотник" and actions.channelFc[4] == "ARM"


def test_a_switch_found_to_be_arm_is_taken_off_once(tmp_path, monkeypatch):
    import flight_recorder

    noted = []
    monkeypatch.setattr(flight_recorder, "event", lambda kind, text, **kw: noted.append(kind))
    saved(tmp_path / "a.json", rec={"channel": 4, "low": -1, "high": 1})
    actions = ControllerActions(five_channel_source(), tmp_path / "a.json", clock=Clock())
    actions.poll()
    actions.noteFcTelemetry(ARM_ON_5)
    assert actions.textFor("rec") == "не призначено"
    assert "«Запис» з нього прибрано" in actions.message and noted == ["remote-unassigned"]
    actions.noteFcTelemetry(ARM_ON_5)
    assert noted == ["remote-unassigned"], "said once"
    again = ControllerActions(five_channel_source(), tmp_path / "a.json")
    assert again.textFor("rec") == "не призначено", "saved"


def test_a_non_arm_fc_function_is_allowed_with_a_note(tmp_path):
    source = five_channel_source()
    actions = ControllerActions(source, tmp_path / "a.json", clock=Clock())
    actions.noteFcTelemetry(ARM_ON_5)
    actions.learn("rec")
    flip(actions, source, 6, (-1.0, -1.0, 1.0, 1.0, 1.0))
    assert actions.textFor("rec") == "канал 7" and "BEEPER" in actions.message
    assert next(a for a in actions.actions if a["key"] == "rec")["fc"] == "BEEPER"


def test_two_actions_on_one_switch_warned_and_fixed(tmp_path):
    on_3 = {"channel": 2, "low": -1, "high": 1}
    saved(tmp_path / "a.json", swap=on_3, rec=on_3)
    actions = ControllerActions(Source(), tmp_path / "a.json", clock=Clock())
    assert actions.conflicts == [{"channel": 2, "keys": ["swap", "rec"], "names": ["Поміняти потоки місцями", "Запис"]}]
    actions.fixConflict(2)
    assert (
        actions.conflicts == [] and actions.textFor("swap") == "канал 3" and actions.textFor("rec") == "не призначено"
    )


def test_assigning_a_used_switch_offers_to_move_it(tmp_path):
    actions, source, clock, swaps = make(tmp_path)
    actions.learnSwap()
    flip(actions, source, 2, (-1.0, -1.0, 1.0, 1.0, 1.0))
    actions.learn("rec")
    flip(actions, source, 2, (-1.0, -1.0, 1.0, 1.0, 1.0))
    assert actions.offer == {"key": "rec", "name": "Запис", "channel": 2, "other": "Поміняти потоки місцями"}
    actions.acceptOffer()
    assert actions.offer == {} and actions.textFor("rec") == "канал 3" and actions.textFor("swap") == "не призначено"


def test_live_position_in_words(tmp_path):
    from controller_actions import live_text

    entry = {"channel": 0, "low": 1000.0, "high": 2000.0}
    assert live_text("rec", entry, 1000) == "вгору · пише"
    assert live_text("rec", entry, 2000) == "вниз · не пише"
    assert live_text("preset", entry, 1500) == "посередині · пресет 1"
    assert live_text("swap", entry, 2000) == "вниз"
    assert live_text("zoom", entry, 1500) == "4,5×"
    actions, source, clock, swaps = make(tmp_path)
    actions.learn("rec")
    flip(actions, source, 2, (1.0, 1.0, -1.0, -1.0, -1.0))  # down → up (EdgeTX: up = −100 %)
    actions.setWatching(True)
    actions.poll()
    assert actions.live == {"rec": "вгору · пише"}


def test_status_line():
    from controller_actions import status_line

    assert status_line("", 0, True, {})["level"] == "bad"
    ok = status_line("script", 16, True, {"present": True, "state": {"text": "працює · 12 мс", "level": "ok"}})
    assert ok == {
        "text": "✓ Пульт: наш скрипт · 16 каналів · керування дроном: працює · 12 мс",
        "level": "ok",
        "problem": "",
        "note": "",
    }
    wait = status_line(
        "script", 16, True, {"present": True, "state": {"text": "чекаю, поки дрон на землі", "level": "warn"}}
    )
    assert wait == {
        "text": "⚠ Пульт: наш скрипт · 16 каналів — керування дроном: чекаю, поки дрон на землі",
        "level": "warn",
        "problem": "керування дроном: чекаю, поки дрон на землі",
        "note": "",
    }
    silent = status_line(
        "script", 16, True, {"present": True, "state": {"text": "камера не відповідає", "level": "bad"}}
    )
    assert silent["level"] == "bad" and silent["text"].startswith("✗")
    assert "старий скрипт" in status_line("script", 16, False, {})["text"]
    assert "один тумблер на дві дії" in status_line("script", 16, True, {}, conflicts=1)["text"]
    assert status_line("joystick", 4, True, {})["text"].startswith("⚠ Пульт: як джойстик · 4 канали")


def test_the_radio_s_own_problem_is_told_beside_a_gamepad():
    from controller_actions import status_line
    from controller_serial import radio_steps

    for diag, word in (
        ({"stage": "silent", "port": "COM19"}, "LUA"),
        ({"stage": "foreign", "port": "COM19"}, "LUA"),
        ({"stage": "busy", "port": "COM19", "users": ["EdgeTX Companion"]}, "EdgeTX Companion"),
    ):
        line = status_line("joystick", 6, True, {}, 0, diag)
        assert line["level"] == "warn" and "COM19" in line["problem"] and word in line["problem"], line
        usb, data, _drone = radio_steps("joystick", diag, {})
        assert usb["state"] == "ok" and usb["value"] == "COM19"
        assert data["state"] == "bad" and data["value"] == "лише джойстик" and word in data["text"], data
    # Nothing on USB but the gamepad: nothing to repair on a port.
    for diag in (None, {"stage": "no-port", "port": ""}):
        assert [s["state"] for s in radio_steps("joystick", diag, {})][:2] == ["ok", "ok"]
        assert "поставте наш скрипт" in status_line("joystick", 6, True, {}, 0, diag)["problem"]


def test_with_two_devices_on_usb_the_one_in_use_is_named():
    from controller_actions import status_line

    diag = {"stage": "ok", "port": "COM3"}
    assert status_line("script", 16, True, {}, 0, diag)["note"] == ""
    one = status_line("script", 16, True, {}, 0, diag | {"others": ["COM11"]})
    assert (
        one["note"]
        == "Пульт читаю з COM3. На COM11 ще один пристрій (пульт або польотник), станція його не використовує."
    )
    assert one["level"] == "ok" and one["problem"] == "", "no fault, no yellow card"
    two = status_line("script", 16, True, {}, 0, diag | {"others": ["COM11", "COM12"]})
    assert "На COM11, COM12 ще пристрої" in two["note"]


class WatchedSource:
    def __init__(self):
        self.told, self.diag, self.devices = [], {"stage": "silent", "port": "COM19"}, []

    def setWatched(self, on):  # noqa: N802
        self.told.append(on)

    def diagnosis(self):
        return self.diag

    def poll(self):
        return self.devices


def test_the_reader_knows_while_any_window_about_the_radio_is_open(tmp_path):
    source = WatchedSource()
    actions = ControllerActions(source, tmp_path / "a.json", clock=Clock())
    actions.setWatching(True)  # «Пульт»
    actions.setWatching(True)  # the instructions over it
    actions.setWatching(False)
    assert source.told == [True]
    actions.setWatching(False)
    actions.setWatching(False)
    assert source.told == [True, False]
    actions.setWatching(True)
    actions.shutdown()  # the station quits with the window open
    assert source.told == [True, False, True, False]


def test_the_open_card_follows_the_radio_s_problem_beside_a_gamepad(tmp_path):
    source = WatchedSource()
    source.devices = Source().poll()
    actions = ControllerActions(source, tmp_path / "a.json", clock=Clock())
    actions.setWatching(True)
    actions.poll()
    drawn = []
    actions.channelsChanged.connect(lambda: drawn.append(actions.statusLine({})["problem"]))
    source.diag = {"stage": "foreign", "port": "COM19"}
    actions.poll()
    assert drawn and "інші дані" in drawn[-1], "the sticks rest, the card is drawn anew all the same"


def test_target_switch_steps_are_edges():
    from controller_actions import target_steps

    assert target_steps(0, 1) == ["capture"] and target_steps(2, 1) == ["capture"], "entering the middle captures"
    assert target_steps(1, 2) == ["release"] and target_steps(0, 2) == ["release"], "up releases"
    assert target_steps(1, 0) == [] and target_steps(2, 0) == [], "down is neutral"
    assert target_steps(1, 1) == [] and target_steps(0, 0) == []


def test_target_switch_in_flight_captures_on_entering_only(tmp_path):
    source, clock = Source(), Clock()
    actions = ControllerActions(source, tmp_path / "a.json", clock=clock)
    steps = []
    actions.targetStep.connect(steps.append)
    actions.learn("target")
    assert actions.textFor("target") == "Натисніть/перемкніть тумблер захвату…"
    flip(actions, source, 2, (-1.0, -1.0, 1.0, 1.0, 1.0))  # the channel is found by itself from the movement
    assert actions.textFor("target") == "канал 3" and actions.targetPosition == ""
    source.channels[2] = 1.0
    actions.setActive(True)
    actions.poll()
    assert actions.targetPosition == "вниз · нейтрально" and steps == [], "starting a flight never captures"
    for value in (0.0, 0.0):  # middle (stable for 2 samples)
        source.channels[2] = value
        actions.poll()
    assert steps == ["capture"] and actions.targetPosition == "посередині · захват"
    for _ in range(2):  # down (+100 %): neutral, the target stays
        source.channels[2] = 1.0
        actions.poll()
    assert steps == ["capture"]
    for _ in range(2):  # up (−100 % on EdgeTX): released
        source.channels[2] = -1.0
        actions.poll()
    assert steps == ["capture", "release"] and actions.targetPosition == "вгору · захват вимкнено"
    for _ in range(2):  # a new target: up -> middle
        source.channels[2] = 0.0
        actions.poll()
    assert steps == ["capture", "release", "capture"]
    actions.setActive(False)
    assert actions.targetPosition == ""


def test_the_zone_actions_are_gone(tmp_path):
    """Owner 2026-12-16: «Зона» removed: no «Зона» switch, no «Зум зони» knob; an old assignment is dropped."""
    from controller_actions import KEYS

    assert "zone" not in KEYS and "zoneZoom" not in KEYS
    import json

    (tmp_path / "a.json").write_text(json.dumps({"zone": {"channel": 5, "low": -1, "high": 1}}), encoding="utf-8")
    actions = ControllerActions(Source(), tmp_path / "a.json", clock=Clock())
    assert "zone" not in actions._config


def test_target_switch_never_takes_the_fc_arm_channel(tmp_path):
    source = Source()
    actions = ControllerActions(source, tmp_path / "a.json", clock=Clock())
    actions.noteFcTelemetry({"fcSwitches": [{"channel": 2, "name": "ARM", "kind": "arm", "block": True}]})
    actions.learn("target")
    flip(actions, source, 2, (-1.0, -1.0, 1.0, 1.0, 1.0))
    assert actions.textFor("target") == "не призначено" and "ARM" in actions.message


def test_target_switch_learnt_down_to_middle_still_has_three_positions(tmp_path):
    """The drone, 2.1.25: «Призначити» saw only down → middle (988 → 1500 µs) and kept 988…1500, so the middle read as
    «up» (release) and a capture never came. A switch takes its whole travel round the radio's centre; an old saved
    file heals at load."""
    from controller_actions import switch_travel

    assert switch_travel("target", 988, 1500) == (988, 2012)
    assert switch_travel("target", 1500, 2012) == (988, 2012)
    assert switch_travel("target", -1.0, 0.0) == (-1.0, 1.0)
    assert switch_travel("target", 0, 32767.5) == (0, 65535)
    assert switch_travel("zoom", 1462, 2012) == (1462, 2012), "a knob keeps what it was shown"
    saved(tmp_path / "a.json", target={"channel": 2, "low": 988, "high": 1500})
    source, clock = Source(), Clock()
    source.channels = [1500.0, 1500.0, 2012.0, 1500.0]
    actions = ControllerActions(source, tmp_path / "a.json", clock=clock)
    steps = []
    actions.targetStep.connect(steps.append)
    actions.setActive(True)
    actions.poll()
    for value in (1500.0, 1500.0, 988.0, 988.0, 1500.0, 1500.0):  # 988 = up on EdgeTX
        source.channels[2] = value
        actions.poll()
    assert steps == ["capture", "release", "capture"], steps
    actions.setActive(False)


def test_target_switch_with_real_values_middle_captures_up_releases_down_nothing(tmp_path):
    """EdgeTX/OpenTX: a switch UP is −100 % = 1000 µs, down 2000 (the drone, 2.1.26: the owner's K9 up read 988 and
    showed «вниз»). Assigned by flipping down → middle only: middle captures, up (1000) releases, down (2000) nothing."""
    source, clock = Source(), Clock()
    source.channels = [1500.0, 1500.0, 2000.0, 1500.0]
    actions = ControllerActions(source, tmp_path / "a.json", clock=clock)
    steps = []
    actions.targetStep.connect(steps.append)
    actions.learn("target")
    flip(actions, source, 2, (2000.0, 2000.0, 1500.0, 1500.0, 1500.0))  # only down → middle while assigning
    assert actions.textFor("target") == "канал 3"
    source.channels[2] = 2000.0
    actions.setActive(True)
    actions.poll()
    assert actions.targetPosition.startswith("вниз") and steps == []
    for value, want in ((1500.0, ["capture"]), (2000.0, []), (1000.0, ["release"]), (1500.0, ["capture"])):
        steps.clear()
        for _ in range(2):
            source.channels[2] = value
            actions.poll()
        assert steps == want, (value, steps)
    assert actions.targetPosition.startswith("посередині")
    actions.setActive(False)


def test_update_rate_and_switch_positions(tmp_path):
    actions, source, clock, _swaps = make(tmp_path)
    assert actions.updateHz == 0
    for i in range(11):  # 10 frames per 0.2 s of the fake clock = 50 Hz
        clock.now += 0.02
        actions.poll()
    assert actions.updateHz == 50
    actions.learn("rec")
    for value in (2000, 2000, 1000, 1000, 1000, 1000):  # down → up (EdgeTX: up = low)
        source.channels = [value] + list(source.channels[1:])
        clock.now += 0.02
        actions.poll()
    assert actions.livePos["rec"] == 2


def test_age_history_failsafes_and_arm(tmp_path):
    actions = ControllerActions(Source(), tmp_path / "actions.json")
    for _ in range(12):
        actions.noteLink({"on": True, "ageMs": 20, "state": "active"})
    for _ in range(3):
        actions.noteLink({"on": True, "ageMs": None})
    actions.noteLink({"on": True, "ageMs": 30, "state": "failsafe"})
    actions.noteLink({"on": True, "ageMs": 30, "state": "failsafe"})
    hist = actions.ageHistory
    assert hist["step"] == 5 and hist["span"] == 900
    assert hist["values"][0] == 20 and hist["lost"][-1] is False
    assert any(hist["lost"]), "seconds without a link are marked lost"
    home = ControllerActions(Source(), tmp_path / "home.json")
    for _ in range(20):
        home.noteLink({"on": False})
    assert home.ageHistory["lost"] and not any(
        home.ageHistory["lost"]
    ), "controls off on purpose: no red (bench 2.1.46)"
    assert actions.failsafeCount == 1, "one entry into the failsafe, not one per second"
    assert actions.armState == ""
    actions.noteFcTelemetry({"armed": True})
    assert actions.armState == "armed"
    actions.noteFcTelemetry({"armed": False})
    assert actions.armState == "disarmed"
