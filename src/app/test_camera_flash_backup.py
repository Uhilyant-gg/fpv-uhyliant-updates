"""The full copy of the camera's flash before «Прошивка з нуля» (owner, 2026-12-16)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

import camera_flash_backup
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
    """The camera's shell for the copy: /proc/mtd, `cat /dev/mtdN` (get), `md5sum /dev/mtdN` and `dd` into its memory.
    A partition in ``moving`` changes at every look, as rootfs_data of a running Uhiles camera does."""

    def __init__(self, parts=None, table=MTD, lie=None, short=None, broken=None, moving=(), room=40000, tmp="tmpfs"):
        self.moving, self.room, self.tmp, self.snapshot, self.looks = moving, room, tmp, None, 0
        self.parts = parts if parts is not None else flash()
        self.table, self.lie, self.short, self.broken = table, lie, short, broken
        self.ran, self.read = [], []

    def run(self, command):
        self.ran.append(command)
        if command == cfb.LAYOUT_COMMAND:
            return 0, self.table
        if command == cfb.ROOM_COMMAND:
            return 0, f"{self.tmp}  60000  100  {self.room}  1% /tmp\nMemAvailable:   {self.room} kB"
        if command.endswith("count=1 2>/dev/null | md5sum"):
            dev = command.split("/dev/")[1].split()[0]
            return 0, hashlib.md5(self.parts[dev][: cfb.BLOCK]).hexdigest() + "  -"
        if command.startswith("dd if=/dev/"):
            words = dict(w.split("=") for w in command.split()[1:5])
            block, dev = int(words["bs"]), words["if"].split("/")[-1]
            start = int(words["skip"]) * block
            self.snapshot = self.data(dev)[start : start + int(command.split("count=")[1].split()[0]) * block]
            return 0, ""
        if command == f"md5sum {cfb.SNAPSHOT}":
            return 0, hashlib.md5(self.snapshot).hexdigest()
        if command == f"rm -f {cfb.SNAPSHOT}":
            self.snapshot = None
        if command.startswith("md5sum /dev/"):
            dev = command.split("/dev/")[1]
            data = self.data(dev) + (b"x" if dev == self.lie else b"")
            return 0, f"{hashlib.md5(data).hexdigest()}  /dev/{dev}"
        return 0, ""

    def data(self, dev):
        self.looks += 1
        data = self.parts[dev]
        return self.looks.to_bytes(4, "big") + data[4:] if dev in self.moving else data

    def get(self, path, size, progress=None):
        if path == cfb.SNAPSHOT:
            self.read.append(f"snapshot {size}")
            return self.snapshot
        dev = path.split("/dev/")[1]
        self.read.append(dev)
        if dev == self.broken:
            raise TimeoutError("the camera stopped")
        data = self.data(dev)[: size - 1] if dev == self.short else self.data(dev)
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
    assert session.read == ["mtd0", "mtd1", "mtd2", "mtd3", f"snapshot {0x5B0000}"], "each partition once, in order"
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
        (Session(broken="mtd3"), "перестала"),
        (Session(moving=("mtd3",)), "rootfs"),  # only the settings may change under the copy
        (Session(table=MTD.replace("00800000", "00700000")), "мікросхему"),
    ],
)
def test_a_copy_that_does_not_match_is_never_kept(tmp_path, session, why):
    with pytest.raises(cfb.BackupError) as error:
        cfb.read_flash(session, tmp_path, "c1")
    assert why in str(error.value)
    assert list(tmp_path.iterdir()) == [], "no half copy stays"


@pytest.mark.parametrize("full", ("before", "meanwhile"))
def test_a_full_disk_is_said_with_the_room_the_copy_takes(tmp_path, monkeypatch, full):
    import errno
    from types import SimpleNamespace

    read = []
    session = Session()
    get = session.get
    session.get = lambda *a, **k: read.append(1) or get(*a, **k)
    if full == "before":
        monkeypatch.setattr(cfb.shutil, "disk_usage", lambda place: SimpleNamespace(free=5 * 1024 * 1024))
    else:

        def no_room(self, data):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(Path, "write_bytes", no_room)
    with pytest.raises(cfb.BackupError) as error:
        cfb.read_flash(session, tmp_path / "not there yet", "c1")
    mb = 2 * sum(size for _, size, _ in cfb.partitions(MTD)) // (1024 * 1024) + 1
    said = f"на диску ПК бракує місця, потрібно {mb} МБ: звільніть місце й повторіть"
    assert str(error.value) == said and not error.value.again
    assert bool(read) == (full == "meanwhile"), "nothing is read for nothing"


def test_only_a_failed_read_is_worth_another_try(tmp_path):
    for session, again in ((Session(broken="mtd3"), True), (Session(lie="mtd3"), True), (Session(table=""), False)):
        with pytest.raises(cfb.BackupError) as error:
            cfb.read_flash(session, tmp_path, "c1")
        assert error.value.again == again


def test_a_camera_without_md5sum_is_said_before_anything_is_read(tmp_path):
    """It stays so at every press: the reason and the way on, not «once more» after minutes of reading."""
    session = Session()
    run = session.run
    session.run = lambda command: (127, "sh: md5sum: not found") if "md5sum" in command else run(command)
    with pytest.raises(cfb.BackupError) as error:
        cfb.read_flash(session, tmp_path, "c1")
    assert not error.value.again and not session.read
    assert "немає програми md5sum" in str(error.value) and "через адаптер" in str(error.value)


def test_a_lasting_reason_of_the_second_try_is_the_one_that_is_said(tmp_path, monkeypatch):
    reflash, camera, order = _update_of_ours(tmp_path, monkeypatch)
    errors = [cfb.BackupError("камера замовкла", again=True), cfb.BackupError(cfb.TEXT["room"].format(mb=33))]

    def fails(*_):
        raise errors.pop(0)

    reflash._save_flash = fails
    reflash.start("c1", True, ground=True)
    assert "потрібно 33 МБ: звільніть місце й повторіть" in reflash.stateFor("c1")["text"]


def _copies(root):
    return sorted(p.name for p in root.iterdir())


def _press(root, n, parts=None, camera="Дрон c1"):
    """One more press: the camera wrote to its settings since."""
    parts = dict(parts or flash())
    parts["mtd4"] = bytes([n]) * SIZES["mtd4"]
    return Path(cfb.read_flash(Session(parts), root, camera, clock=lambda: 1_800_000_000 + n * 60)["folder"]).name


def test_repeated_presses_keep_the_first_copy_and_the_last_two(tmp_path):
    made = [_press(tmp_path, n) for n in range(5)]
    assert _copies(tmp_path) == [made[0], made[3], made[4]]


def test_copies_that_may_be_the_only_one_of_something_stay(tmp_path):
    other = flash() | {"mtd3": b"o" * SIZES["mtd3"]}
    firmware = [_press(tmp_path, n, other) for n in range(2)]
    neighbour = [_press(tmp_path, n, camera="Дрон c2") for n in range(2, 4)]
    mine = [_press(tmp_path, n) for n in range(4, 8)]
    (tmp_path / mine[2] / "нотатка.txt").write_text("моє", "utf-8")
    (tmp_path / "Дрон c1 моя тека").mkdir()
    (tmp_path / mine[3] / cfb.WHOLE).write_bytes(b"spoilt")
    last = [_press(tmp_path, n) for n in range(8, 10)]
    here = _copies(tmp_path)
    assert set(firmware + neighbour + ["Дрон c1 моя тека"]) <= set(here), "another firmware, another camera, not a copy"
    assert mine[2] in here, "a person's file inside"
    assert mine[0] in here and last[0] in here and last[1] in here
    assert cfb.hashlib.md5((tmp_path / last[1] / cfb.WHOLE).read_bytes()).hexdigest() in (
        (tmp_path / last[1] / "md5.txt").read_text("utf-8")
    )


def test_a_spoilt_first_copy_is_not_the_one_that_is_kept(tmp_path):
    made = [_press(tmp_path, n) for n in range(3)]
    (tmp_path / made[0] / cfb.WHOLE).write_bytes(b"spoilt")
    _press(tmp_path, 3)
    assert made[1] in _copies(tmp_path), "the oldest whole one"


def test_a_name_cut_short_or_another_mac_is_not_taken_for_the_same_camera(tmp_path, monkeypatch):
    long = "д" * 45
    made = [_press(tmp_path, n, camera=long + str(n)) for n in range(5)]
    assert _copies(tmp_path) == made, "two cameras may have the same cut name"
    import flash_copies

    monkeypatch.setattr(flash_copies, "same_camera", lambda one, two: False)
    made = [_press(tmp_path / "mac", n) for n in range(5)]
    assert _copies(tmp_path / "mac") == made


# The owner's E3822A on Uhiles 2.1.43 (2026-12-22): «firmware» lies over kernel + rootfs + rootfs_data.
UHILES = (
    "dev:    size   erasesize  name\n"
    'mtd0: 00040000 00010000 "boot"\n'
    'mtd1: 00010000 00010000 "env"\n'
    'mtd2: 00fb0000 00010000 "firmware"\n'
    'mtd3: 00200000 00010000 "kernel"\n'
    'mtd4: 004d0000 00010000 "rootfs"\n'
    'mtd5: 008e0000 00010000 "rootfs_data"\n'
)
UHILES_AT = {"mtd0": 0, "mtd1": 0x40000, "mtd2": 0x50000, "mtd3": 0x50000, "mtd4": 0x250000, "mtd5": 0x720000}
MOUNTS = "/dev/mtdblock5 /overlay jffs2 rw,noatime 0 0\n"


def told(at):
    return "".join(f"offset {dev} {start}\n" for dev, start in at.items())


def chip_of(table, at):
    """One 16 MB chip and what each partition shows of it."""
    whole = b"".join(hashlib.md5(str(i).encode()).digest() * 4096 for i in range(256))
    sizes = {dev: size for dev, size, _ in cfb.partitions(table)}
    return whole, {dev: whole[at[dev] : at[dev] + size] for dev, size in sizes.items()}


@pytest.mark.parametrize("room, reads", [(40000, [f"snapshot {0x8E0000}"]), (15000, None)])
@pytest.mark.parametrize("extra", [told(UHILES_AT) + MOUNTS, ""])
def test_a_running_uhiles_camera_gives_the_whole_chip_once(tmp_path, extra, room, reads):
    whole, parts = chip_of(UHILES, UHILES_AT)
    session = Session(parts=parts, table=UHILES + extra, moving=("mtd2", "mtd5"), room=room)
    result = cfb.read_flash(session, tmp_path, "c1")
    image = (Path(result["folder"]) / "flash-all.bin").read_bytes()
    assert result["size"] == len(image) == 16 * 1024 * 1024
    assert image[:0x720000] == whole[:0x720000], "every partition at its own place"
    assert image[0x720004:0x820000] == whole[0x720004:0x820000]
    assert "mtd2" not in session.read and session.read[:4] == ["mtd0", "mtd1", "mtd3", "mtd4"]
    assert session.read[4:] == (reads or [f"snapshot {1024 * 1024}"] * 8 + [f"snapshot {0xE0000}"])
    assert session.snapshot is None, "nothing left in the camera's memory"
    note = (Path(result["folder"]) / cfb.README).read_text(encoding="utf-8")
    assert "rootfs_data камера пише" in note


@pytest.mark.parametrize(
    "table, at, expected",
    [
        # «ALL» first or last, by sizes alone
        ('mtd0: 01000000 00010000 "ALL"\n' + MTD.replace("mtd4", "mtd5").replace("mtd3", "mtd4"), {}, "boot"),
        (MTD + 'mtd5: 01000000 00010000 "ALL"\n', {}, "boot"),
        # nothing but the whole chip
        ('mtd0: 01000000 00010000 "ALL"\n', {}, "ALL"),
        # OpenWrt: rootfs goes to the end and rootfs_data lies inside it: only the offsets tell
        (
            'mtd0: 00050000 00010000 "boot"\nmtd1: 00fb0000 00010000 "rootfs"\nmtd2: 00800000 00010000 "rootfs_data"\n',
            {"mtd0": 0, "mtd1": 0x50000, "mtd2": 0x800000},
            "boot",
        ),
    ],
)
def test_any_layout_gives_each_byte_once(table, at, expected):
    chip = cfb.whole_chip(cfb.partitions(table), at)
    assert chip[0][2] == expected and sum(size for _, size, _ in chip) == 16 * 1024 * 1024
    names = [name for _, _, name in chip]
    assert len(chip) == 1 or "ALL" not in names


def test_two_equal_halves_are_not_taken_for_a_cover(tmp_path):
    """8 MB of small partitions and an 8 MB one: by sizes alone it could be «the first half once more»."""
    table = 'mtd0: 00200000 00010000 "boot"\nmtd1: 00600000 00010000 "kernel"\nmtd2: 00800000 00010000 "user"\n'
    whole, parts = chip_of(table, {"mtd0": 0, "mtd1": 0x200000, "mtd2": 0x800000})
    result = cfb.read_flash(Session(parts=parts, table=table), tmp_path, "c1")
    assert (Path(result["folder"]) / "flash-all.bin").read_bytes() == whole


def test_a_partition_over_the_settings_is_live_too():
    table = 'mtd0: 00050000 00010000 "boot"\nmtd1: 00fb0000 00010000 "rootfs"\nmtd2: 00800000 00010000 "rootfs_data"\n'
    at = {"mtd0": 0, "mtd1": 0x50000, "mtd2": 0x800000}
    assert cfb.live_parts("", cfb.partitions(table), at) == {"mtd1", "mtd2"}
    assert cfb.live_parts("/dev/mtdblock0 /mnt jffs2 rw 0 0\n", cfb.partitions(MTD)) == {"mtd0", "mtd4"}
    assert cfb.live_parts("/dev/mtdblock3 /rom squashfs ro 0 0\n", cfb.partitions(MTD)) == {"mtd4"}


def test_a_camera_without_a_memory_disk_gets_nothing_written(tmp_path):
    session = Session(tmp="overlay")
    cfb.read_flash(session, tmp_path, "c1")
    assert not any(c.startswith("dd ") for c in session.ran)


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
            if command == camera_flash_backup.LAYOUT_COMMAND:
                return 0, MTD
            if command == camera_flash_backup.ROOM_COMMAND:
                return 0, ""  # no word about its memory: the settings are read straight from the flash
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
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "done", state
    assert order[: len(SIZES)] == [f"read {d}" for d in SIZES], "the copy first"
    assert order.index("read mtd4") < min(i for i, x in enumerate(order) if x.startswith("put "))
    folder = Path(state["backupFolder"])
    assert folder.parent == root and folder.name.startswith("Дрон c1 ")
    assert (folder / "flash-all.bin").stat().st_size == 16 * 1024 * 1024


def test_a_failed_copy_stops_the_flash_and_says_why(tmp_path, monkeypatch):
    reflash, camera, order = reflash_with_copy(tmp_path, monkeypatch, tmp_path / "Копії камер", broken="mtd3")
    reflash.start("c1", ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and state.get("backup") is True
    assert "Копію флешки камери не збережено" in state["text"] and "нічого не записано" in state["text"]
    assert not any(x.startswith("put ") or x == "sysupgrade" for x in order), "nothing written"
    assert not any(c.startswith("fw_setenv") for c in camera.ran), "U-Boot untouched too"
    # The person chose «Прошити без копії»: flashed without reading the flash.
    order.clear()
    reflash.start("c1", False, True, ground=True)
    assert reflash.stateFor("c1")["state"] == "done" and not any(x.startswith("read ") for x in order)


def _update_of_ours(tmp_path, monkeypatch, **more):
    import test_own_firmware as tof

    release = tof.OURS_RELEASE.replace("0.1.0-x", "0.2.0-y")
    return reflash_with_copy(tmp_path, monkeypatch, tmp_path / "Копії камер", release=release, **more)


def test_an_update_of_a_one_copy_camera_saves_the_old_flash_first(tmp_path, monkeypatch):
    """O47: a camera with one copy of the firmware has no way back but the copy on the PC."""
    reflash, camera, order = _update_of_ours(tmp_path, monkeypatch)
    reflash.start("c1", True, ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "done", state
    assert order[: len(SIZES)] == [f"read {d}" for d in SIZES] and len([x for x in order if x.startswith("read ")]) == 5
    assert (Path(state["backupFolder"]) / "flash-all.bin").stat().st_size == 16 * 1024 * 1024


def test_an_update_whose_copy_failed_twice_writes_nothing(tmp_path, monkeypatch):
    reflash, camera, order = _update_of_ours(tmp_path, monkeypatch, broken="mtd3")
    reflash.start("c1", True, ground=True)
    state = reflash.stateFor("c1")
    assert state["state"] == "failed" and not state.get("backup")
    assert "Копію флешки камери не збережено" in state["text"] and "нічого не змінено" in state["text"]
    assert order.count("read mtd3") == 2 and not any(x.startswith("put ") or x == "sysupgrade" for x in order)
    assert not any(c.startswith("fw_setenv") for c in camera.ran)


@pytest.mark.parametrize("why", ("no-table", "layout", "too-big"))
def test_a_camera_whose_flash_can_never_be_copied_is_still_updated(tmp_path, monkeypatch, why):
    """Else it would stay on its old version for ever, and an old version does not fly."""
    reflash, camera, order = _update_of_ours(tmp_path, monkeypatch)

    def never(*_):
        raise camera_flash_backup.BackupError(camera_flash_backup.TEXT[why].format(mb=128))

    reflash._save_flash = never
    reflash.start("c1", True, ground=True)
    assert reflash.stateFor("c1")["state"] == "done" and "sysupgrade" in order
