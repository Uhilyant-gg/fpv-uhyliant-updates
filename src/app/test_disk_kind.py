"""Which disks of this PC a record may go to by itself (review of PR 1095). The disks here are made up; only the last test
reads what this PC's own are, and writes nothing."""

import os
import uuid

import pytest

import disk_kind

GUID = {
    "data": "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7",
    "recovery": "de94bba4-06d1-4d40-a16a-bfd50179d6ac",
    "efi": "c12a7328-f81f-11d2-ba4b-00a0c93ec93b",
    "dynamic": "af9b60a0-1431-4f62-bc68-3311714a69ad",
}


def description(bus, taken_out=0):
    return bytes(10) + bytes([taken_out]) + bytes(17) + bus.to_bytes(4, "little") + bytes(40)


def gpt(kind="data", special=0):
    head = (1).to_bytes(4, "little") + bytes(28)
    return head + uuid.UUID(GUID[kind]).bytes_le + bytes(16) + special.to_bytes(8, "little") + bytes(72)


def mbr(kind):
    return bytes(32) + bytes([kind]) + bytes(111)


VOLUME = "\\Device\\HarddiskVolume7"
WELL = {"type": 3, "device": VOLUME, "disk": description(11), "partition": gpt()}


@pytest.fixture
def pc(monkeypatch):
    """The letters of a made-up PC: {"D:": what differs from an ordinary SATA disk}."""
    letters = {}

    def of(letter, what):
        return {**WELL, **letters[letter]}[what]

    def control(letter, question, given=b""):
        return of(letter, "disk" if question == disk_kind.DEVICE_QUESTION else "partition")

    monkeypatch.setattr(disk_kind, "os", type("os", (), {"name": "nt"}))
    monkeypatch.setattr(disk_kind, "_letters", lambda: list(letters))
    monkeypatch.setattr(disk_kind, "_drive_type", lambda letter: of(letter, "type"))
    monkeypatch.setattr(disk_kind, "_device", lambda letter: of(letter, "device"))
    monkeypatch.setattr(disk_kind, "_control", control)
    return letters


@pytest.mark.parametrize(
    "disk",
    (
        {},
        {"disk": description(17)},
        {"disk": description(3)},
        {"disk": description(8)},
        {"partition": mbr(7)},
        {"partition": mbr(0x0C)},
    ),
    ids=("SATA", "NVMe", "ATA", "RAID", "MBR NTFS", "MBR FAT32"),
)
def test_a_data_partition_inside_the_pc_is_taken(pc, disk):
    pc.update({"C:": {}, "D:": disk})
    assert disk_kind.inner_letters(but={"c:"}) == ["D:"]


@pytest.mark.parametrize(
    "disk",
    (
        {"disk": description(7)},
        {"disk": description(12)},
        {"disk": description(13)},
        {"disk": description(14)},
        {"disk": description(15)},
        {"disk": description(9)},
        {"disk": description(0)},
        {"disk": description(99)},
        {"disk": b""},
        {"disk": description(11, taken_out=1)},
        {"device": "\\??\\C:\\Users\\x\\work"},
        {"device": ""},
        {"type": 2},
        {"type": 4},
        {"partition": gpt("recovery")},
        {"partition": gpt("efi")},
        {"partition": gpt("dynamic")},
        {"partition": gpt(special=1)},
        {"partition": gpt(special=1 << 62)},
        {"partition": gpt(special=1 << 63)},
        {"partition": mbr(0x27)},
        {"partition": mbr(0x12)},
        {"partition": b""},
    ),
    ids=(
        "external USB disk",
        "SD",
        "MMC",
        "virtual",
        "mounted VHD",
        "iSCSI",
        "unknown",
        "a new one",
        "no answer",
        "a medium that is taken out",
        "subst",
        "no device",
        "removable",
        "network",
        "GPT recovery",
        "EFI",
        "dynamic",
        "the system's or the maker's",
        "hidden",
        "no letter wanted",
        "MBR recovery",
        "MBR maker's own",
        "partition unknown",
    ),
)
def test_any_other_disk_is_refused(pc, disk):
    pc.update({"D:": disk})
    assert disk_kind.inner_letters() == []


def test_no_other_disks_outside_windows(monkeypatch):
    monkeypatch.setattr(disk_kind, "os", type("os", (), {"name": "posix"}))
    assert disk_kind.inner_letters() == []


@pytest.mark.skipif(os.name != "nt", reason="asks Windows")
def test_the_questions_are_understood_by_the_real_windows():
    letter = os.path.splitdrive(os.path.abspath(os.sep))[0]
    assert letter in disk_kind._letters() and disk_kind._drive_type(letter) == disk_kind.FIXED
    assert len(disk_kind._control(letter, disk_kind.DEVICE_QUESTION, bytes(12))) >= 32
    assert len(disk_kind._control(letter, disk_kind.PARTITION_QUESTION)) >= 72
    assert letter not in disk_kind.inner_letters(but={letter.lower()})


@pytest.mark.skipif(os.name != "nt", reason="Windows")
def test_the_number_of_a_volume_is_read_also_for_a_folder_that_is_not_there(tmp_path):
    number = disk_kind.serial(tmp_path)
    assert number and disk_kind.serial(tmp_path / "no" / "such") == number
    assert tmp_path.drive.upper() in disk_kind.own_letters()
    assert tmp_path.drive.upper() not in disk_kind.own_letters(but=tmp_path.drive)
