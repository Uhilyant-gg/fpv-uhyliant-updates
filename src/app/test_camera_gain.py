"""«Чіткість відео» follows the camera's gain (Тести 2.1.3, item 17: in the dark it doubled the sensor's noise)."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication

import camera_gain
from camera_gain import CameraGain, parse_gain, sharpen_for

# The start of Waybeam's /api/v1/ae answer as the agent passes it back: ≤600 bytes, cut in the middle.
AE_DARK = (
    '{"ok":true,"data":{"sensor_plane":{"sensor_gain_x1024":44032,"comp_gain_x1024":2048,"shutter_us":33333},'
    '"exposure_info":{"stable":true,"reach_boundary":true,"long_us":33333,"long_sensor_gain_x1024":44032,'
    '"long_isp_gain_x1024":2020,"short_us":0,"luma_y":31,"avg_y":29,"scene_target":56,"hist1":[12,30,4'
)[:600]
APP = QCoreApplication.instance() or QCoreApplication([])
AE_DAY = '{"ok":true,"data":{"sensor_plane":{"sensor_gain_x1024":1024,"comp_gain_x1024":1024,"shutter_us":2000}'


def test_the_gain_is_read_from_a_cut_short_answer():
    assert round(parse_gain(AE_DARK)) == 85  # 43× sensor × 1,97× ISP: the owner's dark wall (isp_again ≈ 86780)
    assert parse_gain(AE_DAY) == 1.0  # no exposure_info in the part that came: the sensor plane
    assert parse_gain('{"ok":true,"data":{"sensor_plane":{"sensor_ga') == 0.0
    assert parse_gain("") == 0.0 and parse_gain(None) == 0.0


def test_sharpening_follows_the_gain():
    assert sharpen_for(0) == 1.0  # not known: as before
    assert sharpen_for(1) == 1.0 and sharpen_for(camera_gain.FULL_GAIN) == 1.0
    assert sharpen_for(16) == 0.7 and sharpen_for(23) == 0.5 and sharpen_for(45) == 0.2
    assert sharpen_for(camera_gain.NONE_GAIN) == 0.0 and sharpen_for(85) == 0.0
    shares = [sharpen_for(g) for g in range(1, 100)]
    assert shares == sorted(shares, reverse=True)


class Devices:
    activeId = "cam1"


class Connections:
    def control_host(self, device):
        return {"cam1": "10.0.0.5", "cam2": "10.0.0.6"}.get(device, "")


class Agent:
    def __init__(self, answer=(200, AE_DARK), ours=True):
        self.answer = answer
        self.ours = ours
        self.asked = []

    def runs_ours_at(self, host):
        return self.ours

    def encoder_text(self, host, path):
        self.asked.append((host, path))
        return self.answer


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make(agent, devices=None, clock=None):
    return CameraGain(devices or Devices(), Connections(), agent, run_async=False, poll_ms=0, clock=clock or Clock())


def test_the_active_camera_is_asked_and_the_strength_shown():
    agent = Agent()
    gain = make(agent)
    gain.tick()
    assert agent.asked == [("10.0.0.5", "/api/v1/ae")]
    assert round(gain.gain) == 85 and gain.sharpen == 0.0
    assert gain.note == "Зараз вимкнено: темно, камера підсилює сигнал у 85 разів — підкреслювався б шум"
    agent.answer = (200, AE_DARK.replace("44032", "14336"))  # ≈27×: weaker, not off
    gain.tick()
    assert 0 < gain.sharpen < 1 and gain.note.startswith("Зараз послаблено до ")
    agent.answer = (200, AE_DAY)
    gain.tick()
    assert gain.sharpen == 1.0 and gain.note == ""


def test_no_answer_keeps_the_last_gain_an_old_image_is_asked_rarely():
    agent, clock = Agent(), Clock()
    gain = make(agent, clock=clock)
    gain.tick()
    agent.answer = (0, "")  # the agent did not answer this time
    gain.tick()
    assert round(gain.gain) == 85
    agent.answer = (404, "not found")  # a Waybeam without the AE report
    gain.tick()
    assert gain.gain == 0.0 and gain.sharpen == 1.0
    asked = len(agent.asked)
    clock.now += camera_gain.UNSUPPORTED_S - 1
    gain.tick()
    assert len(agent.asked) == asked
    clock.now += 2
    gain.tick()
    assert len(agent.asked) == asked + 1


def test_not_ours_or_another_camera_forgets_the_gain():
    devices = Devices()
    agent = Agent()
    gain = make(agent, devices=devices)
    gain.tick()
    assert gain.gain > 0
    devices.activeId = "cam2"
    agent.ours = False
    gain.tick()
    assert gain.gain == 0.0 and gain.sharpen == 1.0 and len(agent.asked) == 1
    devices.activeId = ""
    gain.tick()
    assert len(agent.asked) == 1
