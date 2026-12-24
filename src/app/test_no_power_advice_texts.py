"""Texts made where the station cannot know whether the drone is armed never tell to cut power or restart
(«Обладнання» adds that itself for a drone known disarmed, test_ground_advice_qml)."""

import re
from pathlib import Path

import camera_agent_wire
import fc_link

CUT = re.compile("вимкніть|увімкніть|вимкнути й|перезавантажте|перезапустіть", re.I)


def test_texts_of_the_agent_and_the_flight_controller_search_only_say_the_facts():
    said = [
        camera_agent_wire.ORPHAN_TEXT,
        camera_agent_wire.foreign_text("ПК 2"),
        camera_agent_wire.wait_text("changed", 1),
        fc_link.scan_reason({"status": "failed"}),
        fc_link.scan_reason({"status": "done", "found": []}),
    ]
    assert not [t for t in said if CUT.search(t)], said


def test_what_is_shown_over_a_lost_link_has_no_power_advice():
    here = Path(__file__).resolve().parent
    for name in ("ConnectionCheck.qml", "link_doctor.py", "camera_agent.py"):
        found = [
            line.strip()
            for line in (here / name).read_text(encoding="utf-8").splitlines()
            if not line.strip().startswith(("#", "//", '"""'))
            and re.search("вимкніть і ввімкніть|перезапустіть камеру|перевірте живлення|живлення на дроні", line)
            and "Ламається:" not in line
        ]
        assert not found, (name, found)
