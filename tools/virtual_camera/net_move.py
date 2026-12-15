"""How many seconds the link between the camera and the station PC needs after one of them changed network (Linux,
root). Owner 2026-12-11: «максимально швидке з’єднання між камерою і ПК після зміни IP на іншого провайдера чи на
Starlink» — both when the PC moved and when the camera moved; never through mobile internet.

Everything real except the internet itself: network namespaces with routers like the real ones (nftables), the kernel's
WireGuard on both ends, the station's own WireGuardHub (src/app/wireguard_hub.py, its timers and the rendezvous code)
on the PC, our firmware's own uhwg (watch) on the camera, the rendezvous (virtual_camera/meet.py with the real source
addresses, as on Cloudflare) and coturn for the relay:

    uhm-cam ── eth0 ── camera's router (uhm-cA / uhm-cB) ──┐
                                                           uhm-inet (uh-meet 192.0.2.10:80, TURN 192.0.2.1:3478)
    uhm-pc ─── eth0 ── PC's router (uhm-pA / uhm-pB) ──────┘

Routers: «white» = a wired provider with a white IPv4 and the hub's port open (UPnP; IPv6 with that port open too);
«starlink» = carrier NAT on IPv4 (every new destination a random port, nothing new comes in) and IPv6 routed but
firewalled (only answers come in — the worst case for the Starlink router); «starlink4» = the same without IPv6; «white4» = the wired provider without IPv6 (the owner's). A move
= the host's cable to another router (eth0 gone and back, new addresses, as a Wi-Fi change). Measured: seconds from
the new network being there to the first ping through the tunnel (the video's target is the tunnel address, so the
tunnel back = the video back).

    sudo python -m virtual_camera.net_move run [scenario ...] [--uhwg PATH]   (from tools/; one JSON line)

Measured 2026-12-11 (seconds to the tunnel after the move; before = station 2.1.20, after = this change; uhwg 0.2.22):
PC on a wired white IPv4 moves 2.8 → 2.8; PC wired → backup Starlink 12.6 → 3.1; Starlink → wired 1.8 (never came up
before); PC Starlink ↔ Starlink 2.6 (never came up); camera moves, PC wired 0.8 → 0.5; camera moves, PC on Starlink
3.3 (never came up); both behind carrier NAT without IPv6, through the relay 29 → 16.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("UHM_APP") or TOOLS.parent / "src" / "app")  # UHM_APP: another station (before/after)
P = "uhm-"
ROUTERS = {"pA": 1, "pB": 2, "cA": 3, "cB": 4}
MEET_IP, TURN_IP, TURN_PORT = "192.0.2.10", "192.0.2.1", 3478
HUB_PORT, CAM_PORT, AGENT_PORT = 51847, 51848, 5770
TURN_USER, TURN_PASSWORD, TURN_REALM = "uh", "move-test", "example.test"
ROOT_DIR = "/etc/wireguard/uhm-root"  # the camera's «/» for uhwg (AppArmor lets `wg` read keys under /etc/wireguard)
HUB_KEY = "/etc/wireguard/uhm-hub.key"
CAMERA_ID = "cam-move"
STATION_DIR = "/run/uhm-station"

# scenario: (PC's router kind, camera's router kind, who moves, the router kind it moves to)
SCENARIOS = {
    "pc-white": ("white", "starlink", "pc", "white"),
    "pc-starlink": ("starlink", "starlink", "pc", "starlink"),
    "cam-to-white-pc": ("white", "starlink", "cam", "starlink"),
    "cam-to-starlink-pc": ("starlink", "starlink", "cam", "starlink"),
    "relay": ("white", "starlink4", "pc", "starlink4"),
    # the owner's own (2026-12-11): a wired provider with a white IPv4 and NO IPv6, a backup Starlink instead of it
    "pc-white4": ("white4", "starlink", "pc", "white4"),
    "cam-to-white4-pc": ("white4", "starlink", "cam", "starlink"),
    "pc-white4-to-starlink": ("white4", "starlink", "pc", "starlink"),
    "pc-starlink-to-white4": ("starlink", "starlink", "pc", "white4"),
}
NO_V6 = ("starlink4", "white4")


def available() -> str:
    if not sys.platform.startswith("linux"):
        return "не Linux"
    for tool in ("ip", "wg", "nft", "turnserver", "ping", "curl", "logger"):
        if not shutil.which(tool):
            return f"немає {tool}"
    if os.geteuid() != 0:
        return "потрібен root"
    try:
        import PySide6.QtCore  # noqa: F401
    except ImportError:
        return "немає PySide6"
    return ""


def sh(*args, stdin=None, check=True) -> str:
    done = subprocess.run(list(args), input=stdin, capture_output=True, text=True, timeout=60)
    if check and done.returncode != 0:
        raise RuntimeError(f"{' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def ns(name, *args, check=True) -> str:
    return sh("ip", "netns", "exec", P + name, *args, check=check)


# --- the network ----------------------------------------------------------------------------------------------------
def v4_wan(n):
    return f"45.{n}.0.2"


def v6_lan(n, host=10):
    return f"2a0e:97c1:{n}::{host:x}"


def close():
    for name in ("inet", "pc", "cam", *ROUTERS):
        for pid in sh("ip", "netns", "pids", P + name, check=False).split():
            sh("kill", pid, check=False)
        sh("ip", "netns", "del", P + name, check=False)
    sh("rm", "-rf", ROOT_DIR, HUB_KEY, check=False)


def router(name, kind):
    """A router on the internet: its WAN link to uhm-inet, a LAN for one host (made by attach)."""
    n = ROUTERS[name]
    sh("ip", "netns", "add", P + name)
    sh("ip", "-n", P + name, "link", "set", "lo", "up")
    sh("ip", "link", "add", "wan", "netns", P + name, "type", "veth", "peer", "name", f"to{name}", "netns", P + "inet")
    sh("ip", "-n", P + "inet", "address", "add", f"45.{n}.0.1/24", "dev", f"to{name}")
    sh("ip", "-n", P + name, "address", "add", f"{v4_wan(n)}/24", "dev", "wan")
    for side, dev in (("inet", f"to{name}"), (name, "wan")):
        sh("ip", "-n", P + side, "link", "set", dev, "up")
    sh("ip", "-n", P + name, "route", "add", "default", "via", f"45.{n}.0.1")
    ns(name, "sysctl", "-qw", "net.ipv4.ip_forward=1")
    if kind not in NO_V6:
        sh("ip", "-n", P + "inet", "-6", "address", "add", f"2a0e:97c0:{n}::1/64", "dev", f"to{name}", "nodad")
        sh("ip", "-n", P + name, "-6", "address", "add", f"2a0e:97c0:{n}::2/64", "dev", "wan", "nodad")
        sh("ip", "-n", P + name, "-6", "route", "add", "default", "via", f"2a0e:97c0:{n}::1")
        sh("ip", "-n", P + "inet", "-6", "route", "add", f"2a0e:97c1:{n}::/64", "via", f"2a0e:97c0:{n}::2")
        ns(name, "sysctl", "-qw", "net.ipv6.conf.all.forwarding=1")
    white = kind.startswith("white")
    random = "" if white else " fully-random"
    dnat = f'iifname "wan" udp dport {HUB_PORT} dnat to 192.168.{n}.10;' if white else ""
    dnat_in = 'iifname "wan" ct status dnat accept;' if white else ""
    v6_in = f'iifname "wan" udp dport {HUB_PORT} accept;' if white else ""
    rules = f"""
