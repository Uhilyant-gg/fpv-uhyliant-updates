"""Two copies of the firmware on the camera, the station's side: camera_copies and its places in camera_reflash,
camera_prepare and camera_add. The camera is a fake that answers as `uhupgrade` does."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile

import pytest

import camera_add
import camera_copies
import camera_guard
import firmware_pin
import own_firmware
import test_flash_mark as tfm
from camera_copies import CopiesWatch
from camera_reflash import CHIP_COMMAND, PACKAGE, TEXT, UPGRADE_KEEP, CameraReflash

OLD, NEW = "2.1.49", "2.1.50"


@pytest.fixture(autouse=True)
def pinned(monkeypatch):
    monkeypatch.setattr(firmware_pin, "OWN", {"ssc30kq": {"version": NEW}})


def release(version):
    return f"BUILD_OPTION=uhyliant\nUHYLIANT_VERSION={version}\n"


def package(tmp_path, tool=True):
    """An Uhiles package; tool: with uhupgrade and the version, as from the first firmware with two copies on."""
    path = tfm.package(tmp_path)
    if not tool:
        return path
    out = io.BytesIO()
    with tarfile.open(path) as old, tarfile.open(fileobj=out, mode="w:gz") as new:
        for member in old.getmembers():
            new.addfile(member, old.extractfile(member))
        for name, data in (("uhupgrade", b"#!/bin/sh\n# the new image's\n"), ("uhversion", NEW.encode() + b"\n")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            new.addfile(info, io.BytesIO(data))
    two = tmp_path / "two.tgz"
    two.write_bytes(out.getvalue())
    return two


class Camera(tfm.Camera):
    """layout: "" a firmware without uhupgrade, "one", "ab". log: what uhupgrade says, one answer a look."""

    def __init__(self, layout="", version=OLD, able="0", asked=True, state="ok", more=(), **options):
        super().__init__(release=release(version), camera_id="c1", **options)
        self.layout, self.able, self.asked, self.state, self.more = layout, able, asked, state, dict(more)
        self.version, self.up, self.logs, self.note = version, 9000, [], False
        self.fresh = True  # no log of a command in /tmp: restarted since
        self.busy = False  # uhupgrade works right now (its lock)
        self.starts = []  # what the camera is after each restart: a change of this object

    def words(self):
        out = [f"layout={self.layout}", f"version={self.version}"]
        out += [f"state={self.state}"] if self.layout == "ab" else [f"able={self.able}", "why=its loader"]
        return "\n".join(out + [f"{k}={v}" for k, v in self.more.items()])

    def restart(self):
        self.up, self.fresh = 1, True
        if self.starts:
            self.starts.pop(0)(self)
        self.release = release(self.version)

    def shell(self, host, user, password):
        session, base, camera = super().shell(host, user, password), None, self
        base = session.run

        def run(command):
            if camera_copies.SPLIT in command:
                camera.ran.append(command)
                words = camera.words() if camera.layout else ""
                words = f"fresh=1\n{words}" if camera.fresh or camera_copies.LOG not in command else words
                words = f"busy=1\n{words}" if camera.busy else words
                return 0, f"{camera.release}{camera_copies.SPLIT}\nup={int(camera.up)}\n{words}"
            if command.startswith(f"sh {camera_copies.SENT_TOOL}") and " status " in command:
                camera.ran.append(command)
                return 0, f"layout=one\nable={camera.able}\nwhy=its loader"
            if command == camera_copies.ASKED:
                return (0 if camera.asked else 1), ""
            if command.startswith(f"tail -n 5 {camera_copies.LOG}"):
                said = camera.logs.pop(0) if camera.logs else ConnectionError
                if said is ConnectionError:
                    camera.restart()
                    raise ConnectionError("the camera restarts")
                if "done=" in said:
                    camera.restart()
                return 0, said
            if command.startswith(camera_copies.HAS_NOTE):
                camera.note = True
            if f"> {camera_copies.LOG}" in command:
                camera.fresh = False
            return base(command)

        session.run = run
        return session


def reflash_of(tmp_path, camera, tool=True, copies=None, **more):
    devices = tfm.Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}])
    marks = tfm.registry(tmp_path)
    clock = [0.0]

    def sleep(seconds):
        clock[0] += seconds
        camera.up += seconds

    acquisition = tfm.Acquisition(package(tmp_path, tool))
    acquisition.fetch_own_bytes = lambda platform: (tmp_path / ("two.tgz" if tool else "x")).read_bytes()
    if not tool:
        acquisition.fetch_own_bytes = lambda platform: package(tmp_path, False).read_bytes()
    acquisition.fetch_stock_bytes = acquisition.fetch_own_bytes
    from test_own_firmware import Vault
    import station_ssh_key

    more.setdefault("backup_root", lambda: tmp_path)
    reflash = CameraReflash(
        devices,
        tfm.Passwords(),
        camera.shell,
        acquisition,
        marks,
        ssh_key=station_ssh_key.StationSshKey(Vault()),
        run_async=False,
        sleep=sleep,
        clock=lambda: clock[0],
        **more,
    )
    reflash.copies = copies
    reflash._save_flash = lambda session, device_id, root: camera.ran.append("BACKUP") or "C:/copy"
    reflash.said = []
    reflash.changed.connect(lambda: reflash.said.append(reflash.stateFor("c1").get("text", "")))
    return reflash, marks


def index(camera, words):
    return next((i for i, c in enumerate(camera.ran) if words in c), -1)


# --- the update ------------------------------------------------------------------------------------------------


def test_two_copies_the_other_one_is_written_and_no_loader_setting_is_touched(tmp_path):
    camera = Camera("ab")
    camera.logs = ["uhu: step=write percent=40", "uhu: step=write percent=100\nuhu: done=reboot copy b holds it"]
    reflash, marks = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "done" and state["copies"] == {"to": NEW, "from": OLD}
    assert index(camera, f"{camera_copies.OWN_TOOL} install") > 0, "the running image's own tool writes"
    assert index(camera, "fw_setenv") == -1 and index(camera, "sysupgrade --archive") == -1
    assert camera_copies.SENT_TOOL not in camera.files
    assert "Записую прошивку в запасну копію" in reflash.said
    assert marks.pending_for("c1"), "a camera back at another address is still known"


def test_nothing_is_written_when_somebody_took_off_while_the_package_was_on_its_way(tmp_path):
    """The notes of every station on the camera (camera_touch, 2.1.49) are looked at right before uhupgrade too."""
    camera = Camera("ab")
    reflash, marks = reflash_of(tmp_path, camera)
    looks = iter(("", "flying"))
    reflash._touch.look = lambda session: next(looks)
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1") == {"state": "failed", "text": TEXT["flying"]}
    assert index(camera, "install") == -1 and not marks.pending_for("c1")


def test_nothing_is_written_when_somebody_took_off_during_the_backup_of_the_old_flash(tmp_path):
    camera = Camera("", asked=True)
    reflash, marks = reflash_of(tmp_path, camera, backup_root=lambda: tmp_path)
    flown = []
    reflash._save_flash = lambda session, device_id, root: flown.append("flying")
    reflash._touch.look = lambda session: "".join(flown)
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1") == {"state": "failed", "text": TEXT["flying"]}
    assert index(camera, "fw_setenv") == -1 and index(camera, " install ") == -1 and not marks.pending_for("c1")


@pytest.mark.parametrize("asked", (True, False))
def test_one_copy_becomes_two(tmp_path, asked):
    camera = Camera("", asked=asked)
    if not asked:
        camera.logs = ["uhu: done=probe the loader is asked"]
        camera.starts = [lambda c: setattr(c, "asked", True)]
    camera.logs += ["uhu: step=settings percent=0", "uhu: step=write percent=7", ConnectionError]
    saved = []
    reflash, _ = reflash_of(tmp_path, camera, backup_root=lambda: tmp_path)
    reflash._save_flash = lambda session, device_id, root: saved.append(root) or ""
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1")["copies"] == {"to": NEW, "from": OLD}
    installs = [i for i, c in enumerate(camera.ran) if f"sh {camera_copies.SENT_TOOL} install" in c]
    assert len(installs) == (1 if asked else 2)
    keys = index(camera, "fw_setenv uh_keys")
    assert keys < installs[-1] and (asked or installs[0] < keys), "the loader's settings are not touched for a question"
    assert saved == [tmp_path], "the whole old flash went to the PC first"
    assert camera.files[camera_copies.SENT_TOOL].startswith(b"#!/bin/sh")
    if not asked:
        assert TEXT["ask-loader"] in reflash.said


def test_the_question_s_restart_without_its_last_word_is_not_taken_for_a_finished_update(tmp_path):
    """uhupgrade restarts the camera right after «done=probe», the log is read every 3 s: the word is easily missed."""
    camera = Camera(asked=False)

    def came_back(cam):
        cam.asked = True

    def second_copy(cam):
        cam.layout, cam.version, cam.state = "ab", NEW, "trial"

    camera.starts = [came_back, second_copy]
    camera.logs = [ConnectionError, "uhu: step=write percent=50", ConnectionError]
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", keep=True, ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "done" and state["copies"] == {"to": NEW, "from": OLD}, state
    assert len([x for x in camera.ran if f"{camera_copies.SENT_TOOL} install" in x]) == 2, "asked, then written"
    assert camera.layout == "ab"


@pytest.mark.parametrize("asked", (True, False))
def test_the_first_change_never_begins_without_a_copy_of_the_flash(tmp_path, asked):
    """Before the first write of any kind (the question to the boot loader is one too): read once more, then stopped."""
    from camera_flash_backup import BackupError

    camera = Camera("", asked=asked)
    camera.logs = [ConnectionError]
    reflash, marks = reflash_of(tmp_path, camera)
    tries = []

    def fails(*_):
        tries.append(1)
        raise BackupError(f"причина {len(tries)}", again=True)

    reflash._save_flash = fails
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert got["state"] == "failed" and "причина 1" in got["text"] and "нічого не змінено" in got["text"]
    assert not got.get("backup"), "no «Прошити без копії» here"
    assert len(tries) == 2 and not installs(camera) and index(camera, "fw_setenv") == -1
    assert index(camera, "sysupgrade --archive") == -1 and not marks.pending_for("c1")
    assert index(camera, f"rm -f {PACKAGE}") > 0, "the camera's memory is free again"


def test_a_full_disk_is_said_at_once_with_the_room_it_takes(tmp_path):
    from camera_flash_backup import TEXT as WORDS, BackupError

    camera, tries = Camera("", asked=False), []
    reflash, _ = reflash_of(tmp_path, camera)

    def fails(*_):
        tries.append(1)
        raise BackupError(WORDS["room"].format(mb=33, older=""))

    reflash._save_flash = fails
    reflash.start("c1", True, ground=True)
    assert "на диску ПК бракує місця, потрібно 33 МБ" in reflash.stateFor("c1")["text"]
    assert len(tries) == 1 and not installs(camera)


def test_a_copy_read_at_the_second_try_is_enough_and_is_made_once(tmp_path):
    from camera_flash_backup import BackupError

    camera, tries = Camera("", asked=False), []
    camera.starts = [lambda c: setattr(c, "asked", True)]
    camera.logs = ["uhu: done=probe x", "uhu: step=write percent=50", "uhu: done=reboot x"]
    reflash, _ = reflash_of(tmp_path, camera)

    def second(*_):
        assert not installs(camera), "before the question"
        tries.append(1)
        if len(tries) == 1:
            raise BackupError("не збігається", again=True)
        return "C:/copy"

    reflash._save_flash = second
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert (
        got["state"] == "done" and got["backupFolder"] == "C:/copy" and len(tries) == 2 and len(installs(camera)) == 2
    )


def test_an_update_between_two_copies_needs_no_copy_of_the_flash(tmp_path):
    camera = Camera("ab")
    camera.logs = ["uhu: done=reboot x"]
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1")["state"] == "done" and "BACKUP" not in camera.ran


@pytest.mark.parametrize("how", ("status", "install"))
def test_a_camera_that_cannot_is_updated_in_its_one_copy_and_that_is_said(tmp_path, how):
    camera = Camera("", able="1" if how == "status" else "0")
    camera.logs = ["uhu: error=cannot the loader cannot pick; nothing was written"]
    reflash, marks = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "done" and "copies" not in state
    assert index(camera, UPGRADE_KEEP) > 0, "today's update, its settings kept"
    assert camera.ran.count("BACKUP") == 1 and index(camera, "BACKUP") < index(camera, UPGRADE_KEEP)
    assert (index(camera, f"{camera_copies.SENT_TOOL} install") == -1) == (how == "status")
    assert camera_copies.TEXT["one-copy"] in reflash.said and "без запасної" in camera_copies.TEXT["one-copy"]
    assert marks.pending_for("c1").get("token"), "found again by its token, as today"


@pytest.mark.parametrize(
    "cmdline, loader, said",
    (
        ("console=ttyS0 uhprobe=ok", "", True),  # asked, and it can pick a copy
        ("console=ttyS0 uhslot=a", "1", True),  # it picks copies already: uhupgrade never asks it again
        ("console=ttyS0", "1", True),
        ("console=ttyS0", "", False),
        ("console=ttyS0", "0", False),
        ("console=ttyS0", None, False),  # no fw_printenv there: uhupgrade itself decides
    ),
)
@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell here")
def test_the_loader_counts_as_asked_by_the_same_two_words_as_on_the_camera(tmp_path, cmdline, loader, said):
    (tmp_path / "cmdline").write_text(cmdline + "\n")
    if loader is not None:
        tool = tmp_path / "fw_printenv"
        found = f"echo {loader}" if loader else "echo '## Error: \"uh_ab\" not defined' >&2; exit 1"
        tool.write_text(f'#!/bin/sh\n[ "$*" = "-n uh_ab" ] || exit 2\n{found}\n', newline="\n")
        tool.chmod(0o755)
    path = f"{tmp_path}{os.pathsep}{os.environ['PATH']}"
    command = camera_copies.ASKED.replace("/proc/cmdline", "cmdline")
    done = subprocess.run(
        [shutil.which("sh"), "-c", command], cwd=tmp_path, env=dict(os.environ, PATH=path), capture_output=True
    )
    assert (done.returncode == 0) == said and not done.stdout and not done.stderr


def installs(camera):
    return [c for c in camera.ran if f"{camera_copies.SENT_TOOL} install" in c]


def test_the_update_after_a_lost_first_change_is_one_whole_update(tmp_path):
    """Bench 2026-12-25, step 7.1: the first change was cut (or its three trials failed), the old firmware runs alone and
    took the whole flash for itself; the boot loader's settings are still those of two copies. uhupgrade does not ask it
    again and writes at once: no word of a question, the old flash goes to the PC first, the update is said to be done."""
    camera = Camera("", asked=True)

    def second_copy(c):
        c.layout, c.version, c.state = "ab", NEW, "trial"

    camera.starts = [second_copy]
    camera.logs = ["uhu: step=write percent=40", "uhu: step=check percent=50", ConnectionError]
    saved = []
    reflash, _ = reflash_of(tmp_path, camera, backup_root=lambda: tmp_path)
    reflash._save_flash = lambda session, device_id, root: saved.append(root) or ""
    reflash.start("c1", True, ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "done" and state["copies"] == {"to": NEW, "from": OLD}, state
    assert len(installs(camera)) == 1 and saved == [tmp_path] and index(camera, "fw_setenv uh_keys") > 0
    assert TEXT["ask-loader"] not in reflash.said


@pytest.mark.parametrize("state", ("trial", "ok"))
def test_a_restart_taken_for_the_question_that_was_the_update_itself(tmp_path, state):
    """A camera whose loader settings the station could not read: it comes back with the new firmware. Never «на камері
    вже стоїть ця сама прошивка: нічого не записано», and nothing is sent a second time."""
    camera = Camera("", asked=False)

    def second_copy(c):
        c.layout, c.version, c.state = "ab", NEW, state

    camera.starts = [second_copy]
    camera.logs = ["uhu: step=write percent=40", "uhu: step=check percent=50", ConnectionError]
    reflash, marks = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert got["state"] == "done" and got["copies"] == {"to": NEW, "from": OLD}, got
    assert got["text"] == camera_copies.TEXT["back"]
    assert len(installs(camera)) == 1


def test_the_camera_that_stays_away_after_a_lost_link(tmp_path):
    """Nobody knows how that write ended: no «Камеру прошито»; the watch says «не повернулась» in its time."""
    camera = Camera("ab", asked=True)
    camera.logs = ["uhu: step=write percent=40", ConnectionError]
    reflash, marks = reflash_of(tmp_path, camera)
    real = camera.shell

    def shell(*a):
        if any(" install " in c for c in camera.ran):
            raise OSError("no route")
        return real(*a)

    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert got["state"] == "done" and got["copies"] == {"to": NEW, "from": OLD}, got
    assert got["text"] == camera_copies.TEXT["lost"] and marks.pending_for("c1")


def test_one_press_never_writes_twice_by_itself(tmp_path):
    """The same camera, and the new firmware did not start: the old one is back. Said, and the next try is a press."""
    camera = Camera("", asked=False)
    camera.logs = ["uhu: step=write percent=40", "uhu: step=check percent=50", ConnectionError] * 6
    reflash, marks = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert got["state"] == "failed" and got["text"] == camera_copies.TEXT["failed"].format(version="v" + OLD, why="")
    assert len(installs(camera)) == 1 and not marks.pending_for("c1")
    assert index(camera, "sysupgrade --archive") == -1


@pytest.mark.parametrize("step", ("write percent=90", "check percent=50"))
@pytest.mark.parametrize("together", (True, False))
def test_a_write_that_then_waited_for_the_landing_is_not_repeated(tmp_path, step, together):
    camera = Camera("", asked=False)
    landing = "uhu: step=landing percent=0"
    said = [f"uhu: step={step}\n{landing}"] if together else [f"uhu: step={step}", landing]
    camera.logs = [*said, ConnectionError] * 3
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert len(installs(camera)) == 1 and reflash.stateFor("c1")["state"] == "failed"


@pytest.mark.parametrize("two", (True, False))
@pytest.mark.parametrize("last", ("", "settings percent=0", "write percent=40"))
def test_the_link_lost_during_the_write_is_no_finished_write(tmp_path, two, last):
    """Bench 2026-12-25, 5.8: «Камеру прошито» was said while the camera was still writing. It goes on by itself; the
    station waits for it, then follows the new copy as after any update."""
    camera = Camera("ab" if two else "", asked=True)
    camera.logs = [f"uhu: step={last}"] * bool(last) + [ConnectionError]
    silent, real, back = [5], camera.shell, []

    def restart():  # not yet: only the link is gone
        camera.up += 1

    camera.restart = restart

    def shell(*a):
        if camera.ran and any(" install " in c for c in camera.ran):
            assert not reflash.stateFor("c1").get("copies"), "not «done» before the camera is back"
            if silent[0]:
                silent[0] -= 1
                raise OSError("no route")
            camera.layout, camera.version, camera.state, camera.up, camera.fresh = "ab", NEW, "trial", 9, True
            camera.release = release(NEW)
            back.append(1)
        return real(*a)

    reflash, marks = reflash_of(tmp_path, camera)
    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert back and got["state"] == "done" and got["copies"] == {"to": NEW, "from": OLD}, got
    assert got["text"] == camera_copies.TEXT["back"], "never «вона перезапускається» of a camera that is back"
    assert camera_copies.TEXT["lost"] in reflash.said and marks.pending_for("c1")


@pytest.mark.parametrize("word", ("error=write it did not stick", "step=write percent=70"))
def test_a_write_that_failed_while_the_link_was_lost_is_said(tmp_path, word):
    """No restart to wait for: its own last word, else the watch says how it ended (its own limit)."""
    camera = Camera("ab")
    camera.logs = ["uhu: step=write percent=40", ConnectionError] + [f"uhu: {word}"] * 400
    camera.restart = lambda: setattr(camera, "busy", not word.startswith("error"))
    reflash, marks = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    if word.startswith("error"):
        assert got == {"state": "failed", "text": camera_copies.ERRORS["write"]} and not marks.pending_for("c1")
    else:
        assert got["state"] == "done" and got["copies"] == {"to": NEW, "from": OLD}, got


@pytest.mark.parametrize("dead", (True, False))
def test_the_link_lost_during_the_upload_is_said_and_that_nothing_changed(tmp_path, dead):
    camera = Camera("ab")
    reflash, marks = reflash_of(tmp_path, camera)
    real = camera.shell

    def shell(*a):
        session = real(*a)
        run, gone = session.run, []

        def put(*_, **__):
            gone.append(1)
            raise OSError("could not write")

        def after(command):
            if gone and dead:
                raise OSError("Socket is closed")
            return run(command)

        session.put, session.run = put, after
        return session

    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert got["state"] == "failed" and got["text"] == TEXT["send-lost" if dead else "failed"]
    assert index(camera, " install ") == -1 and not marks.pending_for("c1")
    assert "адаптер" not in TEXT["send-lost"] and "нічого не змінено" in TEXT["send-lost"]


def test_a_package_without_the_tool_is_todays_update(tmp_path):
    camera = Camera("")
    reflash, _ = reflash_of(tmp_path, camera, tool=False)
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1")["state"] == "done" and index(camera, UPGRADE_KEEP) > 0
    assert index(camera, "uh-upgrade") == -1 and camera_copies.TEXT["one-copy"] not in reflash.said


def test_the_operator_s_answer_about_the_ground_goes_along(tmp_path):
    """Both windows ask it already: the camera gets the word, the person gets no second question."""
    import camera_add

    assert "на землі" in camera_add.UPDATE_TEXT
    camera = Camera("ab")
    camera.logs = ["uhu: done=reboot copy b holds it"]
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert any(f"{camera_copies.OWN_TOOL} install {PACKAGE} ground >" in c for c in camera.ran)


@pytest.mark.parametrize("code", ("armed", "unknown", "older", "board", "busy", "trial", "room", "write", "package"))
def test_a_refusal_changes_nothing_and_gives_its_reason(tmp_path, code):
    camera = Camera("ab")
    camera.logs = [f"uhu: error={code} some English words"]
    reflash, marks = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state["text"] == camera_copies.ERRORS.get(code, camera_copies.ERRORS[""])
    assert code == "package" or state["text"] != camera_copies.ERRORS[""], "its own reason"
    assert index(camera, "sysupgrade --archive") == -1, "never over the copy that works"
    assert not marks.pending_for("c1")


def test_a_tool_that_dies_without_a_word_is_no_success(tmp_path):
    camera = Camera("ab")
    camera.logs = ["uhu: step=unpack percent=0"] * 200
    reflash, _ = reflash_of(tmp_path, camera)
    original = camera.shell

    def shell(*a):
        session = original(*a)
        run = session.run
        session.run = lambda c: (1, "") if c == camera_copies.UPDATING else run(c)
        return session

    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1")["state"] == "failed" and len(camera.logs) > 150


def test_the_stock_firmware_waits_for_one_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(firmware_pin, "stock", lambda platform: {"version": "2.6"})
    camera = Camera("ab", version=NEW)
    camera.logs = ["uhu: done=reboot trial start", "uhu: done=one-copy"]

    def trial(c):
        c.state, c.more = "trial", {"waits": "station"}

    camera.starts = [trial, lambda c: setattr(c, "layout", "one")]
    seen = []

    class Copies:
        def saw(self, device_id, what):
            seen.append(what["state"])
            camera.state, camera.more = "ok", {}  # heard: the camera confirms

        def forget(self, device_id): ...

        def ended(self, device_id): ...

    reflash, _ = reflash_of(tmp_path, camera, tool=False, copies=Copies())
    reflash.restoreStock("c1")
    assert reflash.stateFor("c1")["state"] == "done" and seen == ["trial"]
    leaves = [i for i, c in enumerate(camera.ran) if f"{camera_copies.OWN_TOOL} leave ground >" in c]
    assert len(leaves) == 2 and leaves[-1] < index(camera, "sysupgrade --archive")


def test_a_camera_that_does_not_come_back_between_two_steps_is_said(tmp_path):
    camera = Camera("", asked=False)
    camera.logs = ["uhu: done=probe the loader is asked"]
    reflash, _ = reflash_of(tmp_path, camera)
    camera.starts = [lambda c: setattr(reflash, "_shell", tfm_unreachable)]
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1")["text"] == TEXT["not-back"]


def tfm_unreachable(*_):
    raise ConnectionError("off")


# --- the link lost, two stations -------------------------------------------------------------------------------


class Followed:
    """CopiesWatch as camera_reflash uses it."""

    def __init__(self):
        self.jobs, self.over = [], 0

    def watch(self, *job):
        self.jobs.append(job)

    def forget(self, device_id): ...

    def saw(self, device_id, seen): ...

    def ended(self, device_id):
        self.over += 1


@pytest.mark.parametrize("where", ("start", "kill"))
def test_an_answer_lost_while_the_command_runs_is_followed(tmp_path, where):
    """The camera may be writing: never «спробуйте через адаптер», and somebody looks how it ends."""
    camera, dead = Camera("ab"), []
    camera.restart = lambda: None
    camera.logs = ["uhu: step=unpack percent=0"] * 400
    real = camera.shell

    def shell(*a):
        session = real(*a)
        run = session.run

        def lost(command):
            if dead:
                raise TimeoutError()
            if (
                where == "start"
                and f"> {camera_copies.LOG}" in command
                or where == "kill"
                and command == camera_copies.UPDATING
            ):
                run(command)
                dead.append(1)
                raise TimeoutError()
            return run(command)

        session.run = lost
        return session

    watch = Followed()
    reflash, marks = reflash_of(tmp_path, camera, copies=watch)
    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert got["state"] == "done" and got["text"] == camera_copies.TEXT["lost"], got
    assert [job[:3] for job in watch.jobs] == [("c1", NEW, OLD)] and marks.pending_for("c1")
    assert camera_copies.LOG in watch.jobs[0][3], "the watch knows by this press's log whether it has restarted"
    assert sum(" install " in c for c in camera.ran) == 1


def test_a_write_longer_than_the_wait_is_followed_not_called_refused(tmp_path):
    camera = Camera("ab")
    camera.logs, camera.restart, camera.busy = ["uhu: step=write percent=40"] * 4000, lambda: None, False
    real = camera.shell

    def shell(*a):
        session = real(*a)
        run = session.run

        def begun(command):
            camera.busy = camera.busy or " install " in command
            return run(command)

        session.run = begun
        return session

    watch = Followed()
    reflash, marks = reflash_of(tmp_path, camera, copies=watch)
    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert got["state"] == "done" and got["text"] == camera_copies.TEXT["late"], got
    assert camera_copies.ERRORS[""] not in reflash.said and watch.jobs and marks.pending_for("c1")


def test_the_watch_waits_while_the_camera_still_writes():
    camera = Camera("ab", version=OLD)
    camera.fresh, camera.busy = False, True
    w = Watch(camera)
    w.watch.watch("c1", NEW, OLD, camera_copies.LOG + ".x-1")
    assert w.tick() == "away" and w.tick(camera_copies.WAIT_S * 2) == "away"
    block = w.watch.blockFor("c1")
    assert block["state"] == "trial" and block["text"] == camera_copies.TEXT["late"]
    camera.restart()
    camera.busy, camera.version, camera.state, camera.release = False, NEW, "ok", release(NEW)
    assert w.tick() == "ok" and w.watch.blockFor("c1") == {}


def test_a_link_lost_while_the_copy_is_checked_is_no_restart(tmp_path):
    camera = Camera("ab")
    camera.logs = ["uhu: step=check percent=50", ConnectionError]
    real, silent = camera.shell, [4]
    camera.restart = lambda: None

    def shell(*a):
        if any(" install " in c for c in camera.ran):
            if silent[0]:
                silent[0] -= 1
                assert reflash.stateFor("c1")["state"] == "working"
                raise OSError("no route")
            camera.version, camera.state, camera.fresh, camera.release = NEW, "trial", True, release(NEW)
        return real(*a)

    reflash, _ = reflash_of(tmp_path, camera)
    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert camera_copies.TEXT["away"] in reflash.said and TEXT["reboot"] not in reflash.said
    assert got["state"] == "done" and got["text"] == camera_copies.TEXT["back"], got


def test_every_station_and_every_press_has_its_own_files_on_the_camera(tmp_path):
    """One log, one tool and one package for all: a second station's «busy» was read as this one's own answer."""
    logs = []
    for me in ("aaaaaaaa", "bbbbbbbb", "bbbbbbbb"):
        camera = Camera("", asked=True)
        camera.logs = ["uhu: done=reboot x"]
        reflash, _ = reflash_of(tmp_path, camera, station=lambda me=me: me)
        reflash.start("c1", True, ground=True)
        assert reflash.stateFor("c1")["state"] == "done"
        command = next(c for c in camera.ran if " install " in c)
        assert f"sh {camera_copies.SENT_TOOL}.{me} install {PACKAGE}.{me} ground" in command
        assert set(camera.files) == {f"{camera_copies.SENT_TOOL}.{me}", f"{PACKAGE}.{me}"}
        logs.append(command.split("> ")[1].split()[0])
        assert f"rm -f {camera_copies.LOG}.{me}-*" in command, "only its own older ones"
    assert len(set(logs)) == 3


def test_nothing_is_sent_beside_another_station_s_update(tmp_path):
    camera = Camera("ab")
    camera.busy = True
    reflash, marks = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1") == {"state": "failed", "text": camera_copies.ERRORS["busy"]}
    assert not camera.files and index(camera, " install ") == -1 and not marks.pending_for("c1")


@pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell here")
def test_the_look_tells_a_restart_by_its_own_log_and_a_running_update_by_the_lock(tmp_path):
    (tmp_path / "mine.log").write_text("x")
    (tmp_path / "tmp").mkdir()

    def said(log):
        command = camera_copies.look_command(log).replace("/tmp/uhupgrade.lock/pid", "pid")
        done = subprocess.run([shutil.which("sh"), "-c", command], cwd=tmp_path, capture_output=True, text=True)
        return camera_copies.parse(done.stdout)

    assert not said("mine.log")["fresh"] and said("other.log")["fresh"] and said("")["fresh"]
    assert not said("")["busy"]
    if os.name != "nt":  # Git's shell has its own process numbers
        (tmp_path / "pid").write_text(f"{os.getpid()}\n")
        assert said("")["busy"]


def test_a_link_lost_at_a_later_step_does_not_say_that_nothing_changed(tmp_path):
    camera = Camera("", asked=False)
    camera.logs = ["uhu: done=probe the loader is asked"]
    camera.starts = [lambda c: setattr(c, "asked", True)]
    reflash, _ = reflash_of(tmp_path, camera)
    real, dead = camera.shell, []

    def shell(*a):
        session = real(*a)
        run, put = session.run, session.put

        def sends(path, *rest):
            if path.startswith(PACKAGE) and installs(camera):
                dead.append(1)
                raise OSError("could not write")
            return put(path, *rest)

        def after(command):
            if dead:
                raise OSError("Socket is closed")
            return run(command)

        session.put, session.run = sends, after
        return session

    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert dead and got["text"] == TEXT["send-lost-later"] and "нічого не змінено" not in got["text"]
    assert "працює на попередній" in got["text"] and got["backupFolder"] == "C:/copy"


def test_a_loader_without_an_answer_means_one_copy_in_the_same_press(tmp_path):
    """It restarted with the question and nothing came back. Stopped there, the question stayed in the loader's settings."""
    camera = Camera("", asked=False)
    camera.logs = ["uhu: done=probe asked", "uhu: error=cannot this camera's loader cannot pick a copy"]
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert len(installs(camera)) == 2 and camera.ran.count("BACKUP") == 1
    assert index(camera, UPGRADE_KEEP) > index(camera, " install "), "its one copy is updated"
    assert reflash.stateFor("c1")["state"] == "done", reflash.stateFor("c1")


