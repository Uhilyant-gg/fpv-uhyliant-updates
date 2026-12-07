"""camera_reflash.spell_out_layout: U-Boot's «${rootmtd}» written out before OpenIPC's sysupgrade (real SSC30KQ)."""

import re

import pytest

import camera_reflash as cr

REAL = (
    "console=ttyS0,115200 panic=20 root=/dev/mtdblock3 init=/init "
    "mtdparts=NOR_FLASH:256k(boot),64k(env),2048k(kernel),${rootmtd}(rootfs),-(rootfs_data) "
    "LX_MEM=${memlx} mma_heap=mma_heap_name0,miu=0,sz=${memsz} cma=2M"
)
CMDLINE = (
    "console=ttyS0,115200 panic=20 root=/dev/mtdblock3 init=/init "
    "mtdparts=NOR_FLASH:256k(boot),64k(env),2048k(kernel),8192k(rootfs),-(rootfs_data) "
    "LX_MEM=0xFFE0000 mma_heap=mma_heap_name0,miu=0,sz=0x9E9C000 cma=2M"
)


class Camera:
    def __init__(self, bootargs, cmdline=CMDLINE, rootmtd="8192k", keep=True):
        self.env = {"bootargs": bootargs, "rootmtd": rootmtd, "memlx": "0xFFE0000"}
        self.cmdline, self.keep, self.ran = cmdline, keep, []

    def run(self, command):
        self.ran.append(command)
        found = re.match(r"fw_printenv -n (\w+)", command)
        if found:
            value = self.env.get(found.group(1))
            return (0, value + "\n") if value is not None else (1, "")
        if command == "cat /proc/cmdline":
            return 0, self.cmdline + "\n"
        if command.startswith("fw_setenv bootargs "):
            import shlex

            if self.keep:
                self.env["bootargs"] = shlex.split(command)[2]
            return 0, ""
        return 1, ""


def test_the_real_cameras_layout_is_written_out_and_the_rest_kept():
    camera = Camera(REAL)
    assert cr.spell_out_layout(camera) == REAL
    assert (
        "mtdparts=NOR_FLASH:256k(boot),64k(env),2048k(kernel),8192k(rootfs),-(rootfs_data) " in camera.env["bootargs"]
    )
    assert "LX_MEM=${memlx}" in camera.env["bootargs"] and "sz=${memsz}" in camera.env["bootargs"]


def test_nothing_to_do_without_a_variable_or_with_a_whole_variable_layout():
    for args in (CMDLINE, "console=ttyS0 mtdparts=${mtdparts} x=1", "console=ttyS0"):
        camera = Camera(args)
        assert cr.spell_out_layout(camera) == ""
        assert not any(c.startswith("fw_setenv") for c in camera.ran)


@pytest.mark.parametrize(
    "camera",
    [
        Camera(REAL, cmdline=CMDLINE.replace("8192k(rootfs)", "7168k(rootfs)")),  # not what the kernel was given
        Camera(REAL, rootmtd=None),
        Camera(REAL, rootmtd="$(reboot)"),
        Camera(REAL.replace("${rootmtd}", "$rootmtd")),
    ],
)
def test_anything_unclear_changes_nothing(camera):
    with pytest.raises(cr.LayoutError):
        cr.spell_out_layout(camera)
    assert not any(c.startswith("fw_setenv") for c in camera.ran)
    assert camera.env["bootargs"].startswith("console")


def test_a_write_that_does_not_read_back_is_undone():
    camera = Camera(REAL, keep=False)
    with pytest.raises(cr.LayoutError):
        cr.spell_out_layout(camera)
    assert [c for c in camera.ran if c.startswith("fw_setenv")][-1].endswith("cma=2M'")
