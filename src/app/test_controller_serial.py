import _thread
import struct
import threading
import time

import controller_serial
from controller_discovery import ThreadedSource, discover_controllers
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
    channels, sticks, name = parse_frames(buffer)
    assert channels == [1500, 2012, 988, 1500]
    assert sticks == [0.5, 0.0, -1.0, 0.0]
    assert name is None, "this script does not say which radio it is"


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

    listed = []  # by which thread
    module = MissingSerialModule(ports=lambda: listed.append(threading.get_ident()) or ["COM19"])
    combined = CombinedSource(module)
    combined.setWatched(True)
    try:
        until(lambda: combined.diagnosis()["port"])
        diag = combined.diagnosis()
        assert diag == {"stage": "no-module", "port": "COM19"}
        assert "pyserial" in diagnosis_text(diag) and "COM19" in diagnosis_text(diag)
        for _ in range(100):  # the screen's thread and the one a gamepad flies by
            assert combined.diagnosis() == diag and combined.poll() == []
        assert len(listed) == 1 and listed[0] != threading.get_ident()
    finally:
        combined.setWatched(False)


def test_the_status_line_gives_the_step_instead_of_connect_the_cable():
    from controller_actions import status_line

    line = status_line("", 0, False, {}, 0, {"stage": "silent", "port": "COM19"})
    assert line["level"] == "bad" and "COM19" in line["problem"] and "LUA" in line["problem"]
    assert "USB Serial (VCP)" in status_line("", 0, False, {}, 0, None)["problem"]


def test_the_threaded_source_passes_the_diagnosis_without_waiting():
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
    assert silent[1]["text"].startswith("Якщо це пульт, він підключений, але ще не налаштований")
    assert "LUA" in silent[1]["text"] and "«Як налаштувати пульт»" in silent[1]["text"], "the way to the steps"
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


# -- the radio is being set up right now (audit of the radio, 2026-12-28) --------------------------------------------


def _pump(source, now, seconds, step=0.1, feed=None):
    """The radio thread's life for ``seconds``; the devices seen at the end."""
    found = []
    for _ in range(round(seconds / step)):
        now[0] += step
        if feed:
            feed()
        found = source.poll()
    return found


class Bench:
    """Ports that count how often they were opened; ``data[name]`` is what the device there sends at every look (an
    exception: the USB line fails; a list: what waited in the port, read once); ``held`` = the ports open now."""

    def __init__(self, *names):
        self.names, self.data, self.opened, self.now = list(names), {}, [], [100.0]
        self.source = RadioSerialSource(
            ports=lambda: list(self.names),
            open_port=self.open,
            clock=lambda: self.now[0],
            users=lambda: [],
            spawn=lambda work, args: self.listers.append((work, args)),
        )
        self.listers, self.held = [], []

    def open(self, name):
        self.opened.append((round(self.now[0], 1), name))
        bench = self

        class Live(Port):
            def readAll(self):  # noqa: N802
                data = bench.data.get(name, b"")
                if isinstance(data, Exception):
                    bench.data[name] = frame([0] * 16)  # it failed once
                    raise data
                if isinstance(data, list):
                    bench.data[name] = b""
                    return b"".join(data)
                return data

            def close(self):
                if not self.closed:
                    bench.held.remove(name)
                super().close()

        self.held.append(name)
        return Live()

    def run(self, seconds):
        return _pump(self.source, self.now, seconds)


def test_the_words_are_true_for_a_radio_and_for_a_flight_controller():
    from controller_serial import diagnosis_text

    for stage in ("silent", "crsf", "foreign"):
        text = diagnosis_text({"stage": stage, "port": "COM7"})
        assert "польотник" not in text and "якщо це пульт" in text, text
        assert "підключений, але ще не налаштований" in text and "«Як налаштувати пульт»" in text, text


def test_other_data_on_the_port_is_looked_at_again_soon_only_while_a_window_is_open():
    """The pilot sets USB-VCP from CLI to LUA with «Пульт» open: 60 s of nothing looked like a failure."""
    bench = Bench("COM7")
    bench.data["COM7"] = b"> "  # a radio's CLI, or a flight controller
    bench.source.setWatched(True)
    bench.run(3)
    assert bench.source.diagnosis()["stage"] == "foreign"
    bench.data["COM7"] = frame([0] * 16)
    assert bench.run(10), "read within 10 s, without replugging"

    closed = Bench("COM7")
    closed.data["COM7"] = b"> "
    closed.run(55)
    assert len(closed.opened) == 1, "no window: a flight controller's port is left alone for the minute"
    closed.run(12)
    assert len(closed.opened) == 2


