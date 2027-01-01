"""The camera guard: installed by the station, the watchdog never acts while armed, the check report."""

import os
import subprocess

import pytest

from PySide6.QtCore import QCoreApplication

import camera_guard as g

app = QCoreApplication.instance() or QCoreApplication([])


@pytest.mark.skipif(os.name == "nt", reason="the guard is a Linux (busybox) script for the camera")
def test_note_runs_on_a_shell(tmp_path):
    cmd = g.note_command(True, "0123456789abcdef").replace("/tmp/", f"{tmp_path}/")
    subprocess.run(["sh", "-c", cmd], check=True, env={"SSH_CLIENT": "10.0.0.5 5000 22", "PATH": "/usr/bin:/bin"})
    text = (tmp_path / "uh_station").read_text()
    assert "armed=1" in text and "station=10.0.0.5" in text and text.startswith("at=")
    seen = int(text.split("\n")[0][3:])
    uptime = int(open("/proc/uptime").read().split(".")[0])
    assert abs(seen - uptime) <= 2, "the camera's uptime, not its wall clock"
    assert "armed=u" in g.note_command(None, "aa") and "armed=0" in g.note_command(False, "aa")


def test_the_forget_script_is_checked_never_installed():
    """Uhiles carries uhguard and S01uhforget in its image (2026-12-08): the station only looks at them."""
    assert "S01" in g.FORGET, "before the network and the video"
    assert not hasattr(g, "install_commands") and not hasattr(g, "FORGET_SCRIPT")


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


def test_the_same_note_goes_every_20_s_also_while_the_agent_answers_without_a_new_login(monkeypatch):
    # The note counts for 60 s on the camera (audit 2.1.48 F9); an SSH login for each was too much (2026-12-08).
    import camera_journal

    monkeypatch.setattr(camera_journal, "agent_alive", lambda host, *a, **k: True)
    shell, logins = Shell(), []
    state = {"armed": False}
    guard = g.CameraGuard(
        Devices(),
        Connections(),
        lambda host: logins.append(host) or shell,
        armed=lambda: state["armed"],
        run_async=False,
    )
    guard.tick()
    shell.ran.clear()
    guard.tick()
    assert len(shell.ran) == 1 and "armed=0" in shell.ran[0] and len(logins) == 1
    state["armed"] = True
    guard.armedChanged()
    assert len(shell.ran) == 2 and "armed=1" in shell.ran[1], "a changed arm state goes at once"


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


def test_who_only_watches_leaves_the_notes_to_the_pilot_and_goes_on_at_once_after_it():
    opened, shell, watches = [], Shell(), [True]

    def shell_for(host):
        opened.append(host)
        return shell

    guard = g.CameraGuard(Devices(), Connections(), shell_for, armed=lambda: False, run_async=False)
    guard.pilot_notes = lambda device: watches[0]
    guard.tick()
    guard.armedChanged()
    assert not opened, "no login while another station flies"
    watches[0] = False
    guard.armedChanged()
    assert len(opened) == 1 and "armed=0" in shell.ran[-1], "this station's turn: noted by the watch, not in 20 s"
    watches[0] = True
    guard.tick()
    watches[0] = False
    guard.armedChanged()
    assert len(opened) == 1, "the same session goes on"

    def broken(_device):
        raise RuntimeError

    guard.pilot_notes = broken
    ran = len(shell.ran)
    guard.tick()
    assert len(shell.ran) == ran + 1, "not known: noted as ever"


def test_no_check_by_hand():
    """«Перевірити камеру» is gone (owner 2026-12-10): the station checks by itself and shows only problems."""
    assert not hasattr(g, "check_report") and not hasattr(g.CameraGuard, "checkFor")


def test_reboot_only_on_the_ground():
    shell = Shell()
    state = {"armed": True}
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: state["armed"], run_async=False)
    guard.reboot()
    assert not any("reboot" in c for c in shell.ran) and "увімкнено" in guard.message
    state["armed"] = None
    guard.reboot()
    assert not any("reboot" in c for c in shell.ran) and "не знає" in guard.message
    state["armed"] = False
    guard.reboot()
    assert "reboot" in shell.ran[-1] and guard.message.startswith("Камера перезапускається")
    assert not guard.busy


def test_a_confirmed_reboot_goes_in_the_air_too_and_says_so_until_the_camera_answers(monkeypatch):
    """«Обладнання» → «Камера» (owner 2026-12-16 «дозволити в повітрі»): the window asked, the guard does it."""
    now = [1000.0]
    monkeypatch.setattr(g.time, "monotonic", lambda: now[0])
    shell = Shell()
    guard = g.CameraGuard(Devices(), Connections(), lambda host: shell, armed=lambda: True, run_async=False)
    assert not guard.rebooting
    guard.rebootConfirmed()
    assert "reboot" in shell.ran[-1] and guard.rebooting
    sent = len(shell.ran)
    guard.rebootConfirmed()
    assert len(shell.ran) == sent, "not twice while it restarts"
    guard.tick()
    assert guard.rebooting, "an answer within seconds is from before it went down"
    now[0] += 40
    guard.tick()
    assert not guard.rebooting