def test_a_loader_that_never_answers_is_not_asked_a_third_time(tmp_path):
    camera = Camera("", asked=False)
    camera.logs = ["uhu: done=probe asked"] * 5
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert len(installs(camera)) == 2 and reflash.stateFor("c1")["state"] == "failed"


@pytest.mark.parametrize("ground", (True, False))
def test_the_operators_word_goes_along_only_when_the_window_asked_for_it(tmp_path, monkeypatch, ground):
    camera = Camera("ab")
    camera.logs = ["uhu: done=reboot x"]
    reflash, _ = reflash_of(tmp_path, camera)
    with pytest.raises(TypeError):
        reflash.start("c1", True)
    reflash.start("c1", True, ground=ground)
    command = next(c for c in camera.ran if " install " in c)
    assert (" ground " in command) == ground
    assert "Дрон має стояти на землі" in camera_add.QUESTION and "Дрон має стояти на землі" in camera_add.UPDATE_TEXT
    session = camera.shell("192.168.1.10", "root", "x")
    with pytest.raises(TypeError):
        camera_copies.leave(session)
    with pytest.raises(TypeError):
        camera_copies.Install(session, {}, {})


@pytest.mark.parametrize(
    "when, words",
    (
        ("second pass", TEXT["send-lost-later"]),
        ("after cannot", TEXT["send-lost-later"]),
        ("first look", TEXT["send-lost"]),
        ("write start", TEXT["write-lost"]),
    ),
)
def test_a_link_lost_anywhere_is_not_sent_to_the_adapter(tmp_path, when, words):
    camera = Camera("", asked=False)
    camera.starts = [lambda c: setattr(c, "asked", True)]
    camera.logs = ["uhu: done=probe x" if when == "second pass" else "uhu: error=cannot x"]
    reflash, _ = reflash_of(tmp_path, camera)
    real, dead = camera.shell, []

    def shell(*a):
        session = real(*a)
        run = session.run

        def lost(command):
            hit = {
                "second pass": command == CHIP_COMMAND and installs(camera),
                "after cannot": command.startswith("mv ") or command.startswith("fw_printenv -n bootargs"),
                "first look": command == CHIP_COMMAND,
                "write start": UPGRADE_KEEP in command,
            }[when]
            if dead or hit and (when != "after cannot" or installs(camera)):
                dead.append(1)
                raise TimeoutError()
            return run(command)

        session.run = lost
        return session

    reflash._shell = shell
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert dead and got["state"] == "failed" and got["text"] == words and "адаптер" not in got["text"]


