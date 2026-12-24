"""The station against the virtual camera playing ANOTHER drone than the bench one (drones.py; owner plan 2026-12-17,
the universality rule): the same way in as a new drone takes (search → «Перше налаштування» → Uhiles over the network
→ «Підготовка»), then what differs per drone: the camera's own flight controller scan at power-on and the station's
reading of it (none, ArduPilot, an older Betaflight, INAV), the flight controller's data through the agent, and the
second video (none or a USB camera). Video and the agent must work whatever is around the camera.

By hand: python tools/virtual_camera/drone_e2e.py --host <ip> --drone no-fc (the camera's console «дрон …» first is
not needed: this sets it)."""

from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from virtual_camera import drones, e2e

MSP_FC_VARIANT, MSP_FC_VERSION, MSP_MODE_RANGES = 2, 3, 34


def run(host, drone, log=print) -> bool:
    sys.path.insert(0, str(e2e.APP))
    from PySide6.QtCore import QCoreApplication

    QCoreApplication.instance() or QCoreApplication([])
    import main_thread_gc

    profile = drones.PROFILES[drone]
    t = e2e.Run(host, log)
    t.gc = main_thread_gc.install(QCoreApplication.instance())
    log(f"Дрон «{drone}»: {profile['text']}")
    t.admin.cmd("відео втрати 0 затримка 0 тремтіння 0")
    t.admin.cmd("керування втрати 0 затримка 0 тремтіння 0")
    answer = t.admin.cmd(f"дрон {drone}")
    t.check("віртуальна камера грає цей дрон", t.admin.state().get("drone") == drone, answer)
    try:
        run_drone(t, host, drone, profile)
    except Exception as error:  # noqa: BLE001 - one line in the report, the steps after it are not run
        import traceback

        t.check("прогін дійшов до кінця", False, f"{type(error).__name__}: {error}\n{traceback.format_exc()}")
    finally:
        t.admin.cmd("дрон bench")
    log(f"\nУспішно: {t.passed}, помилок: {len(t.failed)}")
    for name in t.failed:
        log(f"  ✗ {name}")
    return not t.failed


