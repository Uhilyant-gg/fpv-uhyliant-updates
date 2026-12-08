import struct

from controller_discovery import discover_controllers
from controller_serial import CombinedSource, RadioSerialSource, parse


def frame(values):
    body = bytes([len(values)]) + b"".join(struct.pack("<h", v) for v in values)
    return b"UP" + body + bytes([sum(body) % 256])


def test_a_three_position_switch_is_three_values_as_the_radio_has_them():
    buf = bytearray(b"\x00junk" + frame([-1024, 0, 1024, 512]) + frame([0, 0, 0, 0])[:5])
    assert parse(buf) == [988.0, 1500.0, 2012.0, 1756.0]
    assert buf.startswith(b"UP"), "half a frame waits for the rest"


def test_a_broken_frame_is_skipped():
    bad = bytearray(frame([100, 200]))
    bad[-1] ^= 0xFF
    buf = bad + frame([-512])
    assert parse(buf) == [1244.0]


class Port:
    def __init__(self):
        self.data = b""
        self.closed = False

    def readAll(self):
        data, self.data = self.data, b""
        return data

    def close(self):
        self.closed = True


def test_the_source_gives_all_32_channels_and_leaves_a_silent_port_alone():
    now = [0.0]
    ports = {"COM5": Port()}
    source = RadioSerialSource(ports=lambda: list(ports), open_port=lambda n: ports[n], clock=lambda: now[0])
    assert source.poll() == []
    ports["COM5"].data = frame(list(range(-1024, 1024, 64)))
    found = source.poll()[0]
    assert len(found["channels"]) == 32 and found["unit"] == "us" and found["via"] == "script"
    seen = discover_controllers(CombinedSource(source), lambda: now[0])["controllers"][0]
    assert seen["connected"] and seen["unit"] == "us" and len(seen["channels"]) == 32
    now[0] += 1.5
    assert source.poll() == [], "no frames: gone"

    silent = {"COM7": Port()}
    other = RadioSerialSource(ports=lambda: list(silent), open_port=lambda n: silent[n], clock=lambda: now[0])
    other.poll()
    now[0] += 2.5
    assert other.poll() == [] and silent["COM7"].closed, "a flight controller on USB is not ours"


def test_the_joystick_is_used_when_the_script_is_silent():
    class Joystick:
        def poll(self):
            return [{"name": "TX16S Joystick", "channels": [1, 2, 3]}]

    class Silent:
        def poll(self):
            return []

    assert CombinedSource(Silent(), Joystick()).poll()[0]["name"] == "TX16S Joystick"


def test_sticks_frame_from_the_newer_script():
    from controller_serial import parse_frames

    def frame(tag, values):
        body = bytes([len(values)])
        for v in values:
            body += (v & 0xFFFF).to_bytes(2, "little")
        return tag + body + bytes([sum(body) % 256])

    buffer = bytearray(frame(b"UP", [0, 1024, -1024, 0]) + frame(b"US", [512, 0, -1024, 0]))
    channels, sticks = parse_frames(buffer)
    assert channels == [1500, 2012, 988, 1500]
    assert sticks == [0.5, 0.0, -1.0, 0.0]
