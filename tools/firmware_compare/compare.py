"""Our camera firmware against the official OpenIPC one, measured the same way (docs/OWN_FIRMWARE_PLAN_UA.md, «Вибір
прошивки й інструмент порівняння»). A developer tool: never packaged with the station.

    python tools/firmware_compare/compare.py measure --host 192.168.1.10 --kind official --label офіційна --out a.json
    python tools/firmware_compare/compare.py measure --host 192.168.1.11 --kind uhyliant \\
        --label наша --out b.json [--latency-ms 82] [--reboot] [--tunnel 10.147.17.5]
    python tools/firmware_compare/compare.py report a.json b.json --out порівняння.html

«measure» on one camera: the camera pushes its video to this PC for --seconds (its own setting saved first and put
back after), key frames are asked for twice; at the same time the camera's CPU, load, memory and temperature every
2 s. From the recording: bitrate steadiness, jitter, loss, frames, key-frame interval, how fast an asked key frame
comes; then the same recording decoded clean and with 1 % / 5 % of its packets dropped (the same pattern for every
camera) — how much a lost packet spoils the picture (VMAF when ffmpeg has libvmaf, else PSNR). --reboot: seconds to
SSH and to a running encoder. --tunnel: the delay through ZeroTier / WireGuard against the LAN, and the tunnel's CPU.
The glass-to-glass delay comes from tools/test_day/clock.html (a photo of both screens): --latency-ms.

Passwords: the camera's (official firmware) the way the test-day kit finds them (UH_TEST_CAMERA_PASSWORD or the
station's Credential Manager), never on the command line; our firmware: the station's own key from Credential Manager
(station/ssh-key, in memory only), or an SSH key file (--key). Nothing secret is written into the result.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import math
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (HERE.parent, ROOT / "src" / "app"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from firmware_compare import rtp_stats  # noqa: E402

KINDS = ("official", "uhyliant")
LOSSES = (1.0, 5.0)
SAMPLE = (
    "head -1 /proc/stat; cat /proc/loadavg; grep -E '^(MemTotal|MemAvailable):' /proc/meminfo;"
    " (ipcinfo --temp 2>/dev/null || cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null) | head -1;"
    " for n in majestic waybeam zerotier-one; do p=$(pidof $n | cut -d' ' -f1);"
    " [ -n \"$p\" ] && echo \"proc $n $(cut -d' ' -f14,15 /proc/$p/stat)\"; done; true"
)
OFFICIAL_CONFIG = "/etc/majestic.yaml"
OWN_CONFIG = "/etc/waybeam.json"
SAVED = "/tmp/uh-compare.saved"
_HOST = re.compile(r"[A-Za-z0-9.:-]+")


# --- camera ----------------------------------------------------------------------------------------------------------
class KeyShell:
    """SSH with a key file (our firmware has no password login)."""

    def __init__(self, host, key_path=None, port=22, pkey=None):
        import paramiko

        from test_day import camera

        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(camera._session_only_policy(paramiko))
        login = {"pkey": pkey} if pkey is not None else {"key_filename": str(key_path)}
        self.client.connect(
            host,
            port=port,
            username="root",
            timeout=8,
            allow_agent=False,
            look_for_keys=False,
            **login,
        )

    def run(self, command, timeout=15):
        _i, out, err = self.client.exec_command(command, timeout=timeout)
        text = out.read().decode("utf-8", "replace") + err.read().decode("utf-8", "replace")
        return out.channel.recv_exit_status(), text.strip()

    def close(self):
        self.client.close()


def station_key(vault=None):
    """The station's own SSH key (Credential Manager station/ssh-key, the one our firmware was flashed with), from
    memory only; None when this PC has no station key. Never makes a new one: a new key would open no camera."""
    try:
        import station_ssh_key

        if vault is None:
            from windows_secret_store import WindowsCredentialSecretStore

            vault = WindowsCredentialSecretStore()
        if not getattr(vault, "available", False) or not vault.get(station_ssh_key.KEY_NAME):
            return None
        return station_ssh_key.StationSshKey(vault).login().pkey
    except Exception:  # noqa: BLE001 - no store, no key
        return None


def connect(host, kind, key=None):
    """(session, password or ''). Raises RuntimeError with a plain reason."""
    if kind == "uhyliant":
        pkey = None if key else station_key()
        if not key and pkey is None:
            raise RuntimeError("Наша прошивка: немає ключа станції на цьому ПК — потрібен --key (вхід лише ключем)")
        try:
            return KeyShell(host, key, pkey=pkey), ""
        except Exception as error:  # noqa: BLE001
            raise RuntimeError(f"Не вдалося увійти ключем: {type(error).__name__}") from error
    from test_day import camera

    record, known_hosts = {}, None
    try:
        folder = camera.station_data()
        record = camera.saved_camera(folder / "station.db", host)
        known_hosts = folder / "camera_known_hosts"
    except Exception:  # noqa: BLE001 - no station on this PC
        pass
    candidates = camera.logins(record.get("id", ""))
    if not camera.known_key(known_hosts, host):
        # The station's own passwords only to a camera whose key it knows; a password given for this run is the
        # person's choice (UH_TEST_CAMERA_PASSWORD).
        candidates = [c for c in candidates if c[0] in ("given", "factory")]
    session, _kind, password, state = camera.connect(host, candidates, known_hosts)
    if session is None:
        raise RuntimeError(f"Не вдалося увійти на камеру: {state}")
    return session, password


def push_command(kind, target):
    """Camera command: save its own video setting, then push to ``target`` (udp://ip:port) only."""
    if kind == "official":
        import camera_outgoing

        return f"cp {OFFICIAL_CONFIG} {SAVED} && {camera_outgoing.set_command(target)} && {camera_outgoing.RELOAD}"
    if not re.fullmatch(r"udp://[0-9.]+:\d{4,5}", target):
        raise ValueError("target-invalid")
    return (
        f"cp {OWN_CONFIG} {SAVED} && json_cli -s .outgoing.server '{target}' -i {OWN_CONFIG}"
        f" && json_cli -s .outgoing.enabled true -i {OWN_CONFIG} && {_restart_waybeam()}"
    )


def restore_command(kind):
    if kind == "official":
        import camera_outgoing

        return f"[ -f {SAVED} ] && cat {SAVED} > {OFFICIAL_CONFIG} && rm -f {SAVED}; {camera_outgoing.RELOAD}"
    return f"[ -f {SAVED} ] && cat {SAVED} > {OWN_CONFIG} && rm -f {SAVED}; {_restart_waybeam()}"


def _restart_waybeam():
    return "for s in /etc/init.d/S*waybeam*; do [ -x \"$s\" ] && \"$s\" restart >/dev/null 2>&1; done; true"


def parse_sample(text: str) -> dict:
    """One sample of the camera: cpu jiffies, load, memory, temperature, per-process jiffies."""
    out = {"procs": {}}
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "cpu" and len(parts) >= 5:
            values = [int(v) for v in parts[1:] if v.isdigit()]
            out["total"] = sum(values)
            out["idle"] = values[3] + (values[4] if len(values) > 4 else 0)
        elif len(parts) >= 3 and re.fullmatch(r"\d+\.\d+", parts[0]) and "load" not in out:
            out["load"] = float(parts[0])
        elif parts[0] == "MemTotal:":
            out["memTotal"] = int(parts[1])
        elif parts[0] == "MemAvailable:":
            out["memAvail"] = int(parts[1])
        elif parts[0] == "proc" and len(parts) == 4:
            out["procs"][parts[1]] = int(parts[2]) + int(parts[3])
        else:
            match = re.search(r"(-?\d+(?:\.\d+)?)", line)
            if match and "temp" not in out and "total" in out and "memAvail" in out:
                value = float(match.group(1))
                out["temp"] = value / 1000 if value > 1000 else value
    return out


def camera_load(samples: list) -> dict:
    """CPU % (whole chip and per process), load, free memory, temperature over the samples."""
    good = [s for s in samples if "total" in s]
    out = {}
    if len(good) >= 2:
        first, last = good[0], good[-1]
        total = last["total"] - first["total"]
        if total > 0:
            out["cpuPct"] = round(100 * (1 - (last["idle"] - first["idle"]) / total), 1)
            for name in last["procs"]:
                if name in first["procs"]:
                    out[f"cpu_{name}"] = round(100 * (last["procs"][name] - first["procs"][name]) / total, 1)
    loads = [s["load"] for s in samples if "load" in s]
    if loads:
        out["load"] = round(statistics.fmean(loads), 2)
    mem = [s for s in samples if "memAvail" in s and "memTotal" in s]
    if mem:
        out["memFreeMb"] = round(min(s["memAvail"] for s in mem) / 1024, 1)
        out["memTotalMb"] = round(mem[0]["memTotal"] / 1024, 1)
    temps = [s["temp"] for s in samples if "temp" in s]
    if temps:
        out["tempMaxC"] = round(max(temps), 1)
    return out


def ask_key_frame(host, kind, session, password):
    """Asks the camera for a key frame; returns the time it was asked (time.monotonic())."""
    asked = time.monotonic()
    if kind == "official":
        request = urllib.request.Request(f"http://{host}/request/idr")
        if password:
            token = base64.b64encode(f"root:{password}".encode()).decode()
            request.add_header("Authorization", "Basic " + token)
        try:
            urllib.request.urlopen(request, timeout=3).read()
        except Exception:  # noqa: BLE001 - noted by the missing answer
            pass
    else:
        session.run("wget -q -O- http://127.0.0.1/request/idr >/dev/null 2>&1; true")
    return asked


# --- receiving -------------------------------------------------------------------------------------------------------
def local_address(host) -> str:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect((host, 9))
        return probe.getsockname()[0]
    finally:
        probe.close()


def receive(port, seconds, stop=None) -> list:
    """(arrival, packet) for ``seconds`` on UDP ``port``."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
    sock.bind(("0.0.0.0", port))
    sock.settimeout(0.2)
    out, end = [], time.monotonic() + seconds
    try:
        while time.monotonic() < end and not (stop and stop.is_set()):
            try:
                data = sock.recv(65535)
            except socket.timeout:
                continue
            out.append((time.monotonic(), data))
    finally:
        sock.close()
    return out


# --- picture under loss ----------------------------------------------------------------------------------------------
def shown(pictures: list) -> list:
    """What a player shows at each picture's time: the luma of that picture when it decodes, else the last one that
    did (b"" before the first). Fed one picture at a time, single-threaded (FPV streams have no B-frames, so a
    picture comes out when it goes in)."""
    import av

    codec = av.CodecContext.create("hevc", "r")
    codec.thread_count = 1
    out, last = [], b""
    for data in pictures:
        if data:
            try:
                for frame in codec.decode(av.Packet(data)):
                    last = _luma(frame)
            except av.error.FFmpegError:
                pass
        out.append(last)
    return out


def _luma(frame) -> bytes:
    """The picture's brightness at 320×180 (enough to see damage; no numpy needed)."""
    small = frame.reformat(width=320, height=180, format="gray")
    plane = small.planes[0]
    raw = bytes(plane)
    return b"".join(raw[y * plane.line_size : y * plane.line_size + 320] for y in range(180))


def psnr(a: bytes, b: bytes) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    mse = sum((x - y) ** 2 for x, y in zip(a, b)) / len(a)
    return 99.0 if mse == 0 else round(10 * math.log10(255 * 255 / mse), 2)


_TEMP: list = []


def _tmp_file(data: bytes) -> str:
    fd, path = tempfile.mkstemp(suffix=".bin")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    _TEMP.append(path)
    return path


def vmaf(ffmpeg, damaged: list, clean: list) -> float | None:
    """Mean VMAF of what the player shows against the clean pictures (320×180 grey, ffmpeg with libvmaf), None when
    that ffmpeg has no libvmaf."""
    if not ffmpeg or not shutil.which(ffmpeg):
        return None
    blank = bytes(320 * 180)
    raw = ["-f", "rawvideo", "-pix_fmt", "gray", "-s", "320x180", "-r", "30", "-i"]
    log = _tmp_file(b"")
    cmd = [ffmpeg, "-v", "error", *raw, _tmp_file(b"".join(d or blank for d in damaged))]
    cmd += [*raw, _tmp_file(b"".join(c or blank for c in clean))]
    cmd += ["-lavfi", f"[0:v][1:v]libvmaf=log_fmt=json:log_path={log}", "-f", "null", "-"]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=600)
        return round(json.loads(Path(log).read_text())["pooled_metrics"]["vmaf"]["mean"], 2)
    except Exception:  # noqa: BLE001 - no libvmaf in this ffmpeg
        return None


