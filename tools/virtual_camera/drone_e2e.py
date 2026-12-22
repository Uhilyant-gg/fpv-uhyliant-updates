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

MSP_API_VERSION, MSP_FC_VARIANT, MSP_FC_VERSION = 1, 2, 3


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
        run_fc_data(t, agent, fc, ask_status, profile)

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
                return {"HEARTBEAT", "ATTITUDE", "SYS_STATUS"} <= seen and seen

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
    finally:
        agent.fc_stop()
        ask_status()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Станція проти віртуальної камери, що грає інший дрон")
    parser.add_argument("--host", required=True, help="адреса віртуальної камери")
    parser.add_argument("--drone", default="all", help="профіль з drones.py або all (усі, крім стенда)")
    args = parser.parse_args(argv)
    names = drones.OTHER if args.drone == "all" else [args.drone]
    return 0 if all([run(args.host, name) for name in names]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
