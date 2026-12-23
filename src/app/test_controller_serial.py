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


# -- where the radio is lost (owner 2.1.31: «пульт підключений, станція його не бачить») ----------------------------


def test_an_stm32_vcp_port_is_the_radio_s_port():
    from types import SimpleNamespace

    from controller_serial import radio_ports

    listed = [
        SimpleNamespace(device="COM19", vid=0x0483, pid=0x5740),
        SimpleNamespace(device="COM3", vid=0x10C4, pid=0xEA60),
        SimpleNamespace(device="COM4", vid=None, pid=None),
    ]
    assert radio_ports(listed) == ["COM19"]


def _source(ports, now, opener=None, users=None):
    return RadioSerialSource(
        ports=lambda: list(ports),
        open_port=opener or (lambda n: ports[n]),
        clock=lambda: now[0],
        users=users or (lambda: []),
    )


def test_no_port_says_connect_the_cable():
    from controller_serial import diagnosis_text

    source = _source({}, [0.0])
    source.poll()
    assert source.diagnosis()["stage"] == "no-port"
    assert diagnosis_text(source.diagnosis()) == "", "the plain «підключіть кабель» line stays"


def test_a_silent_radio_port_says_what_to_choose_on_the_radio_and_is_tried_again_soon():
    from controller_serial import SILENT_SKIP_S, diagnosis_text

    now = [0.0]
    ports = {"COM19": Port()}
    source = _source(ports, now)
    source.poll()
    now[0] += 2.5
    source.poll()
    diag = source.diagnosis()
    assert diag == {"stage": "silent", "port": "COM19"} and ports["COM19"].closed, "the port is let go"
    text = diagnosis_text(diag)
    assert "COM19" in text and "USB-VCP" in text and "LUA" in text and "uhpult" in text
    # The pilot turns the script on: the station picks it up by itself, not a minute later.
    ports["COM19"] = Port()
    ports["COM19"].data = frame([0] * 16)
    now[0] += SILENT_SKIP_S + 0.1
    source.poll()
    assert len(source.poll()[0]["channels"]) == 16
    assert source.diagnosis()["stage"] == "ok"


def test_crsf_on_the_port_says_it_is_not_our_script():
    from controller_serial import diagnosis_text

    now = [0.0]
    ports = {"COM19": Port()}
    source = _source(ports, now)
    source.poll()
    ports["COM19"].data = bytes([0xC8, 0x18, 0x16]) + bytes(23)
    source.poll()
    now[0] += 2.5
    source.poll()
    assert source.diagnosis()["stage"] == "crsf"
    assert "CRSF" in diagnosis_text(source.diagnosis()) and "LUA" in diagnosis_text(source.diagnosis())


def test_a_busy_port_names_the_program_that_may_hold_it():
    from controller_serial import PortOpenError, busy_reason, diagnosis_text, port_users

    def opener(name):
        raise PortOpenError(busy_reason(PermissionError(13, "Access is denied.")))

    source = _source({"COM19": None}, [0.0], opener=opener, users=lambda: ["EdgeTX Companion"])
    assert source.poll() == []
    diag = source.diagnosis()
    assert diag == {"stage": "busy", "port": "COM19", "users": ["EdgeTX Companion"]}
    assert "EdgeTX Companion" in diagnosis_text(diag) and "COM19" in diagnosis_text(diag)
    assert port_users(["explorer.exe", "Companion.exe", "betaflight-configurator.exe"]) == [
        "EdgeTX Companion",
        "Betaflight Configurator",
    ]
    assert "інша програма" in diagnosis_text({"stage": "busy", "port": "COM19", "users": []})
    assert busy_reason(OSError("could not open port 'COM19': FileNotFoundError")) == "error"


def test_plugging_the_radio_in_again_is_tried_at_once():
    now = [0.0]
    ports = {"COM19": Port()}
    source = _source(ports, now)
    source.poll()
    ports["COM19"].data = b"\x01\x02\x03 other data"
    source.poll()
    now[0] += 2.5
    source.poll()
    assert source.diagnosis()["stage"] == "foreign", "left alone for a minute"
    del ports["COM19"]
    now[0] += 2.1
    source.poll()
    assert source.diagnosis()["stage"] == "no-port"
    ports["COM19"] = Port()
    ports["COM19"].data = frame([0] * 8)
    now[0] += 2.1
    source.poll()
    assert source.poll(), "replugged: read now, not after the minute"


def test_a_station_without_pyserial_still_finds_the_port_and_says_so():
    from controller_serial import MissingSerialModule, diagnosis_text

    combined = CombinedSource(MissingSerialModule(ports=lambda: ["COM19"]))
    diag = combined.diagnosis()
    assert diag == {"stage": "no-module", "port": "COM19"}
    assert "pyserial" in diagnosis_text(diag) and "COM19" in diagnosis_text(diag)
    assert combined.poll() == []