def test_closing_the_window_ends_the_short_pause_at_once():
    bench = Bench("COM7")
    bench.data["COM7"] = b"> "
    bench.source.setWatched(True)
    bench.run(3)
    bench.source.setWatched(False)
    bench.run(50)
    assert len(bench.opened) == 1, "the minute counts again although the port was let go with the window open"
    bench.source.setWatched(True)
    bench.run(3)
    assert len(bench.opened) == 2, "opened again: looked at now"


def test_a_script_that_pauses_comes_back_by_itself():
    for pause in (2, 15):
        bench = Bench("COM7")
        bench.data["COM7"] = frame([0] * 16)
        assert bench.run(3)
        bench.data["COM7"] = b""
        assert bench.run(pause) == [], pause
        bench.data["COM7"] = frame([0] * 16)
        assert bench.run(13), pause


def test_a_flight_controller_on_the_first_port_does_not_hide_the_radio():
    bench = Bench("COM3", "COM11")
    bench.data = {"COM3": b"\x01\x02 something else", "COM11": frame([0] * 16)}
    bench.source.setWatched(True)
    assert bench.run(8) and bench.source.diagnosis()["port"] == "COM11"
    look(bench)
    assert bench.source.diagnosis()["others"] == ["COM3"]
    opened = len(bench.opened)
    bench.run(60)
    assert len(bench.opened) == opened, "the other port is named, never opened, while the radio is read"


def look(bench):
    """One turn of the open window's lister, which has a thread of its own in the station."""
    bench.source._others.look()


def test_two_radios_the_second_is_named_when_it_comes_and_forgotten_when_it_goes():
    bench = Bench("COM3")
    bench.data = {"COM3": frame([0] * 16), "COM11": frame([5] * 16)}
    assert bench.run(3)
    assert bench.listers == [], "nobody looks at «Пульт»: the ports are not listed in flight"
    bench.source.setWatched(True)
    look(bench)
    assert "others" not in bench.source.diagnosis()
    bench.names.append("COM11")
    look(bench)
    assert bench.source.diagnosis() == {"stage": "ok", "port": "COM3", "others": ["COM11"]}
    bench.source.setWatched(False)
    bench.source.setWatched(True)
    assert "others" not in bench.source.diagnosis(), "a new window looks anew"
    look(bench)
    bench.names.remove("COM11")
    look(bench)
    assert "others" not in bench.source.diagnosis()
    assert len(bench.listers) == 1, "the second window wakes the lister, it starts no other"


def until(what, seconds=10):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(0.005)
    assert what()


def test_the_lister_sleeps_without_a_window_and_ends_with_the_station(monkeypatch):
    monkeypatch.setattr(controller_serial, "OTHERS_S", 0.01)
    monkeypatch.setattr(controller_serial, "NOT_READ_S", 0.01)
    ended, listed = [], []
    source = RadioSerialSource(
        ports=lambda: listed.append(threading.get_ident()) or ["COM3", "COM11"],
        open_port=lambda n: Port(),
        users=lambda: [],
        spawn=lambda work, args: _thread.start_new_thread(lambda: (work(*args), ended.append(1)), ()),
    )
    whole = ThreadedSource(CombinedSource(source))
    source._note("ok", "COM3")
    for _ in range(3):
        whole.setWatched(True)
        until(lambda: whole.diagnosis().get("others") == ["COM11"])
        whole.setWatched(False)
        time.sleep(0.1)
        count = len(listed)
        time.sleep(0.1)
        assert len(listed) == count, "no window: nothing is listed"
    assert not ended and len(set(listed)) == 1, "one thread for all the windows"
    whole.setWatched(True)
    whole.stopListing()
    until(lambda: ended)


def slow_start(monkeypatch, delay):
    """Windows takes ``delay`` s to begin any new thread (a busy PC); → the threads that asked for one."""
    asked, start, raw = [], threading.Thread.start, _thread.start_new_thread

    def late(work, args, *more):
        asked.append(threading.get_ident())
        return raw(lambda: (time.sleep(delay), work(*args, *more)), ())

    def thread_start(thread):
        asked.append(threading.get_ident())
        time.sleep(delay)  # Thread.start() waits until the new thread runs
        start(thread)

    monkeypatch.setattr(_thread, "start_new_thread", late)
    monkeypatch.setattr(threading.Thread, "start", thread_start)
    return asked


