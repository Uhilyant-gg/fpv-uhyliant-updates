"""Our small guard on the camera (owner, 2026-12-03, from the R2D2 list: items 10, 15, 16).

A busybox shell script, installed and kept up to date by the station itself over SSH (official OpenIPC +
our add-ons, nothing for the pilot to do), started at boot:

* 10 — the network watchdog: while the station talks to the camera it leaves a note on it every 20 s and
  at once when the arm state changes (``/tmp/uh_station``: armed 1 / 0 / u = unknown, the station's
  address, the camera's own uptime — not its wall clock, which an NTP jump moves). When the notes stop for
  3 minutes the camera restarts its network, after 15 minutes it reboots — but only when the last note
  said "not armed" (0) (armed or unknown: a drone maybe in the air keeps its video whatever happens), and only after the station was seen since boot, so a camera on the bench without a station is
  never rebooted in a loop.
* 16 — Wi-Fi off after ARM: the camera's Wi-Fi is switched off while armed (less heat and radio noise near
  the video), unless the station or the camera's default route (ZeroTier over Wi-Fi) goes through that
  Wi-Fi; back on after disarm.
* the camera forgets the operator at power-on (owner, 2026-12-05, option «А»): an early boot script clears the
  station's address from the video settings (the station writes it again after every connection, through
  ZeroTier) and keeps ZeroTier's memory of the other side's internet addresses in RAM only. What stays on the
  camera: its ZeroTier identity and network (to find the station again) and its own password.
* 15 — a read-only integrity check on request («Обладнання» → «Камера» → «⋯» → «Перевірити камеру»):
  firmware, free space, video service, our guard, file system errors, temperature.

The C camera agent (DELIVERY_ROADMAP P0.12) takes these over later; until then this stays tiny and safe.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_journal
import camera_outgoing
import camera_temp

NOTE_EVERY_MS = 20000
AGENT_NOTE_S = 60.0  # while the camera's agent answers: the same note only once a minute (still 3 inside RESTART_NET_S)
WATCH_ARMED_MS = 500  # a changed arm state is noted on the camera at once, not at the next 20 s note
RESTART_NET_S = 180
REBOOT_S = 900
GUARD = "/usr/bin/uhguard"
INIT = "/etc/init.d/S99uhguard"
FORGET = "/etc/init.d/S01uhforget"
NOTE = "/tmp/uh_station"
UPTIME = "/proc/uptime"  # seconds since boot: never jumps, unlike `date +%s`

SCRIPT = f"""#!/bin/sh
# FPV Uhyliant camera guard (installed by the station; do not edit, the station rewrites it).
# with {FORGET} v1
NOTE={NOTE}
net_done=0
wifi_off=0
while true; do
  sleep 10
  [ -f "$NOTE" ] || continue
  now=$(cut -d. -f1 {UPTIME})
  seen=$(sed -n 's/^at=//p' "$NOTE")
  armed=$(sed -n 's/^armed=//p' "$NOTE")
  station=$(sed -n 's/^station=//p' "$NOTE")
  [ -n "$seen" ] && [ -n "$now" ] || continue
  age=$((now - seen))
  [ $age -lt 0 ] && age=0
  # 16: Wi-Fi off while armed, unless the station or the default route (ZeroTier) comes through it.
  if [ -d /sys/class/net/wlan0 ]; then
    via_wifi=0
    [ -n "$station" ] && ip route get "$station" 2>/dev/null | grep -q "dev wlan0" && via_wifi=1
    ip route show default 2>/dev/null | grep -q "dev wlan0" && via_wifi=1
    if [ "$armed" = 1 ] && [ $via_wifi = 0 ] && [ $wifi_off = 0 ]; then
      ifconfig wlan0 down && wifi_off=1 && logger -t uhguard "wifi off: armed"
    elif [ "$armed" = 0 ] && [ $wifi_off = 1 ]; then
      ifconfig wlan0 up && wifi_off=0 && logger -t uhguard "wifi on: disarmed"
    fi
  fi
  # 10: the network watchdog, only when the last note said "not armed" (0): armed (1) or unknown (u) =
  # maybe in the air, never.
  [ "$armed" = 0 ] || continue
  if [ $age -lt {RESTART_NET_S} ]; then net_done=0; continue; fi
  if [ $age -ge {REBOOT_S} ]; then
    logger -t uhguard "no station for $age s: reboot"
    rm -f "$NOTE"; sync; reboot; exit 0
  fi
  if [ $net_done = 0 ]; then
    net_done=1
    logger -t uhguard "no station for $age s: network restart"
    if [ -x /etc/init.d/S40network ]; then /etc/init.d/S40network restart; else ifdown -a; ifup -a; fi
  fi
