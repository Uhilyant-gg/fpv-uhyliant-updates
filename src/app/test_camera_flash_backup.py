"""The full copy of the camera's flash before «Прошивка з нуля» (owner, 2026-12-16)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

import camera_flash_backup as cfb
import own_firmware
import station_ssh_key

MTD = (
    "dev:    size   erasesize  name\n"
    'mtd0: 00040000 00010000 "boot"\n'
    'mtd1: 00010000 00010000 "env"\n'
    'mtd2: 00200000 00010000 "kernel"\n'
    'mtd3: 00800000 00010000 "rootfs"\n'
    'mtd4: 005b0000 00010000 "rootfs_data"\n'
)
SIZES = {"mtd0": 0x40000, "mtd1": 0x10000, "mtd2": 0x200000, "mtd3": 0x800000, "mtd4": 0x5B0000}


def flash():
    return {dev: bytes([i + 1]) * size for i, (dev, size) in enumerate(SIZES.items())}


class Session:
    """The camera's shell for the copy: /proc/mtd, `cat /dev/mtdN` (get) and `md5sum /dev/mtdN`."""

    def __init__(self, parts=None, table=MTD, lie=None, short=None, broken=None):
        self.parts = parts if parts is not None else flash()
        self.table, self.lie, self.short, self.broken = table, lie, short, broken
        self.ran, self.read = [], []

    def run(self, command):
        self.ran.append(command)
        if command == "cat /proc/mtd":
            return 0, self.table
        if command.startswith("md5sum /dev/"):
            dev = command.split("/dev/")[1]
            data = self.parts[dev] + (b"x" if dev == self.lie else b"")
            return 0, f"{hashlib.md5(data).hexdigest()}  /dev/{dev}"
        return 0, ""

    def get(self, path, size, progress=None):
        dev = path.split("/dev/")[1]
        self.read.append(dev)
        if dev == self.broken:
            raise TimeoutError("the camera stopped")
        data = self.parts[dev][: size - 1] if dev == self.short else self.parts[dev]
        if progress is not None:
            progress(len(data))
        return data


def test_partitions_read_from_proc_mtd():
    assert cfb.partitions(MTD) == [
        ("mtd0", 0x40000, "boot"),
        ("mtd1", 0x10000, "env"),
        ("mtd2", 0x200000, "kernel"),
        ("mtd3", 0x800000, "rootfs"),
        ("mtd4", 0x5B0000, "rootfs_data"),
    ]
    assert cfb.partitions("") == []


def test_the_folder_is_next_to_the_black_box(tmp_path):
    assert cfb.default_root(tmp_path / "FPV Uhyliant" / "Чорна скринька") == tmp_path / "FPV Uhyliant" / "Копії камер"
    assert cfb.default_root(None).name == "Копії камер"


def test_every_partition_is_read_checked_by_md5_and_saved_with_the_whole_chip(tmp_path):
    session, told = Session(), []
    result = cfb.read_flash(
        session, tmp_path, "Дрон 1 E3822A", lambda done, total: told.append((done, total)), clock=lambda: 1797413984
    )
    folder = Path(result["folder"])
    assert folder.parent == tmp_path and folder.name.startswith("Дрон 1 E3822A 20")
    assert session.read == list(SIZES), "each partition once, in the camera's order"
    parts = flash()
    whole = b"".join(parts.values())
    assert result["size"] == len(whole) == 16 * 1024 * 1024 and result["md5"] == hashlib.md5(whole).hexdigest()
    assert (folder / "flash-all.bin").read_bytes() == whole
    assert (folder / "mtd3-rootfs.bin").read_bytes() == parts["mtd3"]
    sums = (folder / "md5.txt").read_text(encoding="utf-8")
    assert f"{hashlib.md5(whole).hexdigest()}  flash-all.bin" in sums and sums.count("\n") == 6
    assert "програматором" in (folder / cfb.README).read_text(encoding="utf-8")
    assert told[-1] == (len(whole), len(whole)) and all(a <= b for (a, _), (b, _) in zip(told, told[1:]))
    assert not list(tmp_path.glob("*.partial"))


@pytest.mark.parametrize(
    "session, why",
    [
        (Session(table=""), "розділів"),
        (Session(lie="mtd3"), "rootfs"),
        (Session(short="mtd2"), "kernel"),
        (Session(broken="mtd4"), "перестала"),
    ],
)
def test_a_copy_that_does_not_match_is_never_kept(tmp_path, session, why):
    with pytest.raises(cfb.BackupError) as error:
        cfb.read_flash(session, tmp_path, "c1")
    assert why in str(error.value)
    assert list(tmp_path.iterdir()) == [], "no half copy stays"


