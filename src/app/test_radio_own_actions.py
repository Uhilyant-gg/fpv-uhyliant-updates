"""The switch actions belong to the radio they were made on (bench 2026-12-28, fault H: channel 9 of a new radio started
the target action assigned on the old one)."""

import json
import math

import radio_records
from controller_actions import NAME_WAIT_S, ControllerActions
from controller_serial import RadioSerialSource
from test_controller_serial import Port, frame

OLD, NEW = "tx16s 00000000000000aa", "pocket 00000000000000bb"
SWITCH = 8  # channel 9


class Radio:
    """What the station reads now: ``name`` = who the script says it is (None: it does not)."""

    def __init__(self, name=OLD, via="script"):
        self.name, self.via, self.there = name, via, True
        self.channels, self.sticks = [1500.0] * 16, [0.0, 0.0, -1.0, 0.0]

    def poll(self):
        if not self.there:
            return []
        found = {"vendorId": 0x483, "productId": 0x5740, "name": "R", "via": self.via, "unit": "us"}
        return [dict(found, channels=list(self.channels), sticks=self.sticks and list(self.sticks), radio=self.name)]


class Bench:
    def __init__(self, path, radio):
        self.now, self.radio, self.done = 0.0, radio, []
        self.actions = ControllerActions(radio, path, clock=lambda: self.now)
        self.actions.actionRequested.connect(lambda key, pos: self.done.append((key, pos)))
        self.actions.actionValue.connect(lambda key, value: self.done.append((key, value)))
        self.actions.targetStep.connect(lambda step: self.done.append(("target", step)))

    def look(self, times=3, step=0.05):
        for _ in range(times):
            self.now += step
            self.actions.poll()

    def flip(self, channel=SWITCH):
        """Down, middle, up, down."""
        for value in (2012.0, 1500.0, 988.0, 2012.0):
            self.radio.channels[channel] = value
            self.look()

    def assign(self, key, channel=SWITCH):
        self.actions.learn(key)
        self.flip(channel)
        assert self.actions.textFor(key) == f"канал {channel + 1}", self.actions.message

    def plug(self, name, via="script"):
        self.radio.there = False
        self.look()
        self.radio.name, self.radio.via, self.radio.there = name, via, True
        self.look()


def bench(tmp_path, name=OLD, via="script"):
    return Bench(tmp_path / "a.json", Radio(name, via))


def test_the_old_radio_s_switches_do_nothing_on_a_new_one_and_come_back(tmp_path):
    b = bench(tmp_path)
    b.assign("target")
    b.actions.setActive(True)
    b.plug(NEW)
    b.flip()
    assert b.done == [] and b.actions.textFor("target") == "не призначено" and b.actions.message == ""
    assert b.actions.targetPosition == "" and not b.actions.switchHoldsCapture()
    b.plug(OLD)
    assert b.actions.textFor("target") == "канал 9" and b.done == [], "back, and nothing starts by the plugging alone"
    b.flip()
    assert ("target", "capture") in b.done


def test_each_radio_keeps_its_own_also_after_a_restart(tmp_path):
    b = bench(tmp_path)
    b.assign("rec")
    b.plug(NEW)
    b.assign("rec", 9)
    again = Bench(tmp_path / "a.json", Radio(OLD))
    again.actions.setActive(True)
    again.look()
    assert again.actions.textFor("rec") == "канал 9"
    again.flip(9)
    assert again.done == []
    again.flip(8)
    assert again.done
    again.plug(NEW)
    assert again.actions.textFor("rec") == "канал 10"


def test_a_restart_with_another_radio(tmp_path):
    b = bench(tmp_path)
    b.assign("rec")
    again = Bench(tmp_path / "a.json", Radio(NEW))
    again.actions.setActive(True)
    again.look()
    again.flip()
    assert again.done == []


def test_a_radio_that_does_not_say_who_it_is_starts_nothing_and_the_reason_is_shown(tmp_path):
    b = bench(tmp_path)
    b.assign("rec")
    b.actions.setActive(True)
    b.plug(None)
    b.flip()
    assert b.done == [] and b.now > NAME_WAIT_S and b.actions.textFor("rec") == "не призначено"
    assert "як флешку" in b.actions.message and "який це пульт" in b.actions.message
    assert not b.actions.sticksKnown, "«Пульт» and the instructions ask for the script"
    b.actions.learn("rec")
    assert not b.actions.learning and "який це пульт" in b.actions.message, "nothing to keep it for"
    b.plug(OLD)
    assert b.actions.textFor("rec") == "канал 9" and b.actions.message == "", "nothing of it was lost"


