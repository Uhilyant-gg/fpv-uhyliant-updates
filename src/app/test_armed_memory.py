"""An armed drone that is heard no more flies on (third review of PR 1088)."""

from __future__ import annotations

from types import SimpleNamespace

import armed_memory


class Station:
    def __init__(self):
        self.now, self.active, self.elsewhere = 1000.0, "c1", ""
        self.telemetry = SimpleNamespace(telemetry={})
        self.drone = armed_memory.ArmedMemory(
            self.telemetry, lambda: self.active, lambda device: self.elsewhere == device, lambda: self.now
        )

    def says(self, armed, at=None):
        self.telemetry.telemetry = {"armed": armed, "connected": armed is not None, "armedAt": at}
        self.drone.note()


def test_armed_then_unknown_is_still_flying():
    station = Station()
    assert not station.drone.flies(), "nothing was heard: nothing is known to fly"
    station.says(True)
    station.active = ""  # «Вийти» with the motors on: the data end 3 s later
    station.says(None)
    station.now += 600
    assert station.drone.flies() and station.drone.device() == "c1"


def test_it_ends_when_seen_disarmed_or_flown_by_another_station_or_at_last_by_itself():
    station = Station()
    station.says(True)
    station.says(None)
    station.active = "c2"
    station.says(False)
    assert station.drone.flies(), "another drone on the ground says nothing about the first"
    station.active = "c1"
    station.says(False)
    assert not station.drone.flies() and station.drone.device() == ""
    station.says(None)
    assert not station.drone.flies()

    station.says(True)
    station.says(None)
    station.elsewhere = "c1"
    assert not station.drone.flies()
    station.elsewhere = ""
    assert not station.drone.flies(), "the other station has it since"

    station.says(True)
    station.says(None)
    station.now += armed_memory.LONGEST_S + 1
    assert not station.drone.flies(), "not for ever"


def test_a_drone_another_station_flies_is_not_remembered():
    """Fourth review, N3: its data are seen here too, and this station waited an hour for a flight that is not its own."""
    station = Station()
    station.elsewhere = "c1"
    station.says(True)
    assert not station.drone.flies() and station.drone.device() == "", "not while its data come"
    station.says(None)
    station.elsewhere = ""
    assert not station.drone.flies(), "nor after them"
    station.says(True)
    station.elsewhere = "c1"  # handed over in flight
    station.says(True)
    station.elsewhere = ""
    station.says(None)
    assert not station.drone.flies()


def test_the_mark_stays_with_the_camera_whose_data_it_was():
    """Fourth review, N6: another camera is opened and the screen still shows the last word of the first one."""
    station = Station()
    station.says(True, at=999.9)
    station.active, station.now = "c2", 1002.0
    station.says(True, at=999.9)
    assert station.drone.device() == "c1" and station.drone.flies()
    station.active, station.now = "c3", 1002.5
    station.says(True, at=999.9)
    assert station.drone.device() == "c1", "nor with the one after it"
    station.now = 1003.0
    station.says(False, at=1002.9)
    assert station.drone.flies() and station.drone.device() == "c1", "the other one is on the ground, not the first"
    station.says(True, at=1003.1)
    assert station.drone.device() == "c3", "its own word"


def test_the_drone_that_is_silent_is_told_with_both_ways_out(tmp_path):
    """Fourth review, N4: «вимкніть мотори» helps nobody whose drone lies there with its battery off."""
    from account import AccountRuntime

    station = Station()
    assert not station.drone.silent()
    station.says(True)
    assert station.drone.flies() and not station.drone.silent(), "it is heard: seen armed now"
    station.says(None)
    assert station.drone.silent()
    text = armed_memory.SILENT
    assert "мовчить" in text and "відкрийте цю камеру ще раз" in text and "закрийте й відкрийте станцію" in text

    account = AccountRuntime(tmp_path / "accounts.json")
    account.createPerson("Сокіл", "s@x.com", "sokil-pass")
    account.droneArmed, account.droneSilent = station.drone.flies, station.drone.silent
    for why in (
        account.whyNotSwitch(),  # another server, and «Видалити акаунт назавжди»
        account.switchAccount(account.personId, ""),
        account.removePerson(account.personId, "sokil-pass"),
    ):
        assert why == text + "."
    station.says(True)
    assert "Мотори увімкнено" in account.whyNotSwitch()


def test_the_update_says_the_same_about_a_silent_drone():
    from source_text import startup_text

    source = startup_text()
    assert "addUpdateBlocker('автопілот озброєний', lambda: drone_armed() and not armed_drone.silent())" in source
    assert "addUpdateBlocker(armed_memory.SILENT, armed_drone.silent)" in source
    assert "account.droneSilent = armed_drone.silent" in source
    assert "armed_drone.whose = lambda: fc_link.stream_device or d.activeId" in source, "whose data the readers hear"


def test_every_step_that_restarts_the_station_or_gives_the_port_asks_it():
    from source_text import startup_text

    source = startup_text()
    assert "drone_armed = armed_drone.flies" in source and "telemetry.changed.connect(armed_drone.note)" in source
    assert "account.droneArmed = drone_armed" in source and "or drone_armed()" in source
