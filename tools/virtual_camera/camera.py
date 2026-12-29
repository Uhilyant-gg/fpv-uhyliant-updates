"""The virtual SSC30KQ: its file system, power, SSH, web API, video, our agent and a flight controller on its UART.

Linux only, as root (WSL on the owner's PC: ``wsl -u root``; CI: sudo): the camera's own ports 22, 80 and 554, and
the camera's file system mounted with /proc and a few devices (in a mount namespace of its own: nothing stays
mounted on this computer when the program ends).

Two firmwares (kept in the state folder, file «firmware»): the official OpenIPC one (majestic, RTSP, web page,
password) or OUR own image (own_firmware: SSH keys only, Waybeam pushes the video, its API on 127.0.0.1:80 only). A
network flash takes the kind of the package flashed (firmware.kind_of); a factory reset gives the official one back.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from . import fakefc, firmware, impair, majestic, rootfs, rtsp, scenarios, sshd, starlink, video, waybeam

AGENT_UDP = 5770


def default_route_ip() -> tuple[str, str]:
    """(this computer's address towards the network, its interface) — the camera's address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 9))
        ip = s.getsockname()[0]
    except OSError:
        ip = "127.0.0.1"
    finally:
        s.close()
    dev = ""
    try:
        out = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) > 3 and parts[3].split("/")[0] == ip:
                dev = parts[1]
    except OSError:
        pass
    return ip, dev


def interface_mac(dev: str) -> str:
    try:
        mac = Path(f"/sys/class/net/{dev}/address").read_text().strip().lower()
    except OSError:
        mac = ""
    return mac if mac and mac != "00:00:00:00:00:00" else "02:56:43:41:4d:01"


class ControlPath:
    """The station's control frames to the agent and its answers back, through the control link (UDP 5770 → the
    agent inside on 15770)."""

    def __init__(self, link, host, port=AGENT_UDP, inside=rootfs.AGENT_UDP_INSIDE):
        self.link, self.inside = link, inside
        self.sock = socket.socket(socket.AF_INET6 if ":" in str(host) else socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, port))
        self.peers: dict[tuple, socket.socket] = {}
        self.frames_in = 0
        threading.Thread(target=self._run, name="control-path", daemon=True).start()

    def _run(self):
        while True:
            try:
                data, peer = self.sock.recvfrom(4096)
            except OSError:
                return
            self.frames_in += 1
            inner = self.peers.get(peer)
            if inner is None:
                inner = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                inner.bind(("127.0.0.1", 0))
                self.peers[peer] = inner
                threading.Thread(target=self._back, args=(inner, peer), daemon=True).start()
            self.link.send(inner.sendto, data, ("127.0.0.1", self.inside))

    def _back(self, inner, peer):
        while True:
            try:
                data = inner.recv(4096)
            except OSError:
                return
            self.link.send(self.sock.sendto, data, peer)

    def close(self):
        for s in [self.sock, *self.peers.values()]:
            try:
                s.close()
            except OSError:
                pass


