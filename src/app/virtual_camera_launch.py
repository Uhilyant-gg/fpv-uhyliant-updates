"""«Камера-симулятор → Запустити»: the station starts the virtual camera (tools/virtual_camera) by itself.

Owner, 2026-12-05: the station launches it, the PILOT adds it the normal way (search / «Вказати IP»), like a real
camera. Only when the station runs from the project folder (developer PC, option «Б»): the camera's code is never
packaged. It lives in its own WSL distro «Uhyliant-Camera» (option «А»): a clean Ubuntu base downloaded once (pinned,
SHA-256 checked), the owner's own Ubuntu is never touched. Root inside WSL needs no password.

Steps, each said on the screen: WSL there? (else one line + «Встановити WSL», one Windows «Так», then a restart) →
the distro (download, `wsl --import`) → its packages (python3, paramiko, iproute2, busybox, procps) → the agent's
builds (tools/build_agent.py) → the camera, detached (it outlives the station window), its address from its log →
running while /vcam/state answers. «Зупинити» = SIGTERM inside the distro; «Скинути до заводського» = «скинути».
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import virtual_camera_link

DISTRO = "Uhyliant-Camera"
BASE_URL = "https://cdimage.ubuntu.com/ubuntu-base/releases/24.04/release/ubuntu-base-24.04.5-base-amd64.tar.gz"
BASE_SHA256 = "e77b6f10c2590cef872b33ee9f635a0e3fd1f57fb074c0e52b5c7f56147a0c86"
PACKAGES = "python3 python3-paramiko iproute2 busybox procps qemu-user-static"  # qemu: the station's ARM ZeroTier
READY_CHECK = "command -v python3 && python3 -c 'import paramiko' && command -v ip && command -v busybox && command -v pkill && command -v qemu-arm-static"
STATE_DIR = "/var/lib/uh-virtual-camera"
STARTED_RE = re.compile(r"Віртуальна камера працює: (\d+\.\d+\.\d+\.\d+)")
WATCH_MS = 3000  # the camera's state while it runs (or is starting)
IDLE_MS = 30000  # and while it does not
START_TIMEOUT_S = 90
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools"
DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FPV-Uhyliant" / "virtual-camera"


def source_checkout(repo: Path = REPO) -> bool:
    """Only from the project folder (owner, option «Б»): never in the installed station."""
    return not getattr(sys, "frozen", False) and (repo / "tools" / "virtual_camera" / "__main__.py").is_file()


def _text(raw: bytes) -> str:
    """wsl.exe prints UTF-16 unless WSL_UTF8=1; either way plain text."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or raw.count(b"\0") > len(raw) // 4:
        return raw.decode("utf-16-le", "replace").replace("\ufeff", "").replace("\0", "")
    return raw.decode("utf-8", "replace").replace("\0", "")


