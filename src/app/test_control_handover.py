"""One pilot among the group's stations (owner 2026-12-11, «А»): handover, takeover after silence, none while the pilot
is alive. The real agent (Linux, compiled here) and two real station objects around an agent stand-in."""

import os
import re
import select
import shlex
import socket
import struct
import subprocess
import time
import urllib.parse
from pathlib import Path

import pytest

import camera_agent as ca
import fc_switches
import firmware_pin
import who_flies
from test_camera_agent import Fc, Obj, Shell, Vault, status_bytes, wait_until
from udp_ports import ANSWER_S, assert_silent, free_udp_port, wait_listening

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "agent" / "uhagent.c"
PILOT_KEY, READER_KEY, STRANGER_KEY = bytes(range(16)), bytes(range(16, 32)), bytes(range(32, 48))
PILOT_ID, READER_ID = "aaaa0000aaaa0000", "bbbb0000bbbb0000"


# --- the packets ---------------------------------------------------------------------------------------------------
def test_offer_and_claim_packets_are_tagged_and_carry_only_an_id():
    offer = ca.build_offer(7, "BBBB0000bbbb0000", PILOT_KEY)
    assert offer[3] == ca.OFFER_KIND and offer[8] == 8 and offer[9:25] == b"bbbb0000bbbb0000"
    assert offer[-16:] == ca.mac(PILOT_KEY, offer[:-16])
    assert ca.build_offer(8, "", PILOT_KEY)[8] == 0, "an empty offer takes it back"
    take = ca.build_claim(9, ca.TAKE_KIND, READER_KEY)
    assert take[3] == ca.TAKE_KIND and take[8] == 0 and take[-16:] == ca.mac(READER_KEY, take[:-16])
    with pytest.raises(ValueError):
        ca.build_claim(1, 1, READER_KEY)
    for hold, values in ((3000, (3000, 0)), (600000, (10000, 6000)), (0, (0, 0))):
        accept = ca.build_claim(9, ca.ACCEPT_KIND, READER_KEY, hold)
        assert accept[8] == 2 and struct.unpack("<2H", accept[9:13]) == values, "the new pilot's own hold goes with it"
        assert accept[13:] == ca.mac(READER_KEY, accept[:13])


def test_the_agents_station_lines_are_read():
    name = urllib.parse.quote("ПК А" + ca.NAME_SEP + "Іван")
    text = (
        "venc0_bitrate_kbps 3000\n"
        f"uh_pilot {PILOT_ID} 120 {name}\n"
        f"uh_reader {READER_ID} 300 {urllib.parse.quote('ПК Б')}\n"
        f"uh_offer {READER_ID} 9000\nuh_changes 2\n"
    )
    slots = ca.parse_slots(text)
    assert slots["pilot"] == {"id": PILOT_ID, "silentMs": 120, "station": "ПК А", "pilot": "Іван"}
    assert slots["readers"] == [{"id": READER_ID, "silentMs": 300, "station": "ПК Б", "pilot": ""}]
    assert slots["offer"] == {"to": READER_ID, "leftMs": 9000} and slots["changes"] == 2
    assert slots["steerMs"] is None, "an agent before 2.1.54 does not say when the pilot steered last"
    assert ca.parse_slots(text + "uh_steer 10500\n")["steerMs"] == 10500
    assert ca.parse_slots("venc0_bitrate_kbps 3000\n") == {}, "an older agent: nothing"


def test_the_shell_commands_quote_what_a_station_is_called():
    command = ca.join_command(READER_ID, READER_KEY, "ПК 'Б'; rm -rf /")
    assert command.startswith(f"[ -d {ca.KEYS_DIR} ] || exit 3; umask 077;")
    assert "rm -rf /'" not in command.split("printf %s ", 1)[1].split(" > ")[0][-12:], "the name stays inside quotes"
    text = shlex.split(command.split("printf %s ", 1)[1].split(" > ", 1)[0])[0]
    assert text == f"id={READER_ID}\nkey={READER_KEY.hex()}\nname=ПК 'Б'; rm -rf /\n"
    owner = ca.owner_command(READER_ID, "ПК Б" + ca.NAME_SEP + "Іван", "ab12")
    assert "owner_name=ПК Б\n" in shlex.split(owner.split("printf %s ", 1)[1].split(" >> ", 1)[0])[0]


def test_the_config_names_the_first_pilot():
    conf = ca.config_text(None, PILOT_KEY, "stop", [], owner_id=PILOT_ID, name="ПК А\nx=1")
    assert f"id={PILOT_ID}\n" in conf and "name=ПК Аx=1\n" in conf, "one line, nothing injected"
    assert "id=" not in ca.config_text(None, PILOT_KEY, "stop", [])


# --- the real agent (a Linux program) -------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def agent_binary(tmp_path_factory, agent_cc):
    cc = agent_cc  # conftest: the agent is a Linux program, a skip is named loudly
    out = tmp_path_factory.mktemp("agent") / "uhagent"
    subprocess.run([cc, "-Wall", "-Werror", "-O2", "-pthread", "-o", str(out), str(SOURCE)], check=True)
    return out


_free_port = free_udp_port


class Real:
    """The agent started by the pilot station, its socket, and the stations' numbers."""

    def __init__(
        self, tmp_path, binary, takeover_ms=1000, failsafe="stop", hold_ms=3000, switchable=False, control=True
    ):
        self.keys = tmp_path / "keys"
        self.uart = uart = tmp_path / "uart"
        uart.write_bytes(b"")
        port = _free_port()
        link = {"port": str(uart), "baud": 115200, "protocol": "MSP"}
        conf = ca.config_text(
            link,
            PILOT_KEY,
            failsafe,
            [],
            control=control and not switchable,
            switchable=switchable,
            hold_ms=hold_ms,
            owner_id=PILOT_ID,
            name="ПК А" + ca.NAME_SEP + "Іван",
        )
        conf = conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}") + f"keys={self.keys}\ntakeover_ms={takeover_ms}\n"
        (tmp_path / "conf").write_text(conf, encoding="utf-8")
        self.proc = subprocess.Popen([str(binary), str(tmp_path / "conf")])
        self.addr = ("127.0.0.1", port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(ANSWER_S)
        self.seq = {PILOT_KEY: 0, READER_KEY: 0, STRANGER_KEY: 0}
        wait_listening(port, self.proc)
        time.sleep(0.3)

    def next(self, key):
        self.seq[key] += 1
        return self.seq[key]

    def add_reader(self, key=READER_KEY, ident=READER_ID, name="ПК Б"):
        # Whole at once, as the station does it (join_command): an agent that looks between «made» and «written» would read
        # half a key and delete it.
        half = self.keys / f"{ident}.tmp"
        half.write_text(f"id={ident}\nkey={key.hex()}\nname={name}\n", encoding="utf-8")
        os.replace(half, self.keys / ident)
        deadline = time.monotonic() + ANSWER_S  # it looks once a second
        while (self.keys / ident).exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert self.proc.poll() is None, f"the agent ended by itself with {self.proc.returncode}"
        assert not (self.keys / ident).exists(), "the agent reads a station's key and deletes it"

    def status(self, key, control=False, hold_ms=None):
        self.sock.sendto(ca.build_status_request(self.next(key), 0, key, control=control, hold_ms=hold_ms), self.addr)
        end = time.monotonic() + ANSWER_S
        while (st := ca.parse_status(self.sock.recv(4096), key)) is None:
            assert time.monotonic() < end, "no answer signed with this key"  # another key's late answer is not it
        return st

    def frame(self, key):
        self.sock.sendto(ca.build_frame(self.next(key), [1500] * 8, key), self.addr)

    def take(self, key, hold=None):
        """«Забрати керування»: the channels go first, as the station does it."""
        self.frame(key)
        self.send(ca.build_claim(self.next(key), ca.TAKE_KIND, key, hold))

    def send(self, packet):
        self.sock.sendto(packet, self.addr)

    def close(self):
        self.proc.kill()
        self.proc.wait(10)  # its port is free only now: the next agent on it ended with «Address already in use»


def test_the_real_agent_hands_the_drone_over_only_when_the_reader_accepts(tmp_path, agent_binary):
    agent = Real(tmp_path, agent_binary)
    try:
        st = agent.status(PILOT_KEY)
        assert st["slots"]["pilot"] == {
            "id": PILOT_ID,
            "silentMs": st["slots"]["pilot"]["silentMs"],
            "station": "ПК А",
            "pilot": "Іван",
        }
        agent.send(ca.build_status_request(1, 0, READER_KEY))
        assert_silent(agent.sock)  # no key of the reader's yet: nothing answers it
        agent.add_reader()
        st = agent.status(READER_KEY)
        assert st is not None and st["slots"]["pilot"]["id"] == PILOT_ID, "a reader reads the state with its own key"
        agent.frame(PILOT_KEY)
        frames = agent.status(PILOT_KEY)["frames"]
        for _ in range(5):
            agent.frame(READER_KEY)
        agent.take(READER_KEY)
        st = agent.status(PILOT_KEY)
        assert st["frames"] == frames, "a reader's channels are never taken"
        assert st["slots"]["pilot"]["id"] == PILOT_ID, "no takeover while the pilot steers"
        assert [r["id"] for r in st["slots"]["readers"]] == [READER_ID] and st["slots"]["readers"][0][
            "station"
        ] == "ПК Б"
        # A reader cannot offer, a stranger's key is no key at all.
        agent.send(ca.build_offer(agent.next(READER_KEY), READER_ID, READER_KEY))
        agent.send(ca.build_claim(agent.next(STRANGER_KEY), ca.ACCEPT_KIND, STRANGER_KEY))
        assert agent.status(PILOT_KEY)["slots"]["offer"] is None
        # Accepting with no offer does nothing; the pilot offers; the reader accepts.
        agent.send(ca.build_claim(agent.next(READER_KEY), ca.ACCEPT_KIND, READER_KEY))
        assert agent.status(PILOT_KEY)["slots"]["pilot"]["id"] == PILOT_ID
        agent.send(ca.build_offer(agent.next(PILOT_KEY), READER_ID, PILOT_KEY))
        st = agent.status(READER_KEY)
        assert st["slots"]["offer"]["to"] == READER_ID and 14000 < st["slots"]["offer"]["leftMs"] <= 15000
        agent.frame(READER_KEY)  # the new pilot's channels already go out
        agent.send(ca.build_claim(agent.next(READER_KEY), ca.ACCEPT_KIND, READER_KEY))
        agent.frame(READER_KEY)
        st = agent.status(READER_KEY)
        assert st["slots"]["pilot"]["id"] == READER_ID and st["slots"]["changes"] == 1 and st["slots"]["offer"] is None
        assert st["frames"] == frames + 1, "taken from the first frame after the accept: no gap"
        assert st["state"] == "active"
        agent.frame(PILOT_KEY)
        assert agent.status(PILOT_KEY)["frames"] == frames + 1, "the old pilot's channels are no longer taken"
    finally:
        agent.close()


@pytest.mark.parametrize("switchable", (False, True))
def test_the_real_agent_gives_away_a_drone_nobody_steers(tmp_path, agent_binary, switchable):
    """Audit 2026-12-31, M2: the pilot station is on the line (its status requests come) but sends no channels; with the
    controls off (switchable) its channels are dropped and count for nothing. The time is the silence's one (20 s in
    flight, owner 2026-12-31), and who takes it needs a radio that gives channels."""
    agent = Real(tmp_path, agent_binary, takeover_ms=1500, switchable=switchable)
    try:
        agent.add_reader()
        for _ in range(9):  # steered for longer than the takeover time: refused
            agent.status(PILOT_KEY, control=True)
            agent.frame(PILOT_KEY)
            time.sleep(0.2)
        agent.take(READER_KEY)
        st = agent.status(READER_KEY)
        assert st["slots"]["pilot"]["id"] == PILOT_ID and st["slots"]["steerMs"] < 1500

        def idle(until_ms):
            while True:
                agent.status(PILOT_KEY)
                if switchable:
                    agent.frame(PILOT_KEY)
                st = agent.status(READER_KEY)["slots"]
                if st["steerMs"] >= until_ms:
                    return st
                time.sleep(0.2)

        agent.status(PILOT_KEY, control=True)
        agent.frame(PILOT_KEY)
        assert idle(700)["steerMs"] < 1400
        agent.take(READER_KEY)
        assert agent.status(READER_KEY)["slots"]["pilot"]["id"] == PILOT_ID, "not yet its time: refused"
        assert idle(1700)["pilot"]["silentMs"] < 1000
        agent.take(READER_KEY)
        st = agent.status(READER_KEY)
        assert (
            st["slots"]["pilot"]["id"] == READER_ID and st["slots"]["steerMs"] < 1000
        ), "counted anew for the new pilot"
        agent.take(PILOT_KEY)
        assert agent.status(PILOT_KEY)["slots"]["pilot"]["id"] == READER_ID, "not taken straight back"
    finally:
        agent.close()


@pytest.mark.parametrize("control", (True, False))
def test_the_real_agent_keeps_a_pilot_that_never_steered_through_it(tmp_path, agent_binary, control):
    """A radio of its own (no channels ever came), and the status-only agent the image starts (control=0: channels do
    nothing there, and with a new pilot nobody could give it the controls): only the station's whole silence counts."""
    agent = Real(tmp_path, agent_binary, takeover_ms=1500, control=control)
    try:
        agent.add_reader()
        for i in range(12):
            agent.status(PILOT_KEY)
            if not control and i < 2:
                agent.frame(PILOT_KEY)
            time.sleep(0.2)
        agent.take(READER_KEY)
        slots = agent.status(READER_KEY)["slots"]
        assert slots["pilot"]["id"] == PILOT_ID and slots["steerMs"] is None
        time.sleep(1.8)
        agent.take(READER_KEY)
        assert agent.status(READER_KEY)["slots"]["pilot"]["id"] == READER_ID
    finally:
        agent.close()


def opened(agent, key):
    agent.send(ca.build_claim(agent.next(key), ca.OPEN_KIND, key))
    return agent.status(key)["slots"]["pilot"]["id"]


def at_home(agent, key, home=True):
    agent.send(ca.build_status_request(agent.next(key), 0, key, pause_video=home))
    agent.sock.recv(4096)


def no_controller(tmp_path, binary, **kw):
    """The agent of a camera with no flight controller at all: nothing there can be armed."""
    agent = Real(tmp_path, binary, **kw)
    agent.close()
    conf = tmp_path / "conf"
    text = conf.read_text(encoding="utf-8")
    conf.write_text("\n".join(x for x in text.split("\n") if not x.startswith("port=")), encoding="utf-8")
    agent.proc = subprocess.Popen([str(binary), str(conf)])
    wait_listening(agent.addr[1], agent.proc)
    time.sleep(0.3)
    return agent


def test_the_real_agent_gives_the_drone_to_who_opened_the_flight(tmp_path, agent_binary):
    """Owner 2026-12-31: «пілот — той, хто відкрив політ». The pilot's station sits on its home screen."""
    agent = no_controller(tmp_path, agent_binary, switchable=True, takeover_ms=20000)
    try:
        agent.add_reader()
        at_home(agent, PILOT_KEY, home=False)
        assert opened(agent, READER_KEY) == PILOT_ID, "its flight is open: nobody takes it by opening one too"
        at_home(agent, PILOT_KEY)
        assert opened(agent, READER_KEY) == READER_ID, "no radio needed: it only looks and gets the video"
        assert opened(agent, PILOT_KEY) == READER_ID, "the first one wins"
        slots = agent.status(READER_KEY)["slots"]
        assert slots["changes"] == 1 and slots["steerMs"] is None, "it has not steered yet"
    finally:
        agent.close()


@pytest.mark.parametrize("boot", (True, False))
def test_the_real_agent_names_a_pilot_only_when_it_knows_one(tmp_path, agent_binary, boot):
    """Second review of 1070: a camera restarted in flight starts the agent of its image, whose config names who prepared
    the camera. That name kept the flying station's own video address away, for 20 s or as long as the other one talked."""
    note = tmp_path / "note"
    port = _free_port()
    conf = ca.config_text(
        {"port": "", "baud": 115200, "protocol": "MSP"}, PILOT_KEY, "stop", [], control=False, owner_id=PILOT_ID
    )
    conf = conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}") + f"keys={tmp_path / 'keys'}\narmed={note}\n"
    (tmp_path / "conf").write_text(conf + ("take=1\n" if boot else ""), encoding="utf-8")
    proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def named():
        return re.search(r"^pilot=(.*)$", note.read_text(encoding="utf-8"), re.M)[1]

    try:
        wait_listening(port, proc)
        assert wait_until(note.exists, 5)
        assert named() == "", "a start alone is no word of that station's"
        for seq in range(1, 16):
            sock.sendto(ca.build_status_request(seq, 0, PILOT_KEY), ("127.0.0.1", port))
            time.sleep(0.2)
        assert named() == ("" if boot else PILOT_ID)
    finally:
        sock.close()
        proc.kill()
        proc.wait(10)


