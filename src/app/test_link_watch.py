"""«Зв’язок»: the last minute's graph (≤1 sample a second) and the trend rule «зв’язок погіршується»."""

from types import SimpleNamespace

from PySide6.QtCore import QCoreApplication

import link_watch as lw

app = QCoreApplication.instance() or QCoreApplication([])


def test_no_alarm_on_a_spike():
    loss = [0.2] * 9 + [9.0]
    assert lw.worsening({"loss": loss}) is None
    loss = [0.2] * 8 + [9.0, 8.0]  # two seconds of it: still a spike
    assert lw.worsening({"loss": loss}) is None
    loss = [0.2] * 5 + [9.0, 0.3, 0.2, 0.2, 0.3]  # a spike in the middle, gone again
    assert lw.worsening({"loss": loss}) is None


def test_alarm_on_a_rise():
    ramp = [0.0, 0.3, 0.6, 0.9, 1.2, 1.5, 1.9, 2.3, 2.6, 3.0]
    found = lw.worsening({"loss": ramp})
    assert found and found["name"] == "loss", found
    assert found["text"].startswith("втрати ростуть"), found
    step = [0.1] * 6 + [2.5, 2.8, 2.6, 3.1]
    assert lw.worsening({"loss": step})["name"] == "loss"


def test_delay_and_jitter_rise_too_small_changes_do_not():
    assert lw.worsening({"delay": [60, 62, 61, 63, 80, 95, 110, 120, 125, 130]})["name"] == "delay"
    assert lw.worsening({"delay": [60, 62, 61, 63, 64, 66, 70, 72, 75, 78]}) is None  # +15 ms: normal wobble
    assert lw.worsening({"jitter": [3, 4, 3, 4, 10, 15, 18, 20, 22, 24]})["name"] == "jitter"
    # Not enough seconds known (just started, or the video was lost in between): nothing said.
    assert lw.worsening({"loss": [0, 0, 0, 3, 4, 5]}) is None
    assert lw.worsening({"loss": [0, 0, 0, None, 3, 4, 5, 6, 7, 8]}) is None


def test_levels_follow_the_chain_and_worse_at():
    assert lw.level_of("loss", 2.9) == "ok" and lw.level_of("loss", 3) == "warn" and lw.level_of("loss", 10) == "bad"
    assert (
        lw.level_of("delay", 100) == "ok" and lw.level_of("delay", 101) == "warn" and lw.level_of("delay", 251) == "bad"
    )
    assert lw.level_of("kbps", 3000) == "" and lw.level_of("loss", None) == ""
    levels = ["ok", "ok", "warn", "warn", "ok", "bad", "bad"]
    times = ["21:11:0%d" % i for i in range(7)]
    assert lw.worse_at(levels, times) == "21:11:05"
    assert lw.worse_at(["ok", "ok", ""], times) == ""


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make(**details):
    doctor = SimpleNamespace(
        details={"hasStream": True, "lossPct": 0.0, "jitterMs": 3, "kbps": 2000, **details},
        delaySplit={"channel": 90, "total": 140},
    )
    monitor = SimpleNamespace(lost=False)
    devices = SimpleNamespace(activeId="c1")
    connections = SimpleNamespace(selected={"c1": "local"}, statuses={})
    events = []
    clock = Clock()
    watch = lw.LinkWatch(
        doctor,
        monitor,
        devices,
        connections,
        clock=clock,
        wall_clock=lambda: "21:11:%02d" % (clock.t % 60),
        timer=False,
        record=lambda *a, **k: events.append(a),
    )
    return watch, doctor, monitor, clock, events