def test_a_slow_start_of_a_thread_holds_neither_the_sticks_nor_the_screen(monkeypatch):
    """Review of #1008: ``Thread.start()`` in ``poll()`` waits until the new thread runs; 1.5 s of that = 1.5 s without
    channels (nothing older than 0.2 s is sent)."""
    now, held, asked = [0.0], [], []

    class Live(Port):
        def readAll(self):  # noqa: N802
            return frame([0] * 16)

    source = RadioSerialSource(
        ports=lambda: ["COM3", "COM11"], open_port=lambda n: Live(), clock=lambda: now[0], users=lambda: []
    )

    def sticks():
        for _ in range(300):  # 30 s of the radio's clock
            now[0] += 0.1
            began = time.monotonic()
            assert source.poll()
            held.append(time.monotonic() - began)
            time.sleep(0.002)
        asked.append(threading.get_ident())

    reader = threading.Thread(target=sticks, daemon=True)
    reader.start()
    started = slow_start(monkeypatch, 1.5)
    began = time.monotonic()
    source.setWatched(True)
    screen = time.monotonic() - began
    reader.join(20)
    assert asked and asked[0] not in started, "the thread the controls come through never starts another"
    assert max(held) < 0.2 and screen < 0.2, (max(held), screen)
    until(lambda: source.diagnosis().get("others") == ["COM11"])
    before = len(started)
    source.setWatched(False)
    source.setWatched(True)
    assert len(started) == before, "the next window starts no thread"
    source.stopListing()


def test_the_joystick_s_reader_never_holds_the_controls(monkeypatch):
    """``poll()`` of the joystick is called by the thread the script's channels come through."""
    from controller_discovery import WinMMJoystickSource

    source = WinMMJoystickSource(object(), present=lambda: frozenset())
    slow_start(monkeypatch, 1.5)
    try:
        began = time.monotonic()
        assert source.poll() == []
        assert time.monotonic() - began < 0.2
        until(lambda: source._snapshot is not None)
    finally:
        source.stop()


def test_a_slow_list_of_ports_holds_nothing(monkeypatch):
    go, now = threading.Event(), [0.0]
    asked = []

    def ports():
        asked.append(threading.get_ident())
        if len(asked) > 1:
            go.wait(10)
        return ["COM3", "COM11"]

    class Live(Port):
        def readAll(self):  # noqa: N802
            return frame([0] * 16)

    source = RadioSerialSource(ports=ports, open_port=lambda n: Live(), clock=lambda: now[0], users=lambda: [])
    assert source.poll()
    source.setWatched(True)
    try:
        until(lambda: len(asked) == 2)
        for _ in range(100):
            now[0] += 0.1
            assert source.poll()
        assert len(asked) == 2 and asked[1] != asked[0], "one list at a time, not on this thread"
    finally:
        source.setWatched(False)
        go.set()


def test_no_memory_for_the_list_s_thread_costs_only_the_line():
    def refused(_work, _args):
        raise RuntimeError("can't start new thread")

    now, port = [0.0], Port()
    source = RadioSerialSource(ports=lambda: ["COM3"], open_port=lambda n: port, clock=lambda: now[0], spawn=refused)
    source.setWatched(True)
    port.data = frame([0] * 16)
    assert source.poll() and source.diagnosis() == {"stage": "ok", "port": "COM3"}


def without_channels(bench, seconds, step=0.01):
    """How long ``poll()`` gives no channels in ``seconds``."""
    lost = 0
    for _ in range(round(seconds / step)):
        bench.now[0] += step
        lost += not bench.source.poll()
    return lost * step


def held(bench, seconds):
    """How many seconds of them a port is open."""
    total = 0
    for _ in range(round(seconds / 0.01)):
        bench.now[0] += 0.01
        bench.source.poll()
        total += len(bench.held)
    return total * 0.01


