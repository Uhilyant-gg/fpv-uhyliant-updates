"""The group's WireGuard hub on this PC: cameras with our own firmware fly over the internet without ZeroTier.

Owner's decisions (docs/OWN_FIRMWARE_PLAN_UA.md, section 5 and 9): our camera image has no ZeroTier, only WireGuard
(10Б); the PC that made the group (or a station on its own) is the hub and the drone always dials out to it, so any
CGNAT on the drone's side (SIM, Starlink) is fine; there is no rented relay (9): a hub PC behind CGNAT without IPv6
cannot be reached from the internet, and the station says so plainly (local flights still work).

How it works:
- the camera makes its own WireGuard key on its first boot (the private key never leaves it); «Підготовка камери»
  reads its public key over SSH on the LAN, gives it an address here (10.47.x.y) and writes the hub's public key and
  addresses onto it (``uhwg set``); the camera keeps dialling the hub (keepalive), trying each address in turn;
- the hub is WireGuard for Windows (signed by WireGuard LLC, installed once: one «Так» from Windows). Its private
  key is made by Windows' own SYSTEM account and never reaches the station (nor any file the pilot can read): the
  station only writes the cameras' public keys and addresses, and a SYSTEM task (fixed script under Program Files)
  checks them and applies them to the tunnel without restarting it;
- «Втрачено» takes the camera's key off the hub at once;
- the camera is then reachable at its tunnel address like on the LAN (SSH, the agent, its video sent to the hub's
  tunnel address), so the rest of the station works unchanged («Зв’язок»: channel «WireGuard»).

Stations of a group other than the hub keep reaching the group's cameras as before (station-to-station stays on
ZeroTier for now); a member station reaching our cameras through the hub comes later.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

NETWORK = ipaddress.ip_network("10.47.0.0/16")
HUB_IP = "10.47.0.1"
PORT = 51847
TUNNEL = "uhhub"
KEEPALIVE_S = 15
KEY = re.compile(r"^[A-Za-z0-9+/]{43}=$")
REACH_EVERY_S = 600
TASK = "FPV Uhyliant WireGuard"
APPLY_WAIT_S = 30

# WireGuard for Windows: the official signed installer; anything not signed by WireGuard LLC is refused.
WG_VERSION = "0.5.3"
INSTALLER_URL = f"https://download.wireguard.com/windows-client/wireguard-amd64-{WG_VERSION}.msi"
SIGNER = "WIREGUARD LLC"


def valid_key(value) -> bool:
    return bool(KEY.fullmatch(str(value or "").strip()))


def _no_window():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


# --- the cameras' addresses on the hub (public data only) --------------------------------------------------------
class PeerBook:
    """camera id -> {key, ip}: the cameras' public keys and their tunnel addresses, kept in a small JSON file."""

    def __init__(self, path: Path | None):
        self._path = Path(path) if path else None
        self._peers: dict[str, dict] = {}
        self._lock = threading.Lock()
        if self._path is not None and self._path.is_file():
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            for camera_id, peer in (data.get("peers") or {}).items() if isinstance(data, dict) else ():
                if isinstance(peer, dict) and valid_key(peer.get("key")) and self._ours(peer.get("ip")):
                    self._peers[str(camera_id)] = {"key": peer["key"], "ip": peer["ip"]}

    @staticmethod
    def _ours(ip) -> bool:
        try:
            address = ipaddress.ip_address(str(ip))
        except ValueError:
            return False
        return address in NETWORK and str(address) != HUB_IP and address != NETWORK.network_address

    def _save(self):
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"peers": self._peers}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self._path)

    def items(self) -> dict:
        with self._lock:
            return {k: dict(v) for k, v in self._peers.items()}

    def address_of(self, camera_id) -> str:
        with self._lock:
            return (self._peers.get(str(camera_id)) or {}).get("ip", "")

    def put(self, camera_id, key) -> str:
        """The camera's tunnel address (a new one only the first time); its key replaces an older one. A key another
        camera already has is refused (ValueError): two records of one camera are sorted out elsewhere."""
        key = str(key or "").strip()
        if not valid_key(key):
            raise ValueError("bad key")
        camera_id = str(camera_id)
        with self._lock:
            for other, peer in self._peers.items():
                if other != camera_id and peer["key"] == key:
                    raise ValueError("key of another camera")
            peer = self._peers.get(camera_id)
            if peer is None:
                used = {p["ip"] for p in self._peers.values()}
                ip = next(
                    str(NETWORK.network_address + n)
                    for n in range(256, NETWORK.num_addresses - 1)
                    if str(NETWORK.network_address + n) not in used
                )
                peer = self._peers[camera_id] = {"key": key, "ip": ip}
            peer["key"] = key
            self._save()
            return peer["ip"]

    def remove(self, camera_id) -> bool:
        with self._lock:
            gone = self._peers.pop(str(camera_id), None) is not None
            if gone:
                self._save()
            return gone

    def request_text(self) -> str:
        """What the SYSTEM task reads: one «peer <public key> <address>» line per camera."""
        with self._lock:
            return "".join(f"peer {p['key']} {p['ip']}\n" for p in self._peers.values())