def test_graph_model_changes_at_most_once_a_second():
    watch, doctor, monitor, clock, _ = make()
    emits = []
    watch.changed.connect(lambda: emits.append(1))
    for _ in range(100):  # 100 calls within one second (a busy screen asking): one sample, one repaint
        watch.sample()
        clock.t += 0.009
    assert len(emits) == 1 and len(watch.graph["at"]) == 1
    assert lw.SAMPLE_S >= 0.1 and watch._timer.interval() >= 100  # ≤10 Hz
    for _ in range(70):
        clock.t += 1.0
        watch.sample()
    graph = watch.graph
    assert len(graph["loss"]["values"]) == lw.KEEP == 60
    assert graph["delay"]["now"] == 90 and graph["delay"]["level"] == "ok" and graph["kbps"]["now"] == 2000
    # The window's «Останні 5 хвилин»: the delay and the lost seconds, up to 300 of them.
    assert len(watch.longGraph["delay"]) == 71 and watch.longGraph["delay"][-1] == 90
    for _ in range(300):
        clock.t += 1.0
        watch.sample()
    long = watch.longGraph
    assert len(long["delay"]) == len(long["lost"]) == len(long["at"]) == lw.LONG_KEEP == 300
    assert long["bands"] == [100.0, 250.0]


def test_watch_raises_and_holds_the_warning_then_drops_it():
    watch, doctor, monitor, clock, events = make()
    for v in [0.0] * 6 + [2.0, 2.5, 3.0, 3.5]:
        doctor.details = dict(doctor.details, lossPct=v)
        clock.t += 1.0
        watch.sample()
    assert watch.worsening and watch.trendText.startswith("втрати ростуть")
    assert events and events[0][0] == "link-worsening"
    assert watch.graph["loss"]["worseAt"]  # stepped into amber at 3 %
    # Back to calm: kept HOLD_S, then gone.
    for _ in range(12):
        doctor.details = dict(doctor.details, lossPct=0.0)
        clock.t += 1.0
        watch.sample()
    assert not watch.worsening
    # An outage: no trend, the lost seconds are marked for the red stripes.
    monitor.lost = True
    clock.t += 1.0
    watch.sample()
    assert watch.graph["lost"][-1] is True and watch.graph["loss"]["values"][-1] is None


def test_delay_spike_against_the_minutes_normal():
    assert lw.spike([60.0] * 10 + [70.0])["spike"] is False  # ordinary wobble
    jump = lw.spike([60.0] * 10 + [110.0])
    assert jump["spike"] is True and jump["normal"] == 60.0  # +50 ms over its normal: lit at once
    assert lw.spike([600.0] * 10 + [660.0])["spike"] is False  # a slow link: +60 ms is under half its normal
    assert lw.spike([60.0, 60.0, 300.0])["spike"] is False  # too few seconds to know the normal
    assert lw.spike([60.0] * 10 + [None])["spike"] is False  # no delay now (an outage)
    assert lw.spike([60.0, None] * 5 + [120.0])["spike"] is True  # gaps do not count


def test_graph_gives_the_delay_bands_and_the_spike():
    watch, doctor, monitor, clock, _ = make()
    for _ in range(6):
        clock.t += 1.0
        watch.sample()
    graph = watch.graph
    assert graph["delay"]["bands"] == list(lw.BANDS["delay"]) and graph["delay"]["spike"] is False
    assert graph["delay"]["normal"] == 90


def test_the_flight_bar_gets_the_network_ping_alone():
    """Owner 2026-12-11 «на верхній панелі тільки пінг мережі»: «ping» is the chosen link's round trip, never the
    estimate to the screen (half the ping + this PC's share + smoothing)."""
    watch, doctor, monitor, clock, _ = make()
    watch._connections.statuses = {"c1": {"local": {"state": "available", "latencyMs": 2}}}
    for _ in range(6):
        clock.t += 1.0
        watch.sample()
    graph = watch.graph
    assert graph["ping"]["now"] == 2 and graph["delay"]["now"] == 90
    assert graph["ping"]["bands"] == [100.0, 200.0] and graph["ping"]["level"] == "ok"
    assert graph["ping"]["normal"] == 2 and graph["ping"]["spike"] is False
    monitor.lost = True
    clock.t += 1.0
    watch.sample()
    assert watch.graph["ping"]["values"][-1] is None, "no ping drawn through an outage"