def test_nothing_acts_before_the_radio_has_said_who_it_is(tmp_path):
    """Also in the moment before the reason is shown."""
    b = bench(tmp_path)
    b.assign("target")
    b.actions.setActive(True)
    b.look()
    b.radio.name = None
    b.radio.channels[SWITCH] = 1500.0
    b.look(4, 0.01)
    assert b.done == [] and not b.actions.switchHoldsCapture()
    assert "який це пульт" not in b.actions.message, "too early to say so"
    b.radio.name = OLD
    b.look()
    assert b.done, "the same radio again: its switch was moved meanwhile"


def test_the_windows_are_told_when_the_reason_comes_and_goes(tmp_path):
    """The reason appears by time alone, on a station that has never known a radio: without the signal nobody sees it."""
    b = bench(tmp_path, None)
    told = []
    b.actions.changed.connect(lambda: told.append(b.actions.message))
    b.look(20)
    assert len(told) == 1 and "який це пульт" in told[0]
    b.radio.there = False
    b.look()
    assert told[1:] == [""]


def test_two_radios_without_a_name_do_not_share_the_stick_order(tmp_path):
    b = bench(tmp_path, None)
    b.radio.sticks = [0.0] * 4
    assert not b.actions.throttleUnknown(), "no radio"
    b.look()
    assert b.actions.throttleUnknown()
    move_throttle(b)
    assert b.actions.throttleChannel() == 0 and not b.actions.throttleUnknown()
    b.plug(None)
    assert b.actions.throttleChannel() == 2 and b.actions.throttleUnknown()


def test_a_joystick_starts_nothing(tmp_path):
    """Every EdgeTX radio looks the same as a joystick, and its axes are not the script's channels."""
    b = bench(tmp_path)
    b.assign("rec", 5)
    b.actions.setActive(True)
    b.plug(None, "joystick")
    b.flip(5)
    assert b.done == [] and "джойстик" in b.actions.message


def test_actions_saved_without_a_radio_are_dropped(tmp_path):
    path, old = tmp_path / "a.json", tmp_path / "controller-actions.json"
    old.write_text(
        '{"actions": {"rec": {"channel": 8, "low": 988, "high": 2012}}, "sticks": {"газ": 0}}', encoding="utf-8"
    )
    b = Bench(path, Radio(OLD))
    b.actions.setActive(True)
    before = old.read_bytes()
    b.look()
    assert "Призначте" in b.actions.message
    told_once = Bench(path, Radio(OLD))
    told_once.look()
    assert told_once.actions.message == ""
    b.flip()
    assert b.done == [] and b.actions.textFor("rec") == "не призначено" and b.actions.sticks["газ"] == 2
    b.assign("rec")
    again = Bench(path, Radio(OLD))
    again.look()
    assert again.actions.message == "" and again.actions.textFor("rec") == "канал 9"
    assert old.read_bytes() == before, "an older station of the same account still works with it"


def move_throttle(b):
    for step in range(80):
        v = math.sin(step / 5)
        b.radio.sticks = [0.0, 0.0, v, 0.0]
        b.radio.channels[0] = 1500 + v * 500  # its throttle is channel 1
        b.look(1)


def test_the_stick_order_belongs_to_the_radio_too(tmp_path):
    b = bench(tmp_path)
    move_throttle(b)
    assert b.actions.throttleChannel() == 0
    b.plug(NEW)
    assert b.actions.throttleChannel() == 2, "the usual order until its own sticks have moved"
    b.plug(OLD)
    assert b.actions.throttleChannel() == 0


def test_the_controller_s_arm_switch_is_kept_free_on_every_radio(tmp_path):
    """«Заборона арму»: an action kept from another day on the channel that is ARM now is taken off when its radio comes."""
    b = bench(tmp_path)
    b.assign("rec")
    b.plug(NEW)
    b.actions.setActive(True)
    b.actions.noteFcTelemetry({"fcSwitches": [{"channel": SWITCH, "name": "ARM", "kind": "arm", "block": True}]})
    b.plug(OLD)
    b.flip()
    assert b.done == [] and b.actions.textFor("rec") == "не призначено" and "ARM польотника" in b.actions.message