class ImageAgent:
    """The agent the image starts at boot (take=1) in front of a pretended Waybeam: where the video goes and what was set."""

    FLYING = "udp://192.0.2.50:5600"
    HERE = "udp://127.0.0.1:5600"

    def __init__(self, tmp_path, binary, extra=""):
        import http.server
        import json
        import threading

        rig = self
        self.server, self.sets, self.seq = self.FLYING, [], 0

        class Waybeam(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - the http.server name
                path, _, query = self.path.partition("?")
                body = {"ok": True}
                if path == "/api/v1/set":
                    rig.sets.append(query)
                    rig.server = dict(urllib.parse.parse_qsl(query)).get("outgoing.server", rig.server)
                elif path == "/api/v1/get":
                    body = {"ok": True, "data": {"field": query, "value": rig.server}}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(body, separators=(",", ":")).encode())

            def log_message(self, *a):
                pass

        self.http = http.server.HTTPServer(("127.0.0.1", 0), Waybeam)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        port, where = _free_port(), f"127.0.0.1:{self.http.server_address[1]}"
        self.note, self.keys, self.addr = tmp_path / "note", tmp_path / "keys", ("127.0.0.1", port)
        conf = ca.config_text(None, PILOT_KEY, "stop", [], control=False, owner_id=PILOT_ID)
        conf = conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}")
        conf += f"keys={self.keys}\narmed={self.note}\nencoder={where}\nmetrics={where}\ntake=1\n{extra}"
        (tmp_path / "conf").write_text(conf, encoding="utf-8")
        self.proc = subprocess.Popen([str(binary), str(tmp_path / "conf")])
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        wait_listening(port, self.proc)

    def ask(self, seconds, key=PILOT_KEY, until=lambda: False, **kw):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            self.seq += 1
            self.sock.sendto(ca.build_status_request(self.seq, 0, key, hold_ms=1000, follow_port=5600, **kw), self.addr)
            time.sleep(0.2)
        return until()

    def named(self):
        return re.search(r"^pilot=(.*)$", self.note.read_text(encoding="utf-8"), re.M)[1]

    def close(self):
        self.sock.close()
        self.proc.kill()
        self.proc.wait(10)
        self.http.shutdown()


@pytest.mark.parametrize("how", ("prepared", "opened"))
def test_the_images_own_agent_keeps_the_video_of_a_station_whose_flight_is_open(tmp_path, agent_binary, how):
    """Third review of 1070: a flight without the controls through the agent (the drone's own receiver) stays on it."""
    agent = ImageAgent(tmp_path, agent_binary)
    try:
        key, ident = (PILOT_KEY, PILOT_ID) if how == "prepared" else (READER_KEY, READER_ID)
        if how == "opened":
            half = agent.keys / "x.tmp"
            assert wait_until(agent.keys.exists, 5)
            half.write_text(f"id={ident}\nkey={key.hex()}\nname=B\n", encoding="utf-8")
            os.replace(half, agent.keys / ident)
            assert wait_until(lambda: not (agent.keys / ident).exists(), 5)
            agent.ask(0.5, pause_video=True)
            agent.seq += 1
            agent.sock.sendto(ca.build_claim(agent.seq, ca.OPEN_KIND, key), agent.addr)
        assert agent.ask(6, key, lambda: agent.server == agent.HERE and agent.named() == ident, flight=True)
        if how == "opened":  # it joins anew: the pilot's key stays, its numbers go on (CameraAgent._former_ask)
            half.write_text(f"id={ident}\nkey={'5a' * 16}\nname=B\n", encoding="utf-8")
            os.replace(half, agent.keys / ident)
            assert wait_until(lambda: not (agent.keys / ident).exists(), 5)
            agent.sock.settimeout(0.05)

            def answered(key):
                agent.ask(0.5, key)
                got = []
                try:
                    while True:
                        got.append(agent.sock.recv(4096))
                except OSError:
                    return any(ca.parse_status(data, key) for data in got)

            assert not answered(bytes.fromhex("5a" * 16)) and answered(key)
        agent.server = "udp://192.0.2.9:5600"  # another station wrote its own address
        assert agent.ask(6, key, lambda: agent.server == agent.HERE, flight=True), "put back"
    finally:
        agent.close()


def test_the_images_own_agent_leaves_the_flying_stations_video_alone(tmp_path, agent_binary):
    """Third review of 1070: who prepared the camera sits at home and the camera restarts in somebody's flight."""
    agent = ImageAgent(tmp_path, agent_binary, "boot_quiet_ms=5000\n")
    try:
        agent.ask(3.5, pause_video=True)
        assert agent.sets == [] and agent.server == agent.FLYING and agent.named() == ""
        assert agent.ask(
            10, until=lambda: any("enabled=false" in x for x in agent.sets), pause_video=True
        ), "nobody came to fly: the home screen's pause works as ever"
    finally:
        agent.close()


def test_the_real_agent_keeps_a_drone_that_may_be_armed_whoever_opens(tmp_path, agent_binary):
    agent = Real(tmp_path, agent_binary, switchable=True)  # a controller that says nothing: armed is not known
    try:
        agent.add_reader()
        at_home(agent, PILOT_KEY)
        assert opened(agent, READER_KEY) == PILOT_ID
    finally:
        agent.close()


@pytest.mark.parametrize("armed", (False, True))
@pytest.mark.parametrize("closed", (False, True))
def test_the_real_agent_gives_a_disarmed_drone_to_who_opened_and_asked(tmp_path, agent_binary, armed, closed):
    """A real MSP controller answers questions only. The pilot's station sits at home, or was closed straight from its
    flight screen (it never said «home screen»: its whole silence counts)."""
    import termios
    import threading

    from test_camera_agent import open_pty

    master, slave, path = open_pty(termios.B115200)
    agent = Real(tmp_path, agent_binary, switchable=True, takeover_ms=3000)
    stop = threading.Event()

    def controller():
        while not stop.is_set():
            if not select.select([master], [], [], 0.05)[0]:
                continue
            if b"$M<\x00\x65" in os.read(
                master, 512
            ):  # MSP_STATUS: cycle, i2c, sensors, mode flags (bit 0 = ARM), profile
                body = bytes([11, 101]) + bytes(6) + bytes([int(armed), 0, 0, 0]) + bytes(1)
                total = 0
                for c in body:
                    total ^= c
                os.write(master, b"$M>" + body + bytes([total]))

    thread = threading.Thread(target=controller, daemon=True)
    try:
        agent.close()
        conf = (tmp_path / "conf").read_text(encoding="utf-8").replace(f"port={tmp_path / 'uart'}", f"port={path}")
        (tmp_path / "conf").write_text(conf, encoding="utf-8")
        agent.proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
        wait_listening(agent.addr[1], agent.proc)
        thread.start()
        time.sleep(0.3)
        agent.add_reader()
        reader = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        def flight(seconds, asks):
            """The reader's flight is open for so long, with or without its questions: who is the pilot then."""
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if not closed:
                    at_home(agent, PILOT_KEY)
                reader.sendto(ca.build_status_request(agent.next(READER_KEY), 0, READER_KEY, fc_data=True), agent.addr)
                if asks:
                    reader.sendto(ca.build_msp_ask(agent.next(READER_KEY), [101], READER_KEY), agent.addr)
                time.sleep(0.1)
                reader.sendto(ca.build_claim(agent.next(READER_KEY), ca.OPEN_KIND, READER_KEY), agent.addr)
                time.sleep(0.1)
            return agent.status(READER_KEY)["slots"]["pilot"]["id"]

        agent.status(PILOT_KEY)
        if closed:
            assert flight(1.0, True) == PILOT_ID, "just silent: not yet"
            time.sleep(3.3)  # the «disarmed» read in that second is old now (3 s)
        assert flight(4.0, False) == PILOT_ID, "nobody asks: the drone may be armed"
        assert flight(4.0, True) == (PILOT_ID if armed else READER_ID)
    finally:
        stop.set()
        if thread.is_alive():
            thread.join(2)
        agent.close()
        os.close(master)
        os.close(slave)


def test_the_real_agent_keeps_a_silent_pilot_with_no_controller_wired(tmp_path, agent_binary):
    """No flight controller at the camera: such a drone may be flying with a radio of its own while its pilot's station is
    cut off for a while. Opening a flight does not take it, only a person's own press does."""
    agent = no_controller(tmp_path, agent_binary, switchable=True, takeover_ms=1000)
    try:
        agent.add_reader()
        at_home(agent, PILOT_KEY, home=False)
        time.sleep(1.5)
        assert opened(agent, READER_KEY) == PILOT_ID
    finally:
        agent.close()


def test_the_real_agent_gives_no_drone_to_a_station_without_a_radio(tmp_path, agent_binary):
    agent = Real(tmp_path, agent_binary, takeover_ms=1000)
    try:
        agent.add_reader()
        agent.frame(PILOT_KEY)
        time.sleep(1.3)
        claim = lambda: agent.send(ca.build_claim(agent.next(READER_KEY), ca.TAKE_KIND, READER_KEY))  # noqa: E731
        claim()
        assert agent.status(READER_KEY)["slots"]["pilot"]["id"] == PILOT_ID
        agent.frame(READER_KEY)
        time.sleep(1.2)  # unplugged between the press and the answer
        claim()
        assert agent.status(READER_KEY)["slots"]["pilot"]["id"] == PILOT_ID
        agent.take(READER_KEY)
        assert agent.status(READER_KEY)["slots"]["pilot"]["id"] == READER_ID
    finally:
        agent.close()


def test_the_real_agents_answer_has_room_for_the_new_line(tmp_path, agent_binary):
    """A full group with long names: what a station acts on is there, only the readers' list may be cut."""
    agent = Real(tmp_path, agent_binary)
    try:
        agent.frame(PILOT_KEY)
        for i in range(7):
            agent.add_reader(bytes([0x40 + i]) * 16, f"{i + 1:016x}", "Дуже довга назва станції")
        slots = agent.status(PILOT_KEY)["slots"]
        assert slots["steerMs"] is not None and slots["pilot"]["id"] == PILOT_ID and slots["readers"]
    finally:
        agent.close()


def test_the_real_agent_keeps_the_drone_of_a_pilot_whose_radio_came_back(tmp_path, agent_binary):
    """The owner's choice of 2026-12-31: a radio silent for four fifths of the time (16 s of 20) and back again."""
    agent = Real(tmp_path, agent_binary, takeover_ms=3000)
    try:
        agent.add_reader()
        agent.frame(PILOT_KEY)
        while agent.status(PILOT_KEY)["slots"]["steerMs"] < 2400:
            time.sleep(0.15)
        agent.frame(PILOT_KEY)
        for _ in range(6):  # past the 3 s since the frame before the gap
            agent.status(PILOT_KEY)
            time.sleep(0.2)
        agent.take(READER_KEY)
        assert agent.status(READER_KEY)["slots"]["pilot"]["id"] == PILOT_ID
    finally:
        agent.close()


def test_the_real_agent_answers_a_reader_while_an_idle_pilot_asks_only_a_part(tmp_path, agent_binary):
    """The pilot's station is on the line and asks for something else: the drone's arm state and channels must stay fresh
    for the one that may take it after 20 s. While the pilot steers nobody else asks."""
    import termios

    from test_camera_agent import open_pty, read_all

    master, _slave, path = open_pty(termios.B115200)
    agent = Real(tmp_path, agent_binary, takeover_ms=12000)  # a sixth: 2 s
    try:
        conf = (tmp_path / "conf").read_text(encoding="utf-8").replace(f"port={tmp_path / 'uart'}", f"port={path}")
        agent.close()
        (tmp_path / "conf").write_text(conf, encoding="utf-8")
        agent.proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
        wait_listening(agent.addr[1], agent.proc)
        time.sleep(0.3)
        agent.add_reader()
        reader = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        reader.settimeout(ANSWER_S)

        def reader_asks():
            """Does the reader's question for the arm state reach the flight controller?"""
            reader.sendto(ca.build_status_request(agent.next(READER_KEY), 0, READER_KEY, fc_data=True), agent.addr)
            reader.recv(4096)
            read_all(master)
            reader.sendto(ca.build_msp_ask(agent.next(READER_KEY), [101], READER_KEY), agent.addr)
            time.sleep(0.2)
            return b"$M<\x00\x65\x65" in read_all(master)

        agent.frame(PILOT_KEY)
        assert not reader_asks()
        for _ in range(12):
            agent.status(PILOT_KEY)
            agent.send(ca.build_msp_ask(agent.next(PILOT_KEY), [4], PILOT_KEY))
            time.sleep(0.2)
        assert reader_asks(), "2.4 s without channels: the pilot's own questions keep nobody out"
        agent.frame(PILOT_KEY)
        assert not reader_asks(), "it steers again and asks for everybody"
    finally:
        agent.close()
        os.close(master)


def test_the_real_agent_gives_the_drone_away_only_after_the_pilots_silence(tmp_path, agent_binary):
    agent = Real(tmp_path, agent_binary, takeover_ms=1500)
    try:
        agent.add_reader()
        agent.frame(PILOT_KEY)
        time.sleep(0.8)
        agent.take(READER_KEY)
        assert agent.status(READER_KEY)["slots"]["pilot"]["id"] == PILOT_ID, "silent 0.8 s < 1.5 s: refused"
        time.sleep(1.0)  # the pilot says nothing for 1.8 s (the reader's own asks do not count)
        st = agent.status(READER_KEY)
        assert st["slots"]["pilot"]["silentMs"] >= 1500
        agent.take(READER_KEY)
        st = agent.status(READER_KEY)
        assert st["slots"]["pilot"]["id"] == READER_ID and st["slots"]["changes"] == 1
        back = agent.status(PILOT_KEY)
        assert back["slots"]["pilot"]["id"] == READER_ID, "the old pilot, back, only reads"
        agent.take(PILOT_KEY)
        assert (
            agent.status(PILOT_KEY)["slots"]["pilot"]["id"] == READER_ID
        ), "and cannot take it back: the new pilot talks"
    finally:
        agent.close()


def test_a_new_pilot_does_not_bring_back_the_former_pilots_hold_that_ended(tmp_path, agent_binary):
    """The failsafe stays until new channels come, whoever steers and whatever hold time it brings."""
    agent = Real(tmp_path, agent_binary, takeover_ms=1000, failsafe="hold", hold_ms=300)
    try:
        agent.add_reader()
        agent.status(PILOT_KEY, hold_ms=300)
        agent.frame(PILOT_KEY)
        time.sleep(1.3)  # the pilot is silent: its hold ended after 0.8 s
        assert agent.status(READER_KEY)["state"] == "failsafe"
        agent.take(READER_KEY)
        st = agent.status(READER_KEY, hold_ms=20000)
        assert st["slots"]["pilot"]["id"] == READER_ID and st["holdMs"] == 20000
        time.sleep(0.1)
        size = agent.uart.stat().st_size
        time.sleep(0.3)
        assert agent.status(READER_KEY, hold_ms=20000)["state"] == "failsafe", "the former pilot's sticks stay away"
        assert agent.uart.stat().st_size == size, "nothing of them goes to the flight controller"
        agent.frame(READER_KEY)
        assert agent.status(READER_KEY, hold_ms=20000)["state"] == "active", "the new pilot's own channels"
    finally:
        agent.close()


def test_the_former_pilots_sticks_live_no_longer_than_its_own_hold_after_a_pilot_change(tmp_path, agent_binary):
    """A pilot change during a hold that goes on: the kept sticks stay until the new pilot's first channels, but never
    longer than the hold of the pilot who gave them."""
    agent = Real(tmp_path, agent_binary, takeover_ms=1000, failsafe="hold", hold_ms=2000)
    try:
        agent.add_reader()
        agent.status(PILOT_KEY, hold_ms=2000)
        agent.frame(PILOT_KEY)
        sent = time.monotonic()
        time.sleep(1.2)
        agent.take(READER_KEY)
        st = agent.status(READER_KEY, hold_ms=20000)
        assert st["slots"]["pilot"]["id"] == READER_ID and st["holdMs"] == 20000
        assert st["state"] == "hold", "the former pilot's hold still goes on"
        assert wait_until(lambda: agent.status(READER_KEY, hold_ms=20000)["state"] == "failsafe", 3.0, every=0.05)
        assert time.monotonic() - sent < 4.0, "0.5 s + the former pilot's 2 s, not the new pilot's 20 s"
        agent.frame(READER_KEY)
        assert agent.status(READER_KEY, hold_ms=20000)["state"] == "active"
        time.sleep(0.8)
        assert agent.status(READER_KEY, hold_ms=20000)["state"] == "hold", "its own channels are held for its own time"
    finally:
        agent.close()


def _change(agent, how, giver, taker, taker_id, hold):
    """The drone changes hands. ``hold``: the new pilot's «Тримати» in its claim (None = an older station)."""
    if how == "handover":
        agent.send(ca.build_offer(agent.next(giver), taker_id, giver))
    else:
        time.sleep(1.2)
        agent.frame(taker)  # its radio works
    kind = ca.ACCEPT_KIND if how == "handover" else ca.TAKE_KIND
    agent.send(ca.build_claim(agent.next(taker), kind, taker, hold))


def _held(agent, key, sent, timeout=8.0, **kw):
    """Seconds from ``sent`` (the last channels) to the failsafe. The requests are a reader's: they say no hold time,
    as a new pilot's do until it has read that the drone is its own."""
    ended = wait_until(lambda: agent.status(key, **kw)["state"] == "failsafe", timeout, every=0.05)
    return time.monotonic() - sent if ended else float("inf")


@pytest.mark.parametrize("how", ["handover", "takeover"])
@pytest.mark.parametrize(
    "former, own, least, most",
    [
        (20000, 600, 1.0, 4.0),  # the former pilot's is longer: never his 20 s
        (300, 2500, 2.9, 6.0),  # and shorter: the new pilot's whole time
        (20000, None, 3.4, 6.5),  # an older station says nothing: 3 s until its first full request
        (300, None, 0.7, 2.5),  # nor longer than the former pilot's
    ],
)
def test_a_new_pilots_first_sticks_are_held_for_its_own_time(tmp_path, agent_binary, how, former, own, least, most):
    """The link is lost right after the new pilot's first channels, before its first full status request."""
    agent = Real(tmp_path, agent_binary, failsafe="hold", hold_ms=former)
    try:
        agent.add_reader()
        agent.status(PILOT_KEY, hold_ms=former)
        agent.frame(PILOT_KEY)
        _change(agent, how, PILOT_KEY, READER_KEY, READER_ID, own)
        sent = time.monotonic()
        agent.frame(READER_KEY)
        st = agent.status(READER_KEY)
        assert st["slots"]["pilot"]["id"] == READER_ID and st["state"] == "active"
        assert least <= _held(agent, READER_KEY, sent) < most
        # From its first full request on: the time said there, as ever.
        assert agent.status(READER_KEY, hold_ms=5000)["holdMs"] == 5000
    finally:
        agent.close()