def loss_effect(packets, losses=LOSSES, ffmpeg="ffmpeg") -> dict:
    """The recording as a player shows it, clean and with ``losses`` % of its packets dropped (the same pattern for
    every camera): PSNR and spoiled pictures (< 30 dB) against the clean one, VMAF when ffmpeg has it."""
    count = len(rtp_stats._ordered(packets))
    clean = shown(rtp_stats.frames(packets))
    out = {"pictures": sum(1 for c in clean if c)}
    for loss in losses:
        damaged = shown(rtp_stats.frames(packets, rtp_stats.drop_pattern(count, loss)))
        scores = [psnr(d, c) if d else 0.0 for d, c in zip(damaged, clean) if c]
        row = {
            "psnr": round(statistics.fmean(scores), 2) if scores else None,
            "spoiledPct": round(100 * sum(1 for s in scores if s < 30) / len(scores), 1) if scores else None,
        }
        score = vmaf(ffmpeg, damaged, clean)
        if score is not None:
            row["vmaf"] = score
        out[f"loss{loss:g}"] = row
    return out


# --- startup and tunnel ----------------------------------------------------------------------------------------------
def tcp_ms(host, port=22, tries=15) -> float | None:
    times = []
    for _ in range(tries):
        start = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=2):
                times.append((time.perf_counter() - start) * 1000)
        except OSError:
            pass
        time.sleep(0.1)
    return round(statistics.median(times), 1) if times else None


