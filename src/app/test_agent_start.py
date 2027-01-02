"""The agent for the direct tunnels (plan PR 3), the real program (Linux, compiled here): a key of its own per start,
what the flight controller says about «armed», and a station that is forgotten."""

import os
import select
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest

import camera_agent as ca
from test_camera_agent import open_pty, wait_until
from udp_ports import free_udp_port, wait_listening

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "agent" / "uhagent.c"
KEY, READER_KEY = bytes(range(16)), bytes(range(16, 32))
PILOT_ID, READER_ID = "aaaa0000aa", "bbbb0000bb"


@pytest.fixture(scope="module")
def agent_binary(tmp_path_factory, agent_cc):
    out = tmp_path_factory.mktemp("agent") / "uhagent"
    subprocess.run([agent_cc, "-Wall", "-Werror", "-O2", "-pthread", "-o", str(out), str(SOURCE)], check=True)
    return out


# The agent writes its notes before it answers: into memory on a camera, onto the busy disk of a CI runner here, where an
# answer took longer than 0.5 s (2026-12-25, twice in one run). Silence is waited for only where it is expected.
ANSWER_S = 5.0
SILENCE_S = 0.5


class Camera:
    """One agent on a pty that plays the flight controller."""

    def __init__(self, tmp_path, binary, protocol="MSP", start=True, control=False, node=""):
        self.tmp, self.binary = tmp_path, binary
        import termios  # Linux only, as the agent itself

        self.master, self.slave, path = open_pty(termios.B115200)
        self.port = free_udp_port()
        self.keys = tmp_path / "keys"
        self.armed = tmp_path / "armed"
        self.heard = tmp_path / "heard"
        link = {"port": path, "baud": 115200, "protocol": protocol}
        conf = ca.config_text(
            link,
            KEY,
            "stop",
            [],
            control=control,
            switchable=True,
            owner_id=PILOT_ID,
            name="pilot",
            start=start,
            node=node,
        )
        conf = conf.replace(f"udp={ca.UDP_PORT}", f"udp={self.port}")
        conf += f"keys={self.keys}\narmed={self.armed}\nheard={self.heard}\ntakeover_ms=1000\n"
        self.conf = tmp_path / "conf"
        self.conf.write_text(conf)
        self.addr = ("127.0.0.1", self.port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(SILENCE_S)
        self.seq = 0
        self.proc = None
        self.run()

    def run(self):
        self.proc = subprocess.Popen([str(self.binary), str(self.conf)])
        wait_listening(self.port, self.proc)
        time.sleep(0.2)

    def stop(self):
        self.proc.terminate()
        self.proc.wait(5)

    def close(self):
        self.stop()
        self.sock.close()
        os.close(self.master)
        os.close(self.slave)

    def ask(self, key, packet=None, fc_data=False, fec=0, control=False, wait=ANSWER_S):
        """One status request tagged with `key`: the answer read with the same key, or None (not answered). Never sent
        twice: the tests count what the agent refused. `wait`: SILENCE_S where no answer is the right one."""
        self.seq += 1
        request = packet or ca.build_status_request(self.seq, fec, key, fc_data=fc_data, control=control)
        while True:  # what an earlier request left in the socket is not this one's answer
            try:
                self.sock.recv(4096, socket.MSG_DONTWAIT)
            except OSError:
                break
        self.sock.sendto(request, self.addr)
        end = time.monotonic() + wait
        while (left := end - time.monotonic()) > 0:
            self.sock.settimeout(left)
            try:
                status = ca.parse_status(self.sock.recv(4096), key)
            except OSError:
                break
            finally:
                self.sock.settimeout(SILENCE_S)  # MSG_DONTWAIT waits this long too: Python polls first
            if status is not None:
                return status
        return None

    def session(self, key=KEY):
        """This start's own key of a station, from the agent's answer to its «hello»."""
        hello = self.ask(key)
        assert hello and hello["start"], "the agent names its start to a station that said start=1"
        return ca.start_key(key, hello["start"])

    def join(self, station=READER_ID, key=READER_KEY, start=True, node=""):
        self.keys.mkdir(exist_ok=True)
        text = f"id={station}\nkey={key.hex()}\nname=reader\n" + ("start=1\n" if start else "") + ca.node_line(node)
        (self.keys / (station + ".tmp")).write_text(text)
        os.replace(self.keys / (station + ".tmp"), self.keys / station)
        assert wait_until(lambda: not (self.keys / station).exists(), 3), "the agent took the key file"

    def forget(self, station):
        self.keys.mkdir(exist_ok=True)
        (self.keys / ("gone-" + station + ".tmp")).write_text(f"gone={station}\n")
        os.replace(self.keys / ("gone-" + station + ".tmp"), self.keys / ("gone-" + station))

    def fc_says(self, data):
        os.write(self.master, data)

    def note(self):
        try:
            return dict(line.split("=", 1) for line in self.armed.read_text().split())
        except (OSError, ValueError):
            return {}


@pytest.fixture
def camera(tmp_path, agent_binary):
    made = []

    def make(**options):
        made.append(Camera(tmp_path, agent_binary, **options))
        return made[-1]

    yield make
    for one in made:
        one.close()


def msp_status(armed, command=101):
    payload = struct.pack("<HHHI", 250, 0, 0x0B, 1 if armed else 0) + b"\x00"
    body = bytes([len(payload), command]) + payload
    check = 0
    for b in body:
        check ^= b
    return b"$M>" + body + bytes([check])


# --- a key of its own per start ------------------------------------------------------------------------------------
def test_the_hello_is_answered_and_changes_nothing(camera):
    cam = camera()
    hello = cam.ask(KEY, fec=30, fc_data=True, control=True)
    assert hello is not None and len(hello["start"]) == 32
    assert hello["fec"]["pct"] == 0 and not hello["control"] and not hello["fc"]["reading"], "nothing of it is taken"
    assert not cam.heard.exists(), "a hello is not «the station is there»"
    # Everything else tagged with the key itself is refused: channels, questions, a claim.
    before = hello["rejected"]
    cam.sock.sendto(ca.build_frame(50, [1500] * 8, KEY), cam.addr)
    cam.sock.sendto(ca.build_claim(51, ca.TAKE_KIND, KEY), cam.addr)
    # The same hello again (recorded, played back): answered again, still nothing taken.
    again = cam.ask(KEY, fec=30)
    assert again["start"] == hello["start"] and again["fec"]["pct"] == 0 and again["rejected"] == before + 2
    # With the start's own key everything works as before.
    mine = ca.start_key(KEY, hello["start"])
    status = cam.ask(mine, fec=30, fc_data=True)
    assert status["fec"]["pct"] == 30 and status["start"] == hello["start"]
    assert wait_until(cam.heard.exists, 3)


def test_a_late_question_with_the_key_itself_is_answered_and_the_check_of_the_numbers_stays(camera):
    """2026-12-31: the probe of a slower path comes after the next request. Numbered, it is refused as old (right so);
    tagged with the key itself it is answered whenever it comes, and nothing of it is taken."""
    cam = camera(control=True)
    mine = cam.session()
    cam.seq = 50
    status = cam.ask(mine, fec=30)
    late = ca.build_status_request(40, 10, KEY)
    cam.sock.sendto(late, cam.addr)
    data = ca.parse_status(cam.sock.recv(4096), KEY)
    assert data["seq"] == 40 and data["fec"]["pct"] == 30, "answered; the spares stay as the request in use set them"
    assert cam.ask(mine, packet=ca.build_status_request(41, 10, mine), wait=SILENCE_S) is None, "an old number: refused"
    after = cam.ask(mine, fec=30)
    assert after["rejected"] == status["rejected"] + 1, "only the old numbered one counts as refused"


def test_what_was_recorded_before_a_restart_is_worth_nothing_after_it(camera):
    cam = camera(control=False)
    mine = cam.session()
    recorded = ca.build_status_request(900, 40, mine, control=True)
    assert cam.ask(mine, packet=recorded)["fec"]["pct"] == 40
    frame = ca.build_frame(901, [1500] * 8, mine)
    cam.stop()
    cam.run()  # the camera restarted: the same key in the config, the numbers begin from zero
    # Before any station has spoken to this start: the old packets change nothing and are not answered.
    assert cam.ask(mine, packet=recorded, wait=SILENCE_S) is None
    cam.sock.sendto(frame, cam.addr)
    hello = cam.ask(KEY)
    assert hello["fec"]["pct"] == 0 and hello["frames"] == 0 and hello["rejected"] >= 2
    again = ca.start_key(KEY, hello["start"])
    assert again != mine, "every start has a number of its own"
    assert cam.ask(again, packet=ca.build_status_request(1, 10, again))["fec"]["pct"] == 10, "numbers from 1 again"


def test_a_station_of_2_1_49_keeps_its_key_as_it_is(camera):
    cam = camera(start=False)
    status = cam.ask(KEY, fec=20)
    assert status["fec"]["pct"] == 20 and status["start"] == "", "no number is named: it would go on with its key"
    # …also as a reader beside a pilot that has its start's key.
    cam.join(start=False)
    assert cam.ask(READER_KEY)["start"] == ""
    assert cam.ask(READER_KEY)["slots"]["readers"][0]["id"] == READER_ID


def test_a_reader_has_its_own_key_of_the_start_too(camera):
    cam = camera()
    pilot = cam.session()
    cam.join()
    reader = cam.session(READER_KEY)
    assert reader != pilot
    status = cam.ask(reader)
    assert status["slots"]["pilot"]["id"] == PILOT_ID and status["slots"]["readers"][0]["id"] == READER_ID
    # A reader's hello does not make it «heard»: it could keep nobody from taking a silent pilot's place.
    assert cam.ask(pilot)["slots"]["readers"][0]["id"] == READER_ID


# --- what the flight controller says ---------------------------------------------------------------------------------
def test_armed_is_read_from_the_msp_status_the_agent_carries(camera):
    cam = camera()
    mine = cam.session()
    assert cam.ask(mine, fc_data=True)["fcArmed"] is None, "nothing heard yet: unknown"
    assert wait_until(lambda: cam.note().get("armed") == "u", 3)
    cam.fc_says(b"\x00garbage$M" + msp_status(True))
    assert wait_until(lambda: (cam.ask(mine, fc_data=True) or {}).get("fcArmed") is True, 3)
    assert wait_until(lambda: cam.note().get("armed") == "1" and int(cam.note().get("at", -1)) >= 0, 3)
    half = msp_status(False, command=150)  # INAV's and Betaflight's STATUS_EX, in two pieces
    cam.fc_says(half[:7])
    time.sleep(0.1)
    cam.fc_says(half[7:])
    assert wait_until(lambda: (cam.ask(mine, fc_data=True) or {}).get("fcArmed") is False, 3)
    assert wait_until(lambda: cam.note().get("armed") == "0", 3)
    # A frame with a wrong checksum says nothing.
    broken = bytearray(msp_status(True))
    broken[-1] ^= 0x55
    cam.fc_says(bytes(broken))
    time.sleep(0.3)
    assert cam.ask(mine, fc_data=True)["fcArmed"] is False
    # Nothing new for 3 s: unknown again, never «disarmed» from an old answer.
    assert wait_until(lambda: (cam.ask(mine, fc_data=True) or {}).get("fcArmed") is None, 5, every=0.3)
    assert wait_until(lambda: cam.note().get("armed") == "u", 3)


def mav_heartbeat(armed, system=1, component=1, autopilot=3, kind=2, old=False):
    """A MAVLink HEARTBEAT as a flight controller sends it (2 by default, 1 with old): type, autopilot, base_mode."""
    payload = struct.pack("<IBBBBB", 0, kind, autopilot, (0x80 if armed else 0) | 1, 4, 3)
    if old:
        head = bytes([len(payload), 7, system, component, 0])
        start = b"\xfe"
    else:
        head = bytes([len(payload), 0, 0, 7, system, component, 0, 0, 0])
        start = b"\xfd"
    crc = 0xFFFF
    for b in head + payload + bytes([50]):  # 50: HEARTBEAT's own extra byte
        t = b ^ (crc & 0xFF)
        t = (t ^ (t << 4)) & 0xFF
        crc = ((crc >> 8) ^ (t << 8) ^ (t << 3) ^ (t >> 4)) & 0xFFFF
    return start + head + payload + struct.pack("<H", crc)


def test_armed_is_read_from_the_vehicle_s_mavlink_heartbeat(camera):
    cam = camera(protocol="MAVLink")
    mine = cam.session()
    cam.ask(mine, fc_data=True)
    # A ground station's heartbeat (autopilot 8 «invalid», type 6) is nobody's word about the drone.
    cam.fc_says(mav_heartbeat(True, system=255, autopilot=8, kind=6))
    time.sleep(0.3)
    assert cam.ask(mine, fc_data=True)["fcArmed"] is None
    cam.fc_says(b"\xfd\x01")  # a byte that only looks like a start: the stream goes on and the next frames are read

    def armed_after_a_beat():
        cam.fc_says(mav_heartbeat(True))
        return (cam.ask(mine, fc_data=True) or {}).get("fcArmed") is True

    assert wait_until(armed_after_a_beat, 3)
    cam.fc_says(mav_heartbeat(False, system=255, autopilot=8, kind=6))
    time.sleep(0.3)
    assert cam.ask(mine, fc_data=True)["fcArmed"] is True, "still the vehicle's word"
    cam.fc_says(mav_heartbeat(False, old=True))  # MAVLink 1 from the same vehicle
    assert wait_until(lambda: (cam.ask(mine, fc_data=True) or {}).get("fcArmed") is False, 3)


def test_the_test_s_heartbeat_is_a_real_one():
    mavlink = pytest.importorskip("pymavlink.dialects.v20.ardupilotmega")
    link = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    link.seq = 7
    real = link.heartbeat_encode(2, 3, 0x81, 0, 4).pack(link)
    assert real == mav_heartbeat(True)


def test_a_crsf_port_says_nothing_about_armed(camera):
    cam = camera(protocol="CRSF")
    mine = cam.session()
    cam.ask(mine, fc_data=True)
    cam.fc_says(msp_status(True))
    time.sleep(0.3)
    assert cam.ask(mine, fc_data=True)["fcArmed"] is None
    assert cam.note().get("armed") == "u"


def test_where_armed_cannot_be_asked_the_note_says_while_a_pilot_holds_the_controls(camera):
    """The camera's own scripts take «fly=1» for a flight: nothing is changed on the drone and nobody is taken away."""
    cam = camera(protocol="CRSF")
    mine = cam.session()
    cam.ask(mine, fc_data=True, control=True)
    assert wait_until(lambda: cam.note().get("fly") == "0", 3), "the controls on, no channel yet: no flight"
    first = int(cam.note()["at"])
    cam.seq += 1
    cam.sock.sendto(ca.build_frame(cam.seq, [1500] * 8, mine), cam.addr)
    assert wait_until(lambda: cam.note().get("fly") == "1" and cam.note().get("armed") == "u", 3)
    # the pilot's link goes silent: it stays, and the note is written again every second (the scripts need it fresh)
    assert wait_until(lambda: int(cam.note().get("at", first)) >= first + 2, 5)
    assert cam.note().get("fly") == "1"
    # the pilot lets the controls go: over
    cam.ask(mine, fc_data=True, control=False)
    assert wait_until(lambda: cam.note().get("fly") == "0", 3)


def test_a_drone_that_says_armed_itself_needs_no_guess(camera):
    cam = camera()
    mine = cam.session()
    cam.ask(mine, fc_data=True, control=True)
    cam.seq += 1
    cam.sock.sendto(ca.build_frame(cam.seq, [1500] * 8, mine), cam.addr)
    cam.fc_says(msp_status(True))
    assert wait_until(lambda: cam.note().get("armed") == "1", 3)
    assert cam.note().get("fly") == "0"


# --- a station is forgotten ----------------------------------------------------------------------------------------------
def test_a_forgotten_reader_is_refused_from_its_next_packet(camera):
    cam = camera()
    pilot = cam.session()
    cam.join()
    reader = cam.session(READER_KEY)
    assert cam.ask(reader) is not None
    cam.forget(READER_ID)
    assert wait_until(lambda: not (cam.keys / ("gone-" + READER_ID)).exists(), 3)
    assert (
        cam.ask(reader, wait=SILENCE_S) is None and cam.ask(READER_KEY, wait=SILENCE_S) is None
    ), "neither its start's key nor a hello"
    status = cam.ask(pilot)
    assert status["slots"]["pilot"]["id"] == PILOT_ID and status["slots"]["readers"] == []
    # Forgetting somebody the agent never knew is nothing.
    cam.forget("cccc0000cc")
    assert wait_until(lambda: not (cam.keys / "gone-cccc0000cc").exists(), 3)
    assert cam.ask(pilot) is not None


def test_the_pilot_is_forgotten_on_the_ground_and_a_reader_may_take_the_drone_at_once(camera):
    cam = camera()
    pilot = cam.session()
    cam.join()
    reader = cam.session(READER_KEY)
    cam.ask(pilot, fc_data=True, control=True)
    cam.fc_says(msp_status(False))
    assert wait_until(lambda: (cam.ask(pilot, fc_data=True, control=True) or {}).get("fcArmed") is False, 3)
    cam.forget(PILOT_ID)
    assert wait_until(lambda: cam.ask(pilot, wait=SILENCE_S) is None, 3)
    assert cam.ask(KEY, wait=SILENCE_S) is None, "slot 0 too: the key of the config is worth nothing now"
    status = cam.ask(reader)
    assert status["slots"]["pilot"]["id"] == "0" and not status["control"], "no pilot, the controls off"
    cam.seq += 2
    cam.sock.sendto(ca.build_frame(cam.seq - 1, [1500] * 8, reader), cam.addr)  # who takes it has a radio
    cam.sock.sendto(ca.build_claim(cam.seq, ca.TAKE_KIND, reader), cam.addr)
    assert wait_until(lambda: (cam.ask(reader) or {}).get("slots", {}).get("pilot", {}).get("id") == READER_ID, 3)


def test_the_camera_names_a_station_by_its_place_in_the_group_not_by_its_own_id(camera):
    """The camera takes a station away by its place in the group («gone=<node>», uhwg take_away); the station's own
    id on the agent is another one. A station that said its place is forgotten by it: a reader, then the pilot."""
    pilot_node, reader_node = "1111aaaa11", "2222bbbb22"
    cam = camera(node=pilot_node)
    pilot = cam.session()
    cam.join(node=reader_node)
    reader = cam.session(READER_KEY)
    assert cam.ask(reader) is not None
    cam.forget(reader_node)
    assert wait_until(lambda: not (cam.keys / ("gone-" + reader_node)).exists(), 3)
    assert cam.ask(reader, wait=SILENCE_S) is None and cam.ask(READER_KEY, wait=SILENCE_S) is None
    assert cam.ask(pilot)["slots"]["pilot"]["id"] == PILOT_ID
    cam.ask(pilot, fc_data=True)
    cam.fc_says(msp_status(True))
    assert wait_until(lambda: (cam.ask(pilot, fc_data=True) or {}).get("fcArmed") is True, 3)
    cam.forget(pilot_node)
    for _ in range(6):  # armed: the pilot stays, whatever name it is asked by
        cam.fc_says(msp_status(True))
        assert cam.ask(pilot, fc_data=True) is not None
        time.sleep(0.25)
    assert (cam.keys / ("gone-" + pilot_node)).exists(), "kept for after the landing"
    cam.fc_says(msp_status(False))
    assert wait_until(lambda: cam.ask(pilot, fc_data=True, wait=SILENCE_S) is None, 4)
    assert not (cam.keys / ("gone-" + pilot_node)).exists()


def test_a_station_let_back_in_is_not_silenced_by_the_old_word_that_it_was_gone(tmp_path, camera):
    """«gone=<node>» written while no agent ran. The PC is let back in and starts its agent: the config is newer than
    that word. The same agent started again by itself after the station was taken away: the word is the newer one."""
    node = "1111aaaa11"
    cam = camera(node=node)
    cam.stop()
    cam.forget(node)
    left = cam.keys / ("gone-" + node)
    now = time.time()
    os.utime(cam.conf, (now - 60, now - 60))
    os.utime(left, (now - 30, now - 30))
    cam.run()
    assert wait_until(lambda: not left.exists(), 3)
    assert cam.ask(KEY, wait=SILENCE_S) is None, "taken away after this config was written: refused, as before"
    cam.stop()
    cam.forget(node)
    os.utime(left, (now - 30, now - 30))
    os.utime(cam.conf, (now - 20, now - 20))
    cam.run()
    assert wait_until(lambda: not left.exists(), 3)
    time.sleep(1.2)  # …and at the agent's next look at the folder too
    assert cam.ask(KEY) is not None, "let back in"


@pytest.mark.parametrize("back", [True, False])
def test_of_let_in_and_gone_read_in_one_look_the_later_one_counts(camera, back):
    node = "2222bbbb22"
    cam = camera()
    cam.stop()
    cam.forget(node)
    text = f"id={READER_ID}\nkey={READER_KEY.hex()}\nname=reader\nstart=1\n" + ca.node_line(node)
    (cam.keys / READER_ID).write_text(text)
    now = time.time()
    os.utime(cam.keys / ("gone-" + node), (now - 30, now - 30))
    os.utime(cam.keys / READER_ID, (now - 30 + (5 if back else -5),) * 2)
    cam.run()
    assert wait_until(lambda: not list(cam.keys.iterdir()), 3)
    time.sleep(1.2)
    assert (cam.ask(READER_KEY) is not None) is back


def test_the_station_says_its_place_in_the_group_to_the_agent():
    link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"}
    said = ca.config_text(link, KEY, "stop", [], owner_id="ab" * 8, name="pc", node="1111aaaa11")
    assert "node=1111aaaa11" in said.splitlines() and "id=" + "ab" * 8 in said.splitlines()
    assert "node=" not in ca.config_text(link, KEY, "stop", [], owner_id="ab" * 8, name="pc"), "in no group: no line"
    assert "node=" not in ca.config_text(link, KEY, "stop", [], owner_id="ab" * 8, name="pc", node="x; rm -rf /")
    assert "node=1111aaaa11" in ca.join_command("ab" * 8, KEY, "pc", node="1111aaaa11")
    assert "node=1111aaaa11" in ca.boot_text(link, KEY, None, "pc", owner_id="ab" * 8, name="pc", node="1111aaaa11")


def test_the_pilot_is_never_forgotten_while_the_drone_is_armed(camera):
    cam = camera()
    pilot = cam.session()
    cam.ask(pilot, fc_data=True)  # the port is read from here on
    cam.fc_says(msp_status(True))
    assert wait_until(lambda: (cam.ask(pilot, fc_data=True) or {}).get("fcArmed") is True, 3)
    cam.forget(PILOT_ID)
    for _ in range(8):  # two seconds of flight: asked again every second, refused every time
        cam.fc_says(msp_status(True))
        assert cam.ask(pilot, fc_data=True) is not None
        time.sleep(0.25)
    assert (cam.keys / ("gone-" + PILOT_ID)).exists(), "kept for after the landing"
    cam.fc_says(msp_status(False))
    assert wait_until(lambda: cam.ask(pilot, fc_data=True, wait=SILENCE_S) is None, 4)
    assert not (cam.keys / ("gone-" + PILOT_ID)).exists()


def test_a_full_group_does_not_push_the_offer_out_of_the_answer(camera):
    """What a station must read to take the drone (the offer, the count of pilot changes) goes before the list of the
    readers: five of them with long names leave it in the answer, and all five are still named."""
    cam = camera()
    pilot = cam.session()
    readers = []
    cam.keys.mkdir(exist_ok=True)
    for i in range(5):
        ident, key = f"{i + 1:x}" * 16, bytes(range(32 + 16 * i, 48 + 16 * i))
        (cam.keys / (ident + ".tmp")).write_text(f"id={ident}\nkey={key.hex()}\nname={'N' * 52}\nstart=1\n")
        os.replace(cam.keys / (ident + ".tmp"), cam.keys / ident)
        assert wait_until(lambda: not (cam.keys / ident).exists(), 3)
        readers.append((ident, cam.session(key)))
    for _ident, key in readers:
        assert cam.ask(key) is not None  # heard just now: every one of them is in the list
    cam.seq += 1
    cam.sock.sendto(ca.build_offer(cam.seq, readers[0][0], pilot), cam.addr)
    status = cam.ask(readers[0][1])
    assert status["start"] and status["slots"]["pilot"]["id"] == PILOT_ID
    assert status["slots"]["offer"] and status["slots"]["offer"]["to"] == readers[0][0], "the offer is read"
    assert status["slots"]["changes"] == 0
    assert sorted(r["id"] for r in status["slots"]["readers"]) == sorted(ident for ident, _key in readers)


def test_a_file_still_being_written_is_left_alone(camera):
    """Whoever writes for the agent writes a «.tmp» file and renames it: the agent takes only the renamed one."""
    cam = camera()
    pilot = cam.session()
    cam.join()
    reader = cam.session(READER_KEY)
    cam.keys.mkdir(exist_ok=True)
    half = cam.keys / ("gone-" + READER_ID + ".tmp")
    half.write_text("")
    empty = cam.keys / "cccc0000cc.tmp"
    empty.write_text("")
    time.sleep(1.5)  # the folder is looked at every second
    assert half.exists() and empty.exists(), "not read, not deleted: the writer renames them itself"
    half.write_text(f"gone={READER_ID}\n")
    time.sleep(1.5)
    assert half.exists() and cam.ask(reader) is not None, "nothing is taken from it before the rename"
    os.replace(half, cam.keys / ("gone-" + READER_ID))
    assert wait_until(lambda: cam.ask(reader, wait=SILENCE_S) is None, 3), "renamed: taken"
    assert cam.ask(pilot) is not None


def test_the_pilot_whose_channels_go_out_is_forgotten_only_on_the_flight_controllers_fresh_word(camera):
    """«Disarmed» heard a moment ago is not enough while the pilot's channels go out: the agent waits for the flight
    controller's next word."""
    cam = camera()
    pilot = cam.session()

    def steer():
        while select.select([cam.master], [], [], 0)[0]:  # what the agent wrote to the flight controller is read away
            os.read(cam.master, 65536)
        cam.seq += 1
        cam.sock.sendto(ca.build_frame(cam.seq, [1500] * 8, pilot), cam.addr)
        return cam.ask(pilot, fc_data=True, control=True)

    cam.ask(pilot, fc_data=True, control=True)
    cam.fc_says(msp_status(False))
    assert wait_until(lambda: (cam.ask(pilot, fc_data=True, control=True) or {}).get("fcArmed") is False, 3)
    taken = steer()["frames"]
    assert steer()["frames"] > taken, "the pilot's channels are taken"
    cam.forget(PILOT_ID)
    for _ in range(4):  # over 2 s (every ask takes half a second): the folder was looked at, the old word is not taken
        assert steer() is not None
    assert (cam.keys / ("gone-" + PILOT_ID)).exists(), "kept until the flight controller speaks again"
    cam.fc_says(msp_status(False))
    assert wait_until(lambda: steer() is None, 3), "its fresh «disarmed»: forgotten"
    assert not (cam.keys / ("gone-" + PILOT_ID)).exists()


def test_a_note_that_cannot_be_written_is_tried_once_a_second(tmp_path, camera):
    (tmp_path / "armed").mkdir()
    (tmp_path / "armed" / "taken").write_text("")  # the note's own name is a folder that is not empty: no rename
    cam = camera()
    cam.session()
    new = tmp_path / "armed.new"
    assert wait_until(new.exists, 3)
    seen, end = set(), time.monotonic() + 1.0
    while time.monotonic() < end:
        try:
            seen.add(new.stat().st_mtime_ns)
        except OSError:
            pass
        time.sleep(0.005)
    assert len(seen) <= 3, f"written {len(seen)} times in a second"


# --- the station's side --------------------------------------------------------------------------------------------------
def test_the_station_says_start_in_every_config_it_writes():
    link = {"port": "/dev/ttyS2", "baud": 115200, "protocol": "MSP"}
    assert "start=1" not in ca.config_text(link, KEY, "stop", []), "only when asked: the wire tests talk plainly"
    assert "start=1\n" in ca.config_text(link, KEY, "stop", [], start=True)
    assert "\nstart=1\n" in ca.boot_text(link, KEY, None, "ПК")
    assert "start=1" in ca.join_command(READER_ID, READER_KEY, "ПК", start=True)
    assert ca.start_key(KEY, "ab" * 16) != ca.start_key(KEY, "cd" * 16) != KEY


class Answers:
    """The station's socket: what it sent, and the answers put for it."""

    def __init__(self):
        self.sent, self.inbox = [], []

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def recvfrom(self, n):
        if not self.inbox:
            raise BlockingIOError
        return self.inbox.pop(0), ("10.1.1.2", ca.UDP_PORT)

    def recv(self, n):
        return self.recvfrom(n)[0]

    def close(self):
        pass


def station(tmp_path):
    from test_camera_agent import make

    agent, shell, sock, *_ = make(tmp_path)
    box = Answers()
    box.sent = sock.sent
    agent._socket_factory = lambda h: box
    agent._ensure()
    agent._sock = box
    return agent, box


def answer(seq, key, start=""):
    from test_camera_agent import status_bytes

    return status_bytes(seq, key=key, metrics=(f"uh_start {start}\n" if start else "uh_x 1\n").encode())


def last_request(box):
    data = next(d for d, _a in reversed(box.sent) if d[3] == 2)
    return data, struct.unpack_from("<I", data, 4)[0]


def test_the_station_uses_the_start_s_key_from_the_agent_s_first_answer(tmp_path):
    agent, box = station(tmp_path)
    key = agent._key
    agent._ask_status()
    data, seq = last_request(box)
    assert data[-ca.MAC_LEN :] == ca.mac(key, data[: -ca.MAC_LEN]), "the first request is the hello"
    box.inbox.append(answer(seq, key, "ab" * 16))
    agent._read_answers()
    mine = ca.start_key(key, "ab" * 16)
    assert agent._wire() == mine and agent._key == key, "the key kept for this camera is the same"
    agent._ask_status()
    data, seq = last_request(box)
    assert data[-ca.MAC_LEN :] == ca.mac(mine, data[: -ca.MAC_LEN])
    agent.setEnabled(True)  # (frames go only from the flight screen with the controls on)
    agent._send()
    frame = next(d for d, _a in reversed(box.sent) if d[3] == 1)
    assert frame[-ca.MAC_LEN :] == ca.mac(mine, frame[: -ca.MAC_LEN]), "the channels too"
    # An agent that names no start (2.1.49's): the key as it is, as before.
    (tmp_path / "old").mkdir()
    old, box2 = station(tmp_path / "old")
    old._ask_status()
    data, seq = last_request(box2)
    box2.inbox.append(answer(seq, old._key))
    old._read_answers()
    assert old._wire() == old._key and old._status


def test_an_answer_to_nothing_the_station_asked_names_no_start(tmp_path):
    agent, box = station(tmp_path)
    key = agent._key
    agent._ask_status()
    _data, seq = last_request(box)
    box.inbox.append(answer(seq, key, "ab" * 16))
    agent._read_answers()
    mine = agent._wire()
    # A recorded answer of another start, tagged with the key itself: a number this station never sent.
    box.inbox.append(answer(seq + 500, key, "cd" * 16))
    box.inbox.append(answer(seq, key, "cd" * 16))  # …and the one it did send, already answered and long forgotten
    agent._hello_seqs = []
    agent._read_answers()
    assert agent._wire() == mine


def test_a_silent_agent_is_asked_with_the_key_itself_and_its_new_start_is_taken(tmp_path):
    agent, box = station(tmp_path)
    key = agent._key
    agent._ask_status()
    _data, seq = last_request(box)
    box.inbox.append(answer(seq, key, "ab" * 16))
    agent._read_answers()
    first = agent._wire()
    count = len(box.sent)
    agent._ask_status()
    assert len([d for d, _a in box.sent[count:] if d[3] == 2]) == 1, "heard just now: no hello beside the request"
    # The camera restarted: nothing answers the old start's key.
    agent._status_at = agent._started_at = time.monotonic() - 2
    count = len(box.sent)
    agent._ask_status()
    asked = [d for d, _a in box.sent[count:] if d[3] == 2]
    assert len(asked) == 2
    assert asked[0][-ca.MAC_LEN :] == ca.mac(first, asked[0][: -ca.MAC_LEN])
    hello = asked[1]
    assert hello[-ca.MAC_LEN :] == ca.mac(key, hello[: -ca.MAC_LEN])
    box.inbox.append(answer(struct.unpack_from("<I", hello, 4)[0], key, "cd" * 16))
    agent._read_answers()
    assert agent._wire() == ca.start_key(key, "cd" * 16) != first


class ToCamera(Answers):
    """The station's own socket, carried to the real agent beside it."""

    def __init__(self, cam):
        super().__init__()
        self.cam = cam

    def sendto(self, data, addr):
        super().sendto(data, addr)
        self.cam.sock.sendto(data, self.cam.addr)

    def recvfrom(self, n):
        return self.cam.sock.recv(n, socket.MSG_DONTWAIT), ("10.1.1.2", ca.UDP_PORT)


class AnswerClock:
    """The station's ``time`` while it quits: a sleep lasts until the agent's answer is there (5 s at most) and counts as
    long as the station asked for. So the number of tries is measured, not the machine's speed (0.6013 s of 0.6, run
    52307056572); an agent that does not confirm still uses the whole limit up. One that confirms late does not: the test
    asks for that itself (off_takes)."""

    def __init__(self, sock):
        self._sock, self._began, self.waited = sock, time.monotonic(), 0.0

    def monotonic(self):
        return self._began + self.waited

    def sleep(self, seconds):
        if threading.current_thread() is not threading.main_thread():
            return time.sleep(seconds)
        select.select([self._sock], [], [], ANSWER_S)
        self.waited += seconds

    def __getattr__(self, name):
        return getattr(time, name)


def off_takes(cam, key):
    """The seconds until the agent confirms «off»: the best of a few, as one can meet a machine that stands still."""
    took = []
    for _ in range(5):
        assert cam.ask(key, control=True)["control"]
        cam.sock.settimeout(0.01)  # ask() first empties the socket for this long: not the agent's time
        began = time.monotonic()
        assert not cam.ask(key, control=False)["control"]
        took.append(time.monotonic() - began)
        if took[-1] < ca.OFF_CLOSE_S / 2:
            break
    return min(took)


def written(cam, seconds):
    """How many bytes the flight controller got in this time."""
    count, end = 0, time.monotonic() + seconds
    while time.monotonic() < end:
        if select.select([cam.master], [], [], 0.05)[0]:
            count += len(os.read(cam.master, 4096))
    return count


@pytest.mark.parametrize("named", [True, False])
def test_the_station_that_quits_in_the_air_switches_the_real_agent_off(tmp_path, camera, monkeypatch, named):
    """«Вийти» with the drone armed and «Тримати»: no command goes to the flight controller any more, whether the agent
    gives a key of its own per start or the config is an older station's (the key as it is)."""
    text = ca.config_text
    with monkeypatch.context() as patch:
        patch.setattr(ca, "config_text", lambda link, key, _failsafe, *a, **k: text(link, key, "hold", *a, **k))
        cam = camera(start=named)
    (tmp_path / "pc").mkdir()
    agent, _box = station(tmp_path / "pc")
    agent._sock, agent._me = ToCamera(cam), lambda: PILOT_ID
    agent._failsafe = agent._running_fs = "hold"  # the agent above runs with it: switched on without a restart
    agent._new_key(KEY, 0)

    def turn():
        agent._ask_status()
        time.sleep(0.03)
        agent._read_answers()

    turn()
    turn()
    assert (agent._wire() != KEY) is named
    agent.setEnabled(True)
    assert agent.enabled and agent._live

    def steers():
        agent._actions.age = 0.02
        agent._send()
        turn()
        return agent._status.get("control") and agent._status.get("frames", 0) >= 3

    assert wait_until(steers, 5)
    assert written(cam, 0.3), "the commands go out"
    agent._telemetry.telemetry = {"armed": True, "rcChannels": [1500, 1600, 1000, 1400]}
    agent._run_async = True  # as in the station: it waits for the agent's word, OFF_CLOSE_S at most
    wire, clock = agent._wire(), AnswerClock(cam.sock)
    with monkeypatch.context() as patch:
        patch.setattr(ca, "time", clock)
        agent.close()
    written(cam, 0.3)  # what was already on its way
    assert written(cam, 1.5) == 0, "nothing holds the last sticks"
    assert 0 < clock.waited < ca.OFF_CLOSE_S, "the agent confirmed, nobody waited in vain"
    cam.seq = 100000
    assert not cam.ask(wire)["control"]
    assert off_takes(cam, wire) < ca.OFF_CLOSE_S / 2, "the station that quits waits OFF_CLOSE_S and no longer"


class TwoPaths(Answers):
    """An agent over two paths: what goes the slow way arrives after everything sent in the same moment, and a number not
    newer than the last one taken is refused, as in uhagent.c. With ``start`` it answers the key itself too."""

    FAST, SLOW = "10.1.1.2", "10.47.0.5"

    def __init__(self, start=""):
        super().__init__()
        self.start, self.key, self.last, self.late, self.refused, self.took = start, b"", 0, [], 0, []

    def sendto(self, data, addr):
        super().sendto(data, addr)
        if data[3] == 2:
            self.late.append((data, addr[0])) if addr[0] == self.SLOW else self.arrive(data, addr[0])

    def arrive(self, data, host):
        seq = struct.unpack_from("<I", data, 4)[0]
        mine = ca.start_key(self.key, self.start) if self.start else self.key
        if data[-ca.MAC_LEN :] == ca.mac(mine, data[: -ca.MAC_LEN]):
            if seq <= self.last:
                self.refused += 1
                return
            self.last = seq
            self.took.append((seq, host))
            self.inbox.append((answer(seq, mine, self.start), host))
        elif self.start:
            self.inbox.append((answer(seq, self.key, self.start), host))

    def slow_ones_come(self):
        late, self.late = self.late, []
        for data, host in late:
            self.arrive(data, host)

    def recvfrom(self, n):
        if not self.inbox:
            raise BlockingIOError
        data, host = self.inbox.pop(0)
        return data, (host, ca.UDP_PORT)


def two_paths(tmp_path, start):
    agent, _box = station(tmp_path)
    box = TwoPaths(start)
    box.key = agent._key
    agent._socket_factory = lambda h: box
    agent._sock = box
    agent._connections.agent_paths = lambda d: [box.FAST, box.SLOW]
    agent._connections.agent_path_allowed = lambda d, h: True
    return agent, box


def test_the_delay_of_a_slower_path_is_measured(tmp_path):
    """Owner's two PCs, 2026-12-31: the video through the tunnel, the agent asked over the LAN: the delay was «—»."""
    agent, box = two_paths(tmp_path, "ab" * 16)
    agent._ask_status()
    agent._read_answers()  # the agent named its start
    for _ in range(ca.PATH_SAMPLES):
        agent._probe_at = 0.0
        agent._ask_status()
        agent._read_answers()
        time.sleep(0.06)
        box.slow_ones_come()
        agent._read_answers()
    paths = agent.pathsFor("cam")
    assert paths[box.SLOW]["rttMs"] >= 50, paths
    assert agent.path_ms("cam", box.SLOW) >= 50 and agent.path_ms("another", box.SLOW) is None
    assert agent.path_age(box.SLOW) < 5, "and is not taken for an old one"
    assert agent._paths[box.SLOW]["rtt"] == [], "the choice of the path does not go by it"
    assert agent._host == box.FAST and paths[box.FAST]["rttMs"] < 50, "the quicker one stays in use"
    assert agent._rtt_ms < 50, "the delay of the path in use is its own"


def test_the_agent_s_check_of_the_numbers_is_not_gone_round(tmp_path):
    agent, box = two_paths(tmp_path, "ab" * 16)
    agent._ask_status()
    agent._read_answers()
    box.slow_ones_come()
    agent._read_answers()
    count = len(box.sent)
    agent._probe_at = 0.0
    agent._ask_status()
    probes = [d for d, a in box.sent[count:] if a[0] == box.SLOW and d[3] == 2]
    assert len(probes) == 2
    plain, numbered = probes
    assert plain[-ca.MAC_LEN :] == ca.mac(agent._key, plain[: -ca.MAC_LEN])
    assert struct.unpack_from("<2H", plain, 9)[1] & ~1 == 0, "no controls, no pause, no flight in it"
    assert numbered[-ca.MAC_LEN :] == ca.mac(agent._wire(), numbered[: -ca.MAC_LEN]), "the probe of before goes as ever"
    numbers = [struct.unpack_from("<I", d, 4)[0] for d, _a in box.sent]
    assert len(numbers) == len(set(numbers)), "no number is used twice"
    # Between the probes (PATH_PROBE_S) nothing more goes the other way.
    count = len(box.sent)
    agent._read_answers()
    agent._ask_status()
    assert not [a for _d, a in box.sent[count:] if a[0] == box.SLOW]


def one_round(agent, box, fast_s, slow_s, probe=True):
    """A request and its answers, each path with its own delay."""
    agent._probe_at = 0.0 if probe else time.monotonic()
    agent._ask_status()
    held, box.inbox = box.inbox, []
    time.sleep(min(fast_s, slow_s))
    box.slow_ones_come() if slow_s < fast_s else box.inbox.extend(held)
    agent._read_answers()
    time.sleep(abs(slow_s - fast_s))
    box.inbox.extend(held) if slow_s < fast_s else box.slow_ones_come()
    agent._read_answers()


@pytest.mark.parametrize("slow_too", [False, True])
def test_a_short_stall_of_the_lan_does_not_send_the_controls_through_the_tunnel(tmp_path, slow_too):
    agent, box = two_paths(tmp_path, "ab" * 16)
    agent._moved_at = -1e9
    agent._ask_status()
    agent._read_answers()
    for _ in range(ca.PATH_SAMPLES):
        one_round(agent, box, 0.002, 0.008)
    one_round(agent, box, 0.06, 0.066 if slow_too else 0.008)
    one_round(agent, box, 0.06, 0.07, probe=False)
    agent._choose_path()
    assert agent._host == box.FAST, agent._paths


def test_a_late_delay_of_another_path_names_no_start(tmp_path):
    """The agent started again, its new start is known; an answer of the old one comes late through the tunnel."""
    agent, box = two_paths(tmp_path, "ab" * 16)
    agent._ask_status()
    agent._read_answers()
    agent._probe_at = 0.0
    agent._ask_status()
    box.slow_ones_come()
    agent._start = (agent._key, "cd" * 16, ca.start_key(agent._key, "cd" * 16))
    agent._read_answers()
    assert agent._start[1] == "cd" * 16
    assert agent._paths[box.SLOW]["shown"], "its delay is shown"


def test_an_agent_that_names_no_start_is_probed_as_before(tmp_path):
    agent, box = two_paths(tmp_path, "")
    agent._ask_status()
    agent._read_answers()
    count = len(box.sent)
    agent._probe_at = 0.0
    agent._ask_status()
    probes = [d for d, a in box.sent[count:] if a[0] == box.SLOW and d[3] == 2]
    assert len(probes) == 1
    box.late, late = [], box.late
    for data, host in late[-1:]:
        box.last = 0  # this time it comes in order
        box.arrive(data, host)
    agent._read_answers()
    assert agent.pathsFor("cam")[box.SLOW]["rttMs"] is not None
