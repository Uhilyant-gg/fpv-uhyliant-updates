"""The camera's facts for the test day, over SSH with the station's own logins. Read-only: nothing on the camera
is changed, nothing the station keeps is changed (its known_hosts is read, never written).

Logins, in the station's order: the station's SSH key (Uhiles accepts keys only; read from Windows Credential Manager
``station/ssh-key``, used from memory, never made here), the camera's own password (``camera/<device id>``), then the
factory root/12345. Which one worked is noted («key» / «own» / «factory»), the key or password never is.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import sqlite3
import time
import urllib.request
from pathlib import Path

FACTORY = ("root", "12345")
TIMEOUT = 10

# majestic's keys that decide blur and smoothness in motion (OpenIPC wiki: majestic-config.md, majestic-streamer.md,
# majestic-encoder-tuning.md). On SigmaStar: isp.exposure = the LONGEST shutter auto-exposure may use, ms;
# antiFlicker 50/60 holds the shutter to ≥10/8.3 ms; video0.noiseLevel = 3D noise reduction (0 off);
# video0.intraLine = cyclic intra refresh; isp.sharpen/nr are HiSilicon/Goke only.
MOTION_KEYS = (
    ".isp.exposure",
    ".isp.antiFlicker",
    ".isp.aGain",
    ".isp.sensorConfig",
    ".isp.dis",
    ".fpv.enabled",
    ".video0.noiseLevel",
    ".video0.intraLine",
    ".video0.intraQp",
    ".video0.sliceUnits",
    ".video0.rcMode",
    ".video0.gopSize",
    ".video0.minQp",
    ".video0.maxQp",
    ".video0.fps",
    ".video0.size",
    ".video0.bitrate",
)

# name → command. Everything here only reads.
FACTS = {
    "uname": "uname -a",
    "os_release": "cat /etc/os-release",
    "uptime": "cat /proc/uptime; cat /proc/loadavg",
    "chip": "ipcinfo --chip-name 2>&1; ipcinfo --chip-id 2>&1",
    # From U-Boot only: `ipcinfo --short/--long-sensor` probes the sensor (/dev/mem + I2C) while Waybeam drives it,
    # and the real SSC30KQ hung right after it (2026-12-09 17:18).
    "sensor": "fw_printenv -n sensor 2>&1",
    "flash_type": "ipcinfo --flash-type 2>&1; ipcinfo --vendor 2>&1",
    "temp": "ipcinfo --temp 2>&1",
    "cpuinfo": "cat /proc/cpuinfo",
    "meminfo": "head -5 /proc/meminfo",
    "mtd": "cat /proc/mtd",
    "mounts": "cat /proc/mounts",
    "df": "df -k 2>/dev/null",
    "fw_printenv": "fw_printenv 2>&1",
    "macs": "for n in /sys/class/net/*; do echo \"$(basename $n) $(cat $n/address 2>/dev/null)\"; done",
    "ip_addr": "ip addr 2>/dev/null || ifconfig",
    "routes": "ip route 2>/dev/null || route -n",
    "majestic_yaml": "cat /etc/majestic.yaml",
    "majestic_on_flash": "ls -la /overlay/upper/etc/majestic.yaml /overlay/root/etc/majestic.yaml 2>&1; ls -la /etc/majestic.yaml",
    "outgoing": "sed -n '/^outgoing:/,/^[^ #]/p' /etc/majestic.yaml 2>&1",
    "station_files": (
        "for f in /etc/uhyliant-id /etc/uhyliant-flash /etc/uhyliant-flashing /usr/bin/uhagent /usr/bin/uhguard "
        "/etc/init.d/S01uhforget /etc/init.d/S99uhguard /etc/init.d/S98uhagent /etc/uhagent.conf; do "
        "if [ -e $f ]; then echo \"$f $(md5sum < $f | cut -c1-32) $(wc -c < $f)\"; else echo \"$f -\"; fi; done"
    ),
    "uhyliant_id": "cat /etc/uhyliant-id 2>/dev/null",
    "flash_mark": "cat /etc/uhyliant-flash 2>/dev/null",
    "processes": "ps w 2>/dev/null || ps",
    "init_scripts": "ls /etc/init.d",
    "kernel_packet": (
        "ls /proc/net/packet /proc/net/raw 2>&1; "
        "(zcat /proc/config.gz 2>/dev/null | grep -E 'CONFIG_PACKET=|CONFIG_BPF|CONFIG_INET_RAW|CONFIG_FILTER') "
        "|| echo 'no /proc/config.gz'"
    ),
    "wireguard": "wg show 2>&1 | grep -v 'private key'",
    "serial": "ls -la /dev/ttyS* /dev/ttyAMA* /dev/ttyUSB* 2>/dev/null",
    "modules": "lsmod 2>/dev/null | head -40",
    "dmesg_tail": "dmesg 2>/dev/null | tail -60",
    # Uhiles (our firmware): Waybeam's settings, the last boot's log, the watchdog, the system log, memory and load.
    "waybeam_json": "cat /etc/waybeam.json 2>&1",
    "lastboot": "cat /tmp/uh-lastboot.log 2>&1 | tail -80",
    "watchdog": "ls /dev/watchdog* 2>&1; pidof watchdog; ps w 2>/dev/null | grep -v grep | grep watchdog",
    "logread_tail": "logread 2>/dev/null | tail -80",
    "free": "free 2>&1",
    "top": "top -b -n1 2>/dev/null | head -25",
    "metrics_local": "wget -q -T 3 -O - http://127.0.0.1/metrics 2>&1 | head -80",
    # Video in motion (2026-12-05, tools/test_day/motion.py): what majestic holds for the shutter, flicker, noise
    # reduction, intra refresh and rate control, and which of these keys this build knows (an empty answer: none).
    "motion_settings": "for k in " + " ".join(MOTION_KEYS) + "; do echo \"$k=$(cli -g $k 2>&1)\"; done",
    "majestic_schema": "wget -q -T 3 -O - http://127.0.0.1/api/v1/config.schema.json 2>&1 | head -c 60000",
}

# Once a second for N seconds: uptime, the whole CPU, each interesting process' ticks, load, memory, temperature.
WATCH = ("majestic", "waybeam", "uhagent", "uhguard", "uhwg", "msposd", "telemetry", "wfb_tx", "dropbear")
SAMPLE = (
    "i=0; while [ $i -lt {n} ]; do i=$((i+1)); "
    'echo "T $(cut -d" " -f1 /proc/uptime)"; echo "S $(head -1 /proc/stat)"; '
    'for p in $(pidof {names} 2>/dev/null); do echo "P $p $(cat /proc/$p/comm 2>/dev/null) '
    '$(cut -d" " -f14,15 /proc/$p/stat 2>/dev/null)"; done; '
    'echo "L $(cat /proc/loadavg)"; echo "M $(grep -E "MemAvailable|MemFree" /proc/meminfo | tr -s " " | tr "\\n" " ")"; '
    'echo "C $(ipcinfo --temp 2>/dev/null)"; sleep 1; done'
)
HZ = 100  # USER_HZ on OpenIPC (and every Linux build the station meets)


# --- the station's records and logins ------------------------------------------------------------------
def station_data(base=None) -> Path:
    """The folder the station works in now (its active account/server), as the station itself works it out."""
    import app_paths

    return app_paths.account_data(base=base) if base else app_paths.ACCOUNT_DATA


def saved_camera(db: Path, host: str) -> dict:
    """The station's record for this address: id, name, archived, prepared (no secrets are in it)."""
    try:
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as connection:
            rows = connection.execute("SELECT id, name, host, identity_json FROM devices").fetchall()
    except sqlite3.Error:
        return {}
    for device_id, name, saved_host, identity in rows:
        if str(saved_host).strip() != host:
            continue
        try:
            identity = json.loads(identity or "{}")
        except ValueError:
            identity = {}
        archived = bool(identity.get("archive"))
        if archived:
            continue
        return {
            "id": device_id,
            "name": name,
            "prepared": identity.get("prepared"),
            "mac": identity.get("mac"),
            "macs": identity.get("macs"),
        }
    return {}