def startup(host, kind, session, key, log) -> dict:
    """Reboots the camera; seconds to SSH and to a running encoder."""
    log("Перезавантажую камеру…")
    try:
        session.run("(sleep 1; reboot) >/dev/null 2>&1 &", timeout=5)
    except Exception:  # noqa: BLE001 - the connection drops
        pass
    start = time.monotonic()
    time.sleep(5)
    ssh_at = None
    while time.monotonic() - start < 180:
        try:
            with socket.create_connection((host, 22), timeout=2):
                ssh_at = time.monotonic() - start
                break
        except OSError:
            time.sleep(0.5)
    if ssh_at is None:
        return {"error": "камера не повернулася за 3 хв"}
    encoder_at = None
    again, _ = connect(host, kind, key)
    try:
        while time.monotonic() - start < 240:
            if again.run("pidof majestic || pidof waybeam")[1].strip():
                encoder_at = time.monotonic() - start
                break
            time.sleep(0.5)
    finally:
        again.close()
    return {"sshS": round(ssh_at, 1), "encoderS": round(encoder_at, 1) if encoder_at else None}


def tunnel(host, tunnel_host, session) -> dict:
    lan = tcp_ms(host)
    through = tcp_ms(tunnel_host)
    name = "wireguard" if session.run("ip link show wg0 >/dev/null 2>&1 && echo y")[1].strip() == "y" else "zerotier"
    return {
        "kind": name,
        "lanMs": lan,
        "tunnelMs": through,
        "addedMs": round(through - lan, 1) if lan and through else None,
    }