def paused(watched, pause, before=20):
    """A foreign device on the earlier port; our radio is read for ``before`` s, then sends nothing for ``pause`` s."""
    bench = Bench("COM3", "COM11")
    bench.data = {"COM3": b"something else", "COM11": frame([0] * 16)}
    bench.source.setWatched(watched)
    without_channels(bench, 6)
    assert without_channels(bench, before) == 0
    opened = len(bench.opened)
    bench.data["COM11"] = b""
    without_channels(bench, pause)
    bench.data["COM11"] = frame([0] * 16)
    return without_channels(bench, 20), [name for _at, name in bench.opened[opened:]]


def test_a_short_pause_of_our_radio_never_gives_its_turn_to_another_device():
    """Review of #1008: with the window open the foreign port's 8 s had run out, it was opened first and held for 2 s."""
    for watched in (True, False):
        for pause in (0.2, 0.5, 1.0, 2.0):
            for before in (20, 90):  # 90 s: the whole minute has run out too
                lost, opened = paused(watched, pause, before)
                assert lost < 0.05 and "COM3" not in opened, (watched, pause, before, lost, opened)


def test_short_pauses_in_a_row_cost_no_extra_time():
    """Second review of #1008: the second pause within 2 s of the first waited for the general look (1.45 s more)."""
    for names in (["COM3", "COM11"], ["COM11"]):
        for watched in (True, False):
            for pause, between in ((0.35, 0.15), (0.5, 0.5), (0.4, 1.0)):
                bench = Bench(*names)
                bench.data = {"COM3": b"something else", "COM11": frame([0] * 16)}
                bench.source.setWatched(watched)
                without_channels(bench, 26)
                lost, opened = 0, len(bench.opened)
                for _ in range(4):
                    bench.data["COM11"] = b""
                    without_channels(bench, pause)
                    bench.data["COM11"] = frame([0] * 16)
                    lost += without_channels(bench, between)
                assert lost < 0.05, (names, watched, pause, between, lost)
                assert [name for _at, name in bench.opened[opened:]] == ["COM11"] * 4


def test_a_port_that_does_not_open_after_a_pause_is_not_tried_all_the_time():
    from controller_serial import PortOpenError

    bench = Bench("COM11")
    bench.data["COM11"] = frame([0] * 16)
    without_channels(bench, 10)
    tried = []

    def refuses(name):
        tried.append(name)
        raise PortOpenError("error")

    bench.source._open_port = refuses
    bench.data["COM11"] = b""
    without_channels(bench, 10)
    assert 2 <= len(tried) <= 7, "once at once, then every 2 s"
    assert bench.source.diagnosis() == {"stage": "error", "port": "COM11"}


def test_a_longer_pause_of_our_radio_costs_nothing_extra():
    """Third review of #1008: a pause of 2.3-4.3 s cost up to 9.85 s more (its own port was left alone for 10 s)."""
    for other in (None, b"", b"something else"):
        for watched in (True, False):
            for earlier in (0, 0.4):
                for pause in (0.4, 2.2, 2.5, 3, 4, 6, 15, 75):
                    bench = Bench(*(["COM11"] if other is None else ["COM3", "COM11"]))
                    bench.data = {"COM3": other or b"", "COM11": frame([0] * 16)}
                    bench.source.setWatched(watched)
                    without_channels(bench, 16)
                    for silence in (earlier, pause):
                        bench.data["COM11"] = b""
                        without_channels(bench, silence)
                        bench.data["COM11"] = frame([0] * 16)
                        lost = without_channels(bench, 0.7)
                        assert lost < 0.05, (other, watched, earlier, pause, lost)


def test_the_first_bytes_after_a_pause_are_not_another_device():
    """The radio starts again in the middle of a read (half a frame), or one stray byte comes: its port is not let go."""
    for silence in (2.31, 3, 5, 9.5, 25):
        for first in (frame([0] * 16)[:9], b"\x00"):
            bench = Bench("COM11")
            bench.data["COM11"] = frame([0] * 16)
            without_channels(bench, 10)
            bench.data["COM11"] = b""
            without_channels(bench, silence)
            bench.data["COM11"] = first
            without_channels(bench, 0.01)
            assert bench.source.diagnosis()["stage"] in ("ok", "silent"), (silence, first)
            bench.data["COM11"] = b""
            without_channels(bench, 0.02 if len(first) > 1 else 4)
            bench.data["COM11"] = frame([0] * 16)
            assert without_channels(bench, 20) < 0.05, (silence, first)


OLD, NEW = [frame([1024] * 16) * 30], frame([-1024] * 16)  # ARM up, waited in the port; ARM lowered since