# --- what the camera is told (uhwg set on our firmware) ----------------------------------------------------------
def camera_config(address: str, hub_key: str, endpoints) -> str:
    """The camera's uhwg config. Raises ValueError for anything that is not a plain address/key."""
    if not valid_key(hub_key):
        raise ValueError("bad hub key")
    if not PeerBook._ours(address):
        raise ValueError("bad address")
    lines = [f"address={address}/{NETWORK.prefixlen}", f"allowed={NETWORK}", f"hub_key={hub_key}"]
    for endpoint in endpoints or ():
        if not re.fullmatch(r"(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:.]+\]):\d{1,5}", str(endpoint)):
            raise ValueError("bad endpoint")
        lines.append(f"endpoint={endpoint}")
    if len(lines) == 3:
        raise ValueError("no endpoint")
    lines.append(f"keepalive={KEEPALIVE_S}")
    return "\n".join(lines) + "\n"


def set_command(config: str) -> str:
    """Camera command: keep the config and restart the link (each line is checked again on the camera)."""
    lines = [line for line in str(config).splitlines() if line]
    if not lines or any("'" in line or "\\" in line for line in lines):
        raise ValueError("bad config")
    quoted = " ".join(f"'{line}'" for line in lines)
    return f"printf '%s\\n' {quoted} | /usr/bin/uhwg set && /usr/bin/uhwg restart"


PUBKEY_COMMAND = "/usr/bin/uhwg pubkey"
CAMERA_CONFIG = "/etc/uhyliant/wg.conf"
STATUS_COMMAND = "/usr/bin/uhwg status"


def parse_status(text) -> dict:
    """uhwg status: {pub, address, state: none/down/up, endpoint, handshake (s, -1 never), rx, tx}."""
    out = {}
    for line in str(text or "").splitlines():
        key, sep, value = line.partition("=")
        if sep and key in ("pub", "address", "state", "endpoint", "handshake", "rx", "tx"):
            out[key] = value.strip()
    for key in ("handshake", "rx", "tx"):
        try:
            out[key] = int(out[key])
        except (KeyError, ValueError):
            out.pop(key, None)
    return out


# --- can the drones reach this PC from the internet? -------------------------------------------------------------
REACH_TEXT = {
    "public": "Цей ПК має білу адресу: дрони з’єднуються з ним через інтернет.",
    "upnp": "Роутер сам відкрив порт {port}: дрони з’єднуються з цим ПК через інтернет.",
    "manual": "Роутер не відкрив порт сам. Перешліть UDP-порт {port} на {lan} у налаштуваннях роутера (або увімкніть"
    " там UPnP) — тоді дрони з’єднаються через інтернет.",
    "ipv6": "Дрони з’єднуються з цим ПК через IPv6 (адреса IPv4 тут спільна).",
    "cgnat": "Цей ПК недосяжний з інтернету — польоти через SIM/Starlink з ним неможливі. Що зробити: інший інтернет"
    " з білою IPv4 або з IPv6, роутер з UPnP, або зробити сервером групи інший ПК. Польоти в локальній мережі"
    " працюють.",
    "no-internet": "На цьому ПК немає інтернету — польоти лише в локальній мережі.",
}
REACH_OK = ("public", "upnp", "ipv6")