def wsl(args, timeout=60, runner=subprocess.run):
    """(code, text) of wsl.exe; code -1 when wsl.exe is missing or did not finish."""
    env = dict(os.environ, WSL_UTF8="1")
    try:
        done = runner(["wsl.exe", *args], capture_output=True, timeout=timeout, env=env, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as error:
        return -1, str(error)
    return done.returncode, _text((done.stdout or b"") + (done.stderr or b""))


def wsl_ready(run=wsl) -> bool:
    if not shutil.which("wsl.exe") and run is wsl:
        return False
    code, _ = run(["--status"], 30)
    return code == 0


def distros(run=wsl, running=False) -> list[str]:
    code, out = run(["-l", "-q", *(["--running"] if running else [])], 30)
    return [line.strip() for line in out.splitlines() if line.strip()] if code == 0 else []


def last_address(log: Path) -> str:
    """The camera's address from its own log («Віртуальна камера працює: 172.x.x.x»)."""
    try:
        found = STARTED_RE.findall(log.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""
    return found[-1] if found else ""


def wsl_path(path: Path) -> str:
    """C:\\a\\b → /mnt/c/a/b (the distro's default automount)."""
    text = str(path).replace("\\", "/")
    if not (len(text) > 1 and text[1] == ":"):
        text = str(path.resolve()).replace("\\", "/")
    if len(text) > 1 and text[1] == ":":
        return f"/mnt/{text[0].lower()}{text[2:]}"
    return text


def camera_command(tools: Path, fresh: bool) -> str:
    return f"cd '{wsl_path(tools)}' && exec python3 -m virtual_camera --no-console --state {STATE_DIR}" + (
        " --fresh" if fresh else ""
    )


class VirtualCameraLauncher(QObject):
    """QML: simulatorLauncher. States: unavailable, idle, no_wsl, installing_wsl, restart, preparing, starting,
    running, stopping, error."""

    changed = Signal()
    _step = Signal(str, str, float)  # state, line, progress (-1 = no figure)
    _found = Signal(str, object)  # host, /vcam/state or None

    def __init__(
        self,
        parent=None,
        *,
        available=None,
        run=wsl,
        fetch=virtual_camera_link.fetch_state,
        send=virtual_camera_link.send_command,
        data=DATA,
        tools=TOOLS,
        run_async=True,
        popen=subprocess.Popen,
        download=None,
        build=None,
        port_open=None,
    ):
        super().__init__(parent)
        self._available = source_checkout() if available is None else bool(available)
        self._run, self._fetch, self._send = run, fetch, send
        self._data, self._tools = Path(data), Path(tools)
        self._async, self._popen = run_async, popen
        self._download = download or self._download_base
        self._build = build or self._build_agent
        self._port_open = port_open or _port_open
        self._state = "idle" if self._available else "unavailable"
        self._line = ""
        self._progress = -1.0
        self._host = ""
        self._camera: dict | None = None
        self._busy = False
        self._started_at = 0.0
        self._external = False  # started another way (tools/virtual_camera/start.ps1): stopped there
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)
        self._step.connect(self._take_step)
        self._found.connect(self._take_found)

    # --- what QML sees ---
    @Property(bool, notify=changed)
    def available(self):
        return self._available

    @Property(str, notify=changed)
    def state(self):
        return self._state

    @Property(str, notify=changed)
    def line(self):
        return self._line

    @Property(float, notify=changed)
    def progress(self):
        return self._progress

    @Property(str, notify=changed)
    def host(self):
        """The running simulator's address (searched by «Пошук», suggested in «Вказати IP»)."""
        return self._host if self._state == "running" else ""

    @Property(bool, notify=changed)
    def busy(self):
        return self._state in ("installing_wsl", "preparing", "starting", "stopping")

    def running_host(self) -> str:
        return self.host

    # --- lifecycle ---
    def start(self):
        if self._available:
            self.refresh()

    def stop(self):
        self._timer.stop()

    def _set(self, state, line="", progress=-1.0):
        if (state, line, progress) != (self._state, self._line, self._progress):
            self._state, self._line, self._progress = state, line, progress
            self.changed.emit()

    def _take_step(self, state, line, progress):
        self._set(state, line, progress)
        if state in ("starting", "running", "idle", "error", "no_wsl", "restart"):
            self._timer.start(WATCH_MS if state in ("starting", "running") else IDLE_MS)

    def _thread(self, work):
        if self._async:
            threading.Thread(target=work, name="virtual-camera", daemon=True).start()
        else:
            work()

    @Slot()
    def refresh(self):
        """Is the camera there? (after a station restart too: the address comes from its log)."""
        self._timer.stop()
        if not self._available or self._busy or (self.busy and self._state != "starting"):
            return
        host = self._host or last_address(self._data / "camera.log")
        if not host and self._state == "starting" and (failure := self._log_failure()):
            self._take_step("error", "Камера не запустилась: " + failure, -1.0)
            return
        if not host:
            if self._state in ("running", "starting") and not self._starting_late():
                self._timer.start(WATCH_MS)
                return
            self._timer.start(IDLE_MS)
            return
        self._busy = True

        def work():
            try:
                self._found.emit(host, self._fetch(host))
            finally:
                self._busy = False

        self._thread(work)

    def _starting_late(self):
        return self._state == "starting" and time.monotonic() - self._started_at > START_TIMEOUT_S

    def _take_found(self, host, state):
        if state is not None:
            self._host, self._camera = host, state
            login = "заводський пароль" if state.get("factoryLogin") else "пароль станції"
            way = " · запущена не станцією" if self._external else ""
            self._take_step("running", f"Працює: {host} · {login}{way}", -1.0)
            return
        if self._state == "starting" and (failure := self._log_failure()):
            self._host = ""
            self._take_step("error", "Камера не запустилась: " + failure, -1.0)
            return
        if self._state == "starting" and not self._starting_late():
            self._timer.start(WATCH_MS)
            return
        if self._state == "starting":
            self._host = ""
            self._take_step("error", "Камера не запустилась за 90 с: журнал у " + str(self._data / "camera.log"), -1.0)
            return
        if self._state == "running":
            self._host, self._camera = "", None
            self._take_step("idle", "Камера-симулятор зупинилась", -1.0)
            return
        self._timer.start(IDLE_MS)

    # --- actions ---
    @Slot()
    @Slot(bool)
    def launch(self, fresh=False):
        if not self._available or self.busy or self._state == "running":
            return
        self._set("preparing", "Перевіряю WSL…", -1.0)
        self._thread(lambda: self._prepare_and_start(bool(fresh)))

    def _prepare_and_start(self, fresh):
        try:
            if not wsl_ready(self._run):
                self._step.emit("no_wsl", "Немає WSL (Linux у Windows): камера-симулятор працює в ньому.", -1.0)
                return
            if DISTRO not in distros(self._run):
                self._make_distro()
            self._step.emit("preparing", "Ставлю програми камери в «Uhyliant-Camera»…", -1.0)
            code, out = self._run(
                [
                    "-d",
                    DISTRO,
                    "-u",
                    "root",
                    "--",
                    "sh",
                    "-c",
                    f"({READY_CHECK}) >/dev/null 2>&1 || "
                    f"(apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "
                    f"{PACKAGES})",
                ],
                900,
            )
            if code != 0:
                raise RuntimeError("не вдалося поставити програми камери: " + out.strip()[-300:])
            self._build()
            # One WSL network for all distros: a camera started another way (start.ps1) holds its ports already.
            if other := self._camera_elsewhere():
                self._host, self._external = other, True
                self._found.emit(other, self._fetch(other))
                return
            self._external = False
            self._step.emit("preparing", "Запускаю камеру…", -1.0)
            self._spawn(fresh)
            self._started_at = time.monotonic()
            self._step.emit("starting", "Камера вмикається…", -1.0)
        except Exception as error:  # noqa: BLE001 - said on the screen
            self._step.emit("error", f"Не вдалося: {error}", -1.0)

    def _camera_elsewhere(self) -> str:
        code, out = self._run(["-d", DISTRO, "-u", "root", "--", "ip", "-o", "-4", "addr", "show", "eth0"], 30)
        found = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/", out) if code == 0 else None
        if not found:
            return ""
        if self._fetch(found.group(1)) is not None:
            return found.group(1)
        busy = [port for port in (22, 80, 554, virtual_camera_link.ADMIN_PORT) if self._port_open(found.group(1), port)]
        if busy:  # an older virtual camera or another program: ours could not start there
            raise RuntimeError(
                f"порти {', '.join(map(str, busy))} у WSL ({found.group(1)}) вже зайняті іншою програмою "
                "(стара віртуальна камера?). Вимкніть її й натисніть ще раз."
            )
        return ""

    def _log_failure(self) -> str:
        """The camera quit at once (no root, ports taken, Python error): its last words."""
        try:
            lines = (self._data / "camera.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()
        except OSError:
            return ""
        if any(word in line for line in lines for word in ("Traceback", "Error", "Помилка", "Потрібн", "вже працює")):
            return lines[-1][-300:]
        return ""

    def _make_distro(self):
        self._data.mkdir(parents=True, exist_ok=True)
        archive = self._data / BASE_URL.rsplit("/", 1)[1]
        if not archive.is_file() or _sha256(archive) != BASE_SHA256:
            self._download(archive)
            if _sha256(archive) != BASE_SHA256:
                archive.unlink(missing_ok=True)
                raise RuntimeError("завантажений Ubuntu пошкоджений (SHA-256 не той)")
        self._step.emit("preparing", "Створюю «Uhyliant-Camera» у WSL…", -1.0)
        (self._data / "distro").mkdir(parents=True, exist_ok=True)
        code, out = self._run(["--import", DISTRO, str(self._data / "distro"), str(archive), "--version", "2"], 600)
        if code != 0:
            raise RuntimeError("WSL не створив «Uhyliant-Camera»: " + out.strip()[-300:])

    def _download_base(self, target: Path):
        part = target.with_suffix(".part")
        with urllib.request.urlopen(BASE_URL, timeout=30) as answer, open(part, "wb") as out:
            total = int(answer.headers.get("Content-Length") or 0)
            got = 0
            while chunk := answer.read(256 * 1024):
                out.write(chunk)
                got += len(chunk)
                if total:
                    mb = f"{got / 1e6:.0f} з {total / 1e6:.0f} МБ"
                    self._step.emit("preparing", f"Завантажую чистий Ubuntu для камери: {mb}", got / total)
        os.replace(part, target)

    def _build_agent(self):
        """The agent the station puts on the camera (ARM) and the one the virtual camera runs in its place (x86-64)."""
        arm = REPO / "src" / "app" / "agent" / "uhagent-armv7"
        x86 = REPO / "build" / "uhagent-x86_64"
        zerotier = REPO / "src" / "app" / "agent" / "zerotier-one-armv7"  # the station installs it on the camera
        if arm.is_file() and x86.is_file() and zerotier.is_file():
            return
        self._step.emit("preparing", "Збираю агента камери…", -1.0)
        flags = {"capture_output": True, "creationflags": NO_WINDOW, "cwd": str(REPO)}
        if subprocess.run([sys.executable, "-c", "import ziglang"], **flags).returncode != 0:
            subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "ziglang"], timeout=600, **flags)
        for extra in ([] if arm.is_file() else [[]]) + ([] if x86.is_file() else [["--x86"]]):
            done = subprocess.run([sys.executable, str(self._tools / "build_agent.py"), *extra], timeout=600, **flags)
            if done.returncode != 0:
                raise RuntimeError("не вдалося зібрати агента камери")
        if not zerotier.is_file():
            self._step.emit("preparing", "Збираю ZeroTier для камери (кілька хвилин, один раз)…", -1.0)
            done = subprocess.run([sys.executable, str(self._tools / "build_zerotier.py")], timeout=1800, **flags)
            if done.returncode != 0:
                raise RuntimeError("не вдалося зібрати ZeroTier для камери")

    def _spawn(self, fresh):
        self._data.mkdir(parents=True, exist_ok=True)
        log = open(self._data / "camera.log", "w", encoding="utf-8")  # a new log: the old address is gone
        self._host = ""
        args = ["wsl.exe", "-d", DISTRO, "-u", "root", "--", "sh", "-c", camera_command(self._tools, fresh)]
        flags = NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
        env = dict(os.environ, WSL_UTF8="1", PYTHONUNBUFFERED="1")
        try:
            try:  # it outlives the station window
                self._popen(
                    args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=flags | breakaway, env=env
                )
            except OSError:
                self._popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=flags, env=env)
        finally:
            log.close()

    @Slot()
    def halt(self):
        """«Зупинити»."""
        if not self._available or self.busy:
            return
        if self._external:
            self._set(self._state, "Цю камеру запущено не станцією: вимкніть її в її вікні («вихід»).", -1.0)
            return
        self._set("stopping", "Вимикаю камеру…", -1.0)

        def work():
            self._run(["-d", DISTRO, "-u", "root", "--", "pkill", "-TERM", "-f", "python3 -m virtual_camera"], 30)
            self._host, self._camera = "", None
            self._step.emit("idle", "Камеру-симулятор вимкнено", -1.0)

        self._thread(work)

    @Slot()
    def factoryReset(self):
        """«Скинути до заводського»: no password (waits for its first setup, as the official OpenIPC firmware), no id,
        agent or guard (as a new camera)."""
        if self._state != "running":
            return
        host = self._host

        def work():
            answer = self._send(host, "скинути")
            self._step.emit("running", answer.strip() or "Скинуто до заводського стану", -1.0)

        self._thread(work)

    @Slot()
    def installWsl(self):
        """One Windows «Так» (UAC), then a restart of the PC."""
        if self._state != "no_wsl":
            return
        self._set("installing_wsl", "Встановлюю WSL: Windows спитає дозволу…", -1.0)

        def work():
            script = (
                "$p = Start-Process wsl.exe -ArgumentList '--install','--no-distribution' -Verb RunAs -Wait -PassThru;"
                " exit $p.ExitCode"
            )
            try:
                done = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", script],
                    capture_output=True,
                    timeout=1800,
                    creationflags=NO_WINDOW,
                )
                ok = done.returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            if ok:
                self._step.emit("restart", "WSL встановлено. Перезапустіть ПК, потім «Запустити» ще раз.", -1.0)
            else:
                self._step.emit("no_wsl", "WSL не встановився (немає дозволу Windows?). Спробуйте ще раз.", -1.0)

        self._thread(work)


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while chunk := source.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()