def test_a_copy_that_waits_for_the_landing_says_so(tmp_path):
    camera = Camera("ab")
    camera.logs = ["uhu: step=landing percent=0"] * 3 + ["uhu: done=reboot x"]
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert camera_copies.STEPS["landing"] in reflash.said and reflash.stateFor("c1")["state"] == "done"
    camera = Camera("ab")
    camera.logs, camera.restart = ["uhu: step=landing percent=0", ConnectionError], lambda: None
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert camera_copies.TEXT["late"] in reflash.said


def test_a_trial_that_goes_on_is_not_called_refused(tmp_path, monkeypatch):
    """«Повернути стандартну прошивку» from the second copy: the first one is on trial longer than the station waits."""
    monkeypatch.setattr(firmware_pin, "stock", lambda platform: {"version": "2.6"})
    camera = Camera("ab", version=NEW)
    camera.logs = ["uhu: done=reboot trial start"]
    camera.starts = [lambda c: (setattr(c, "state", "trial"), c.more.update(waits="video"))]
    reflash, _ = reflash_of(tmp_path, camera, tool=False)
    reflash.restoreStock("c1")
    assert reflash.stateFor("c1") == {"state": "failed", "text": camera_copies.ERRORS["trial"]}


def test_two_stations_read_the_flash_through_their_own_files(tmp_path, monkeypatch):
    """One name for both: a station read the other one's piece and its MD5 matched."""
    import camera_flash_backup

    used = []
    monkeypatch.setattr(
        camera_flash_backup, "read_flash", lambda *a, snapshot, **k: used.append(snapshot) or {"folder": "x"}
    )
    for me in ("aaaaaaaa", "bbbbbbbb"):
        reflash, _ = reflash_of(tmp_path, Camera(""), station=lambda me=me: me)
        CameraReflash._save_flash(reflash, None, "c1", tmp_path)
    assert used == [f"{camera_flash_backup.SNAPSHOT}.aaaaaaaa", f"{camera_flash_backup.SNAPSHOT}.bbbbbbbb"]