def run_drone(t, host, drone, profile):
    import camera_agent
    import camera_inspect
    import camera_pip
    import camera_setup
    import fc_link

    ours = e2e.bring_up_ours(t, host)
    shell, login, devices, passwords = ours.shell, ours.login, ours.devices, ours.passwords

    t.log("Відео на «Адресу станції»")
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect((host, 9))
    own_ip = probe.getsockname()[0]
    probe.close()
    receiver, side = e2e._port_pair(own_ip)
    receiver.settimeout(5)
    port = receiver.getsockname()[1]
    result = camera_setup.configure_push(host, own_ip, port, passwords.logins(host), shell)
    t.check("станція налаштувала надсилання відео", result.get("state") == "configured", result)
    try:
        data, _ = receiver.recvfrom(2048)
        got = len(data) > 12 and data[0] >> 6 == 2
    except OSError as error:
        got, data = False, error
    t.check("RTP приходить на адресу станції", got, f"{own_ip}:{port} {data!r:.80}")

    t.log("Агент камери")
    connections = ours.Connections(host)
    fc = ours.FcLink()
    agent = camera_agent.CameraAgent(
        devices,
        connections,
        lambda h: shell(h, *login),
        fc,
        ours.Actions(),
        ours.Telemetry(),
        run_async=False,
        vault=ours.Vault(),
    )
    devices.activeId = e2e.DEVICE_ID
    agent._ensure()
    t.check("станція запустила агента", agent._session and t.admin.state()["agentRunning"], agent.message)

    def ask_status():
        agent._ask_status()
        time.sleep(0.1)
        agent._read_answers()
        return agent.report

    t.check(
        "агент відповідає й має міст до енкодера", t.wait(lambda: ask_status() and agent.runs_ours_at(host), 10, 0.3)
    )

    t.log("Польотник: камера шукає сама при ввімкненні, станція бере її результат")
    scan, conf = e2e.scan_now(host, shell, login)
    link = fc_link.scan_link(scan)
    telemetry = {"connected": None}  # what the station's own readers make of the controller's bytes (run_fc_data)
    found = {(f["port"], f["baud"], f["protocol"], f["detail"]) for f in scan.get("found") or []}
    bf = profile["betaflight"]
    if profile["mavlink"]:
        t.check(
            "знайдено ArduPilot (MAVLink, ttyS2 · 115200)",
            ("/dev/ttyS2", 115200, "MAVLink", "ArduPilot") in found or ("/dev/ttyS2", 115200, "MAVLink", "") in found,
            scan,
        )
    if bf:
        name = fc_link.VARIANTS[bf["variant"]]
        t.check(f"знайдено {name} (MSP, ttyS3 · 57600)", ("/dev/ttyS3", 57600, "MSP", name) in found, scan)
    if profile["crsf"] and bf:
        t.check(
            "приймач CRSF польотника знайдено окремо (ttyS4)",
            (link or {}).get("rc", {}).get("port") == "/dev/ttyS4",
            link,
        )
    if not profile["mavlink"] and not bf:
        t.check(
            "польотника немає: камера так і каже, нічого не збережено",
            scan.get("status") == "none" and not found and link is None and "port=" not in conf,
            (scan, conf),
        )
        reason = fc_link.scan_reason(scan, [])
        t.check(
            "станція пояснює людськими словами, чому польотника немає",
            bool(reason) and "Traceback" not in reason,
            reason,
        )
    else:
        expected = "MAVLink" if profile["mavlink"] else "MSP"
        t.check(
            f"станція бере польотник з результату камери ({expected})",
            bool(link) and link.get("protocol") == expected and scan.get("status") == "found",
            (link, scan),
        )
        t.check("польотник збережено на камері для швидкого наступного старту", f"protocol={expected}" in conf, conf)
        fc.link = {k: link[k] for k in ("port", "baud", "protocol")}
        telemetry = run_fc_data(t, agent, fc, ask_status, profile)
        run_control(t, agent, fc, ask_status, profile)
    run_shows(t, profile, scan, telemetry)

    t.log("Камера 2")
    bridge = e2e.AgentBridge(agent)
    pip = bridge.encoder_json(host, camera_pip.PATH) or {}
    devices_seen = pip.get("devices") or []
    facts = camera_inspect.inspect_camera(host, passwords.logins(host), shell).get("usbVideo") or {}
    t.check(
        "станція бачить з головного екрана те саме, що й сама камера («Камеру 2 не видно»)",
        "usb" in facts and bool(facts["usb"]) == bool(profile["usb"]),
        facts,
    )
    if profile["usb"]:
        t.check("камера бачить USB-камеру 2 і називає її", bool(devices_seen) and devices_seen[0].get("kind"), pip)
        on = bridge.encoder_json(host, camera_pip.PATH + "?stream=1") or {}
        t.check("камера 2 іде окремим потоком", (on.get("stream") or {}).get("on") is True, on)
        got, total = e2e._count_type(side, 99, 2.0)
        t.check("другий потік (тип 99) приходить на порт відео + 1", got >= 10 and got == total, (got, total))
        bridge.encoder_json(host, camera_pip.PATH + "?stream=0")
    else:
        t.check("камери 2 немає — камера так і каже", not devices_seen and pip.get("httpStatus") == 200, pip)
        got, _ = e2e._count_type(side, 99, 1.0)
        t.check("на порт камери 2 нічого не йде", got == 0, got)
    wrong, video = e2e._count_type(receiver, 99, 1.5)
    t.check("основне відео йде, без пакетів камери 2", wrong == 0 and video > 0, (wrong, video))
    receiver.close()
    side.close()


