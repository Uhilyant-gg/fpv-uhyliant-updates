"""«Обладнання» redesign (owner 2026-12-10): «Готовність до зльоту» says the same as «ARM заборонено» (one truth), the
trend warnings ignore spikes, and the station's own fixes start only when safe (never while armed)."""

import itertools

import arm_block
import hardware_autofix
import hardware_trends
import preflight_check
import pytest
from hardware_autofix import HardwareAutoFix
from hardware_trends import Trend

LINK_BAD = {"label": "Зв’язок", "text": "відео зникало 6 с", "group": "link", "level": "problem"}
STARLINK = {"label": "Starlink", "text": "антена оновлюється", "group": "starlink", "level": "problem"}
BATTERY = {"label": "Батарея", "text": "3,40 В/банку — низька", "group": "hardware", "level": "attention"}
GPS = {"label": "GPS", "text": "немає фіксу", "group": "hardware", "level": "attention"}
TELE = [
    {},
    {"connected": True, "cellVoltage": 3.9, "gpsFix": 3},
    {"connected": True, "health": "stale", "batteryRemaining": 50},
    {"connected": True, "batteryRemaining": 15, "gpsFix": 1},
]


def test_checklist_bad_exactly_when_arm_is_blocked():
    problem_sets = [[], [LINK_BAD], [STARLINK], [BATTERY], [GPS], [LINK_BAD, BATTERY, GPS], [STARLINK, GPS]]
    blocks = [{}, {"state": "working", "text": "Готую камеру…"}, {"state": "update", "text": "Є нова прошивка"}]
    n = 0
    for problems, block, lost, tele, temp in itertools.product(
        problem_sets, blocks, (False, True), TELE, (None, 60, 85, 95)
    ):
        reason = arm_block.critical(problems, block, lost)
        items = arm_block.checklist(problems, block, lost, tele, temp)
        keys = [i["key"] for i in items]
        assert [k for k in keys if k not in ("armguard", "starlink")] == [
            "video",
            "control",
            "fc",
            "battery",
            "gps",
            "temp",
        ]
        assert ("starlink" in keys) == (STARLINK in problems), "the dish's ban is its own row, not «Зв’язок»"
        live = tele.get("connected") is True and tele.get("health") != "stale"
        assert ("armguard" in keys) == live, "no ARM switch known (A3): said once the controller answers, never red"
        bad = [i for i in items if i["level"] == "bad"]
        assert bool(bad) == bool(reason), (problems, block, lost, reason, items)
        n += 1
    assert n > 300


def test_checklist_names_each_cause_on_its_tick():
    items = {i["key"]: i for i in arm_block.checklist([BATTERY, GPS], {}, False, {"connected": True}, 85)}
    assert items["battery"]["level"] == "warn" and "низька" in items["battery"]["text"]
    assert items["gps"]["level"] == "warn"
    assert items["temp"]["level"] == "warn" and items["temp"]["text"].startswith("85 °C")
    assert items["control"]["level"] == "ok" and items["video"]["level"] == "ok" and items["fc"]["level"] == "ok"
    items = {i["key"]: i for i in arm_block.checklist([LINK_BAD], {}, True, {}, None)}
    assert items["video"]["text"] == "відео втрачено" and items["control"]["text"].startswith("Зв’язок: відео")
    assert (
        items["fc"]["level"] == "warn"
        and items["battery"]["level"] == "unknown"
        and items["temp"]["level"] == "unknown"
    )


def test_arm_block_object_publishes_the_checklist_only_on_the_flight_screen():
    tele = {"connected": True, "cellVoltage": 3.4}
    block = arm_block.ArmBlock(problems=lambda: [LINK_BAD, BATTERY], telemetry=lambda: tele, camera_temp=lambda: 61)
    block.update()
    assert block.reason == "" and block.checklist == []
    block.setActive(True)
    assert block.reason.startswith("Зв’язок")
    assert [i["level"] for i in block.checklist if i["key"] == "battery"] == ["warn"]
    block.setActive(False)
    assert block.checklist == []


@pytest.mark.parametrize("tele", [{"cellVoltage": 3.47}, {"cellVoltage": 2.9}, {"batteryRemaining": 5}])
def test_a_low_battery_never_blocks_arm(tele):
    """Owner 2026-12-21: only an amber warning, however low."""
    found = preflight_check.problems({}, {"connected": True, **tele}, {})
    assert [(p["label"], p["level"]) for p in found] == [("Батарея", "attention")]
    assert arm_block.critical(found) == ""
    items = arm_block.checklist(found, telemetry={"connected": True, **tele})
    assert [i["level"] for i in items if i["key"] == "battery"] == ["warn"]


def feed(trend, values, start=0.0):
    for k, v in enumerate(values):
        trend.add(start + k, v)


def test_steady_heating_warns_with_minutes_left():
    t = Trend()
    feed(t, [70 + k * 0.1 for k in range(120)])  # 6 °C a minute, at ~82 °C now
    text = hardware_trends.temp_warning(t)
    assert text.startswith("камера гріється: за ~1 хв буде перегріта (90 °C)"), text


def test_a_spike_is_no_alarm():
    t = Trend()
    values = [60.0] * 120
    values[100] = values[101] = 95.0  # a short spike (a bad read, a burst)
    feed(t, values)
    assert hardware_trends.temp_warning(t) == ""
    c = Trend()
    cells = [3.9] * 120
    for k in range(60, 120, 15):
        cells[k] = 3.2  # throttle punches sag the voltage for a moment
    feed(c, cells)
    assert hardware_trends.cell_warning(c) == ""


