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
    assert '[ "$armed" = 0 ] || continue' in s, "never restart or reboot while armed or unknown"
    assert s.index('[ "$armed" = 0 ] || continue') > s.index("wlan0"), "Wi-Fi still follows ARM"
    assert "date" not in s and "/proc/uptime" in s, "a wall-clock jump (NTP) never looks like silence"
    assert "-lt 180" in s and "-ge 900" in s
    assert '[ -f "$NOTE" ] || continue' in s, "no station since boot = nothing to do"
    assert 'grep -q "dev wlan0"' in s, "Wi-Fi stays on when the station comes through it"


@pytest.mark.skipif(os.name == "nt", reason="the guard is a Linux (busybox) script for the camera")
def test_note_runs_on_a_shell(tmp_path):
    cmd = g.note_command(True).replace(g.NOTE, str(tmp_path / "note"))
    subprocess.run(["sh", "-c", cmd], check=True, env={"SSH_CLIENT": "10.0.0.5 5000 22", "PATH": "/usr/bin:/bin"})
    text = (tmp_path / "note").read_text()
    assert "armed=1" in text and "station=10.0.0.5" in text and text.startswith("at=")
    seen = int(text.split("\n")[0][3:])
    uptime = int(open("/proc/uptime").read().split(".")[0])
    assert abs(seen - uptime) <= 2, "the camera's uptime, not its wall clock"
    assert "armed=u" in g.note_command(None) and "armed=0" in g.note_command(False)


@pytest.mark.skipif(os.name == "nt", reason="the guard is a Linux (busybox) script for the camera")
def test_install_writes_the_same_script(tmp_path):
    line = g.install_commands()[0].replace(g.GUARD, str(tmp_path / "uhguard"))
    subprocess.run(["sh", "-c", line], check=True)
    assert (tmp_path / "uhguard").read_text() == g.SCRIPT


def test_the_camera_forgets_the_station_at_power_on():
    """The early boot script clears the station's address and keeps ZeroTier's peer cache in RAM only."""
    assert "S01" in g.FORGET, "before the network (S40), ZeroTier and the video"
    assert g.OUTGOING_CLEAR in g.FORGET_SCRIPT, "majestic's whole «outgoing:» section goes (outgoing.servers)"
    assert "mount -t tmpfs" in g.FORGET_SCRIPT and "peers.d" in g.FORGET_SCRIPT
    lines = g.install_commands()
    assert any(g.FORGET in line and g.FORGET_SCRIPT in line for line in lines)
    assert f"chmod 755 {g.FORGET}" in lines
    report = {line["name"]: line["ok"] for line in g.check_report({"forget": (0, g.FORGET_MD5)})}
    assert report["Забування після вимкнення"] is True
    assert {line["name"]: line["ok"] for line in g.check_report({})}["Забування після вимкнення"] is False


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


def test_a_stopped_guard_is_started_once_then_only_notes():
    shell = Shell()
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: False, run_async=False)
    guard.tick()
    assert not any("cat >" in c for c in shell.ran), "installed only by «Підготовка камери»"
    assert any("pidof uhguard" in c and f"{g.INIT} start" in c for c in shell.ran)
    shell.ran.clear()
    guard.tick()
    assert len(shell.ran) == 1 and "armed=0" in shell.ran[0]


def test_while_the_agent_answers_the_same_note_goes_once_a_minute(monkeypatch):
    # Owner's camera 2026-12-08: an SSH login every 20 s only to write the same note.
    import camera_journal

    alive = {"on": True}
    monkeypatch.setattr(camera_journal, "agent_alive", lambda host, *a, **k: alive["on"])
    shell = Shell()
    state = {"armed": False}
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: state["armed"], run_async=False)
    guard.tick()
    shell.ran.clear()
    guard.tick()
    assert shell.ran == [], "agent answers, same state, noted just now: no login"
    state["armed"] = True
    guard.armedChanged()
    assert len(shell.ran) == 1 and "armed=1" in shell.ran[0], "a changed arm state still goes at once"
    alive["on"] = False
    guard.tick()
    assert len(shell.ran) == 2, "agent silent: the 20 s note as before"


def test_never_installs_while_armed_and_notes_unknown():
    shell = Shell()
    state = {"armed": True}
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: state["armed"], run_async=False)
    guard.tick()
    assert not any("cat >" in c for c in shell.ran) and "armed=1" in shell.ran[-1]
    state["armed"] = None
    guard.tick()
    assert "armed=u" in shell.ran[-1] and not any("cat >" in c for c in shell.ran), "only «Підготовка камери» installs"