table ip uh {{
  chain natout {{ type nat hook postrouting priority 100; oifname "wan" masquerade{random}; }}
  chain natin {{ type nat hook prerouting priority -100; {dnat} }}
  chain guard {{ type filter hook forward priority 0; policy accept;
    iifname "wan" ct state established,related accept; {dnat_in}
    iifname "wan" drop; }}
}}
table ip6 uh6 {{
  chain guard {{ type filter hook forward priority 0; policy accept;
    iifname "wan" ct state established,related accept; {v6_in}
    iifname "wan" drop; }}
}}
"""
    sh("ip", "netns", "exec", P + name, "nft", "-f", "-", stdin=rules)


def attach(host, name, kind):
    """The host's cable into this router: eth0 (gone from the old router first), its addresses and routes. Returns
    when the new network is there."""
    n = ROUTERS[name]
    if host == "pc":  # what the station's own check would find in this network (UPnP on the wired router)
        Path(STATION_DIR).mkdir(parents=True, exist_ok=True)
        (Path(STATION_DIR) / "kind").write_text(kind, encoding="ascii")
    sh("ip", "-n", P + host, "link", "del", "eth0", check=False)
    for other in ROUTERS:
        sh("ip", "-n", P + other, "link", "del", f"lan{host}", check=False)
    sh("ip", "link", "add", "eth0", "netns", P + host, "type", "veth", "peer", "name", f"lan{host}", "netns", P + name)
    sh("ip", "-n", P + name, "address", "add", f"192.168.{n}.1/24", "dev", f"lan{host}")
    sh("ip", "-n", P + host, "address", "add", f"192.168.{n}.10/24", "dev", "eth0")
    if kind not in NO_V6:
        sh("ip", "-n", P + name, "-6", "address", "add", f"{v6_lan(n, 1)}/64", "dev", f"lan{host}", "nodad")
        sh("ip", "-n", P + host, "-6", "address", "add", f"{v6_lan(n)}/64", "dev", "eth0", "nodad")
    sh("ip", "-n", P + name, "link", "set", f"lan{host}", "up")
    sh("ip", "-n", P + host, "link", "set", "eth0", "up")
    sh("ip", "-n", P + host, "route", "add", "default", "via", f"192.168.{n}.1")
    if kind not in NO_V6:
        sh("ip", "-n", P + host, "-6", "route", "add", "default", "via", v6_lan(n, 1))


def build(kinds: dict):
    close()
    for name in ("inet", "pc", "cam"):
        sh("ip", "netns", "add", P + name)
        sh("ip", "-n", P + name, "link", "set", "lo", "up")
    for address in (MEET_IP, TURN_IP):
        sh("ip", "-n", P + "inet", "address", "add", f"{address}/32", "dev", "lo")
    ns("inet", "sysctl", "-qw", "net.ipv4.ip_forward=1")
    ns("inet", "sysctl", "-qw", "net.ipv6.conf.all.forwarding=1")
    for name, kind in kinds.items():
        router(name, kind)


# --- the camera (uhwg as on the real one) ----------------------------------------------------------------------------
def camera_up(uhwg: Path, config: str, key: str):
    for sub in ("etc/uhyliant", "var/run", "usr/share/uhyliant"):
        sh("mkdir", "-p", f"{ROOT_DIR}/{sub}")
    sh("ln", "-sfn", "/sys", f"{ROOT_DIR}/sys")
    sh("sh", "-c", f"umask 077 && cat > {ROOT_DIR}/etc/uhyliant/wg.key", stdin=key + "\n")
    sh("sh", "-c", f"cat > {ROOT_DIR}/etc/uhyliant/wg.conf", stdin=config)
    env = ["env", f"UHWG_ROOT={ROOT_DIR}"]
    ns("cam", *env, "sh", str(uhwg), "up")
    return subprocess.Popen(
        ["ip", "netns", "exec", P + "cam", *env, "sh", str(uhwg), "watch"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def echo(host: str, port: int) -> int:
    """The camera's agent, as far as the station's hub sees it: answers every status request."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((host, port))  # the camera's tunnel address only
    while True:
        data, peer = s.recvfrom(2048)
        s.sendto(data, peer)


