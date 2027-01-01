"""«Хаос»: зв’язок має відновлюватись САМ (власник, 2026-12-11: після обриву, перезавантаження Starlink, втрати інтернету на
ПК, закриття станції — завжди, без жодного кліку).

A station without its window (chaos_station.py: the station's own ConnectionsRuntime, CameraAgent, FcLinkRuntime in
their own process) flies the virtual camera of ours (Uhiles, the flight controller on its UART, the controls over IP,
the drone armed and flying). Each scenario breaks something for real and measures how many seconds after the break
ends the three come back BY THEMSELVES, each with a limit:

* video — whole pictures reach the player (the flight's RtpRelay hands them on);
* telemetry — the flight controller's data come through the camera (fc_link.alive);
* control — the station's controls are on and answered (agent.link) AND the flight controller gets new frames
  (counted on the camera).

    sudo python -m virtual_camera.chaos --host <camera>     (the virtual camera runs; root for the address scenario)

A scenario that fails for a known reason another piece of work is fixing is listed in EXPECTED with that reason: it is
still run and reported («✗ очікувано: …»), never skipped; when it passes the report says to take it out of EXPECTED.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .e2e import Admin

TOOLS = Path(__file__).resolve().parents[1]
APP = TOOLS.parent / "src" / "app"
DEVICE_ID = "vcam01"
PICTURE_FRESH_S = 1.0
LAN_A, LAN_B = "10.231.0.1", "10.231.0.2"  # the PC's address before / after it «moved» (on lo; a test range)

# key → why it fails now (owner's rule: never skipped silently). Kept in step with the shared note chaos-findings.md.
# Known failures: reported «✗ очікувано», never skipped; a pass then says «ТЕПЕР ПРОХОДИТЬ».
EXPECTED: dict[str, str] = {}


@dataclass
class Result:
    key: str
    title: str
    limit_s: float
    back: dict = field(default_factory=dict)  # part → seconds after the break ended (None: never within the wait)
    during: dict = field(default_factory=dict)  # share of the time each part was up while it lasted
    broken: str = ""  # a safety rule broken (the failsafe cut short): fails whatever the times
    must_hold: bool = False  # a scenario nothing should drop in (no internet on a LAN flight): during ≥ 90 % each
    note: str = ""
    ok: bool = False

    def line(self) -> str:
        parts = []
        for part, name in (("video", "відео"), ("fc", "телеметрія"), ("control", "керування")):
            if part in self.back:
                value = self.back[part]
                parts.append(f"{name} {'—' if value is None else f'{value:.1f} с'}")
        return f"{self.title}: " + ", ".join(parts) + (f" (ліміт {self.limit_s:g} с)" if self.back else "")


class Station:
    """The station's process: started, killed (SIGKILL = a crash), started again; its status file read."""

    def __init__(self, host, folder: Path):
        self.host = host
        self.folder = folder
        self.state = folder / "station"
        self.status_path = folder / "status.json"
        self.net_path = folder / "net.json"
        self.log_path = folder / "station.log"
        self.proc = None
        self.starts = 0

    def set_net(self, **values):
        net = self.net()
        net.update(values)
        tmp = self.net_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(net), encoding="utf-8")
        os.replace(tmp, self.net_path)

    def net(self) -> dict:
        try:
            return json.loads(self.net_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def start(self, home=False):
        self.status_path.unlink(missing_ok=True)
        log = open(self.log_path, "a", encoding="utf-8")
        log.write(f"\n=== start {self.starts + 1} {'home' if home else 'flight'} {time.strftime('%H:%M:%S')} ===\n")
        log.flush()
        env = dict(os.environ, PYTHONPATH=str(TOOLS), QT_QPA_PLATFORM="offscreen", PYTHONUNBUFFERED="1")
        cmd = [sys.executable, "-m", "virtual_camera.chaos_station", "--host", self.host, "--state", str(self.state)]
        cmd += ["--status", str(self.status_path), "--net", str(self.net_path)] + (["--home"] if home else [])
        self.proc = subprocess.Popen(cmd, cwd=TOOLS, env=env, stdout=log, stderr=subprocess.STDOUT)
        self.starts += 1

    def kill(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGKILL)
            self.proc.wait(10)
        self.proc = None
        self.status_path.unlink(missing_ok=True)

    def status(self) -> dict:
        try:
            st = json.loads(self.status_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return st if time.time() - st.get("at", 0) < 2.0 else {}  # a stale file = the station is not running

    def tail(self, lines=25) -> str:
        try:
            return "\n".join(self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
        except OSError:
            return ""


class Watch:
    """Video / telemetry / control, looked at every 0.25 s in a thread of its own the whole run (the station's status and
    the frames the camera's flight controller got), so a break that ends before anyone looks (a camera reboot in under a
    second) is still seen: each scenario reads the timeline from its own start."""

    EVERY_S = 0.25
    PARTS = ("video", "fc", "control")

    def __init__(self, admin: Admin, station: Station):
        self.admin, self.station = admin, station
        self._frames = None  # frames the FC had at the previous look
        self._growing_at = 0.0
        self._lock = threading.Lock()
        self.timeline: list[tuple[float, dict]] = []
        self._stop = threading.Event()
        threading.Thread(target=self._run, name="chaos-watch", daemon=True).start()

    def close(self):
        self._stop.set()

    def _run(self):
        while not self._stop.wait(self.EVERY_S):
            try:
                now = self._look()
            except Exception:  # noqa: BLE001 - a look that failed is a look with nothing up
                now = {p: False for p in self.PARTS} | {"flownAt": None, "camFrames": None}
            with self._lock:
                self.timeline.append((time.monotonic(), now))
                del self.timeline[:-20000]

    def _look(self) -> dict:
        st = self.station.status()
        try:
            fc = self.admin.state().get("fc") or {}
        except OSError:
            fc = {}
        frames, now = fc.get("frames"), time.monotonic()
        if frames is not None and self._frames is not None and frames > self._frames:
            self._growing_at = now
        self._frames = frames
        control = st.get("control") or {}
        return {
            "flownAt": st.get("flownAt"),  # when that camera's flight screen opened (time.monotonic)
            "camFrames": frames,  # control frames the camera's flight controller got so far
            "video": bool(st) and time.time() - st.get("pictureAt", 0) <= PICTURE_FRESH_S,
            "fc": bool(st.get("fcAlive")),
            "control": bool(
                st.get("controlOn")
                and control.get("answering")
                and control.get("state") == "active"
                and now - self._growing_at <= 1.0
            ),
        }

    def _since(self, t0) -> list[tuple[float, dict]]:
        with self._lock:
            return [(t, parts) for t, parts in self.timeline if t >= t0]

    def parts(self) -> dict:
        with self._lock:
            return dict(self.timeline[-1][1]) if self.timeline else {p: False for p in self.PARTS}

    def until_back(self, wait_s: float, parts=PARTS) -> dict:
        """Seconds until each part is up (from now); None for one not up within wait_s."""
        start = time.monotonic()
        back: dict = {p: None for p in parts}
        while time.monotonic() - start < wait_s and any(v is None for v in back.values()):
            for t, now in self._since(start):
                for part in parts:
                    if back[part] is None and now[part]:
                        back[part] = round(t - start, 1)
            time.sleep(self.EVERY_S)
        return back

    def recovered(self, t0: float, t1: float, wait_s: float, parts=PARTS) -> dict:
        """The break began at t0 and ended at t1: per part, seconds after t1 it was up for good (0 when it never went or
        was back before t1; None: still not up wait_s after t1). Waits until every part has been up 2 s on end."""
        steady = 2.0
        while time.monotonic() < t1 + wait_s:
            looks = self._since(max(t1, time.monotonic() - steady))
            if time.monotonic() - t1 >= steady and looks and all(all(now[p] for p in parts) for _, now in looks):
                break
            time.sleep(self.EVERY_S)
        looks = self._since(t0)
        back = {}
        for part in parts:
            down = [t for t, now in looks if not now[part]]
            if looks and not looks[-1][1][part]:
                back[part] = None
            else:
                back[part] = round(max(0.0, down[-1] + self.EVERY_S - t1), 1) if down else 0.0
        return back

    def hold(self, seconds: float, parts=PARTS) -> dict:
        """Share of the looks (0…1) each part was up during ``seconds``."""
        start = time.monotonic()
        time.sleep(seconds)
        looks = self._since(start)
        return {p: round(sum(bool(now[p]) for _, now in looks) / max(1, len(looks)), 2) for p in parts}


def _root(*args):
    """A command as root (the PC's address scenario adds / removes an address on lo)."""
    prefix = [] if os.geteuid() == 0 else ["sudo", "-n"]
    return subprocess.run(prefix + list(args), capture_output=True, text=True)


def passes(result: Result) -> bool:
    if result.broken:
        return False
    back = result.back
    ok = bool(back) and all(v is not None and v <= result.limit_s for v in back.values())
    return ok and (not result.must_hold or all(v >= 0.9 for v in result.during.values()))


def judge(result: Result, log) -> Result:
    result.ok = passes(result)
    why = EXPECTED.get(result.key, "")
    mark = "✓" if result.ok else ("✗ очікувано" if why else "✗")
    text = f"  {mark} {result.line()}"
    if result.during:
        text += " · під час: " + ", ".join(f"{k} {round(v * 100)} %" for k, v in result.during.items())
    if result.note:
        text += f" · {result.note}"
    if result.broken:
        text += f" · ⚠ {result.broken}"
    if why and not result.ok:
        text += f" — {why}"
    if why and result.ok:
        text += " — ТЕПЕР ПРОХОДИТЬ: приберіть зі списку EXPECTED (chaos.py)"
    log(text)
    return result


# --- setting the camera up as ours, the station flying it -----------------------------------------------------------
def setup(admin: Admin, station: Station, watch: Watch, log) -> str:
    """Our firmware with this station's key, only the MAVLink flight controller (the quiet Betaflight unplugged: no
    MSP to tell its arm state), the station flying: '' or why not."""
    sys.path.insert(0, str(APP))
    import station_ssh_key

    from .chaos_station import FileVault

    station.state.mkdir(parents=True, exist_ok=True)
    key = station_ssh_key.StationSshKey(FileVault(station.state / "vault.json"))
    keys = station_ssh_key.env_keys([key.public_line()])
    for line in (
        "сценарій усі вимк",
        "відео втрати 0 затримка 0 тремтіння 0",
        "керування втрати 0 затримка 0 тремтіння 0",
        "обрив вимк",
        "скинути",
        "betaflight вимк",
        "crsf вимк",
        "польотник швидкість 115200",
        f"команда fw_setenv uh_keys '{keys}' && fw_setenv uh_id '{DEVICE_ID}'",
        "прошити наша",
    ):
        admin.cmd(line)
    st = admin.state()
    if st.get("firmware") != "uhyliant" or not st.get("powered") or st.get("authorizedKeys") != 1:
        return f"камера не стала нашою: {st.get('firmware')}, ключів {st.get('authorizedKeys')}"
    station.set_net(lan="", internet=True)
    station.start()
    back = watch.until_back(150)
    if any(v is None for v in back.values()):
        return f"станція не полетіла: {back}; {station.status()}\n{station.tail()}"
    log(f"  ✓ станція летить: відео {back['video']} с, телеметрія {back['fc']} с, керування {back['control']} с")
    admin.cmd("сценарій flight")
    end = time.monotonic() + 20
    while time.monotonic() < end and station.status().get("armed") is not True:
        time.sleep(0.5)
    if station.status().get("armed") is not True:
        return "дрон не заармився (сценарій «Політ»)"
    back = watch.until_back(10)
    if any(v is None for v in back.values()):
        return f"після арму щось зникло: {back}"
    log("  ✓ дрон заармлено, летить")
    return ""


def settle(watch: Watch, station: Station, log, wait=60) -> bool:
    """Back to a flying station before the next scenario (whatever the last one left)."""
    if not station.status():
        station.kill()
        station.start()
    back = watch.until_back(wait)
    if all(v is not None for v in back.values()):
        return True
    log(f"  ⚠ перед наступним сценарієм станція не відновилась ({back}): запускаю її знову")
    station.kill()
    station.start()
    back = watch.until_back(wait)
    return all(v is not None for v in back.values())


# --- the scenarios -----------------------------------------------------------------------------------------------
def frames_before_flight(looks, t0, t1):
    """The station crashed at t0 and was opened again at t1: (control frames the camera's flight controller got from the
    crash until the flight screen, when that screen opened or None). The moment is the station's own, not the look that
    first saw it: the station is busy opening the flight and says so late (CI 2026-12-31: 3 frames sent after the screen
    opened were taken for a failsafe cut short). A look's frames were read before its time, so none is counted wrongly."""
    flown_at = next((now["flownAt"] for t, now in looks if t >= t1 and now.get("flownAt")), None)
    frames = [
        now["camFrames"]
        for t, now in looks
        if t >= t0 + 1.5 and now.get("camFrames") is not None and (flown_at is None or t < flown_at)
    ]
    return (max(frames) - frames[0] if frames else 0), flown_at


def station_crash(t, key, title, down_s, home, limit_s):
    """(a) The station's process killed in flight (a crash or closed), opened again by the pilot after ``down_s`` (owner
    2026-12-11: no automatic restart): it starts as the real station does, on the home screen (home=True). The drone
    is armed, so the station opens that camera's flight screen by itself (owner «А»): video, telemetry and control come
    back with no click, and the drone stays in its failsafe until that screen is shown."""
    t0 = time.monotonic()
    t.station.kill()
    time.sleep(down_s)
    t1 = time.monotonic()
    t.station.start(home=home)
    result = Result(key, title, limit_s, back=t.watch.recovered(t0, t1, limit_s + 20))
    # Owner 2026-12-11: «головне, щоб failsafe продовжився, поки я не зайду в польотний екран» — from the crash until the
    # flight screen is shown again the drone gets NO control frame (the camera's flight controller counts them).
    # On the station: frames it sent before its flight screen. And on the camera: its flight controller's count must not
    # grow until that screen opened.
    looks = t.watch._since(t0)
    got, flown_at = frames_before_flight(looks, t0, t1)
    sent = t.station.status().get("sentBeforeFlight")
    if sent:
        result.broken = f"станція надіслала {sent} кадрів керування до польотного екрана (failsafe перервано)"
    elif got > 0:
        result.broken = f"до польотного екрана дрон отримав {got} кадрів керування (failsafe перервано)"
    elif flown_at is not None:
        result.note = f"failsafe тривав до польотного екрана (через {round(flown_at - t1, 1)} с після відкриття)"
        said = next((at for at, now in looks if now.get("flownAt") == flown_at), flown_at)
        result.note += f"; станція сказала про нього через {said - flown_at:.2f} с"
    return result


def link_cut(t, key, title, down_s, limit_s):
    """(b) The radio link gone both ways (video, control and its answers, SSH), then back."""
    t0 = time.monotonic()
    t.admin.cmd("обрив увімк")
    time.sleep(down_s)
    t.admin.cmd("обрив вимк")
    return Result(key, title, limit_s, back=t.watch.recovered(t0, time.monotonic(), limit_s + 20))


def pc_moved(t, key, title, limit_s):
    """(c) The PC's address changes (a Starlink reboot, another network): the old one is gone, the camera must send to
    the new one. The PC flies on LAN_A from a fresh start, then moves to LAN_B."""
    for address in (LAN_A, LAN_B):
        _root("ip", "addr", "del", f"{address}/32", "dev", "lo")
    added = _root("ip", "addr", "add", f"{LAN_A}/32", "dev", "lo")
    if added.returncode != 0:
        return Result(key, title, limit_s, note=f"не вдалося додати адресу ПК (потрібен root): {added.stderr.strip()}")
    t.station.set_net(lan=LAN_A)
    time.sleep(1.5)  # the station sees its address (watch_net 0.5 s) and points the camera there
    if not settle(t.watch, t.station, t.log, 30) or LAN_A not in str(t.station.status().get("videoTarget")):
        return Result(
            key, title, limit_s, note=f"станція не перейшла на {LAN_A}: {t.station.status().get('videoTarget')}"
        )
    t0 = time.monotonic()
    _root("ip", "addr", "add", f"{LAN_B}/32", "dev", "lo")
    _root("ip", "addr", "del", f"{LAN_A}/32", "dev", "lo")
    t.station.set_net(lan=LAN_B)
    result = Result(key, title, limit_s, back=t.watch.recovered(t0, time.monotonic(), limit_s + 20))
    result.note = str(t.station.status().get("videoTarget", ""))
    t.station.set_net(lan="")
    _root("ip", "addr", "del", f"{LAN_B}/32", "dev", "lo")
    return result


def no_internet(t, key, title, down_s):
    """(d) The PC loses the internet (a LAN flight must not notice), then it is back."""
    t0 = time.monotonic()
    t.station.set_net(internet=False)
    during = t.watch.hold(down_s)
    t.station.set_net(internet=True)
    result = Result(key, title, 3.0, back=t.watch.recovered(t0, time.monotonic(), 10))
    result.during, result.must_hold = during, True
    return result


def wireguard_path(t, key, title, down_s, limit_s):
    """(d) The WireGuard path (the cable under the tunnel) drops and comes back: the tunnel carries the video again by
    itself (the kernel's WireGuard, the camera's 1-s keepalive). Real tunnel in a network namespace (wg_video.Bench)."""
    from . import wg_video

    why = wg_video.available()
    if why:
        return Result(key, title, limit_s, note=f"не перевірено тут: {why}")
    with wg_video.Bench() as bench:
        if not bench.handshake():
            return Result(key, title, limit_s, note="тунель не піднявся")
        got = tunnel_outage(bench, down_s, limit_s + 10)
    result = Result(key, title, limit_s, back={"video": got["back"]})
    result.note = f"до обриву пакетів {got['before']}, після {got['after']}"
    return result


def tunnel_outage(bench, down_s, wait_s) -> dict:
    """The camera's video through the tunnel; the cable down ``down_s`` s, then up: seconds to the first packet back."""
    from . import wg_video

    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((wg_video.TUNNEL_PC, 0))
    receiver.settimeout(0.1)
    port = receiver.getsockname()[1]
    seen = {"before": 0, "after": 0, "back": None, "upAt": None}
    stop = threading.Event()

    def receive():
        while not stop.is_set():
            try:
                data, _ = receiver.recvfrom(65536)
            except OSError:
                continue
            if seen["upAt"] is None:
                seen["before"] += 1
            else:
                seen["after"] += 1
                if seen["back"] is None:
                    seen["back"] = round(time.monotonic() - seen["upAt"], 1)

    reader = threading.Thread(target=receive, daemon=True)
    reader.start()
    to = f"{wg_video.TUNNEL_PC}:{port}"
    seconds = 2 + down_s + wait_s
    sender = subprocess.Popen(
        ["sudo", "-n", "ip", "netns", "exec", wg_video.NS, "env", f"PYTHONPATH={TOOLS}", sys.executable, "-m",
         "virtual_camera.wg_video", "send", "--first", to, "--then", to, "--after", "0", "--seconds", str(seconds),
         "--connected", "0", "--payload", "1360"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        time.sleep(2)
        wg_video._sudo("ip", "link", "set", wg_video.CABLE_PC, "down")
        time.sleep(down_s)
        seen["upAt"] = time.monotonic()
        wg_video._sudo("ip", "link", "set", wg_video.CABLE_PC, "up")
        end = time.monotonic() + wait_s
        while seen["back"] is None and time.monotonic() < end:
            time.sleep(0.2)
    finally:
        stop.set()
        sender.kill()
        reader.join(2)
        receiver.close()
    return seen


def camera_reboot(t, key, title, limit_s):
    """(e) The camera restarts in flight (its power, its watchdog): it forgets the station's address (S01uhforget), its
    agent is gone; the drone stays armed (the flight controller is not the camera)."""
    t0 = time.monotonic()
    t.admin.cmd("перезавантажити")
    return Result(key, title, limit_s, back=t.watch.recovered(t0, time.monotonic(), limit_s + 30))


def loss_burst(t, key, title, pct, burst_s, limit_s):
    """(f) A burst of packet loss on video and control both ways, then clean again."""
    t0 = time.monotonic()
    t.admin.cmd(f"відео втрати {pct}")
    t.admin.cmd(f"керування втрати {pct}")
    during = t.watch.hold(burst_s)
    t.admin.cmd("відео втрати 0")
    t.admin.cmd("керування втрати 0")
    result = Result(key, title, limit_s, back=t.watch.recovered(t0, time.monotonic(), limit_s + 15))
    result.during = during
    return result


class Chaos:
    def __init__(self, host, log=print):
        self.host, self.log = host, log
        self.admin = Admin(host)
        self.folder = Path(tempfile.mkdtemp(prefix="uh-chaos-"))
        self.station = Station(host, self.folder)
        self.watch = Watch(self.admin, self.station)
        self.results: list[Result] = []


PLAN = (
    ("a1", "станцію закрили (впала) в польоті, пілот відкрив її знову через 20 с",
     lambda t: station_crash(t, "a1", "станцію відкрили знову через 20 с", 20, True, 15)),
    ("a2", "станцію відкрили знову через 200 с (довше за сторож камери, 180 с)",
     lambda t: station_crash(t, "a2", "станцію відкрили знову через 200 с", 200, True, 15)),
    ("a3", "станцію відкрили знову через 20 с і пілот одразу натиснув «Почати політ»",
     lambda t: station_crash(t, "a3", "відкрили й «Почати політ»", 20, False, 15)),
    # Starlink handovers (owner's dish 2026-12-11: 0.2–1.1 s, proposal 6): the picture back within 2 s of the gap.
    ("b0a", "перемикання супутника: обрив 0,5 с", lambda t: link_cut(t, "b0a", "обрив 0,5 с", 0.5, 2)),
    ("b0b", "перемикання супутника: обрив 1 с", lambda t: link_cut(t, "b0b", "обрив 1 с", 1.0, 2)),
    ("b1", "обрив зв’язку 10 с в обидва боки", lambda t: link_cut(t, "b1", "обрив 10 с", 10, 5)),
    ("b2", "обрив зв’язку 120 с в обидва боки", lambda t: link_cut(t, "b2", "обрив 120 с", 120, 10)),
    ("c", "ПК змінив адресу (перезавантаження Starlink / інша мережа)",
     lambda t: pc_moved(t, "c", "нова адреса ПК", 10)),
    ("d1", "ПК втратив інтернет на 30 с (політ у локальній мережі)",
     lambda t: no_internet(t, "d1", "без інтернету 30 с", 30)),
    ("d2", "шлях WireGuard зник на 10 с і повернувся",
     lambda t: wireguard_path(t, "d2", "WireGuard обрив 10 с", 10, 5)),
    ("e", "камера перезавантажилась у польоті", lambda t: camera_reboot(t, "e", "перезапуск камери", 30)),
    ("f1", "втрати 20 % на 30 с", lambda t: loss_burst(t, "f1", "втрати 20 % 30 с", 20, 30, 5)),
    ("f2", "втрати 50 % на 30 с", lambda t: loss_burst(t, "f2", "втрати 50 % 30 с", 50, 30, 5)),
)  # fmt: skip


def run(host, log=print, only=None) -> tuple[bool, list[Result]]:
    """Every scenario (or ``only``: their keys); (no unexpected failure, results)."""
    t = Chaos(host, log)
    log(f"Хаос: станція без вікна проти віртуальної камери {host} (файли: {t.folder})")
    try:
        why = setup(t.admin, t.station, t.watch, log)
        if why:
            log(f"  ✗ підготовка: {why}")
            return False, []
        for key, title, scenario in PLAN:
            if only and key not in only:
                continue
            log(f"{key}. {title}")
            if key not in ("d2",) and not settle(t.watch, t.station, log):
                result = Result(key, title, 0, note="станцію не вдалося повернути в політ перед сценарієм")
            else:
                try:
                    result = scenario(t)
                except Exception as error:  # noqa: BLE001 - one broken scenario never hides the others
                    result = Result(key, title, 0, note=f"{type(error).__name__}: {error}")
            if not passes(result):
                result.note = (result.note + " " if result.note else "") + _why(t)
            t.results.append(judge(result, log))
    finally:
        t.watch.close()
        t.station.kill()
        for line in ("сценарій усі вимк", "обрив вимк", "відео втрати 0", "керування втрати 0", "betaflight увімк"):
            try:
                t.admin.cmd(line)
            except OSError:
                pass
    failed = [r for r in t.results if not r.ok and r.key not in EXPECTED]
    log("\nЧаси відновлення:")
    for r in t.results:
        log(f"  {'✓' if r.ok else '✗'} {r.line()}")
    log(f"Пройдено {sum(r.ok for r in t.results)} з {len(t.results)}, неочікуваних збоїв: {len(failed)}")
    if failed:
        log(f"Журнал станції ({t.station.log_path}):\n{t.station.tail(60)}")
    return not failed, t.results


def _why(t) -> str:
    """What the station said when a part did not come back (its agent's line, where the video goes)."""
    st = t.station.status()
    if not st:
        return "[станція не працює]"
    return "[" + "; ".join(
        str(x)
        for x in (st.get("agentState", {}).get("text") if isinstance(st.get("agentState"), dict) else st.get("agentState"),
                  st.get("agentMessage"), st.get("videoTarget"), f"armed={st.get('armed')}")
        if x
    ) + "]"  # fmt: skip


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Хаос: чи відновлюється зв’язок сам (віртуальна камера)")
    parser.add_argument("--host", required=True)
    parser.add_argument("--only", nargs="*", help="лише ці сценарії (a1 a2 … f2)")
    parser.add_argument("--json", help="куди записати результати (JSON)")
    args = parser.parse_args(argv)
    ok, results = run(args.host, only=set(args.only or []) or None)
    if args.json:
        Path(args.json).write_text(
            json.dumps([r.__dict__ for r in results], ensure_ascii=False, indent=1), encoding="utf-8"
        )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
