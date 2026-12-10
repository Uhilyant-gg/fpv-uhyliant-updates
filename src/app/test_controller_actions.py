from controller_actions import ControllerActions, pick_moved_channel, position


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
    assert [position(v, -1, 1) for v in (-1, -0.1, 0.1, 1)] == [0, 1, 1, 2]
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


def test_learning_gives_up_after_a_while(tmp_path):
    actions, source, clock, swaps = make(tmp_path)
    actions.learnSwap()
    actions.poll()
    clock.now += 11
    actions.poll()
    assert not actions.learning and actions.message.startswith("Тумблер не помічено")
    actions.clearSwap()
    assert not actions.assigned


def flip(actions, source, channel, values):
    for value in values:
        source.channels[channel] = value
        actions.poll()


def test_old_file_with_only_the_swap_switch_is_kept(tmp_path):
    (tmp_path / "actions.json").write_text('{"swap": {"channel": 2, "low": -1, "high": 1}}', encoding="utf-8")
    actions = ControllerActions(Source(), tmp_path / "actions.json")
    assert actions.swapText == "канал 3" and actions.textFor("ircut") == "не призначено"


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
    assert values == [("zoom", 0.5)], values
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
    for v in (-0.86, -0.85, -0.84, -1.0):  # 0,07 (≈1,5×), two steps of jitter, then the bottom (1×)
        source.channels[3] = v
        actions.poll()
    assert [t for _k, t, _d in noted] == ["Пульт, канал 4: зум 1,5×", "Пульт, канал 4: зум 1,0×"], noted
    assert noted[0][0] == "remote-zoom" and noted[0][2]["channel"] == 4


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
