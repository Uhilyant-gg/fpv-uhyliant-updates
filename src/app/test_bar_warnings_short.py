"""The flight bar's «Зв’язок» / «Обладнання» warnings fit in one line: only the facts, «<що>: <стан>» (owner
2026-12-09, station 2.1.1: «GPS: немає фіксу: дрон не знає, де він, «додому» н…» was cut off, «скороти опис, тільки
конкретика»). The whole cause stays in the hover hint and the panels."""

import re
from pathlib import Path

import link_test
import preflight_check
import starlink_dish
import starlink_safety

HERE = Path(__file__).resolve().parent
BAR_MAX = 30


def test_preflight_problems_have_a_short_line():
    link = {"level": "bad", "cause": "відео зникало 6 с", "title": "Зв’язок поганий", "lines": ["a", "b"]}
    tel = {"connected": True, "cellVoltage": 3.41, "gpsFix": 0, "provider": "MSP"}
    dish = {"blocked": True, "text": "Потрібен перезапуск Starlink", "short": "потрібен рестарт"}
    found = preflight_check.problems(link, tel, dish, retesting=True)
    shorts = {p["label"]: p["short"] for p in found}
    assert shorts == {
        "Зв’язок": "відео зникало 6 с",
        "Батарея": "Батарея: 3,41 В/банку",
        "GPS": "GPS: немає фіксу",
        "Starlink": "Starlink: потрібен рестарт",
    }, shorts
    assert all(len(s) <= BAR_MAX for s in shorts.values())
    # The whole cause is still there for the hint and the panels.
    gps = next(p for p in found if p["label"] == "GPS")
    assert "«додому» не повернеться" in gps["text"]
    assert next(p for p in found if p["label"] == "Зв’язок")["text"].endswith(preflight_check.RETESTING)
    left = preflight_check.problems({}, {"connected": True, "batteryRemaining": 12}, {})
    assert [p["short"] for p in left] == ["Батарея: 12 %"]
    two = {"connected": True, "batteryRemaining": 60, "otherBatteries": [{"batteryRemaining": 12}]}
    assert [p["short"] for p in preflight_check.problems({}, two, {})] == ["Батарея: 12 %"]


def test_a_long_link_cause_falls_back_to_short_words():
    found = preflight_check.problems({"level": "bad", "cause": "x" * 60}, {}, {})
    assert found[0]["short"] == "зв’язок поганий"
    old = preflight_check.problems({}, {}, {"blocked": True, "text": "y" * 60})
    assert old[0]["short"] == "Starlink: ARM заборонено"


def test_link_test_causes_are_short():
    silent = [{"reachable": False}] * 12 + [{"reachable": True, "latencyMs": 20}] * 8
    cause = link_test.judge(silent)["cause"]
    assert cause == "камера мовчала 12 з 20 с", cause
    source = (HERE / "link_test.py").read_text(encoding="utf-8")
    for text in re.findall(r'causes\[[^\]]+\][^\n]*?f?"([^"]+)"', source):
        assert len(re.sub(r"\{[^}]+\}", "000", text)) <= BAR_MAX, text


def test_starlink_shorts_fit():
    for reason, short in starlink_safety.SHORT.items():
        assert reason in starlink_safety.REASONS
        progress = " 100%" if reason == "updating" else ""
        assert len("Starlink: " + short + progress) <= BAR_MAX, short
    assert set(starlink_dish.ALERT_SHORT) == set(starlink_dish.ALERT_TEXT)
    for short in starlink_dish.ALERT_SHORT.values():
        assert len("Starlink: " + short) <= 26, short


def test_starlink_gate_gives_its_short_line():
    gate = starlink_safety.StarlinkUpdateGate(lambda: 0.0)
    status = {"stateText": "на зв’язку", "uptimeS": 1000, "softwareUpdateState": 2, "softwareUpdateProgress": 35}
    result = gate.observe(True, status)
    assert result["short"] == "оновлення 35%" and result["text"] == "Оновлення Starlink 35%"


def test_every_check_line_has_a_short_bar_text():
    """A line(level, "…") whose whole text is longer than the bar takes a third, short argument."""
    for name in ("HardwareCheck.qml", "ConnectionCheck.qml"):
        source = (HERE / name).read_text(encoding="utf-8")
        for text in re.findall(r'line\("(?:bad|warn|unknown)",\s*"([^"]*)"\)', source):
            assert len(text) <= 26, f"{name}: «{text}» needs a short bar text (a third argument)"
        shorts = re.findall(r'\bline\("(?:bad|warn|unknown)",\s*"[^"]*",\s*"([^"]+)"\)', source)
        assert shorts, name
        for short in shorts:
            assert len(short) <= 26, f"{name}: «{short}»"