@pytest.mark.parametrize("own", [0, 20000, None])
def test_a_new_pilot_lost_before_its_first_channels_leaves_the_former_pilots_hold(tmp_path, agent_binary, own):
    """The kept sticks are the former pilot's: neither longer than his hold, nor cut off by the claim itself."""
    agent = Real(tmp_path, agent_binary, failsafe="hold", hold_ms=2500)
    try:
        agent.add_reader()
        agent.status(PILOT_KEY, hold_ms=2500)
        sent = time.monotonic()
        agent.frame(PILOT_KEY)
        _change(agent, "takeover", PILOT_KEY, READER_KEY, READER_ID, own)
        st = agent.status(READER_KEY, hold_ms=own)
        assert st["slots"]["pilot"]["id"] == READER_ID and st["state"] == "hold"
        assert 2.9 <= _held(agent, READER_KEY, sent, hold_ms=own) < 6.0
    finally:
        agent.close()


@pytest.mark.parametrize("steered", [True, False])
def test_the_drone_handed_back_is_held_for_the_time_of_whose_sticks_they_are(tmp_path, agent_binary, steered):
    agent = Real(tmp_path, agent_binary, failsafe="hold", hold_ms=2500)
    try:
        agent.add_reader()
        agent.status(PILOT_KEY, hold_ms=2500)
        sent = time.monotonic()
        agent.frame(PILOT_KEY)
        _change(agent, "handover", PILOT_KEY, READER_KEY, READER_ID, 20000)
        if steered:
            agent.frame(READER_KEY)
        _change(agent, "handover", READER_KEY, PILOT_KEY, PILOT_ID, 600 if steered else 20000)
        if steered:
            sent = time.monotonic()
            agent.frame(PILOT_KEY)
        assert agent.status(PILOT_KEY)["slots"]["changes"] == 2
        least, most = (1.0, 4.0) if steered else (2.9, 6.0)  # no new sticks between: still his first ones, 2.5 s
        assert least <= _held(agent, PILOT_KEY, sent) < most
    finally:
        agent.close()


@pytest.mark.parametrize("said_in", ["the claim", "its next request"])
def test_the_drone_back_unsteered_ends_the_old_sticks_at_their_givers_new_shorter_time(tmp_path, agent_binary, said_in):
    """A -> B -> A and nobody's channels came between: the kept sticks are A's own, so the shorter time A says now is theirs
    too (leftovers of PR 979: 8.5 s instead of 0.5 s). A longer one never prolongs them."""
    agent = Real(tmp_path, agent_binary, failsafe="hold", hold_ms=8000)
    try:
        agent.add_reader()
        agent.status(PILOT_KEY, hold_ms=8000)
        sent = time.monotonic()
        agent.frame(PILOT_KEY)
        _change(agent, "handover", PILOT_KEY, READER_KEY, READER_ID, 300)
        assert agent.status(READER_KEY, hold_ms=300)["state"] == "active", "another pilot's shorter time cuts nothing"
        time.sleep(1.0)
        assert agent.status(READER_KEY, hold_ms=300)["state"] == "hold"
        _change(agent, "handover", READER_KEY, PILOT_KEY, PILOT_ID, 300 if said_in == "the claim" else 20000)
        st = agent.status(PILOT_KEY, hold_ms=300 if said_in != "the claim" else 20000)
        assert st["slots"]["pilot"]["id"] == PILOT_ID and st["slots"]["changes"] == 2
        assert _held(agent, PILOT_KEY, sent, hold_ms=20000) < 4.0
        time.sleep(0.1)
        size = agent.uart.stat().st_size
        time.sleep(0.3)
        assert agent.status(PILOT_KEY, hold_ms=20000)["state"] == "failsafe" and agent.uart.stat().st_size == size
        agent.frame(PILOT_KEY)
        assert agent.status(PILOT_KEY, hold_ms=20000)["state"] == "active"
    finally:
        agent.close()


def test_the_time_of_the_kept_sticks_is_said_beside_the_pilots_own(tmp_path, agent_binary):
    """The screen named the new pilot's time while the former one's sticks were held for theirs."""
    agent = Real(tmp_path, agent_binary, failsafe="hold", hold_ms=2500)
    try:
        agent.add_reader()
        assert agent.status(PILOT_KEY, hold_ms=2500)["heldMs"] is None
        agent.frame(PILOT_KEY)
        _change(agent, "handover", PILOT_KEY, READER_KEY, READER_ID, 20000)
        st = agent.status(READER_KEY, hold_ms=20000)
        assert st["holdMs"] == 20000 and st["heldMs"] == 2500
        agent.frame(READER_KEY)
        st = agent.status(READER_KEY, hold_ms=20000)
        assert st["holdMs"] == 20000 and st["heldMs"] is None, "its own channels: one time again"
    finally:
        agent.close()


def test_the_controls_off_and_on_after_a_handover(tmp_path, agent_binary):
    """«Вийти» ends everything at once, whoever's sticks are kept; on again: nothing until new channels, own time."""
    agent = Real(tmp_path, agent_binary, failsafe="hold", hold_ms=20000, switchable=True)
    try:
        agent.add_reader()
        agent.status(PILOT_KEY, control=True, hold_ms=20000)
        agent.frame(PILOT_KEY)
        _change(agent, "handover", PILOT_KEY, READER_KEY, READER_ID, 600)
        assert agent.status(READER_KEY, control=True)["state"] == "active", "the former pilot's last sticks"
        assert agent.status(READER_KEY, control=False)["state"] == "idle"
        time.sleep(0.1)
        size = agent.uart.stat().st_size
        assert agent.status(READER_KEY, control=True)["state"] == "idle"
        time.sleep(0.2)
        assert agent.uart.stat().st_size == size, "nothing goes out before new channels"
        sent = time.monotonic()
        agent.frame(READER_KEY)
        assert 1.0 <= _held(agent, READER_KEY, sent, control=True) < 4.0
    finally:
        agent.close()


@pytest.mark.parametrize("own, least, most", [(600, 1.0, 3.2), (None, 3.4, 6.5)])
def test_the_drone_of_a_forgotten_pilot_is_held_for_the_new_ones_time(tmp_path, agent_binary, own, least, most):
    agent = Real(tmp_path, agent_binary, failsafe="hold", hold_ms=20000)
    try:
        agent.add_reader()
        (agent.keys / "gone.tmp").write_text(f"gone={PILOT_ID}\n", encoding="utf-8")
        (agent.keys / "gone.tmp").rename(agent.keys / "gone")
        assert wait_until(lambda: agent.status(READER_KEY)["slots"]["pilot"]["id"] == "0", 4.0, every=0.05)
        agent.take(READER_KEY, own)
        st = agent.status(READER_KEY)
        assert st["slots"]["pilot"]["id"] == READER_ID and st["state"] == "idle"
        sent = time.monotonic()
        agent.frame(READER_KEY)
        assert least <= _held(agent, READER_KEY, sent) < most
    finally:
        agent.close()


def test_the_claim_says_up_to_600_s_and_nothing_beyond(tmp_path, agent_binary):
    agent = Real(tmp_path, agent_binary, failsafe="hold", hold_ms=1000)
    try:
        agent.add_reader()
        _change(agent, "handover", PILOT_KEY, READER_KEY, READER_ID, 600000)
        assert agent.status(READER_KEY)["holdMs"] == 600000
        agent.send(ca.build_offer(agent.next(READER_KEY), PILOT_ID, READER_KEY))
        body = b"UH" + bytes([ca.VERSION, ca.ACCEPT_KIND]) + struct.pack("<IB2H", agent.next(PILOT_KEY), 2, 65535, 6001)
        agent.send(body + ca.mac(PILOT_KEY, body))
        st = agent.status(PILOT_KEY)
        assert st["slots"]["pilot"]["id"] == PILOT_ID and st["holdMs"] == 10000, "over the limit = the shorter time"
    finally:
        agent.close()


def test_a_readers_status_request_changes_nothing_on_the_camera(tmp_path, agent_binary):
    agent = Real(tmp_path, agent_binary)
    try:
        agent.add_reader()
        agent.sock.sendto(
            ca.build_status_request(agent.next(PILOT_KEY), 0, PILOT_KEY, fc_data=False, hold_ms=4000), agent.addr
        )
        agent.sock.recv(4096)
        agent.sock.sendto(
            ca.build_status_request(agent.next(READER_KEY), 30, READER_KEY, fc_data=True, hold_ms=500), agent.addr
        )
        st = ca.parse_status(agent.sock.recv(4096), READER_KEY)
        assert st["fec"]["pct"] == 0, "no spares from a reader's request"
    finally:
        agent.close()


def _fc_status(agent, key, want):
    agent.sock.sendto(ca.build_status_request(agent.next(key), 0, key, fc_data=want), agent.addr)
    while True:
        st = ca.parse_status(agent.sock.recv(4096), key)
        if st is not None:
            return st


def _pieces(sock, key, size):
    got, other, deadline = {}, 0, time.monotonic() + ANSWER_S
    while sum(map(len, got.values())) < size and time.monotonic() < deadline:
        try:
            data = sock.recv(4096)
        except socket.timeout:
            break
        piece = ca.parse_fc_data(data, key)
        if piece:
            got[piece[0]] = piece[1]
        else:
            other += 1
    return got, other


def test_a_reader_gets_the_flight_controllers_data_too(tmp_path, agent_binary):
    """Owner 2026-12-11: a station that only reads sees the flight (battery, height, …): the agent sends the same
    pieces to it, tagged with its own key; its MSP questions are not taken (it hears the answers to the pilot's) until
    the pilot falls silent (2026-12-31: with nobody asking, the drone's state was gone before it could be taken)."""
    import termios

    from test_camera_agent import fc_ask_raw, open_pty, read_all

    master, _slave, path = open_pty(termios.B115200)
    agent = Real(tmp_path, agent_binary, takeover_ms=12000)  # a silent pilot: 2 s
    try:
        conf = (tmp_path / "conf").read_text(encoding="utf-8")
        assert f"port={tmp_path / 'uart'}" in conf and "control=1" in conf
        agent.close()
        (tmp_path / "conf").write_text(
            conf.replace(f"port={tmp_path / 'uart'}", f"port={path}").replace("control=1", "control=0"),
            encoding="utf-8",
        )
        agent.proc = subprocess.Popen([str(agent_binary), str(tmp_path / "conf")])
        wait_listening(agent.addr[1], agent.proc)
        time.sleep(0.3)
        agent.add_reader()
        reader = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        reader.settimeout(ANSWER_S)
        reader.sendto(ca.build_status_request(agent.next(READER_KEY), 0, READER_KEY, fc_data=True), agent.addr)
        st = ca.parse_status(reader.recv(4096), READER_KEY)
        assert st["fc"]["reading"], "the reader alone asks: the agent reads the port for it"
        blob = bytes(range(256)) * 6
        os.write(master, blob)
        got, _ = _pieces(reader, READER_KEY, len(blob))
        assert b"".join(got[k] for k in sorted(got)) == blob, "every byte, in order, with the reader's key"
        # The reader's MSP questions are not written to the flight controller while the pilot is there.
        agent.status(PILOT_KEY)
        reader.sendto(ca.build_msp_ask(agent.next(READER_KEY), [110], READER_KEY), agent.addr)
        assert read_all(master) == b""
        # The pilot asks too: both get the same pieces, each with its own key.
        assert _fc_status(agent, PILOT_KEY, True)["fc"]["reading"]
        reader.sendto(ca.build_status_request(agent.next(READER_KEY), 0, READER_KEY, fc_data=True), agent.addr)
        reader.recv(4096)
        os.write(master, b"both")
        mine, _ = _pieces(agent.sock, PILOT_KEY, 4)
        theirs, _ = _pieces(reader, READER_KEY, 4)
        assert list(mine.values()) == [b"both"] and mine == theirs, "one piece, one number, to both stations"
        # The pilot's questions still go to the flight controller.
        agent.sock.sendto(ca.build_msp_ask(agent.next(PILOT_KEY), [110], PILOT_KEY), agent.addr)
        select.select([master], [], [], ANSWER_S)  # the question may be late; what comes is read whole below
        assert read_all(master) == b"$M<\x00\x6e\x6e"
        # The pilot silent for a sixth of the take-over time: the reader's read-only questions are taken, nothing else.
        time.sleep(2.3)
        reader.sendto(ca.build_status_request(agent.next(READER_KEY), 0, READER_KEY, fc_data=True), agent.addr)
        before = ca.parse_status(reader.recv(4096), READER_KEY)
        assert before["slots"]["pilot"]["silentMs"] >= 2000
        reader.sendto(ca.build_msp_ask(agent.next(READER_KEY), [101], READER_KEY), agent.addr)
        select.select([master], [], [], ANSWER_S)
        assert read_all(master) == b"$M<\x00\x65\x65"
        reader.sendto(fc_ask_raw(agent.next(READER_KEY), [200], READER_KEY), agent.addr)
        reader.sendto(ca.build_frame(agent.next(READER_KEY), [1500] * 8, READER_KEY), agent.addr)
        assert read_all(master) == b"", "no write command, no channels"
        reader.sendto(ca.build_status_request(agent.next(READER_KEY), 0, READER_KEY, fc_data=True), agent.addr)
        after = ca.parse_status(reader.recv(4096), READER_KEY)
        assert after["frames"] == before["frames"] and after["slots"]["pilot"]["id"] == PILOT_ID
        agent.status(PILOT_KEY)  # the pilot is back, but neither steers nor asks: still nobody else asks
        reader.sendto(ca.build_msp_ask(agent.next(READER_KEY), [101], READER_KEY), agent.addr)
        select.select([master], [], [], ANSWER_S)
        assert read_all(master) == b"$M<\x00\x65\x65"
        agent.sock.sendto(
            ca.build_msp_ask(agent.next(PILOT_KEY), [110], PILOT_KEY), agent.addr
        )  # it asks for everybody again
        select.select([master], [], [], ANSWER_S)
        assert read_all(master) == b"$M<\x00\x6e\x6e"
        reader.sendto(ca.build_msp_ask(agent.next(READER_KEY), [101], READER_KEY), agent.addr)
        assert read_all(master) == b""
    finally:
        agent.close()
        os.close(master)


# --- two stations around an agent stand-in --------------------------------------------------------------------------
class FakeAgent:
    """The agent's rules for the stations, as uhagent.c: one pilot, readers, offers, takeover after silence."""

    def __init__(self, conf: str, clock):
        values = dict(line.split("=", 1) for line in conf.splitlines() if "=" in line)
        self.clock = clock
        self.slots = {
            values["id"]: {
                "key": bytes.fromhex(values["key"]),
                "seq": 0,
                "heard": clock(),
                "name": values.get("name", ""),
            }
        }
        self.pilot = values["id"]
        self.steer = clock()  # the pilot's last channels taken
        self.steered = False  # this pilot has steered through this agent, or took the drone to do so
        self.says_who = True  # False: no note of who flies (an agent before 2.1.54)
        self.says_steer = True  # False: an agent before 2.1.54 (any packet of the pilot's counts, and no «uh_steer»)
        self.offer = None
        self.changes = 0
        self.boot = None  # the camera image's own agent: when it began; no controls in it, no pilot known, «not asked»
        self.home = False  # the pilot's station sits on its home screen (its status request asks for the video's pause)
        self.armed = False  # None: the agent cannot tell (CRSF, or nobody asks the controller)
        self.arm_read = None  # when set: a controller that only answers questions, and when it was asked last
        self.asked = clock()  # the pilot's last question
        self.radio = {}  # id -> a reader's last channels, never applied
        self.started = clock()
        self.heard = None  # /tmp/uhagent.heard: any station's last status request
        self.frames = {}  # id -> channels frames taken
        self.hold_s = 3.0  # «Тримати»: the silent pilot's last channels go on to the drone this long

    def add(self, ident, key, name):
        if ident == self.pilot and ident in self.slots:
            return  # keys_take: no other key for the station that is the pilot
        self.slots[ident] = {"key": key, "seq": 0, "heard": self.clock(), "name": name}

    def handle(self, data):
        who = next((i for i, s in self.slots.items() if ca.mac(s["key"], data[:-16]) == data[-16:]), None)
        if who is None:
            return None
        slot, kind = self.slots[who], data[3]
        seq = struct.unpack_from("<I", data, 4)[0]
        if seq <= slot["seq"]:
            return None
        slot["seq"], slot["heard"] = seq, self.clock()
        now = self.clock()
        if kind == ca.OFFER_KIND and who == self.pilot:
            to = data[9 : 9 + 2 * data[8]].rstrip(b"\0").decode()
            self.offer = (to, now + ca.OFFER_S) if to in self.slots else None
        elif kind == ca.ACCEPT_KIND and self.offer and self.offer[0] == who and now < self.offer[1]:
            self._to(who)
        elif kind == ca.OPEN_KIND and who != self.pilot:
            known = self.arm_read is None or now - self.arm_read <= 3
            if self.home and known and not self.armed:
                self._to(who)
                self.steered = False
        elif kind == ca.TAKE_KIND and who != self.pilot and now - self.radio.get(who, -9) <= 1:
            silent = now - self.slots[self.pilot]["heard"] >= ca.TAKEOVER_S
            if silent or (self.says_steer and self.steered and now - self.steer >= ca.TAKEOVER_IDLE_S):
                self._to(who)
        elif kind == 1 and who == self.pilot:
            self.steer, self.steered = now, True
            self.frames[who] = self.frames.get(who, 0) + 1
        elif kind == 1:
            self.radio[who] = now
        elif kind == 4:
            idle = now - self.steer >= 3.3 and (self.steered or now - self.asked >= 3.3)
            if who == self.pilot or now - self.slots[self.pilot]["heard"] >= 3.3 or idle:
                self.asked = now if who == self.pilot else self.asked
                self.arm_read = None if self.arm_read is None else now
        elif kind == 2:
            self.heard = now
            if who == self.pilot:
                self.home = bool(data[11] & 4)
            silent = now - self.slots[self.pilot]["heard"]
            state = 1 if silent <= 0.5 else 2 if silent <= 0.5 + self.hold_s else 3
            return status_bytes(
                seq,
                metrics=self._lines(now).encode(),
                key=slot["key"],
                fec=(0, 16 if self.boot is None else 0, 0, 0, 0, 0),
                state=state,
                control=int(self.boot is None),
                uptime=3600 if self.boot is None else int(now - self.boot),
            )
        return None

    def _to(self, who):
        self.pilot, self.offer, self.steered, self.home = who, None, True, False
        self.slots[who]["heard"] = self.steer = self.clock()
        self.changes += 1

    def arm_word(self):
        return "u" if self.armed is None else str(int(self.armed))

    def _lines(self, now):
        name = lambda s: urllib.parse.quote(s["name"]) or "-"  # noqa: E731
        p = self.slots[self.pilot]
        out = [f"uh_pilot {self.pilot} {int((now - p['heard']) * 1000)} {name(p)}"]
        if self.says_steer and self.steered:
            out.append(f"uh_steer {int((now - self.steer) * 1000)}")
        out += [
            f"uh_reader {i} {int((now - s['heard']) * 1000)} {name(s)}"
            for i, s in self.slots.items()
            if i != self.pilot
        ]
        if self.offer and now < self.offer[1]:
            out.append(f"uh_offer {self.offer[0]} {int((self.offer[1] - now) * 1000)}")
        if self.says_who:
            out += [f"uh_armed {self.arm_word()}", f"uh_pause {int(self.home)} {int(self.home)} 0"]
        return "\n".join(out + [f"uh_changes {self.changes}"]) + "\n"


