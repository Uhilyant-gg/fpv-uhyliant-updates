"""ZeroTier installed on the camera by the station (owner, 2026-12-06, option «А»)."""

import hashlib
import shutil
import subprocess

import pytest

import camera_guard
import camera_zerotier as cz

BIN = b"\x7fELF zerotier 1.14.2"
INFO = "200 info 89e92ceee5 1.14.2 ONLINE"


class Session:
    def __init__(self, files=None, free_kb=50_000, starts=True, firmware=""):
        self.files = dict(files or {})
        self.free_kb, self.starts, self.firmware = free_kb, starts, firmware
        self.ran, self.running = [], False

    def put(self, path, data, mode):
        self.files[path] = bytes(data)

    def run(self, command):
        self.ran.append(command)
        if command.startswith(f"[ -f {cz.INIT} ]"):
            out = ["ours"] if cz.INIT in self.files else []
            out += [self.firmware] if self.firmware else ([cz.PROGRAM] if cz.PROGRAM in self.files else [])
            return 0, "\n".join(out)
        if command.startswith("md5sum"):
            path = command.split()[1]
            return 0, hashlib.md5(self.files[path]).hexdigest() if path in self.files else ""
        if command.startswith("echo free="):
            size = str(len(self.files[cz.PROGRAM])) if cz.PROGRAM in self.files else ""
            free = "" if self.free_kb is None else str(self.free_kb)
            return 0, f"free={free}\nsize={size}"
        if command == f"{cz.INIT} start":
            self.running = self.starts and cz.PROGRAM in self.files
        if command.startswith("zerotier-cli info"):
            if self.firmware:
                return 0, INFO
            return (0, INFO) if self.running else (1, "")
        return 0, ""


def test_a_camera_without_zerotier_gets_ours_and_it_answers():
    session = Session()
    assert cz.install(session, BIN, sleep=lambda s: None) == {"state": "ours", "node": "89e92ceee5"}
    assert session.files[cz.PROGRAM] == BIN and session.files[cz.INIT] == cz.INIT_SCRIPT.encode()
    assert any("ln -sf zerotier-one /usr/sbin/zerotier-cli" in c for c in session.ran)


def test_the_same_version_is_not_copied_again():
    session = Session({cz.PROGRAM: BIN, cz.INIT: cz.INIT_SCRIPT.encode()})
    session.put = lambda *a: pytest.fail("copied again")
    assert cz.install(session, BIN, sleep=lambda s: None)["state"] == "ours"


def test_an_older_build_of_ours_is_replaced():
    session = Session({cz.PROGRAM: b"old", cz.INIT: cz.INIT_SCRIPT.encode()})
    assert cz.install(session, BIN, sleep=lambda s: None)["state"] == "ours"
    assert session.files[cz.PROGRAM] == BIN
    assert any("killall zerotier-one" in c for c in session.ran), "the old one stopped first"


def test_the_firmwares_own_zerotier_is_left_alone():
    session = Session(firmware="/usr/bin/zerotier-cli")
    assert cz.install(session, BIN) == {"state": "firmware", "node": "89e92ceee5"}
    assert session.files == {}


def test_no_room_on_the_camera_is_said():
    session = Session(free_kb=900)
    assert cz.install(session, BIN + b"x" * 2_000_000)["state"] == "no-space"
    assert cz.PROGRAM not in session.files


def test_a_program_that_never_answers_is_a_failure():
    now = [0.0]

    def sleep(s):
        now[0] += s

    session = Session(starts=False)
    assert cz.install(session, BIN, clock=lambda: now[0], sleep=sleep, start_s=10)["state"] == "failed"


def test_node_is_read_only_from_a_good_answer():
    assert cz.node_of(INFO) == "89e92ceee5"
    assert cz.node_of("") == cz.node_of("200 info nonsense") == cz.node_of("Error connecting") == ""


def test_peers_d_is_in_ram_where_the_forget_script_looks():
    # S01uhforget (camera_guard) and this start script put the same folder on a tmpfs.
    assert f"{cz.HOME}" in camera_guard.FORGET_SCRIPT
    assert f"D={cz.HOME}" in cz.INIT_SCRIPT and "$D/peers.d tmpfs" in cz.INIT_SCRIPT


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh")
def test_the_start_script_is_valid_shell():
    subprocess.run(["sh", "-n"], input=cz.INIT_SCRIPT, text=True, check=True)


def test_the_build_is_pinned_to_1_14_2():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "tools" / "build_zerotier.py"
    spec = importlib.util.spec_from_file_location("build_zerotier", path)
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    # Never 1.16+ (licence, CLAUDE.md): the pinned source and the station agree.
    assert build.VERSION == cz.VERSION == "1.14.2" and len(build.SHA256) == 64
    assert build.TARGETS["arm"][0] == cz.BINARY


def test_an_unreadable_df_never_stops_it():
    # The virtual camera's chroot (and maybe a camera) answers df with nothing: the write itself tells.
    session = Session(free_kb=None)
    assert cz.install(session, BIN, sleep=lambda s: None)["state"] == "ours"


def test_a_write_that_fails_with_no_df_is_no_space():
    session = Session(free_kb=None)

    def full(*a):
        raise OSError("no space")

    session.put = full
    assert cz.install(session, BIN)["state"] == "no-space"
