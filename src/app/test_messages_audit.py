"""«Аудит повідомлень», the safety rows (2026-12-24): the flight screen's messages."""

import re
from pathlib import Path
import camera_agent_wire
import flight_alerts as fa


def alerts(telemetry, station=None, session=None):
    return {a["code"]: a for a in fa.evaluate_alerts(telemetry, {}, session, station)}


def test_motors_off_in_the_air_is_red():
    got = alerts({"connected": True, "armed": False}, session={"disarmedRecently": "air", "disarmedAtM": 30})
    assert got["disarmed-air"]["level"] == "critical"
    assert (
        alerts({"connected": True, "armed": False}, session={"disarmedRecently": "ground"})["disarmed"]["level"]
        == "warning"
    )


def test_the_pilots_own_return_home_is_no_failsafe():
    for mode in ("RTL", "SMART_RTL", "AUTO_RTL", "QRTL", "RTH", "WRTH", "GPS RESCUE", "GPS_RESCUE", "RESC", "RTGS"):
        got = alerts({"connected": True, "armed": True, "flightMode": mode})["return-home"]
        assert (got["level"], got["text"]) == ("critical", "Дрон повертається додому"), mode
    got = alerts({"connected": True, "armed": True, "flightMode": "FAILSAFE"})["failsafe"]
    assert got["level"] == "critical" and got["text"].startswith("Фейлсейв дрона")
    assert fa.SWITCH_FOR["return-home"] == "showFailsafe"


def test_the_osd_and_the_message_know_the_same_return_and_failsafe_modes():
    osd = (Path(__file__).with_name("OsdOverlay.qml")).read_text(encoding="utf-8")
    table = osd[osd.index("modeWords: ({") : osd.index("})", osd.index("modeWords: ({"))]
    words = dict(re.findall(r'"([^"]+)": "([^"]+)"', table))
    assert {k for k, v in words.items() if v == "ДОДОМУ"} == fa.RETURN_MODES
    assert {k for k, v in words.items() if v == "ФЕЙЛСЕЙВ"} == fa.FAILSAFE_MODES


def test_heat_from_90_is_red_however_it_is_known_and_says_no_advice():
    for station in (
        {"cameraTempC": 91},
        {"cameraTempC": 91, "cameraHeatLevel": 1},
        {"cameraTempC": 101, "cameraHeatLevel": 2},
    ):
        got = alerts({}, station)["camera-hot"]
        assert got["level"] == "critical" and got["text"].startswith("Камера перегрівається"), got
    for station in ({"cameraTempC": 83}, {"cameraTempC": 88, "cameraHeatLevel": 1}):
        assert alerts({}, station)["camera-hot"]["level"] == "warning", station
    said = [
        alerts({}, s)["camera-hot"]["text"]
        for s in ({"cameraTempC": 83}, {"cameraTempC": 91}, {"cameraTempC": 88, "cameraHeatLevel": 1})
    ]
    assert not [t for t in said if "дайте" in t or "стежте" in t or "к/с" in t], said
    assert "відео полегшено" in said[2]


def test_a_nearly_empty_battery_in_flight_is_red_in_the_line_as_in_the_window():
    got = alerts({"connected": True, "armed": True, "batteryVoltage": 16.0, "cellCount": 4, "batteryRemaining": 7})
    assert got["cell-voltage-low"]["level"] == "critical" and "7%" in got["cell-voltage-low"]["text"]
    assert "cell-voltage-low" not in alerts({"connected": True, "armed": True, "batteryRemaining": 0})


def test_a_drone_that_does_not_take_the_radio_is_red():
    assert (camera_agent_wire.CONTROL_NOT_TAKEN["level"], camera_agent_wire.CONTROL_NOT_TAKEN["text"]) == (
        "bad",
        "Дрон не слухає пульт",
    )
    assert len(camera_agent_wire.CONTROL_NOT_TAKEN["brief"]) <= 26


