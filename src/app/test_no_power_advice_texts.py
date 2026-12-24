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


# An order to cut power or restart. Every place that says one is named here with what keeps it from a flying drone; a
# new one fails until it is guarded (HardwareCheck.grounded) or says only what happened.
ORDER = re.compile(
    "вимкніть і|вимкніть живлення|вимкніть дрон|увімкніть дрон|ввімкніть живлення|увімкніть живлення|перезапустіть"
    "|перезавантажте|зберегти й перезапустити|вимкнути й (в|у)вімкнути",
    re.I,
)
ALLOWED = {
    # «Обладнання»: shown only when the drone is known disarmed on fresh data (test_ground_advice_qml).
    "HardwareCheck.qml": ["вимкніть і ввімкніть дрон", "Перезапустіть камеру", ": вимкніть", "вимкніть сон"],
    # usbTroubleTodo: read only by HardwareCheck, on the ground.
    "camera_pip.py": ["повертає її сама, поки дрон роззброєний", "Камера дрона спробувала все"],
    "controller_serial.py": ["увімкніть дрон і камеру"],  # nothing answers: the drone is off
    "wireguard_hub.py": ["перезапустіть ПК"],  # this PC, at the server's setup
    "pc_power.py": ["перезапустіть після польоту", "перезапустіть ПК до польоту"],
    "camera_flash.py": None,  # flashing on the bench, its own steps
    "uboot_console.py": None,
    "InstructionsPanel.qml": None,  # the manual
    # Silent for 7 min after this station's own update, which starts only on a drone known disarmed; says «на землі» itself.
    "camera_copies.py": ["На землі вимкніть і знову ввімкніть її живлення"],
    "UpdatePanel.qml": ["Перезапустіть станцію"],
    "StarlinkPanel.qml": ["перезапустіть антену"],  # the dish, its own window
    "starlink_runtime.py": ["перезапустіть антену"],
    "starlink_control.py": ["вимкнути й увімкнути"],  # the confirm question: what that button cannot undo
}


def test_no_new_order_to_cut_power_or_restart_anywhere():
    here, found = Path(__file__).resolve().parent, []
    for path in sorted([*here.glob("*.py"), *here.glob("*.qml")]):
        allowed = ALLOWED.get(path.name, [])
        if path.name.startswith("test_") or allowed is None:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith(("#", "//")):
                continue
            for said in re.findall(r'"(?:\\.|[^"\\])*"', line):
                if ORDER.search(said) and not any(a in said for a in allowed):
                    found.append(f"{path.name}:{number}: {said}")
    assert found == []