def go_until(bench, what, seconds=80):
    for _ in range(round(seconds / 0.01)):
        if what():
            return
        without_channels(bench, 0.01)
    raise AssertionError("it never happened")


def quiet_radio(watched=False, other=b""):
    """Our radio on COM11 has been quiet for a while; COM3 is open beside it."""
    bench = Bench("COM3", "COM11")
    bench.source.setWatched(watched)
    bench.data = {"COM3": other, "COM11": frame([0] * 16)}
    without_channels(bench, 20)
    bench.data["COM11"] = b""
    go_until(bench, lambda: len(bench.held) == 2)
    return bench


def stand(bench, name, waited, seconds=3):
    """The thread stands; ``waited`` came to ``name`` meanwhile, nothing after it."""
    bench.now[0] += seconds
    bench.data[name] = list(waited)
    assert bench.source.poll() == [], "an old frame is never new"


def only_new_channels(bench, name, after=0.0):
    """The thread stood for 3 s and ``name`` has old frames waiting: none of them is given, the next live one is (it
    comes ``after`` s)."""
    opened = len(bench.opened)
    bench.now[0] += 3
    bench.data[name] = list(OLD)
    for _ in range(5):
        assert bench.source.poll() == [], "an old frame is never new"
        bench.now[0] += 0.01
    assert without_channels(bench, after) >= after - 0.02
    bench.data[name] = NEW
    assert without_channels(bench, 1) < 0.05, "listened to anew after the stall, not left alone"
    assert bench.source.poll()[0]["channels"][0] == 988.0
    assert len(bench.opened) == opened and bench.held == [name]


def test_what_waited_in_a_port_that_gave_no_frame_yet_is_old():
    """Fourth review of #1008: a frame 1.93 s old was new when the thread stood right after the port was opened."""
    for listened in (0.5, 1.99):
        for after in (0, 1.5):
            first = Bench("COM11")
            without_channels(first, listened)
            only_new_channels(first, "COM11", after)

    again = Bench("COM11")
    again.data["COM11"] = frame([0] * 16)
    without_channels(again, 5)
    again.names.clear()
    again.data["COM11"] = [b""]
    without_channels(again, 5)
    again.names.append("COM11")
    go_until(again, lambda: again.held)
    only_new_channels(again, "COM11")


def test_what_waited_in_the_port_beside_a_quiet_radio_is_old():
    """And its two seconds do not run while nobody reads it: it was left alone for 10 s right after the stall."""
    for listened in (0.5, 1.9):
        bench = quiet_radio()
        without_channels(bench, listened)
        only_new_channels(bench, "COM3", 1.0)


def test_half_a_frame_from_before_a_stall_is_never_finished_with_new_bytes():
    old = next(f for f in (frame([1024] * 15 + [v]) for v in range(256)) if f[-1:] == b"U")  # its last byte: a new «U»
    for during in (True, False):  # it came while the thread stood, or just before
        bench = Bench("COM11")
        bench.data["COM11"] = frame([0] * 16)
        without_channels(bench, 5)
        bench.data["COM11"] = [old[:-1]]
        if not during:
            bench.source.poll()
        bench.now[0] += 0.25
        bench.source.poll()
        bench.now[0] += 0.01
        bench.data["COM11"] = [b"U"]
        assert all(d["channels"][0] == 1500.0 for d in bench.source.poll()), during


def test_a_radio_that_stops_after_a_stall_is_called_silent_not_another_device():
    bench = Bench("COM11")
    without_channels(bench, 1)
    bench.now[0] += 3
    bench.data["COM11"] = list(OLD)
    without_channels(bench, 3)
    assert bench.source.diagnosis() == {"stage": "silent", "port": "COM11"}


def test_a_radio_whose_first_frames_came_during_a_stall_is_known_and_never_left_alone():
    """Review of #1016: it paused for more than 2 s after them and was left alone for 10 s, found up to 9.5 s later."""
    for pause in (0.05, 1, 2.5, 5, 9, 15, 40):
        for others in ((), ("COM3",)):
            bench = Bench("COM11")
            without_channels(bench, 0.5)
            bench.names += others  # another device beside it
            stand(bench, "COM11", OLD)
            without_channels(bench, pause)
            assert bench.source.diagnosis()["stage"] == ("no-port" if pause < 2 else "silent"), pause
            assert pause < 3 or bench.source.diagnosis()["port"] == "COM11", "our radio is told, not the other port"
            bench.data["COM11"] = NEW
            assert without_channels(bench, 1) < 0.05, (pause, others)


