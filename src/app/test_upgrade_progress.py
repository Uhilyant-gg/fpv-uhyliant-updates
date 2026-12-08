"""The camera's real steps while it writes firmware (owner, 2026-12-08: «потрібно відображати реальні дії камери»)."""

import socket
import threading

import pytest
from PySide6.QtCore import QCoreApplication

import camera_reflash as cr
import upgrade_progress as up


@pytest.fixture(scope="module", autouse=True)
def app():
    return QCoreApplication.instance() or QCoreApplication([])


BANNER = (
    "\x1b[1;33mOpenIPC System Updater v1.0.91\x1b[0m\n\x1b[1;36m\nVendor\tsigmastar\nSoC\tssc30kq\nModel\tssc30kq\n"
    "Kernel\t4.9.84\nRootFS\t2.6.12.05\x1b[0m\n"
)


def test_the_banner_is_the_start_never_a_kernel_write():
    out = up.parse(BANNER)
    assert out["stage"] == "start" and out["text"] == "Камера запустила оновлення прошивки" and out["percent"] == -1


def test_writing_with_its_percent_and_the_cameras_own_line():
    log = BANNER + "\x1b[1;33m\nFirmware (split NOR image)\x1b[0m\nUpdate firmware from /tmp/x/firmware.bin\n"
    log += "Writing /tmp/x/firmware.bin at 0x50000\nWritten: 12% (1.0 of 8.2 MB)\nWritten: 24% (2.0 of 8.2 MB)\n"
    out = up.parse(log)
    assert out["stage"] == "write" and out["percent"] == 24 and "Записую прошивку" in out["text"]
    assert out["detail"] == "Written: 24% (2.0 of 8.2 MB)"


def test_flashcp_carriage_returns_are_split_and_the_last_percent_counts():
    log = "Update kernel from /tmp/uImage\nErasing blocks: 1/32 (3%)\rErasing blocks: 32/32 (100%)\n"
    log += "Writing data: 64k/2048k (3%)\rWriting data: 1024k/2048k (50%)"
    out = up.parse(log)
    assert out["stage"] == "write" and out["percent"] == 50


def test_an_unknown_line_keeps_the_known_step_and_is_shown_as_said():
    first = up.parse("Stop services, sync files, free up memory\n")
    assert first["stage"] == "stop"
    out = up.parse("Something new the station does not know\n", first)
    assert out["text"] == first["text"] and out["detail"] == "Something new the station does not know"
    assert out["percent"] == -1


def test_the_end_and_a_refusal():
    assert up.parse("Firmware updated\nUnconditional reboot\n")["stage"] == "reboot"
    assert up.parse("Archive: /tmp/uh-firmware.tgz\nUpdate complete, rebooting\n")["stage"] == "reboot"
    out = up.parse("PID 1 did not hand over; rebooting (nothing was flashed)\n")
    assert out["stage"] == "failed" and "не записала" in out["text"]


def test_the_follow_addresses_sysupgrade_prints():
    log = "\x1b[33mFollow it from another machine (curl -sN, or a browser):\x1b[0m\n  http://192.168.0.9/\n  http://10.0.0.5:8080/\n"
    assert up.follow_urls(log) == [("192.168.0.9", ""), ("10.0.0.5", "8080")]


# --- camera_reflash tells the window each step -----------------------------------------------------------------------
def reflash(clock):
    flash = cr.CameraReflash(None, None, None, None, None, run_async=False, sleep=lambda s: None, clock=clock)
    flash._states["c1"] = {"state": "working", "text": cr.TEXT["write"]}
    seen = []
    flash.changed.connect(lambda: seen.append(flash.stateFor("c1")))
    return flash, seen


class Session:
    def __init__(self, logs):
        self.logs, self.put_with = list(logs), None

    def run(self, command):
        if "pidof sysupgrade" in command:
            if not self.logs:
                raise OSError("gone")  # the camera rebooted
            return 0, self.logs.pop(0)
        return 0, ""

    def put(self, path, data, mode=0o644, progress=None):
        self.put_with = progress
        if progress:
            for sent in range(0, len(data) + 1, len(data) // 4):
                progress(sent, len(data))


def test_each_look_at_the_log_is_said_in_ukrainian_with_its_percent():
    now = [0.0]

    def clock():
        now[0] += 1
        return now[0]

    flash, seen = reflash(clock)
    session = Session([BANNER, "Firmware (split NOR image)\nWriting f at 0x50000\nWritten: 40% (3.2 of 8.2 MB)\n"])
    assert flash._upgrade(session, "c1", cr.UPGRADE_KEEP) == {"state": "rebooting"}
    texts = [x.get("text") for x in seen]
    assert "Камера запустила оновлення прошивки" in texts
    assert seen[-1]["percent"] == 40 and seen[-1]["detail"] == "Written: 40% (3.2 of 8.2 MB)"


def test_sending_the_package_shows_megabytes_and_percent():
    flash, seen = reflash(lambda: 100.0)
    flash._put(Session([]), "c1", b"x" * 4_000_000)
    assert seen[-1]["percent"] == 100 and seen[-1]["text"].startswith("Передаю прошивку на камеру · 3,8 з 3,8 МБ")


def test_an_older_put_without_progress_still_works():
    class Old:
        def put(self, path, data, mode):
            self.got = (path, len(data))

    old = Old()
    flash, _seen = reflash(lambda: 0.0)
    flash._put(old, "c1", b"abc")
    assert old.got == (cr.PACKAGE, 3)


def test_after_the_ram_hand_off_the_served_log_is_followed_until_the_reboot():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def serve():
        conn, _ = server.accept()
        conn.recv(1024)
        conn.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\nsysupgrade 1.0.92: flashing from RAM\n")
        conn.sendall(b"Writing /tmp/firmware.bin at 0x50000\nWritten: 75% (6.1 of 8.2 MB)\n")
        conn.sendall(b"Firmware updated\nUnconditional reboot\n")
        conn.close()

    threading.Thread(target=serve, daemon=True).start()
    flash, seen = reflash(lambda: 0.0)
    log = f"Handing PID 1 over to the RAM root.\nFollow it from another machine:\n  http://127.0.0.1:{port}/\n"
    flash._follow("c1", "127.0.0.1", log, {}, 0.0)
    server.close()
    assert seen and seen[-1]["text"] == "Камера перезапускається з новою прошивкою"


def test_no_follow_without_an_address():
    flash, seen = reflash(lambda: 0.0)
    flash._follow("c1", "127.0.0.1", "Unconditional reboot\n", {}, 0.0)
    assert seen == []