def test_camera_two_gets_its_own_lines_by_the_same_thresholds():
    """Owner 2026-12-16: stream 2 (the USB camera's own stream) has its own latency, loss and bitrate lines, judged by
    the same thresholds; its latency = the main one plus its own unevenness beyond the main video's."""
    watch, doctor, monitor, clock, _ = make()
    watch._connections.statuses = {"c1": {"local": {"state": "available", "latencyMs": 40}}}
    clock.t += 1.0
    watch.sample()
    graph = watch.graph
    assert graph["ping2"]["values"] == [None] and graph["loss2"]["now"] is None, "no camera 2: no line"
    watch.second = SimpleNamespace(live=True, lossPct=4.0, jitterMs=23.0, kbps=500)
    for _ in range(5):
        clock.t += 1.0
        watch.sample()
    graph = watch.graph
    assert graph["ping2"]["now"] == 40 + 20 and graph["delay2"]["now"] == 90 + 20  # main jitter 3, its own 23
    assert graph["loss2"]["now"] == 4.0 and graph["loss2"]["level"] == "warn", "≥3 % amber, as the main video"
    assert graph["kbps2"]["now"] == 500 and graph["ping2"]["bands"] == [100.0, 200.0]
    watch.second.lossPct = 12.0
    clock.t += 1.0
    watch.sample()
    assert watch.graph["loss2"]["level"] == "bad"
    assert watch.graph["ping"]["now"] == 40, "the main line stays its own"
    hist = watch.history
    assert set(hist) >= {"delay", "loss", "kbps", "delay2", "loss2", "kbps2", "lost"}
    assert hist["kbps2"][-1] == 500 and hist["kbps"][-1] == 2000
    watch.second.live = False
    clock.t += 1.0
    watch.sample()
    assert watch.graph["ping2"]["values"][-1] is None, "its stream stopped: a gap, not a zero"


def test_second_extra_never_makes_camera_two_faster():
    assert lw.second_extra(10, 4) == 0.0 and lw.second_extra(3, 23) == 20.0 and lw.second_extra(None, None) == 0.0


def test_the_stream_charts_get_frames_targets_pings_and_the_temperature():
    """«Графіки потоків» (owner 2026-12-16): 15 minutes of frames and preset targets per camera, the ping to the drone and
    to the group server, the camera's temperature; None where there is none (that chart says «немає даних»)."""
    watch, doctor, monitor, clock, _ = make()
    watch._connections.statuses = {"c1": {"local": {"state": "available", "latencyMs": 40}}}
    clock.t += 1.0
    watch.sample()
    hist = watch.history
    assert set(lw.EXTRA) <= set(hist), "every chart has its line"
    assert (
        hist["ping"][-1] == 40 and hist["temp"][-1] is None and hist["server"][-1] is None and hist["fps"][-1] is None
    )
    monitor.fps = 30
    watch.presets = SimpleNamespace(wantFor=lambda ch: {"bitrateKbps": 2560}, nowFor=lambda ch: {})
    watch.second = SimpleNamespace(live=True, lossPct=0.0, jitterMs=3.0, kbps=400, fps=25)
    watch.second_presets = SimpleNamespace(now=lambda: {"bitrateKbps": 420, "paused": False})
    watch.group = SimpleNamespace(serverPingMs=0)
    watch.camera = SimpleNamespace(features={"health": {"tempC": 84.5}})
    for _ in range(5):
        clock.t += 1.0
        watch.sample()
    hist = watch.history
    assert (hist["fps"][-1], hist["fps2"][-1], hist["target"][-1], hist["target2"][-1]) == (30, 25, 2560, 420)
    assert hist["server"][-1] == 0 and hist["temp"][-1] == 84.5, "the server here = 0 ms"
    watch.presets = SimpleNamespace(wantFor=lambda ch: {}, nowFor=lambda ch: {"bitrateKbps": 1800})  # «Авто»
    watch.group.serverPingMs = -2  # the server does not answer: a gap
    for _ in range(5):
        clock.t += 1.0
        watch.sample()
    hist = watch.history
    assert hist["target"][-1] == 1800 and hist["server"][-1] is None
    assert watch.tempLimit == lw.camera_temp.EASE_C, "the dashed line is the camera's own easing threshold"
    monitor.lost = True
    clock.t += 1.0
    watch.sample()
    assert watch.history["lost"][-1] is True
