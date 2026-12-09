"""The camera guard: installed by the station, the watchdog never acts while armed, the check report."""

import os
import subprocess

import pytest

from PySide6.QtCore import QCoreApplication

import camera_guard as g

app = QCoreApplication.instance() or QCoreApplication([])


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


def test_the_forget_script_is_checked_never_installed():
    """Uhiles carries uhguard and S01uhforget in its image (2026-12-08): the station only looks at them."""
    assert "S01" in g.FORGET, "before the network and the video"
    assert not hasattr(g, "install_commands") and not hasattr(g, "FORGET_SCRIPT")
    report = {line["name"]: line["ok"] for line in g.check_report({"forget": (0, "yes")})}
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
        "pidof waybeam": (0, "812"),
        "uhforget": (0, "yes"),
        "pidof uhguard": (0, "933"),
        "dmesg": (1, "0"),
        "ipcinfo": (0, "61.5"),
        "/proc/uptime": (0, "7260"),
    }
    guard = g.CameraGuard(Devices(), Connections(), lambda host: Shell(answers), run_async=False)
    guard.check()
    assert guard.reportText == "✓ Камера в порядку"
    names = [line["name"] for line in guard.report]
    assert names[:4] == ["Прошивка", "Вільне місце", "Відео-сервіс", "Сторож камери"]
    answers["pidof waybeam"] = (1, "")
    answers["dmesg"] = (0, "3")
    guard.check()
    assert guard.reportText.startswith("⚠") and "Відео-сервіс" in guard.reportText and "помилок: 3" in guard.reportText


def test_unknown_stays_unknown():
    lines = g.check_report({})
    assert {line["name"]: line["ok"] for line in lines}["Прошивка"] is None
    assert {line["name"]: line["ok"] for line in lines}["Пам’ять камери"] is None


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


def test_notes_go_through_one_kept_session(monkeypatch):
    """Owner's camera, 2026-12-09: a fresh SSH login for every note (~1 «Pubkey auth succeeded» a minute with the agent
    answering). One session is kept for the notes; a failed one is dropped and the next note logs in again."""
    import camera_journal

    monkeypatch.setattr(camera_journal, "agent_alive", lambda host, *a, **k: False)
    logins, shell = [], Shell()

    def shell_for(host):
        logins.append(host)
        return shell

    guard = g.CameraGuard(Devices(), Connections(), shell_for, armed=lambda: False, run_async=False)
    for _ in range(5):
        guard.tick()
    assert len(logins) == 1 and sum("armed=0" in c for c in shell.ran) == 5

    def broken(command):
        raise OSError("gone")

    shell.run = broken
    guard.tick()
    del shell.run
    guard._quiet_until = 0
    guard.tick()
    assert len(logins) == 2, "the broken session is dropped, the next note logs in again"
    guard.stop()