def test_a_changed_arm_state_is_noted_at_once():
    shell = Shell()
    state = {"armed": False}
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: state["armed"], run_async=False)
    guard.tick()
    shell.ran.clear()
    guard.armedChanged()
    assert shell.ran == [], "same state: no extra note"
    state["armed"] = True
    guard.armedChanged()
    assert len(shell.ran) == 1 and "armed=1" in shell.ran[0]


def test_check_report():
    answers = {
        "os-release": (0, "2.6.03.01"),
        "/overlay": (0, "/dev/mtdblock5 5120 3000 2120 59% /overlay"),
        "pidof majestic": (0, "812"),
        "uhforget": (0, g.FORGET_MD5),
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


def _run_guard(tmp_path, age, armed, station="10.0.0.5", route="dev eth0", loops=2, default="dev eth0"):
    """Runs the real script for a few rounds with reboot/ifconfig/ip/logger replaced by recorders."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "log"
    for name in ("reboot", "ifconfig", "logger", "ifdown", "ifup", "sync"):
        (bin_dir / name).write_text(f'#!/bin/sh\necho "{name} $*" >> {log}\n')
        (bin_dir / name).chmod(0o755)
    (bin_dir / "ip").write_text(
        f'#!/bin/sh\nif [ "$3" = default ]; then echo "default via x {default}"; else echo "{station} via x {route}"; fi\n'
    )
    (bin_dir / "ip").chmod(0o755)
    (bin_dir / "sleep").write_text(
        f'#!/bin/sh\nn=$(cat {tmp_path}/n 2>/dev/null || echo 0); n=$((n+1)); echo $n > {tmp_path}/n; [ $n -gt {loops} ] && kill $PPID; exit 0\n'
    )
    (bin_dir / "sleep").chmod(0o755)
    note = tmp_path / "note"
    uptime = tmp_path / "uptime"
    uptime.write_text("5000.42 100.00\n")
    note.write_text(f"at={5000 - age}\narmed={armed}\nstation={station}\n")
    script = g.SCRIPT.replace(g.NOTE, str(note)).replace("/sys/class/net/wlan0", str(tmp_path))
    script = script.replace(g.UPTIME, str(uptime))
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
    out = _run_guard(fresh("ztwifi"), 10, 1, route="dev zt0", default="dev wlan0")
    assert "ifconfig" not in out, "ZeroTier rides on Wi-Fi (default route): keep it"
    out = _run_guard(fresh("unknown"), 1000, "u")
    assert "reboot" not in out and "ifdown" not in out and "ifconfig" not in out, "unknown = maybe armed"
    shutil.rmtree(tmp_path / "ok")


def test_reboot_only_on_the_ground():
    shell = Shell()
    state = {"armed": True}
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: state["armed"], run_async=False)
    guard.reboot()
    assert not any("reboot" in c for c in shell.ran) and "заармлено" in guard.message
    state["armed"] = None
    guard.reboot()
    assert not any("reboot" in c for c in shell.ran) and "не знає" in guard.message
    state["armed"] = False
    guard.reboot()
    assert "reboot" in shell.ran[-1] and guard.message.startswith("Камера перезавантажується")
    assert not guard.busy


def test_check_and_reboot_one_camera_from_its_settings_on_the_home_screen():
    """«Менше кнопок» (owner, 2026-12-05): the camera's ⚙ checks / restarts that camera, not the flying one; there
    the station has no flight-controller link, so «no FC data at all» counts as the ground (the UART audit's rule)."""

    class Hosts:
        def control_host(self, device):
            return {"cam": "192.168.1.10", "other": "192.168.1.20"}.get(device, "")

    hosts = []
    ground = {"ok": False}

    def shell_for(host):
        hosts.append(host)
        return Shell()

    guard = g.CameraGuard(
        Devices(), Hosts(), shell_for, armed=lambda: None, run_async=False, on_ground=lambda: ground["ok"]
    )
    guard.checkFor("other")
    assert hosts == ["192.168.1.20"] and guard.reportFor == "other" and guard.report
    guard.rebootFor("other")
    assert hosts == ["192.168.1.20"] and "не знає" in guard.message, "FC data that say nothing = maybe armed"
    ground["ok"] = True
    guard.rebootFor("other")
    assert hosts[-1] == "192.168.1.20" and guard.message.startswith("Камера перезавантажується")
    guard.reboot()
    assert "не знає" in guard.message, "the flight screen's rule is unchanged"
    guard.checkFor("nope")
    assert guard.message == "Камера не підключена"
