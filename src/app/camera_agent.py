"""The drone's controls over IP through our camera agent (owner, 2026-12-03, R2D2 items 17 and 18).

radio → station (our Lua script, every channel) → UDP → the agent on the camera → the flight controller's
UART (MSP_SET_RAW_RC or MAVLink RC_CHANNELS_OVERRIDE), 50 times a second.

Safety, decided here and kept simple:
* off at every station start; switched on and off only on the ground (not armed);
* on only with the radio's channels through our script (all channels, exact positions) and a found
  flight-controller port speaking MSP or MAVLink;
* the agent's own failsafe on the camera, like a receiver's: «Без сигналу» (send nothing, the flight
  controller's own failsafe — recommended), «Тримати» (last channels for a second, then nothing),
  «Задані значення» (the positions the pilot saved);
* a fresh random key every time the agent is set up, written over SSH, kept only in memory;
* the station checks that the flight controller really takes the channels (its own RC read-back) and
  says what to change in the flight controller when it does not.
"""

from __future__ import annotations

import os
import socket
import struct
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from simulation import NOT_SIMULATED, Simulated

UDP_PORT = 5770
VERSION = 1
SEND_MS = 20
STATUS_MS = 1000
CHANNELS = 16
AGENT = "/usr/bin/uhagent"
CONF = "/etc/uhagent.conf"
INIT = "/etc/init.d/S98uhagent"
BINARY = Path(__file__).resolve().parent / "agent" / "uhagent-armv7"
FAILSAFE_MODES = ("stop", "hold", "values")
STATES = {0: "idle", 1: "active", 2: "hold", 3: "failsafe"}

INIT_SCRIPT = f"""#!/bin/sh
# FPV Uhyliant camera agent: started only by the station when the pilot switches control on.
case "$1" in
  start) [ -f {CONF} ] && start-stop-daemon -S -b -q -x {AGENT} -- {CONF} ;;
  stop) killall uhagent 2>/dev/null ;;
  restart) killall uhagent 2>/dev/null; sleep 1; [ -f {CONF} ] && start-stop-daemon -S -b -q -x {AGENT} -- {CONF} ;;
esac
"""


def build_frame(seq: int, channels, key: bytes, kind: int = 1) -> bytes:
    values = [max(800, min(2200, int(round(v)))) for v in list(channels)[:32]]
    return (
        b"UH"
        + bytes([VERSION, kind])
        + struct.pack("<IB", seq & 0xFFFFFFFF, len(values))
        + struct.pack(f"<{len(values)}H", *values)
        + key
    )


def parse_status(data: bytes) -> dict | None:
    if len(data) < 20 or data[:2] != b"UH" or data[2] != VERSION or data[3] != 0x82:
        return None
    seq, state, frames, rejected, age, failsafe = struct.unpack_from("<IBIIHB", data, 4)
    return {
        "seq": seq,
        "state": STATES.get(state, "idle"),
        "frames": frames,
        "rejected": rejected,
        "ageMs": None if age == 0xFFFF else age,
        "failsafe": FAILSAFE_MODES[failsafe] if failsafe < 3 else "stop",
    }


def config_text(link: dict, key: bytes, failsafe: str, values) -> str:
    lines = [
        f"port={link['port']}",
        f"baud={int(link['baud'])}",
        f"protocol={'mavlink' if link['protocol'] == 'MAVLink' else 'msp'}",
        f"udp={UDP_PORT}",
        f"key={key.hex()}",
        f"failsafe={failsafe if failsafe in FAILSAFE_MODES else 'stop'}",
        "timeout_ms=500",
        "hold_ms=1000",
    ]
    if values:
        lines.append("fs=" + ",".join(str(max(800, min(2200, int(v)))) for v in list(values)[:CHANNELS]))
    return "\n".join(lines) + "\n"


def takes_channels(sent, read) -> bool | None:
    """Does the flight controller's read-back follow what the station sends? None = cannot tell yet."""
    if not sent or not read:
        return None
    n = min(len(sent), len(read), 8)
    return all(abs(int(a) - int(b)) <= 15 for a, b in zip(sent[:n], read[:n]))