def test_an_assignment_begun_on_one_radio_does_not_end_on_another(tmp_path):
    b = bench(tmp_path)
    b.look()
    b.actions.learn("rec")
    b.look()
    b.plug(NEW)
    b.flip()
    assert not b.actions.learning and b.actions.textFor("rec") == "не призначено"


def test_a_broken_file_is_no_assignment(tmp_path):
    for text in ('{"last": 5, "radios": []}', '{"last": [], "radios": {"x": 5, "' + OLD + '": {"actions": 7}}}', "[1]"):
        (tmp_path / "a.json").write_text(text, encoding="utf-8")
        b = bench(tmp_path)
        b.look()
        assert b.actions.textFor("rec") == "не призначено"


def test_the_file_does_not_grow_without_end(tmp_path, monkeypatch):
    monkeypatch.setattr(radio_records, "MAX_RADIOS", 16)
    b = bench(tmp_path)
    b.assign("rec")
    for n in range(40):
        b.plug(f"pocket {n:016x}")
        b.assign("rec")
    kept = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))["radios"]
    assert len(kept) <= 16 and f"pocket {39:016x}" in kept


def test_the_file_keeps_its_radios_when_another_one_is_only_plugged_in(tmp_path):
    b = bench(tmp_path)
    b.assign("rec")
    kept = radio_records.load(tmp_path / "a.json")[0]
    b.plug(NEW)
    radios, last = radio_records.load(tmp_path / "a.json")
    assert radios == kept and last == NEW


def test_a_record_from_another_pc_is_taken_at_once_also_for_the_radio_plugged_in(tmp_path):
    path = tmp_path / "a.json"
    b, elsewhere = bench(tmp_path), Bench(tmp_path / "b.json", Radio(OLD))
    b.look()
    elsewhere.assign("rec", 9)
    assert radio_records.put(path, OLD, radio_records.load(tmp_path / "b.json")[0][OLD])
    b.look()
    assert b.actions.textFor("rec") == "канал 10"
    b.actions.setActive(True)
    b.look()
    assert b.done == []
    b.flip(9)
    assert b.done
    zoom = {"channel": 5, "low": 988, "high": 2012, "at": 5}
    radio_records.put(path, NEW, {"actions": {"zoom": zoom}})
    radio_records.put(path, OLD, {"actions": {"zoom": zoom}})
    b.assign("pip", 10)  # begun before the next look: nothing of the others is lost
    assert radio_records.load(path)[0][NEW]["actions"] == {"zoom": zoom}
    b.look()
    assert [b.actions.textFor(k) for k in ("rec", "pip", "zoom")] == ["канал 10", "канал 11", "канал 6"]


