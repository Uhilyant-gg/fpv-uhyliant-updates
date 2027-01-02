"""The PCs of a scenario: this one, and others over SSH. Which they are says a file outside the repository,
%LOCALAPPDATA%\\FPV-Uhyliant\\test-day\\pcs.json (README_UA.md has an example); without it only this PC is checked.

Another PC is reached with a key and its host key already known (``alias`` in ``known_hosts``), so it is recognised at
any address: the saved one first, then every SSH server of this home network. A window can be opened there only from the
desktop session of the person signed in, so a job that starts a station goes through that PC's own scheduled task
(``task``), which runs the file ``startFile``: for the few seconds of the start that file holds our command, then its own
text again. What only reads runs straight over SSH.
"""

from __future__ import annotations

import ast
import base64
import ipaddress
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_day import pc, probe

TOOLS = Path(__file__).resolve().parents[1]
PLACES = (TOOLS / "test_day", TOOLS, TOOLS / "trial_station", TOOLS.parent / "src" / "app")


def _with_its_modules(first) -> tuple[Path, ...]:
    """``first`` and every file of the project it needs to start, whatever those modules import later on."""
    found = [first]
    for file in found:
        for node in ast.parse(file.read_text(encoding="utf-8")).body:
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            own = (next((p / f"{n}.py" for p in PLACES if (p / f"{n}.py").is_file()), None) for n in names)
            found += [f for f in dict.fromkeys(own) if f and f not in found]
    return tuple(found)


KIT = _with_its_modules(TOOLS / "test_day" / "probe.py")
SPARE_S = 150  # a job's own waits beside its measuring: the late look into Windows' log, closing, copying


class Unreachable(Exception):
    """This PC cannot be checked now, and why (in Ukrainian, for the report)."""


def settings_file() -> Path:
    return pc.station_base() / "test-day" / "pcs.json"


def load(path=None) -> dict:
    path = Path(path) if path else settings_file()
    try:
        found = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        found = {}
    except (OSError, ValueError) as error:
        raise SystemExit(f"Файл налаштувань не читається: {path} ({type(error).__name__})") from error
    found.setdefault("pcs", [{"name": "цей ПК"}])
    return found


def make(cfg):
    return Remote(cfg) if cfg.get("ssh") else Local(cfg)


def limit(job) -> float:
    """How long a job may take at most, s."""
    if job["do"] == "watch":
        return job["seconds"] + (job.get("waitFlight") or 0) + SPARE_S
    return (job.get("cycles") or 1) * ((job.get("cameraWithin") or 0) + 240) + SPARE_S


