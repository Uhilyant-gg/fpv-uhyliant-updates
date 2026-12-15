"""The camera agent under junk (audit 2026-12-15, №6): its UDP port is open to anyone and it runs as root, so every
packet that reaches it before the signature check must be harmless. The real C program, built here with the image's
hardening flags (stack protector, FORTIFY, PIE) and the address/undefined-behaviour sanitizers, gets thousands of
random, truncated, oversized and well-formed-but-unsigned packets of every type. It must stay up, apply none of them
(nothing written to the flight controller, no frame counted) and still answer the station's signed request."""

import os
import random
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest

import camera_agent as ca

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "agent" / "uhagent.c"
KEY = bytes(range(16))
HARDEN = ["-fstack-protector-strong", "-D_FORTIFY_SOURCE=2", "-fPIE", "-pie", "-Wl,-z,relro,-z,now"]
SANITIZE = ["-fsanitize=address,undefined", "-fno-sanitize-recover=undefined", "-fno-omit-frame-pointer"]


@pytest.fixture(scope="module")
def junk_agent(tmp_path_factory):
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc or os.name == "nt":  # the agent is a Linux program
        pytest.skip("no C compiler")
    out = tmp_path_factory.mktemp("junk") / "uhagent"
    # -O1: FORTIFY needs an optimised build; the sanitizers keep their reports readable at -O1.
    subprocess.run(
        [cc, "-Wall", "-Werror", "-O1", "-g", "-pthread", *HARDEN, *SANITIZE, "-o", str(out), str(SOURCE)], check=True
    )
    return out


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def junk(rng: random.Random):
    """Every kind of packet an attacker could send before the signature is checked."""
    head = b"UH" + bytes([ca.VERSION])
    for _ in range(1500):  # plain noise, any length (the agent's buffer is 535 bytes: longer ones are cut)
        yield rng.randbytes(rng.choice([0, 1, 2, 3, 8, 9, 24, 25, 40, 535, 536, 1400, 1500, rng.randrange(0, 1600)]))
    for _ in range(4000):  # our header, every type, a length that matches the count or not, a random tag
        kind = rng.randrange(0, 256)
        count = rng.randrange(0, 256)
        body = head + bytes([kind]) + rng.randbytes(4) + bytes([count]) + rng.randbytes(2 * count)
        tag = rng.randbytes(ca.MAC_LEN)
        cut = rng.choice([0, 0, 0, 1, 2, 17, len(body)])
        yield (body + tag)[: len(body) + ca.MAC_LEN - cut] if cut < len(body) + ca.MAC_LEN else body
    for kind in range(0, 256):  # each type with the largest count the size allows, and zero values
        for count in (0, 1, 32, 33, 255):
            yield (
                head
                + bytes([kind])
                + (0xFFFFFFFF).to_bytes(4, "little")
                + bytes([count])
                + b"\xff" * (2 * count)
                + (b"\0" * ca.MAC_LEN)
            )
    yield b"UH" + bytes([ca.VERSION + 1]) + b"\x01" * 40  # another protocol version
    yield b"\0" * 535


def test_junk_before_the_signature_never_hurts_the_agent(tmp_path, junk_agent):
    uart = tmp_path / "uart"
    uart.write_bytes(b"")
    port = free_port()
    link = {"port": str(uart), "baud": 115200, "protocol": "MSP"}
    conf = ca.config_text(link, KEY, "stop", [], control=True, switchable=False, hold_ms=1000)
    (tmp_path / "conf").write_text(conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}") + "temp_cmd=echo 40\n")
    env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0:abort_on_error=1", UBSAN_OPTIONS="print_stacktrace=1")
    log = tmp_path / "stderr"
    with log.open("wb") as err:
        proc = subprocess.Popen([str(junk_agent), str(tmp_path / "conf")], env=env, stderr=err)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(1)
    addr = ("127.0.0.1", port)
    try:
        time.sleep(0.5)
        rng = random.Random(20261215)
        sent = 0
        for packet in junk(rng):
            sock.sendto(packet, addr)
            sent += 1
            if sent % 200 == 0:
                time.sleep(0.02)  # the agent's socket buffer is not the thing tested
        time.sleep(0.5)
        assert proc.poll() is None, log.read_text(errors="replace")
        # The station's real request still works, and nothing of the junk was taken.
        sock.sendto(ca.build_status_request(1, 0, KEY), addr)
        while True:
            data = sock.recv(4096)
            if data[3] == 0x82:
                break
        status = ca.parse_status(data, KEY)
        assert status is not None and status["frames"] == 0, status
        assert status["rejected"] > 1000, status["rejected"]
        assert uart.read_bytes() == b"", "nothing written to the flight controller"
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()
        sock.close()
    text = log.read_text(errors="replace")
    assert "AddressSanitizer" not in text and "runtime error" not in text, text