# --- measure ---------------------------------------------------------------------------------------------------------
def measure(args, log=print) -> dict:
    if not _HOST.fullmatch(args.host):
        raise RuntimeError("Неправильна адреса камери")
    session, password = connect(args.host, args.kind, args.key)
    result = {"label": args.label, "kind": args.kind, "at": time.strftime("%Y-%m-%d %H:%M")}
    try:
        release = session.run("cat /etc/os-release 2>/dev/null")[1]
        keep = ("OPENIPC_VERSION", "BUILD_OPTION", "UHYLIANT_VERSION", "GITHUB_VERSION")
        result["release"] = {
            k: v.strip('"') for k, _, v in (line.partition("=") for line in release.splitlines()) if k in keep
        }
        target = f"udp://{local_address(args.host)}:{args.port}"
        log(f"Камера шле відео на {target} ({args.seconds} с)…")
        samples, packets, requests = [], [], []
        stop = threading.Event()
        catcher = threading.Thread(target=lambda: packets.extend(receive(args.port, args.seconds + 2, stop)))
        catcher.start()
        try:
            session.run(push_command(args.kind, target))
            began = time.monotonic()
            asks = [began + args.seconds / 3, began + 2 * args.seconds / 3]
            while time.monotonic() - began < args.seconds:
                samples.append(parse_sample(session.run(SAMPLE)[1]))
                if asks and time.monotonic() >= asks[0]:
                    asks.pop(0)
                    requests.append(ask_key_frame(args.host, args.kind, session, password))
                time.sleep(2)
        finally:
            stop.set()
            catcher.join()
            session.run(restore_command(args.kind))
        result["video"] = rtp_stats.summary(packets, requests=requests)
        result["camera"] = camera_load(samples)
        if packets:
            log("Рахую, як втрати псують картинку…")
            result["picture"] = loss_effect(packets, ffmpeg=args.ffmpeg)
        if args.tunnel:
            result["tunnel"] = tunnel(args.host, args.tunnel, session)
        if args.latency_ms:
            result["latencyMs"] = args.latency_ms
        if args.reboot:
            result["startup"] = startup(args.host, args.kind, session, args.key, log)
    finally:
        session.close()
        for path in _TEMP:
            Path(path).unlink(missing_ok=True)
        _TEMP.clear()
    return result