def test_a_flash_too_big_is_not_read(tmp_path):
    table = 'mtd0: 08000000 00010000 "all"\n'
    with pytest.raises(cfb.BackupError):
        cfb.read_flash(Session(table=table, parts={"mtd0": b""}), tmp_path, "c1")


# --- in the network flash (camera_reflash) ----------------------------------------------------------------
class Vault:
    available = True

    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = bytes(value)


def reflash_with_copy(tmp_path, monkeypatch, root, camera_kw=None, broken=None, release=None):
    import test_flash_mark as tfm
    from camera_reflash import CameraReflash

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.2.1-x"}})
    import test_own_firmware as tof

    kw = dict(camera_kw or {})
    kw["release"] = release if release is not None else tof.OFFICIAL_RELEASE  # another firmware: a wipe
    camera = tfm.Camera(**kw)
    chip = flash()
    order = []
    plain = camera.shell

    def shell(host, user, password):
        session = plain(host, user, password)
        run, put = session.run, session.put

        def run_more(command):
            if command == "cat /proc/mtd":
                return 0, MTD
            if command.startswith("md5sum /dev/"):
                dev = command.split("/dev/")[1]
                return 0, f"{hashlib.md5(chip[dev]).hexdigest()}  /dev/{dev}"
            if "sysupgrade" in command and "pidof" not in command:
                order.append("sysupgrade")
            return run(command)

        def get(path, size, progress=None):
            dev = path.split("/dev/")[1]
            order.append("read " + dev)
            if dev == broken:
                raise TimeoutError("gone")
            return chip[dev]

        def put_more(path, data, mode):
            order.append("put " + path)
            return put(path, data, mode)

        session.run, session.get, session.put = run_more, get, put_more
        return session

    devices = tfm.Devices(
        [{"id": "c1", "name": "Дрон", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}]
    )
    marks = tfm.registry(tmp_path)
    reflash = CameraReflash(
        devices,
        tfm.Passwords(),
        shell,
        tfm.Acquisition(tfm.package(tmp_path)),
        marks,
        ssh_key=station_ssh_key.StationSshKey(Vault()),
        run_async=False,
        sleep=lambda s: None,
        backup_root=lambda: root,
    )
    reflash._acq.fetch_own_bytes = lambda platform: Path(reflash._acq.path).read_bytes()
    return reflash, camera, order


def test_the_flash_from_scratch_saves_the_old_flash_before_anything_is_written(tmp_path, monkeypatch):
    root = tmp_path / "Копії камер"
    reflash, camera, order = reflash_with_copy(tmp_path, monkeypatch, root)
    reflash.start("c1")
    state = reflash.stateFor("c1")
    assert state["state"] == "done", state
    assert order[: len(SIZES)] == [f"read {d}" for d in SIZES], "the copy first"
    assert order.index("read mtd4") < min(i for i, x in enumerate(order) if x.startswith("put "))
    folder = Path(state["backupFolder"])
    assert folder.parent == root and folder.name.startswith("Дрон c1 ")
    assert (folder / "flash-all.bin").stat().st_size == 16 * 1024 * 1024


def test_a_failed_copy_stops_the_flash_and_says_why(tmp_path, monkeypatch):
    reflash, camera, order = reflash_with_copy(tmp_path, monkeypatch, tmp_path / "Копії камер", broken="mtd3")
    reflash.start("c1")
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state.get("backup") is True
    assert "Копію флешки камери не збережено" in state["text"] and "нічого не записано" in state["text"]
    assert not any(x.startswith("put ") or x == "sysupgrade" for x in order), "nothing written"
    assert not any(c.startswith("fw_setenv") for c in camera.ran), "U-Boot untouched too"
    # The person chose «Прошити без копії»: flashed without reading the flash.
    order.clear()
    reflash.start("c1", False, True)
    assert reflash.stateFor("c1")["state"] == "done" and not any(x.startswith("read ") for x in order)


def test_an_update_of_ours_makes_no_copy(tmp_path, monkeypatch):
    import test_own_firmware as tof

    release = tof.OURS_RELEASE.replace("0.1.0-x", "0.2.0-y")
    reflash, camera, order = reflash_with_copy(tmp_path, monkeypatch, tmp_path / "Копії камер", release=release)
    reflash.start("c1", True)
    assert reflash.stateFor("c1")["state"] == "done"
    assert not any(x.startswith("read ") for x in order)