def test_the_status_line_gives_the_step_instead_of_connect_the_cable():
    from controller_actions import status_line

    line = status_line("", 0, False, {}, 0, {"stage": "silent", "port": "COM19"})
    assert line["level"] == "bad" and "COM19" in line["problem"] and "LUA" in line["problem"]
    assert "USB Serial (VCP)" in status_line("", 0, False, {}, 0, None)["problem"]


def test_the_threaded_source_passes_the_diagnosis_without_waiting():
    from controller_discovery import ThreadedSource

    source = ThreadedSource(CombinedSource(_source({}, [0.0])), threaded=False)
    source.poll()
    assert source.diagnosis()["stage"] == "no-port"


def test_the_three_steps_say_what_is_done_and_what_to_do():
    from controller_serial import radio_steps

    agent = {"present": True, "state": {"text": "працює", "level": "ok"}, "link": {"on": True, "ageMs": 12}}
    none = radio_steps("", {"stage": "no-port", "port": ""}, agent)
    assert [s["state"] for s in none] == ["bad", "wait", "wait"] and "USB Serial" in none[0]["text"]
    silent = radio_steps("", {"stage": "silent", "port": "COM19"}, agent)
    assert [s["state"] for s in silent] == ["ok", "bad", "wait"] and silent[0]["value"] == "COM19"
    assert silent[1]["text"].startswith("На пульті") and "LUA" in silent[1]["text"]
    # Bench 2.1.32: a busy port says what holds it, not only «закрийте її».
    busy = radio_steps("", {"stage": "busy", "port": "COM19", "users": ["EdgeTX Companion"]}, agent)
    assert busy[1]["text"] == "Порт тримає EdgeTX Companion — закрийте її, станція підхопить пульт сама"
    unknown = radio_steps("", {"stage": "busy", "port": "COM19", "users": []}, agent)[1]["text"]
    assert unknown.startswith("Порт тримає інша програма (EdgeTX Companion, Betaflight Configurator")
    assert radio_steps("", {"stage": "error", "port": "COM19"}, agent)[1]["text"].startswith("Порт не вдалося відкрити")
    assert radio_steps("", {"stage": "foreign", "port": "COM19"}, agent)[1]["text"].startswith("На порту інші дані")
    ok = radio_steps("script", {"stage": "ok", "port": "COM19"}, agent)
    assert [s["state"] for s in ok] == ["ok", "ok", "ok"] and ok[2]["value"] == "12 мс"
    lost = radio_steps("script", {"stage": "ok", "port": "COM19"}, dict(agent, link={"on": False}))
    assert lost[2]["state"] == "warn"
    assert radio_steps("script", None, {"present": False})[2]["state"] == "off"
    # Bench 2.1.45, bug 6: at home nothing goes to the drone on purpose, and never will there: no warning.
    home = {"present": True, "state": {"text": "вмикається лише в польотному екрані", "level": "off"}, "link": {}}
    assert radio_steps("script", {"stage": "ok", "port": "COM19"}, home)[2]["state"] == "off"
    assert [s["title"] for s in ok] == ["USB-кабель", "Пульт надсилає дані", "Дрон отримує команди"]


def test_recheck_forgets_the_pause_and_looks_at_once():
    now = [0.0]
    ports = {"COM19": Port()}
    source = _source(ports, now)
    source.poll()
    now[0] += 2.5
    source.poll()
    assert source.diagnosis()["stage"] == "silent"
    ports["COM19"] = Port()
    ports["COM19"].data = frame([0] * 4)
    now[0] += 0.5
    assert source.poll() == [], "still in its pause"
    CombinedSource(source).recheck()
    source.poll()
    assert source.poll(), "«Перевірити пульт»: read now"


def test_a_frame_that_waited_while_the_radio_thread_stood_is_not_new():
    """Audit 2.1.48 F12: after a stall of 0.9 s the frame from the USB buffer went out with the age 0."""
    now = [0.0]
    port = Port()
    source = RadioSerialSource(ports=lambda: ["COM5"], open_port=lambda n: port, clock=lambda: now[0])
    source.poll()
    port.data = frame([-1024] * 8)
    source.poll()
    for stall in (0.25, 0.9, 5.0):
        port.data = frame([1024] * 8)  # ARM up …
        now[0] += stall  # … and lowered again while the thread stood
        found = source.poll()
        assert not found or now[0] - found[0]["frameAt"] >= stall, "an old frame is never new"
        assert not port.closed, "the radio is still there: the next frame comes in 30 ms"
        now[0] += 0.03
        port.data = frame([-1024] * 8)
        found = source.poll()[0]
        assert found["channels"][0] == 988.0 and found["frameAt"] == now[0]


def test_a_radio_unplugged_during_a_stall_is_gone():
    now = [0.0]
    port = Port()
    source = RadioSerialSource(ports=lambda: ["COM5"], open_port=lambda n: port, clock=lambda: now[0])
    source.poll()
    port.data = frame([0] * 8)
    source.poll()
    now[0] += 0.9
    source.poll()
    now[0] += 0.35 / 2
    source.poll()
    now[0] += 0.35 / 2 + 0.01
    assert source.poll() == [] and port.closed