done
"""

INIT_SCRIPT = f"""#!/bin/sh
case "$1" in
  start) start-stop-daemon -S -b -q -x {GUARD} ;;
  stop) killall uhguard 2>/dev/null ;;
  restart) killall uhguard 2>/dev/null; sleep 1; start-stop-daemon -S -b -q -x {GUARD} ;;
esac
"""

OUTGOING_CLEAR = camera_outgoing.CLEAR_COMMAND
# Before the network, ZeroTier and the video start: nothing that leads to the operator survives a power-off.
FORGET_SCRIPT = f"""#!/bin/sh
# FPV Uhyliant: the camera forgets where the station is (installed by the station; do not edit).
case "$1" in
  start)
    # The station's address for the video: the station writes it again after every connection.
    # majestic's outgoing.servers (2026-08+): no «outgoing:» section = the camera publishes nowhere.
    {OUTGOING_CLEAR}
    # ZeroTier's memory of the other side's internet addresses: in RAM only.
    for d in /var/lib/zerotier-one /etc/zerotier-one /root/.zerotier-one; do
      [ -d "$d" ] || continue
      grep -q " $d/peers.d tmpfs" /proc/mounts && continue
      rm -rf "$d/peers.d"
      mkdir -p "$d/peers.d"
      mount -t tmpfs -o size=512k tmpfs "$d/peers.d"
    done
    rm -f {NOTE}
    ;;
