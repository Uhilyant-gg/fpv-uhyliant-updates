"""Owner 2026-12-16: «оновлення старлінк та потреба перезапуску забороняють арм. процес оновлення показується в строці
повідомлень». Synthetic dish states only: nothing is sent to a dish or a flight controller here."""

from PySide6.QtCore import QCoreApplication

import arm_block as ab
import starlink_safety as ss
from starlink_runtime import StarlinkRuntime

APP = QCoreApplication.instance() or QCoreApplication([])

ARM5 = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]]}]
UP = [1500, 1500, 1000, 1500, 2000]  # the pilot's ARM switch (channel 5) is on
DOWN = UP[:4] + [1000]
LIVE = {"stateText": "на зв’язку", "software": "a", "uptimeS": 10000}


def updating(pct):
    return dict(LIVE, softwareUpdateState=3, softwareUpdateProgress=pct)


def reboot_required():
    return dict(LIVE, updateRequiresReboot=True)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def blocked_by(gate_result):
    """An arm block fed only by the dish (no other problems), on the flight screen."""
    safety = {"now": gate_result}
    block = ab.ArmBlock(starlink=lambda: safety["now"])
    block.setActive(True)
    return block, safety


def test_message_texts_and_progress():
    gate = ss.StarlinkUpdateGate(Clock())
    up = gate.observe(True, updating(42))
    assert up["message"] == "Starlink оновлюється: 42 % · арм заборонено"
    assert ss.message(up, armed=False) == "Starlink оновлюється: 42 % · арм заборонено"
    assert gate.observe(True, updating(87))["message"] == "Starlink оновлюється: 87 % · арм заборонено"
    reboot = gate.observe(True, reboot_required())
    assert reboot["message"] == "Starlink: потрібен перезапуск · арм заборонено" and reboot["rebootRequired"]
    # In the air the station changes nothing: the text says only that the ban starts after the landing.
    air = ss.message(reboot, armed=True)
    assert "у повітрі нічого не змінюється" in air and air.startswith("Starlink: потрібен перезапуск")
    assert ss.message({"blocked": False}) == ""


def test_update_on_the_ground_blocks_arming():
    gate = ss.StarlinkUpdateGate(Clock())
    block, _ = blocked_by(gate.observe(True, updating(42)))
    assert block.reason.startswith("Starlink"), block.reason
    hold = ab.ArmHold(block.current)
    assert hold.apply(UP, False, ARM5)[4] == ab.ARM_LOW, "known disarmed on the ground: ARM held off"
    assert hold.holding


def test_reboot_required_on_the_ground_blocks_arming():
    gate = ss.StarlinkUpdateGate(Clock())
    block, _ = blocked_by(gate.observe(True, reboot_required()))
    assert "перезавантаження" in block.reason.lower(), block.reason
    assert ab.ArmHold(block.current).apply(UP, False, ARM5)[4] == ab.ARM_LOW
    control = next(i for i in block.checklist if i["key"] == "starlink")
    assert control["level"] == "bad" and "Starlink" in control["text"]


def test_an_update_that_starts_after_the_preflight_still_blocks():
    """The check at «Почати політ» found nothing; the dish began updating later: the block reads the dish itself."""
    gate = ss.StarlinkUpdateGate(Clock())
    safety = {"now": gate.observe(True, LIVE)}
    block = ab.ArmBlock(problems=lambda: [], starlink=lambda: safety["now"])
    block.setActive(True)
    assert block.reason == ""
    safety["now"] = gate.observe(True, updating(5))
    block.update()
    assert block.reason.startswith("Starlink")


def test_nothing_changes_while_armed_or_in_the_air():
    gate = ss.StarlinkUpdateGate(Clock())
    block, safety = blocked_by(gate.observe(True, LIVE))
    hold = ab.ArmHold(block.current)
    flying = [1500, 1600, 1700, 1500, 2000]
    assert hold.apply(flying, True, ARM5) == flying
    # The update / reboot request appears in flight: the frames go out exactly as the pilot's radio gives them.
    for state in (updating(10), updating(60), reboot_required()):
        safety["now"] = gate.observe(True, state)
        block.update()
        assert block.reason != "", "the reason is shown (red)"
        for _ in range(5):
            assert hold.apply(flying, True, ARM5) == flying, "an armed drone is never touched"
        assert not hold.holding
    # The arm state goes unknown in the air (telemetry stale) without a hold before: still never touched.
    assert hold.apply(flying, None, ARM5) == flying and not hold.holding
    # The throttle and every other channel are never changed by the ban, even on the ground.
    held = hold.apply(UP, False, ARM5)
    assert held[:4] == UP[:4], "only the ARM switch, never the throttle or the sticks"


