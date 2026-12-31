"""A station without its window, for the chaos suite (chaos.py): the station's OWN modules that keep a flight going —
ConnectionsRuntime (where the camera sends its video, the flight's RtpRelay), CameraAgent (the agent, the controls over
IP, taking them back after a restart), FcLinkRuntime (the flight controller's data through the agent) — with their own
timers, in their own process, so the suite can kill it (SIGKILL, as a crash) and start it again.

Stand-ins only for what has no part in recovery: the devices list (one prepared camera of ours, flown), the radio (our
script, sticks centred), Windows' Credential Manager (a file in the state folder), the PC's network watcher (the group
hub's: a file the suite changes says the PC's address and whether it has internet; a change is told to the
connections at once, as wireguard_hub.networkChanged does within 2 s).

Every 0.2 s it writes what it sees to --status (JSON): when the last picture went to the player, whether the flight
controller's data come (fc_link.alive), the controls (agent.link), the agent's state line.

    python -m virtual_camera.chaos_station --host <camera> --state DIR --status FILE --net FILE [--home]
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "src" / "app"
DEVICE_ID = "vcam01"


class FileVault:
    """Windows' Credential Manager stand-in: kept in a file, so a station started again finds what it stored."""

    available = True

    def __init__(self, path: Path):
        self.path = Path(path)

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _store(self, data):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self.path)

    def get(self, key):
        value = self._load().get(key)
        return bytes.fromhex(value) if isinstance(value, str) else None

    def put(self, key, value):
        data = self._load()
        data[key] = bytes(value).hex()
        self._store(data)

    def delete(self, key):
        data = self._load()
        if data.pop(key, None) is not None:
            self._store(data)