class CameraAgent(Simulated, QObject):
    changed = Signal()
    _done = Signal(str, object)

    def __init__(
        self,
        devices,
        connections,
        shell_for,
        fc_link,
        controller_actions,
        telemetry,
        settings_path: Path | None = None,
        binary: Path = BINARY,
        run_async=True,
        socket_factory=None,
        random=os.urandom,
    ):
        super().__init__()
        self._devices, self._connections, self._shell_for = devices, connections, shell_for
        self._fc_link, self._actions, self._telemetry = fc_link, controller_actions, telemetry
        self._settings_path = settings_path
        self._binary = binary
        self._run_async = run_async
        self._socket_factory = socket_factory or self._udp
        self._random = random
        self._enabled = False
        self._busy = False
        self._key = b""
        self._host = ""
        self._seq = 0
        self._sock = None
        self._status: dict = {}
        self._status_at = 0.0
        self._pings: dict[int, float] = {}
        self._rtt_ms = None
        self._sent: list = []
        self._message = ""
        self._failsafe, self._values = self._load()
        self._done.connect(self._finish)
        self._send_timer = QTimer(self)
        self._send_timer.setInterval(SEND_MS)
        self._send_timer.timeout.connect(self._send)
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(STATUS_MS)
        self._status_timer.timeout.connect(self._ask_status)

    # --- settings: the failsafe stays, control itself is off at every start ------------------
    def _load(self):
        try:
            import json

            data = json.loads(self._settings_path.read_text(encoding="utf-8")) if self._settings_path else {}
        except (OSError, ValueError):
            data = {}
        mode = data.get("failsafe") if data.get("failsafe") in FAILSAFE_MODES else "stop"
        values = [int(v) for v in data.get("values", []) if isinstance(v, (int, float))][:CHANNELS]
        return mode, values

    def _save(self):
        if not self._settings_path:
            return
        import json

        self._settings_path.parent.mkdir(parents=True, exist_ok=True)
        self._settings_path.write_text(
            json.dumps({"failsafe": self._failsafe, "values": self._values}), encoding="utf-8"
        )

    # --- what QML shows ------------------------------------------------------------------
    @Property(bool, notify=changed)
    def enabled(self):
        if (v := self.simulated("enabled")) is not NOT_SIMULATED:
            return v
        return self._enabled

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(bool, notify=changed)
    def available(self):
        return self._binary.is_file()

    @Property(str, notify=changed)
    def failsafe(self):
        return self._failsafe

    @Property("QVariantList", notify=changed)
    def failsafeValues(self):
        return list(self._values)

    @Property(str, notify=changed)
    def message(self):
        if (v := self.simulated("message")) is not NOT_SIMULATED:
            return v
        return self._message

    @Property(str, notify=changed)
    def text(self):
        if (v := self.simulated("text")) is not NOT_SIMULATED:
            return v
        if not self._enabled:
            return "вимкнено"
        if self._busy:
            return "встановлюю на камеру…"
        st = self._status
        if not st or time.monotonic() - self._status_at > 3:
            return "камера не відповідає"
        state = {
            "active": "керування йде",
            "hold": "зв’язок зник: тримаю останні положення",
            "failsafe": "зв’язок зник: failsafe",
            "idle": "чекаю канали",
        }[st["state"]]
        parts = [state]
        if self._rtt_ms is not None:
            parts.append(f"затримка {self._rtt_ms} мс")
        takes = self.takes
        if takes is True:
            parts.append("польотник приймає канали ✓")
        elif takes is False:
            parts.append("⚠ польотник не бере канали")
        return " · ".join(parts)

    @Property("QVariant", notify=changed)
    def takes(self):
        """Does the flight controller follow the channels (from its own RC read-back)."""
        if not self._enabled:
            return None
        read = (getattr(self._telemetry, "telemetry", None) or {}).get("rcChannels")
        return takes_channels(self._sent, read)

    @Property(str, notify=changed)
    def fixHint(self):
        if self.takes is not False:
            return ""
        protocol = (self._fc_link._link() or {}).get("protocol") if hasattr(self._fc_link, "_link") else ""
        if protocol == "MAVLink":
            return "ArduPilot: перевірте SYSID_MYGCS = 255 і що RC_OVERRIDE_TIME не 0."
        return "Betaflight / INAV: «Receiver» → «MSP RX input» (вкладка «Конфігурація»), зберегти й перезавантажити."

    # --- what the pilot does ----------------------------------------------------------------
    def _armed(self) -> bool:
        return (getattr(self._telemetry, "telemetry", None) or {}).get("armed") is True

    def _refuse(self, text):
        self._message = text
        self.changed.emit()

    @Slot(bool)
    def setEnabled(self, on):
        on = bool(on)
        if on == self._enabled or self._busy:
            return
        if self._armed():
            self._refuse("Вмикати й вимикати керування можна лише на землі (дрон не заармлено).")
            return
        if not on:
            self._stop_sending()
            self._run_on_camera(["killall uhagent 2>/dev/null; true"], "stop")
            return
        link = self._fc_link._link() if hasattr(self._fc_link, "_link") else {}
        if not self._binary.is_file():
            self._refuse("У цій збірці станції немає програми для камери.")
        elif getattr(self._actions, "via", "") != "script":
            self._refuse("Спершу пульт через наш скрипт (усі канали): «Інструкції» на головному екрані.")
        elif not link or link.get("protocol") not in ("MSP", "MAVLink"):
            self._refuse(
                "Польотник має бути знайдений на порту камери (MSP або MAVLink): «Обладнання» → «Порт польотника»."
            )
        else:
            self._install(link)

    @Slot(str)
    def setFailsafe(self, mode):
        if mode in FAILSAFE_MODES and mode != self._failsafe:
            self._failsafe = mode
            self._save()
            self._message = "Новий failsafe діятиме, коли знову ввімкнете керування." if self._enabled else ""
            self.changed.emit()

    @Slot()
    def captureFailsafe(self):
        """The radio's present positions become the failsafe positions."""
        channels = list(getattr(self._actions, "channels", []) or [])[:CHANNELS]
        if not channels or getattr(self._actions, "via", "") != "script":
            self._refuse("Пульт не підключено через наш скрипт: нема що запам’ятати.")
            return
        self._values = [int(round(v)) for v in channels]
        self._save()
        self._message = "Положення стіків і тумблерів запам’ятовано як failsafe."
        self.changed.emit()

    # --- on the camera ------------------------------------------------------------------
    def _control_host(self):
        device = getattr(self._devices, "activeId", "") or ""
        return self._connections.control_host(device) if device else ""

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="camera-agent", daemon=True).start()
        else:
            work()

    def _install(self, link):
        host = self._control_host()
        if not host:
            self._refuse("Камера не підключена.")
            return
        key = self._random(16)
        conf = config_text(link, key, self._failsafe, self._values)
        binary = self._binary.read_bytes()
        self._busy = True
        self._message = ""
        self.changed.emit()

        def work():
            try:
                with self._shell_for(host) as shell:
                    code, out = shell.run(f"md5sum {AGENT} 2>/dev/null | cut -d' ' -f1")
                    import hashlib

                    if str(out).strip() != hashlib.md5(binary).hexdigest():
                        shell.run("killall uhagent 2>/dev/null; true")
                        shell.put(AGENT, binary, 0o755)
                    shell.put(CONF, conf.encode(), 0o600)
                    shell.put(INIT, INIT_SCRIPT.encode(), 0o755)
                    code, _ = shell.run(f"{INIT} restart")
                result = ("start", (host, key) if code == 0 else None)
            except Exception:
                result = ("start", None)
            self._done.emit(*result)

        self._run(work)

    def _run_on_camera(self, lines, kind):
        host = self._control_host()
        self._busy = True
        self.changed.emit()

        def work():
            try:
                with self._shell_for(host) as shell:
                    for line in lines:
                        shell.run(line)
                ok = True
            except Exception:
                ok = False
            self._done.emit(kind, ok)

        self._run(work)

    def _finish(self, kind, result):
        self._busy = False
        if kind == "start":
            if result is None:
                self._message = "Не вдалося встановити програму на камеру."
            else:
                self._host, self._key = result
                self._enabled = True
                self._seq = 0
                self._status = {}
                self._message = "Керування через станцію ввімкнено. Перевірте на землі без пропелерів."
                self._open_socket()
                self._send_timer.start()
                self._status_timer.start()
        elif kind == "stop":
            self._message = "Керування через станцію вимкнено."
        self.changed.emit()

    # --- the channels, 50 times a second ------------------------------------------------
    @staticmethod
    def _udp(host):
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_DGRAM)
        sock.setblocking(False)
        return sock

    def _open_socket(self):
        self._close_socket()
        try:
            self._sock = self._socket_factory(self._host)
        except OSError:
            self._sock = None

    def _close_socket(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None

    def _stop_sending(self):
        self._send_timer.stop()
        self._status_timer.stop()
        self._close_socket()
        self._enabled = False
        self._key = b""
        self._sent = []
        self._status = {}
        self._rtt_ms = None

    def _send(self):
        """The radio's channels as they are; nothing is sent without them (the agent's failsafe then)."""
        self._read_answers()
        if self._sock is None or getattr(self._actions, "via", "") != "script":
            return
        channels = list(getattr(self._actions, "channels", []) or [])[:CHANNELS]
        if not channels:
            return
        self._seq += 1
        self._sent = [int(round(v)) for v in channels]
        try:
            self._sock.sendto(build_frame(self._seq, self._sent, self._key), (self._host, UDP_PORT))
        except OSError:
            pass

    def _ask_status(self):
        if self._sock is None:
            return
        self._seq += 1
        self._pings[self._seq] = time.monotonic()
        try:
            self._sock.sendto(build_frame(self._seq, [], self._key, kind=2), (self._host, UDP_PORT))
        except OSError:
            pass
        self.changed.emit()

    def _read_answers(self):
        while self._sock is not None:
            try:
                data = self._sock.recv(64)
            except (BlockingIOError, OSError):
                break
            status = parse_status(data)
            if status is None:
                continue
            asked = self._pings.pop(status["seq"], None)
            if asked is not None:
                self._rtt_ms = round((time.monotonic() - asked) * 1000)
            self._status = status
            self._status_at = time.monotonic()
        cutoff = time.monotonic() - 10
        self._pings = {k: v for k, v in self._pings.items() if v > cutoff}

    def close(self):
        self._stop_sending()
