"""«Заборона арму» (owner, 2026-12-08): critical problems block arming; never a disarm in the air."""

from PySide6.QtCore import QCoreApplication

import arm_block as ab
from test_camera_agent import make

APP = QCoreApplication.instance() or QCoreApplication([])


def test_only_critical_problems_block():
    gps = {"label": "GPS", "text": "немає фіксу", "group": "hardware", "level": "attention"}
    battery = {"label": "Батарея", "text": "3,40 В на банку", "group": "hardware", "level": "problem"}
    assert ab.critical([gps]) == "", "GPS without a fix is only amber"
    assert ab.critical([gps, battery]) == "Батарея: 3,40 В на банку"
    assert ab.critical([], {"state": "update", "text": "Є нова прошивка · Оновити"}).startswith("камера: Є нова")
    assert ab.critical([], {}, video_lost=True) == "відео втрачено"
    assert ab.critical([], {}) == ""


def test_the_reason_is_known_only_on_the_flight_screen():
    problems = [{"label": "Зв’язок", "text": "поганий", "level": "problem"}]
    block = ab.ArmBlock(problems=lambda: problems)
    assert block.reason == ""
    block.setActive(True)
    assert block.reason == "Зв’язок: поганий"
    problems.clear()
    block.update()
    assert block.reason == ""
    problems.append({"label": "Starlink", "text": "оновлюється", "level": "problem"})
    block.setActive(False)
    assert block.reason == ""


def test_hold_keeps_the_switch_low_until_the_pilot_lowers_it_and_never_touches_an_armed_drone():
    reason = {"now": "відео втрачено"}
    hold = ab.ArmHold(lambda: reason["now"])
    up = [1500, 1500, 1000, 1500, 2000]
    assert hold.apply(up, False)[4] == ab.ARM_LOW and hold.holding
    assert hold.apply(up, True) == up, "an armed drone is never disarmed by the station"
    assert hold.apply(up, None) == up, "not known disarmed: never touched"
    assert hold.apply(up, False)[4] == ab.ARM_LOW
    reason["now"] = ""
    assert hold.apply(up, False)[4] == ab.ARM_LOW, "the block lifted with the switch up: it would arm by itself"
    down = up[:4] + [1000]
    assert hold.apply(down, False) == down and not hold.holding
    assert hold.apply(up, False) == up, "the pilot arms again on purpose"


def test_the_agent_sends_the_switch_low_while_blocked(tmp_path):
    agent, shell, sock, telemetry, actions = make(tmp_path)
    agent.setEnabled(True)
    reason = {"now": "Батарея: замало"}
    agent.arm_hold = ab.ArmHold(lambda: reason["now"])
    actions.channels = [1500, 1500, 1000, 1500, 2000]
    agent._send()
    assert agent._sent[4] == ab.ARM_LOW and agent._sent[:4] == [1500, 1500, 1000, 1500]
    telemetry.telemetry = {"armed": True}
    agent._send()
    assert agent._sent[4] == 2000, "in the air the station only shows red"
