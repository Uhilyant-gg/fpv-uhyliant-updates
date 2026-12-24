"""The programmer's way when something goes wrong (audit of 2026-12-23): a block erased past its place, the clip on
another camera, a writing cut before its end, a saved copy back onto the chip. The chip is in memory."""

import hashlib

import pytest

import camera_flash as cf
import ch341a
import flash_copies as fc
import nor_layout as nl
from nor_layout import FlashError
from test_camera_flash import ENV, Acq, Key, factory_chip, package

SIZE = 8 * nl.MIB
BLOCK = ch341a.BLOCK


class Chip:
    """A SPI NOR at the level of its commands. stray: this erase also spoils the loader; dies: the link ends with it."""

    def __init__(self, mem):
        self.mem, self.wel = bytearray(mem), False
        self.erased, self.stray, self.dies = [], (), None
        self.status, self.deaf = 0, False  # its protection bits; protected in a way they do not tell

    def transfer(self, out, read=0):
        command, at = out[0], int.from_bytes(out[1:4], "big")
        if command == 0x9F:
            return (0xC84017).to_bytes(3, "big")
        if command == 0x05:
            return bytes([self.status | (2 if self.wel else 0)])
        if command == 0x03:
            return bytes(self.mem[at : at + read])
        if command == 0x06:
            self.wel = True
            return b""
        if self.deaf:
            self.wel = False
            return b""
        if command == 0xD8:
            self.erased.append(at)
            self.mem[at : at + BLOCK] = b"\xff" * BLOCK
            if len(self.erased) in self.stray:
                hit = 0 if at else 0x600000  # never the block that is written now
                self.mem[hit : hit + BLOCK] = b"\x00" * BLOCK
            if self.dies in (len(self.erased), at):
                raise FlashError("Програматор не відповів: перевірте USB")
        if command == 0x02:
            page = self.mem[at : at + len(out) - 4]
            self.mem[at : at + len(out) - 4] = bytes(a & b for a, b in zip(page, out[4:], strict=True))
        self.wel = False
        return b""

    def close(self):
        pass


def camera(mac="02:00:00:00:00:01", fill=0x22, **names):
    chip = bytearray(factory_chip(SIZE))
    chip[nl.ENV_ADDR : nl.ENV_ADDR + nl.ENV_SIZE] = nl.build_env({**ENV, "ethaddr": mac, **names})
    chip[0x700000:0x710000] = bytes([fill]) * BLOCK  # its settings
    return bytes(chip)


def window(tmp_path, chip, network=None):
    """The window opened anew and led to the step «Прошивка»."""
    wiz = cf.CameraFlash(
        Acq(tmp_path), tmp_path / "b", ssh_key=Key(), run_async=False, spi_open=lambda: chip, ports=list
    )
    wiz.network_copies = lambda: network
    wiz.begin("clip")
    wiz.next()
    wiz.confirmVoltage(True)
    for _ in range(4):  # voltage, driver, clip, copy
        wiz.next()
    return wiz


def key(wiz):
    return wiz.steps[wiz.step]["key"]


def is_flashed(chip, was):
    kernel, rootfs = nl.unpack_firmware(package())
    env = nl.env_in(chip.mem)
    at = nl.layout_for(SIZE, kernel, rootfs).rootfs_addr
    return (
        chip.mem[: nl.BOOT_SIZE] == was[: nl.BOOT_SIZE]
        and chip.mem[nl.KERNEL_ADDR : nl.KERNEL_ADDR + len(kernel)] == kernel
        and chip.mem[at : at + len(rootfs)] == rootfs
        and env.get("ethaddr") == nl.env_in(was)["ethaddr"]
        and "uh_keys" in env
    )


def test_a_loader_erased_past_its_place_is_seen_and_written_back(tmp_path):
    was = camera()
    chip = Chip(was)
    chip.stray = (2,)
    wiz = window(tmp_path, chip)
    wiz.next()
    assert key(wiz) == "done" and is_flashed(chip, was), wiz.message


def test_a_chip_that_never_matches_is_not_called_ready(tmp_path):
    chip = Chip(camera())
    chip.stray = range(1, 1000)
    wiz = window(tmp_path, chip)
    wiz.next()
    assert key(wiz) == "flash" and not wiz.messageOk and "Камеру не вмикайте" in wiz.message
    chip.stray = ()  # the clip sits well again
    wiz.next()
    assert key(wiz) == "done" and is_flashed(chip, camera()), wiz.message


def test_the_clip_on_another_camera_after_the_copy_writes_nothing(tmp_path):
    chip = Chip(camera())
    wiz = window(tmp_path, chip)
    other = camera(mac="02:00:00:00:00:02")
    chip.mem = bytearray(other)
    wiz.next()
    assert key(wiz) == "backup" and "Нічого не записано" in wiz.message and not wiz.messageOk
    assert bytes(chip.mem) == other and not chip.erased


@pytest.mark.parametrize("status, said", [(0x1C, "захищена від запису.*стан 1C"), (0xFF, "Перевірте прищепку")])
def test_a_protected_chip_is_named_before_anything_is_written(tmp_path, status, said):
    chip = Chip(camera())
    wiz = window(tmp_path, chip)
    chip.status = status
    with pytest.raises(FlashError, match=said):
        wiz._clip_flash()
    assert bytes(chip.mem) == camera() and not chip.erased


def test_a_chip_that_keeps_its_content_is_called_protected(tmp_path):
    """The first status register says nothing (E3822A's 80 is only the lock of the register itself)."""
    chip = Chip(camera())
    chip.status = 0x80
    chip.deaf = True
    wiz = window(tmp_path, chip)
    wiz.next()
    assert "захищена від запису" in wiz.message and not wiz.messageOk and bytes(chip.mem) == camera()
    chip.deaf = False
    wiz.next()
    assert key(wiz) == "done", "80 alone does not stop the writing: " + wiz.message


