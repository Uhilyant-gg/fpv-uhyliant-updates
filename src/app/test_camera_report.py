"""The read-only report of a new camera (camera_report): it writes nothing and gives away no key, password or address."""

import re
import shutil
import subprocess
import sys

import pytest

import camera_report as cr
import nor_layout as nl

SECRETS = {
    "uh_wg": "PrivateKey=cGFzc3dvcmQtbm90LWEtcmVhbC1rZXktMTIzNDU2Nzg5MA0=",
    "ethaddr": "02:11:22:33:44:55",
    "ipaddr": "192.168.7.31",
    "serverip": "192.168.7.99",
    "wlanpass": "hunter2-wifi",
    "root_password": "hunter2-root",
}
ENV = {
    "soc": "ssc338q",
    "sensor": "imx415",
    "totalmem": "256M",
    "bootargs": "console=ttyS0,115200 LX_MEM=0xffe0000 mma_heap=mma_heap_name0,miu=0,sz=0x9e9c000 pw=hunter2-args",
    "mtdparts": "NOR_FLASH:256k(boot),64k(env),2048k(kernel),-(rootfs)",
    **SECRETS,
}
ANSWER = """@@ chip
ssc338q
ssc33x
@@ sensor
env imx415
driver imx415
@@ cpu
processor\t: 0
processor\t: 1
CPU part\t: 0xc07
Serial\t\t: 0123456789abcdef0123
@@ memory
MemTotal:          92768 kB
@@ cmdline
LX_MEM=0xffe0000
@@ flash
dev:    size   erasesize  name
mtd0: 00040000 00010000 "boot"
mtd1: 00fc0000 00010000 "rest"
@@ firmware
NAME=OpenIPC
note=192.168.7.31 02:11:22:33:44:55 fe80::11:22ff:fe33:4455 2001:db8::1
@@ env-names
soc sensor uh_wg ethaddr wlanpass
@@ env
soc=ssc338q
sensor=imx415
"""


def leaks(text):
    found = [v for v in SECRETS.values() if v in text] + re.findall(r"hunter2[\w-]*", text)
    return found + re.findall(r"192\.168|02:11:22|fe80::1|2001:db8|0123456789abcdef", text)


def test_the_answer_of_a_camera():
    report = cr.from_answer(ANSWER)
    assert (report["chip"], report["sensors"], report["cores"]) == ("ssc338q", ["imx415"], 2)
    assert (report["family"], report["flashMb"], report["linuxRamKb"]) == ("infinity6e", 16, 92768)
    text = cr.text(report)
    assert "SSC338Q" in text and "Нічого не записано" in text and "uh_wg" in text, "a secret's name, not its value"
    assert leaks(text) == []


def test_a_camera_that_answers_nothing():
    text = cr.text(cr.from_answer(""))
    assert text.count("не вдалося дізнатися") >= 4 and "не змогла визначити чип" in text


@pytest.mark.parametrize("env_at, env_size", [(nl.ENV_ADDR, nl.ENV_SIZE), (0x30000, 0x1000)])
def test_a_programmers_dump_of_another_board(env_at, env_size):
    data = bytearray(b"\xff" * (8 * nl.MIB))
    data[env_at : env_at + env_size] = nl.build_env(ENV, env_size)
    data[0x50000:0x50004] = b"\x27\x05\x19\x56"
    data[0x250000:0x250004] = b"hsqs"
    report = cr.from_dump(bytes(data))
    assert (report["chip"], report["sensors"], report["flashMb"], report["envAt"]) == ("ssc338q", ["imx415"], 8, env_at)
    assert [at for at, _ in report["parts"]] == [0x50000, 0x250000]
    text = cr.text(report)
    assert "LX_MEM=0xffe0000" in text and "sz=0x9e9c000" in text and "wlanpass" in text
    assert leaks(text) == []


def test_an_empty_or_foreign_dump():
    for data in (b"", b"\xff" * nl.MIB, bytes(range(256)) * 4096):
        assert "не знайдено" in cr.text(cr.from_dump(data))


def test_the_script_only_reads():
    assert "ipcinfo --short-sensor" not in cr.SCRIPT and "ipcinfo --long-sensor" not in cr.SCRIPT
    without_null = cr.SCRIPT.replace("2>/dev/null", "")
    assert ">" not in without_null, "nothing written, not even to the camera's RAM"
    for word in (
        "fw_setenv",
        "flash_erase",
        "flashcp",
        "sysupgrade",
        "devmem",
        "insmod",
        "rmmod",
        "reboot",
        "rm ",
        "dd ",
    ):
        assert word not in cr.SCRIPT, word
    assert "fw_printenv 2>/dev/null | sed" in cr.SCRIPT, "names only: the values are cut on the camera"


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sh"), reason="needs a real sh")
def test_the_script_runs_and_keeps_the_values_on_the_camera(tmp_path):
    fake = tmp_path / "fw_printenv"
    cases = "\n".join(f"{k}) echo '{v}';;" for k, v in ENV.items())
    every = "\n".join(f"echo '{k}={v}'" for k, v in ENV.items())
    fake.write_text(f'#!/bin/sh\nif [ "$1" = -n ]; then case "$2" in\n{cases}\n*) exit 1;; esac; else\n{every}\nfi\n')
    fake.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin"}
    done = subprocess.run(["sh", "-s"], input=cr.SCRIPT, capture_output=True, text=True, env=env, timeout=30)
    assert done.returncode == 0
    for value in SECRETS.values():
        assert value not in done.stdout, "a secret must not even leave the camera"
    report = cr.from_answer(done.stdout)
    assert (report["chip"], report["sensors"]) == ("ssc338q", ["imx415"]) and "uh_wg" in report["envNames"]
