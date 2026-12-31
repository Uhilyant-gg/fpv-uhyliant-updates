"""linkPanel's wiring: what it reads from the station, when it speaks, the sound switch; and what camera_agent says
about the commands (read only)."""

import time

from camera_agent_wire import STATUS_MS
from link_panel_runtime import LinkPanelRuntime, tone


class Monitor:
    watching, fps, frameSize, cameraRestarting, rebooting = True, 30, "1280×720", False, False
    age = 0.03

    def frame_age(self):
        return self.age, True

    def video_expected(self):
        return True


class Doctor:
    details = {"lossPct": 0, "frozenMs": 0}
    delaySplit = {"channel": 12, "pc": 28, "total": 40}


class Sink:
    def __init__(self):
        self.written = []

    def write(self, pcm):
        self.written.append(pcm)


def runtime(tmp_path, monitor, sink):
    now = [100.0]
    commands = {"controls": True, "lostWhy": "", "silentS": 0.0, "agentState": "active", "rttMs": 8}
    panel = LinkPanelRuntime(
        monitor,
        Doctor(),
        lambda: commands,
        key=lambda: ("local", "Авто 1"),
        store_path=tmp_path / "link-panel.json",
        sink=lambda on_failed: sink,
        clock=lambda: now[0],
        timer=False,
    )

    def run(seconds):
        for _ in range(round(seconds / 0.2)):
            now[0] += 0.2
            panel.tick()

    return panel, run


def test_the_station_measurements_reach_the_bar_and_red_sounds_once(tmp_path):
    monitor, sink = Monitor(), Sink()
    panel, run = runtime(tmp_path, monitor, sink)
    run(12)
    assert panel.state["line"] == "ok" and panel.state["video"]["ms"] == 12 and panel.state["controls"]["ms"] == 8
    assert sink.written == []
    monitor.age = 3.0
    run(5)
    assert panel.state["videoRed"] and sink.written == [tone("red")]


def test_the_sound_switch_is_remembered_and_silences(tmp_path):
    monitor, sink = Monitor(), Sink()
    panel, run = runtime(tmp_path, monitor, sink)
    assert panel.sound is True
    panel.setSound(False)
    run(12)
    monitor.age = 3.0
    run(3)
    assert sink.written == []
    assert runtime(tmp_path, monitor, sink)[0].sound is False


def test_off_the_flight_screen_nothing_is_judged(tmp_path):
    monitor, sink = Monitor(), Sink()
    panel, run = runtime(tmp_path, monitor, sink)
    run(2)
    monitor.watching = False
    run(1)
    assert panel.state == {}


def test_the_tones_are_short_and_the_red_one_is_double():
    assert 0.1 < len(tone("yellow")) / 2 / 48000 < 0.25
    assert 0.3 < len(tone("red")) / 2 / 48000 < 0.5


def test_what_the_camera_agent_says_about_the_commands():
    from camera_agent import CameraAgent

    class Agent:
        command_watch = CameraAgent.command_watch
        _status_at = time.monotonic() - STATUS_MS / 1000 - 1.0
        _status = {"state": "active"}
        _rtt_ms = 9
        _counts: list = []
        _running_fs = "hold"
        takes = True
        idleNote = ""
        held_seconds = staticmethod(lambda: 3.0)
        health = ("ok", "")

        def control_health(self):
            return self.health

        def reader_watch(self):
            return {}

    agent = Agent()
    got = agent.command_watch()
    assert got["controls"] and got["agentState"] == "active" and got["holdS"] == 3.0 and got["lostWhy"] == ""
    assert 0.9 < got["silentS"] < 1.2 and got["mayTake"] is False
    agent.idleNote = "Ви не керуєте дроном"
    assert agent.command_watch()["mayTake"] is True
    agent.health = ("lost", "пульт не відповідає")
    assert agent.command_watch()["lostWhy"] == "пульт не відповідає"
    agent.health, agent.takes = ("ok", ""), False
    assert agent.command_watch()["lostWhy"] == "польотник не бере команди"
    agent.health = ("off", "")
    assert agent.command_watch()["controls"] is False


def test_the_cause_of_a_standing_picture_comes_from_the_link_doctor(tmp_path):
    monitor, sink = Monitor(), Sink()
    panel, run = runtime(tmp_path, monitor, sink)
    assert panel.sample()["videoWhy"] == ""  # a doctor that names nothing
    panel._doctor.code = "camera-silent"
    try:
        run(12)
        monitor.age = 3.0
        run(2)
        assert panel.state["videoCause"] == "camera" and panel.state["places"] == {"link": "bad", "hardware": "bad"}
    finally:
        del panel._doctor.code