def run_fc_data(t, agent, fc, ask_status, profile):
    """The flight controller's data through the agent (the station's only way in flight): MAVLink's own telemetry or
    MSP's answer to «who are you», with the version an older Betaflight / INAV gives."""
    agent._ensure()  # the flight controller is known now: its port goes into the agent's config
    t.wait(lambda: ask_status() and agent.fc_ready(fc.link), 10, 0.3)
    t.check("агент може читати порт польотника", agent.fc_ready(fc.link), agent._status.get("fc"))
    got = bytearray()
    agent.fc_start(got.extend)
    try:
        if fc.link["protocol"] == "MAVLink":
            from pymavlink.dialects.v20 import ardupilotmega as mavlink

            def kinds():
                ask_status()
                parser = mavlink.MAVLink(None)
                parser.robust_parsing = True
                seen = {m.get_type() for m in parser.parse_buffer(bytes(got)) or []}
                # the battery's cells and home come once a second: awaited too, the station's line needs them
                need = {"HEARTBEAT", "ATTITUDE", "SYS_STATUS", "BATTERY_STATUS", "HOME_POSITION", "GLOBAL_POSITION_INT"}
                return need <= seen and seen

            t.check("телеметрія ArduPilot приходить через агента", t.wait(kinds, 10, 0.3), len(got))
        else:
            bf = profile["betaflight"]
            want = b"$M>" + bytes((3, MSP_FC_VERSION)) + bytes(bf["version"])

            def version():
                agent.fc_ask(MSP_FC_VERSION)
                ask_status()
                return want in bytes(got)

            t.check(
                f"через агента польотник каже свою версію {'.'.join(map(str, bf['version']))}",
                t.wait(version, 10, 0.3),
                bytes(got)[:80],
            )

            def variant():  # who it is, for the station's own line (run_shows)
                agent.fc_ask(MSP_FC_VARIANT)
                ask_status()
                return (b"$M>" + bytes((4, MSP_FC_VARIANT))) in bytes(got)

            t.wait(variant, 5, 0.3)
    finally:
        agent.fc_stop()
        ask_status()
    return mavlink_telemetry(bytes(got)) if fc.link["protocol"] == "MAVLink" else msp_telemetry(bytes(got))


def mavlink_telemetry(data: bytes) -> dict:
    """The station's own MAVLink reader (mavlink_runtime) over these bytes: the telemetry the screens get."""
    import mavlink_runtime
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    worker = mavlink_runtime.MavlinkWorker("udpin:127.0.0.1:0", 115200)
    parser = mavlink.MAVLink(None)
    parser.robust_parsing = True
    for message in parser.parse_buffer(data) or []:
        worker._handle(message)
    return dict(worker._snapshot(), provider="MAVLink")


def msp_telemetry(data: bytes) -> dict:
    """The station's own MSP reader (msp_runtime) over these bytes."""
    import msp_runtime

    runtime = msp_runtime.MspRuntime()
    runtime.feed(data)
    return dict(runtime.telemetry, provider="MSP")


def station_view(telemetry, scan) -> dict:
    """What the pilot is shown for this drone, from the station's own code: the controller's line, where the cell
    count comes from, which warnings are marked «не спрацює» (flight_alerts.unavailable), which light up now and
    whether the battery warning can light up at all from this drone's data."""
    import fc_link
    import flight_alerts

    telemetry = telemetry or {}
    link = telemetry.get("link") or {}
    there = telemetry.get("connected") is True
    name = ""
    if there and telemetry.get("provider") == "MSP":
        variant = fc_link.VARIANTS.get(link.get("fcVariant") or "", link.get("fcVariant") or "MSP")
        name = f"{variant} {link.get('fcVersion') or ''}".strip()
    elif there:
        kind = str(telemetry.get("autopilotType") or "")
        name = "ArduPilot" if "ARDUPILOT" in kind.upper() else (kind or "MAVLink")
    volts = telemetry.get("batteryVoltage")
    guess = flight_alerts.cells_from_voltage(volts) if there else 0
    from_fc = isinstance(telemetry.get("cellCount"), (int, float)) and telemetry["cellCount"] > 0
    session = {"cellsGuess": guess}
    # The same drone with its battery at 70 % of the voltage (under 3 V a cell): the warning must light up.
    sagged = dict(telemetry, batteryVoltage=volts * 0.7) if isinstance(volts, (int, float)) else telemetry
    low = flight_alerts.evaluate_alerts(sagged, {}, session)
    return {
        "fc": name,
        "reason": "" if there else fc_link.scan_reason(scan or {}, []),
        "cells": "fc" if there and from_fc else ("guess" if guess else ""),
        "cannot": sorted(flight_alerts.unavailable(telemetry, {})),
        "alerts": [a["code"] for a in flight_alerts.evaluate_alerts(telemetry, {}, session)],
        "batteryWarns": "cell-voltage-low" in [a["code"] for a in low],
    }