def test_a_way_back_that_the_camera_refused_unheard_is_said(tmp_path, monkeypatch):
    monkeypatch.setattr(firmware_pin, "stock", lambda platform: {"version": "2.6"})
    camera = Camera("ab", version=NEW)
    camera.restart = lambda: None
    camera.logs = [ConnectionError] + ["uhu: error=unknown the controller is silent"] * 4
    reflash, _ = reflash_of(tmp_path, camera, tool=False)
    reflash.restoreStock("c1")
    assert reflash.stateFor("c1")["text"] == camera_copies.ERRORS["unknown"]
    assert index(camera, "sysupgrade --archive") == -1


# --- after the restart -----------------------------------------------------------------------------------------


def seen(state="", layout="ab", version=NEW, up=20, **more):
    return dict({"layout": layout, "state": state, "version": version, "up": up}, **more)


@pytest.mark.parametrize(
    "what, expected",
    [
        (seen("ok"), "ok"),
        (seen("trial", waits="video"), "trial"),
        (seen("failed", version=OLD, to=NEW, why="video"), "failed"),
        (seen("ok", version=OLD), "failed"),  # the power went while the copy was written
        (seen("ready", version=OLD, to=NEW), "failed"),  # restarted, and the loader did not try it
        (seen(layout="one", version=OLD), "failed"),  # the change to two copies did not work out
        (seen(layout="", version=OLD), "failed"),
        (seen(layout="one"), "ok"),
        (seen(layout="", version=""), ""),
    ],
)
def test_outcome(what, expected):
    found = camera_copies.outcome(what, NEW, OLD)
    assert found.get("state", "") == expected
    if expected == "failed":
        assert "камера працює на попередній v2.1.49" in found["text"]
        assert ("немає відео" in found["text"]) == (what.get("why") == "video")