class Link:
    """A station's UDP socket to the stand-in."""

    def __init__(self, world):
        self.world, self.answers, self.sent = world, [], []

    def sendto(self, data, addr):
        self.sent.append(data)
        if self.world.agent is not None and not self.world.cut.get(id(self)):
            answer = self.world.agent.handle(data)
            if answer:
                self.answers.append(answer)

    def recv(self, n):
        if not self.answers:
            raise BlockingIOError
        return self.answers.pop(0)

    def close(self):
        pass


class Reports:
    def __init__(self):
        self.written = []

    def write(self, kind, summary, extra=None, problem=False):
        self.written.append((kind, summary, extra))
        return "x"


class World:
    def __init__(self):
        self.now = 1000.0
        self.agent = None
        self.cut = {}
        self.session_file = ""
        self.release = ""  # its /etc/os-release
        self.cut_release = None  # ... its answer as it is, when it came in part
        self.ours = False  # our firmware with no agent running
        self.notes = {}  # station id -> its fresh note's «armed» (/tmp/uh_station.<id>)

    def clock(self):
        return self.now

    def said(self, name):
        """A line of the camera's session file."""
        return next((x.split("=", 1)[1] for x in self.session_file.splitlines() if x.startswith(name + "=")), "")

    def uptime(self, at):
        return int(at - 995)


class CamShell(Shell):
    """The camera over SSH: the agent's start, its session file, a station's key, the new owner."""

    def __init__(self, world):
        super().__init__()
        self.world = world

    def run(self, command):
        self.ran.append(command)
        world = self.world
        if command == ca.READ_SESSION:
            text = ""
            if world.session_file and world.agent is not None:
                text = world.session_file + f"started={world.uptime(world.agent.started)}\n"
                if world.agent.heard is not None:
                    text += f"heard={world.uptime(world.agent.heard)}\n"
            return (0, text + f"now={world.uptime(world.now)}\n")
        if command == firmware_pin.RELEASE_WHOLE:
            return world.cut_release or (0, f"{world.release}\n\n{firmware_pin.RELEASE_END}\n")
        if command == who_flies.COMMAND:
            agent, now = world.agent, world.uptime(world.now)
            ours = "w_ours=1\n" if agent is not None or world.ours else ""
            if agent is None or not agent.says_who:
                return (0, f"w_now={now}\n{ours}")
            heard = agent.boot is None and agent.pilot and world.now - agent.slots[agent.pilot]["heard"] < ca.TAKEOVER_S
            fly = int(agent.armed is None and agent.steered)
            note = f"w_armed={agent.arm_word()}\nw_at={now}\nw_fly={fly}\nw_pilot={agent.pilot if heard else ''}\n"
            return (0, f"w_now={now}\n{ours}{note}" + ("w_paused=1\n" if agent.home else ""))
        if command.endswith(ca.PARK):
            world.session_file = re.sub(r"(?m)^control=.*$", "control=0", world.session_file)
            return (0, "")
        if command.startswith("uh_unpark="):
            if world.said("owner") != shlex.split(command.split(";", 1)[0])[0].split("=", 1)[1]:
                return (1, "")
            world.session_file = re.sub(r"(?m)^control=0$", "control=2", world.session_file)
            return (0, "")
        if command.startswith("uh_me="):  # the guard before a start (its real text: test_agent_guard_shell.py)
            said = dict(x.split("=", 1) for x in shlex.split(command.split(";", 1)[0]))
            owner = world.said("owner")
            if world.agent is not None and world.agent.says_who:  # its own word counts before the session's note
                pilot = world.agent.pilot if world.agent.pilot != "0" else ""  # «0»: the session's name tells which one
                heard = pilot and world.now - world.agent.slots[pilot]["heard"] < ca.TAKEOVER_S
                owner, said["uh_known"] = (pilot if heard else owner), ""
            if world.agent is not None and owner and owner != said["uh_me"] and said["uh_known"] != "*":
                if owner != said["uh_left"] or world.said("control") != "0":
                    return (ca.GUARD_REFUSED, "uh_refused=foreign\n")
            if said["uh_ctl"] == "0" and any(a == "1" for who, a in world.notes.items() if who != said["uh_me"]):
                return (ca.GUARD_REFUSED, "uh_refused=armed\n")
        if command.startswith(f"[ -d {ca.KEYS_DIR} ]"):
            text = shlex.split(command.split("printf %s ", 1)[1].split(" > ", 1)[0])[0]
            values = dict(line.split("=", 1) for line in text.splitlines())
            self.world.agent.add(values["id"], bytes.fromhex(values["key"]), values["name"])
            return (0, "")
        if command.startswith(f"[ -f {ca.SESSION} ] || exit 0; sed"):  # owner_command: the new pilot
            kept = [x for x in world.session_file.splitlines() if not x.startswith(("owner=", "owner_name=", "wkey="))]
            lines = shlex.split(command.split("printf %s ", 1)[1].split(" >> ", 1)[0])[0]
            world.session_file = "\n".join(kept) + "\n" + lines
            return (0, "")
        if "start-stop-daemon" in command:
            conf = self.files[ca.CONF][0].decode()
            self.world.agent = FakeAgent(conf, self.world.clock)
            self.world.session_file = self.files[ca.SESSION_NEXT][0].decode()
            return (0, "")
        return (0, "")


def station(tmp_path, world, name, secret, fill):
    shell, link = CamShell(world), Link(world)
    (tmp_path / name).mkdir()
    exe = tmp_path / name / "uhagent-armv7"
    exe.write_bytes(b"\x7fELF fake")
    actions = Obj(via="script", channels=[1500, 1500, 1000, 1500, 1000], age=0.02, feeding=None)
    actions.channelsAge = lambda: actions.age
    actions.setFeeding = lambda on: setattr(actions, "feeding", on)
    vault = Vault()
    vault.put(ca.RESUME_SECRET, secret)
    made = iter(range(256))  # another key at every start and every join, as the real station's
    agent = ca.CameraAgent(
        Obj(activeId="cam"),
        Obj(control_host=lambda d: "10.1.1.2"),
        lambda h: shell,
        Fc("MSP"),
        actions,
        Obj(telemetry={"armed": False, "fcSwitches": ARM5}),
        settings_path=tmp_path / name / "agent.json",
        binary=exe,
        run_async=False,
        socket_factory=lambda h: link,
        random=lambda n: bytes([fill]) * (n - 1) + bytes([(fill + next(made)) % 256]),
        vault=vault,
    )
    agent._map_wait_s = 0  # the wait for the switches has its own tests (test_control_off)
    agent._station_name = name
    agent.pilot_name = lambda: "Пілот " + name[-1]
    agent.reports = Reports()
    return agent, shell, link


def pilot_and_reader(tmp_path):
    world = World()
    a, shell_a, link_a = station(tmp_path, world, "ПК А", b"a" * 32, 0x11)
    a._ensure()  # nothing on the camera: A starts its agent and is its pilot
    a._ask_status()
    a._read_answers()  # its first answer: only then the controls (not a second start at once, bench 2.1.45, bug 5)
    a._ask_status()
    a._read_answers()
    assert a.controlRole == "pilot" and a.enabled, "the controls on by themselves on the known ground"
    b, shell_b, link_b = station(tmp_path, world, "ПК Б", b"b" * 32, 0x22)
    b._ensure()
    assert any(c.startswith(f"[ -d {ca.KEYS_DIR} ]") for c in shell_b.ran), "B puts a key of its own there"
    assert not any("start-stop-daemon" in c or "kill" in c for c in shell_b.ran), "and never touches A's agent"
    b._read_answers()
    a._ask_status()
    a._read_answers()
    return world, (a, shell_a, link_a), (b, shell_b, link_b)


def test_another_station_reads_the_drone_and_never_steers_it(tmp_path):
    world, (a, *_), (b, _shell_b, link_b) = pilot_and_reader(tmp_path)
    assert b.controlRole == "reader" and not b.enabled
    assert b.pilotLabel == "станція «ПК А» (Пілот А)" and b.auto_reason() == "керує станція «ПК А» (Пілот А)"
    assert b.report and b.stuckText == "", "the camera's state is there, nothing is «stuck»"
    assert not b.video_mine("cam") and a.video_mine("cam"), "only the pilot points the video at itself"
    b._auto()
    b.setEnabled(True)
    assert not b.enabled and "ПК А" in b.message, "no way to switch the controls on"
    assert not [d for d in link_b.sent if d[3] == 1], "no channels from the reader"
    assert a.stations == [
        {"id": ca.owner_of(b"b" * 32), "station": "ПК Б", "pilot": "Пілот Б", "label": "станція «ПК Б» (Пілот Б)"}
    ]
    assert not b.canTakeOver, "the pilot is alive"
    b.close()
    assert world.agent is not None and not any("kill" in c for c in _shell_b.ran), "closing the reader stops nothing"