def test_the_loader_and_its_settings_are_written_last(tmp_path):
    chip = Chip(camera())
    window(tmp_path, chip).next()
    assert chip.erased[-1] == nl.ENV_ADDR and min(chip.erased[:-1]) >= nl.KERNEL_ADDR


@pytest.mark.parametrize("dies", [1, nl.ENV_ADDR])
def test_a_writing_cut_short_goes_on_in_a_window_opened_anew(tmp_path, dies):
    """Also when it was cut on the loader's settings themselves: they come from the copy made before."""
    was = camera()
    chip = Chip(was)
    chip.dies = dies
    wiz = window(tmp_path, chip)
    wiz.next()
    assert key(wiz) == "flash" and not wiz.messageOk
    chip.dies = None
    again = window(tmp_path, chip)
    assert key(again) == "flash" and "не дійшов до кінця" in again.message
    assert again.copies and "програматором" in again.copies[0], "the camera's own firmware can go back"
    again.next()
    assert key(again) == "done" and is_flashed(chip, was), again.message
    assert not list((tmp_path / "b").glob("*.writing")) and len(list((tmp_path / "b").glob("*-part.bin"))) == 1


def network_copy(root, name, content, md5=None):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / fc.WHOLE).write_bytes(content)
    (folder / "md5.txt").write_text(f"{md5 or hashlib.md5(content).hexdigest()}  {fc.WHOLE}\n", encoding="utf-8")


def test_a_saved_copy_goes_back_as_it_was(tmp_path):
    root = tmp_path / "net"
    good = camera(uh_flash="1", fill=0x33)
    network_copy(root, "E3822A 2026-12-23_18-50-17", good)
    network_copy(root, "E3822A 2026-12-23_19-00-00", camera(fill=0x44), md5="0" * 32)
    network_copy(root, "Інша 2026-12-23_20-00-00", camera(mac="02:00:00:00:00:02"))
    chip = Chip(camera(fill=0x55))
    wiz = window(tmp_path, chip, network=root)
    assert wiz.copies == ["23.12.2026 18:50 · E3822A"], "not the damaged one, not another camera's"
    asked = []
    wiz.licence = lambda device, macs, ours: asked.append(macs) or ""
    wiz.restoreCopy(0)
    assert key(wiz) == "done" and wiz.restored and wiz.messageOk, wiz.message
    assert bytes(chip.mem) == good and len(asked) == 1
    assert "як було в копії" in wiz.steps[wiz.step]["body"]


def test_the_copy_just_made_is_offered_and_one_of_the_network_stays(tmp_path):
    """Three network copies of yesterday hid the programmer's one of today (E3822A, 2026-12-24)."""
    net, own = tmp_path / "net", tmp_path / "b"
    own.mkdir()
    for hour in (19, 20, 21):
        network_copy(net, f"E3822A 2026-12-23_{hour}-00-00", camera(fill=hour))
    now = camera(fill=0x55)

    def offered():
        return [copy.label for copy in fc.saved_copies(now, now, own, net)]

    def programmer_copy(stamp, fill):
        (own / f"ssc30kq-chip-{stamp}-full.bin").write_bytes(camera(fill=fill))

    programmer_copy("20261224-200000", 0x66)
    assert offered() == ["24.12.2026 20:00 · програматором", "23.12.2026 21:00 · E3822A", "23.12.2026 20:00 · E3822A"]
    programmer_copy("20261224-201000", 0x66)  # the same content read again takes no place
    programmer_copy("20261224-202000", 0x77)
    programmer_copy("20261224-203000", 0x88)
    assert offered() == [
        "24.12.2026 20:30 · програматором",
        "24.12.2026 20:20 · програматором",
        "23.12.2026 21:00 · E3822A",
    ], "a camera that broke later still has its copy from when it worked"
    for folder in net.iterdir():
        (folder / fc.WHOLE).unlink()
    assert len(offered()) == 3 and offered()[2] == "24.12.2026 20:10 · програматором"


def test_a_chip_without_its_loader_settings_takes_a_copy(tmp_path):
    """The rescue of E3822A: no settings on the chip, so a new firmware cannot be made for it, but a copy is there."""
    root = tmp_path / "net"
    good = camera()
    network_copy(root, "E3822A 2026-12-23_18-50-17", good)
    broken = bytearray(good)
    broken[nl.ENV_ADDR : nl.ENV_ADDR + nl.ENV_SIZE] = b"\xff" * nl.ENV_SIZE
    chip = Chip(broken)
    wiz = window(tmp_path, chip, network=root)
    wiz.next()
    assert key(wiz) == "flash" and not wiz.messageOk and not chip.erased
    wiz.restoreCopy(0)
    assert key(wiz) == "done" and bytes(chip.mem) == good, wiz.message


def test_what_makes_two_contents_one_camera():
    one, lost = camera(), bytearray(camera())
    lost[nl.ENV_ADDR : nl.ENV_ADDR + nl.ENV_SIZE] = b"\xff" * nl.ENV_SIZE
    other_loader = b"\x01" + bytes(lost[1:])
    assert fc.same_camera(one, camera(fill=0x99)) and not fc.same_camera(one, camera(mac="02:00:00:00:00:02"))
    assert fc.same_camera(one, bytes(lost)) and not fc.same_camera(one, other_loader)
    assert not fc.same_camera(one, factory_chip(SIZE)), "one names its MAC, the other has settings without one"
    assert fc.same_camera(factory_chip(SIZE), factory_chip(SIZE))