class Watch:
    """CopiesWatch over a fake camera, its clock turned by hand."""

    def __init__(self, camera, armed=None):
        self.now, self.camera, self.asked = 0.0, camera, []
        self.watch = CopiesWatch(
            lambda device_id, host: [("root", "x")],
            camera.shell,
            lambda device_id: "192.168.1.10",
            armed=lambda device_id: armed,
            station=lambda: "0123456789abcdef",
            run_async=False,
            clock=lambda: self.now,
        )
        self.watch.follow = self.asked.append

    def tick(self, seconds=5):
        self.now += seconds
        self.camera.up += seconds
        self.watch.tick()
        return self.watch.stateFor("c1").get("state")


def test_the_watch_follows_a_trial_to_its_end_and_holds_flight():
    camera = Camera("ab", version=NEW, state="trial", more={"waits": "video station"})
    camera.up = 1
    w = Watch(camera)
    w.watch.watch("c1", NEW, OLD)
    assert w.watch.blockFor("c1") == {}, "away: nothing to say yet"
    assert w.tick() == "trial" and w.asked == ["c1"]
    block = w.watch.blockFor("c1")
    assert block["state"] == "trial" and "немає відео, камера не чує станцію" in block["text"]
    note = next(c for c in camera.ran if c.startswith(camera_copies.HAS_NOTE))
    assert "armed=u" in note and camera_guard.NOTE in note, "only where the camera has no note at all"
    assert f"{camera_guard.NOTE}.0123456789abcdef" in note, "this station's own file (2.1.49)"
    camera.state, camera.more = "ok", {}
    assert w.tick() == "ok" and w.watch.blockFor("c1") == {}
    assert w.watch.textFor("c1") == "є запасна копія"
    w.watch.tick()
    assert w.asked[-1] == "", "the agent goes back to the home screen's camera"


