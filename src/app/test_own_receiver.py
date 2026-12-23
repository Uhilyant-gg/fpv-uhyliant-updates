"""Does the flight controller hear its own radio receiver? Then that one steers and the station does not switch its
controls on (audit 2.1.48 U4, F13); a controller that is reached only by CRSF is named as that (U8)."""

import struct
from types import SimpleNamespace as NS

import pytest

from camera_agent_wire import own_receiver
from mavlink_runtime import MavlinkWorker
from msp_runtime import MSP_ANALOG, MspRuntime
from telemetry_provider import TelemetryProvider
from test_camera_agent import make
from test_msp_runtime import response_v1

RC_HEALTH = 0x10000


class Message(NS):
    def get_type(self):
        return self.kind

    def get_srcSystem(self):
        return 1

    def get_srcComponent(self):
        return 1


def radio_status(rssi=180):
    return Message(kind="RADIO_STATUS", rssi=rssi, remrssi=170)


def rc_channels(rssi=255, count=8):
    return Message(kind="RC_CHANNELS", rssi=rssi, chancount=count, **{f"chan{i}_raw": 1500 for i in range(1, 19)})


def sys_status(healthy):
    bits = {f"onboard_control_sensors_{x}": RC_HEALTH for x in ("present", "enabled")}
    return Message(
        kind="SYS_STATUS",
        voltage_battery=16000,
        current_battery=100,
        battery_remaining=90,
        onboard_control_sensors_health=RC_HEALTH if healthy else 0,
        **bits,
    )


def mavlink(*messages):
    worker = MavlinkWorker("udpin:0.0.0.0:14550", 115200)
    worker._account = lambda *_: True
    for message in messages:
        worker._handle(message)
    return normalized("MAVLink", worker._snapshot())


def normalized(name, telemetry):
    """What the station's screens and the agent get: only the fields every provider names alike."""
    runtime = NS(telemetry=telemetry, changed=NS(connect=lambda slot: None))
    return TelemetryProvider.telemetry.fget(NS(_runtime=runtime, _name=name))


@pytest.mark.parametrize(
    "messages, heard",
    [
        ((radio_status(),), ""),  # a telemetry radio is no receiver
        ((radio_status(), rc_channels()), ""),
        ((rc_channels(rssi=200), radio_status()), "RSSI 200"),  # both: the receiver's own word stays
        ((rc_channels(rssi=0),), ""),
        ((sys_status(True), rc_channels()), "8 каналів"),  # a receiver that tells no RSSI (F13)
        ((sys_status(False), rc_channels()), ""),  # its transmitter is switched off
        ((sys_status(True), rc_channels(count=0)), ""),  # only this station's own channels
        ((sys_status(True),), ""),
    ],
)
def test_ardupilot(messages, heard):
    assert own_receiver(mavlink(*messages)) == heard


@pytest.mark.parametrize(
    "raw, heard", [(0, ""), (87, "RSSI 87"), (255, "RSSI 255"), (1000, "RSSI 1000"), (1023, "RSSI 1023")]
)
def test_betaflight_and_inav_count_the_rssi_to_1023(raw, heard):
    runtime = MspRuntime()
    runtime.feed(response_v1(MSP_ANALOG, struct.pack("<BHHH", 160, 0, raw, 0)))
    assert own_receiver(normalized("MSP", runtime.telemetry)) == heard


def test_the_controls_stay_off_beside_a_receiver_without_rssi(tmp_path):
    agent, _shell, _sock, telemetry, _actions = make(tmp_path, auto=True)
    agent._ensure()
    agent._status = {"switchable": True}
    telemetry.telemetry = {"armed": False, "rcReceiver": True, "rcChannels": [1500] * 8}
    agent._ask_status()
    assert not agent.enabled and "свій приймач" in agent.blockReason and agent.state["level"] == "off"


def test_a_controller_reached_only_by_crsf_is_named_as_that(tmp_path):
    agent, _shell, _sock, telemetry, _actions = make(tmp_path, auto=True)
    link = {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"}
    agent._fc_link._link = lambda *_: link
    agent._ensure()
    agent._status = {"switchable": True}
    telemetry.telemetry = {"armed": None, "provider": "CRSF", "connected": True}
    agent._ask_status()
    assert not agent.enabled
    assert "MSP або MAVLink" in agent.blockReason and "чекаю даних" not in agent.blockReason
    off = agent.control_off()
    assert off["level"] == "bad" and len(off["brief"]) <= 26 and "MSP або MAVLink" in off["todo"]
    telemetry.telemetry = {"armed": False}  # its data come another way (its own MSP port)
    agent._ask_status()
    assert agent.enabled and agent.control_off() == {}


def test_a_telemetry_radio_beside_a_silent_receiver_keeps_its_rssi():
    for order in ((rc_channels(), radio_status()), (radio_status(), rc_channels())):
        telemetry = mavlink(*order)
        assert (telemetry["rssi"], telemetry["rssiSource"]) == (180, "RADIO_STATUS")
        assert own_receiver(telemetry) == ""


@pytest.mark.parametrize(
    "link, telemetry",
    [
        ({"port": "/dev/ttyS2", "baud": 9600, "protocol": "MSP"}, {"armed": False, "rssi": 900, "rssiSource": "MSP"}),
        (
            {"port": "/dev/ttyS2", "baud": 420000, "protocol": "CRSF"},
            {"armed": None, "provider": "CRSF", "connected": True, "linkQuality": 100},
        ),
    ],
)
def test_who_flies_by_the_drones_own_receiver_sees_no_red_line(tmp_path, link, telemetry):
    agent, _shell, _sock, runtime, _actions = make(tmp_path, auto=True)
    agent._fc_link._link = lambda *_: link
    agent._ensure()
    agent._status = {"switchable": True}
    runtime.telemetry = telemetry
    agent._ask_status()
    assert not agent.enabled and agent.control_off() == {}
    assert "свій приймач" in agent.blockReason and agent.state["level"] != "bad"