def reachability(port, upnp, public_ip, lan_ip, ipv6=lambda: "") -> dict:
    """{state, message, ok, endpoints}: how a drone reaches this hub (endpoints in the order the camera tries them:
    public IPv4, IPv6, then the LAN address for flights at home). Opens the port on the router itself (UPnP)."""
    import push_video as pv

    seen, router, lan = public_ip() or "", upnp.external_ip() or "", lan_ip() or ""
    v6 = ""
    try:
        v6 = ipv6() or ""
    except OSError:
        v6 = ""
    v4_endpoint = ""
    if not seen:
        state = "ipv6" if v6 else "no-internet"
    elif lan == seen:
        state, v4_endpoint = "public", seen
    elif router and router == seen and pv.is_public_ipv4(router):
        forwarded = upnp.forward_udp(port, lan, "FPV Uhyliant WireGuard")
        state, v4_endpoint = ("upnp" if forwarded else "manual"), seen
    elif router:  # the router's own address is not the one the internet sees: a shared (CGNAT) address
        state = "ipv6" if v6 else "cgnat"
    else:  # no UPnP router answered: a port forwarded by hand may still work
        state, v4_endpoint = "manual", seen
    if state == "manual" and v6:
        state = "ipv6"
    endpoints = []
    if v4_endpoint:
        endpoints.append(f"{v4_endpoint}:{port}")
    if v6:
        endpoints.append(f"[{v6}]:{port}")
    if lan:
        endpoints.append(f"{lan}:{port}")
    return {
        "state": state,
        "ok": state in REACH_OK,
        "message": REACH_TEXT[state].format(port=port, lan=lan or "цей ПК"),
        "endpoints": endpoints,
        "publicIp": seen,
        "ipv6": v6,
        "lan": lan,
    }


# --- the hub itself -----------------------------------------------------------------------------------------------
ELEVATED_SCRIPT = r"""
param([string]$Msi, [string]$UserSid, [string]$Apply)
$ErrorActionPreference = 'Stop'
if ($UserSid -notmatch '^S-1-5-21-[0-9-]+$') { exit 14 }
if ($Msi) {
  $p = Start-Process msiexec -ArgumentList @('/i', "`"$Msi`"", '/qn', '/norestart', 'DO_NOT_LAUNCH=1') -Wait -PassThru
  if ($p.ExitCode -ne 0 -and $p.ExitCode -ne 3010) { exit 10 }
}
$wg = Join-Path $env:ProgramFiles 'WireGuard\wg.exe'
if (-not (Test-Path -LiteralPath $wg)) { exit 11 }
$base = Join-Path $env:ProgramData 'FPV-Uhyliant\wireguard'
$hub = Join-Path $base 'hub'
$req = Join-Path $base 'request'
New-Item -ItemType Directory -Force -Path $hub, $req | Out-Null
# The hub's private key: SYSTEM and administrators only. The station writes only public data into «request».
& icacls $hub /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
& icacls $req /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "*${UserSid}:(OI)(CI)M" | Out-Null
$key = Join-Path $hub 'hub.key'
if (-not (Test-Path -LiteralPath $key)) { & $wg genkey | Set-Content -NoNewline -Encoding ascii -LiteralPath $key }
(Get-Content -Raw -LiteralPath $key).Trim() | & $wg pubkey | Set-Content -Encoding ascii -LiteralPath (Join-Path $req 'hub.pub')
# The task's script lives where only administrators can change it.
$prog = Join-Path $env:ProgramFiles 'FPV-Uhyliant WireGuard'
New-Item -ItemType Directory -Force -Path $prog | Out-Null
Copy-Item -LiteralPath $Apply -Destination (Join-Path $prog 'apply.ps1') -Force
Get-NetFirewallRule -DisplayName 'FPV Uhyliant WireGuard' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName 'FPV Uhyliant WireGuard' -Direction Inbound -Protocol UDP -LocalPort 51847 -Action Allow -Profile Any | Out-Null
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + (Join-Path $prog 'apply.ps1') + '"')
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
Register-ScheduledTask -TaskName 'FPV Uhyliant WireGuard' -Action $action -Settings $settings -User 'SYSTEM' -RunLevel Highest -Force | Out-Null
# The pilot may start the task (nothing else): it only applies the cameras' public keys the station wrote.
$sched = New-Object -ComObject Schedule.Service
$sched.Connect()
$sched.GetFolder('\').GetTask('FPV Uhyliant WireGuard').SetSecurityDescriptor("D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;GRGX;;;$UserSid)", 0)
& powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $prog 'apply.ps1')
$state = Get-Content -Raw -LiteralPath (Join-Path $req 'state.txt') -ErrorAction SilentlyContinue
if ($state -notlike 'ok*') { exit 12 }
exit 0
"""