def test_the_answer_of_the_time_before_the_restart_is_no_answer():
    camera = Camera("ab", version=OLD)
    camera.fresh = False
    w = Watch(camera)
    w.watch.watch("c1", NEW, OLD, camera_copies.LOG + ".x-1")
    assert w.tick() == "away"
    camera.restart()
    camera.state, camera.more = "failed", {"to": NEW, "why": "video"}
    assert w.tick() == "failed"
    assert "не запрацювала: немає відео" in w.watch.stateFor("c1")["text"]
    assert w.watch.blockFor("c1") == {}, "it flies on the previous version"
    assert w.watch.failedFor("c1", NEW) and not w.watch.failedFor("c1", "2.1.51"), "a newer version is offered again"


def test_a_camera_that_never_restarted_is_said_to_run_the_previous_firmware():
    """The link was lost while it wrote, and the write failed: it answers, but there is no restart to wait for."""
    camera = Camera("ab", version=OLD)
    camera.fresh = False
    w = Watch(camera)
    w.watch.watch("c1", NEW, OLD, camera_copies.LOG + ".x-1")
    assert w.tick() == "away" and w.tick(camera_copies.WAIT_S - 10) == "away", "it may still be writing"
    assert w.tick(10) == "failed"
    assert "камера працює на попередній" in w.watch.stateFor("c1")["text"]
    assert w.watch.blockFor("c1") == {}


def test_a_camera_that_does_not_return_and_one_that_cannot_decide_are_said():
    camera = Camera("ab", version=NEW, state="trial", more={"waits": "video"})
    w = Watch(camera)
    w.watch._shell = tfm_unreachable
    w.watch.watch("c1", NEW, OLD)
    assert w.tick() == "away" and w.tick(camera_copies.BACK_S) == "not-back"
    w.watch._shell = camera.shell
    camera.up = 1
    assert w.tick() == "trial", "still looked for"
    assert w.tick(camera_copies.TRIAL_S) == "undecided"
    assert w.watch.blockFor("c1")["problem"] and "(немає відео)" in w.watch.blockFor("c1")["text"]


def test_a_trial_found_by_any_look_is_followed():
    camera = Camera("ab", version=NEW, state="trial", more={"waits": "station", "to": NEW, "from": OLD})
    camera.up = 30
    w = Watch(camera)
    w.watch.saw("c1", camera_copies.parse(camera.release + camera_copies.SPLIT + "\nup=30\n" + camera.words()))
    assert w.watch.blockFor("c1")["state"] == "trial"
    camera.state = "ok"
    assert w.tick() == "ok"


def test_the_words_for_the_camera_firmware():
    text = camera_copies.copies_text
    assert text(seen("ok")) == "є запасна копія" and text(seen("trial")) == "перевіряє нову версію"
    assert text(seen(layout="one", able="1")) == "без запасної копії"
    assert text(seen(layout="one", able="0")) == "запасна копія буде з наступним оновленням"
    assert text(seen(layout="")) == "" and text({}) == "", "an older firmware: nothing is claimed"


def test_the_tool_comes_only_from_a_whole_package(tmp_path):
    assert camera_copies.tool_of(package(tmp_path).read_bytes())["version"] == NEW
    assert camera_copies.tool_of(package(tmp_path, False).read_bytes()) == {}
    assert camera_copies.tool_of(b"no package") == {}


def test_every_text_is_ukrainian_and_whole():
    for text in [*camera_copies.TEXT.values(), *camera_copies.ERRORS.values(), *camera_copies.STEPS.values()]:
        assert text and not any("a" <= c <= "z" for c in text.replace("{version}", "").replace("{why}", ""))


def test_own_firmware_is_still_asked_first(tmp_path):
    camera = Camera("ab", version=NEW)
    reflash, _ = reflash_of(tmp_path, camera)
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1")["text"] == TEXT["same"].format(version=NEW)
    assert own_firmware.is_ours(firmware_pin.parse_release(camera.release)) and not camera.files


# --- the update window and «▶» ---------------------------------------------------------------------------------


class Said:
    """CopiesWatch as the window and the preparation see it."""

    def __init__(self):
        self.state, self.block, self.failed, self.looks = {}, {}, "", []

    def stateFor(self, device_id):
        return dict(self.state)

    def blockFor(self, device_id):
        return dict(self.block)

    def failedFor(self, device_id, target):
        return self.failed

    def flashed_by_wire(self, device_id):
        self.state = {}

    def on_trial_now(self, device_id):
        return False

    def saw(self, device_id, seen):
        self.looks.append(seen)


def updating():
    """The window of an update up to the camera's restart into its second copy."""
    import test_camera_add as tca

    add, devices, prepare, reflash, now = tca.make_update()
    add.copies = Said()
    add.update("c1")
    add.confirm()
    add.copies.state = {"state": "away", "text": ""}
    reflash.finish(state="done", text="", copies={"to": NEW, "from": OLD})
    return add, devices, prepare, reflash


def test_the_window_says_updated_only_once_the_camera_confirmed_it():
    import test_camera_add as tca

    add, devices, prepare, reflash = updating()
    prepare.progress.emit("c1", "checked")
    prepare.update = {}
    devices.prepared()
    assert add.phase == "trial" and tca.states(add)["trial"] == "work", "prepared, not yet confirmed"
    add.copies.state = {"state": "trial", "text": camera_copies.TEXT["trial"]}
    add._update()
    assert add.phase == "trial"
    add.copies.state = {"state": "ok"}
    add._update()
    assert add.phase == "done" and "Прошивку оновлено" in add.text


NOT_BACK = {"state": "not-back", "text": camera_copies.TEXT["not-back"]}


@pytest.mark.parametrize("silent", (NOT_BACK, {"state": "away", "text": ""}, {}))
@pytest.mark.parametrize("prepared_first", (True, False))
def test_a_camera_that_goes_silent_on_trial_is_never_said_to_be_ready(silent, prepared_first):
    add, devices, prepare, reflash = updating()

    def prepared():
        prepare.progress.emit("c1", "checked")
        prepare.update = {}
        devices.prepared()

    if prepared_first:
        prepared()
        add.copies.state = {"state": "trial", "text": "x"}
        add._update()
    add.copies.state = dict(silent)
    add._update()
    if not prepared_first:
        prepared()
    assert add.phase == "trial" and add.text == silent.get("text", ""), "said, and followed on"
    add.copies.state = {"state": "trial", "text": "x"}
    add._update()
    assert add.phase == "trial" and add.text == "", "back again: the step says it"
    add.copies.state = {"state": "ok"}
    add._update()
    assert add.phase == "done"


@pytest.mark.parametrize("ends", ("failed", "not-back"))
def test_an_adapter_flash_after_a_failed_update_starts_afresh(ends):
    """The window stayed in «Камера перевіряє нову прошивку…» or showed the old failure, and «▶» stayed blocked."""
    add, devices, prepare, reflash = updating()
    camera = Camera("one", version=OLD)
    w = Watch(camera)
    add.copies = w.watch
    w.watch.changed.connect(add._update)
    w.watch.watch("c1", NEW, OLD, camera_copies.LOG + ".x-1")
    if ends == "failed":
        camera.fresh = True
        assert w.tick() == "failed" and add.phase == "failed"
    else:
        w.watch._shell = lambda *a: (_ for _ in ()).throw(OSError())
        assert w.tick(camera_copies.BACK_S + 1) == "not-back"
    prepare.update = {"to": NEW}
    add.adapterFlashed("c1")
    assert w.watch.stateFor("c1") == {} and not w.watch.failedFor("c1", NEW) and add.updating
    assert add.phase == "prepare" and add.text == "" and [x["key"] for x in add.steps].count("trial") == 0
    prepare.update = {}
    devices.prepared()
    assert add.phase == "done"
    add.close()
    assert not add.updating and w.watch.blockFor("c1") == {}