def test_a_radio_beside_a_quiet_one_whose_first_frames_came_during_a_stall_is_listened_to_longer():
    for pause in (2.5, 5, 9):
        for back in ("COM3", "COM11"):  # the one that is quiet since before may come back too
            bench = quiet_radio()
            stand(bench, "COM3", OLD)
            without_channels(bench, pause)
            bench.data[back] = NEW
            assert without_channels(bench, 1) < 0.05, (pause, back)
    bench = quiet_radio()
    stand(bench, "COM3", OLD)
    without_channels(bench, 10.5)
    assert bench.held == ["COM11"], "but not for ever: a third port gets its turn"


def test_a_radio_beside_whose_port_becomes_the_only_one_is_known_too():
    bench = quiet_radio()
    stand(bench, "COM3", OLD)
    without_channels(bench, 0.5)
    bench.names.remove("COM11")
    bench.data["COM11"] = OSError("gone")
    without_channels(bench, 15)
    bench.data["COM3"] = NEW
    assert without_channels(bench, 1) < 0.05


def test_a_radio_known_from_a_stall_does_not_hide_the_one_on_another_port():
    bench = Bench("COM3", "COM11")
    without_channels(bench, 0.5)
    stand(bench, "COM3", OLD)
    without_channels(bench, 1)
    bench.data["COM11"] = NEW
    assert without_channels(bench, 10) < 4, "tried beside the quiet one"


def test_a_radio_known_from_a_stall_takes_over_from_one_whose_port_is_busy():
    bench = Bench("COM11")
    bench.data["COM11"] = frame([0] * 16)
    without_channels(bench, 5)
    usual = bench.source._open_port

    def taken(name):
        if name == "COM11":
            raise controller_serial.PortOpenError("busy")
        return usual(name)

    bench.source._open_port = taken
    bench.names.append("COM3")
    bench.data["COM11"] = b""
    go_until(bench, lambda: bench.held == ["COM3"])
    stand(bench, "COM3", OLD)
    without_channels(bench, 15)
    bench.data["COM3"] = NEW
    assert without_channels(bench, 1) < 0.05


def test_a_foreign_device_is_still_let_go_after_a_stall():
    for waited in ([b"something else"], [b""]):
        bench = Bench("COM11")
        without_channels(bench, 0.5)
        stand(bench, "COM11", waited, 1)
        without_channels(bench, 0.6)
        assert bench.held == [], waited


def test_the_first_frame_after_a_stall_is_read_also_when_nothing_waited():
    whole = frame([-1024] * 16)
    for parts in ([whole], [whole[:9], whole[9:]]):
        bench = Bench("COM11")
        without_channels(bench, 0.5)
        stand(bench, "COM11", [], 1)
        for part in parts:
            bench.now[0] += 0.01
            bench.data["COM11"] = [part]
            found = bench.source.poll()
        assert found and found[0]["channels"][0] == 988.0, len(parts)


def test_what_came_after_the_opening_emptied_a_port_is_old_when_the_thread_stood_then():
    """Second review of #1016: the thread stands at the END of the opening, the script stops after ARM up."""
    for gone in (False, True):  # the quiet radio leaves the list at that look: the new port is the one read at once
        bench = Bench("COM11")
        bench.data["COM11"] = frame([0] * 16)
        without_channels(bench, 5)
        usual = bench.source._open_port

        def late(name, bench=bench, usual=usual):
            port = usual(name)
            if name == "COM3":
                bench.now[0] += 2
                bench.data[name] = list(OLD)
            return port

        bench.source._open_port = late
        bench.names[:] = ["COM3"] if gone else ["COM3", "COM11"]
        bench.data["COM11"] = b""
        go_until(bench, lambda bench=bench: "COM3" in bench.held)
        assert without_channels(bench, 1) > 0.98, ("ARM up is never shown", gone)
        bench.data["COM3"] = NEW
        assert without_channels(bench, 1) < 0.05


def test_other_data_during_a_stall_on_the_port_beside_is_another_device():
    bench = quiet_radio()
    stand(bench, "COM3", [b"something else"])
    without_channels(bench, 0.05)
    assert bench.held == ["COM11"]
    opened = len(bench.opened)
    without_channels(bench, 30)
    assert "COM3" not in {name for _at, name in bench.opened[opened:]}, "a minute alone, a silent port only 10 s"