# Runs as SYSTEM (the task). Reads only «peer <key> <10.47.x.y>» lines; anything else stops it.
APPLY_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$base = Join-Path $env:ProgramData 'FPV-Uhyliant\wireguard'
$hub = Join-Path $base 'hub'
$req = Join-Path $base 'request'
$state = Join-Path $req 'state.txt'
try {
  $key = (Get-Content -Raw -LiteralPath (Join-Path $hub 'hub.key')).Trim()
  $peers = @()
  $seen = @{}
  $file = Join-Path $req 'peers.txt'
  if (Test-Path -LiteralPath $file) {
    foreach ($line in (Get-Content -LiteralPath $file -TotalCount 2000)) {
      if (-not $line.Trim()) { continue }
      if ($line -notmatch '^peer ([A-Za-z0-9+/]{43}=) 10\.47\.(\d{1,3})\.(\d{1,3})$') { throw 'bad line' }
      $a = [int]$Matches[2]; $b = [int]$Matches[3]
      if ($a -gt 255 -or $b -gt 255 -or $a -eq 0) { throw 'bad address' }
      if ($seen.ContainsKey($Matches[1])) { throw 'same key twice' }
      $seen[$Matches[1]] = 1
      $peers += , @($Matches[1], "10.47.$a.$b")
    }
  }
  $wgconf = "[Interface]`r`nPrivateKey = $key`r`nListenPort = 51847`r`n"
  foreach ($p in $peers) { $wgconf += "`r`n[Peer]`r`nPublicKey = $($p[0])`r`nAllowedIPs = $($p[1])/32`r`n" }
  $full = $wgconf.Replace("ListenPort = 51847`r`n", "ListenPort = 51847`r`nAddress = 10.47.0.1/16`r`n")
  $conf = Join-Path $hub 'uhhub.conf'
  $strip = Join-Path $hub 'uhhub.wg'
  Set-Content -Encoding ascii -LiteralPath $conf -Value $full
  Set-Content -Encoding ascii -LiteralPath $strip -Value $wgconf
  $exe = Join-Path $env:ProgramFiles 'WireGuard\wireguard.exe'
  $wg = Join-Path $env:ProgramFiles 'WireGuard\wg.exe'
  if (-not (Get-Service -Name 'WireGuardTunnel$uhhub' -ErrorAction SilentlyContinue)) {
    & $exe /installtunnelservice $conf
    for ($i = 0; $i -lt 40; $i++) {
      $s = Get-Service -Name 'WireGuardTunnel$uhhub' -ErrorAction SilentlyContinue
      if ($s -and $s.Status -eq 'Running') { break }
      Start-Sleep -Milliseconds 500
    }
  } else {
    $s = Get-Service -Name 'WireGuardTunnel$uhhub'
    if ($s.Status -ne 'Running') { Start-Service -Name 'WireGuardTunnel$uhhub' }
    & $wg syncconf uhhub $strip
    if ($LASTEXITCODE -ne 0) { throw 'syncconf failed' }
  }
  "ok $($peers.Count)" | Set-Content -Encoding ascii -LiteralPath $state
} catch {
  ('error ' + ($_.Exception.Message -replace '\s+', ' ')) | Set-Content -Encoding ascii -LiteralPath $state
}
"""

SETUP_RESULTS = {
    0: ("ready", "WireGuard налаштовано: дрони з нашою прошивкою можуть літати через інтернет."),
    -1: ("failed", "Windows не дала дозволу. Натисніть ще раз і погодьтеся («Так»)."),
    10: ("failed", "Встановлення WireGuard не завершилося. Спробуйте ще раз."),
    11: ("failed", "WireGuard не знайдено після встановлення. Спробуйте ще раз."),
    12: ("failed", "WireGuard встановлено, але хаб не запустився. Спробуйте ще раз або перезапустіть ПК."),
    14: ("failed", "Не вдалося визначити користувача Windows."),
    None: ("failed", "Не вдалося налаштувати WireGuard. Спробуйте ще раз."),
}


class WindowsHub:
    """WireGuard for Windows as the hub (see the module's text)."""

    def __init__(self, env=None, run=subprocess.run, sleep=time.sleep, clock=time.monotonic):
        env = os.environ if env is None else env
        self._program = Path(env.get("ProgramFiles") or r"C:\Program Files")
        self._request = Path(env.get("ProgramData") or r"C:\ProgramData") / "FPV-Uhyliant" / "wireguard" / "request"
        self._run, self._sleep, self._clock = run, sleep, clock

    def installed(self) -> bool:
        return (self._program / "WireGuard" / "wireguard.exe").is_file() and (self._request / "hub.pub").is_file()

    def wireguard_present(self) -> bool:
        return (self._program / "WireGuard" / "wg.exe").is_file()

    def public_key(self) -> str:
        try:
            key = (self._request / "hub.pub").read_text(encoding="ascii").strip()
        except OSError:
            return ""
        return key if valid_key(key) else ""

    def apply(self, request_text: str) -> tuple[bool, str]:
        """Write the cameras' public keys and start the SYSTEM task; (ok, its answer)."""
        state = self._request / "state.txt"
        try:
            tmp = self._request / "peers.tmp"
            tmp.write_text(request_text, encoding="ascii")
            os.replace(tmp, self._request / "peers.txt")
            state.unlink(missing_ok=True)
        except OSError as exc:
            return False, f"request: {exc}"
        try:
            done = self._run(
                ["schtasks", "/run", "/tn", TASK],
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=_no_window(),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"task: {exc}"
        if done.returncode != 0:
            return False, "task refused"
        end = self._clock() + APPLY_WAIT_S
        while self._clock() < end:
            try:
                text = state.read_text(encoding="ascii", errors="ignore").strip()
            except OSError:
                text = ""
            if text:
                return text.startswith("ok"), text
            self._sleep(0.3)
        return False, "no answer"

    def setup(self, msi, run=None) -> int:
        """One elevated step (Windows asks once): installs WireGuard (msi, may be None) and the hub."""
        run = run or self._run
        sid = current_user_sid(run)
        folder = Path(tempfile.mkdtemp(prefix="FPV-Uhyliant-WG-"))
        script, apply = folder / "setup.ps1", folder / "apply.ps1"
        script.write_text(ELEVATED_SCRIPT, encoding="utf-8-sig")
        apply.write_text(APPLY_SCRIPT, encoding="utf-8-sig")
        args = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        args += ["-Msi", str(msi or ""), "-UserSid", sid, "-Apply", str(apply)]
        outer = (
            "$a = $env:FPV_WG_ARGS | ConvertFrom-Json; "
            "try { $p = Start-Process powershell -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList $a; "
            "exit $p.ExitCode } catch { exit -1 }"
        )
        quoted = ['"' + a.replace('"', "") + '"' if (" " in a or not a) else a for a in args]
        try:
            result = run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", outer],
                capture_output=True,
                text=True,
                timeout=900,
                env=dict(os.environ, FPV_WG_ARGS=json.dumps(quoted)),
                creationflags=_no_window(),
            )
            code = result.returncode
        except (OSError, subprocess.SubprocessError):
            code = -1
        finally:
            for path in (script, apply):
                path.unlink(missing_ok=True)
            try:
                folder.rmdir()
            except OSError:
                pass
        return code if code < 2**31 else code - 2**32


def current_user_sid(run=subprocess.run) -> str:
    try:
        done = run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_no_window(),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    match = re.search(r"(S-1-5-21-[0-9-]+)", done.stdout or "")
    return match.group(1) if match else ""


def signed_by_wireguard(path, run=subprocess.run) -> bool:
    import zerotier_setup

    script = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:FPV_WG_MSI; "
        "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject } else { 'INVALID' }"
    )
    try:
        result = run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=60,
            env=dict(os.environ, FPV_WG_MSI=str(path)),
            creationflags=_no_window(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    subject = (result.stdout or "").strip()
    return result.returncode == 0 and subject != "INVALID" and zerotier_setup.signer_organisation(subject) == SIGNER


class LinuxHub:
    """The same hub with the kernel's WireGuard (developer PCs, the CI's virtual-camera check; root needed). With a
    network namespace the tunnel lives there, so traffic to the cameras really goes through WireGuard on one host."""

    def __init__(self, folder: Path, netns: str = "", run=subprocess.run):
        self._folder, self._netns, self._run = Path(folder), netns, run

    def _cmd(self, *args, inside=True, stdin=None):
        prefix = ["ip", "netns", "exec", self._netns] if self._netns and inside else []
        return self._run([*prefix, *args], capture_output=True, text=True, input=stdin, timeout=20)

    def installed(self) -> bool:
        return (self._folder / "hub.key").is_file() and self._cmd("wg", "show", TUNNEL).returncode == 0

    def wireguard_present(self) -> bool:
        return self._cmd("wg", "--version", inside=False).returncode == 0

    def public_key(self) -> str:
        try:
            key = (self._folder / "hub.key").read_text().strip()
        except OSError:
            return ""
        done = self._cmd("wg", "pubkey", inside=False, stdin=key + "\n")
        return done.stdout.strip() if done.returncode == 0 and valid_key(done.stdout.strip()) else ""

    def setup(self, msi=None, run=None) -> int:
        self._folder.mkdir(parents=True, exist_ok=True)
        os.chmod(self._folder, 0o700)
        key = self._folder / "hub.key"
        if not key.is_file():
            done = self._cmd("wg", "genkey", inside=False)
            if done.returncode != 0:
                return 11
            key.write_text(done.stdout.strip() + "\n")
            os.chmod(key, 0o600)
        if self._cmd("wg", "show", TUNNEL).returncode != 0:
            steps = [("ip", "link", "add", TUNNEL, "type", "wireguard")]
            steps.append(("wg", "set", TUNNEL, "private-key", str(key), "listen-port", str(PORT)))
            if self._netns:
                self._cmd("ip", "netns", "add", self._netns, inside=False)
                steps.append(("ip", "link", "set", TUNNEL, "netns", self._netns))
            for step in steps:
                if self._cmd(*step, inside=False).returncode != 0:
                    return 12
            for step in (
                ("ip", "address", "add", f"{HUB_IP}/{NETWORK.prefixlen}", "dev", TUNNEL),
                ("ip", "link", "set", "up", "dev", TUNNEL),
            ):
                if self._cmd(*step).returncode != 0:
                    return 12
        return 0

    def apply(self, request_text: str) -> tuple[bool, str]:
        wanted = {}
        for line in request_text.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[0] == "peer" and valid_key(parts[1]) and PeerBook._ours(parts[2]):
                wanted[parts[1]] = parts[2]
        done = self._cmd("wg", "show", TUNNEL, "peers")
        if done.returncode != 0:
            return False, "no tunnel"
        for key in done.stdout.split():
            if key not in wanted:
                self._cmd("wg", "set", TUNNEL, "peer", key, "remove")
        for key, ip in wanted.items():
            if self._cmd("wg", "set", TUNNEL, "peer", key, "allowed-ips", f"{ip}/32").returncode != 0:
                return False, "peer refused"
        return True, f"ok {len(wanted)}"

    def latest_handshakes(self) -> dict:
        done = self._cmd("wg", "show", TUNNEL, "latest-handshakes")
        out = {}
        for line in done.stdout.splitlines() if done.returncode == 0 else ():
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                out[parts[0]] = int(parts[1])
        return out


# --- the station's runtime ----------------------------------------------------------------------------------------
class WireGuardHub(QObject):
    """What the rest of the station uses: the hub's state for «Зв’язок», camera configs for «Підготовка камери»,
    «Втрачено». state: "absent" (WireGuard not set up), "installing", "ready", "failed", "member" (this station is a
    group member: the group's server station is the hub), "unsupported"."""

    changed = Signal()
    _done = Signal(str, str)
    _reached = Signal("QVariantMap")

    def __init__(
        self,
        peers_path=None,
        backend=None,
        member=lambda: False,
        download=None,
        verify=signed_by_wireguard,
        reach=None,
        run_async=True,
        timer=True,
        platform=None,
    ):
        super().__init__()
        self._platform = platform or sys.platform
        self._backend = backend if backend is not None else (WindowsHub() if self._platform == "win32" else None)
        self._book = PeerBook(peers_path)
        self._member = member
        self._download = download or _http_download
        self._verify = verify
        self._reach_fn = reach or (lambda: _default_reach())
        self._run_async = run_async
        self._busy = False
        self._state = ""
        self._message = ""
        self._reach: dict = {}
        self._reach_busy = False
        self._apply_lock = threading.Lock()
        self._done.connect(self._finish)
        self._reached.connect(self._reach_done)
        self._timer = QTimer(self)
        self._timer.setInterval(REACH_EVERY_S * 1000)
        self._timer.timeout.connect(self.checkReach)
        if timer:
            self._timer.start()
            QTimer.singleShot(5000, self.checkReach)

    # --- QML ---
    @Property(str, notify=changed)
    def state(self):
        if self._member():
            return "member"
        if self._state in ("installing", "failed"):
            return self._state
        if self._backend is None:
            return "unsupported"
        return "ready" if self._backend.installed() else "absent"

    @Property(str, notify=changed)
    def message(self):
        if self._message:
            return self._message
        return {
            "member": "Хаб WireGuard — ПК сервера групи.",
            "absent": "WireGuard ще не налаштовано: дрони з нашою прошивкою літають лише в локальній мережі.",
            "unsupported": "Хаб WireGuard працює лише на Windows.",
        }.get(self.state, "")

    @Property("QVariantMap", notify=changed)
    def reach(self):
        return dict(self._reach)

    @Property(bool, constant=True)
    def canInstall(self):
        return self._platform == "win32"

    @Property(str, constant=True)
    def hubAddress(self):
        return HUB_IP

    @Slot(str, result=str)
    def addressFor(self, camera_id):
        return self._book.address_of(camera_id)

    # --- the station ---
    def ready(self) -> bool:
        return self.state == "ready"

    def address_of(self, camera_id) -> str:
        return self._book.address_of(camera_id)

    def hub_key(self) -> str:
        return self._backend.public_key() if self._backend is not None and self.ready() else ""

    def endpoints(self) -> list:
        """The hub's addresses for the cameras; before the first reach check only this PC's LAN address."""
        points = list(self._reach.get("endpoints") or [])
        if not points:
            import push_video as pv

            lan = pv.lan_address()
            points = [f"{lan}:{PORT}"] if lan else []
        return points

    def signature(self) -> str:
        """What a camera's config depends on (the hub's key and addresses): a change = cameras told again."""
        text = self.hub_key() + "|" + ",".join(self.endpoints())
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    def camera_config(self, camera_id, camera_key, endpoints=None) -> str:
        """Add the camera to the hub (any thread; blocks until the hub took it) and return its uhwg config; "" when
        the hub is not ready or did not take it."""
        hub = self.hub_key()
        points = list(endpoints if endpoints is not None else self.endpoints())
        if not hub or not points:
            return ""
        try:
            address = self._book.put(camera_id, camera_key)
            config = camera_config(address, hub, points)
        except ValueError:
            return ""
        ok, _ = self._apply()
        return config if ok else ""

    def remove(self, camera_id) -> bool:
        """«Втрачено» / a camera forgotten: its key off the hub (any thread)."""
        if not self._book.remove(camera_id):
            return False
        if self._backend is not None and self._backend.installed():
            return self._apply()[0]
        return True

    def _apply(self):
        with self._apply_lock:
            if self._backend is None:
                return False, "no hub"
            return self._backend.apply(self._book.request_text())

    @Slot()
    def install(self):
        """One «Так» from Windows: WireGuard for Windows (signed by WireGuard LLC) and the hub."""
        if self._busy or self._backend is None or self._member():
            return
        self._busy = True
        self._state, self._message = "installing", "Завантажую WireGuard з офіційного сайту…"
        self.changed.emit()

        def work():
            target = None
            try:
                if not self._backend.wireguard_present():
                    target = Path(tempfile.gettempdir()) / f"FPV-Uhyliant-wireguard-{WG_VERSION}.msi"
                    try:
                        self._download(INSTALLER_URL, target)
                    except OSError:
                        self._done.emit("failed", "Не вдалося завантажити WireGuard. Перевірте інтернет.")
                        return
                    if not self._verify(target):
                        self._done.emit("failed", "Файл не підписаний WireGuard — його не запущено.")
                        return
                self._done.emit("installing", "Налаштовую хаб WireGuard. Windows попросить дозвіл — натисніть «Так».")
                code = self._backend.setup(target)
                if code == 0 and self._book.items():
                    self._apply()
                self._done.emit(*SETUP_RESULTS.get(code, SETUP_RESULTS[None]))
            finally:
                if target is not None:
                    Path(target).unlink(missing_ok=True)

        if self._run_async:
            threading.Thread(target=work, name="wireguard-setup", daemon=True).start()
        else:
            work()

    def _finish(self, state, message):
        if state != "installing":
            self._busy = False
        self._state = "" if state == "ready" else state
        self._message = "" if state == "ready" else message
        self.changed.emit()
        if state == "ready":
            self.checkReach()

    @Slot()
    def checkReach(self):
        """Is this hub reachable from the internet (and the router's port open)? Only once the hub is set up."""
        if self._reach_busy or not self.ready():
            return
        self._reach_busy = True

        def work():
            try:
                result = self._reach_fn()
            except Exception:  # noqa: BLE001 - shown as «no internet», checked again later
                result = {"state": "no-internet", "ok": False, "message": REACH_TEXT["no-internet"], "endpoints": []}
            self._reached.emit(result)

        if self._run_async:
            threading.Thread(target=work, name="wireguard-reach", daemon=True).start()
        else:
            work()

    def _reach_done(self, result):
        self._reach_busy = False
        self._reach = dict(result)
        self.changed.emit()


def _default_reach():
    import ipv6_check
    import push_video as pv

    return reachability(PORT, pv.Upnp(), pv.public_ip_https, pv.lan_address, ipv6_check.pc_address)


def _http_download(url, target):
    import urllib.request

    from version import VERSION

    request = urllib.request.Request(url, headers={"User-Agent": "FPV-Uhyliant/" + VERSION})
    with urllib.request.urlopen(request, timeout=120) as response, open(target, "wb") as out:
        while True:
            chunk = response.read(1 << 16)
            if not chunk:
                break
            out.write(chunk)