def test_an_adapter_flash_of_a_ready_camera_clears_what_the_watch_held():
    add, devices, prepare, reflash = updating()
    w = Watch(Camera("one", version=OLD))
    add.copies = w.watch
    w.watch.watch("c1", NEW, OLD)
    prepare.update = {}
    devices.prepared()
    add.adapterFlashed("c1")
    assert w.watch.stateFor("c1") == {} and not w.watch._jobs


def test_an_adapter_flash_of_a_camera_prepared_on_its_trial_does_not_leave_the_window_waiting():
    add, devices, prepare, reflash = updating()
    prepare.progress.emit("c1", "checked")
    prepare.update = {}
    devices.prepared()
    assert add.phase == "trial"
    add.adapterFlashed("c1")
    add._update()
    assert add.phase == "done"


def test_a_camera_heard_on_its_trial_was_not_flashed_by_the_adapter():
    """The panel names the first camera whose record changed: B was flashed, A on its trial was reported."""
    add, devices, prepare, reflash = updating()
    camera = Camera("ab", version=NEW, state="trial", more={"waits": "station"})
    w = Watch(camera)
    add.copies = w.watch
    w.watch.changed.connect(add._update)
    w.watch.watch("c1", NEW, OLD)
    w.tick()
    prepare.progress.emit("c1", "checked")
    prepare.update = {}
    devices.prepared()
    assert add.phase == "trial" and add.onTrialNow("c1") and not add.onTrialNow("c2")
    add.adapterFlashed("c1")
    add._update()
    assert add.phase == "trial" and w.watch.blockFor("c1")["state"] == "trial", "still followed, no flight"
    w.watch._shell = lambda *a: (_ for _ in ()).throw(OSError())
    w.tick(camera_copies.HEARD_S + 1)
    assert not add.onTrialNow("c1")
    add.adapterFlashed("c1")  # silent for so long: it may well have been flashed
    assert add.phase == "prepare" and w.watch.blockFor("c1") == {}


@pytest.mark.parametrize("way", ("start", "update", "adapterFlashed"))
def test_nothing_of_one_camera_is_left_for_the_next(way):
    add, devices, prepare, reflash = updating()
    add.copies.state = dict(NOT_BACK)
    add._update()
    assert add.text == NOT_BACK["text"]
    add._backup_folder, add._claimed, add._claim_host = "C:/copy of A", True, "192.168.1.10"
    add._fail("reboot", "A", "retry") if way == "adapterFlashed" else add.close()
    b = {"id": "c2", "host": "192.168.1.11", "onboardingState": "found", "openipcIdentity": {}}
    devices.items.append(b)
    prepare.update = {"label": "v2"} if way == "update" else {}
    add.copies.state = {}
    getattr(add, way)("c2")
    assert add.deviceId == "c2" and add.updating == (way == "update")
    assert "не повернулась" not in add.text and add.backupFolder == "" and add.pageHost == "192.168.1.11"
    assert not (add._on_trial or add._proved or add._copies_text or add._claimed or add._took or add._timeline)
    assert not add._net_flash and not {"trial", "send", "claim"} & {x["key"] for x in add.steps}


def test_a_confirmed_camera_is_ready_also_when_the_watch_has_forgotten_it():
    add, devices, prepare, reflash = updating()
    add.copies.state = {"state": "ok"}
    add._update()
    assert add.phase != "done", "confirmed, not prepared yet"
    add.copies.state = {}
    prepare.progress.emit("c1", "checked")
    prepare.update = {}
    devices.prepared()
    assert add.phase == "done"


def test_the_windows_own_clock_does_not_overrule_the_watch():
    """«Не повернулась» after 7 minutes, while the watch said that the camera still writes."""
    import test_camera_add as tca

    add, devices, prepare, reflash, now = tca.make_update()
    add.copies = Said()
    add.update("c1")
    add.confirm()
    add.copies.state = {"state": "away", "text": camera_copies.TEXT["late"]}
    reflash.finish(state="done", text="", copies={"to": NEW, "from": OLD})
    now[0] += 3600
    prepare.states["c1"] = "failed"
    add._update()
    assert add.phase == "reboot" and add.text == camera_copies.TEXT["late"]
    add.copies.state = {"state": "ok"}
    add._update()
    assert add.phase == "reboot", "confirmed: the preparation has its time now"
    now[0] += 3600
    add._update()
    assert add.phase == "failed"


def test_the_window_says_that_the_camera_went_back_and_offers_another_try():
    add, devices, prepare, reflash = updating()
    add.copies.state = {"state": "failed", "text": "Прошивку не оновлено: камера працює на попередній v2.1.49."}
    add._update()
    assert add.phase == "failed" and add.text.startswith("Прошивку не оновлено")
    started = len(reflash.started)
    assert add.actionText == "Спробувати ще раз"
    add.act()
    assert len(reflash.started) == started + 1, "the retry writes it again"


def test_an_update_in_one_copy_has_no_trial_step():
    import test_camera_add as tca

    add, devices, prepare, reflash, now = tca.make_update()
    add.copies = Said()
    add.update("c1")
    add.confirm()
    reflash.finish(state="done", text="")
    assert "trial" not in tca.states(add)


def test_flight_waits_for_a_trial_and_is_free_after_a_return_to_the_previous_firmware(tmp_path):
    marks = tfm.registry(tmp_path)
    camera = tfm.Camera(mark=marks.make([tfm.MAC]), camera_id="c1", release=release(OLD))
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "ready", "openipcIdentity": {}}
    prep, devices, _ = tfm.prepare(b"", camera, marks, items=[item], clock=tfm.Clock())
    prep.copies = Said()
    prep.check()
    assert prep.updateFor("c1")["to"] == NEW and prep.blockFor("c1")["state"] == "update"
    prep.copies.failed = "Прошивку не оновлено: камера працює на попередній v2.1.49."
    block = prep.blockFor("c1")
    assert "state" not in block and block["text"] == prep.copies.failed and block["update"]["to"] == NEW
    prep.copies.block = {"state": "trial", "text": camera_copies.TEXT["trial"], "problem": False}
    assert prep.blockFor("c1") == prep.copies.block
    assert prep.copies.looks, "every check looks at the copies too"