esac
"""
FORGET_MD5 = hashlib.md5(FORGET_SCRIPT.encode()).hexdigest()

SCRIPT_MD5 = hashlib.md5(SCRIPT.encode()).hexdigest()


def note_command(armed: bool | None) -> str:
    """The station's note: armed 1 / 0 / u (unknown); the camera fills in its uptime and the station's address."""
    a = "u" if armed is None else (1 if armed else 0)
    return (
        f"printf 'at=%s\\narmed={a}\\nstation=%s\\n' \"$(cut -d. -f1 {UPTIME})\" "
        f"\"$(echo $SSH_CLIENT | cut -d' ' -f1)\" > {NOTE}.new && mv {NOTE}.new {NOTE}"
    )


def install_commands() -> list[str]:
    return [
        f"cat > {GUARD} <<'UHGUARD_EOF'\n{SCRIPT}UHGUARD_EOF",
        f"chmod 755 {GUARD}",
        f"cat > {INIT} <<'UHGUARD_EOF'\n{INIT_SCRIPT}UHGUARD_EOF",
        f"chmod 755 {INIT}",
        f"cat > {FORGET} <<'UHGUARD_EOF'\n{FORGET_SCRIPT}UHGUARD_EOF",
        f"chmod 755 {FORGET}",
        f"{INIT} restart",
    ]


CHECK_COMMANDS = {
    "release": "sed -n 's/^OPENIPC_VERSION=//p;s/^BUILD_ID=//p' /etc/os-release | head -1",
    "overlay": "df -k /overlay 2>/dev/null | tail -1",
    "majestic": "pidof majestic waybeam",  # Waybeam on our firmware
    "guard": f"md5sum {GUARD} 2>/dev/null | cut -d' ' -f1; pidof uhguard",
    "fsErrors": "dmesg 2>/dev/null | grep -ciE 'squashfs error|jffs2.*(error|crc)|ubifs.*error|I/O error'",
    "temp": camera_temp.COMMAND,
    "uptime": "cut -d. -f1 /proc/uptime",
    "forget": f"md5sum {FORGET} 2>/dev/null | cut -d' ' -f1",
}


def _ok(code_text):
    if isinstance(code_text, tuple):
        return code_text[0] == 0, str(code_text[1]).strip()
    return True, str(code_text or "").strip()


def check_report(answers: dict) -> list[dict]:
    """Every line {name, ok, text}; ok is None when the camera could not say (unknown stays unknown)."""
    lines = []
    _, release = _ok(answers.get("release"))
    lines.append({"name": "Прошивка", "ok": None if not release else True, "text": release or "невідомо"})
    _, overlay = _ok(answers.get("overlay"))
    parts = overlay.split()
    if len(parts) >= 4 and parts[3].isdigit():
        free = int(parts[3])
        lines.append(
            {"name": "Вільне місце", "ok": free >= 512, "text": f"{free // 1024} МБ" if free >= 1024 else f"{free} КБ"}
        )
    else:
        lines.append({"name": "Вільне місце", "ok": None, "text": "невідомо"})
    code_ok, pid = _ok(answers.get("majestic"))
    lines.append(
        {"name": "Відео-сервіс", "ok": bool(code_ok and pid), "text": "працює" if code_ok and pid else "не працює"}
    )
    _, guard = _ok(answers.get("guard"))
    rows = guard.splitlines()
    guard_ok = bool(rows) and rows[0] == SCRIPT_MD5 and len(rows) > 1
    lines.append(
        {"name": "Сторож камери", "ok": guard_ok, "text": "працює" if guard_ok else "не встановлено або зупинено"}
    )
    _, forget = _ok(answers.get("forget"))
    forget_ok = forget == FORGET_MD5
    lines.append(
        {
            "name": "Забування після вимкнення",
            "ok": forget_ok,
            "text": "увімкнено" if forget_ok else "не встановлено (станція поставить сама на землі)",
        }
    )
    _, errors = _ok(answers.get("fsErrors"))
    if errors.isdigit():
        n = int(errors)
        lines.append({"name": "Пам’ять камери", "ok": n == 0, "text": "без помилок" if n == 0 else f"помилок: {n}"})
    else:
        lines.append({"name": "Пам’ять камери", "ok": None, "text": "невідомо"})
    _, temp = _ok(answers.get("temp"))
    m = re.search(r"-?\d+(\.\d+)?", temp)
    if m:
        t = float(m.group())
        lines.append({"name": "Температура", "ok": t < 90, "text": f"{t:.0f} °C"})
    _, up = _ok(answers.get("uptime"))
    if up.isdigit():
        s = int(up)
        lines.append({"name": "Працює", "ok": True, "text": f"{s // 3600} год {s % 3600 // 60} хв"})
    return lines


def report_text(lines: list[dict]) -> str:
    bad = [line for line in lines if line["ok"] is False]
    if not lines:
        return ""
    return "✓ Камера в порядку" if not bad else "⚠ " + "; ".join(f"{b['name']}: {b['text']}" for b in bad)


class CameraGuard(QObject):
    changed = Signal()
    _done = Signal(str, object)

    def __init__(
        self,
        devices,
        connections,
        shell_for,
        armed=lambda: None,
        run_async=True,
        every_ms=NOTE_EVERY_MS,
        on_ground=None,
    ):
        super().__init__()
        self._devices, self._connections, self._shell_for = devices, connections, shell_for
        self._armed = armed
        # The camera's ⚙ on the home screen (owner, 2026-12-05 «менше кнопок»): there the station is not flying it
        # and has no flight-controller link at all; on_ground() says so (the UART audit's rule). None = armed only.
        self._on_ground = on_ground
        self._report_for = ""  # the camera the last check / reboot was about
        self._run_async = run_async
        self._busy = False
        self._installed_on = ""
        self._noted = "none"  # the arm state of the last note the camera got (True / False / None)
        self._noted_at = -1e9  # when (time.monotonic) it got it
        self._quiet_until = 0.0  # after a failed note: no new try at every watch tick
        self._report: list[dict] = []
        self._message = ""
        self._done.connect(self._finish)
        self._timer = QTimer(self)
        self._timer.setInterval(every_ms)
        self._timer.timeout.connect(self.tick)
        self._watch = QTimer(self)  # the arm state changed: the camera hears it at once
        self._watch.setInterval(WATCH_ARMED_MS)
        self._watch.timeout.connect(self.armedChanged)

    @Property("QVariantList", notify=changed)
    def report(self):
        return self._report

    @Property(str, notify=changed)
    def reportText(self):
        return report_text(self.report)

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def reportFor(self):
        """The camera the last check or reboot was about (the camera's ⚙ shows only its own)."""
        return self._report_for

    @Property(str, notify=changed)
    def message(self):
        return self._message

    def start(self):
        self._timer.start()
        self._watch.start()
        QTimer.singleShot(3000, self.tick)

    def stop(self):
        self._timer.stop()
        self._watch.stop()

    def _host(self):
        device = getattr(self._devices, "activeId", "") or ""
        return (self._connections.control_host(device) if device else ""), device

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="camera-guard", daemon=True).start()
        else:
            work()

    def _armed_now(self) -> bool | None:
        """True / False as the flight controller says; None = unknown (no fresh telemetry)."""
        try:
            value = self._armed()
        except Exception:  # noqa: BLE001 - unknown
            return None
        return None if value is None else bool(value)

    @Slot()
    def armedChanged(self):
        """The station calls this (or the watch timer does) when the arm state may have changed: a new
        state goes to the camera at once instead of at the next 20 s note."""
        if self._armed_now() != self._noted and time.monotonic() >= self._quiet_until:
            self.tick()

    @Slot()
    def tick(self):
        host, device = self._host()
        if self._busy or not host:
            return
        self._busy = True
        armed = self._armed_now()
        # The scripts are put on the camera only by «Підготовка камери» (camera_prepare); here, once per camera,
        # a guard that is there but stopped is started again.
        install = self._installed_on != device
        if (
            not install
            and armed == self._noted
            and camera_journal.agent_alive(host)
            and time.monotonic() - self._noted_at < AGENT_NOTE_S
        ):
            # The agent answers 2×/s, the camera is fine: an SSH login every 20 s to write the same note was most of
            # the station's logins on the owner's camera (2026-12-08). A changed arm state still goes at once.
            self._busy = False
            return

        def work():
            try:
                with self._shell_for(host) as shell:
                    if install:
                        shell.run(f"pidof uhguard >/dev/null || {{ [ -x {INIT} ] && {INIT} start; }}; true")
                    shell.run(note_command(armed))
                result = ("note", device if install else "", armed)
            except Exception:
                result = ("note", None, "none")
            self._done.emit("note", result)

        self._run(work)

    @Slot()
    def check(self):
        self._check(*self._host())

    @Slot(str)
    def checkFor(self, device_id):
        """«Перевірити камеру» in the camera's ⚙ on the home screen: that camera, not the flying one."""
        device_id = str(device_id or "")
        self._check(self._connections.control_host(device_id) if device_id else "", device_id)

    def _check(self, host, device):
        if self._busy:
            return
        if not host:
            self._message = "Камера не підключена"
            self.changed.emit()
            return
        self._busy = True
        self._report_for = device
        self._report = []
        self._message = "Перевіряю камеру…"
        self.changed.emit()

        def work():
            try:
                with self._shell_for(host) as shell:
                    answers = {k: shell.run(c) for k, c in CHECK_COMMANDS.items()}
                result = check_report(answers)
            except Exception:
                result = None
            self._done.emit("check", result)

        self._run(work)

    @Slot()
    def reboot(self):
        """«Перезавантажити камеру» (owner, 2026-12-03; later the Raspberry Pi too): never while the drone is
        armed, the pilot confirms first in the window."""
        self._reboot(*self._host(), ground=False)

    @Slot(str)
    def rebootFor(self, device_id):
        """From the camera's ⚙ on the home screen (owner, 2026-12-05): the station is not flying that camera."""
        device_id = str(device_id or "")
        self._reboot(self._connections.control_host(device_id) if device_id else "", device_id, ground=True)

    def _reboot(self, host, device, ground):
        if self._busy:
            return
        self._report_for = device
        on_ground = ground and self._on_ground is not None and bool(self._on_ground())
        if self._armed_now() is None and not on_ground:
            self._message = "Станція не знає, чи дрон заармлено (немає телеметрії): камеру не перезавантажую"
        elif self._armed_now() is True:
            self._message = "Дрон заармлено: камеру не перезавантажую"
        elif not host:
            self._message = "Камера не підключена"
        else:
            self._busy = True
            self._message = "Перезавантажую камеру…"
            self.changed.emit()

            def work():
                try:
                    with self._shell_for(host) as shell:
                        # Answer first, then reboot, so the command comes back before the camera goes.
                        shell.run("sync; (sleep 1; reboot) >/dev/null 2>&1 &")
                    result = True
                except Exception:
                    result = None
                self._done.emit("reboot", result)

            self._run(work)
            return
        self.changed.emit()

    def _finish(self, kind, result):
        self._busy = False
        if kind == "note":
            _, installed, noted = result
            if installed:
                self._installed_on = installed
            self._noted = noted
            if noted != "none":
                self._noted_at = time.monotonic()
            if installed is None:
                self._quiet_until = time.monotonic() + 5
            if noted != "none" and self._armed_now() != noted:
                QTimer.singleShot(0, self.armedChanged)  # it changed again while the note was on its way
        elif kind == "reboot":
            self._installed_on = ""  # the guard is checked again once the camera is back
            self._message = (
                "Камера перезавантажується — відео повернеться приблизно за хвилину"
                if result
                else "Камера не відповіла"
            )
        elif result is None:
            self._message = "Камера не відповіла"
        else:
            self._report = result
            self._message = time.strftime("Перевірено о %H:%M")
        self.changed.emit()