def test_a_camera_that_restarted_by_itself_is_said_once_it_is_back():
    from PySide6.QtCore import QCoreApplication

    from flight_alerts_runtime import FlightAlertsRuntime
    from test_flight_alerts_runtime import Settings, Station, Telemetry

    QCoreApplication.instance() or QCoreApplication([])
    now = [100.0]
    runtime = FlightAlertsRuntime(Telemetry(), Station(Settings()), clock=lambda: now[0])
    for kind, info in (
        ("lost", {}),
        ("back", {"restarted": False}),
        ("back", {"restarted": True, "expected": True, "reason": "reboot"}),
    ):
        runtime.cameraEvent(kind, info)
        assert not runtime.alerts, (kind, info)
    runtime.cameraEvent("back", {"restarted": True, "expected": False, "reason": "watchdog"})
    assert [(a["code"], a["level"], a["text"]) for a in runtime.alerts] == [
        ("camera-restarted", "warning", "Камера перезапустилась сама")
    ]
    now[0] += 31
    runtime.refresh()
    assert not runtime.alerts
    runtime.cameraEvent("back", {"restarted": True, "expected": True, "reason": "guard"})
    assert runtime.alerts, "the camera's own guard restarted it: the pilot did not ask for that"
    # O29 (the bench, a battery unplugged and put back): it was not the camera that restarted «by itself».
    runtime.cameraEvent("back", {"restarted": True, "expected": False, "reason": "power-on"})
    assert [a["text"] for a in runtime.alerts] == ["Камера ввімкнулась знову: у неї зникало живлення"]
    runtime.cameraEvent("back", {"restarted": True, "expected": False, "reason": ""})
    assert [a["text"] for a in runtime.alerts] == ["Камера перезапустилась сама"]


def test_a_camera_at_the_threshold_is_called_hot_once(tmp_path):
    """O38: 79 and 80 °C in turns noted «Камера гаряча» again and again."""
    from types import SimpleNamespace

    from PySide6.QtCore import QCoreApplication

    import flight_log
    from flight_alerts_runtime import FlightAlertsRuntime
    from test_flight_alerts_runtime import Settings, Station, Telemetry

    QCoreApplication.instance() or QCoreApplication([])
    runtime = FlightAlertsRuntime(Telemetry(), Station(Settings()))
    camera = SimpleNamespace(features={}, changed=SimpleNamespace(connect=lambda slot: None))
    runtime.attach(camera=camera)
    now = [0.0]
    log = flight_log.FlightLog(tmp_path / "flight", {}, clock=lambda: now[0])
    noted = lambda: [e["text"] for e in log.events if e["kind"] == "alert"]  # noqa: E731
    for temp in (78, 80, 79, 80, 78, 81, 76):
        camera.features = {"health": {"tempC": temp}}
        runtime.refresh()
        now[0] += 1
        log.write({"alerts": {a["code"]: a for a in runtime.alerts}})
        assert bool(runtime.alerts) is (now[0] > 1), temp
    assert noted() == ["Камера гаряча: 80 °C"]
    for temp in (74, 79, 80):  # really cooler, then hot again: told again, and only from the threshold
        camera.features = {"health": {"tempC": temp}}
        runtime.refresh()
        now[0] += 1
        log.write({"alerts": {a["code"]: a for a in runtime.alerts}})
        assert bool(runtime.alerts) is (temp == 80), temp
    assert len(noted()) == 2
    log.close("")


def test_the_heat_of_one_camera_is_not_remembered_for_another():
    """79 °C after 80 °C is still hot on the same camera, and nothing yet on the next one."""
    from PySide6.QtCore import QCoreApplication, QObject, Signal

    from camera_features import CameraFeaturesRuntime
    from flight_alerts_runtime import FlightAlertsRuntime
    from test_flight_alerts_runtime import Settings, Station, Telemetry

    class Devices(QObject):
        changed = Signal()
        activeId = "one"

    QCoreApplication.instance() or QCoreApplication([])
    devices = Devices()
    camera = CameraFeaturesRuntime(devices, None, None, run_async=False)
    runtime = FlightAlertsRuntime(Telemetry(), Station(Settings()))
    runtime.attach(camera=camera)
    for temp in (80, 79):
        camera._apply(devices.activeId, {"health": {"tempC": temp}})
        assert [a["code"] for a in runtime.alerts] == ["camera-hot"], temp
    devices.activeId = "two"
    devices.changed.emit()
    camera._apply("two", {"health": {"tempC": 79}})
    assert runtime.alerts == []


def test_the_end_of_the_motors_off_note_ends_nothing_else():
    from PySide6.QtCore import QCoreApplication

    from flight_alerts_runtime import DISARM_SHOWN_S, FlightAlertsRuntime
    from test_flight_alerts_runtime import Settings, Station, Telemetry

    QCoreApplication.instance() or QCoreApplication([])
    now = [100.0]
    runtime = FlightAlertsRuntime(Telemetry(), Station(Settings()), clock=lambda: now[0])
    runtime.cameraEvent("back", {"restarted": True, "reason": "watchdog"})
    runtime._disarmed_at = now[0] - DISARM_SHOWN_S - 1
    runtime.refresh()
    assert [a["code"] for a in runtime.alerts] == ["camera-restarted"]
    runtime.resetSession()
    assert not runtime.alerts, "a new flight does not show the last one's"