def own_passwords(device_id: str, vault=None) -> list:
    """The station's camera passwords from Credential Manager (never printed): the one noted on this camera, then its
    own (the group's for it, this PC's), then the old shared ones, newest first (camera_passwords, owner 2026-12-21:
    one hidden password per camera)."""
    if not device_id:
        return []
    try:
        if vault is None:
            from windows_secret_store import WindowsCredentialSecretStore

            vault = WindowsCredentialSecretStore()
        if not getattr(vault, "available", False):
            return []

        def read(key):
            raw = vault.get(key)
            value = json.loads(bytes(raw).decode("utf-8")) if raw else {}
            return value if isinstance(value, dict) else {}

        mine = read("camera/" + device_id)
        out = [mine.get("on")]
        out += [
            g.get("p")
            for g in reversed((read("camera/group").get("cams") or {}).get(device_id) or [])
            if isinstance(g, dict)
        ]
        out += [g.get("p") for g in reversed(mine.get("gens") or []) if isinstance(g, dict)]
        for key in ("camera/group", "camera/station"):
            out += [g.get("p") for g in reversed(read(key).get("gens") or []) if isinstance(g, dict)]
    except Exception:  # noqa: BLE001 - no own password readable: the factory login is still tried
        return []
    seen = []
    for password in out:
        if isinstance(password, str) and password and password not in seen:
            seen.append(password)
    return seen