class Copies:
    """Two copies of our firmware on this camera, as the real uhupgrade keeps them (rootfs.UHUPGRADE says its words). A
    trial start is confirmed once the agent runs and a station noted the arm state; an image told to be bad
    (console «копії погана») never shows video, and the camera goes back to the copy before."""

    CONFIRM_S, GIVE_UP_S = 6, 20  # the real one: 45 s and three tries of ten minutes

    def __init__(self, camera):
        self.camera, self.path = camera, camera.state / "copies.json"
        # version: of the running copy ("" = this tool's own); offered: the station is given a package with uhupgrade;
        # tool: the running image has it; able: this camera's boot loader can pick a copy.
        self.now = {"offered": False, "tool": False, "able": True, "asked": False, "layout": "one", "version": ""}
        self.now.update(state="", to="", back="", why="", bad=False)
        try:
            self.now.update(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    @property
    def offered(self) -> bool:
        return self.now["offered"]

    @property
    def version(self) -> str:
        return self.now["version"]

    def set(self, tell=True, **values):
        self.now.update(values)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.now), encoding="utf-8")
        if tell:
            self.tell()

    def command(self, what: str, value: str = "") -> str:
        if what in ("версія", "version"):
            self.set(version=value)
            target = rootfs.inside(self.camera.root, "/etc/os-release")
            target.write_text(rootfs.os_release(self.camera.firmware, value), encoding="utf-8", newline=chr(10))
        elif what in ("погана", "bad"):
            self.set(bad=True)
        else:
            on = what not in ("вимк", "off")
            self.set(offered=on, able=what in ("так", "yes"), layout="one", asked=False, state="", tool=False)
        return "Дві копії прошивки: " + json.dumps(self.now, ensure_ascii=False)

    def tell(self, waits: str = ""):
        """What uhupgrade's stand-in on the camera answers."""
        now = self.now
        lines = [f"layout={now['layout']}", f"version={now['version'] or rootfs.OWN_VERSION}"]
        lines.append(f"started={int(getattr(self.camera, 'booted_at', time.time()))}")
        if now["layout"] == "ab":
            lines += [f"state={now['state']}", f"to={now['to']}", f"from={now['back']}"]
            lines += [f"waits={waits}"] * bool(waits) + [f"why={now['why']}"] * bool(now["why"])
        else:
            lines += ["able=0"] if now["able"] else ["able=1", "why=the boot loader cannot pick a copy"]
        target = rootfs.inside(self.camera.root, rootfs.COPIES)
        if target.parent.is_dir():
            fresh = target.with_name("copies.new")
            fresh.write_text(chr(10).join(lines) + chr(10), encoding="utf-8")
            fresh.replace(target)

    def flashed(self, package: bytes):
        """The one copy was written over (sysupgrade)."""
        self.set(layout="one", state="", version="", asked=False, tool=firmware.has_copies(package))

    def take(self, what: str) -> bool:
        """uhupgrade's restarts: «probe», «one-copy», «copies <package>»; False = not one of them."""
        if what == "probe":
            self.set(asked=True)
        elif what == "one-copy":
            self.set(layout="one", state="", asked=False)
        elif what.startswith("copies "):
            old = self.version or rootfs.OWN_VERSION
            self.set(layout="ab", state="trial", to=rootfs.OWN_VERSION, back=old, version="", why="", tool=True)
            self.camera.flashes += 1
        else:
            return False
        self.camera._event("flash", f"uhupgrade: {what}")
        return True

    def judge(self) -> bool:
        """A look at a trial start; True = the camera restarts with the copy before."""
        if self.now["state"] != "trial":
            return False
        tmp, up = rootfs.inside(self.camera.root, "/tmp"), time.time() - self.camera.booted_at
        waits = [] if self.camera._agent_pid() is not None else ["agent"]
        waits += ["video"] * self.now["bad"]
        heard = any("armed=" in note.read_text(errors="replace") for note in tmp.glob("uh_station*"))
        waits += [] if heard else ["station"]
        self.tell(" ".join(waits))
        if not waits and up >= self.CONFIRM_S:
            self.set(state="ok")
            self.camera._event("flash", "uhupgrade: confirmed")
        elif self.now["bad"] and up >= self.GIVE_UP_S:
            # Said by the copy before, once it runs (_place_copies): until the restart the new version is still the one that
            # answers, and «failed» beside it read as an update that worked (CI, 2026-12-27).
            self.set(tell=False, state="failed", why=" ".join(waits), version=self.now["back"], bad=False)
            self.camera._event("flash", "uhupgrade: back to the copy before")
            return True
        return False