def test_a_failsafe_says_the_mode_and_not_where_the_drone_flies():
    from flight_alerts import DEFAULT_THRESHOLDS, evaluate_alerts

    alerts = evaluate_alerts({"connected": True, "flightMode": "!FS!"}, DEFAULT_THRESHOLDS)
    said = [a["text"] for a in alerts if a["code"] == "failsafe"]
    assert said == ["Фейлсейв дрона (!FS!)"], alerts


def test_a_battery_warning_stays_five_seconds_after_it_clears():
    from PySide6.QtCore import QCoreApplication

    from flight_alerts_runtime import FlightAlertsRuntime
    from test_flight_alerts_runtime import Settings, Station, Telemetry

    QCoreApplication.instance() or QCoreApplication([])
    now, telemetry = [100.0], Telemetry()
    runtime = FlightAlertsRuntime(telemetry, Station(Settings()), clock=lambda: now[0])
    low = {"connected": True, "armed": True, "batteryVoltage": 13.6, "cellCount": 4}
    said = lambda: [a["code"] for a in runtime.alerts]
    telemetry.set(**low)
    assert said() == ["cell-voltage-low"], "as fast as before"
    now[0] += 1
    telemetry.set(**dict(low, batteryVoltage=14.2))
    assert said() == ["cell-voltage-low"], "held"
    now[0] += 6
    telemetry.set(**dict(low, batteryVoltage=14.2))
    assert said() == []


def test_a_loss_warning_stays_five_seconds_after_it_clears():
    from test_link_doctor import make

    doctor, monitor, connections, clock, _ = make("local")
    doctor.setActive(True)

    def look(loss):
        connections.windows = [{"packets": 400, "lossPct": loss}]
        clock.now += 1
        doctor.evaluate()
        return doctor.code

    assert look(5.0) == "loss"
    assert look(0.0) == "loss", "held"
    for _ in range(5):
        look(0.0)
    assert look(0.0) == "ok"


def test_the_osd_names_why_starlink_forbids_the_arm():
    from pathlib import Path

    text = (Path(__file__).parent / "OsdOverlay.qml").read_text(encoding="utf-8")
    for said in (
        "СТАРЛІНК ОНОВЛЮЄТЬСЯ",
        "СТАРЛІНК ПЕРЕЗАПУСК",
        "СТАРЛІНК ЧЕКАЄ ПЕРЕЗАПУСКУ",
        "СТАРЛІНК ПОМИЛКА ОНОВЛЕННЯ",
    ):
        assert said in text, said


def test_one_name_for_one_thing_in_what_the_pilot_reads():
    """Rows 15–24, 26: «ARM», «перезапуск», «дані польотника», «прошивка камери»; no technical words."""
    from pathlib import Path

    old = (
        "арм заборонено",
        "зліт заборонено",
        "заармл",
        "(disarm)",
        "перезавантаж",
        "Перезавантаж",
        "агент камери не",
        "Телеметрію втрачено",
        "керування по IP",
        "Керування пультом",
        "ACCOUNT_EMAILS)",
        "ключ Brevo",
        "NAT loopback",
        "сірими адресами",
        "джитер ",
    )
    here, found = Path(__file__).parent, []
    for path in [*here.glob("*.py"), *here.glob("*.qml")]:
        if path.name.startswith("test_"):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith(("#", "//")):
                continue
            for said in re.findall(r'"(?:\\.|[^"\\])*"', line):
                found += [f"{path.name}:{number}: {word}" for word in old if word in said]
    assert found == []


def test_the_connection_window_green_speaks_of_the_link_only():
    """Row 4: «Летіти можна» is «Обладнання»'s word, not «Зв’язок»'s."""
    from pathlib import Path

    text = (Path(__file__).parent / "ConnectionPanel.qml").read_text(encoding="utf-8")
    assert "Зв’язок у порядку" in text and "Летіти можна" not in text


def test_the_hardware_window_judges_the_battery_by_the_flight_alert():
    """Row 8: one state, one colour in the message line and in «Обладнання»."""
    from pathlib import Path

    text = (Path(__file__).parent / "HardwareCheck.qml").read_text(encoding="utf-8")
    assert 'alertLevel("cell-voltage-low") === "bad"' in text
