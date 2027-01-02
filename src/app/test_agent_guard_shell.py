"""camera_agent_wire.agent_guard, run by a real shell on a camera's /tmp and /proc in a folder (audit 2.1.48, F1)."""

import os
import shutil
import subprocess

import pytest

import camera_agent as ca

ID_A, ID_B = ca.owner_of(b"a" * 32), ca.owner_of(b"b" * 32)
SH = shutil.which("sh")


class Cam:
    """/tmp and /proc of a camera in a folder; the running agents by their command lines."""

    def __init__(self, path):
        self.path = path
        (path / "tmp").mkdir()
        (path / "proc").mkdir()
        (path / "proc" / "uptime").write_text("1000.55 1.0\n")
        self.pids = []

    def agent(self, pid, line):
        (self.path / "proc" / str(pid)).mkdir()
        (self.path / "proc" / str(pid) / "cmdline").write_bytes(line.replace(" ", "\0").encode() + b"\0")
        self.pids.append(str(pid))

    def file(self, name, text):
        (self.path / "tmp" / name).write_bytes(text.encode())

    def run(self, command):
        text = command.replace("/tmp/", "tmp/").replace("/proc/", "proc/")
        text = f"pidof() {{ echo '{' '.join(self.pids)}'; }}; " + text
        done = subprocess.run(
            [SH, "-c", text], cwd=self.path, capture_output=True, env=dict(os.environ, LC_ALL="C.UTF-8")
        )
        assert not done.stderr, done.stderr.decode(errors="replace")
        return done.returncode, done.stdout.decode()

    def guard(self, me=ID_B, name="ПК Б", control=False, left="", known="", claimed=False):
        if not claimed:
            (self.path / "tmp" / "uhagent.claim").unlink(missing_ok=True)
        code, out = self.run(ca.agent_guard(me, name, control=control, left=left, known=known) + "; echo passed")
        assert (code == 0 and "passed" in out) or (code == ca.GUARD_REFUSED and "passed" not in out), (code, out)
        return "" if code == 0 else out.split("uh_refused=")[1].strip()


@pytest.fixture
def cam(tmp_path):
    if not SH:
        pytest.skip("no sh")
    return Cam(tmp_path)


STEERS, BOOT, SCAN = (
    "/usr/bin/uhagent /etc/uhagent.conf",
    "/usr/bin/uhagent /tmp/uhagent.boot.conf",
    "/usr/bin/uhagent --scan-fc --hold",
)
SESSION_A = f"control=2\nport=/dev/ttyS2\nowner={ID_A}\nowner_name=ПК А\nstarted=40\n"


def test_guard_another_stations_agent(cam):
    assert cam.guard() == "", "an empty camera"
    cam.file("uhagent.session", SESSION_A)
    cam.agent(20, SCAN)
    assert cam.guard() == "", "a file left by an agent that is gone, and the scanner"
    cam.agent(21, STEERS)
    assert cam.guard() == "foreign" and cam.guard(control=True) == "foreign"
    assert cam.guard(left=ID_A) == "foreign", "marked in use since"
    assert cam.guard(known="*") == "", "this station is that agent's pilot now (a handover whose note was lost)"
    assert cam.guard(me=ID_A, name="ПК А") == ""
    cam.file("uhagent.session", SESSION_A.replace("control=2", "control=0"))
    assert cam.guard() == "foreign" and cam.guard(left=ID_A) == ""


def test_guard_the_agents_own_word_comes_first(cam):
    """Who its pilot is, the agent says at once; the session's owner is written over a later login of the new pilot's."""
    cam.agent(21, STEERS)

    def word(pilot, at=999):
        cam.file("uhagent.armed", f"armed=u\nat={at}\nfly=1\npilot={pilot}\n")

    a, b = {"me": ID_A, "name": "ПК А"}, {"me": ID_B, "name": "ПК Б"}
    cam.file("uhagent.session", SESSION_A)
    for control in (True, False):
        word(ID_B)
        assert cam.guard(**a, control=control) == cam.guard(**a, control=control, known="*") == "foreign", "B flies"
        assert cam.guard(**b, control=control) == "", "B's own note was lost: still its agent"
        for silent in (("",), (ID_B, 990)):
            word(*silent)
            assert cam.guard(**a, control=control) == "" and cam.guard(**b, control=control, known="*") == "foreign"
    # Parked on the ground and silent for 10 s: the agent names its station for 20 s, another one may replace it already.
    word(ID_A)
    assert cam.guard(**b, left=ID_A) == "foreign", "not parked"
    cam.file("uhagent.session", SESSION_A.replace("control=2", "control=0"))
    assert cam.guard(**b, left=ID_A) == "" and cam.guard(**b) == "foreign"
    # Stations without a secret of their own are all «0»: the name tells them apart.
    cam.file("uhagent.session", "control=2\nowner_name=ПК А\n")
    word("0")
    assert cam.guard(me="0", name="ПК Б") == "foreign" and cam.guard(me="0", name="ПК А") == ""
    for control in (True, False):  # started without Credential Manager, which works again: still this station's agent
        assert cam.guard(**a, control=control) == "" and cam.guard(**b, control=control) == "foreign"
    # An agent from before 2.1.54 says nothing of it: what the caller knew counts.
    cam.file("uhagent.session", SESSION_A)
    cam.file("uhagent.armed", "armed=0\nat=999\n")
    assert cam.guard(**b, known="*") == "" and cam.guard(**b) == "foreign"