# --- the station (its real WireGuardHub) -----------------------------------------------------------------------------
class LinuxHub:
    """The hub's backend on Linux: what the Windows SYSTEM task does with the request text, done with `wg set`."""

    def __init__(self, dev="uhhub"):
        self.dev = dev
        self._public = sh("sh", "-c", f"wg pubkey < {HUB_KEY}").strip()
        self.applied: list = []

    def installed(self):
        return True

    def version(self):
        return ""

    def public_key(self):
        return self._public

    def wireguard_present(self):
        return True

    def apply(self, text):
        for line in text.splitlines():
            parts = line.split()
            if len(parts) < 3 or parts[0] != "peer":
                continue
            args = ["wg", "set", self.dev, "peer", parts[1], "allowed-ips", f"{parts[2]}/32"]
            if len(parts) > 3:
                args += ["endpoint", parts[3]]
            subprocess.run([*args, "persistent-keepalive", "25"], capture_output=True)
            self.applied.append((round(time.monotonic(), 2), parts[3] if len(parts) > 3 else ""))
        return True, ""


class Vault:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = value


def station(meet_url: str, camera_key: str) -> int:
    """Runs in uhm-pc: the station's hub, the agent's status requests (2×/s), until stdin closes. Prints CONFIG (the
    camera's uhwg config, as «Підготовка камери» writes it), then a line per peer endpoint the hub set."""
    sys.path[:0] = [str(APP)]
    from PySide6.QtCore import QCoreApplication, QTimer

    import camera_journal
    import ipv6_check
    import meet
    import wireguard_hub as wh

    app = QCoreApplication([])
    client = meet.Client(meet_url)

    def reach():
        # as wireguard_hub.reachability here: the wired router opens the port by UPnP, a Starlink one does not (its
        # public IPv4 is listed all the same: «manual»)
        v6 = ipv6_check.pc_address()
        public = client.my_ip()
        points = [f"{public}:{wh.PORT}"] if public else []
        if v6:
            points.append(f"[{v6}]:{wh.PORT}")
        white = (Path(STATION_DIR) / "kind").read_text(encoding="ascii").startswith("white")
        state = "upnp" if white else ("ipv6" if v6 else "manual")
        return {"state": state, "ok": white or bool(v6), "ipv6": bool(v6), "endpoints": points}

    backend = LinuxHub()
    peers = Path(STATION_DIR)
    peers.mkdir(exist_ok=True)
    for old in peers.glob("*.json"):
        old.unlink()
    hub = wh.WireGuardHub(
        peers_path=peers / "wireguard-peers.json",
        backend=backend,
        reach=reach,
        platform="linux",
        meet_url=meet_url,
        vault=Vault(),
    )
    address = hub._book.put(CAMERA_ID, camera_key)
    hub._reach_done(reach())
    config = hub.camera_config(CAMERA_ID, camera_key)
    print("CONFIG", address, base64.b64encode(config.encode()).decode(), flush=True)
    QTimer.singleShot(300, hub.meetTick)

    stop = threading.Event()

    def agent():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        while not stop.is_set():
            began = time.monotonic()
            token = f"{began:.3f}".encode()
            try:
                s.sendto(token, (address, AGENT_PORT))
                s.settimeout(0.3)
                while True:  # only the answer to this request (an old one in the queue is no sign of life now)
                    data, _ = s.recvfrom(64)
                    if data == token:
                        camera_journal.heard(address, agent=True, device=CAMERA_ID)
                        break
            except OSError:
                pass
            stop.wait(max(0.0, 0.5 - (time.monotonic() - began)))

    threading.Thread(target=agent, daemon=True).start()
    seen = [0]

    def report():
        while seen[0] < len(backend.applied):
            at, endpoint = backend.applied[seen[0]]
            seen[0] += 1
            print("PEER", at, endpoint or "-", flush=True)

    tick = QTimer()
    tick.timeout.connect(report)
    tick.start(100)
    threading.Thread(target=lambda: (sys.stdin.read(), stop.set(), app.quit()), daemon=True).start()
    app.exec()
    hub.shutdown()
    return 0


