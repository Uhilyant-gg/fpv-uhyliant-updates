"""Windows' answers about the radio's card. No real drive is asked: Windows itself is played by ``Kernel``."""

import ctypes
import sys
from pathlib import Path, PureWindowsPath

import pytest

import radio_drive
from radio_drive import Drive

ROOT = PureWindowsPath("X:\\")


class Kernel:
    def __init__(self, kind=radio_drive.REMOVABLE, number=0xBADCAFE, refuse=(), busy=0):
        self.kind, self.number, self.refuse, self.busy, self.asked = kind, number, refuse, busy, []

    def GetDriveTypeW(self, root):
        self.asked.append(("type", root))
        return self.kind

    def GetVolumeInformationW(self, root, _name, _size, number, *_more):
        number._obj.value = self.number
        return self.number is not None and self.number >= 0

    def CreateFileW(self, name, *_more):
        self.asked.append(("open", name))
        return ctypes.c_void_p(-1).value if "open" in self.refuse else 77

    def FlushFileBuffers(self, _handle):
        self.asked.append("flush")
        return 1

    def DeviceIoControl(self, _handle, code, *_more):
        self.asked.append(code)
        if code == radio_drive.LOCK and self.busy:
            self.busy -= 1
            return 0
        return code not in self.refuse

    def CloseHandle(self, handle):
        self.asked.append(("close", handle))


@pytest.fixture
def windows(monkeypatch):
    def play(**how):
        kernel = Kernel(**how)
        monkeypatch.setattr(radio_drive, "_kernel32", lambda: kernel)
        monkeypatch.setattr(radio_drive.sys, "platform", "win32")
        monkeypatch.setattr(radio_drive.time, "sleep", lambda _s: None)
        # Only Windows' Python has these two.
        monkeypatch.setattr(ctypes, "WinError", lambda *_a: OSError("refused"), raising=False)
        monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
        return kernel

    return play


def test_the_number_of_a_removable_drive(windows):
    windows()
    assert Drive().serial(ROOT) == "0badcafe"
    windows(number=0)
    assert Drive().serial(ROOT) == ""


@pytest.mark.parametrize("kind", [0, 1, 3, 4, 5, 6])
def test_no_other_drive_is_named_or_ejected(windows, kind):
    kernel = windows(kind=kind)
    assert Drive().serial(ROOT) == "" and Drive().eject(ROOT) is False
    assert all(asked[0] == "type" for asked in kernel.asked)


@pytest.mark.parametrize("folder", ["C:\\card", "X:", "\\\\pc\\share", "\\\\?\\Volume{1}\\"])
def test_a_folder_is_no_drive(windows, folder):
    kernel = windows()
    assert Drive().serial(PureWindowsPath(folder)) == "" and Drive().eject(PureWindowsPath(folder)) is False
    assert kernel.asked == []


def test_eject_waits_for_a_program_that_looks_at_the_card(windows):
    kernel = windows(busy=3)
    assert Drive().eject(ROOT) is True
    lock = [radio_drive.LOCK] * 4
    steps = ["flush", *lock, radio_drive.DISMOUNT, radio_drive.ALLOW_REMOVAL, radio_drive.EJECT, ("close", 77)]
    assert kernel.asked[1:] == [("open", "\\\\.\\X:"), *steps]


@pytest.mark.parametrize(
    "how", [{"busy": 99}, {"refuse": ["open"]}, {"refuse": [radio_drive.DISMOUNT]}, {"refuse": [radio_drive.EJECT]}]
)
def test_an_eject_that_did_not_work_is_not_said_to(windows, how):
    kernel = windows(**how)
    assert Drive().eject(ROOT) is False
    assert "open" in kernel.refuse or kernel.asked[-1] == ("close", 77), "the drive is let go"
    if how.get("busy"):
        assert radio_drive.DISMOUNT not in kernel.asked, "never taken from under a program that uses it"


@pytest.mark.parametrize("size", [0, 1, 511, 512, 65535, 65536, 65537, 200000])
def test_a_file_is_read_whole_past_windows_memory(tmp_path, size):
    """The real calls, on this PC's own disk (Linux: the plain way)."""
    path = tmp_path / "radio.yml"
    path.write_bytes(bytes(i * 7 % 251 for i in range(size)))
    assert Drive().read(path) == path.read_bytes()
    with pytest.raises(OSError):
        Drive().read(tmp_path / "none")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own answer")
def test_the_tests_folder_is_no_radio(tmp_path):
    assert Drive().serial(tmp_path) == "" and Drive().eject(tmp_path) is False
    assert Drive().serial(Path(tmp_path.anchor)) == "", "the PC's own disk is not removable"