def test_the_port_beside_goes_on_when_the_quiet_radio_is_unplugged():
    bench = quiet_radio()
    without_channels(bench, 0.5)
    bench.names.remove("COM11")
    bench.data["COM11"] = OSError("gone")  # found out at the first look after the stall
    only_new_channels(bench, "COM3")


def test_a_foreign_port_gets_no_more_time_when_the_thread_stands_again_and_again():
    bench = Bench("COM3", "COM11")
    bench.data = {"COM3": b"something else", "COM11": b"other"}
    for _ in range(12):
        without_channels(bench, 1)
        bench.now[0] += 0.5
    assert {name for _at, name in bench.opened} == {"COM3", "COM11"}


def test_only_one_port_stays_open_when_a_radio_is_read():
    for name, left in (("COM3", "COM11"), ("COM11", "COM3")):
        bench = quiet_radio()
        bench.data[name] = frame([0] * 16)
        without_channels(bench, 0.05)
        assert bench.source.poll() and bench.held == [name], f"{left} is closed"


def test_a_radio_gone_from_the_list_is_forgotten_although_its_port_never_failed():
    bench = Bench("COM11")
    bench.data["COM11"] = frame([0] * 16)
    without_channels(bench, 10)
    bench.data["COM11"] = b""
    without_channels(bench, 10.4)  # its port was opened anew a moment ago
    bench.names.clear()
    go_until(bench, lambda: not bench.held or bench.source.diagnosis()["port"] != "COM11")
    assert bench.held == [], "its port is closed at once"
    assert stages(bench, 1.5) == [("no-port", "")], "the port that is gone is not named again"
    bench.names.append("COM11")  # another device took the name
    assert held(bench, 60) < 14


def test_a_port_that_sent_other_data_is_a_port_like_any_other_when_it_goes_quiet():
    bench = Bench("COM11")
    bench.data["COM11"] = frame([0] * 16)
    without_channels(bench, 10)
    bench.data["COM11"] = b""
    without_channels(bench, 5)
    bench.data["COM11"] = b"something else"
    without_channels(bench, 5)
    bench.data["COM11"] = b""
    without_channels(bench, 60)
    assert held(bench, 60) < 14


def test_a_port_that_sent_other_data_and_is_silent_now_gets_its_two_seconds():
    """The pilot has just chosen LUA: the script may start in a second."""
    bench = Bench("COM7")
    bench.data["COM7"] = b"> "
    bench.source.setWatched(True)
    without_channels(bench, 3)
    bench.data["COM7"] = b""
    go_until(bench, lambda: bench.held)
    without_channels(bench, 1.5)
    bench.data["COM7"] = frame([0] * 16)
    assert without_channels(bench, 5) < 0.05


def test_only_the_radio_itself_keeps_its_port_while_quiet():
    """Unplugged, or sending other data (a flight controller took its port's name): a port like any other again."""
    for watched in (True, False):
        for change in ("unplugged", "at once", "other data"):
            bench = Bench("COM11")
            bench.source.setWatched(watched)
            bench.data["COM11"] = frame([0] * 16)
            without_channels(bench, 10)
            bench.data["COM11"] = b""
            opened = len(bench.opened)
            without_channels(bench, 100)
            assert (
                8 <= len(bench.opened) - opened <= 11
            ), "its USB line may have died; a gamepad is read by the same thread: no opening all the time"
            assert bench.held == ["COM11"], "its script may start again at any moment"
            if change == "unplugged":
                bench.names.clear()
                bench.data["COM11"] = OSError("gone")
                bench.source.poll()
                without_channels(bench, 5)
                bench.names.append("COM11")
            elif change == "at once":  # another device, before the next look at the list
                bench.data["COM11"] = OSError("gone")
                bench.source.poll()
            bench.data["COM11"] = b"something else" if change == "other data" else b""
            without_channels(bench, 5)
            assert held(bench, 60) < 13, (watched, change)


def test_old_bytes_of_a_quiet_radio_are_not_new_channels():
    """The port is open while the radio is quiet: what waited there while this thread stood still is old (ARM since lowered)."""
    bench = Bench("COM11")
    bench.data["COM11"] = frame([0] * 16)
    without_channels(bench, 10)
    bench.data["COM11"] = b""
    without_channels(bench, 1)
    bench.now[0] += 0.9
    bench.data["COM11"] = frame([1024] * 16)
    assert bench.source.poll() == []
    bench.now[0] += 0.03
    bench.data["COM11"] = frame([-1024] * 16)
    assert bench.source.poll()[0]["channels"][0] == 988.0