# --- one scenario -------------------------------------------------------------------------------------------------
def _wait_tunnel(address, timeout) -> float | None:
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        done = subprocess.run(
            ["ip", "netns", "exec", P + "pc", "ping", "-c", "1", "-W", "0.2", address], capture_output=True
        )
        if done.returncode == 0:
            return round(time.monotonic() - start, 2)
        time.sleep(0.05)
    return None


def scenario(key: str, uhwg: Path) -> dict:
    pc_kind, cam_kind, mover, to_kind = SCENARIOS[key]
    routers = {"pA": pc_kind, "cA": cam_kind}
    routers["pB" if mover == "pc" else "cB"] = to_kind
    build(routers)
    procs = []
    result: dict = {"scenario": key}
    station_proc = None
    try:
        meet_proc = subprocess.Popen(
            ["ip", "netns", "exec", P + "inet", sys.executable, "-m", "virtual_camera.net_move", "meet"],
            cwd=TOOLS,
            env=dict(os.environ, PYTHONPATH=f"{TOOLS}{os.pathsep}{APP}", PYTHONDONTWRITEBYTECODE="1"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        procs.append(meet_proc)
        puts: list = []
        threading.Thread(target=lambda: puts.extend(meet_proc.stdout), daemon=True).start()
        procs.append(
            subprocess.Popen(
                ["ip", "netns", "exec", P + "inet", "turnserver", "-n", f"--listening-ip={TURN_IP}",
                 f"--relay-ip={TURN_IP}", f"--listening-port={TURN_PORT}", "--lt-cred-mech",
                 f"--user={TURN_USER}:{TURN_PASSWORD}", f"--realm={TURN_REALM}", "--no-tls", "--no-dtls", "--no-cli",
                 "--min-port=49152", "--max-port=49300", "--fingerprint"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        )  # fmt: skip
        attach("pc", "pA", pc_kind)
        attach("cam", "cA", cam_kind)
        hub_private = sh("wg", "genkey").strip()
        sh("sh", "-c", f"mkdir -p /etc/wireguard && umask 077 && cat > {HUB_KEY}", stdin=hub_private + "\n")
        ns("pc", "ip", "link", "add", "uhhub", "type", "wireguard")
        ns("pc", "wg", "set", "uhhub", "listen-port", str(HUB_PORT), "private-key", HUB_KEY)
        ns("pc", "ip", "address", "add", "10.47.0.1/16", "dev", "uhhub")
        ns("pc", "ip", "link", "set", "uhhub", "mtu", "1420", "up")
        cam_private = sh("wg", "genkey").strip()
        cam_public = sh("wg", "pubkey", stdin=cam_private + "\n").strip()
        for _ in range(50):  # the rendezvous answers
            if subprocess.run(["ip", "netns", "exec", P + "pc", "curl", "-fsS", "-m", "1", f"http://{MEET_IP}/v1/ip"],
                              capture_output=True).returncode == 0:  # fmt: skip
                break
            time.sleep(0.1)
        station_proc = subprocess.Popen(
            ["ip", "netns", "exec", P + "pc", sys.executable, "-m", "virtual_camera.net_move", "station",
             f"http://{MEET_IP}", cam_public],
            cwd=TOOLS, env=dict(os.environ, PYTHONPATH=f"{TOOLS}{os.pathsep}{APP}", PYTHONDONTWRITEBYTECODE="1"),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        lines: list = []
        line = station_proc.stdout.readline().split()
        while line and line[0] != "CONFIG":
            lines.append(" ".join(line))
            line = station_proc.stdout.readline().split()
        if not line:
            result["error"] = "станція не запустилась: " + " | ".join(lines[-5:])
            return result
        address, config = line[1], base64.b64decode(line[2]).decode()
        threading.Thread(target=lambda: lines.extend(station_proc.stdout), daemon=True).start()
        procs.append(camera_up(uhwg, config, cam_private))
        procs.append(
            subprocess.Popen(
                ["ip", "netns", "exec", P + "cam", sys.executable, "-m", "virtual_camera.net_move", "echo", address],
                cwd=TOOLS, env=dict(os.environ, PYTHONPATH=str(TOOLS)),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        )  # fmt: skip
        first = _wait_tunnel(address, 60)
        result["firstS"] = first
        if first is None:
            result["error"] = "тунель не піднявся спочатку"
            result["station"] = lines[-10:]
            return result
        time.sleep(6)  # the agent answered for a while, the heartbeat counted by uhwg
        router_to = "pB" if mover == "pc" else "cB"
        start = time.monotonic()
        result["movedAt"] = round(start, 2)  # the same clock as the station's PEER lines (CLOCK_MONOTONIC)
        attach(mover, router_to, to_kind)
        result["moveS"] = round(time.monotonic() - start, 2)  # the cable itself (not counted below)
        start = time.monotonic()
        back = _wait_tunnel(address, 45)
        result["backS"] = back
        result["camEndpoint"] = (ns("cam", "wg", "show", "wg0", "endpoints").split() + ["", ""])[1]
        result["hubEndpoint"] = (ns("pc", "wg", "show", "uhhub", "endpoints").split() + ["", ""])[1]
        result["station"] = [x.strip() for x in lines if x.startswith("PEER")][-6:]
        result["meet"] = [x.strip() for x in puts][-4:]
        return result
    finally:
        if station_proc is not None:
            try:
                station_proc.communicate(input="", timeout=10)
            except (subprocess.TimeoutExpired, ValueError):
                station_proc.kill()
        for proc in procs:
            proc.terminate()
        sh("pkill", "-f", f"UHWG_ROOT={ROOT_DIR}", check=False)
        close()


def pinned_uhwg(cache: Path) -> Path:
    """Our firmware's uhwg at the commit the virtual camera pins (rootfs.UHWG_COMMIT, checked by SHA-256)."""
    from virtual_camera import rootfs

    target = Path(cache) / "uhwg"
    target.write_text(rootfs.uhwg_text(Path(cache)), encoding="utf-8")
    return target


def run(keys, uhwg: Path) -> dict:
    why = available()
    if why:
        return {"skipped": why}
    return {key: scenario(key, uhwg) for key in keys}


def serve_meet() -> int:
    sys.path[:0] = [str(TOOLS)]
    from virtual_camera.meet import MeetStandIn

    ice = {"urls": [f"turn:{TURN_IP}:{TURN_PORT}?transport=udp"], "username": TURN_USER, "credential": TURN_PASSWORD}
    stand_in = MeetStandIn(MEET_IP, 80, real_ip=True, turn=ice)
    seen: dict = {}
    while True:  # each record as it changes, on the station's clock (CLOCK_MONOTONIC: the same in every namespace)
        for key, value in list(stand_in.records.items()):
            now = (value["ip"], json.dumps(value["rec"], sort_keys=True))
            if seen.get(key) != now:
                seen[key] = now
                print("PUT", round(time.monotonic(), 2), key[:6], *now, flush=True)
        time.sleep(0.05)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Секунди до тунелю після зміни мережі ПК чи камери")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("scenarios", nargs="*")
    r.add_argument("--uhwg", help="uhwg to run on the camera (default: the pinned one, downloaded)")
    sub.add_parser("meet")
    sub.add_parser("echo").add_argument("host")
    s = sub.add_parser("station")
    s.add_argument("meet_url")
    s.add_argument("camera_key")
    args = parser.parse_args(argv)
    if args.cmd == "meet":
        return serve_meet()
    if args.cmd == "echo":
        return echo(args.host, AGENT_PORT)
    if args.cmd == "station":
        return station(args.meet_url, args.camera_key)
    keys = [k for k in (args.scenarios or SCENARIOS) if k in SCENARIOS]
    uhwg = Path(args.uhwg) if args.uhwg else pinned_uhwg(Path("/tmp/uhm-cache"))
    print(json.dumps(run(keys, uhwg), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