class Local:
    def __init__(self, cfg):
        self.cfg, self.name = cfg, cfg.get("name") or "цей ПК"
        self.offset = 0.0  # its clock minus this PC's, s

    def prepare(self):
        pass

    def folder(self) -> Path:
        return Path(self.cfg.get("folder") or pc.station_base() / "test-day" / "kit")

    def do(self, job) -> dict:
        with tempfile.TemporaryDirectory(prefix="uh-scenario-") as place:
            file = Path(place) / "job.json"
            file.write_text(json.dumps(job | {"folder": str(self.folder())}), encoding="utf-8")
            try:
                done = subprocess.run(
                    [sys.executable, str(KIT[0]), str(file)],
                    capture_output=True,
                    timeout=limit(job),
                    env=dict(os.environ, PYTHONUTF8="1"),
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except subprocess.TimeoutExpired:
                return {"notRun": "перевірка не вклалась у свій час"}
        return answer(done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace"))


def answer(text, errors="") -> dict:
    for line in reversed(text.splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    last = (errors.strip().splitlines() or ["без відповіді"])[-1]
    return {"notRun": f"перевірка не відповіла: {probe.hide(last)}"}


def quoted(text) -> str:
    """A PowerShell string that means exactly ``text``."""
    return "'" + str(text).replace("'", "''") + "'"


def ssh_servers() -> list[str]:
    """Addresses of this PC's own small networks where something listens on port 22."""
    import psutil

    own, places = set(), set()
    for addresses in psutil.net_if_addrs().values():
        for a in addresses:
            if a.family == socket.AF_INET and a.netmask and ipaddress.ip_address(a.address).is_private:
                own.add(a.address)
                net = ipaddress.ip_network(f"{a.address}/{a.netmask}", strict=False)
                # A bigger network: only the 254 addresses around this PC.
                places.add(net if net.prefixlen >= 24 else ipaddress.ip_network(f"{a.address}/24", strict=False))

    def open_(address):
        try:
            with socket.create_connection((address, 22), timeout=1.5):
                return address
        except OSError:
            return None

    hosts = [str(h) for net in places for h in net.hosts() if str(h) not in own]
    with ThreadPoolExecutor(256) as pool:
        return [a for a in pool.map(open_, hosts) if a]


class Remote:
    def __init__(self, cfg):
        self.cfg, self.name = cfg, cfg.get("name") or "другий ПК"
        self.ssh, self.offset, self.address = cfg["ssh"], 0.0, ""

    def _options(self) -> list[str]:
        s = self.ssh
        out = ["-i", os.path.expanduser(s["key"]), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes"]
        out += ["-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=yes", "-o", "ServerAliveInterval=5"]
        out += ["-o", f"UserKnownHostsFile={os.path.expanduser(s['knownHosts'])}"]
        return out + (["-o", f"HostKeyAlias={s['alias']}"] if s.get("alias") else [])

    def _call(self, program, args, timeout, **more):
        try:
            return subprocess.run(
                [shutil.which(program) or program, *self._options(), *args],
                capture_output=True,
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                **more,
            )
        except subprocess.TimeoutExpired as error:
            raise Unreachable("не відповів вчасно") from error
        except OSError as error:
            raise Unreachable("на цьому ПК немає програми ssh") from error

    def shell(self, script, timeout=60) -> str:
        head = '$ProgressPreference="SilentlyContinue";$ErrorActionPreference="Stop";'
        head += "[Console]::OutputEncoding=[Text.Encoding]::UTF8\n"
        code = base64.b64encode((head + script).encode("utf-16le")).decode()
        done = self._call(
            "ssh",
            [f"{self.ssh['user']}@{self.address}", f"powershell -NoProfile -NonInteractive -EncodedCommand {code}"],
            timeout,
            stdin=subprocess.DEVNULL,
        )
        text = done.stdout.decode("utf-8", "replace")
        if done.returncode == 255:
            raise Unreachable("зв’язок SSH обірвався")
        if done.returncode:
            raise Unreachable(probe.hide((text.strip().splitlines() or ["команда не вдалась"])[-1]))
        return text

    def prepare(self):
        """Finds the PC, puts the kit there and compares the clocks."""
        for address in filter(None, [self.ssh.get("address")]):
            if self._mine(address):
                self.address = address
        if not self.address:
            self.address = next((a for a in ssh_servers() if self._mine(a)), "")
        if not self.address:
            raise Unreachable("не знайдено в домашній мережі (вимкнений, спить або в іншій мережі)")
        folder = self.folder()
        self.shell(f"New-Item -ItemType Directory -Force {quoted(folder)} | Out-Null")
        self._put(KIT)
        self.offset = self._clock()

    def _put(self, files):
        target = f"{self.ssh['user']}@{self.address}:{self.folder()}/"
        if self._call("scp", ["-q", *map(str, files), target], 60).returncode:
            raise Unreachable("не вдалося скопіювати набір перевірки")

    def _mine(self, address) -> bool:
        try:
            return self._call("ssh", [f"{self.ssh['user']}@{address}", "hostname"], 12).returncode == 0
        except Unreachable:
            return False

    def folder(self) -> str:
        return self.cfg["folder"].replace("\\", "/").rstrip("/") + "/kit"

    def _python(self) -> str:
        return quoted(self.cfg.get("python") or "python")

    def _clock(self) -> float:
        """The quickest of several questions decides: half of its way is the most the answer may be wrong by."""
        script = f"& {self._python()} {quoted(self.folder() + '/probe.py')} clock"
        code = base64.b64encode(script.encode("utf-16le")).decode()
        process = subprocess.Popen(
            [shutil.which("ssh") or "ssh", *self._options(), f"{self.ssh['user']}@{self.address}"]
            + [f"powershell -NoProfile -EncodedCommand {code}"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        found = []
        try:
            for _ in range(6):
                sent = time.time()
                process.stdin.write("?\n")
                process.stdin.flush()
                theirs, back = float(process.stdout.readline()), time.time()
                found.append((back - sent, theirs - (sent + back) / 2))
        except (OSError, ValueError):
            pass
        finally:
            process.kill()
            process.wait()
        return min(found)[1] if found else 0.0

    def do(self, job) -> dict:
        folder = self.folder()
        job = job | {"folder": folder}
        if job["do"] != "watch":
            if not self.cfg.get("task") or not self.cfg.get("startFile"):
                return {"notRun": "у налаштуваннях немає завдання, яке відкриває вікна на тому ПК"}
            desk = {key: self.cfg[key] for key in ("task", "startFile")}
            job = {"do": "desk", "folder": folder, "limit": limit(job), "job": job} | desk
        with tempfile.TemporaryDirectory(prefix="uh-scenario-") as place:
            file = Path(place) / "job.json"
            file.write_text(json.dumps(job), encoding="utf-8")
            self._put([file])
        run = f"$env:PYTHONUTF8='1'; & {self._python()} {quoted(folder + '/probe.py')} {quoted(folder + '/job.json')}"
        try:
            return answer(self.shell(run, limit(job.get("job", job)) + 60))
        except Unreachable as error:
            return {"notRun": str(error)}
