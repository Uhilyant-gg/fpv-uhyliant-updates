"""Bench 2.1.48, bug 1: the main video at 15-50 kbit/s of 1029 set, full frames, 0 % loss, for minutes, and everything
said «добре». The station says it once, in the verdict, the summary and the black box."""

import flight_verdict as fv
from link_doctor import LinkDoctor
from test_link_doctor import Clock, Connections, Devices, Monitor
from video_starved import TEXT, StarvedWatch, set_kbps


def feed(watch, seconds, kbps, target=1029, fps=30, start=0):
    return [watch.look(start + i, kbps, target, fps) for i in range(seconds)]


def test_a_collapse_is_said_after_a_few_seconds_and_over_when_the_bitrate_is_back():
    watch = StarvedWatch()
    assert not any(feed(watch, 60, 1000))
    seen = feed(watch, 20, 18, start=60)
    assert seen.index(True) == 5 and all(seen[5:])
    assert feed(watch, 5, 900, start=80) == [True, True, False, False, False]


def test_a_quiet_scene_a_short_dip_a_pause_and_an_unknown_bitrate_say_nothing():
    assert not any(feed(StarvedWatch(), 60, 400)), "an easy scene needs less"
    watch = StarvedWatch()
    for start in range(0, 60, 6):
        assert not any(feed(watch, 4, 20, start=start) + feed(watch, 2, 900, start=start + 4))
    assert not any(feed(StarvedWatch(), 60, 10, fps=0)), "no frames: an outage or a pause, told by others"
    assert not any(feed(StarvedWatch(), 60, 18, target=None))
    assert not any(feed(StarvedWatch(), 60, 20, target=150)), "the lowest preset"


def test_the_set_bitrate_is_what_the_camera_really_holds():
    class Presets:
        def __init__(self, want, now):
            self.want, self.now = want, now

        def wantFor(self, _):
            return self.want

        def nowFor(self, _):
            return self.now

    assert set_kbps(Presets({"bitrateKbps": 6000}, {"bitrateKbps": 3000})) == 3000
    assert set_kbps(Presets({}, {"bitrateKbps": 1029})) == 1029
    assert set_kbps(Presets({}, {})) is None and set_kbps(object()) is None


class Flying(Connections):
    kbps, loss = 18, 0.0

    def relay_window(self, device_id):
        return {"packets": 30, "kbps": self.kbps, "lossPct": self.loss, "jitterMs": 2}


def test_the_doctor_never_says_ok_over_such_a_picture():
    monitor, connections, clock = Monitor(), Flying("local"), Clock()
    monitor.fps = 30
    doctor = LinkDoctor(monitor, Devices(), connections, internet_check=lambda: True, run_async=False, clock=clock)
    doctor.set_kbps = lambda: 1029
    doctor.setActive(True)
    said = []
    for _ in range(12):
        clock.now += 1
        doctor.evaluate()
        said.append((doctor.code, doctor.level, doctor.text))
    assert said[-1] == ("video-starved", "warning", TEXT) and doctor.starved
    assert len(set(said)) == 2, "one event, one unchanging message"
    connections.kbps = 1000
    for _ in range(4):
        clock.now += 1
        doctor.evaluate()
    assert doctor.code == "ok" and not doctor.starved
    connections.kbps = 18
    monitor.lost = True
    clock.now += 20
    doctor.evaluate()
    assert not doctor.starved


def test_the_summary_tells_it_and_is_never_green():
    samples = [{"t": i, "fps": 30, "lost": False, "armed": True, "starved": 60 <= i < 180} for i in range(300)]
    verdict = fv.build(samples, [], "2026-12-23 01:00:00", 300)
    assert verdict["level"] == "warn"
    assert [c["text"] for c in verdict["causes"]] == [f"01:01 — {fv.STARVED} (тривало 2 хв)"]


def test_the_summary_tells_a_usb_camera_that_did_not_answer():
    samples = [{"t": i, "fps": 30, "lost": False, "armed": False, "usbStuck": i >= 100} for i in range(145)]
    verdict = fv.build(samples, [], "2026-12-23 01:00:00", 145)
    assert verdict["level"] == "warn" and fv.USB_STUCK in verdict["causes"][0]["text"]