# --- report ----------------------------------------------------------------------------------------------------------
# (title, path in the result, unit, better: "low" / "high" / None)
ROWS = [
    ("Затримка «скло-до-скла»", "latencyMs", "мс", "low"),
    ("Бітрейт, середній", "video.kbps", "кбіт/с", None),
    ("Рівність бітрейту (розкид)", "video.kbpsCv", "", "low"),
    ("Кадрів за секунду", "video.fps", "", "high"),
    ("Пік кадру / середній", "video.framePeakToMean", "×", "low"),
    ("Повний кадр кожні", "video.keyEveryS", "с", None),
    ("Відповідь на запит повного кадру", "video.keyAnswerMedianMs", "мс", "low"),
    ("Тремтіння пакетів (jitter)", "video.jitterMs", "мс", "low"),
    ("Втрачено пакетів по дорозі", "video.lossPct", "%", "low"),
    ("Картинка при 1 % втрат (VMAF)", "picture.loss1.vmaf", "", "high"),
    ("Картинка при 5 % втрат (VMAF)", "picture.loss5.vmaf", "", "high"),
    ("Картинка при 1 % втрат (PSNR)", "picture.loss1.psnr", "дБ", "high"),
    ("Картинка при 5 % втрат (PSNR)", "picture.loss5.psnr", "дБ", "high"),
    ("Зіпсованих кадрів при 5 % втрат", "picture.loss5.spoiledPct", "%", "low"),
    ("Процесор камери", "camera.cpuPct", "%", "low"),
    ("Процесор енкодера (majestic / waybeam)", "camera.encoderCpu", "%", "low"),
    ("Навантаження (load)", "camera.load", "", "low"),
    ("Вільна пам’ять, найменше", "camera.memFreeMb", "МБ", "high"),
    ("Температура, найвища", "camera.tempMaxC", "°C", "low"),
    ("Запуск: до SSH", "startup.sshS", "с", "low"),
    ("Запуск: до енкодера", "startup.encoderS", "с", "low"),
    ("Тунель додає затримки", "tunnel.addedMs", "мс", "low"),
    ("Процесор ZeroTier", "camera.cpu_zerotier-one", "%", "low"),
]