def test_guard_without_credential_manager_names_count(cam):
    cam.file("uhagent.session", "control=0\nowner_name=ПК А\nstarted=40\n")
    cam.agent(21, STEERS)
    assert cam.guard(me="0", name="ПК Б") == "foreign" and cam.guard(me="0", name="ПК А") == ""


def test_guard_the_images_own_agent_never_stops_a_pilot_getting_the_controls_back(cam):
    cam.file("uhagent.session", SESSION_A.replace("control=2", "control=0"))
    cam.agent(21, BOOT)
    assert cam.guard(control=True) == "", "it steers nothing"
    assert cam.guard() == "foreign", "its station may be about to take the controls"


@pytest.mark.parametrize(
    "name, text, refused",
    [
        (f"uh_station.{ID_A}", "at=941\narmed=1\n", True),
        ("uh_station", "at=990\narmed=1\nstation=10.0.0.5\n", True),
        ("uh_station", f"at=990\narmed=1\nstation=10.0.0.5\nid={ID_B}\n", False),
        (f"uh_station.{ID_A}", "at=939\narmed=1\n", False),
        (f"uh_station.{ID_A}", "at=990\narmed=0\n", False),
        (f"uh_station.{ID_A}", "at=990\narmed=u\n", False),
        (f"uh_station.{ID_B}", "at=990\narmed=1\n", False),
        (f"uh_station.{ID_A}.new", "at=990\narmed=1\n", False),
        (f"uh_station.{ID_A}", "at=\narmed=1\n", False),
        (f"uh_station.{ID_A}", "junk", False),
    ],
)
def test_guard_the_notes(cam, name, text, refused):
    cam.file(name, text)
    assert cam.guard() == ("armed" if refused else "")
    assert cam.guard(control=True) == "", "the pilot's own way back is never stopped by a reader's note"


def test_guard_two_stations_starting_at_once(cam):
    assert cam.guard(me=ID_A, name="ПК А") == ""
    assert cam.guard(claimed=True) == "starting", "A is just starting its agent"
    assert cam.guard(me=ID_A, name="ПК А", claimed=True) == "", "its own next command goes on"
    assert cam.guard(control=True, claimed=True) == "", "a pilot getting the controls back goes first"
    assert cam.guard(me=ID_A, name="ПК А", claimed=True) == "starting"
    (cam.path / "proc" / "uptime").write_text("1021.00 1.0\n")
    assert cam.guard(me=ID_A, name="ПК А", claimed=True) == ""


def test_unpark_only_the_own_file(cam):
    cam.file("uhagent.session", SESSION_A.replace("control=2", "control=0"))
    assert cam.run(ca.unpark_command(ID_B))[0] != 0
    assert "control=0" in (cam.path / "tmp" / "uhagent.session").read_text(encoding="utf-8")
    assert cam.run(ca.unpark_command(ID_A))[0] == 0
    text = (cam.path / "tmp" / "uhagent.session").read_text(encoding="utf-8")
    assert "control=2" in text and "control=0" not in text and f"owner={ID_A}" in text


@pytest.mark.parametrize("command", ("STOP", "PARK"))
def test_stop_and_park_touch_only_this_stations_agent(cam, command):
    """A station's login comes late: another one has the drone by now (its agent flies, or is just being put)."""
    text = getattr(ca, command)
    cam.agent(4999999, STEERS)
    named = "control=2\nowner_name=ПК А\n"  # a station without a secret of its own

    def done(me, name, session, pilot=None, at=999, claim=""):
        for file, lines in (
            ("uhagent.session", session),
            ("uhagent.armed", "" if pilot is None else f"armed=u\nat={at}\nfly=1\npilot={pilot}\n"),
            ("uhagent.claim", claim),
        ):
            (cam.path / "tmp" / file).unlink(missing_ok=True)
            if lines:
                cam.file(file, lines)
        code, out = cam.run("kill() { echo killed $1; }; " + ca.own_agent_only(me, name) + text)
        assert code == 0
        left = cam.path / "tmp" / "uhagent.session"
        touched = bool(session) and (not left.exists() or left.read_bytes() != session.encode())
        assert ("killed 4999999" in out) == (touched and command == "STOP"), out
        return touched

    # No word of the agent (before 2.1.54, or a stale one): the session's owner.
    for old in ({}, {"pilot": ID_B, "at": 900}, {"pilot": ""}):
        assert done(ID_A, "ПК А", SESSION_A, **old) and done(ID_A, "інша назва", SESSION_A, **old)
        assert not done(ID_B, "ПК Б", SESSION_A, **old)
        assert not done(ID_B, "ПК А", SESSION_A, **old), "the same name, another station"
        assert not done("0", "ПК А", SESSION_A, **old)
        assert done("0", "ПК А", named, **old) and not done(ID_B, "ПК Б", named, **old)
    # The agent says who its pilot is; the session names him only after a login of his own.
    assert not done(ID_A, "ПК А", SESSION_A, pilot=ID_B), "the new pilot has not written his note yet"
    assert done(ID_B, "ПК Б", SESSION_A, pilot=ID_B), "his note was lost: still his own agent"
    assert done(ID_A, "ПК А", named, pilot="0") and not done(ID_B, "ПК Б", named, pilot="0"), "no secret at its start"
    # Another station puts its agent there now: the word is the killed agent's.
    other = f"at=990\nowner={ID_B}ПК Б\n"
    assert not done(ID_A, "ПК А", SESSION_A, pilot=ID_A, claim=other)
    assert done(ID_A, "ПК А", SESSION_A, pilot=ID_A, claim=other.replace("990", "900")), "long over"
    assert done(ID_A, "ПК А", SESSION_A, pilot=ID_A, claim=f"at=990\nowner={ID_A}ПК А\n")
