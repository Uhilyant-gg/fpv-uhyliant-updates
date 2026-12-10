"""Owner 2026-12-10 («Налаштування OSD»): battery warnings from the flight controller, «Авто» source, element groups."""

import struct
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings

import camera_agent
import flight_alerts
import osd_elements
import station_settings
from backend import Station
from msp_runtime import MSP_BATTERY_CONFIG, MSP_BATTERY_STATE, MspRuntime, READ_ONLY_COMMANDS, build_request
from osd_presets import OsdPresetsRuntime

APP = QCoreApplication.instance() or QCoreApplication([])


def msp_reply(command, payload):
    checksum = len(payload) ^ command
    for byte in payload:
        checksum ^= byte
    return b"$M>" + bytes((len(payload), command)) + payload + bytes((checksum,))


def test_msp_battery_config_and_state_give_the_controllers_own_thresholds():
    msp = MspRuntime()
    # Betaflight 4+: min 3.3, max 4.3, warning 3.5 (0.1 V), capacity 1500, sources, then 0.01 V copies (warning 3.45).
    config = struct.pack("<BBBHBBHHH", 33, 43, 35, 1500, 1, 1, 330, 430, 345)
    state = struct.pack("<BHBHHBH", 4, 1500, 158, 120, 1000, 0, 1584)
    msp.feed(msp_reply(MSP_BATTERY_CONFIG, config) + msp_reply(MSP_BATTERY_STATE, state))
    telemetry = msp.telemetry
    assert telemetry["fcWarnCellVoltage"] == 3.45 and telemetry["fcCapacityMah"] == 1500
    assert telemetry["cellCount"] == 4
    assert flight_alerts.fc_thresholds(telemetry) == {"cellCount": 4, "cellVoltageMin": 3.45}
    # INAV / older Betaflight: only the 0.1 V fields.
    old = MspRuntime()
    old.feed(msp_reply(MSP_BATTERY_CONFIG, struct.pack("<BBBHBB", 33, 42, 34, 0, 1, 1)))
    assert old.telemetry["fcWarnCellVoltage"] == 3.4 and "fcCapacityMah" not in old.telemetry


def test_battery_config_is_a_read_only_ask_on_both_paths():
    assert MSP_BATTERY_CONFIG in READ_ONLY_COMMANDS and build_request(MSP_BATTERY_CONFIG) == b"$M<\x00\x20\x20"
    assert MSP_BATTERY_CONFIG in camera_agent.MSP_READS
    agent = (Path(__file__).resolve().parents[1] / "agent" / "uhagent.c").read_text("utf-8")
    assert "MSP_READS[] = {1, 2, 3, 4, 5, 10, 32, 34, 101," in agent


def test_mavlink_parameters_give_thresholds_when_they_go_by():
    telemetry = {"cellCount": 6, "fcLowVolt": 21.0, "fcLowMah": 1000, "fcCapacityMah": 5000}
    assert flight_alerts.fc_thresholds(telemetry) == {"cellCount": 6, "cellVoltageMin": 3.5}, "no «% заряду» any more"
    assert flight_alerts.fc_thresholds({"fcLowVolt": 21.0}) == {}, "no cell count: the pack voltage says nothing"
    assert flight_alerts.fc_thresholds({"fcWarnCellVoltage": 9}) == {}, "out of range: ignored"


def test_station_takes_the_controllers_thresholds_unless_the_pilot_typed_his_own(tmp_path):
    station = Station(QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    presets = OsdPresetsRuntime(station, tmp_path / "osd-presets.json")
    default = station.alertThresholds["cellVoltageMin"]
    assert station.alertSources["cellVoltageMin"] == "default" and station.fcAlertValues == {}
    station.noteFcTelemetry({"cellCount": 4, "fcWarnCellVoltage": 3.3})
    assert station.alertThresholds["cellVoltageMin"] == 3.3 and station.alertSources["cellVoltageMin"] == "fc"
    station.noteFcTelemetry({"connected": False})  # stale data: the controller's values stay
    assert station.alertThresholds["cellVoltageMin"] == 3.3
    station.setAlertThreshold("cellVoltageMin", 3.7)
    assert station.alertThresholds["cellVoltageMin"] == 3.7 and station.alertSources["cellVoltageMin"] == "manual"
    # Kept with the OSD preset: another preset has the controller's value again.
    assert station.exportSettings()["alerts"]["manual"] == ["cellVoltageMin"]
    first = presets.activeId
    presets.create("Другий")
    station.useFcAlert("cellVoltageMin")
    assert station.alertThresholds["cellVoltageMin"] == 3.3
    presets.select(first)
    assert station.alertSources["cellVoltageMin"] == "manual" and station.alertThresholds["cellVoltageMin"] == 3.7
    station.resetAlertThresholds()
    assert station.alertThresholds["cellVoltageMin"] == 3.3 and default == 3.5
    # A fresh station reads the pilot's own back.
    station.setAlertThreshold("cellCount", 6)
    again = Station(QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    assert again.alertSources["cellCount"] == "manual"
    assert not station.setAlertThreshold("batteryRemainingMin", 25), "gone (owner 2026-12-10)"


def test_auto_is_the_default_source_and_unknown_values_fall_back():
    assert station_settings.DEFAULT_SOURCE == "auto" and station_settings.SOURCES[0] == "auto"
    assert station_settings.default_settings()["osd"]["source"] == "auto"
    assert station_settings.validate_station_settings({"osd": {"source": "fc"}})["osd"]["source"] == "fc"
    settings = station_settings.validate_station_settings({"alerts": {"manual": ["cellVoltageMin", "x", 3]}})
    assert settings["alerts"]["manual"] == ["cellVoltageMin"]


def test_element_registry_groups_every_element():
    osd_elements.check()
    assert station_settings.ELEMENT_NAMES == osd_elements.NAMES
    groups = osd_elements.catalogue()
    assert [g["label"] for g in groups] == ["Політ", "Зв’язок", "Живлення", "Камера"]
    listed = [e["name"] for g in groups for e in g["elements"]]
    assert sorted(listed) == sorted(osd_elements.NAMES)
    for group in groups:
        for element in group["elements"]:
            assert ("Дані" in element["hint"]) or ("Даних не потребує" in element["hint"]), element["name"]
            assert element["reason"] or element["needs"] == "", element["name"]
    assert {e["name"] for g in groups for e in g["elements"] if e["style"]} == {"reticle", "horizon"}