def run_shows(t, profile, scan, telemetry):
    """Audit 2.1.48 («what CI plays»): the other drones were checked for detection and data only. Here: what the
    station SHOWS and WARNS ABOUT for this drone, against drones.PROFILES[…]["shows"]."""
    want = profile.get("shows")
    if want is None:
        return
    t.log("Що станція показує й про що попереджає на цьому дроні")
    view = station_view(telemetry, scan)
    if want["fc"]:
        t.check(f"рядок польотника: {want['fc']}", view["fc"] == want["fc"], view)
    else:
        t.check(
            "польотника немає: станція каже чому простими словами й нічого не вигадує",
            view["fc"] == "" and bool(view["reason"]) and "Traceback" not in view["reason"],
            view,
        )
    t.check(
        "попередження, для яких цей дрон не дає даних, позначено «не спрацює»: "
        + (", ".join(want["cannot"]) or "таких немає"),
        view["cannot"] == sorted(want["cannot"]),
        view,
    )
    t.check("на справному дроні жодне попередження не світиться", view["alerts"] == [], view)
    t.check(
        "кількість банок: " + {"fc": "з польотника", "guess": "за напругою", "": "напруги немає"}[want["cells"]],
        view["cells"] == want["cells"],
        view,
    )
    can = "showCellVoltage" not in want["cannot"] and bool(want["fc"])
    t.check(
        "попередження про напругу " + ("спрацьовує з даних цього польотника" if can else "чесно мовчить: даних немає"),
        view["batteryWarns"] is can,
        view,
    )


def run_control(t, agent, fc, ask_status, profile):
    """What the controls must do on this drone (``profile["control"]``, drones.py), after its data came through the
    agent. So far one thing: the station asks the controller through the real agent whether it would notice that the
    control frames stopped (fc_failsafe) and warns where it would not; the controls are never kept off for it (owner
    2026-12-24). The loss itself is not played: the virtual controllers have no failsafe code."""
    want = profile.get("control")
    if want is None:
        return None
    import fc_failsafe
    from fc_switches import MAV_PARAM_NAMES

    mavlink = fc.link["protocol"] == "MAVLink"
    got = bytearray()

    def verdict():
        if mavlink:
            agent.fc_ask_params([MAV_PARAM_NAMES.index(name) for name in fc_failsafe.PARAMS])
        else:
            for question in (MSP_MODE_RANGES, MSP_FC_VARIANT, MSP_FC_VERSION):
                agent.fc_ask(question)
        ask_status()
        return (mavlink_telemetry if mavlink else msp_telemetry)(bytes(got)).get("fcFailsafe")

    agent.fc_start(got.extend)
    try:
        t.wait(lambda: verdict() == want["failsafe"], 10, 0.5)
        found = verdict()
    finally:
        agent.fc_stop()
        ask_status()
    t.check(
        f"чи помітить польотник втрату зв’язку: {want['failsafe']}",
        found == want["failsafe"],
        (found, fc_failsafe.line(found)),
    )
    line = fc_failsafe.line(found)
    t.check(
        "попередження про failsafe: лише рядок, керування дозволено",
        (line == {}) if want["failsafe"] == "ok" else (line.get("level") == "bad" and line.get("mayFly") is True),
        line,
    )
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Станція проти віртуальної камери, що грає інший дрон")
    parser.add_argument("--host", required=True, help="адреса віртуальної камери")
    parser.add_argument("--drone", default="all", help="профіль з drones.py або all (усі, крім стенда)")
    args = parser.parse_args(argv)
    names = drones.OTHER if args.drone == "all" else [args.drone]
    return 0 if all([run(args.host, name) for name in names]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