def value(result: dict, path: str):
    if path == "camera.encoderCpu":
        cam = result.get("camera") or {}
        return cam.get("cpu_majestic", cam.get("cpu_waybeam"))
    node = result
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def report(results: list) -> str:
    """One page (HTML, Ukrainian): a row per figure, a column per camera, the better value marked."""
    head = "".join(
        f"<th>{html.escape(r.get('label') or r.get('kind', '?'))}<br><small>{html.escape(_build(r))}</small></th>"
        for r in results
    )
    rows = []
    for title, path, unit, better in ROWS:
        values = [value(r, path) for r in results]
        numbers = [v for v in values if isinstance(v, (int, float))]
        if not numbers:
            continue
        best = None
        if better and len(numbers) > 1 and len(set(numbers)) > 1:
            best = min(numbers) if better == "low" else max(numbers)
        cells = []
        for v in values:
            if not isinstance(v, (int, float)):
                cells.append("<td class=none>—</td>")
                continue
            mark = " class=best" if v == best else ""
            cells.append(f"<td{mark}>{v:g} {html.escape(unit)}</td>")
        rows.append(f"<tr><th class=row>{html.escape(title)}</th>{''.join(cells)}</tr>")
    tunnels = [f"{r.get('label')}: {r['tunnel']['kind']}" for r in results if r.get("tunnel")]
    note = f"<p>Тунелі: {html.escape(', '.join(tunnels))}.</p>" if tunnels else ""
    return f"""<!DOCTYPE html>
<html lang="uk"><head><meta charset="utf-8"><title>Порівняння прошивок камери</title>
<style>
body{{font:15px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:60rem;padding:0 1rem;color:#1d2228}}
table{{border-collapse:collapse;width:100%}} th,td{{padding:.45rem .7rem;border-bottom:1px solid #dde2e7;text-align:left}}
th.row{{font-weight:500}} td.best{{background:#e3f4e6;font-weight:600}} td.none{{color:#9aa3ab}}
small{{color:#5d6770;font-weight:400}}
</style></head><body>
<h1>Порівняння прошивок камери</h1>
<p>Однакові вимірювання на кожній камері. Зеленим — краще значення. «—» — не виміряно.</p>
<table><tr><th></th>{head}</tr>{''.join(rows)}</table>
{note}
<p><small>Картинка при втратах: той самий запис камери декодовано чистим і з викинутими пакетами (однаковий
візерунок для всіх камер). VMAF 100 / PSNR 99 = як без втрат.</small></p>
</body></html>
"""


def _build(result: dict) -> str:
    release = result.get("release") or {}
    parts = [release.get("UHYLIANT_VERSION") or release.get("OPENIPC_VERSION") or "", release.get("BUILD_OPTION", "")]
    return " ".join(p for p in parts if p) + (" · " + result["at"] if result.get("at") else "")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Порівняння прошивок камери")
    sub = parser.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure", help="виміряти одну камеру")
    m.add_argument("--host", required=True)
    m.add_argument("--kind", choices=KINDS, required=True)
    m.add_argument("--label", default="")
    m.add_argument("--key", type=Path, help="файл SSH-ключа (наша прошивка; без нього — ключ станції з Windows)")
    m.add_argument("--seconds", type=int, default=60)
    m.add_argument("--port", type=int, default=5640)
    m.add_argument("--latency-ms", type=float, default=0, help="затримка з clock.html (фото обох екранів)")
    m.add_argument("--tunnel", default="", help="адреса камери в ZeroTier / WireGuard")
    m.add_argument("--reboot", action="store_true", help="також час запуску (перезавантажує камеру)")
    m.add_argument("--ffmpeg", default="ffmpeg", help="ffmpeg з libvmaf (інакше лише PSNR)")
    m.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("report", help="одна сторінка з кількох вимірювань")
    r.add_argument("results", type=Path, nargs="+")
    r.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.cmd == "measure":
        args.label = args.label or args.kind
        try:
            result = measure(args)
        except RuntimeError as error:
            print(error)
            return 1
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        video = result.get("video") or {}
        print(f"Готово: {args.out} (пакетів {video.get('packets', 0)}, {video.get('kbps', 0)} кбіт/с)")
        return 0 if video.get("packets") else 1
    results = [json.loads(p.read_text(encoding="utf-8")) for p in args.results]
    args.out.write_text(report(results), encoding="utf-8")
    print(f"Готово: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