def test_a_file_that_cannot_be_read_now_is_not_written_over(tmp_path, monkeypatch):
    """An antivirus holds it: «no records» would then be saved over everything (review of #1025)."""
    b = bench(tmp_path)
    b.assign("rec")
    before = (tmp_path / "a.json").read_bytes()
    real = type(tmp_path).read_text

    def held(self, *a, **k):
        if self.name == "a.json":
            raise PermissionError(13, "held")
        return real(self, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(type(tmp_path), "read_text", held)
        b.plug(NEW)
        b.assign("pip", 9)
        b.plug(OLD)
        assert b.actions.textFor("rec") == "канал 9", "what was read before still works"
        assert (tmp_path / "a.json").read_bytes() == before
    b.plug(NEW)
    assert b.actions.textFor("pip") == "канал 10" and "Не вдалося записати" in b.actions.message
    b.assign("rec", 10)
    kept = radio_records.load(tmp_path / "a.json")[0]
    assert set(kept[OLD]["actions"]) == {"rec"} and set(kept[NEW]["actions"]) == {"rec", "pip"}


def test_only_a_radio_that_is_here_loses_an_action_to_this_drone_s_arm_switch(tmp_path):
    """It was assigned on another PC, for another drone."""
    b = bench(tmp_path)
    b.look()
    b.actions.noteFcTelemetry({"fcSwitches": [{"channel": SWITCH, "name": "ARM", "kind": "arm", "block": True}]})
    b.radio.there = False
    b.look()
    rec = {"channel": SWITCH, "low": 988.0, "high": 2012.0, "at": 5}
    radio_records.put(tmp_path / "a.json", OLD, {"actions": {"rec": rec}})
    b.look()
    assert radio_records.load(tmp_path / "a.json")[0][OLD]["actions"] == {"rec": rec}
    b.actions.setActive(True)
    b.radio.there = True
    b.look()
    b.flip()
    assert b.done == [] and b.actions.textFor("rec") == "не призначено" and "ARM польотника" in b.actions.message


def test_a_restored_copy_is_the_pilot_s_newest_wish():
    data = {"radios": {OLD: {"actions": {"rec": {"channel": 1, "low": 0, "high": 1, "at": 5}}}, "x": 3}}
    back = radio_records.restored(data)["radios"][OLD]
    cloud = {"actions": {"rec": {"at": 50}}}
    assert radio_records.join(back, cloud)["actions"]["rec"]["channel"] == 1


def test_a_full_disk_does_not_leave_an_action_on_the_arm_switch(tmp_path, monkeypatch):
    b = bench(tmp_path)
    b.assign("rec")
    b.plug(NEW)
    b.actions.setActive(True)
    b.actions.noteFcTelemetry({"fcSwitches": [{"channel": SWITCH, "name": "ARM", "kind": "arm", "block": True}]})

    def full(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(radio_records, "write_json_atomic", full)
    b.plug(OLD)
    b.flip()
    assert b.done == [] and b.actions.textFor("rec") == "не призначено"
    b.assign("rec", 9)
    assert "Не вдалося записати" in b.actions.message
    b.flip(9)
    assert b.done, "it works until the restart"
    monkeypatch.undo()
    b.assign("pip", 10)
    assert "Не вдалося" not in b.actions.message
    assert set(radio_records.load(tmp_path / "a.json")[0][OLD]["actions"]) == {"rec", "pip"}


def test_the_throttle_is_not_known_on_an_old_script_nor_right_after_a_swap(tmp_path):
    b = bench(tmp_path)
    move_throttle(b)
    assert b.actions.throttleUnknown() == ""
    b.radio.there = False
    b.look()
    b.radio.there, b.radio.name = True, None
    b.look(3, 0.01)
    assert b.actions.throttleChannel() == 0 and "впізнає" in b.actions.throttleUnknown(), "still the old radio's order"
    b.look(20)
    assert "порухайте газ" in b.actions.throttleUnknown()
    b.radio.sticks = None
    b.look()
    assert "старий скрипт" in b.actions.throttleUnknown()


# -- the name on its way: the script's frame ---------------------------------------------------------------------


def named(text):
    data = text.encode()
    body = bytes([len(data)]) + data
    return b"UI" + body + bytes([sum(body) % 256])


def test_the_script_says_which_radio_it_is():
    now, ports = [0.0], {"COM5": Port()}
    source = RadioSerialSource(ports=lambda: list(ports), open_port=lambda n: ports[n], clock=lambda: now[0])
    source.poll()
    ports["COM5"].data = named(OLD) + frame([0] * 16)
    assert source.poll()[0]["radio"] == OLD
    ports["COM5"].data = frame([0] * 16)
    assert source.poll()[0]["radio"] == OLD
    now[0] += 0.1
    source._close()
    now[0] += 5
    source.poll()
    ports["COM5"].data = frame([0] * 16)
    assert source.poll()[0]["radio"] is None, "opened anew: it may be another one"


def test_a_name_that_is_not_ours_is_no_name():
    for text in ("tx16s", "tx16s ", " 00000000000000aa", "tx16s 00aa", "a b 00000000000000aa", "x" * 40):
        now, port = [0.0], Port()
        source = RadioSerialSource(ports=lambda: ["COM5"], open_port=lambda n: port, clock=lambda: now[0])
        source.poll()
        port.data = named(text) + frame([0] * 16)
        found = source.poll()
        assert found and found[0]["radio"] is None, text


def test_a_copy_of_an_older_station_is_still_restored():
    from station_backup import _valid_files

    old = {"server": {}, "personal": {"controller-actions.json": {"actions": {}}, "map-marks.json": []}}
    assert _valid_files(old)["personal"] == {"map-marks.json": []}