def test_short_history_and_far_limit_say_nothing():
    t = Trend()
    feed(t, [70 + k * 0.1 for k in range(40)])  # 40 s only
    assert hardware_trends.temp_warning(t) == ""
    slow = Trend()
    feed(slow, [50 + k * 0.01 for k in range(120)])  # 0,6 °C a minute, 40 °C away
    assert hardware_trends.temp_warning(slow) == ""


def test_falling_battery_warns_and_hysteresis_keeps_it():
    c = Trend()
    feed(c, [3.60 - k * 0.002 for k in range(120)])  # 0,12 V a minute, ~3,36 now
    text = hardware_trends.cell_warning(c, 3.3)  # the threshold of the battery message, the pilot's or the controller's
    assert text.startswith("батарея сідає: ") and "3,3 В на банку" in text, text
    assert hardware_trends.cell_warning(c, 2.9).endswith("2,9 В на банку"), "a Li-Ion pilot's own threshold"
    assert hardware_trends.cell_warning(c, 0) == "", "the pilot switched the battery warning off"
    # Slightly further than WARN_AFTER_S but within CLEAR_AFTER_S: still on.
    c2 = Trend()
    c2.warning = True
    feed(c2, [3.95 - k * 0.0005 for k in range(120)])  # 0,03 V/min, ~3,89 now: ~20 min away
    assert hardware_trends.cell_warning(c2) == ""


def test_cell_from_pack_voltage():
    assert hardware_trends.cell_of({"connected": True, "batteryVoltage": 16.4, "cellCount": 4}) == 4.1
    assert hardware_trends.cell_of({"connected": True, "health": "stale", "cellVoltage": 3.9}) is None


class Fake:
    def __init__(self, **values):
        self.__dict__.update(values)
        self.calls = []


def make_fix(armed=None, agent="працює · відповідь 12 мс", states=None, streaming=True):
    events = []
    now = [0.0]
    devices = Fake(activeId="c1")
    agent_obj = Fake(agentText=agent)
    agent_obj.ensureNow = lambda: agent_obj.calls.append("ensure")
    prepare = Fake(states=dict(states or {}), prepared={})
    prepare.preparedFor = lambda d: prepare.prepared
    prepare.again = lambda d: prepare.calls.append(("again", d))
    fc = Fake(streaming=streaming)
    fc.refreshScan = lambda: fc.calls.append("scan")
    state = {"armed": armed}
    fix = HardwareAutoFix(
        devices,
        agent_obj,
        prepare,
        fc,
        armed=lambda: state["armed"],
        event=lambda kind, text, **d: events.append((kind, text)),
        clock=lambda: now[0],
        timer=False,
    )
    return fix, agent_obj, prepare, fc, state, events, now


def test_agent_silent_is_started_again_and_reported():
    fix, agent, _p, _fc, _s, events, now = make_fix(agent="не відповідає")
    fix.tick()
    assert agent.calls == ["ensure"] and fix.working.startswith("запускаю прошивку камери")
    fix.tick()
    assert agent.calls == ["ensure"], "asked once per silence"
    agent.agentText = "працює · відповідь 9 мс"
    now[0] = 5
    fix.tick()
    assert fix.note == "✓ виправлено: " + hardware_autofix.AGENT_DONE and fix.working == ""
    assert [k for k, _ in events] == ["autofix", "autofix"] and events[-1][1].startswith("✓ виправлено")
    now[0] = 5 + hardware_autofix.SHOW_S + 1
    assert fix.note == ""


def test_failed_preparation_is_retried_a_few_times():
    fix, _a, prepare, _fc, _s, events, now = make_fix(states={"c1": "failed"})
    fix.tick()
    assert prepare.calls == [("again", "c1")]
    fix.tick()
    assert len(prepare.calls) == 1, "not before PREPARE_GAP_S"
    for k in range(1, 6):
        now[0] = k * (hardware_autofix.PREPARE_GAP_S + 1)
        fix.tick()
    assert len(prepare.calls) == hardware_autofix.PREPARE_TRIES
    prepare.states = {}
    prepare.prepared = {"v": 3}
    fix.tick()
    assert fix.note.endswith(hardware_autofix.PREPARE_DONE)
    fix2, _a, prepare2, *_ = make_fix(states={"c1": "no-access"})
    fix2.tick()
    assert prepare2.calls == [], "a refused password is not fixed by trying again"


def test_lost_fc_reads_the_cameras_scan():
    fix, _a, _p, fc, _s, events, now = make_fix(streaming=False)
    fix.tick()
    assert fc.calls == [], "never seen on this camera: the station's own search, not a fix"
    fc.streaming = True
    fix.tick()
    fc.streaming = False
    now[0] = 10
    fix.tick()
    assert fc.calls == ["scan"]
    fc.streaming = True
    fix.tick()
    assert fix.note.endswith(hardware_autofix.FC_DONE)


def test_nothing_at_all_while_armed():
    fix, agent, prepare, fc, state, events, now = make_fix(armed=True, agent="не відповідає", states={"c1": "failed"})
    fc.streaming = False
    fix._fc_seen["c1"] = True
    for k in range(5):
        now[0] = k * 100
        fix.tick()
    assert agent.calls == [] and prepare.calls == [] and fc.calls == [] and events == []
    state["armed"] = False
    fix.tick()
    assert agent.calls == ["ensure"] and prepare.calls == [("again", "c1")]
    assert fc.calls == [], "the camera's scan is read once its agent answers"