def read_net(path: Path) -> dict:
    """The PC's network as the suite set it: {"lan": address toward the camera or "", "internet": bool}."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def make_station(args):
    sys.path.insert(0, str(APP))
    from PySide6.QtCore import QObject, QTimer, Signal

    import camera_agent
    import camera_setup
    import connections_runtime
    import fc_link
    import rtp_relay
    import station_ssh_key
    from connection_profiles import ConnectionStore

    state = Path(args.state)
    state.mkdir(parents=True, exist_ok=True)
    vault = FileVault(state / "vault.json")
    key = station_ssh_key.StationSshKey(vault)
    known = state / "known_hosts"

    def shell(h, user="root", password=None):
        return camera_setup.CameraShell(h, user, key.login() if password is None else password, known, timeout=10)

    class Devices(QObject):
        changed = Signal()
        streamsChanged = Signal()

        def __init__(self):
            super().__init__()
            self.items = [
                {
                    "id": DEVICE_ID,
                    "deviceGroup": "01",
                    "onboardingState": "ready",
                    "host": args.host,
                    "displayName": "Віртуальна камера",
                    "openipcIdentity": {"prepared": {"v": 1, "ours": True, "password": "key", "agent": True}},
                }
            ]
            self.activeId = ""

        @property
        def homeItems(self):
            return self.items

    class Actions:  # the radio through our script, sticks centred, throttle low
        via = "script"
        channels = [1500, 1500, 1000, 1500, 1000, 1000, 1000, 1000]

        def channelsAge(self):
            return 0.01

        def setFeeding(self, _on):
            pass

    class Telemetry:  # the station's telemetry: the MAVLink the flight controller sends through fc_link (UDP 14550)
        telemetry: dict = {}

    telemetry = Telemetry()
    heard = {"fc": 0.0}

    def mavlink_reader():
        from pymavlink.dialects.v20 import ardupilotmega as mavlink

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", fc_link.MAVLINK_LOCAL_PORT))
        parser = mavlink.MAVLink(None)
        parser.robust_parsing = True
        while True:
            data, _ = sock.recvfrom(65536)
            for message in parser.parse_buffer(data) or []:
                if message.get_type() == "HEARTBEAT" and message.autopilot != 8:  # not a GCS / the agent's own
                    telemetry.telemetry = dict(telemetry.telemetry, armed=bool(message.base_mode & 128), connected=True)
                    heard["fc"] = time.time()

    threading.Thread(target=mavlink_reader, name="mavlink-14550", daemon=True).start()

    picture = {"at": 0.0, "packets": 0}

    def relay(listen, forward, codec="h265"):
        made = rtp_relay.RtpRelay(listen, forward, codec=codec)

        def seen(_data):
            picture["at"] = time.time()
            picture["packets"] += 1

        made.on_packet = seen  # what the player gets (whole frames past the gate)
        return made

    devices = Devices()

    def lan_for(camera):
        net = read_net(args.net)
        return net.get("lan") or connections_runtime.lan_toward(camera)

    def public_ip():
        if read_net(args.net).get("internet") is False:
            raise OSError("no internet")
        return ""  # never asked of the internet here: a LAN flight

    def configure(host, address, port):
        return camera_setup.configure_push(host, address, port, [("root", key.login())], shell)

    connections = connections_runtime.ConnectionsRuntime(
        devices,
        ConnectionStore(state / "connections.json"),
        camera_setup=configure,
        listen=True,
        sdp_folder=state / "push-video",
        relay=relay,
        lan_for=lan_for,
        address_watch=(lambda: lan_for(args.host), public_ip),
    )
    fc = fc_link.FcLinkRuntime(
        devices,
        connections,
        lambda h: shell(h),
        state / "fc-link.json",
        # startup_cameras.not_armed: unknown while the flight controller talks = maybe armed
        may_probe=lambda: telemetry.telemetry.get("armed") is False
        or (telemetry.telemetry.get("armed") is None and telemetry.telemetry.get("connected") is not True),
    )
    agent = camera_agent.CameraAgent(
        devices,
        connections,
        lambda h: shell(h),
        fc,
        Actions(),
        telemetry,
        settings_path=state / "camera-agent.json",
        vault=vault,
    )
    fc.use_agent(agent)

    def fly():
        """«Почати політ»: the camera flown, the relay takes its video, the flight controller's data on."""
        # Control frames this station sent before the flight screen (reopened in flight: must be 0, the drone's
        # failsafe goes on until then). Taken right before the camera is flown: the frames are let go only after it.
        flown["sentBefore"] = agent._sent_count if agent._session else 0
        flown["at"] = time.monotonic()  # one clock for every process of this PC: chaos.py compares its looks with it
        devices.activeId = DEVICE_ID
        devices.changed.emit()
        connections.select(DEVICE_ID, "local")
        connections.push_url_for(devices.items[0])
        fc.setActive(True)

    flown = {"sentBefore": None, "at": None}

    def resume(_device):
        # Main.qml: cameraAgent.resumeFlight → connectDevice (the drone armed, the station reopened on the home screen).
        if not devices.activeId:
            fly()

    agent.resumeFlight.connect(resume)
    connections.start()
    agent.start()
    fc.startSurvey()  # as the real station: finds each home-screen camera's flight controller by itself
    if not args.home:
        QTimer.singleShot(0, fly)

    net_seen = {"value": read_net(args.net)}

    def watch_net():
        now = read_net(args.net)
        if now != net_seen["value"]:
            net_seen["value"] = now
            connections.pcNetworkChanged()  # the hub's watcher says so within 2 s on the real station

    def write_status():
        link = agent.link or {}
        out = {
            "pid": os.getpid(),
            "at": time.time(),
            "pictureAt": picture["at"],
            "packets": picture["packets"],
            "fcAlive": fc.alive(),
            "fcHeardAt": heard["fc"],
            "armed": telemetry.telemetry.get("armed"),
            "controlOn": bool(agent.enabled),
            "flying": bool(devices.activeId),
            "holding": agent.holding(),
            "sentBeforeFlight": flown["sentBefore"],
            "flownAt": flown["at"],
            "agentReport": bool(agent.report),
            "fcState": getattr(fc, "_state", ""),
            # why the flight controller's data do not come (CI 2026-12-11: none in 150 s)
            "fcLink": fc._link() if devices.activeId else {},
            "agentFcConf": getattr(agent, "_fc_conf", None),
            "agentFc": (getattr(agent, "_status", {}) or {}).get("fc"),
            "steering": getattr(agent, "_steering", None),
            "control": {k: link.get(k) for k in ("answering", "state", "ageMs", "lossPct")},
            "agentState": agent.state_line(),
            "agentMessage": agent.message,
            # The text no longer carries the address (owner 2026-12-12): «… → цей ПК ✓» + where the camera really sends.
            "videoTarget": " ".join(str(connections.linksFor(DEVICE_ID).get(k, "")) for k in ("video", "videoWhere")),
        }
        tmp = Path(args.status).with_suffix(".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, args.status)

    keep = []
    for every, what in ((200, write_status), (500, watch_net)):
        timer = QTimer()
        timer.setInterval(every)
        timer.timeout.connect(what)
        timer.start()
        keep.append(timer)
    return keep + [connections, fc, agent, devices]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Станція без вікна для хаос-перевірок (chaos.py)")
    parser.add_argument("--host", required=True)
    parser.add_argument("--state", required=True, help="тека станції (зберігається між запусками)")
    parser.add_argument("--status", required=True, help="куди писати стан (JSON)")
    parser.add_argument("--net", required=True, help="файл мережі ПК (JSON: lan, internet)")
    parser.add_argument(
        "--home",
        action="store_true",
        help="як справжня станція після запуску: головний екран, жодна камера не летить (інакше — одразу політ)",
    )
    args = parser.parse_args(argv)
    sys.path.insert(0, str(APP))
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    import main_thread_gc

    collector = main_thread_gc.install(app)  # noqa: F841 - as the station: cycles freed on this thread only
    keep = make_station(args)  # noqa: F841 - the station's objects live as long as the loop
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