def station_key(vault=None):
    """The station's SSH key (paramiko) or None. Only read: a station without a key gets none from here."""
    try:
        if vault is None:
            from windows_secret_store import WindowsCredentialSecretStore

            vault = WindowsCredentialSecretStore()
        if not getattr(vault, "available", False):
            return None
        raw = vault.get("station/ssh-key")
        if not raw:
            return None
        import io

        import paramiko
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        text = (
            Ed25519PrivateKey.from_private_bytes(bytes(raw))
            .private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
            )
            .decode("ascii")
        )
        return paramiko.Ed25519Key(file_obj=io.StringIO(text))
    except Exception:  # noqa: BLE001 - no key readable: passwords are still tried
        return None


def logins(device_id: str, vault=None) -> list:
    """[(kind, user, password)] in the station's order. UH_TEST_CAMERA_PASSWORD (environment, never a command-line
    argument): a camera set up by hand on its first-setup page (the official firmware since 2026-12 has no factory
    password; CI sets the virtual camera up so)."""
    key = station_key(vault)
    out = [("key", "root", key)] if key is not None else []
    out += [("own", "root", p) for p in own_passwords(device_id, vault)]
    given = os.environ.get("UH_TEST_CAMERA_PASSWORD", "")
    if given:
        out.append(("given", "root", given))
    return out + [("factory", *FACTORY)]


def known_key(known_hosts, host) -> bool:
    try:
        lines = Path(known_hosts).read_text(encoding="utf-8").splitlines() if known_hosts else []
    except OSError:
        return False
    names = {host, f"[{host}]:22"}
    return any(set(line.split(" ", 1)[0].split(",")) & names for line in lines)


