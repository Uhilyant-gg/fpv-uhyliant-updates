"""«Аудит повідомлень», the safety rows (2026-12-24): the flight screen's messages."""

import camera_agent_wire
import flight_alerts as fa


def alerts(telemetry, station=None, session=None):
    return {a["code"]: a for a in fa.evaluate_alerts(telemetry, {}, session, station)}


def test_motors_off_in_the_air_is_red():
    got = alerts({"connected": True, "armed": False}, session={"disarmedRecently": "air", "disarmedAtM": 30})
    assert got["disarmed-air"]["level"] == "critical"
    assert alerts({"connected": True, "armed": False}, session={"disarmedRecently": "ground"})["disarmed"]["level"] == "warning"


def test_the_pilots_own_return_home_is_no_failsafe():
    for mode in ("RTL", "SMART_RTL", "RTH", "GPS RESCUE", "GPS_RESCUE"):
        got = alerts({"connected": True, "armed": True, "flightMode": mode})["return-home"]
        assert (got["level"], got["text"]) == ("critical", "Дрон повертається додому"), mode
    got = alerts({"connected": True, "armed": True, "flightMode": "FAILSAFE"})["failsafe"]
    assert got["level"] == "critical" and got["text"].startswith("Failsafe")
    assert fa.SWITCH_FOR["return-home"] == "showFailsafe"


def test_heat_from_90_is_red_however_it_is_known_and_says_no_advice():
    for station in ({"cameraTempC": 91}, {"cameraTempC": 91, "cameraHeatLevel": 1}, {"cameraTempC": 101, "cameraHeatLevel": 2}):
        got = alerts({}, station)["camera-hot"]
        assert got["level"] == "critical" and got["text"].startswith("Камера перегрівається"), got
    for station in ({"cameraTempC": 83}, {"cameraTempC": 88, "cameraHeatLevel": 1}):
        assert alerts({}, station)["camera-hot"]["level"] == "warning", station
    said = [alerts({}, s)["camera-hot"]["text"] for s in ({"cameraTempC": 83}, {"cameraTempC": 91}, {"cameraTempC": 88, "cameraHeatLevel": 1})]
    assert not [t for t in said if "дайте" in t or "стежте" in t or "к/с" in t], said
    assert "відео полегшено" in said[2]


def test_a_nearly_empty_battery_in_flight_is_red_in_the_line_as_in_the_window():
    got = alerts({"connected": True, "armed": True, "batteryVoltage": 16.0, "cellCount": 4, "batteryRemaining": 7})
    assert got["cell-voltage-low"]["level"] == "critical" and "7%" in got["cell-voltage-low"]["text"]
    assert "cell-voltage-low" not in alerts({"connected": True, "armed": True, "batteryRemaining": 0})


def test_a_drone_that_does_not_take_the_radio_is_red():
    assert (camera_agent_wire.CONTROL_NOT_TAKEN["level"], camera_agent_wire.CONTROL_NOT_TAKEN["text"]) == ("bad", "Дрон не слухає пульт")
    assert len(camera_agent_wire.CONTROL_NOT_TAKEN["brief"]) <= 26