def real_watch(tmp_path):
    """The preparation with the real CopiesWatch: a camera of one copy that waits for an update."""
    marks = tfm.registry(tmp_path)
    flown = tfm.Camera(mark=marks.make([tfm.MAC]), camera_id="c1", release=release(OLD))
    item = {"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "onboardingState": "ready", "openipcIdentity": {}}
    prep, devices, _ = tfm.prepare(b"", flown, marks, items=[item], clock=tfm.Clock())
    prep.check()
    camera = Camera("one", version=OLD)
    w = Watch(camera)
    prep.copies = w.watch
    return prep, camera, w


def test_after_a_failed_first_change_the_flight_is_free_and_the_next_try_blocks_it_again(tmp_path):
    prep, camera, w = real_watch(tmp_path)
    assert prep.blockFor("c1")["state"] == "update"
    w.watch.forget("c1")
    w.watch.watch("c1", NEW, OLD, camera_copies.LOG + ".x-1")
    camera.fresh = True  # it restarted: the old firmware, alone again
    assert w.tick() == "failed"
    block = prep.blockFor("c1")
    assert not block.get("state") and "працює на попередній v2.1.49" in block["text"] and block["update"]["to"] == NEW
    w.watch.forget("c1")
    assert prep.blockFor("c1")["state"] == "update", "the second attempt writes: no flight meanwhile"
    w.watch.ended("c1")
    assert not prep.blockFor("c1").get("state"), "refused, nothing written: it flies as before that attempt"
    w.watch.forget("c1")
    w.watch.watch("c1", NEW, OLD)
    assert prep.blockFor("c1")["state"] == "update"
    assert not w.watch.failedFor("c1", "2.1.51")


def test_a_second_attempt_on_two_copies_blocks_the_flight_too(tmp_path):
    prep, camera, w = real_watch(tmp_path)
    camera.layout, camera.state, camera.more = "ab", "failed", {"to": NEW, "why": "video"}
    w.watch.saw("c1", camera_copies.look(camera.shell("192.168.1.10", "root", "x")))
    assert not prep.blockFor("c1").get("state")
    w.watch.forget("c1")
    assert prep.blockFor("c1")["state"] == "update"
    w.watch.watch("c1", NEW, OLD, "log")
    w.watch.saw("c1", camera_copies.look(camera.shell("192.168.1.10", "root", "x")))
    assert prep.blockFor("c1")["state"] == "update", "an old answer during the second attempt counts for nothing"


def test_the_note_of_a_camera_that_is_not_flown_says_unknown():
    """The arm state this station knows is the flown camera's drone's."""
    asked = []
    camera = Camera("ab", version=NEW, state="trial", more={"waits": "station"})
    w = Watch(camera)
    w.watch._armed = lambda device_id: asked.append(device_id) or (True if device_id == "flown" else None)
    w.watch.watch("c1", NEW, OLD)
    w.tick()
    assert asked == ["c1"] and "armed=u" in next(c for c in camera.ran if c.startswith(camera_copies.HAS_NOTE))
    from pathlib import Path

    source = (Path(camera_copies.__file__).parent / "startup_cameras.py").read_text(encoding="utf-8")
    assert "armed=lambda device_id: armed_or_unknown_in_flight() if device_id == d.activeId else None" in source


def test_the_agent_of_a_trial_camera_is_asked_though_nobody_flies_it():
    import inspect

    import camera_agent

    agent = camera_agent.CameraAgent.__new__(camera_agent.CameraAgent)
    agent._watch, agent._resume, agent.trial, agent._next_try = "", "", "", 9.0
    agent._devices = type("D", (), {"activeId": ""})()
    agent._home_known = lambda: "home"
    wanted = next(
        f
        for _, f in inspect.getmembers(camera_agent.CameraAgent, inspect.isfunction)
        if "self.trial or" in inspect.getsource(f)
    )
    assert wanted(agent) == "home"
    agent.follow_trial("c1")
    assert wanted(agent) == "c1" and agent._next_try == 0.0
    agent._devices.activeId = "flown"
    assert wanted(agent) == "flown"


def test_a_one_copy_camera_that_took_off_during_its_backup_is_not_written(tmp_path):
    camera = Camera("", able="1")
    reflash, marks = reflash_of(tmp_path, camera)
    flown = []
    reflash._save_flash = lambda session, device_id, root: flown.append("flying")
    reflash._touch.look = lambda session: "".join(flown)
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1") == {"state": "failed", "text": TEXT["flying"]}
    assert index(camera, UPGRADE_KEEP) == -1 and index(camera, "fw_setenv") == -1 and not marks.pending_for("c1")


@pytest.mark.parametrize("how", ("the word", "the agent's note"))
def test_a_one_copy_camera_another_station_took_during_its_backup_is_not_written(tmp_path, how):
    """PR 1088 with PR 1089: who flies is asked after this copy too, also when the arm state is not known."""
    camera = Camera("", able="1")
    reflash, marks = reflash_of(tmp_path, camera)
    flown = []
    reflash._save_flash = lambda session, device_id, root: flown.append(1)
    hook = {"the word": "flown_by_other", "the agent's note": "note_flown"}[how]
    setattr(reflash, hook, lambda *_: bool(flown))
    reflash.start("c1", True, ground=True)
    assert flown and reflash.stateFor("c1") == {"state": "failed", "text": TEXT["flying"]}
    assert index(camera, UPGRADE_KEEP) == -1 and index(camera, "fw_setenv") == -1 and not marks.pending_for("c1")


@pytest.mark.parametrize("how", ("the word", "the agent's note", "a fault while asking"))
def test_a_camera_flown_after_its_first_step_is_refused_and_gets_its_sensor_back(tmp_path, monkeypatch, how):
    """PR 1088 with PR 1089: the sensor's word was corrected, the camera restarted, then another station took it."""
    camera = Camera("", asked=True)
    camera.sensor = "env imx307\ndriver imx335"
    reflash, _ = reflash_of(tmp_path, camera)
    steps = []

    def step(self, package):
        steps.append(package)
        return {"state": "again", "text": "", "asks": {"to": NEW, "from": OLD}, "log": "", "wrote": False}

    def note(*_, **_own):
        if steps and how == "a fault while asking":
            raise ValueError("not the link")
        return bool(steps)

    monkeypatch.setattr(camera_copies.Install, "step", step)
    monkeypatch.setattr(reflash, "_back", lambda *a, **k: {"state": "", "version": OLD, "host": "192.168.1.10"})
    setattr(reflash, "flown_by_other" if how == "the word" else "note_flown", note)
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert got["state"] == "failed" and (got["text"] == TEXT["flying"] or how == "a fault while asking")
    wrote = index(camera, "fw_setenv sensor imx335")
    assert wrote > 0 and index(camera, "fw_setenv sensor imx307") > wrote and len(steps) == 1


@pytest.mark.parametrize("how", ("said", "never restarted"))
def test_a_refused_change_to_two_copies_puts_the_sensor_back(tmp_path, how):
    """Fifth review of PR 1088: U-Boot's «sensor» was corrected for a firmware that did not come."""
    camera = Camera("", asked=how == "said")
    camera.sensor = "env imx307\ndriver imx335"
    camera.logs = ["uhu: error=room no room"] if how == "said" else ["uhu: done=probe"]
    reflash, _ = reflash_of(tmp_path, camera)
    if how != "said":
        reflash._back = lambda *a, **k: {"refused": camera_copies.ERRORS[""]}
        camera.asked = True  # its settings were written; the command then ended without a restart
        reflash_step = camera_copies.Install.step
        answer = {"state": "lost", "text": "", "copies": {"to": NEW, "from": OLD}, "log": ""}
        camera_copies.Install.step = lambda self, package: answer
    try:
        reflash.start("c1", True, ground=True)
    finally:
        if how != "said":
            camera_copies.Install.step = reflash_step
    assert reflash.stateFor("c1")["state"] == "failed"
    wrote = index(camera, "fw_setenv sensor imx335")
    assert wrote > 0 and index(camera, "fw_setenv sensor imx307") > wrote


@pytest.mark.parametrize("how", ("busy", "busy on trial", "not-back"))
def test_a_camera_not_back_gets_its_sensor_back_and_a_busy_one_keeps_ours(tmp_path, monkeypatch, how):
    camera = Camera("", asked=True)
    camera.sensor = "env imx307\ndriver imx335"
    reflash, _ = reflash_of(tmp_path, camera)
    again = {"state": "again", "text": "", "asks": {"to": NEW, "from": OLD}, "log": "", "wrote": False}
    monkeypatch.setattr(camera_copies.Install, "step", lambda self, package: again)
    back = {"busy": True, "state": "trial" if "trial" in how else "", "version": OLD, "host": "192.168.1.10"}
    back = {} if how == "not-back" else back
    monkeypatch.setattr(reflash, "_back", lambda *a, **k: back)
    reflash.start("c1", True, ground=True)
    got = reflash.stateFor("c1")
    assert (got["state"], got["text"]) == ("failed", TEXT["not-back"] if not back else camera_copies.ERRORS["busy"])
    wrote, restored = index(camera, "fw_setenv sensor imx335"), index(camera, "fw_setenv sensor imx307")
    assert wrote > 0 and (restored > wrote if how == "not-back" else restored == -1), "the update may still finish"
