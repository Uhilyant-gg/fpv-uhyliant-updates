"""A station that only looks on asks the pilot's camera nothing by its own timers (O26)."""

from __future__ import annotations

import pytest

import encoder_access
import test_camera_gain
import test_camera_picture
import test_camera_pip
import test_camera_refresh
import test_camera_zone
import test_usb_picture


def gain(tmp_path):
    agent = test_camera_gain.Agent()
    part = test_camera_gain.make(agent)
    return part.tick, agent, agent.asked


def refresh(tmp_path):
    agent = test_camera_refresh.Agent()
    clock = test_camera_gain.Clock()
    part = test_camera_refresh.cr.CameraRefresh(
        test_camera_refresh.Devices(), test_camera_refresh.Connections(), agent, run_async=False, poll_ms=0, clock=clock
    )

    def tick():
        clock.now += 1000
        part.refresh()

    return tick, agent, agent.asked


def zone(tmp_path):
    part, agent, clock = test_camera_zone.make()

    def tick():
        clock.t += 10
        part.refresh()

    return tick, agent, agent.calls


def pip(tmp_path):
    agent = test_camera_pip.Agent()
    clock = test_camera_gain.Clock()
    part, _ = test_camera_pip.make(agent, clock=clock)

    def tick():
        clock.now += 1000
        part.refresh()

    return tick, agent, agent.calls


def picture(tmp_path):
    clock = test_camera_gain.Clock()
    part, agent = test_camera_picture.make(tmp_path, clock=clock)
    part.watch("cam")

    def tick():
        clock.now += 1000
        part.tick()

    return tick, agent, agent.calls


def usb(tmp_path):
    clock = test_camera_gain.Clock()
    part, agent, _ = test_usb_picture.make(tmp_path, clock=clock)
    part.watch(True)

    def tick():
        clock.now += 1000
        part.tick()

    return tick, agent, agent.calls


@pytest.mark.parametrize("part", [gain, refresh, zone, pip, picture, usb])
def test_a_viewers_timer_asks_nothing_and_goes_on_when_the_controls_come(part, tmp_path):
    tick, agent, asked = part(tmp_path)
    tick()
    assert asked, "the pilot's station asks"
    agent.readOnly = True
    del asked[:]
    for _ in range(5):
        tick()
    assert asked == []
    agent.readOnly = False
    tick()
    tick()
    assert asked, "by itself, at the next look"


def test_leaving_the_flight_he_watched_stops_nothing_on_the_camera():
    part, agent = test_camera_pip.make()
    part.refresh()
    agent.readOnly = True
    part.refresh()
    del agent.calls[:]
    part._devices.activeId = ""
    part.refresh()
    assert agent.calls == []


def test_camera_2_is_not_told_lost_to_a_viewer():
    clock = test_camera_gain.Clock()
    part, agent = test_camera_pip.make(clock=clock)
    part.refresh()
    agent.readOnly = True
    for _ in range(5):
        clock.now += 60
        part.refresh()
    assert part.lostText == ""


def test_the_cameras_settings_say_who_flies_it(tmp_path):
    part, agent = test_camera_picture.make(tmp_path)
    agent.readOnly, agent.readOnlyWhy = True, "Керує станція «Орел»: змінювати камеру й дрон може лише вона."
    part.watch("cam")
    assert part.reason("cam") == agent.readOnlyWhy


def test_an_agent_that_says_nothing_about_it_is_asked_as_ever():
    class Agent:
        def runs_ours_at(self, host):
            return host == "10.0.0.2"

    assert encoder_access.may_ask(Agent(), "10.0.0.2")
    assert not encoder_access.may_ask(Agent(), "10.0.0.3") and not encoder_access.may_ask(Agent(), "")