# --- SSH -------------------------------------------------------------------------------------------------
def _session_only_policy(paramiko):
    """An unknown key is accepted only for a camera on a private network, for this session only (never saved).
    A key that differs from the station's note never reaches here: paramiko refuses it (BadHostKeyException)."""

    class SessionOnly(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            host = hostname[1:].split("]:", 1)[0] if hostname.startswith("[") else hostname
            try:
                private = ipaddress.ip_address(host).is_private
            except ValueError:
                private = False
            if not private:
                raise paramiko.SSHException("unknown host key")
            client.get_host_keys().add(hostname, key.get_name(), key)

    return SessionOnly()


class Shell:
    """One SSH session. Host keys: the station's known_hosts is read; an unknown camera is accepted for this
    session only (nothing saved); a camera whose key differs from the station's note is refused («unsafe»)."""

    def __init__(self, host, user, password, known_hosts=None, port=22):
        import paramiko

        self.client = paramiko.SSHClient()
        if known_hosts and Path(known_hosts).exists():
            self.client.load_host_keys(str(known_hosts))
        self.client.set_missing_host_key_policy(_session_only_policy(paramiko))
        self.client.connect(
            host,
            port=port,
            username=user,
            password=password if isinstance(password, str) else None,
            pkey=None if isinstance(password, str) else password,
            timeout=TIMEOUT,
            auth_timeout=TIMEOUT,
            banner_timeout=TIMEOUT,
            allow_agent=False,
            look_for_keys=False,
        )

    def run(self, command, timeout=TIMEOUT) -> tuple[int, str]:
        _stdin, stdout, stderr = self.client.exec_command(command, timeout=timeout)
        out = stdout.read().decode("utf-8", "replace") + stderr.read().decode("utf-8", "replace")
        return stdout.channel.recv_exit_status(), out.strip()

    def close(self):
        self.client.close()


def connect(host, candidates, known_hosts=None, shell=Shell):
    """(session, kind, password, state): the first login that works. state: ok / no-access / unsafe / unreachable."""
    state = "no-access"
    for kind, user, password in candidates:
        try:
            return shell(host, user, password, known_hosts), kind, password, "ok"
        except Exception as error:  # noqa: BLE001 - paramiko's errors are many; only the kind matters
            name = type(error).__name__
            if name == "BadHostKeyException":
                return None, "", "", "unsafe"
            if name in ("AuthenticationException", "BadAuthenticationType"):
                continue
            state = "unreachable"
            break
    return None, "", "", state


# --- parsing ---------------------------------------------------------------------------------------------
def parse_samples(text: str) -> dict:
    """CPU % (whole chip and per process, of one core), load, free memory and temperature over the samples."""
    rows, current = [], None
    for line in (text or "").splitlines():
        tag, _, rest = line.partition(" ")
        if tag == "T":
            current = {"t": _float(rest), "procs": {}}
            rows.append(current)
        elif current is None:
            continue
        elif tag == "S":
            numbers = [int(x) for x in rest.split()[1:] if x.isdigit()]
            current["cpu"] = (sum(numbers), sum(numbers[3:5]) if len(numbers) >= 5 else 0)  # total, idle+iowait
        elif tag == "P":
            parts = rest.split()
            if len(parts) >= 4 and parts[2].isdigit() and parts[3].isdigit():
                current["procs"][parts[1]] = current["procs"].get(parts[1], 0) + int(parts[2]) + int(parts[3])
        elif tag == "L":
            current["load"] = _float(rest.split()[0]) if rest.split() else None
        elif tag == "M":
            found = re.search(r"MemAvailable:\s*(\d+)", rest) or re.search(r"MemFree:\s*(\d+)", rest)
            current["mem_kb"] = int(found.group(1)) if found else None
        elif tag == "C":
            current["temp"] = _float(rest)
    result = {"samples": len(rows)}
    if len(rows) < 2:
        return result
    first, last = rows[0], rows[-1]
    seconds = (last["t"] or 0) - (first["t"] or 0)
    if "cpu" in first and "cpu" in last and last["cpu"][0] > first["cpu"][0]:
        total = last["cpu"][0] - first["cpu"][0]
        idle = last["cpu"][1] - first["cpu"][1]
        result["cpu_busy_pct"] = round(100.0 * (total - idle) / total, 1)
    if seconds > 0:
        result["process_cpu_pct"] = {
            name: round(
                100.0 * (last["procs"][name] - first["procs"].get(name, last["procs"][name])) / (HZ * seconds), 1
            )
            for name in last["procs"]
        }
    temps = [r["temp"] for r in rows if r.get("temp") is not None]
    if temps:
        result["temp_c"] = {"min": min(temps), "max": max(temps), "last": temps[-1]}
    loads = [r["load"] for r in rows if r.get("load") is not None]
    if loads:
        result["load_max"] = max(loads)
    mem = [r["mem_kb"] for r in rows if r.get("mem_kb")]
    if mem:
        result["mem_free_kb_min"] = min(mem)
    result["seconds"] = round(seconds, 1)
    return result


def _float(text):
    found = re.search(r"-?\d+(?:\.\d+)?", text or "")
    return float(found.group(0)) if found else None


def metric_names(text: str) -> dict:
    """The /metrics lines the station reads (venc bitrate) and a few others worth knowing."""
    names = {}
    for line in (text or "").splitlines():
        if not line or line.startswith("#"):
            continue
        name = line.split("{")[0].split()[0]
        if any(k in name for k in ("venc", "isp_", "temp", "fps", "bitrate")):
            names[name] = line.split()[-1]
    return names


def judge(facts: dict, samples: dict) -> list:
    """[(check, ok True/False/None, value)] for the summary: what the test day wants to know from the camera."""
    checks = []
    os_release = facts.get("os_release", "")
    chip = facts.get("chip", "").lower()
    sensor = facts.get("sensor", "").lower()
    uhiles = "uhyliant" in os_release.lower() or "uhiles" in os_release.lower()
    soc = re.search(r"^soc=(\S+)", facts.get("fw_printenv", ""), re.MULTILINE)
    if soc:  # ipcinfo names the SSC30KQ «ssc33x» (its family); U-Boot's soc is exact
        chip = soc.group(1).lower()
    checks.append(
        (
            "Чип SSC30KQ",
            "ssc30kq" in chip if chip else None,
            soc.group(1) if soc else facts.get("chip", "").splitlines()[:1],
        )
    )
    checks.append(("Сенсор IMX335", "imx335" in sensor if sensor else None, facts.get("sensor", "").splitlines()[:1]))
    build = re.search(r"BUILD_OPTION=\"?([\w-]+)", os_release)
    version = re.search(r"OPENIPC_VERSION=\"?([\w.\-]+)", os_release) or re.search(
        r"VERSION_ID=\"?([\w.\-]+)", os_release
    )
    checks.append(
        ("Прошивка OpenIPC", bool(version) if os_release else None, " ".join(x.group(1) for x in (version, build) if x))
    )
    temp = _float(facts.get("temp", ""))
    checks.append(("ipcinfo --temp дає число", temp is not None, temp))
    if not uhiles:  # Majestic only: Uhiles (Waybeam) has no /metrics, the agent reports the bitrate
        venc = {k: v for k, v in metric_names(facts.get("metrics_local", "")).items() if "venc" in k and "bitrate" in k}
        checks.append(("/metrics має бітрейт venc", bool(venc), ", ".join(venc) or "немає"))
    packet = facts.get("kernel_packet", "")
    checks.append(
        (
            "AF_PACKET у ядрі (/proc/net/packet)",
            "/proc/net/packet" in packet and "No such" not in packet.split("\n")[0],
            None,
        )
    )
    mtd_sizes = [int(m, 16) for m in re.findall(r"mtd\d+:\s+([0-9a-f]+)", facts.get("mtd", ""))]
    flash_mb = round(sum(mtd_sizes) / 1048576, 1) if mtd_sizes else None
    checks.append(("Флеш 16 МБ (для «lite»)", flash_mb >= 15.5 if flash_mb else None, flash_mb and f"{flash_mb} МБ"))
    on_flash = facts.get("majestic_on_flash", "")
    copies = [
        line
        for line in on_flash.splitlines()
        if "/overlay/" in line and "majestic.yaml" in line and "No such" not in line
    ]
    if not uhiles:
        checks.append(
            (
                "majestic.yaml лише в RAM",
                not copies if on_flash else None,
                "є копія на флеші" if copies else "немає копії на флеші",
            )
        )
    tmp_free = None
    for line in facts.get("df", "").splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[-1] == "/tmp" and parts[3].isdigit():
            tmp_free = int(parts[3]) // 1024
    checks.append(
        (
            "Місце в /tmp ≥ 12 МБ (прошивка по мережі)",
            tmp_free >= 12 if tmp_free is not None else None,
            tmp_free and f"{tmp_free} МБ",
        )
    )
    files = {}
    for line in facts.get("station_files", "").splitlines():
        path, _, rest = line.partition(" ")
        files[path] = rest.strip() != "-"
    for path, label in (
        ("/etc/uhyliant-id", "ID станції на камері"),
        ("/etc/uhyliant-flash", "Мітка «прошито нами»"),
        ("/usr/bin/uhagent", "Агент встановлено"),
        ("/etc/init.d/S01uhforget", "«Забування» встановлено"),
        ("/usr/bin/uhguard", "Сторож встановлено"),
    ):
        checks.append((label, files.get(path) if files else None, None))
    processes = facts.get("processes", "")
    checks.append(("Агент працює", "uhagent" in processes if processes else None, None))
    outgoing = facts.get("outgoing", "")
    if uhiles:
        target = re.search(r'"server":\s*"([^"]*)"', facts.get("waybeam_json", ""))
        checks.append(
            ("Куди камера шле відео (Waybeam)", bool(target and target.group(1)) or None, target and target.group(1))
        )
    else:
        checks.append(("«Адреса станції» на камері", None, " / ".join(outgoing.splitlines()[:2]) or None))
    macs = [
        line.split()[-1]
        for line in facts.get("macs", "").splitlines()
        if len(line.split()) == 2 and line.split()[0] != "lo"
    ]
    ethaddr = re.search(r"ethaddr=([0-9a-f:]+)", facts.get("fw_printenv", ""), re.IGNORECASE)
    if ethaddr:
        checks.append(
            ("MAC eth0 = ethaddr з U-Boot", ethaddr.group(1).lower() in [m.lower() for m in macs], ethaddr.group(1))
        )
    else:
        checks.append(("MAC eth0 = ethaddr з U-Boot", None, ", ".join(macs) or None))
    if "cpu_busy_pct" in samples:
        busy = samples["cpu_busy_pct"]
        checks.append(("Процесор камери зайнятий < 80 %", busy < 80, f"{busy} %"))
    agent_cpu = samples.get("process_cpu_pct", {}).get("uhagent")
    if agent_cpu is not None:
        checks.append(("Агент бере < 10 % процесора", agent_cpu < 10, f"{agent_cpu} %"))
    if samples.get("temp_c"):
        hottest = samples["temp_c"]["max"]
        checks.append(("Чип < 85 °C", hottest < 85 if hottest is not None else None, f"{hottest} °C"))
    return checks


# --- from the PC ------------------------------------------------------------------------------------------
def tcp_time(host, port, timeout=2.0):
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return round((time.perf_counter() - start) * 1000, 1)
    except OSError:
        return None


def rtsp_describe(host, path="/stream=0", timeout=3.0) -> dict:
    """The camera's answer to RTSP DESCRIBE (status line, time, codec from the SDP). No login (OpenIPC default)."""
    start = time.perf_counter()
    request = (
        f"DESCRIBE rtsp://{host}:554{path} RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\nConnection: close\r\n\r\n"
    )
    try:
        with socket.create_connection((host, 554), timeout=timeout) as sock:
            sock.sendall(request.encode())
            sock.settimeout(timeout)
            data = b""
            while len(data) < 8192:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
                if b"\r\n\r\n" in data and b"m=video" in data:
                    break
    except OSError as error:
        return {"ok": False, "error": type(error).__name__}
    text = data.decode("utf-8", "replace")
    codec = re.search(r"a=rtpmap:\d+\s+([\w.\-]+)/", text)
    return {
        "ok": text.startswith("RTSP/1.0 200"),
        "status": text.splitlines()[0] if text else "",
        "ms": round((time.perf_counter() - start) * 1000, 1),
        "codec": codec.group(1) if codec else None,
    }


def http_metrics(host, timeout=3.0) -> str:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://{host}/metrics", timeout=timeout) as response:
            return response.read(65536).decode("utf-8", "replace")
    except Exception as error:  # noqa: BLE001
        return f"ERROR {type(error).__name__}"


def collect(host, seconds=30, vault=None, data_dir=None, shell=Shell, log=print) -> tuple[dict, list]:
    """(evidence, secrets used). Never raises for a camera problem: the problem is the evidence."""
    record, known_hosts = {}, None
    try:
        folder = Path(data_dir) if data_dir else station_data()
        record = saved_camera(folder / "station.db", host)
        known_hosts = folder / "camera_known_hosts"
    except Exception as error:  # noqa: BLE001 - no station data on this PC: factory login only
        log(f"  (дані станції не прочитано: {type(error).__name__})")
    evidence = {"host": host, "record": record, "from_pc": {}}
    evidence["from_pc"]["tcp_ms"] = {port: tcp_time(host, port) for port in (22, 80, 554, 5770)}
    evidence["from_pc"]["rtsp"] = rtsp_describe(host)
    metrics = http_metrics(host)
    evidence["from_pc"]["metrics_names"] = metric_names(metrics)
    evidence["from_pc"]["metrics_raw"] = metrics[:4000]
    candidates = logins(record.get("id", ""), vault)
    if not known_key(known_hosts, host):
        # An own password goes only to the camera whose key the station already knows (never to a stranger).
        # The station's key proves nothing secret to a stranger (a signature only), so it stays.
        candidates = [c for c in candidates if c[0] in ("key", "factory", "given")]  # «given»: set by the person
    used = [p for kind, _u, p in candidates if kind not in ("factory", "key")]
    session, kind, _password, state = connect(host, candidates, known_hosts, shell)
    evidence["login"] = {"state": state, "kind": kind}
    if session is None:
        log(f"  SSH: {state}")
        return evidence, used
    log(f"  SSH: вхід ({kind})")
    facts = {}
    try:
        for name, command in FACTS.items():
            try:
                code, out = session.run(command)
                facts[name] = out
            except Exception as error:  # noqa: BLE001
                facts[name] = f"ERROR {type(error).__name__}"
        samples = {}
        if seconds > 0:
            log(f"  Вимірюю процесор і температуру камери {seconds} с…")
            try:
                _code, out = session.run(SAMPLE.format(n=int(seconds) + 1, names=" ".join(WATCH)), timeout=seconds + 30)
                samples = parse_samples(out)
            except Exception as error:  # noqa: BLE001
                samples = {"error": type(error).__name__}
    finally:
        session.close()
    evidence["facts"] = facts
    evidence["samples"] = samples
    evidence["checks"] = judge(facts, samples)
    return evidence, used