def test_reboot_one_camera_from_its_settings_on_the_home_screen():
    """«Менше кнопок» (owner, 2026-12-05): the camera's ⚙ restarts that camera, not the flying one; there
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
    guard.rebootFor("other")
    assert (
        hosts == [] and guard.reportFor == "other" and "не знає" in guard.message
    ), "FC data that say nothing = maybe armed"
    ground["ok"] = True
    guard.rebootFor("other")
    assert hosts[-1] == "192.168.1.20" and guard.message.startswith("Камера перезапускається")
    guard.reboot()
    assert "не знає" in guard.message, "the flight screen's rule is unchanged"
    guard.rebootFor("nope")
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


def test_the_flown_camera_keeps_its_notes_on_the_home_screen():
    # Owner's drone over Starlink 2026-12-11: the station on the home screen left no note, Uhiles' uhguard rebooted the
    # disarmed camera after 180 s («no station for 187 s: reboot»).
    shell = Shell()
    devices = Devices()
    guard = g.CameraGuard(devices, Connections(), lambda host: shell, armed=lambda: None, run_async=False)
    guard.tick()
    shell.ran.clear()
    devices.activeId = ""  # «Вийти»: the home screen
    guard.tick()
    assert len(shell.ran) == 1 and g.NOTE in shell.ran[0], "the camera flown last still gets its note"


def test_a_camera_never_flown_gets_no_note_from_the_home_screen():
    shell = Shell()
    devices = Devices()
    devices.activeId = ""
    guard = g.CameraGuard(devices, Connections(), lambda host: shell, armed=lambda: None, run_async=False)
    guard.tick()
    assert shell.ran == []


def test_the_last_noted_camera_keeps_its_notes_after_the_station_restarts(tmp_path):
    # Owner's drone 2026-12-11 20:33: the station restarted for its 2.1.18 update and stayed on the home screen; the new
    # run knew no flown camera, left no note, and uhguard rebooted the camera 80 s after the station was back up.
    memory = tmp_path / "camera-guard.json"
    shell = Shell()
    devices = Devices()
    first = g.CameraGuard(
        devices, Connections(), lambda host: shell, armed=lambda: None, run_async=False, memory=memory
    )
    first.tick()
    first.stop()
    devices.activeId = ""  # the next run starts on the home screen
    shell.ran.clear()
    again = g.CameraGuard(
        devices, Connections(), lambda host: shell, armed=lambda: None, run_async=False, memory=memory
    )
    again.tick()
    assert any(g.NOTE in command for command in shell.ran), "the camera noted last run still hears the station"
    again.stop()


def test_a_forgotten_camera_is_not_noted_after_a_restart(tmp_path):
    memory = tmp_path / "camera-guard.json"
    memory.write_text('{"device": "gone"}', encoding="utf-8")

    class NoHost(Connections):
        def control_host(self, device):
            return ""

    devices = Devices()
    devices.activeId = ""
    shell = Shell()
    guard = g.CameraGuard(devices, NoHost(), lambda host: shell, armed=lambda: None, run_async=False, memory=memory)
    guard.tick()
    assert shell.ran == []


def test_the_restart_note_goes_away_once_the_camera_is_back_or_its_time_is_over(monkeypatch):
    # Bench 2.1.44, bug 3: «Камера перезапускається…» stayed in the camera's ⚙ after it was back.
    import camera_journal

    now = [1000.0]
    clock = lambda: now[0]  # noqa: E731
    pending = camera_journal.restart_pending
    monkeypatch.setattr(camera_journal, "restart_pending", lambda device: pending(device, clock=clock))
    for name in ("restart_begins", "restart_ends"):
        real = getattr(camera_journal, name)
        monkeypatch.setattr(camera_journal, name, lambda *a, _real=real, **k: _real(*a, clock=clock, **k))
    camera_journal.clear()
    guard = g.CameraGuard(
        Devices(), Connections(), lambda host: Shell(), armed=lambda: None, run_async=False, on_ground=lambda: True
    )
    for back in (True, False):
        guard.rebootFor("cam")
        assert guard.message.startswith("Камера перезапускається")
        now[0] += 20
        guard.armedChanged()
        assert guard.message.startswith("Камера перезапускається"), "still away"
        if back:
            now[0] += 40
            camera_journal.heard("192.168.1.10", agent=True, clock=clock)
        else:
            now[0] += camera_journal.RESTART_CALM_S
        guard.armedChanged()
        assert guard.message == "" and not guard.rebooting
    guard.rebootFor("cam")
    guard._message = "Камера не підключена"  # another answer since: not touched
    now[0] += 500
    guard.armedChanged()
    assert guard.message == "Камера не підключена"
    camera_journal.clear()