def test_our_own_port_is_opened_before_a_foreign_one_after_a_usb_failure():
    """The first device's pause has run out too: opened first, it held our radio's turn for 2 s."""
    for watched in (True, False):
        bench = Bench("COM3", "COM11")
        bench.data = {"COM3": b"something else", "COM11": frame([0] * 16)}
        bench.source.setWatched(watched)
        without_channels(bench, 90)
        opened = len(bench.opened)
        bench.data["COM11"] = OSError("the USB line failed")
        assert without_channels(bench, 5) < 0.05, watched
        assert [name for _at, name in bench.opened[opened:]] == ["COM11"], watched


def test_a_foreign_port_is_held_only_briefly_when_it_is_looked_at_again():
    """Third review of #1008: an open window held a flight controller's port for 20 % of the time."""
    bench = Bench("COM3")
    bench.data["COM3"] = b"something else"
    bench.source.setWatched(True)
    without_channels(bench, 10)
    assert held(bench, 100) < 8
    bench.data["COM3"] = frame([0] * 16)
    assert without_channels(bench, 20) < 8.1, "a radio set to LUA meanwhile is found as soon as before"


def stages(bench, seconds):
    """Every change of what the pilot is told, for ``seconds``."""
    told = []
    for _ in range(round(seconds / 0.05)):
        bench.now[0] += 0.05
        bench.source.poll()
        diag = bench.source.diagnosis()
        if not told or told[-1] != (diag["stage"], diag["port"]):
            told.append((diag["stage"], diag["port"]))
    return told


def test_what_the_pilot_is_told_stays_the_same_and_never_names_a_port_that_is_gone():
    """Second review of #1008: with the window open it changed every few seconds; an unplugged port was named for a minute."""
    for watched in (True, False):
        for names in (["COM3", "COM11"], ["COM11", "COM3"]):
            bench = Bench(*names)
            bench.data = {"COM3": b"something else", "COM11": b""}
            bench.source.setWatched(watched)
            stages(bench, 6)
            assert stages(bench, 130) == [("silent", "COM11")], (watched, names)
            bench.names.remove("COM11")
            stages(bench, 4.5)
            assert stages(bench, 130) == [("foreign", "COM3")], (watched, names)
            bench.names.clear()
            stages(bench, 4.5)
            assert stages(bench, 10) == [("no-port", "")]


def test_the_radio_read_until_now_is_not_named_when_it_is_gone():
    for watched in (True, False):
        bench = Bench("COM3", "COM11")
        bench.data = {"COM3": b"something else", "COM11": frame([0] * 16)}
        bench.source.setWatched(watched)
        without_channels(bench, 20)
        bench.data["COM11"] = b""
        bench.names.remove("COM11")
        stages(bench, 4.5)
        assert stages(bench, 100) == [("foreign", "COM3")]


def test_the_radio_plugged_into_another_port_is_found_soon():
    for watched in (True, False):
        for gone in (True, False):  # False: another device still stands on the old port, silent
            bench = Bench("COM3", "COM11")
            bench.data = {"COM3": b"something else", "COM11": frame([0] * 16)}
            bench.source.setWatched(watched)
            without_channels(bench, 90)
            bench.data["COM11"] = b""
            if gone:
                bench.names.remove("COM11")
            without_channels(bench, 1)
            bench.names.append("COM20")
            bench.data["COM20"] = frame([7] * 16)
            assert without_channels(bench, 20) < 5, (watched, gone)
            assert bench.source.diagnosis()["port"] == "COM20"


def test_the_open_window_reaches_the_reader_through_the_whole_source():
    class Joystick:
        def poll(self):
            return []

    bench = Bench("COM7")
    source = ThreadedSource(CombinedSource(bench.source, Joystick()), clock=lambda: bench.now[0], threaded=False)
    bench.data["COM7"] = b"> "
    source.setWatched(True)
    for seconds, count in ((14, 2), (0, 2)):
        _pump(source, bench.now, seconds)
        assert len(bench.opened) == count
    source.setWatched(False)
    _pump(source, bench.now, 40)
    assert len(bench.opened) == 2