def test_the_ban_lifts_by_itself_after_the_update_and_reboot():
    clock = Clock()
    gate = ss.StarlinkUpdateGate(clock)
    block, safety = blocked_by(gate.observe(True, updating(99)))
    hold = ab.ArmHold(block.current)
    assert hold.apply(DOWN, False, ARM5) == DOWN and hold.holding, "held (the switch is off anyway)"
    safety["now"] = gate.observe(True, reboot_required())
    block.update()
    assert block.reason
    safety["now"] = gate.observe(False, None)  # the dish reboots: no answer, the ban stays
    block.update()
    assert block.reason
    clock.now += 30
    safety["now"] = gate.observe(True, dict(LIVE, software="b", uptimeS=400))
    block.update()
    assert block.reason, "a just-updated dish must stay stable for a minute first"
    clock.now += ss.STABLE_SECONDS + 1
    safety["now"] = gate.observe(True, dict(LIVE, software="b", uptimeS=500))
    block.update()
    assert block.reason == "" and safety["now"]["message"] == ""
    assert hold.apply(DOWN, False, ARM5) == DOWN and not hold.holding
    assert hold.apply(UP, False, ARM5) == UP, "the pilot can arm again"


def test_a_held_switch_up_is_not_released_into_an_arm():
    """The ban lifts while the pilot's switch is still on: it stays off until the pilot lowers it (no arm by itself)."""
    clock = Clock()
    gate = ss.StarlinkUpdateGate(clock)
    block, safety = blocked_by(gate.observe(True, updating(50)))
    hold = ab.ArmHold(block.current)
    assert hold.apply(UP, False, ARM5)[4] == ab.ARM_LOW
    safety["now"] = gate.observe(True, LIVE)
    clock.now += ss.STABLE_SECONDS + 1
    safety["now"] = gate.observe(True, LIVE)
    block.update()
    assert block.reason == ""
    assert hold.apply(UP, False, ARM5)[4] == ab.ARM_LOW
    assert hold.apply(DOWN, False, ARM5) == DOWN


def test_an_old_preflight_starlink_problem_gives_way_to_the_current_state():
    old = [{"label": "Starlink", "text": "Оновлення Starlink 40%", "group": "link", "level": "problem"}]
    assert ab.with_starlink(old, {"blocked": False}) == []
    other = {"label": "Зв’язок", "text": "поганий", "group": "link", "level": "problem"}
    found = ab.with_starlink(
        [other] + old, {"blocked": True, "text": "Оновлення Starlink 70%", "short": "оновлення 70%"}
    )
    assert [p["label"] for p in found] == ["Зв’язок", "Starlink"] and found[1]["text"] == "Оновлення Starlink 70%"


class Devices:
    activeId = "c1"


class Connections:
    def control_host(self, device_id):
        return ""


class Telemetry:
    telemetry = {}


def runtime(clock):
    tel = Telemetry()
    rt = StarlinkRuntime(Devices(), Connections(), None, run_async=False, telemetry=tel, clock=clock)
    return rt, tel


def test_the_runtime_message_follows_the_arm_state_and_logs_events():
    clock = Clock()
    rt, tel = runtime(clock)
    events = []
    rt.safetyChanged.connect(events.append)
    rt._apply(updating(42))
    s = rt.safety
    assert s["blocked"] and s["message"] == "Starlink оновлюється: 42 % · арм заборонено" and s["deviceId"] == "c1"
    assert events and events[-1]["reason"] == "updating" and events[-1]["text"] == s["message"]
    rt._apply(updating(43))
    assert len(events) == 1, "the progress alone is not an event"
    tel.telemetry = {"connected": True, "armed": True}
    assert "у повітрі нічого не змінюється" in rt.safety["message"]
    tel.telemetry = {"connected": True, "armed": False}
    rt._apply(reboot_required())
    assert rt.safety["message"] == "Starlink: потрібен перезапуск · арм заборонено"
    assert events[-1]["reason"] == "reboot-required" and events[-1]["was"] == "updating"
    rt._apply(LIVE)
    assert rt.safety["blocked"], "held for a stable minute after the reboot"
    clock.now += ss.STABLE_SECONDS + 1
    rt._apply(LIVE)
    assert events[-1]["reason"] == "" and "знято" in events[-1]["text"]
    assert rt.safety["message"] == ""


def test_the_black_box_gets_the_ban_events(tmp_path):
    from flight_log import BlackBoxRuntime

    box = BlackBoxRuntime.__new__(BlackBoxRuntime)
    logged = []

    class Log:
        def event(self, text, kind="note", data=None):
            logged.append((text, kind, data))

    box._log = Log()
    box.noteStarlinkSafety({"reason": "updating", "text": "Starlink оновлюється: 42 % · арм заборонено"})
    assert logged == [
        (
            "Starlink оновлюється: 42 % · арм заборонено",
            "starlink-update",
            {"reason": "updating", "text": "Starlink оновлюється: 42 % · арм заборонено"},
        )
    ]
