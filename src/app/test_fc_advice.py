"""Plain advice for a flight controller set up another way (audit 2.1.48, U14 and U15)."""

import re
from pathlib import Path

import pytest

import fc_advice

AGENT = Path(__file__).resolve().parents[1] / "agent" / "uhagent.c"


def test_unknown_stream_names_the_port_the_speeds_and_the_step():
    text = fc_advice.unknown_stream(["/dev/ttyS2", "/dev/ttyS3"])
    for part in ("ttyS2, ttyS3", "460800", "921600", "115200", "57600", "наступного ввімкнення камери"):
        assert part in text
    assert "/dev/" not in text and "до 230400" in text
    assert text.startswith("на ttyS2, ttyS3 невідомий потік, а камера його не розпізнала")


def test_another_system_number_is_named_with_the_parameter():
    hint = fc_advice.mavlink_control_hint({"link": {"systemId": 3}})
    assert "номер системи 3" in hint and "SYSID_THISMAV = 1" in hint and "MAV_SYS_ID" in hint
    for usual in ({"link": {"systemId": 1}}, {"link": {}}, {}, None, {"link": {"systemId": True}}):
        assert "SYSID_MYGCS = 255" in fc_advice.mavlink_control_hint(usual)


def test_a_controller_that_only_sends_heartbeats_is_told_what_to_switch_on():
    quiet = {"connected": True, "link": {"onlyHeartbeat": True}}
    assert "SRn_POSITION" in fc_advice.quiet_controller(quiet)
    assert fc_advice.quiet_controller({"connected": True, "link": {"onlyHeartbeat": False}}) == ""
    assert fc_advice.quiet_controller({"connected": False, "link": {"onlyHeartbeat": True}}) == ""
    assert fc_advice.quiet_controller({"connected": True}) == "" and fc_advice.quiet_controller(None) == ""


@pytest.mark.skipif(not AGENT.exists(), reason="the camera program's source is not in this checkout")
def test_the_advice_is_true_for_the_camera_program():
    """A hook for whoever changes the agent: when it scans more speeds or sends to the controller's own system
    number, this fails, and fc_advice (its constants and texts) is updated or the advice dropped."""
    source = AGENT.read_text(encoding="utf-8")
    speeds = re.search(r"sc_speeds\[\]\s*=\s*\{([^}]*)\}", source)
    assert speeds, "uhagent.c no longer has sc_speeds: update fc_advice.AGENT_SCAN_SPEEDS"
    assert tuple(int(v) for v in speeds.group(1).split(",")) == fc_advice.AGENT_SCAN_SPEEDS
    assert (
        "p[16] = 1; p[17] = 1;" in source
    ), "the agent no longer sends RC_CHANNELS_OVERRIDE to system 1 only: update fc_advice.AGENT_MAV_SYSTEM"


def test_the_control_line_names_the_system_number_when_that_is_why(tmp_path):
    import time

    from test_camera_agent import make

    agent, _shell, _sock, telemetry, _actions = make(tmp_path)
    agent._fc_link.rc = None
    agent._fc_link.protocol = "MAVLink"
    agent._enabled = True
    agent._status = {"state": "active"}
    agent._status_at = time.monotonic()
    telemetry.telemetry = {"armed": False, "rcChannels": [1000] * 4, "link": {"systemId": 7}}
    agent._sent = [1500, 1600, 1800, 1400]
    for t in (0.0, 2.0, 4.5):
        agent._judge.note_sent(t, agent._sent)
        agent._judge_read(t)
    assert agent.takes is False
    assert "номер системи 7" in agent.fixHint and "SYSID_THISMAV = 1" in agent.fixHint
    telemetry.telemetry = {"armed": False, "rcChannels": [1000] * 4, "link": {"systemId": 1}}
    assert agent.fixHint == "ArduPilot: перевірте SYSID_MYGCS = 255 і що RC_OVERRIDE_TIME не 0."
