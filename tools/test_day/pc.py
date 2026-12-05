"""The PC's side of the test day: the station (version, logs, crash reports, reports), Windows, network, firewall,
ZeroTier, attached hardware, video decoding, and the station's CPU while the test runs. Read-only."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

WINDOWS = sys.platform == "win32"
# USB ids of the test day's hardware (Device Manager shows them as VID_xxxx&PID_xxxx).
USB_IDS = {
    "10C4:EA60": "CP2102 USB-UART (адаптер)",
    "1A86:7523": "CH340 USB-UART (адаптер)",
    "1A86:5512": "CH341A (програматор)",
    "0483:5740": "польотник STM32 (USB)",
    "1209:4F54": "радіо EdgeTX/OpenTX (джойстик)",
    "0403:6001": "FTDI USB-UART",
}
LOGS = (
    "startup.log",
    "updater.log",
    "qt-startup.log",
    "startup-stages.latest.json",
    "smoke-test-ok.json",
    "startup-ok.json",
)
NEVER_COPY = re.compile(r"(secret|token|key|\.db$|\.sqlite3?$|credential|password)", re.IGNORECASE)


def run(args, timeout=30) -> str:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"ERROR {type(error).__name__}"
    raw = result.stdout + result.stderr
    for encoding in ("utf-8", "cp866", "cp1251"):
        try:
            return raw.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace").strip()


def powershell(script, timeout=60) -> str:
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout)


def station_base() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FPV-Uhyliant"


# --- the station ------------------------------------------------------------------------------------------
def station(base: Path, out: Path, newest=20) -> dict:
    """Copies the station's logs, newest crash reports and reports into out/station (cleaned later)."""
    info = {"dataDir": str(base), "exists": base.exists()}
    target = out / "station"
    target.mkdir(parents=True, exist_ok=True)
    try:
        info["accounts"] = json.loads((base / "accounts.json").read_text(encoding="utf-8")).get("active")
    except (OSError, ValueError, AttributeError):
        info["accounts"] = None
    for name in ("updater.json", "decode-probe.json", "fc-link.json"):
        try:
            info[name] = json.loads((base / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    copied = []
    for name in LOGS:
        if _copy(base / name, target / name, tail=400_000):
            copied.append(name)
    for folder in ("crash-reports", "reports"):
        files = (
            sorted((base / folder).glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
            if (base / folder).is_dir()
            else []
        )
        info[folder] = {"count": len(files), "newest": [p.name for p in files[:newest]]}
        for path in files[:newest]:
            if path.is_file() and _copy(path, target / folder / path.name, tail=2_000_000):
                copied.append(f"{folder}/{path.name}")
    info["copied"] = copied
    info["installed"] = installed_station()
    return info


def _copy(source: Path, target: Path, tail: int) -> bool:
    if not source.is_file() or NEVER_COPY.search(source.name):
        return False
    try:
        data = source.read_bytes()[-tail:]
    except OSError:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return True


def installed_station() -> dict:
    """Where the installed station lives and its version (the program folder's VERSION.json / version.py)."""
    found = {}
    for root in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs", Path(os.environ.get("PROGRAMFILES", ""))):
        for folder in root.glob("FPV*Uhyliant*") if root.is_dir() else []:
            try:
                state = json.loads((folder / "app" / "launcher-state.json").read_text(encoding="utf-8"))
                found[str(folder)] = {k: state.get(k) for k in ("current", "lastGood", "pendingStartup")}
            except (OSError, ValueError, AttributeError):
                found[str(folder)] = None
    return found


# --- Windows, network, hardware --------------------------------------------------------------------------
def windows() -> dict:
    info = {"platform": platform.platform(), "python": sys.version.split()[0], "host": socket.gethostname()}
    if not WINDOWS:
        return info
    info["system"] = powershell(
        "Get-CimInstance Win32_OperatingSystem | Select Caption,Version,LastBootUpTime | ConvertTo-Json -Compress;"
        "Get-CimInstance Win32_Processor | Select Name,NumberOfLogicalProcessors | ConvertTo-Json -Compress;"
        "Get-CimInstance Win32_VideoController | Select Name,DriverVersion | ConvertTo-Json -Compress"
    )
    info["power_plan"] = run(["powercfg", "/getactivescheme"])
    info["sleep_settings"] = run(["powercfg", "/query", "SCHEME_CURRENT", "SUB_SLEEP"])
    info["sleep_states"] = run(["powercfg", "/a"])
    info["reboot_pending"] = powershell(
        "@('HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update\\RebootRequired',"
        "'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing\\RebootPending')"
        " | ForEach-Object { \"$_ = $(Test-Path $_)\" }"
    )
    info["update_active_hours"] = run(["reg", "query", r"HKLM\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings"])
    info["wsl"] = run(["wsl", "-l", "-v"], timeout=15).replace("\x00", "")
    return info


def network(camera_host="") -> dict:
    info = {}
    if WINDOWS:
        info["ipconfig"] = run(["ipconfig", "/all"])
        info["routes"] = run(["route", "print", "-4"])
        info["arp"] = run(["arp", "-a"])
        info["firewall_profiles"] = run(["netsh", "advfirewall", "show", "allprofiles", "state"])
        rules = run(["netsh", "advfirewall", "firewall", "show", "rule", "name=all", "verbose"], timeout=60)
        info["firewall_rules"] = [
            block for block in rules.split("\n\n") if re.search(r"uhyliant|zerotier|fpv|python", block, re.I)
        ]
    else:
        info["ip"] = run(["ip", "addr"])
        info["routes"] = run(["ip", "route"])
    info["ping"] = {}
    targets = {"internet 1.1.1.1": "1.1.1.1", "Starlink 192.168.100.1": "192.168.100.1"}
    if camera_host:
        targets["камера " + camera_host] = camera_host
    for label, address in targets.items():
        info["ping"][label] = ping(address)
    return info


def ping(address, count=10) -> dict:
    args = [
        "ping",
        "-n" if WINDOWS else "-c",
        str(count),
        "-w" if WINDOWS else "-W",
        "1000" if WINDOWS else "1",
        address,
    ]
    text = run(args, timeout=count * 2 + 10)
    times = [float(x.replace(",", ".")) for x in re.findall(r"(?:time|час)[=<]\s*([\d.,]+)\s*(?:ms|мс)", text, re.I)]
    return {
        "sent": count,
        "received": len(times),
        "avg_ms": round(sum(times) / len(times), 1) if times else None,
        "max_ms": max(times) if times else None,
    }


def zerotier() -> dict:
    """The station's own view of ZeroTier (its local API, the token stays on the PC) + the service state."""
    info = {}
    try:
        import zerotier_local

        info["snapshot"] = zerotier_local.ZeroTierLocal().snapshot()
    except Exception as error:  # noqa: BLE001
        info["snapshot"] = f"ERROR {type(error).__name__}"
    if WINDOWS:
        info["service"] = run(["sc", "query", "ZeroTierOneService"])
    return info


def ipv6(camera_host="") -> dict:
    try:
        import ipv6_check

        return ipv6_check.check([camera_host] if camera_host and ":" in camera_host else [])
    except Exception as error:  # noqa: BLE001
        return {"error": type(error).__name__}


def hardware() -> dict:
    """USB adapters, programmer, flight controllers, radios and joysticks seen by Windows; serial ports."""
    info = {"serial": []}
    try:
        from serial.tools import list_ports

        info["serial"] = [
            {"port": p.device, "desc": p.description, "usb": f"{p.vid:04X}:{p.pid:04X}" if p.vid else None}
            for p in list_ports.comports()
        ]
    except Exception:  # noqa: BLE001 - no pyserial in this Python: Windows' own list of COM ports
        info["serial"] = powershell("[System.IO.Ports.SerialPort]::GetPortNames() -join ','") if WINDOWS else []
    if WINDOWS:
        raw = powershell(
            "Get-CimInstance Win32_PnPEntity | Where-Object { $_.DeviceID -match 'VID_' -or $_.PNPClass -eq 'HIDClass' }"
            " | Select Name,DeviceID,Status | ConvertTo-Json -Compress"
        )
        try:
            items = json.loads(raw) if raw.startswith(("[", "{")) else []
        except ValueError:
            items = []
        items = items if isinstance(items, list) else [items]
        known = []
        for item in items:
            found = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", str(item.get("DeviceID", "")), re.I)
            usb = f"{found.group(1)}:{found.group(2)}".upper() if found else None
            name = str(item.get("Name") or "")
            if usb in USB_IDS or re.search(r"game controller|joystick|ігров", name, re.I):
                known.append(
                    {"name": name, "usb": usb, "what": USB_IDS.get(usb, "джойстик/пульт"), "status": item.get("Status")}
                )
        info["known"] = known
    return info


def video_decoding() -> dict:
    """What can decode H.265 on this PC: PyAV's hardware devices, FFmpeg, GStreamer."""
    info = {}
    try:
        import av

        info["pyav"] = av.__version__
        try:
            from av.codec.hwaccel import hwdevices_available

            info["pyav_hw"] = list(hwdevices_available())
        except Exception as error:  # noqa: BLE001
            info["pyav_hw"] = f"ERROR {type(error).__name__}"
    except Exception as error:  # noqa: BLE001
        info["pyav"] = f"ERROR {type(error).__name__}"
    info["ffmpeg"] = shutil.which("ffmpeg")
    info["gstreamer"] = shutil.which("gst-launch-1.0")
    if info["gstreamer"]:
        info["gst_d3d11"] = run(["gst-inspect-1.0", "d3d11h265dec"], timeout=20)[:600]
    return info


# --- the station's load while a test runs -----------------------------------------------------------------
class LoadSampler(threading.Thread):
    """Every second: the whole PC's CPU, the station's process CPU/memory and (Windows) the GPU's video-decode
    engine — a non-zero decode engine is the proof that the hardware decodes the video."""

    def __init__(self, seconds):
        super().__init__(daemon=True)
        self.seconds = seconds
        self.rows = []
        self.gpu = {}

    def run(self):
        try:
            import psutil
        except ImportError:
            return
        procs = [p for p in psutil.process_iter(["name", "cmdline"]) if _is_station(p.info)]
        for p in procs:
            p.cpu_percent(None)
        psutil.cpu_percent(None)
        gpu = threading.Thread(target=self._gpu, daemon=True)
        gpu.start()
        for _ in range(int(self.seconds)):
            time.sleep(1)
            row = {"pc_cpu": psutil.cpu_percent(None), "station": []}
            for p in procs:
                try:
                    row["station"].append(
                        {"pid": p.pid, "cpu": p.cpu_percent(None), "rss_mb": p.memory_info().rss // 1048576}
                    )
                except psutil.Error:
                    pass
            self.rows.append(row)
        gpu.join(timeout=10)

    def _gpu(self):
        if not WINDOWS:
            return
        script = (
            "$s = Get-Counter -Counter '\\GPU Engine(*engtype_VideoDecode)\\Utilization Percentage' "
            f"-SampleInterval 1 -MaxSamples {max(1, int(self.seconds) - 2)} -ErrorAction SilentlyContinue;"
            "($s.CounterSamples | Measure-Object -Property CookedValue -Maximum -Average) | Select Maximum,Average | ConvertTo-Json -Compress"
        )
        raw = powershell(script, timeout=self.seconds + 40)
        try:
            self.gpu = json.loads(raw)
        except ValueError:
            self.gpu = {"raw": raw[:300]}

    def summary(self) -> dict:
        if not self.rows:
            return {"samples": 0, "gpu_video_decode": self.gpu}
        station_cpu = [sum(s["cpu"] for s in r["station"]) for r in self.rows]
        rss = [sum(s["rss_mb"] for s in r["station"]) for r in self.rows]
        return {
            "samples": len(self.rows),
            "station_found": any(r["station"] for r in self.rows),
            "pc_cpu_avg": round(sum(r["pc_cpu"] for r in self.rows) / len(self.rows), 1),
            "station_cpu_avg": round(sum(station_cpu) / len(station_cpu), 1),
            "station_cpu_max": max(station_cpu),
            "station_rss_mb_max": max(rss),
            "cpu_count": os.cpu_count(),
            "gpu_video_decode": self.gpu,
        }


def _is_station(info) -> bool:
    name = (info.get("name") or "").lower()
    cmdline = " ".join(info.get("cmdline") or []).lower()
    return "uhyliant" in name or (
        "python" in name and re.search(r"main\.py|fpv-uhyliant", cmdline) is not None and "test_day" not in cmdline
    )
