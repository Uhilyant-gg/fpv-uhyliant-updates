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

    def says(self, armed):
        self.telemetry.telemetry = {"armed": armed, "connected": armed is not None}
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


def test_every_step_that_restarts_the_station_or_gives_the_port_asks_it():
    from source_text import startup_text

    source = startup_text()
    assert "drone_armed = armed_drone.flies" in source and "telemetry.changed.connect(armed_drone.note)" in source
    assert "account.droneArmed = drone_armed" in source and "or drone_armed()" in source
    assert "addUpdateBlocker('автопілот озброєний', drone_armed)" in source
