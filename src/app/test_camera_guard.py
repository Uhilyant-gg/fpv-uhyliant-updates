"""The camera guard: installed by the station, the watchdog never acts while armed, the check report."""

import os
import subprocess

import pytest

from PySide6.QtCore import QCoreApplication

import camera_guard as g

app = QCoreApplication.instance() or QCoreApplication([])


@pytest.mark.skipif(os.name == "nt", reason="the guard is a Linux (busybox) script for the camera")
def test_scripts_are_valid_shell():
    for text in (g.SCRIPT, g.INIT_SCRIPT):
        assert subprocess.run(["sh", "-n"], input=text, text=True).returncode == 0


def test_watchdog_rules_are_in_the_script():
    s = g.SCRIPT
    assert '[ "$armed" = 1 ] && continue' in s, "never restart or reboot while armed"
    assert s.index('[ "$armed" = 1 ] && continue') > s.index("wlan0"), "Wi-Fi still follows ARM"
    assert "-lt 180" in s and "-ge 900" in s
    assert '[ -f "$NOTE" ] || continue' in s, "no station since boot = nothing to do"
    assert 'grep -q "dev wlan0"' in s, "Wi-Fi stays on when the station comes through it"


@pytest.mark.skipif(os.name == "nt", reason="the guard is a Linux (busybox) script for the camera")
def test_note_runs_on_a_shell(tmp_path):
    cmd = g.note_command(True).replace(g.NOTE, str(tmp_path / "note"))
    subprocess.run(["sh", "-c", cmd], check=True, env={"SSH_CLIENT": "10.0.0.5 5000 22", "PATH": "/usr/bin:/bin"})
    text = (tmp_path / "note").read_text()
    assert "armed=1" in text and "station=10.0.0.5" in text and text.startswith("at=")


@pytest.mark.skipif(os.name == "nt", reason="the guard is a Linux (busybox) script for the camera")
def test_install_writes_the_same_script(tmp_path):
    line = g.install_commands()[0].replace(g.GUARD, str(tmp_path / "uhguard"))
    subprocess.run(["sh", "-c", line], check=True)
    assert (tmp_path / "uhguard").read_text() == g.SCRIPT


class Shell:
    def __init__(self, answers=None):
        self.ran, self.answers = [], answers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def run(self, command):
        self.ran.append(command)
        for key, value in self.answers.items():
            if key in command:
                return value
        return (0, "")


class Devices:
    activeId = "cam"


class Connections:
    def control_host(self, device):
        return "192.168.1.10"


def test_station_installs_once_then_only_notes():
    shell = Shell()
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: False, run_async=False)
    guard.tick()
    assert any(g.GUARD in c and "cat >" in c for c in shell.ran)
    shell.ran.clear()
    guard.tick()
    assert len(shell.ran) == 1 and "armed=0" in shell.ran[0]


def test_never_installs_while_armed_and_keeps_last_arm_state():
    shell = Shell()
    state = {"armed": True}
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: state["armed"], run_async=False)
    guard.tick()
    assert not any("cat >" in c for c in shell.ran) and "armed=1" in shell.ran[-1]
    state["armed"] = None  # telemetry gone: the last known state stays
    guard.tick()
    assert "armed=1" in shell.ran[-1]


def test_check_report():
    answers = {
        "os-release": (0, "2.6.03.01"),
        "/overlay": (0, "/dev/mtdblock5 5120 3000 2120 59% /overlay"),
        "pidof majestic": (0, "812"),
        "md5sum": (0, f"{g.SCRIPT_MD5}\n933"),
        "dmesg": (1, "0"),
        "ipcinfo": (0, "61.5"),
        "/proc/uptime": (0, "7260"),
    }
    guard = g.CameraGuard(Devices(), Connections(), lambda host: Shell(answers), run_async=False)
    guard.check()
    assert guard.reportText == "✓ Камера в порядку"
    names = [line["name"] for line in guard.report]
    assert names[:4] == ["Прошивка", "Вільне місце", "Відео-сервіс", "Сторож камери"]
    answers["pidof majestic"] = (1, "")
    answers["dmesg"] = (0, "3")
    guard.check()
    assert guard.reportText.startswith("⚠") and "Відео-сервіс" in guard.reportText and "помилок: 3" in guard.reportText


def test_unknown_stays_unknown():
    lines = g.check_report({})
    assert {line["name"]: line["ok"] for line in lines}["Прошивка"] is None
    assert {line["name"]: line["ok"] for line in lines}["Пам’ять камери"] is None


def _run_guard(tmp_path, age, armed, station="10.0.0.5", route="dev eth0", loops=2):
    """Runs the real script for a few rounds with reboot/ifconfig/ip/logger replaced by recorders."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "log"
    for name in ("reboot", "ifconfig", "logger", "ifdown", "ifup", "sync"):
        (bin_dir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> {log}\n')
        (bin_dir / name).chmod(0o755)
    (bin_dir / "ip").write_text(f'#!/bin/sh\necho "{station} via x {route}"\n')
    (bin_dir / "ip").chmod(0o755)
    (bin_dir / "sleep").write_text(
        f'#!/bin/sh\nn=$(cat {tmp_path}/n 2>/dev/null || echo 0); n=$((n+1)); echo $n > {tmp_path}/n; [ $n -gt {loops} ] && kill $PPID; exit 0\n'
    )
    (bin_dir / "sleep").chmod(0o755)
    note = tmp_path / "note"
    import time as _t

    note.write_text(f"at={int(_t.time()) - age}\narmed={armed}\nstation={station}\n")
    script = g.SCRIPT.replace(g.NOTE, str(note)).replace("/sys/class/net/wlan0", str(tmp_path))
    script = script.replace("/etc/init.d/S40network", str(tmp_path / "none"))
    subprocess.run(["sh", "-c", script], env={"PATH": f"{bin_dir}:/usr/bin:/bin"}, timeout=20)
    return log.read_text() if log.exists() else ""


@pytest.mark.skipif(os.name == "nt", reason="the guard is a Linux (busybox) script for the camera")
def test_guard_behaviour(tmp_path):
    import shutil

    def fresh(name):
        d = tmp_path / name
        d.mkdir()
        return d

    assert _run_guard(fresh("ok"), 30, 0).strip() == "", "fresh note: nothing happens"
    out = _run_guard(fresh("net"), 200, 0)
    assert "ifdown" in out and "reboot" not in out and out.count("ifdown") == 1, "3 min: network once"
    assert "reboot" in _run_guard(fresh("boot"), 1000, 0)
    out = _run_guard(fresh("armed"), 1000, 1)
    assert "reboot" not in out and "ifdown" not in out, "armed: never"
    assert "ifconfig wlan0 down" in out, "armed: Wi-Fi off"
    out = _run_guard(fresh("viawifi"), 10, 1, route="dev wlan0")
    assert "ifconfig" not in out, "the station comes through Wi-Fi: keep it"
    shutil.rmtree(tmp_path / "ok")


def test_reboot_only_on_the_ground():
    shell = Shell()
    state = {"armed": True}
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: state["armed"], run_async=False)
    guard.reboot()
    assert not any("reboot" in c for c in shell.ran) and "заармлено" in guard.message
    state["armed"] = False
    guard.reboot()
    assert "reboot" in shell.ran[-1] and guard.message.startswith("Камера перезавантажується")
    assert not guard.busy