class VirtualCamera:
    def __init__(
        self,
        state: Path,
        ip: str | None = None,
        mac: str = "",
        agent: Path | None = None,
        clip: Path = video.DEFAULT_CLIP,
        http_auth: str = "writes",
        boot_s: float = 2.0,
        log=print,
    ):
        self.state = Path(state)
        self.root = self.state / "rootfs"
        auto_ip, dev = default_route_ip()
        self.ip = ip if ip else auto_ip
        # A public IPv6 address of the camera (console «ipv6 <адреса>»): SSH and the agent answer there too, as on
        # our firmware with IPv6 (firmware #15); the e2e uses a documentation address on this computer's loopback.
        self.ip6 = ""
        self.control6 = None
        self.mac = (mac or interface_mac(dev)).lower()
        self.agent = Path(agent) if agent else None
        self.http_auth = http_auth
        self.boot_s = boot_s
        self.log = log
        self.clip = video.Clip(clip)
        self.video_link = impair.Link("відео")
        self.control_link = impair.Link("керування")
        self.link_profile = starlink.Player(self.video_link)  # a recorded Starlink flight on the video link
        self.fc = fakefc.FakeFc()
        self.betaflight = fakefc.FakeBetaflight()
        self.crsf = fakefc.FakeCrsfRx()
        self.betaflight.rx = self.crsf
        self.scenarios = scenarios.Scenarios(self)
        self.night = False
        self.powered = False
        self.events: deque = deque(maxlen=400)
        self._mounts: list[Path] = []
        self._servers: list = []
        self._lock = threading.RLock()
        self._watch_stop = threading.Event()
        self.store = None
        self.encoder = None  # Waybeam (our image)
        self.waybeam_starts = 0  # every start of Waybeam since this program began (boots, restarts, its own respawns)
        self.pip = None  # its picture-in-picture module (our image)
        self.zone = None  # its zone window module (our image v0.2.14+)
        self.picture = None  # its picture settings + anti-flicker modules (our image)
        self.drone = "bench"  # drones.py: which drone is around the camera (console «дрон»)
        self.usb_kind = (
            ""  # what is plugged into the camera's USB: "", "yuyv", "mjpg", "h264" (console `usb`): usb_camera
        )
        self.usb_load = ""  # how much of the CPU is left for an MJPG camera 2: a key of waybeam.MJPG_LOAD
        self.sensor_fps = 0  # the sensor mode's most frames for Waybeam (0: no limit; console `сенсор 30`)
        self.firmware = self._load_firmware()
        self.copies = Copies(self)
        self.streamer = None
        self.keys_on_request = False  # console `кадр на запит`: a full frame only when asked (Uhiles' intra refresh)
        self.audio = None  # rtsp.AudioStreamer (our image: the microphone's test tone)
        self._second_due = 0.0  # its pictures let through (_second_outgoing)
        self.second = None  # rtsp.Streamer: our image's USB camera as its own stream (type 99, the video's port + 1)
        self.control = None
        self.boots = 0
        self.flashes = 0
        # The radio link gone both ways (console «обрив»): no video, no control frames or answers, SSH silent (a
        # connection is taken and never answered, as through a dead link: the station's login times out).
        self.cut = False
        self._before_cut = None

    # --- what happened (for the log and the tests) ---------------------------------------------------
    @property
    def usb_camera(self) -> str:
        return self.usb_kind

    @usb_camera.setter
    def usb_camera(self, kind: str):
        self.usb_kind = kind
        self._list_usb()

    def _list_usb(self):
        """The kernel lists what is plugged in as the real camera's does (the station's login reads it), also after a
        flash made the camera's files anew."""
        node = rootfs.inside(self.root, "/sys/class/video4linux/video0")
        shutil.rmtree(node, ignore_errors=True)
        if self.usb_kind:
            (node / "device").mkdir(parents=True)
            usb = waybeam.PIP_USB.get(self.usb_kind) or waybeam.PIP_USB["yuyv"]
            (node / "name").write_text(usb["name"] + chr(10), encoding="utf-8")
            (node / "idVendor").write_text(usb["id"][:4] + chr(10), encoding="utf-8")

    def _event(self, kind, text):
        self.events.append({"at": round(time.time(), 3), "kind": kind, "text": text})

    def note_ssh(self, command):
        self._event("ssh", command)

    def note_connect(self, peer):
        """A TCP connection to the SSH port (one that never logs in is a «knock»: dropbear's «Exit before auth»)."""
        self._event("connect", str(peer[0] if isinstance(peer, tuple) else peer))

    def note_login(self, user, ok):
        self._event("login", f"{user} {'ok' if ok else 'refused'}")

    def note_http(self, method, path):
        self._event("http", f"{method} {path}")

    def note_rtsp(self, method, path):
        self._event("rtsp", f"{method} {path}")

    # --- state --------------------------------------------------------------------------------------
    def _load_firmware(self) -> str:
        try:
            kind = (self.state / "firmware").read_text(encoding="utf-8").strip()
        except OSError:
            kind = ""
        return kind if kind in (firmware.OFFICIAL, firmware.OURS) else firmware.OFFICIAL

    def _place_copies(self):
        """The running copy's version, and uhupgrade where the running image has it."""
        if not self.ours:
            return
        target = rootfs.inside(self.root, "/etc/os-release")
        target.write_text(rootfs.os_release(self.firmware, self.copies.version), encoding="utf-8", newline=chr(10))
        tool = rootfs.inside(self.root, "/usr/bin/uhupgrade")
        tool.unlink(missing_ok=True)
        if self.copies.now["tool"]:
            tool.write_text(rootfs.UHUPGRADE, encoding="utf-8", newline=chr(10))
            os.chmod(tool, 0o755)
        self.copies.tell()

    def _save_firmware(self, kind: str):
        self.firmware = kind if kind in (firmware.OFFICIAL, firmware.OURS) else firmware.OFFICIAL
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "firmware").write_text(self.firmware + "\n", encoding="utf-8")

    @property
    def ours(self) -> bool:
        return self.firmware == firmware.OURS

    def login_matches(self, password: str) -> bool:
        if self.ours:
            return False  # our image: SSH keys only
        return rootfs.login_matches(self.root, password)

    def key_allowed(self, key) -> bool:
        """Our image: a public key in root's authorized_keys (S02uhfirstboot put the station's there)."""
        try:
            text = rootfs.inside(self.root, "/root/.ssh/authorized_keys").read_text(encoding="utf-8")
        except OSError:
            return False
        for line in text.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == key.get_name() and parts[1] == key.get_base64():
                return True
        return False

    def claimed(self) -> bool:
        """A password was set (official OpenIPC 2026-12+: no factory password, the first setup on /setup.html)."""
        return rootfs.claimed(self.root)

    def claim(self, password: str, ssh_key: str = "") -> bool:
        """The camera's first-setup page saved (majestic.py POST /setup): a PERSON did it on the real camera."""
        if self.ours or self.claimed() or len(password) < 8:
            return False
        rootfs.set_password(self.root, password)
        if ssh_key.strip():
            keys = rootfs.inside(self.root, "/root/.ssh/authorized_keys")
            keys.parent.mkdir(parents=True, exist_ok=True)
            keys.write_text(ssh_key.strip() + "\n", encoding="utf-8")
        self._event("setup", "first setup saved")
        return True

    def uboot(self) -> dict:
        """U-Boot's settings (fw_printenv)."""
        try:
            text = rootfs.inside(self.root, rootfs.UBOOT_ENV).read_text(encoding="utf-8")
        except OSError:
            return {}
        return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)

    def camera_id(self) -> str:
        try:
            return rootfs.inside(self.root, "/etc/uhyliant-id").read_text().strip()
        except OSError:
            return ""

    def flash_mark(self) -> str:
        try:
            return rootfs.inside(self.root, "/etc/uhyliant-flash").read_text().strip()
        except OSError:
            return ""

    def set_cut(self, on: bool) -> str:
        """The whole link to the station down (True) or back (False): video, control both ways and SSH."""
        on = bool(on)
        if on and not self.cut:
            self._before_cut = (
                (self.video_link.loss, self.video_link.delay_ms, self.video_link.jitter_ms),
                (self.control_link.loss, self.control_link.delay_ms, self.control_link.jitter_ms),
            )
            self.video_link.set(100)
            self.control_link.set(100)
            self.cut = True
            for server in list(self._servers):
                drop = getattr(server, "drop_sessions", None)
                if drop is not None:
                    drop()
        elif not on and self.cut:
            video, control = self._before_cut or ((0, 0, 0), (0, 0, 0))
            self.cut = False
            self.video_link.set(*video)
            self.control_link.set(*control)
        self._event("link", "cut" if on else "back")
        return "Зв’язок обірвано (відео, керування й SSH)." if self.cut else "Зв’язок відновлено."

    def video_running(self) -> bool:
        return bool(self.powered and self.streamer and self.streamer.running)

    def request_idr(self):
        if self.streamer:
            self.streamer.idr()

    def _send_settings(self):
        """(connected UDP, the largest RTP payload) of the push: Waybeam's on our image, majestic's otherwise."""
        if self.ours and self.encoder:
            return self.encoder.send_settings()
        return False, video.MTU_PAYLOAD

    def _second_outgoing(self):
        """Where the USB camera's own stream goes: the video's address, its port + pdelta (None: not sent now)."""
        step = self.pip.stream_step() if self.pip is not None else 0
        if step:  # asked at each picture of the clip: only as many go on as the camera lets through now
            self._second_due += min(1.0, self.pip.status()["stream"]["fpsSet"] / self.clip.fps)
            if self._second_due < 1.0:
                return None
            self._second_due -= 1.0
        target = self._outgoing() if step else None
        return (target[0], target[1] + step) if target else None

    def _outgoing(self):
        if self.ours:  # Waybeam: outgoing.server while outgoing.enabled, as taken at its last start
            return self.encoder.target() if self.encoder else None
        # majestic 2026-08+: every destination is an entry of outgoing.servers; none = the camera sends nowhere.
        servers = self.store.get("outgoing", "servers", []) if self.store else []
        server = next((str(x) for x in servers or [] if str(x).startswith("udp://")), "")
        if not server:
            return None
        host, _, port = server[6:].rpartition(":")
        try:
            return (host.strip("[]"), int(port))
        except ValueError:
            return None

    def status(self) -> dict:
        target = self._outgoing()
        return {
            "virtual": True,  # the station shows its «Сценарії» panel for this camera
            "drone": self.drone,  # drones.py
            "testFirmware": firmware.info(),  # flashed by the station onto this camera only (firmware.py)
            "testFirmwareOwn": firmware.info(firmware.OURS, self.copies.offered),  # its image of our own firmware
            "copies": dict(self.copies.now),
            "firmware": self.firmware,
            "authorizedKeys": self._authorized_count(),
            "powered": self.powered,
            "ip": self.ip,
            "ipv6": self.ip6,
            "mac": self.mac,
            "claimed": self.claimed(),  # False = waits for its first setup (/setup.html)
            "flashToken": self.uboot().get("uh_flash", ""),
            "cameraId": self.camera_id(),
            "boots": self.boots,
            "flashes": self.flashes,
            "cut": self.cut,
            "flashMark": self.flash_mark(),
            "agentRunning": self._agent_pid() is not None,
            "wireguard": bool(getattr(self, "wireguard", False)),
            "outgoing": f"udp://{target[0]}:{target[1]}" if target else "",
            "video": {
                "codec": self.clip.codec,
                "viewers": len(self.streamer.viewers) if self.streamer else 0,
                "frames": self.streamer.frames_sent if self.streamer else 0,
                "audioPackets": self.audio.sent if self.audio else 0,
                "secondFrames": self.second.frames_sent if self.second else 0,
                "loss": self.video_link.loss,
                "delayMs": self.video_link.delay_ms,
                "jitterMs": self.video_link.jitter_ms,
                "dropped": self.video_link.dropped,
                "profile": self.link_profile.describe(),
            },
            "control": {
                "framesIn": self.control.frames_in if self.control else 0,
                "loss": self.control_link.loss,
                "delayMs": self.control_link.delay_ms,
                "jitterMs": self.control_link.jitter_ms,
                "dropped": self.control_link.dropped,
            },
            "encoder": self.encoder.snapshot() if self.ours and self.encoder else None,
            "liveFps": self.encoder.live_fps() if self.ours and self.encoder else None,
            # The frames SigmaStar's /proc says are delivered (console `сенсор повільно N`).
            "deliveredFps": self.encoder.delivered()[0] if self.ours and self.encoder else None,
            # What the encoder really sends at (never under Waybeam's floor), and that floor.
            "runningKbps": self.encoder.running_kbps() if self.ours and self.encoder else None,
            "floorKbps": self.encoder.floor() if self.ours and self.encoder else None,
            "waybeamStarts": self.waybeam_starts,
            "night": self.night,
            "pip": self.pip.status() if self.ours and self.pip else None,
            "zone": self.zone.status() if self.ours and self.zone else None,
            "zoneLog": self.zone.log() if self.ours and self.zone else [],
            "fc": self.fc.state(),
            "betaflight": self.betaflight.state(),
            "crsf": self.crsf.state(),
            "scenarios": self.scenarios.describe(),
            "files": {
                p: rootfs.inside(self.root, p).exists()
                for p in ("/usr/bin/uhagent", "/usr/bin/uhguard", "/etc/init.d/S99uhguard", "/etc/init.d/S01uhforget")
            },
        }

    def _authorized_count(self) -> int:
        try:
            text = rootfs.inside(self.root, "/root/.ssh/authorized_keys").read_text(encoding="utf-8")
        except OSError:
            return 0
        return sum(1 for line in text.splitlines() if line.strip())

    # --- the file system and its mounts -------------------------------------------------------------
    def _mount(self, source, target: Path, *options):
        subprocess.run(["mount", *options, str(source), str(target)], check=True)
        self._mounts.append(target)

    def _write_cmdline(self):
        """The kernel command line the real camera's U-Boot gives (the layout sized): the station compares it with
        U-Boot's saved bootargs before a flash (camera_reflash.spell_out_layout). Written at every start, in place:
        the file stays bound over /proc/cmdline from one start to the next."""
        line = rootfs.inside(self.root, rootfs.CMDLINE_FILE)
        line.parent.mkdir(parents=True, exist_ok=True)
        line.write_text(rootfs.CMDLINE + (" uhprobe=ok" if self.copies.now["asked"] else "") + "\n", encoding="utf-8")
        return line

    def _mount_all(self):
        line = self._write_cmdline()
        if self._mounts:
            return
        dev = rootfs.inside(self.root, "/dev")
        for name in rootfs.DEVICES:
            (dev / name).touch()
            self._mount(f"/dev/{name}", dev / name, "--bind")
        port = rootfs.inside(self.root, rootfs.FC_PORT)
        port.touch()
        self._mount(self.fc.slave_path, port, "--bind")
        port = rootfs.inside(self.root, rootfs.MSP_PORT)
        port.touch()
        self._mount(self.betaflight.slave_path, port, "--bind")
        port = rootfs.inside(self.root, rootfs.CRSF_PORT)
        port.touch()
        self._mount(self.crsf.slave_path, port, "--bind")
        self._mount("proc", rootfs.inside(self.root, "/proc"), "-t", "proc")
        self._mount(line, rootfs.inside(self.root, "/proc/cmdline"), "--bind")

    def _unmount_camera_own(self):
        """What the camera mounted itself (a tmpfs in RAM): gone with the power, as on the camera."""
        root = str(self.root.resolve())
        ours = {str(Path(target).resolve()) for target in self._mounts}
        with open("/proc/self/mounts", encoding="utf-8") as f:
            theirs = [line.split()[1] for line in f if line.split()[1].startswith(root + "/")]
        for target in sorted(set(theirs) - ours, key=len, reverse=True):
            subprocess.run(["umount", "-l", target], capture_output=True)

    def _unmount_all(self):
        for target in reversed(self._mounts):
            subprocess.run(["umount", "-l", str(target)], capture_output=True)
        self._mounts.clear()
        root = str(self.root.resolve())
        self._unmount_camera_own()
        with open("/proc/self/mounts", encoding="utf-8") as f:
            left = [line.split()[1] for line in f if line.split()[1].startswith(root + "/")]
        if left:
            raise RuntimeError(f"still mounted under the camera: {left}")

    def build(self, fresh=False):
        uboot = None
        if fresh and self.root.exists():
            try:  # U-Boot's settings are not on the overlay: a flash or a reset keeps them
                uboot = rootfs.inside(self.root, rootfs.UBOOT_ENV).read_text(encoding="utf-8")
            except OSError:
                uboot = None
            self._unmount_all()
            shutil.rmtree(self.root)
        if not rootfs.inside(self.root, "/bin/busybox").is_file():
            self.log("Будую файлову систему камери (як після прошивки)…")
            rootfs.build(self.root, self.mac, rootfs.busybox_path(self.state / "busybox"), self.firmware)
            if uboot is not None:
                rootfs.inside(self.root, rootfs.UBOOT_ENV).write_text(uboot, encoding="utf-8", newline="\n")
        else:
            rootfs.install_scripts(self.root, self.mac, self.firmware)  # the «firmware» part: this tool's version
        rootfs.check_not_standalone(self.root)
        self._place_copies()
        self._list_usb()
        if self.ours:  # uhwg (our firmware's own script) and its stand-ins: the rendezvous e2e (step 10g)
            self.wireguard = rootfs.install_wireguard(self.root, self.state / "busybox", self.log)
        self.store = majestic.Store(rootfs.inside(self.root, "/etc/majestic.yaml"))
        self.encoder = (
            waybeam.Encoder(
                rootfs.inside(self.root, waybeam.CONFIG),
                lambda: self.sensor_fps,
                floor_file=rootfs.inside(self.root, waybeam.FLOOR_FILE),
                seen_file=rootfs.inside(self.root, waybeam.SEEN_FILE),
                start_flag=rootfs.inside(self.root, waybeam.START_FLAG),
                mi_dir=rootfs.inside(self.root, waybeam.MI_DIR),
                uhfps_file=rootfs.inside(self.root, waybeam.UHFPS_FILE),
            )
            if self.ours
            else None
        )
        self.pip = (
            waybeam.Pip(rootfs.inside(self.root, waybeam.PIP_CONFIG), lambda: self.usb_camera, lambda: self.usb_load)
            if self.ours
            else None
        )
        self.zone = waybeam.Zone(rootfs.inside(self.root, waybeam.ZONE_CONFIG), self.pip) if self.ours else None
        self.picture = (
            waybeam.Picture(
                rootfs.inside(self.root, waybeam.PICTURE_CONFIG), rootfs.inside(self.root, waybeam.FLICKER_CONFIG)
            )
            if self.ours
            else None
        )

    # --- processes in the camera --------------------------------------------------------------------
    def _camera_pids(self) -> list[int]:
        root = str(self.root.resolve())
        out = []
        for entry in os.listdir("/proc"):
            if not entry.isdigit() or int(entry) == os.getpid():
                continue
            try:
                if os.readlink(f"/proc/{entry}/root") == root:
                    out.append(int(entry))
            except OSError:
                continue
        return out

    def _agent_pid(self):
        for pid in self._camera_pids():
            try:
                if Path(f"/proc/{pid}/comm").read_text().strip() == "uhagent":
                    return pid
            except OSError:
                continue
        return None

    def run(self, command: str, timeout=30) -> tuple[int, str]:
        """A command on the camera as the station would send it (for the console and the tests)."""
        process = sshd.run_in_camera(self, command)
        out, err = process.communicate(timeout=timeout)
        return process.returncode, (out + err).decode("utf-8", "replace")

    # --- power --------------------------------------------------------------------------------------
    def power_on(self):
        with self._lock:
            if self.powered:
                return
            try:
                self._boot()
            except BaseException:
                self.powered = True
                self.power_off()  # nothing half-started stays behind
                raise

    def _boot(self):
        self.build()
        self._mount_all()
        tmp = rootfs.inside(self.root, "/tmp")
        shutil.rmtree(tmp, ignore_errors=True)  # /tmp is in RAM on the camera
        tmp.mkdir(mode=0o1777, exist_ok=True)
        os.chmod(tmp, 0o1777)
        agent = rootfs.inside(self.root, rootfs.AGENT_PATH)
        if self.agent and self.agent.is_file():
            shutil.copy2(self.agent, agent)
            os.chmod(agent, 0o755)
        elif not agent.is_file():
            self.log("⚠ Немає x86-64 збірки агента (--agent): агент на камері не запуститься.")
        if self.ours and agent.is_file():  # our image has the agent in it
            shutil.copy2(agent, rootfs.inside(self.root, "/usr/bin/uhagent"))
            os.chmod(rootfs.inside(self.root, "/usr/bin/uhagent"), 0o755)
        if self.boot_s:
            time.sleep(self.boot_s)
        # Boot: every /etc/init.d/S??* start in order, as OpenIPC's rcS (the station's S01uhforget first).
        code, out = self.run('for s in /etc/init.d/S??*; do [ -x "$s" ] && "$s" start; done; true', timeout=60)
        if out.strip():
            self.log(out.strip())
        self.store.reload()
        if self.encoder:
            self.encoder.reload()
        key = sshd.host_key(self.state / "ssh_host_rsa_key")
        self.streamer = rtsp.Streamer(self.clip, self.video_link, self._outgoing, self._send_settings)
        self.streamer.keys_on_request = self.keys_on_request
        self.streamer.start()
        if self.ours:  # our image 0.2.8+: the microphone's sound beside the video (a test tone)
            self.audio = rtsp.AudioStreamer(self.video_link, self._outgoing, self.encoder.audio_on)
            self.audio.start()
            # the USB camera's own stream (Uhiles 2.1.31+): its own socket, never the video's port
            self.second = rtsp.Streamer(
                self.clip, self.video_link, self._second_outgoing, payload_type=rtsp.THERMAL_PT, ssrc=rtsp.THERMAL_SSRC
            )
            self.second.start()
        self._servers = []
        if self.ours:
            # Our image: no web page, no RTSP; Waybeam's API on the camera itself only (our agent bridges it).
            self._servers.append(waybeam.serve(self, "127.0.0.1", 80))
            if self.zone is not None:
                self._servers.append(waybeam.ZoneUdp(self.zone))  # the agent's fast path (type 6)
        else:
            # Only the camera's own address (and loopback for majestic: our agent reads /metrics there).
            self._servers.append(majestic.serve(self, self.ip, 80))
            if self.ip != "127.0.0.1":
                self._servers.append(majestic.serve(self, "127.0.0.1", 80))
            self._servers.append(rtsp.serve(self, self.ip, 554))
        self._servers.append(sshd.SshServer(self, key, self.ip, 22))
        self.control = ControlPath(self.control_link, self.ip)
        self._open_ipv6(key)
        self.powered = True
        self.boots += 1
        self.booted_at = time.time()  # /metrics node_boot_time_seconds
        self._watch_stop.clear()
        threading.Thread(target=self._watch, name="camera-watch", daemon=True).start()
        threading.Thread(target=self._watch_password, name="camera-chpasswd", daemon=True).start()
        self._event("power", "on")

    def power_off(self):
        with self._lock:
            if not self.powered:
                return
            self.powered = False
            self._watch_stop.set()
            for server in self._servers:
                if hasattr(server, "shutdown"):
                    server.shutdown()
                    server.server_close()
                else:
                    server.close()
            self._servers = []
            if self.control:
                self.control.close()
                self.control = None
            if self.control6:
                self.control6.close()
                self.control6 = None
            if self.streamer:
                self.streamer.stop()
                self.streamer = None
            if self.audio:
                self.audio.stop()
                self.audio = None
            if self.second:
                self.second.stop()
                self.second = None
            for pid in self._camera_pids():
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            time.sleep(0.2)  # killed processes let go of their files first
            self._unmount_camera_own()
            self._event("power", "off")

    def set_ipv6(self, address: str) -> str:
        """Give the camera a public IPv6 address (on this computer's loopback), or take it away ('')."""
        if self.ip6:
            subprocess.run(["ip", "-6", "addr", "del", f"{self.ip6}/128", "dev", "lo"], capture_output=True)
        self.ip6 = ""
        if address:
            subprocess.run(["ip", "-6", "addr", "add", f"{address}/128", "dev", "lo"], capture_output=True)
            self.ip6 = address
        if self.powered:
            self._open_ipv6(sshd.host_key(self.state / "ssh_host_rsa_key"))
        return self.ip6

    def _open_ipv6(self, key):
        """SSH and the agent's port on the camera's IPv6 address (the old ones closed first)."""
        for server in [s for s in self._servers if getattr(s, "ipv6", False)]:
            server.close()
            self._servers.remove(server)
        if self.control6:
            self.control6.close()
            self.control6 = None
        if not self.ip6:
            return
        try:
            server = sshd.SshServer(self, key, self.ip6, 22)
            server.ipv6 = True
            self._servers.append(server)
            self.control6 = ControlPath(self.control_link, self.ip6)
        except OSError as error:
            self.log(f"IPv6 {self.ip6}: {error}")

    def reboot(self):
        self.power_off()
        time.sleep(0.5)
        self.power_on()

    def factory_reset(self, new_key=False, kind=firmware.OFFICIAL):
        """Back to the camera as flashed: no password (waits for its first setup), no station id, agent, guard or
        scripts; U-Boot's settings stay. The official firmware again unless ``kind`` says otherwise (a flash).
        new_key=True also gives it a new SSH key (as a full reflash does: the station then refuses it as unsafe)."""
        was_on = self.powered
        self.power_off()
        self._save_firmware(kind)
        self.build(fresh=True)
        if new_key:
            (self.state / "ssh_host_rsa_key").unlink(missing_ok=True)
        self._event("reset", "full" if new_key else "factory")
        if was_on:
            self.power_on()

    def flash(self, kind=firmware.OFFICIAL):
        """The station's network flash (sysupgrade with its files and -n): everything on the overlay is gone (the
        station's id, mark, password, agent, guard and scripts), a new SSH key; the MAC stays (U-Boot's ethaddr).
        ``kind``: the firmware the flashed package is (firmware.kind_of); the camera comes back with it."""
        self.flashes += 1
        self._event("flash", f"sysupgrade -n ({kind})")
        self.factory_reset(new_key=True, kind=kind)

    def update(self, kind=firmware.OFFICIAL):
        """sysupgrade with the package and without -n: the new firmware's own files (here its /etc/os-release), the
        overlay kept (the station's key, id, mark, network, scripts); the same SSH key; then it reboots."""
        self.flashes += 1
        self._event("flash", f"sysupgrade ({kind}, overlay kept)")
        was_on = self.powered
        self.power_off()
        self._save_firmware(kind)
        target = rootfs.inside(self.root, "/etc/os-release")
        target.unlink(missing_ok=True)
        target.write_text(rootfs.os_release(kind), encoding="utf-8", newline=chr(10))
        if was_on:
            self.power_on()

    def _flashed_kind(self, what: str) -> str:
        """The kind of the package sysupgrade was given («flash|update <archive>» from rootfs.SYSUPGRADE)."""
        path = what.split(" ", 1)[1].strip() if " " in what else ""
        if not path.startswith("/"):
            return firmware.OFFICIAL
        try:
            package = rootfs.inside(self.root, path).read_bytes()
        except OSError:
            return firmware.OFFICIAL
        self.copies.flashed(package)
        return firmware.kind_of(package)

    def close(self):
        self.power_off()
        self._unmount_all()

    def _watch_password(self):
        """chpasswd on the camera hands a new password over (rootfs.SET_LOGIN_SH): stored as a salted hash at once."""
        handed = rootfs.inside(self.root, rootfs.NEW_PASSWORD)
        while not self._watch_stop.wait(0.05):
            try:
                password = handed.read_text(encoding="utf-8")
            except OSError:
                continue
            if password:
                rootfs.set_password(self.root, password)
                self._event("password", "changed")
            handed.unlink(missing_ok=True)

    def _watch(self):
        """The camera's own power commands (reboot, poweroff) and majestic's reloads (killall -1 majestic); on our
        image Waybeam's starts (it takes /etc/waybeam.json again)."""
        flag = rootfs.inside(self.root, rootfs.POWER_FLAG)
        reload = rootfs.inside(self.root, rootfs.RELOAD_FLAG)
        started = rootfs.inside(self.root, waybeam.START_FLAG)
        seen = None
        seen_start = None
        while not self._watch_stop.wait(0.3):
            if self.encoder:
                self.encoder.publish_fps()
                try:
                    stamp = started.stat().st_mtime_ns
                except OSError:
                    stamp = None
                if stamp != seen_start:
                    seen_start = stamp
                    if stamp is not None:
                        self.encoder.reload()
                        self.request_idr()
                        self.waybeam_starts += 1
                        self._event("waybeam", "start")
            try:
                stamp = reload.stat().st_mtime_ns
            except OSError:
                stamp = None
            if stamp != seen:
                seen = stamp
                if stamp is not None:
                    self.store.reload()
                    self.request_idr()
                    self._event("majestic", "reload")
            if self.copies.judge():
                threading.Thread(target=self.reboot, daemon=True).start()
                return
            try:
                what = flag.read_text().strip()
            except OSError:
                continue
            flag.unlink(missing_ok=True)
            self.log(f"Камера сама: {what}")
            if self.copies.take(what):
                target = self.reboot
            elif what.split(" ", 1)[0] in ("flash", "update"):  # sysupgrade with a package (rootfs.SYSUPGRADE)
                kind = self._flashed_kind(what)
                self.log(f"Прошивка: {kind}")
                wipe = what.split(" ", 1)[0] == "flash"

                def target(kind=kind, wipe=wipe):
                    (self.flash if wipe else self.update)(kind)
            else:
                target = self.reboot if what == "reboot" else self.power_off
            threading.Thread(target=target, daemon=True).start()
            return