def test_a_reader_station_only_looks_and_says_who_steers(tmp_path):
    """Owner 2026-12-11: the station that only reads sees the flight (the flight controller's data through the pilot's
    agent) and changes nothing on the camera; every refusal names the pilot station."""
    import threading

    world, (a, *_), (b, shell_b, link_b) = pilot_and_reader(tmp_path)
    why = "Керує станція «ПК А» (Пілот А): змінювати камеру й дрон може лише вона."
    assert b.readOnly and b.readOnlyWhy == why
    assert not a.readOnly and a.readOnlyWhy == "", "the pilot station is no reader"
    assert b.reads_only("cam") and not b.reads_only("other") and not a.reads_only("cam")
    assert b.reader_link("cam") == {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"}, "the pilot agent's port"
    assert a.reader_link("cam") == {} and b.reader_link("other") == {}
    # Night / a full frame / any encoder request: refused at once, never an SSH login (not even for a full frame).
    ran = len(shell_b.ran)
    assert b.encoder_call("10.1.1.2", "/night/on") == {"state": "failed", "message": why}
    out = {}
    worker = threading.Thread(target=lambda: out.update(b.encoder_call("10.1.1.2", "/request/idr")))
    worker.start()
    worker.join()
    assert out == {"state": "failed", "message": why} and len(shell_b.ran) == ran
    # The flight controller's data: asked in the reader's status requests (the agent sends them to it too) …
    got = []
    b.fc_start(got.append)
    status = [d for d in link_b.sent if d[3] == 2][-1]
    assert status[8] >= 2 and status[11] & 1, "the reader asks for the flight controller's data"
    b._status["fc"] = {"configured": True}
    b._status_at = time.monotonic()
    assert b.fc_ready(b.reader_link("cam")), "taken from the pilot's agent"
    # … but asks the flight controller nothing itself while the pilot steers: only the pilot's questions are written there.
    a._send_frame()
    b._ask_status()
    b._read_answers()
    assert not b.fc_ask(110) and not [d for d in link_b.sent if d[3] == 4]
    b.fc_stop()


def test_the_pilot_hands_the_drone_over_and_the_other_station_accepts(tmp_path):
    world, (a, _sa, link_a), (b, shell_b, link_b) = pilot_and_reader(tmp_path)
    a.offerTo(ca.owner_of(b"b" * 32))
    assert a.offer["station"] == "ПК Б" and a.offer["leftS"] == 15
    b._ask_status()
    b._read_answers()
    assert b.offerFrom == "станція «ПК А» (Пілот А)"
    b.acceptOffer()  # the channels go out first, then the accept: the agent takes them from the next frame
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled and b.message.startswith("Керування прийнято")
    accept = next(d for d in link_b.sent if d[3] == ca.ACCEPT_KIND)
    assert struct.unpack("<2H", accept[9:-16]) == (b.hold_ms(), 0), "its own «Тримати» goes with the accept"
    assert any("owner=" in c and ca.SESSION in c for c in shell_b.ran), "the camera's session names the new pilot"
    assert (
        ca.unwrap_key(b"b" * 32, re.search(r"wkey=([0-9a-f]+)", " ".join(shell_b.ran)).group(1)) == bytes([0x22]) * 16
    )
    b._send()
    a._send()
    a._ask_status()
    a._read_answers()
    assert a.controlRole == "reader" and not a.enabled and a.roleNote.startswith("Керування передано")
    assert world.agent.frames.get(ca.owner_of(b"b" * 32)) and world.agent.pilot == ca.owner_of(b"b" * 32)
    assert [r[2]["control"]["why"] for r in b.reports.written] == ["handover-in"]
    assert [r[2]["control"]["why"] for r in a.reports.written] == ["handover-out"]
    assert a.reports.written[0][2]["control"]["pilotNow"] == {"station": "ПК Б", "pilot": "Пілот Б"}


def test_each_station_says_to_its_group_who_holds_the_controls(tmp_path):
    """The group's server takes it from this word, not from who opened the camera first."""
    _world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    assert (who_flies.holds(a, "cam"), who_flies.holds(b, "cam")) == (True, False)
    assert who_flies.holds(a, "other") is who_flies.holds(a, "") is None
    a.offerTo(ca.owner_of(b"b" * 32))
    for agent in (b, a):
        agent._ask_status()
        agent._read_answers()
    b.acceptOffer()
    b._read_answers()
    b._send()
    for agent in (b, a):
        agent._ask_status()
        agent._read_answers()
    assert (who_flies.holds(a, "cam"), who_flies.holds(b, "cam")) == (False, True)
    # Not known is neither: the agent the camera's image starts, an older one that names nobody, an old answer.
    for agent in (a, b):
        agent._boot_agent = True
        assert who_flies.holds(agent, "cam") is None
        agent._boot_agent = False
        status, agent._status = agent._status, {**agent._status, "slots": {}}
        assert who_flies.holds(agent, "cam") is None
        agent._status = status
        agent._status_at -= ca.ANSWER_MAX_AGE + 1
        assert who_flies.holds(agent, "cam") is None


def test_an_unanswered_offer_leaves_the_drone_where_it_is(tmp_path):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a.offerTo(ca.owner_of(b"b" * 32))
    b._ask_status()
    b._read_answers()
    b.declineOffer()
    assert b.offerFrom == ""
    a._offer["until"] = time.monotonic() - 1  # 15 s passed
    a._ask_status()
    a._read_answers()
    assert a.controlRole == "pilot" and a.enabled and a.offer == {} and "не прийняла" in a.message


def test_a_lost_offer_and_a_lost_cancel_are_sent_again(tmp_path):
    """Audit 2.1.37: an offer / a cancel is one UDP packet; the pilot repeats it (once a second) while the agent's newer
    status still disagrees, and stops once it agrees."""
    world, (a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)

    def kinds():
        return [d[3] for d in link_a.sent if d[3] == ca.OFFER_KIND]

    def agent_says(offer):
        a._status = {**a._status, "slots": {**(a._status.get("slots") or {}), "offer": offer}}
        a._status_at = time.monotonic()

    a.offerTo(ca.owner_of(b"b" * 32))
    first = len(kinds())
    agent_says(None)  # the packet was lost: the agent knows no offer
    a._offer_repeat()
    assert len(kinds()) == first, "within a second of the send: not yet"
    a._offer_sent_at -= 2
    agent_says(None)
    a._offer_repeat()
    assert len(kinds()) == first + 1, "newer status, no offer there: sent again"
    a._offer_sent_at -= 2
    agent_says({"to": a._offer["id"], "leftMs": 9000})
    a._offer_repeat()
    assert len(kinds()) == first + 1, "the agent has it: no more"

    a.cancelOffer()
    sent = len(kinds())
    a._offer_sent_at -= 2
    agent_says({"to": "x", "leftMs": 5000})  # the cancel was lost: the offer still stands
    a._offer_repeat()
    assert len(kinds()) == sent + 1
    a._offer_sent_at -= 2
    agent_says(None)
    a._offer_repeat()
    assert len(kinds()) == sent + 1, "the agent dropped it: done"
    a._offer_cancel_until = time.monotonic() - 1
    a._offer_sent_at -= 2
    agent_says({"to": "x", "leftMs": 5000})
    a._offer_repeat()
    assert len(kinds()) == sent + 1, "given up after OFFER_RESEND_S"


def test_a_station_takes_the_drone_only_after_the_pilot_was_silent_20_s(tmp_path):
    world, (a, _sa, link_a), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    actions_b = b._actions
    a._send_frame()
    world.cut[id(link_a)] = True  # A's PC lost its internet
    world.now += 6
    b._ask_status()
    b._read_answers()
    assert not b.canTakeOver and 5 <= b.pilotSilentS < 20
    b._claim_now(ca.TAKE_KIND)  # even forced: the agent refuses while the pilot may still be there
    b._claim["until"] = time.monotonic() - 1
    b._ask_status()
    b._read_answers()
    assert b.controlRole == "reader" and not b.enabled and "знову на зв’язку" in b.message
    world.now += 15
    b._ask_status()
    b._read_answers()
    assert b.canTakeOver and b.pilotSilentS >= 20
    actions_b.via = "joystick"
    b.takeOver()
    assert b.controlRole == "reader" and "пульт" in b.message.lower(), "never without the radio in hand"
    actions_b.via = "script"
    b.takeOver()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled
    assert b.reports.written[-1][2]["control"]["why"] == "takeover-in"
    # A is back: it sees who took it and does nothing more.
    world.cut[id(link_a)] = False
    a._ask_status()
    a._read_answers()
    assert a.controlRole == "reader" and not a.enabled and a.roleNote == "Керування забрала станція «ПК Б» (Пілот Б)."
    sent = len([d for d in link_a.sent if d[3] == 1])
    a._send()
    a._auto()
    assert len([d for d in link_a.sent if d[3] == 1]) == sent, "no more channels from A"
    assert a.reports.written[-1][2]["control"]["why"] == "takeover-out"


def home(a):
    """«Вийти» at A with the drone on the ground: its station says «home screen» to the agent."""
    a._home, a._devices.activeId = a._device, ""  # the camera it flew stays the home screen's
    a._active_changed()
    a._ask_status()
    a._read_answers()


def turn(station_):
    station_._ask_status()
    station_._read_answers()


@pytest.mark.parametrize("taken", (False, True))
def test_a_late_stop_never_reaches_the_new_pilots_agent(tmp_path, taken):
    """A on its home screen opens another camera; its login to this one is slow. B opens its flight here meanwhile: the
    agent is B's at once, the camera's note names it only after B's own login."""
    from test_agent_guard_shell import SH, STEERS, Cam

    if not SH:
        pytest.skip("no sh")
    world, (a, shell_a, _), (b, *_) = pilot_and_reader(tmp_path)
    home(a)
    late = []
    a._run = lambda work, *_: late.append(work)
    b._run = lambda *_: None  # B's note is not written yet
    a._devices.activeId = "other"
    shell_a.ran.clear()
    for _ in range(4):
        a._off_done()
        a._ask_status()
    b._devices.activeId = "cam"
    b._open_at = -1e9
    if taken:
        turn(b)
        turn(b)
    assert world.agent.pilot == (b if taken else a)._me() and world.said("owner") == a._me()
    for work in late:
        work()
    stops = [c for c in shell_a.ran if c.endswith(ca.STOP)]
    assert len(stops) == 1
    (tmp_path / "camera").mkdir()
    cam = Cam(tmp_path / "camera")
    cam.file("uhagent.session", world.session_file)
    cam.file("uhagent.armed", f"armed=0\nat=1000\nfly=0\npilot={world.agent.pilot}\n")
    cam.agent(4999999, STEERS)
    _code, out = cam.run("kill() { echo killed $1; }; " + stops[0])
    assert ("killed" in out) == (not taken) == (not (cam.path / "tmp" / "uhagent.session").exists())


@pytest.mark.parametrize("taken", (False, True))
def test_a_late_start_never_replaces_the_new_pilots_agent(tmp_path, taken):
    """A on its home screen replaces its own agent (a newer build, the controller's port found); its login is slow. B
    opens its flight meanwhile and is the pilot at once, its note not written yet."""
    world, (a, shell_a, _), (b, *_) = pilot_and_reader(tmp_path)
    home(a)
    turn(a)
    late, first = [], world.agent
    a._run = lambda work, *_: late.append(work)
    b._run = lambda *_: None
    a._install(a._fc_link_now(), control=False, kill=True)
    if taken:
        b._devices.activeId = "cam"
        b._open_at = -1e9
        turn(b)
        turn(b)
    assert first.pilot == (b if taken else a)._me() and world.said("owner") == a._me() and late
    for work in late:
        work()
    assert (world.agent is first) == taken


def test_who_opens_the_flight_is_the_pilot(tmp_path):
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    taken = []
    b._connections.takeVideo = taken.append
    turn(b)
    turn(b)
    assert b.controlRole == "reader" and world.agent.pilot == a._me(), "both have it open: the first stays"
    home(a)
    assert world.agent.home, "A sits on its home screen"
    b._open_at = -1e9
    turn(b)
    turn(b)
    assert world.agent.pilot == b._me() and b.controlRole == "pilot" and taken == ["cam"], "the video comes at once"
    assert b.reports.written == [] and "забра" not in b.message.lower(), "no takeover: nobody flew"
    a._devices.activeId = ""
    turn(a)
    assert a.controlRole == "reader" and a.reports.written == [] and a.message == ""
    assert a.roleNote == "Політ із цим дроном відкрила станція «ПК Б» (Пілот Б)."


def test_who_opens_the_flight_asks_the_flight_controller_itself(tmp_path):
    """A Betaflight / INAV only answers questions and a pilot that sat at home asks none (review of 1070): the drone was
    never known as disarmed, and the opened flight never got it."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    home(a)
    world.agent.steered = False  # only looked at, never steered
    world.agent.arm_read = -1e9
    b._telemetry.telemetry = {}
    b.fc_start(lambda data: None)
    b._devices.activeId = ""
    assert b._pilot_steer_age() is None and not b._may_ask(), "at its own home screen it asks nothing"
    b._devices.activeId = "cam"
    world.now += 4
    for _ in range(3):
        turn(a)
        b._open_at = -1e9
        turn(b)
        b.fc_ask(101)
    assert world.agent.pilot == b._me() and b.controlRole == "pilot"


def test_an_opened_flight_answered_late_is_no_takeover(tmp_path):
    """Second review of 1070: an answer read more than 3 s after the opening switched the controls on past every check
    and wrote a «takeover»."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    home(a)
    b._open_at = -1e9
    b._ask_status()
    assert world.agent.pilot == b._me()
    b._open_at = 0.001  # long ago
    switched = []
    b._control_on = lambda *x, **k: switched.append(k)
    b._auto = lambda: None  # the usual switch-on, with all its checks, is allowed: not looked at here
    b._read_answers()
    assert b.controlRole == "pilot" and not switched and b.message == "" and b.reports.written == []


@pytest.mark.parametrize("how", ("accept", "take"))
def test_a_drone_really_taken_gets_its_controls_though_the_answers_were_lost(tmp_path, how):
    """Third review of 1070: «opened» was said before the flight; the claim came through, 20 s without an answer, the
    camera joined anew: the new pilot of a flying drone had no controls and could not switch them on."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    turn(b)
    assert b._open_at > 0
    for s in (a, b):
        s._telemetry.telemetry = {**s._telemetry.telemetry, "armed": True, "rcChannels": [1500, 1500, 1000, 1500, 2000]}
        s._actions.channels = [1500, 1500, 1000, 1500, 2000]
    b._ready_to_steer = lambda kind=None: ""
    if how == "accept":
        turn(a)
        a.offerTo(b._me())
    else:
        world.now += 25
    turn(b)

    def nothing(_n):
        raise BlockingIOError

    link_b.recv = nothing
    (b.acceptOffer if how == "accept" else b.takeOver)()
    assert world.agent.pilot == b._me()
    b._status_at -= 21
    b._started_at -= 21
    b._next_try = 0
    b._ensure()
    assert b._claim is None
    del link_b.recv
    link_b.answers.clear()
    for _ in range(4):
        b._next_try = 0
        b._ensure()
        turn(b)
    assert b.controlRole == "pilot" and b.enabled
    assert [w[2]["control"]["why"] for w in b.reports.written] == ["handover-in" if how == "accept" else "takeover-in"]
    b._send()
    assert world.agent.frames.get(b._me()), "its channels are taken"


def silent_and_joined_again(b, times=1):
    for _ in range(times):
        b._status_at -= 21
        b._started_at -= 21
        b._next_try = 0
        b._ensure()  # ends the reading
        b._next_try = 0
        b._ensure()  # joins with another key
    assert b.controlRole == "reader" and not b._status


@pytest.mark.parametrize("times", (1, 3))
def test_an_opened_flight_whose_answers_were_lost_is_this_stations_all_the_same(tmp_path, times):
    """Fourth review of 1070: the agent takes no other key for its pilot, so every new one was refused."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    home(a)
    b._open_at = -1e9
    link_b.recv = lambda _n: (_ for _ in ()).throw(BlockingIOError())
    b._ask_status()
    assert world.agent.pilot == b._me()
    silent_and_joined_again(b, times)
    del link_b.recv
    link_b.answers.clear()
    for _ in range(4):
        turn(b)
    assert b.controlRole == "pilot" and b.enabled and b._former is None


def test_an_old_answer_under_the_former_key_makes_nobody_the_pilot(tmp_path):
    """Fifth review of 1070: a status recorded while this station was the pilot, played back after it joined anew."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    home(a)
    b._open_at = -1e9
    b._ask_status()
    recorded = [x for x in link_b.answers if ca.parse_status(x, b._wire())["slots"]["pilot"]["id"] == b._me()]
    turn(b)
    turn(b)
    recorded += [x for x in link_b.answers]
    assert b.controlRole == "pilot" and recorded
    a._devices.activeId = "cam"  # A opens the flight too: a reader, then handed the drone
    turn(a)
    a._ready_to_steer = lambda kind=None: ""
    b.offerTo(a._me())
    turn(a)
    a.acceptOffer()
    turn(a)
    turn(b)
    assert world.agent.pilot == a._me() and b.controlRole == "reader"
    silent_and_joined_again(b)
    link_b.answers[:] = recorded
    b._read_answers()
    assert b.controlRole == "reader" and not b.enabled and not b._status
    turn(b)
    assert b.controlRole == "reader" and b._status, "its new key is answered as ever"


def test_an_answer_from_before_the_second_rejoin_makes_nobody_the_pilot(tmp_path):
    """Sixth review of 1070: B was the pilot unheard, A took the drone over, B joins once more: what the agent said to B's
    former key in between is old."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    home(a)
    b._open_at = -1e9

    def nothing(_n):
        raise BlockingIOError

    link_b.recv = nothing
    b._ask_status()
    assert world.agent.pilot == b._me()
    silent_and_joined_again(b)
    link_b.answers.clear()
    b._ask_status()
    late = list(link_b.answers)  # to the former key, after the first rejoin
    assert late
    a._devices.activeId = "cam"
    a._ready_to_steer = lambda kind=None: ""
    world.now += 25
    turn(a)
    a.takeOver()
    turn(a)
    assert world.agent.pilot == a._me()
    silent_and_joined_again(b)
    del link_b.recv
    link_b.answers[:] = late
    b._read_answers()
    assert b.controlRole == "reader" and not b.enabled and not b._status
    turn(b)
    assert b.controlRole == "reader" and b._status and world.said("owner") == a._me()


def test_a_late_answer_under_the_former_key_costs_the_flying_station_nothing(tmp_path, monkeypatch):
    """Seventh review of 1070: late, but asked after the rejoin: B was the pilot for half a second and wrote its name into
    the camera's file; A, flying, looked there after a silence of its link and gave its controls up."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    home(a)
    b._open_at = -1e9

    def nothing(_n):
        raise BlockingIOError

    link_b.recv = nothing
    b._ask_status()
    assert world.agent.pilot == b._me()
    silent_and_joined_again(b)
    link_b.answers.clear()
    b._ask_status()
    late = list(link_b.answers)
    assert late
    a._devices.activeId = "cam"
    a._ready_to_steer = lambda kind=None: ""
    world.now += 25
    turn(a)
    a.takeOver()
    turn(a)
    assert world.agent.pilot == a._me() and a.enabled
    del link_b.recv
    link_b.answers[:] = late
    b._read_answers()
    assert b.controlRole == "reader" and not b.enabled
    for _ in range(3):
        turn(b)
    assert b.controlRole == "reader" and b._status and world.said("owner") == a._me()

    real = CamShell.run

    def run(shell, command):  # an agent runs there, as on a real camera
        return (0, "123\n") if command == ca.STEERING_PIDS else real(shell, command)

    monkeypatch.setattr(CamShell, "run", run)
    a._telemetry.telemetry = {**(a._telemetry.telemetry or {}), "armed": True}
    a._status_at -= 25
    a._started_at -= 25
    a._owner_noted_at -= 25
    a._next_try = 0
    a._ensure()  # its link was away for 20 s; SSH is back before the first answer
    turn(a)
    frames = world.agent.frames.get(a._me(), 0)
    a._send()
    assert a.controlRole == "pilot" and a.enabled and world.agent.frames.get(a._me(), 0) > frames


@pytest.mark.parametrize("again", (False, True))
def test_a_pilot_getting_its_key_back_never_says_controls_off(tmp_path, again):
    """Eighth review of 1070: one request without the controls' bit ends the hold of a flying drone («Тримати»)."""
    world, _a, (b, _sb, link_b) = pilot_and_reader(tmp_path)
    b._ready_to_steer = lambda kind=None: ""
    world.now += 25
    turn(b)

    def nothing(_n):
        raise BlockingIOError

    link_b.recv = nothing
    b.takeOver()
    assert world.agent.pilot == b._me()
    silent_and_joined_again(b)
    key, before = b._former["key"], len(link_b.sent)
    link_b.answers.clear()
    b._ask_status()
    del link_b.recv
    b._read_answers()
    assert b._key == key and b.controlRole == "reader", "the key is back, nobody is named yet"
    b._ask_status()
    link_b.answers.clear()  # the first fresh answer is lost
    if again:
        silent_and_joined_again(b)
    for _ in range(3):
        turn(b)
    asked = [d for d in link_b.sent[before:] if d[3] == 2 and ca.mac(key, d[:-16]) == d[-16:]]
    assert len(asked) >= 4 and all(struct.unpack_from("<H", d, 11)[0] & 2 for d in asked)
    assert b.controlRole == "pilot" and b.enabled


def test_a_reader_joined_anew_goes_on_with_its_new_key(tmp_path):
    _world, (a, *_), (b, _sb, _link) = pilot_and_reader(tmp_path)
    before = b._key
    silent_and_joined_again(b)
    turn(b)
    assert b.controlRole == "reader" and b._status and b._key != before and b._former is None
    assert a.controlRole == "pilot"


def test_a_former_reader_says_no_flight_of_its_own_while_the_pilot_is_awaited(tmp_path, monkeypatch):
    a, _shell, link = station(tmp_path, World(), "ПК А", b"a" * 32, 0x11)
    a._devices.activeId = "cam"
    a._ensure()
    said = []
    real = ca.build_status_request
    monkeypatch.setattr(ca, "build_status_request", lambda *x, **k: (said.append(k), real(*x, **k))[1])
    a._ask_status()
    assert said[-1]["flight"] is True
    a._reader_left = (a._device, time.monotonic())
    a._telemetry.telemetry = {}
    a._ask_status()
    assert said[-1]["flight"] is False and said[-1]["follow_port"] == 0 and said[-1]["pause_video"] is False


def test_a_drone_left_in_the_air_is_given_once_it_landed(tmp_path):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._send_frame()
    a._telemetry.telemetry = {"armed": True}
    home(a)
    assert a._left == a._device and not a.pause_video(), "in the air: not «at home»"
    a._telemetry.telemetry = {"armed": False}
    turn(a)
    assert a.pause_video() and world.agent.home, "landed and disarmed"
    b._open_at = -1e9
    turn(b)
    turn(b)
    assert world.agent.pilot == b._me() and b.controlRole == "pilot"
    turn(a)
    assert a.controlRole == "reader" and a.reports.written == [], "nobody flew it: no takeover"


@pytest.mark.parametrize("armed", (True, None))
def test_a_drone_left_in_the_air_and_taken_is_told_and_reported(tmp_path, armed):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._send_frame()
    a._telemetry.telemetry = {"armed": armed}
    if armed is None:
        a._arm_word = ("", None, 0.0)  # its data are gone and «disarmed» was not its last word
    home(a)
    assert not a.enabled and a._left == a._device, "«Вийти» in the air"
    world.agent._to(b._me())
    turn(a)
    assert a.controlRole == "reader" and a.message.startswith("Керування забрала")
    assert [w[2]["control"]["why"] for w in a.reports.written] == ["takeover-out"]


def test_the_id_for_the_videos_push_never_makes_a_secret(tmp_path):
    a, *_ = station(tmp_path, World(), "ПК А", b"a" * 32, 0x11)
    assert a.own_id() == ca.owner_of(b"a" * 32) == a._me()
    a._secret = None
    a._vault.delete(ca.RESUME_SECRET)
    assert a.own_id() == "" and a._vault.get(ca.RESUME_SECRET) is None, "asked from a worker thread"


def test_a_station_on_its_home_screen_never_opens(tmp_path):
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    b._devices.activeId = ""
    home(a)
    link_b.sent.clear()
    b._open_at = -1e9
    b._open_say()
    assert not [d for d in link_b.sent if d[3] == ca.OPEN_KIND] and world.agent.pilot == a._me()


def test_an_armed_drone_stays_with_who_left_it(tmp_path):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    home(a)
    world.agent.home, world.agent.armed = True, True
    b._open_at = -1e9
    turn(b)
    assert world.agent.pilot == a._me() and b.controlRole == "reader"


def on_the_line(world, a, b, seconds):
    """The pilot's station talks to the agent all the time and sends no channels (its radio is off, or its home screen)."""
    for _ in range(seconds):
        world.now += 1
        for station_ in (a, b):
            station_._ask_status()
            station_._read_answers()


@pytest.mark.parametrize("own_word", (True, False))
def test_a_pilot_on_the_line_that_does_not_steer_may_be_relieved(tmp_path, own_word):
    """Audit 2026-12-31, M2. An older agent does not say it: there everything stays as it was."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    world.agent.says_steer = own_word
    a._send_frame()
    on_the_line(world, a, b, 12)
    assert not b.canTakeOver and a.idleNote == ""
    assert b.pilotState == ("не керує 12 с" if own_word else "")
    b._claim_now(ca.TAKE_KIND)  # even forced
    b._claim["until"] = time.monotonic() - 1
    on_the_line(world, a, b, 1)
    assert world.agent.pilot == a._me() and "знову на зв’язку" in b.message, "it does not steer: not said that it does"
    on_the_line(world, a, b, 6)
    assert not b.canTakeOver and a.idleNote == "", "19 s"
    on_the_line(world, a, b, 2)
    assert b.pilotSilentS < 3 and b.canTakeOver == own_word
    assert b.pilotState == ("не керує 21 с" if own_word else "")
    assert bool(a.idleNote) == own_word, "the pilot is told that another station may take the drone"
    assert b.idleNote == "", "never to the one that only looks"
    b._claim_now(ca.TAKE_KIND)
    b._read_answers()
    assert (b.controlRole == "pilot") == own_word
    a._ask_status()
    a._read_answers()
    assert (a.controlRole == "reader") == own_word and a.idleNote == ""


def test_a_radio_that_returns_at_18_s_keeps_the_drone(tmp_path):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._send_frame()
    on_the_line(world, a, b, 18)
    assert not b.canTakeOver and b.pilotState == "не керує 18 с"
    a._send_frame()
    on_the_line(world, a, b, 10)
    assert not b.canTakeOver and a.idleNote == ""
    b._claim_now(ca.TAKE_KIND)
    b._read_answers()
    assert world.agent.pilot == a._me() and b.controlRole == "reader"


def test_an_idle_pilot_whose_station_goes_silent_too(tmp_path):
    """One time for both (owner 2026-12-31): the last channels are the older ones, so they end it, and are named."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)

    def alone(seconds):
        world.now += seconds
        b._ask_status()
        b._read_answers()

    a._send_frame()
    on_the_line(world, a, b, 12)
    alone(7)
    assert not b.canTakeOver
    alone(1)
    assert b.canTakeOver and b.pilotState == "не керує 20 с", "«мовчить 8 с» would not say why"


def test_a_pilot_that_steers_is_never_relieved(tmp_path):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._send_frame()
    on_the_line(world, a, b, 32)
    assert b.canTakeOver
    a._send_frame()
    on_the_line(world, a, b, 1)
    assert not b.canTakeOver and a.idleNote == ""
    b._claim_now(ca.TAKE_KIND)
    b._read_answers()
    assert b.controlRole == "reader" and world.agent.pilot == a._me()


@pytest.mark.parametrize(
    "telemetry", ({"linkQuality": 98, "provider": "MSP"}, {"rssi": 200, "rssiSource": "RC_CHANNELS"})
)
def test_a_drone_flown_with_its_own_receiver_is_not_offered(tmp_path, telemetry):
    """Its pilot sends nothing through the camera at all: only the whole station's silence counts, as before."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._send_frame()
    for one in (a, b):
        one._telemetry.telemetry = {**one._telemetry.telemetry, **telemetry}
    on_the_line(world, a, b, 32)
    assert not b.canTakeOver and a.idleNote == "" and b.pilotState == ""


def test_a_pilot_that_never_steered_through_the_camera_keeps_the_drone(tmp_path):
    """It may fly with a radio of its own whose receiver says nothing of itself (SBUS), and only watch through the station."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    on_the_line(world, a, b, 32)
    assert not b.canTakeOver and a.idleNote == "" and not a.command_watch().get("mayTake")
    b._claim_now(ca.TAKE_KIND)
    b._claim["until"] = time.monotonic() - 1
    on_the_line(world, a, b, 6)
    assert world.agent.pilot == a._me() and b.controlRole == "reader"
    for _ in range(21):  # its station gone altogether
        world.now += 1
        b._ask_status()
        b._read_answers()
    assert b.canTakeOver


def test_a_lost_claim_does_not_say_that_the_pilot_steers(tmp_path):
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    a._send_frame()
    on_the_line(world, a, b, 32)
    handle = world.agent.handle
    world.agent.handle = lambda data: None if data[3] == ca.TAKE_KIND else handle(data)
    b._claim_now(ca.TAKE_KIND)
    b._claim["until"] = time.monotonic() - 1
    on_the_line(world, a, b, 1)
    assert "не дійшов до камери" in b.message and "керує" not in b.message
    a._send_frame()
    b._claim_now(ca.TAKE_KIND)
    b._claim["until"] = time.monotonic() - 1
    on_the_line(world, a, b, 1)
    assert "знову керує" in b.message


def test_leaving_the_flight_says_that_another_station_may_take_the_drone(tmp_path):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._devices.activeId = a._device
    on_the_line(world, a, b, 1)
    assert "Через 20 с" not in a.leaveWarning and "Якщо закрити станцію, через 20 с" in a.leaveWarning
    a._send_frame()  # it has steered: the agent counts the channels too
    on_the_line(world, a, b, 1)
    said = "Через 20 с дрон зможе забрати інша станція групи."
    assert said in a.leaveWarning
    a._status["slots"]["readers"] = []
    assert a.leaveWarning and "інша станція" not in a.leaveWarning


def test_with_an_older_agent_only_a_closed_station_gives_the_drone_away(tmp_path):
    """It counts any packet, and this station asks on after «Вийти»."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._devices.activeId = a._device
    world.agent.says_steer = False
    on_the_line(world, a, b, 1)
    assert "Якщо закрити станцію, через 20 с" in a.leaveWarning


def test_with_nobody_watching_the_pilot_is_not_told_anything(tmp_path):
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a._send_frame()
    on_the_line(world, a, b, 32)
    assert a.idleNote and a.command_watch()["mayTake"]
    a._status["slots"]["readers"] = []
    assert a.idleNote == ""


def test_an_older_answer_never_brings_the_former_pilot_back(tmp_path):
    """Audit 2026-12-31, K1: two answers changed places on the way."""
    world, (a, _sa, link_a), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    b._ask_status()
    late = link_b.answers.pop()  # «A steers», on its way for long
    a.offerTo(b._me())
    b._ask_status()
    b._read_answers()
    b.acceptOffer()
    b._read_answers()
    assert b.controlRole == "pilot"
    link_b.answers.append(late)
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled
    a._ask_status()
    a._read_answers()
    assert a.controlRole == "reader"


def test_a_late_answer_to_a_hello_never_brings_the_former_pilot_back(tmp_path):
    """The same, tagged with the key itself: the camera was silent for a moment and «hello» had asked it."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    b._ask_status()
    late = link_b.answers.pop()
    b._start = (b._key, "ab" * 16, ca.start_key(b._key, "ab" * 16))  # from here its packets have the start's own key
    world.agent.slots[b._me()]["key"] = b._wire()
    b._hello_seqs = [b._seq]
    a.offerTo(b._me())
    b._ask_status()
    b._read_answers()
    b.acceptOffer()
    b._read_answers()
    assert b.controlRole == "pilot"
    link_b.answers.append(late)
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled


def test_after_the_cameras_agent_took_the_controls_the_station_still_sees_who_steers(tmp_path):
    """The «take» is answered with the new key but carries a number of the old key's count, here an hour ahead."""
    world, (a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    a._seq = 3_600_000
    a._ask_status()
    a._read_answers()
    seq, key = a._next_seq(), b"\x77" * 16
    world.agent.slots[a._me()].update(key=key, seq=0)
    taking = {"packet": b"", "seq": seq, "key": key, "link": a._fc_conf, "failsafe": "stop", "control": True}
    a._take, a._take_seq = {**taking, "until": time.monotonic() + 3}, seq

    def answer():
        lines = world.agent._lines(world.now).encode()
        return status_bytes(seq, metrics=lines, key=key, fec=(0, 16, 0, 0, 0, 0), state=1)

    link_a.answers.append(answer())
    a._read_answers()
    assert a._take is None and a.enabled
    a._send_frame()
    again = answer()  # it was asked several times: a second answer, late
    on_the_line(world, a, b, 32)
    assert a.idleNote and a.stations
    b._claim_now(ca.TAKE_KIND)
    b._read_answers()
    on_the_line(world, a, b, 1)
    assert a.controlRole == "reader" and not a.enabled
    link_a.answers.append(again)
    a._read_answers()
    assert a.controlRole == "reader" and not a.enabled, "the late second answer brings nothing back"


def test_an_offer_that_ran_out_is_taken_back_at_the_agent_too(tmp_path):
    """Audit 2026-12-31, K2: the agent counts from the offer's arrival, so there it still stood."""
    world, (a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    a.offerTo(b._me())
    b._ask_status()
    b._read_answers()
    assert b.offerFrom
    a._offer["until"] = time.monotonic() - 1
    a._ask_status()
    a._read_answers()
    assert "не прийняла" in a.message and world.agent.offer is None
    b._claim_now(ca.ACCEPT_KIND)  # pressed in that very moment
    assert world.agent.pilot == a._me()
    # The word that it is over was lost: repeated, as after «Скасувати».
    world.agent.offer = (b._me(), world.now + 5)
    a._offer_sent_at -= 2
    a._ask_status()
    a._read_answers()
    a._ask_status()
    assert world.agent.offer is None


def claims(link):
    return [d for d in link.sent if d[3] in (ca.ACCEPT_KIND, ca.TAKE_KIND)]


@pytest.mark.parametrize(
    "kind, question",
    [(ca.ACCEPT_KIND, False), (ca.TAKE_KIND, False), (ca.TAKE_KIND, True)],  # «Прийняти» never asks
)
def test_a_lost_claim_is_sent_again_and_never_after_it_was_given_up(tmp_path, kind, question):
    """Audit 2026-12-31, K3."""
    world, (a, _sa, link_a), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    if kind == ca.ACCEPT_KIND:
        a.offerTo(b._me())
    else:
        world.cut[id(link_a)] = True
        world.now += 21
    b._ask_status()
    b._read_answers()
    real, lost = world.agent.handle, []
    world.agent.handle = lambda d: lost.append(d) if d[3] == kind else real(d)
    if question:  # taken by a second press: the question still stands, and holds nothing up
        b._telemetry.telemetry = {"armed": None, "rcChannels": None, "fcSwitches": None, "provider": "MAVLink"}
        b._claim_now(kind)
        b._asked = (b._asked[0], b._asked[1] - 2)
    b._claim_now(kind)
    b._read_answers()
    assert len(claims(link_b)) == 1, "not twice in the same moment"
    b._claim["at"] -= 1
    b._ask_status()
    b._read_answers()
    assert len(claims(link_b)) == 2 and b.controlRole == "reader" and b._claim
    # Given up only on the word of an answer to something sent after the last claim.
    b._claim["until"] = time.monotonic() - 1
    b._claim["at"] -= 1
    before = b._claim["seq"]
    b._role_from({**b._status, "seq": before - 1})
    assert b._claim, "an answer older than the claim says nothing about it"
    b._role_from({**b._status, "seq": before + 1}, counted=False)
    assert b._claim, "nor does the answer to a «hello»"
    b._ask_status()
    b._read_answers()
    assert b._claim is None and "вда" in b.message and len(claims(link_b)) == 2, "nothing sent after the time ran out"
    for late in lost:
        real(late)  # the lost ones come after all
    assert world.agent.pilot == a._me(), "never the pilot after «не вдалося»"


@pytest.mark.parametrize("kind", (ca.ACCEPT_KIND, ca.TAKE_KIND))
def test_the_repeated_claim_makes_this_station_the_pilot(tmp_path, kind):
    world, (a, _sa, link_a), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    if kind == ca.ACCEPT_KIND:
        a.offerTo(b._me())
    else:
        world.cut[id(link_a)] = True
        world.now += 21
    b._ask_status()
    b._read_answers()
    world.cut[id(link_b)] = True
    b._claim_now(kind)
    world.cut[id(link_b)] = False
    b._claim["at"] -= 1
    b._send_frame()  # as its control thread does, all the time
    b._ask_status()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled


def test_a_lost_takeover_of_a_drone_in_its_failsafe_is_sent_again(tmp_path):
    """The motors run and the read-back shows the failsafe's own low ARM: looked at long enough before «Забрати»."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    b._actions.channels = [1500, 1500, 1000, 1500, 2000, 1000]

    def polled():
        now = time.monotonic()
        b._telemetry.telemetry = {
            "armed": True,
            "armedAt": now,
            "provider": "MSP",
            "fcSwitches": ARM5,
            "rcChannels": [1500, 1500, 1500, 1000, 1000, 1000],
            "rcChannelsAt": now,
        }
        b._ask_status()
        b._read_answers()

    a._send_frame()
    on_the_line(world, a, b, 32)
    polled()
    b._arm_apart_at = time.monotonic() - 5
    world.cut[id(link_b)] = True
    assert not b._claim_now(ca.TAKE_KIND) and b.handoverAsked  # its ARM reads low: a question, and a second press
    b._asked = (b._asked[0], b._asked[1] - 2)
    assert b._claim_now(ca.TAKE_KIND), b.message
    world.cut[id(link_b)] = False
    polled()
    b._claim["at"] -= 1
    b._send_frame()  # as its control thread does, all the time
    polled()
    assert len(claims(link_b)) == 2 and b.controlRole == "pilot"


def test_a_claim_is_not_repeated_when_the_drone_may_not_be_taken_any_more(tmp_path):
    world, (a, _sa, link_a), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    on_the_line(world, a, b, 32)
    world.cut[id(link_b)] = True
    b._claim_now(ca.TAKE_KIND)
    world.cut[id(link_b)] = False
    b._claim["at"] = time.monotonic()
    a._send_frame()  # the pilot steers again
    b._ask_status()
    b._read_answers()
    b._claim["at"] -= 1
    b._ask_status()
    assert len(claims(link_b)) == 1
    # The radio no longer matches the drone: not repeated either.
    world.agent.steer = world.now - 40
    b._claim["at"] = time.monotonic()
    b._ask_status()
    b._read_answers()
    b._actions.via = "joystick"
    b._claim["at"] -= 1
    b._ask_status()
    assert len(claims(link_b)) == 1


ARM5 = [
    {"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [[1700, 2100]]},
    {"channel": 5, "name": "ANGLE", "kind": "mode", "block": True},
]


def test_accept_is_refused_until_the_radio_matches_the_drone(tmp_path):
    """Audit 2.1.26 A1: the drone flies armed on A's radio; B's ARM switch is off. «Прийняти» would disarm it in the
    air: refused (and the hint says what to set) until B's ARM, mode and throttle are where the drone flies."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    # Betaflight / INAV name their channels roll, pitch, yaw, throttle, whatever the radio's order is (here AETR).
    flying = [1500, 1500, 1500, 1400, 1900, 1300, 1500, 1500]
    b._telemetry.telemetry = {"armed": True, "rcChannels": flying, "fcSwitches": ARM5, "provider": "MSP"}
    b._actions.channels = [1500, 1500, 1400, 1500, 1000, 1300, 1500, 1500]
    a.offerTo(ca.owner_of(b"b" * 32))
    b._ask_status()
    b._read_answers()
    assert b.offerFrom and "ARM" in b.handoverHint, "the live hint while the offer waits"
    b.acceptOffer()
    b._read_answers()
    assert b.controlRole == "reader" and not b.enabled and "ARM" in b.message
    assert not [d for d in link_b.sent if d[3] in (1, ca.ACCEPT_KIND)], "no channels, no accept went out"
    b._actions.channels = [1500, 1500, 1000, 1500, 1900, 1300, 1500, 1500]
    b._ask_status()
    b._read_answers()
    assert "Газ" in b.handoverHint
    b._actions.channels = [1500, 1500, 1400, 1500, 1900, 1300, 1500, 1500]
    b._ask_status()
    b._read_answers()
    assert b.handoverHint == ""
    b.acceptOffer()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled


@pytest.mark.parametrize("held", [988, 1500])
def test_a_second_press_accepts_a_drone_whose_knob_this_radio_has_not(tmp_path, held):
    """Review of 98adfcdf: TUNE on channel 6 at 1300, B's radio sends one value there for ever."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    params = {"FLTMODE_CH": 8, **{f"RC{n}_OPTION": 0 for n in range(1, 17)}, "RC5_OPTION": 153, "TUNE": 4}
    flying = [1500, 1500, 1400, 1500, 1900, 1300, 1500, 1500]
    b._telemetry.telemetry = {
        **{"armed": True, "rcChannels": flying, "rcHeld": flying, "rcReceived": 8, "provider": "MAVLink"},
        **{"fcSwitches": fc_switches.ardupilot_switches(params), "fcSwitchesKnown": True, "fcArmNamed": True},
    }
    b._actions.channels = [*flying[:5], held, *flying[6:]]
    a.offerTo(ca.owner_of(b"b" * 32))
    b._ask_status()
    b._read_answers()
    assert b.offerFrom and b.handoverAsk and "(канал 6)" in b.handoverHint
    b.acceptOffer()
    b.acceptOffer()  # a double click
    assert b.handoverAsked and b.controlRole == "reader"
    assert not [d for d in link_b.sent if d[3] in (1, ca.ACCEPT_KIND)], "asked: no channels, no accept went out"
    b._asked = (b._asked[0], b._asked[1] - 1.2)
    b._ask_status()
    b._read_answers()
    assert b.handoverAsked, "the same question with the next answer of the camera"
    b.acceptOffer()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled and world.agent.pilot == ca.owner_of(b"b" * 32)


def test_an_old_disarmed_does_not_hold_the_drone_just_taken(tmp_path):
    """The pilot took off and the arm state stopped coming, the channels did not: B's last word is «disarmed», which was
    never about A's flight. Its ARM is up as the drone's: held «until ARM is off» the drone would get no frame at all."""
    world, (a, *_), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    flying = [1500, 1500, 1500, 1400, 1900, 1300, 1500, 1500]
    known = {"rcChannels": flying, "fcSwitches": ARM5, "provider": "MSP"}
    b._telemetry.telemetry = {**known, "armed": False}
    b._word_look()
    b._telemetry.telemetry = {**known, "armed": None}
    b._actions.channels = [1500, 1500, 1400, 1500, 1900, 1300, 1500, 1500]
    a.offerTo(ca.owner_of(b"b" * 32))
    b._ask_status()
    b._read_answers()
    assert b.handoverHint == "" and b._sure_ground()
    b.acceptOffer()
    assert not b._arm_look and [d for d in link_b.sent if d[3] == 1], "the channels go out at once, ARM up"


@pytest.mark.parametrize(
    "order, read",
    [
        # the radio's channel order (its throttle), the controller's read-back while it hovers at 1400, yaw centred
        ({"газ": 2}, ("MSP", [1500, 1500, 1500, 1400, 1900, 1300])),  # AETR
        ({"газ": 0}, ("MSP", [1500, 1500, 1500, 1400, 1900, 1300])),  # TAER: the drone's `map` knows it
        ({"газ": 2}, ("MAVLink", [1500, 1500, 1400, 1500, 1900, 1300])),  # raw, in the radio's order
        ({"газ": 0}, ("MAVLink", [1400, 1500, 1500, 1500, 1900, 1300])),
    ],
)
def test_the_handover_compares_throttle_with_throttle(tmp_path, order, read):
    """Audit 2.1.48 U1: with Betaflight / INAV the radio's throttle was compared with the drone's yaw."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    provider, flying = read
    b._telemetry.telemetry = {"armed": True, "rcChannels": flying, "fcSwitches": ARM5, "provider": provider}
    b._actions.throttleChannel = lambda: order["газ"]

    def hint(throttle):
        sticks = [1500] * 4
        sticks[order["газ"]] = throttle
        b._actions.channels = sticks + [1900, 1300]
        return b._ready_to_steer()

    assert hint(1400) == "" and "менше" in hint(1000) and "більше" in hint(1600)


MODE6 = {"channel": 5, "name": "ANGLE", "kind": "mode", "block": True}


@pytest.mark.parametrize("take", [False, True])
@pytest.mark.parametrize(
    "provider, idle", [("MSP", [1500, 1500, 1500, 885, 1675, 1500, 1500, 1500]), ("MAVLink", [0] * 8)]
)
def test_a_disarmed_drone_whose_pilot_has_no_radio_changes_hands(tmp_path, provider, idle, take):
    """Two PCs, 2026-12-31: nobody gave channels, so the controller read back its own start values and B's ANGLE switch
    could match them in no position. An ARM switch left on is refused still."""
    world, (a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    b._telemetry.telemetry = {
        "armed": False,
        "rcChannels": idle,
        "fcSwitches": ARM5 + [MODE6],
        "fcSwitchesKnown": True,
        "provider": provider,
    }
    if take:
        world.cut[id(link_a)] = True
        world.now += 21
    else:
        a.offerTo(ca.owner_of(b"b" * 32))
    go = b.takeOver if take else b.acceptOffer

    def look(arm, mode):
        b._actions.channels = [1500, 1500, 988, 1500, arm, mode, 1500, 1500]
        b._ask_status()
        b._read_answers()
        return b.handoverHint

    assert "вимкніть його" in look(2012, 988)
    go()
    b._read_answers()
    assert b.controlRole == "reader" and not b.enabled
    assert look(988, 2012) == "" and look(988, 988) == ""
    go()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled


def test_an_old_disarmed_is_not_the_ground(tmp_path):
    """The read-back goes on, the arm state stopped coming: the drone may have taken off since."""
    world, _a, (b, *_) = pilot_and_reader(tmp_path)
    base = time.monotonic() - 102
    telemetry = {
        "armed": False,
        "rcChannels": [1500, 1500, 1500, 1400, 1900, 1900],
        "fcSwitches": ARM5 + [MODE6],
        "provider": "MSP",
        "armedAt": base + 100.0,
        "armedSaid": False,
        "rcChannelsAt": base + 98.8,
    }
    b._actions.channels = [1500, 1500, 988, 1500, 988, 988]
    b._telemetry.telemetry = telemetry
    assert b._ready_to_steer() == ""
    b._telemetry.telemetry = {**telemetry, "rcChannelsAt": base + 100.5}
    assert b._ready_to_steer() == ""
    b._telemetry.telemetry = {**telemetry, "rcChannelsAt": base + 102.0}
    assert "ARM" in b._ready_to_steer()
    b._actions.channels = [1500, 1500, 1400, 1500, 1900, 1900]
    assert "Зачекайте" in b._ready_to_steer(), "the last word was «off»: a raised ARM waits for a new one"


def test_a_drone_that_may_have_armed_this_moment_is_not_the_ground(tmp_path):
    """The pilot arms while the offer waits: the channels say it before the arm state does. A Betaflight that keeps the
    lost pilot's ARM switch is told apart by its next «disarmed»."""
    world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a.offerTo(ca.owner_of(b"b" * 32))
    b._actions.channels = [1500, 1500, 988, 1500, 988, 988]

    def look(arm, said, read):
        b._telemetry.telemetry = {
            "armed": False,
            "rcChannels": [1500, 1500, 1500, 1000, arm, 1500],
            "fcSwitches": ARM5 + [MODE6],
            "provider": "MSP",
            "armedAt": said,
            "rcChannelsAt": read,
        }
        b._ask_status()
        b._read_answers()
        return b.handoverHint

    assert look(1000, 100.0, 100.2) == ""
    assert "Зачекайте" in look(1900, 100.0, 100.4)
    b.acceptOffer()
    b._read_answers()
    assert b.controlRole == "reader" and "Зачекайте" in b.message
    assert "Зачекайте" in look(1900, 100.5, 100.4), "a controller arms a moment after the switch"
    assert look(1900, 101.6, 101.6) == "", "«disarmed» long after it: a switch held since a lost link"
    assert look(1900, 102.0, 102.2) == "", "and it stays so with every newer read-back"
    assert look(1000, 102.0, 102.4) == "" and look(1900, 102.0, 102.6) != "", "switched on anew: looked at anew"


def test_an_ardupilot_whose_switches_are_not_read_yet_says_wait(tmp_path):
    world, _a, (b, *_) = pilot_and_reader(tmp_path)
    b._actions.channels = [1500, 1500, 988, 1500, 988, 988]
    for known, words in ((False, "ще читає"), (None, "не каже")):  # ArduPilot; PX4
        b._telemetry.telemetry = {"armed": False, "rcChannels": [0] * 8, "fcSwitches": None, "fcSwitchesKnown": known}
        assert words in b._ready_to_steer()


def test_an_ardupilots_own_messages_say_the_motors_may_have_just_changed(tmp_path):
    """From MAVLink's bytes to «Прийняти»: its heartbeat is 1 s apart, its channels come faster. The switch moved, the next
    heartbeat not here yet: taking the drone could arm one that has just disarmed, or stop the motors in the air."""
    from types import SimpleNamespace as N
    from unittest.mock import patch

    from mavlink_runtime import MavlinkWorker

    _world, _a, (b, *_) = pilot_and_reader(tmp_path)

    def look(said, arms, mine, now, kind=ca.ACCEPT_KIND, apart=None):
        """``said``: (when, armed) of one heartbeat; ``arms``: (when, ARM's channel) of each RC_CHANNELS after it."""
        worker = MavlinkWorker("udpin:127.0.0.1:0", 115200)

        def feed(at, kind, **fields):
            message = N(get_type=lambda: kind, get_srcSystem=lambda: 1, get_srcComponent=lambda: 1, **fields)
            with (
                patch.object(worker, "_account", return_value=True),
                patch("mavlink_runtime.time.monotonic", return_value=at),
            ):
                worker._handle(message)

        for n in range(1, 17):
            feed(99, "PARAM_VALUE", param_id=f"RC{n}_OPTION", param_value=153 if n == 5 else 0)
        feed(99, "PARAM_VALUE", param_id="FLTMODE_CH", param_value=6)
        at, armed = said
        base = 128 if armed else 0
        feed(at, "HEARTBEAT", base_mode=base, custom_mode=0, type=2, autopilot=3, system_status=3, mavlink_version=3)
        for at, arm in arms:
            channels = [1500, 1500, 1000, 1500, arm, 1000, 1000, 1000] + [0] * 10
            feed(at, "RC_CHANNELS", rssi=255, chancount=8, **{f"chan{i}_raw": v for i, v in enumerate(channels, 1)})
        with patch("mavlink_runtime.time.monotonic", return_value=now):
            b._telemetry.telemetry = {**worker._snapshot(), "provider": "MAVLink"}
        assert b._telemetry.telemetry["fcSwitchesKnown"] is True and b._telemetry.telemetry["armed"] is armed
        b._actions.channels = [1500, 1500, 1000, 1500, mine, 1000, 1000, 1000]
        b._arm_apart_at = apart
        with patch("camera_agent.time.monotonic", return_value=now):
            return b._ready_to_steer(kind)

    assert "Зачекайте" in look((100, True), [(100.1, 2000), (100.4, 1000)], 2000, 100.5), "landed: B's ARM is up"
    assert "Зачекайте" in look((100, False), [(100.1, 1000), (100.6, 2000)], 1000, 100.7), "the pilot arms"
    assert look((100, False), [(100.1, 1000), (102.8, 2000)], 1000, 102.9) != "", "its heartbeats got lost"
    assert look((100, True), [(100.1, 2000)], 2000, 100.5) == ""
    assert look((100, False), [(100.1, 1000)], 1000, 100.5) == ""
    assert "вимкніть його" in look((100, False), [(100.1, 1000)], 2000, 100.5)
    # Joined with the motors on, the ARM switch read low: nobody here saw why (the stick's case: test_handover_table.py).
    for kind in (ca.ACCEPT_KIND, ca.TAKE_KIND):
        joined = (103, True), [(103.5, 1000)]
        for mine in (1000, 2000):
            assert "«ARM» (канал 5): у дрона внизу" in look(*joined, mine, 103.9, kind=kind, apart=100)


def test_a_question_is_answered_by_a_second_press(tmp_path):
    """Fourth review of PR 1085: what nobody can know must not lock the drone out; the person decides, by two presses. Fifth:
    the first one counts while the same window is open and no switch has moved, on this radio or on the drone."""
    world, (_a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    read = {"armed": None, "rcChannels": None, "fcSwitches": None, "provider": "MAVLink"}
    mine = [1500, 1500, 1000, 1500, 1900, 1300]
    b._telemetry.telemetry, b._actions.channels = read, mine

    def look():
        b._ask_status()
        b._read_answers()

    def later(seconds):
        b._asked = (b._asked[0], b._asked[1] - seconds)
        look()

    world.cut[id(link_a)] = True
    world.now += 21
    look()
    question = b.handoverHint
    assert b.handoverAsk and not b.handoverAsked and "ще раз" in question
    b.takeOver()
    assert b.handoverAsked and b.controlRole == "reader" and b._claim is None
    b.takeOver()
    assert b._claim is None, "a double click is no answer"
    held = {**read, "rcHeld": [0] * 5 + [1300]}
    for telemetry, channels, why in (
        (read, [*mine[:4], 1000, 1300], "another switch on this radio"),
        (read, [*mine[:5], 1400], "a flight mode, in the same third of its way"),
        (held, mine, "the drone's"),
    ):
        b._telemetry.telemetry, b._actions.channels = telemetry, channels
        later(1.2)
        assert not b.handoverAsked, why
        b.takeOver()
        assert b.handoverAsked and b._claim is None
        b._telemetry.telemetry, b._actions.channels = read, mine
        b._asked = (b._asked[0], b._asked[1] - 1.2)
        b.takeOver()  # moved, and pressed before the next status answer
        assert b.handoverAsked and b._claim is None, why
    b.forgetAsked()  # «Ні», or the window closed
    assert not b.handoverAsked
    b.takeOver()
    assert b.handoverAsked and b._claim is None, "opened anew: asked anew"
    later(ca.ASKED_S + 1)  # past the limit, not on it: the clock of Windows goes in steps of 16 ms
    assert not b.handoverAsked, "pressed once long ago"
    b.takeOver()
    later(1.2)
    b.takeOver()
    assert not b.handoverAsked
    look()
    assert b.controlRole == "pilot" and b.enabled


def test_the_question_about_the_last_throttle_outlives_a_trembling_stick(tmp_path):
    """An ArduPilot without a receiver that may fly on with the last throttle: two presses take it, no dead end."""
    world, (_a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    channels = [1500, 1500, 1600, 1500, 2012] + [988] * 11
    arm = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [(1200, 2201)]}]
    b._telemetry.telemetry = {
        **{"armed": True, "rcChannels": channels, "rcHeld": channels, "rcReceived": 0, "provider": "MAVLink"},
        **{"fcSwitches": arm, "fcSwitchesKnown": True, "fcArmNamed": True, "fcFailsafe": "fs-thr"},
    }
    world.cut[id(link_a)] = True
    world.now += 21
    for throttle, step in ((1000, 0), (1012, 1.2), (995, 1.2)):
        b._actions.channels = [1500, 1500, throttle, 1500, *channels[4:]]
        b._ask_status()
        b._read_answers()
        assert b.controlRole == "reader" and b.handoverAsk and "останній у дрона (1600)" in b.handoverHint
        assert b.handoverAsked is bool(step)
        if step == 0:
            b.takeOver()
        b._asked = (b._asked[0], b._asked[1] - 1.2)
    b.takeOver()
    b._ask_status()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled


def test_a_throttle_moved_further_away_is_asked_about_again(tmp_path):
    """Ninth review: agreed at 1450 against the drone's 1600, and taken at 1000. Further away is a new question, once; nearer
    or trembling is the same one."""
    world, (_a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    channels = [1500, 1500, 1600, 1500, 2012] + [988] * 11
    arm = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [(1200, 2201)]}]
    b._telemetry.telemetry = {
        **{"armed": True, "rcChannels": channels, "rcHeld": channels, "rcReceived": 0, "provider": "MAVLink"},
        **{"fcSwitches": arm, "fcSwitchesKnown": True, "fcArmNamed": True, "fcFailsafe": "fs-thr"},
    }
    world.cut[id(link_a)] = True
    world.now += 21

    def press(throttle, look=True):
        b._actions.channels = [1500, 1500, throttle, 1500, *channels[4:]]
        if look:
            b._ask_status()
            b._read_answers()
        if b._asked:
            b._asked = (b._asked[0], b._asked[1] - 1.2)
        b.takeOver()
        return b._claim is not None

    assert not press(1450)
    for look, throttle in ((True, 1000), (False, 880)):  # also pressed before the next status answer
        assert not press(throttle, look) and b.handoverAsked, throttle
    b._actions.channels[2] = 892
    assert b._same_ask(b._asked[0], b._ask_key(ca.TAKE_KIND, b._ready_to_steer(ca.TAKE_KIND)))
    assert press(1300), "nearer: the same question, answered"


def a_drone_left_alone(tmp_path):
    """A Copter without a receiver whose pilot is gone: ARM on channel 5, a slider on 7, a knob without a name on 6."""
    world, (_a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    world.cut[id(link_a)] = True
    world.now += 21
    arm = {"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [(1200, 2201)]}
    slider = {"channel": 6, "name": "функція 201", "kind": "mode", "block": True, "slide": True, "ground": True}
    about = {
        **{"armed": True, "rcReceived": 0, "provider": "MAVLink", "fcSwitches": [arm, slider], "fcUnnamed": [5]},
        **{"fcSwitchesKnown": True, "fcArmNamed": True, "fcFailsafe": "fs-thr"},
    }

    def see(mine, drone, look=True):
        b._telemetry.telemetry = {**about, "rcChannels": drone, "rcHeld": drone}
        b._actions.channels = mine
        if look:
            b._ask_status()
            b._read_answers()

    def press(mine, drone, look=True):
        """A press 1.2 s after the last one. → the drone is being taken"""
        see(mine, drone, look)
        if b._asked:
            b._asked = (b._asked[0], b._asked[1] - 1.2)
        b.takeOver()
        return b._claim is not None

    return b, see, press


def with_at(channel, value):
    channels = [1500, 1500, 1600, 1500, 2012, 1400, 1400] + [988] * 9
    channels[channel] = value
    return channels


TREMBLES = [
    (5, 1700),
    (6, 1700),
    (2, 1000),
    (5, 1500),
    (6, 1500),
    (2, 1700),
]  # the last three: at the edge of «the same»


@pytest.mark.parametrize("side", ["radio", "drone", "both"])
@pytest.mark.parametrize("channel, value", TREMBLES)
def test_a_question_outlives_a_value_that_trembles(tmp_path, channel, value, side):
    """Review of PR 1107: 1700 and 1701 were two questions, and no press of 30 s took the drone."""
    b, see, press = a_drone_left_alone(tmp_path)
    theirs = with_at(0, 1500)[channel]

    def now(n):
        mine, drone = with_at(channel, value), with_at(0, 1500)
        mine[channel] += (n % 2) * (side != "drone")
        drone[channel] = theirs - (n % 2 if side == "drone" else (n // 2) % 2 if side == "both" else 0)
        return mine, drone

    assert not press(*now(1)) and b.handoverAsk and b.handoverAsked
    for n in range(2, 10):
        see(*now(n))
        assert b.handoverAsked, n
    assert press(*now(10), look=False), b.handoverHint


@pytest.mark.parametrize("look", [True, False])
@pytest.mark.parametrize(
    "first, then",
    [
        ({5: 1700}, {5: 1740}),  # the knob was turned
        ({5: 1700}, {5: 1700, 6: 1700}),  # one more channel
        ({5: 1501}, {5: 1501, 6: 1501}),  # ... of two that tremble at the edge: 1 µs adds it
        ({5: 1700}, {5: 1700, 2: 1000}),  # the throttle as well
        ({2: 1750}, {2: 1450}),  # the throttle as far, on the other side
        ({2: 1450}, {2: 1300}),
    ],
)
def test_a_yes_to_one_picture_is_none_to_another(tmp_path, first, then, look):
    b, _see, press = a_drone_left_alone(tmp_path)
    drone = with_at(0, 1500)
    before, after = ([places.get(ch, us) for ch, us in enumerate(drone)] for places in (first, then))
    if first == {5: 1501}:
        before[6] = 1500
    assert not press(before, drone) and b.handoverAsked
    assert not press(after, drone, look) and b.handoverAsked, "asked anew"
    assert press(after, drone), "and answered"


def test_the_drones_switch_that_moved_is_asked_about_again(tmp_path):
    b, _see, press = a_drone_left_alone(tmp_path)
    mine = with_at(5, 1700)
    assert not press(mine, with_at(0, 1500)) and not press(mine, with_at(5, 1300)) and press(mine, with_at(5, 1300))


def test_a_pilot_who_came_back_ends_the_question(tmp_path):
    b, see, press = a_drone_left_alone(tmp_path)
    mine, drone = with_at(5, 1700), with_at(0, 1500)
    assert not press(mine, drone) and b.handoverAsked
    b._may_be_taken = lambda: False
    see(mine, drone)
    assert not b.canTakeOver and not b.handoverAsked


@pytest.mark.parametrize("step", [-60, 60])
def test_a_throttle_that_creeps_is_measured_from_the_press(tmp_path, step):
    """Small steps away add up; towards the drone's they never ask again."""
    _world, _pilot, (b, *_) = pilot_and_reader(tmp_path)
    b._telemetry.telemetry, b._actions.channels = {"rcChannels": None}, [1500] * 5
    keys = []
    for gap in (200, 200 - step, 200 - 2 * step):
        why = ca.arm_block.Ask("?")
        why.gap = gap
        keys.append(b._ask_key(ca.TAKE_KIND, why))
    assert b._same_ask(keys[0], keys[1]) and b._same_ask(keys[0], keys[2]) is (step > 0)


@pytest.mark.parametrize("named", [False, True])
def test_a_claim_that_waits_looks_at_the_same_channels_as_the_press(tmp_path, named):
    """«Прийняти» without a receiver looks at the values only when every switch is named: while the claim waits, too."""
    _world, _pilot, (b, *_) = pilot_and_reader(tmp_path)
    arm = [{"channel": 4, "name": "ARM", "kind": "arm", "block": True, "armUs": [(1200, 2201)]}]
    modes = [{"channel": 5, "name": "режими польоту", "kind": "mode", "block": False, "six": True}]
    b._telemetry.telemetry = {
        **{
            "armed": False,
            "armedAt": 1.0,
            "rcChannels": [1500] * 4 + [2012, 988],
            "rcChannelsAt": 1.0,
            "rcReceived": 0,
        },
        **{"fcSwitches": arm + modes * named, "fcSwitchesKnown": named, "fcArmNamed": named, "provider": "MAVLink"},
    }
    b._claim, b._arm_apart_at = {"kind": ca.ACCEPT_KIND, "until": 0.0, "seq": 0, "at": 0.0, "agreed": None}, None
    b._match_look()
    assert (b._arm_apart_at is not None) is named


class AskedByMsp:
    """A Betaflight / INAV behind the station's own round of questions: one every 250 ms, its channels once in 3.5 s."""

    def __init__(self, world, b, monkeypatch, ranges, aux):
        import msp_runtime as mr

        begun, start = time.monotonic(), world.now
        monkeypatch.setattr(ca.time, "monotonic", lambda: begun + world.now - start)
        self.world, self.b, self.mr, self.lose = world, b, mr, 0
        self.msp = mr.MspRuntime(clock=time.monotonic)
        self.msp.start_polling()
        self.answers = {
            mr.MSP_FC_VARIANT: b"BTFL",
            mr.MSP_STATUS: struct.pack("<HHHIB", 250, 0, 1, 1, 0),
            mr.MSP_RC: struct.pack("<8H", 1500, 1500, 1500, 1000, *aux),
            mr.MSP_MODE_RANGES: b"".join(bytes(r) for r in ranges).ljust(80, b"\0"),
        }

    def go(self, seconds):
        from test_msp_runtime import response_v1

        for _ in range(round(seconds * 4)):
            self.world.now += 0.25
            command = self.msp.next_question()
            if command == self.mr.MSP_RC and self.lose:
                self.lose -= 1
            elif command in self.answers:
                self.msp.feed(response_v1(command, self.answers[command]))
            self.b._telemetry.telemetry = {**self.msp.telemetry, "provider": "MSP"}
            self.b._ask_status()
            self.b._read_answers()
            yield


ARM_ANGLE = [(0, 0, 32, 48), (1, 1, 32, 48)]


@pytest.mark.parametrize("lost", [0, 1])
@pytest.mark.parametrize("wait", [2, 5, 10])
@pytest.mark.parametrize("phase", [0, 1, 2, 3])
def test_the_second_press_outlives_a_round_of_msp_questions(tmp_path, monkeypatch, phase, wait, lost):
    """Sixth review of PR 1085: the channels were «not known» after 3 s, the next ones come after 3.5."""
    world, (_a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    drone = AskedByMsp(world, b, monkeypatch, ARM_ANGLE, [988, 2012, 1500, 1500])  # a failsafe: its ARM reads low
    b._actions.channels = [1500, 1500, 1000, 1500, 2012, 1988, 1488, 1500]
    world.cut[id(link_a)] = True
    list(drone.go(25 + phase))
    question = b.handoverHint
    assert b.handoverAsk and "«ARM» (канал 5): у дрона внизу" in question
    assert {b.handoverHint for _ in drone.go(15)} == {question}, "no flicker"
    b.takeOver()
    assert b.handoverAsked and b._claim is None
    drone.lose = lost
    for n, _ in enumerate(drone.go(wait)):
        b._actions.channels[6] = 1488 + n % 2 * 5  # a radio trembles over the edge of a place (1491)
        assert b.handoverAsked and b.handoverHint == question, n
    b.takeOver()
    assert b._claim is not None


@pytest.mark.parametrize("lost", [0, 1])
def test_a_round_of_msp_questions_never_changes_the_answer(tmp_path, monkeypatch, lost):
    world, _a, (b, *_) = pilot_and_reader(tmp_path)
    linked = [ARM_ANGLE[0], (0, 0, 0, 0), ARM_ANGLE[1]]
    drone = AskedByMsp(world, b, monkeypatch, linked, [2012, 2012, 1500, 1500])
    b._actions.channels = [1500, 1500, 1000, 1500, 2012, 2012, 1500, 1500]
    list(drone.go(30))
    for aux6, kinds in ((2012, {ca.ACCEPT_KIND: ""}), (988, {ca.ACCEPT_KIND: "(канал 6)", ca.TAKE_KIND: "(канал 6)"})):
        b._actions.channels[5] = aux6
        for kind, words in kinds.items():
            drone.lose = lost
            for _ in drone.go(20):
                why = b._ready_to_steer(kind)
                assert (words in why if words else why == "") and not isinstance(why, ca.arm_block.Ask), why


def test_another_drones_disarmed_is_forgotten_by_both_readers():
    from types import SimpleNamespace as N
    from unittest.mock import patch

    from mavlink_runtime import MavlinkWorker
    from msp_runtime import MspRuntime

    worker = MavlinkWorker("udpin:127.0.0.1:0", 115200)
    beat = dict(base_mode=0, custom_mode=0, type=2, autopilot=3, system_status=3, mavlink_version=3)
    message = N(get_type=lambda: "HEARTBEAT", get_srcSystem=lambda: 1, get_srcComponent=lambda: 1, **beat)
    with patch.object(worker, "_account", return_value=True):
        worker._handle(message)
    assert worker._snapshot()["armed"] is False
    worker.forget_controller()
    assert worker._snapshot()["armed"] is None and worker._snapshot()["armedAt"] is None

    msp = MspRuntime(clock=lambda: 50.0)
    msp._values.update(armed=False, rcChannels=[1500] * 8)
    msp._updated.update(armed=50.0, rcChannels=50.0)
    msp._last_frame = 50.0
    assert msp.telemetry["armed"] is False and msp.telemetry["rcChannels"]
    msp.start_polling(same_controller=True)
    assert msp.telemetry["armed"] is False, "the same drone: a new stream only"
    msp.start_polling(same_controller=False)
    assert msp.telemetry["armed"] is None and not msp.telemetry.get("rcChannels")


def test_a_drone_that_names_nothing_and_reads_nothing_back_is_refused_and_told_so(tmp_path):
    """Any switch may be its ARM, at either end: never blind, and no promise that waiting helps."""
    _world, _a, (b, *_) = pilot_and_reader(tmp_path)
    b._telemetry.telemetry = {"armed": False}
    for arm in (988, 2012):
        b._actions.channels = [1500, 1500, 988, 1500, arm, 988]
        assert "на землі не можна" in b._ready_to_steer()


def test_a_drone_that_may_have_disarmed_this_moment_is_not_the_air(tmp_path):
    """A landed and switched ARM off; B's ARM is up, as the hint told it in the air: taking the drone now would arm it."""
    _world, (a, *_), (b, *_) = pilot_and_reader(tmp_path)
    a.offerTo(ca.owner_of(b"b" * 32))
    b._actions.channels = [1500, 1500, 1000, 1500, 1900, 1500]

    base = time.monotonic() - 102.6

    def look(armed, arm, said, read):
        b._telemetry.telemetry = {
            "armed": armed,
            "rcChannels": [1500, 1500, 1500, 1000, arm, 1500],
            "fcSwitches": ARM5 + [MODE6],
            "provider": "MSP",
            "armedAt": base + said,
            "rcChannelsAt": base + read,
        }
        b._ask_status()
        b._read_answers()
        return b.handoverHint

    assert look(True, 1900, 100.0, 100.2) == ""
    assert "Зачекайте" in look(True, 1000, 100.0, 100.4)
    assert "вимкніть його" in look(False, 1000, 100.5, 100.4), "it did disarm"
    assert look(True, 1900, 101.0, 101.2) == "" and "Зачекайте" in look(True, 1000, 101.0, 101.4)
    assert "Зачекайте" in look(True, 1000, 101.5, 101.4), "the motors stop a moment after the switch"
    assert "Зачекайте" in look(True, 1000, 102.4, 102.4)
    assert "не знає" in look(True, 1000, 102.6, 102.6), "still armed long after it: nobody saw why; the pilot flies on"


def test_a_reader_asks_the_flight_controller_itself_once_the_pilot_is_silent(tmp_path):
    """Nobody else asks a Betaflight / INAV then: with no arm state and no channels nobody could ever take the drone."""
    world, (_a, _sa, link_a), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    b.fc_start(lambda data: None)

    def asked():
        b._ask_status()
        b._read_answers()
        before = len(link_b.sent)
        done = (b.fc_ask(101), b.fc_ask_params([0]))
        return done, [d[3] for d in link_b.sent[before:]]

    _a._send_frame()
    world.cut[id(link_a)] = True
    world.now += 2
    assert asked() == ((False, False), []), "the pilot asks for everybody"
    world.now += 2
    assert asked() == ((True, True), [4, 4]) and not b.canTakeOver, "well before the 10 s"
    assert not b.fc_ask(200), "never a write"
    world.cut[id(link_a)] = False
    _a._ask_status()
    assert asked() == ((True, True), [4, 4]), "on the line, but it neither steers nor (its home screen) asks"
    _a._send_frame()
    assert asked() == ((False, False), []), "the pilot is back"
    b.fc_stop()


def test_take_is_refused_with_the_arm_switch_off_but_not_for_the_failsafe_throttle(tmp_path):
    world, (a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    world.cut[id(link_a)] = True
    world.now += 21
    flying = [1500, 1500, 1500, 1000, 1900, 1300]  # the failsafe's throttle
    b._telemetry.telemetry = {"armed": True, "rcChannels": flying, "fcSwitches": ARM5, "provider": "MSP"}
    b._actions.channels = [1500, 1500, 1450, 1500, 1000, 1300]
    b._ask_status()
    b._read_answers()
    assert b.canTakeOver and "ARM" in b.handoverHint
    b.takeOver()
    assert b.controlRole == "reader" and "ARM" in b.message
    b._actions.channels = [1500, 1500, 1450, 1500, 1900, 1300]
    b._ask_status()
    b._read_answers()
    assert b.handoverHint == "", "throttle not compared: the drone holds its failsafe throttle"
    b.takeOver()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled


def test_a_takeover_while_the_drone_still_holds_compares_the_throttle(tmp_path):
    """Audit of the controls, S2: «Тримати» longer than the 20 s of silence: the drone flies on the old pilot's throttle,
    the new one's must not jump. Once the hold is over the throttle there is the failsafe's: as before."""
    world, (_a, _sa, link_a), (b, *_) = pilot_and_reader(tmp_path)
    world.agent.hold_s = 60.0
    world.cut[id(link_a)] = True
    world.now += 21
    flying = [1500, 1500, 1500, 1500, 1900, 1300]  # MSP: the throttle is the fourth
    b._telemetry.telemetry = {"armed": True, "rcChannels": flying, "fcSwitches": ARM5, "provider": "MSP"}

    def look(throttle):
        b._actions.channels = [1500, 1500, throttle, 1500, 1900, 1300]
        b._ask_status()
        b._read_answers()
        return b.handoverHint

    hint = look(1000)
    assert b._status["state"] == "hold" and b.canTakeOver
    assert "Газ" in hint and "менше" in hint and "забирайте керування" in hint and "Прийняти" not in hint
    b.takeOver()
    b._read_answers()
    assert b.controlRole == "reader" and not b.enabled and "Газ" in b.message
    world.now += 60
    assert look(1000) == "" and b._status["state"] == "failsafe"
    world.agent.hold_s = 600.0
    assert "більше" in look(1800) and look(1480) == ""
    b.takeOver()
    b._read_answers()
    assert b.controlRole == "pilot" and b.enabled


def _camera_restarts(world, *stations):
    world.agent = None
    world.session_file = ""
    for st in stations:
        st._status_at = st._started_at = time.monotonic() - ca.SILENT_S - 1


def test_a_reader_never_takes_the_camera_after_it_restarted_in_flight(tmp_path):
    """Audit 2.1.26 A5: the camera restarts in flight; the reader station must not put its agent there first (it would
    be the pilot of an agent with the controls off, the real pilot locked out). The pilot's own start comes first; the
    reader joins it again."""
    world, (a, shell_a, _la), (b, shell_b, _lb) = pilot_and_reader(tmp_path)
    b._telemetry.telemetry = {"armed": None}  # no agent = no flight controller data: maybe flying
    _camera_restarts(world, b)
    b._ensure()  # the silent agent ends the reading
    assert b.controlRole == ""
    for _ in range(3):
        b._next_try = 0.0
        b._ensure()
        assert world.agent is None, "the reader puts no agent there while the drone may fly"
    assert not any("start-stop-daemon" in c for c in shell_b.ran)
    _camera_restarts(world, a)
    a._ensure()  # the pilot puts its agent back with the controls
    assert world.agent is not None and world.agent.pilot == ca.owner_of(b"a" * 32)
    b._next_try = 0.0
    b._ensure()
    b._read_answers()
    assert b.controlRole == "reader" and world.agent.pilot == ca.owner_of(b"a" * 32), "B joined A's agent again"


def test_a_reader_starts_the_agent_when_the_drone_is_known_on_the_ground_or_the_pilot_never_came(tmp_path):
    world, _a, (b, shell_b, _lb) = pilot_and_reader(tmp_path)
    b._telemetry.telemetry = {"armed": None}
    _camera_restarts(world, b)
    b._ensure()
    b._next_try = 0.0
    b._ensure()
    assert world.agent is None
    b._reader_left = (b._reader_left[0], time.monotonic() - ca.READER_YIELD_S - 1)  # the pilot never came back
    b._next_try = 0.0
    b._ensure()
    b._next_try = 0.0
    b._ensure()
    assert world.agent is not None and any("start-stop-daemon" in c for c in shell_b.ran)


def _looks(st, times=3):
    for _ in range(times):
        st._next_try = 0.0
        st._ensure()
        st._auto_next = 0.0
        st._ask_status()
        st._read_answers()


def test_a_reader_on_the_known_ground_waits_for_the_pilot_too(tmp_path):
    """Audit 2.1.48 F7: a camera restart on the ground made the reader the pilot, its controls on by themselves, while
    the pilot's own station was still coming back."""
    world, (a, _sa, _la), (b, shell_b, _lb) = pilot_and_reader(tmp_path)
    b._telemetry.telemetry = {"armed": False}
    _camera_restarts(world, b)  # B's timer looks first
    _looks(b)
    assert world.agent is None, "the pilot comes first"
    _camera_restarts(world, a)
    _looks(a)
    _looks(b)
    assert a.controlRole == "pilot" and a.enabled and b.controlRole == "reader" and not b.enabled


def test_a_former_reader_gets_no_controls_by_itself(tmp_path):
    """The pilot did not come back: the station starts the agent (the state is there again), but the drone is steered
    from here only after the pilot opened the flight anew."""
    world, _a, (b, _sb, link_b) = pilot_and_reader(tmp_path)
    b._telemetry.telemetry = {"armed": False}
    _camera_restarts(world, b)
    b._ensure()
    b._reader_left = (b._reader_left[0], time.monotonic() - ca.READER_GROUND_S - 1)
    _looks(b, 5)
    assert world.agent is not None and b.controlRole == "pilot"
    assert not b.enabled and not [d for d in link_b.sent if d[3] == 1], "no channels"
    assert "інша станція" in b.auto_reason() and b.control_off()["key"] == "reader", "never green"
    b._devices.activeId = ""
    b._active_changed()
    b._devices.activeId = "cam"
    b._active_changed()  # «Вийти», «▶»
    _looks(b)
    assert b.enabled, "a press of the pilot"
