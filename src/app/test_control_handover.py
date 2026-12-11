"""One pilot among the group's stations (owner 2026-12-11, «А»): handover, takeover after silence, none while the pilot
is alive. The real agent (Linux, compiled here) and two real station objects around an agent stand-in."""

import os
import re
import shlex
import shutil
import socket
import struct
import subprocess
import time
import urllib.parse
from pathlib import Path

import pytest

import camera_agent as ca
from test_camera_agent import Fc, Obj, Shell, Vault, status_bytes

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
def agent_binary(tmp_path_factory):
    cc = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
    if not cc or os.name == "nt":
        pytest.skip("no C compiler")
    out = tmp_path_factory.mktemp("agent") / "uhagent"
    subprocess.run([cc, "-Wall", "-Werror", "-O2", "-pthread", "-o", str(out), str(SOURCE)], check=True)
    return out


def _free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Real:
    """The agent started by the pilot station, its socket, and the stations' numbers."""

    def __init__(self, tmp_path, binary, takeover_ms=1000):
        self.keys = tmp_path / "keys"
        uart = tmp_path / "uart"
        uart.write_bytes(b"")
        port = _free_port()
        link = {"port": str(uart), "baud": 115200, "protocol": "MSP"}
        conf = ca.config_text(
            link, PILOT_KEY, "stop", [], control=True, owner_id=PILOT_ID, name="ПК А" + ca.NAME_SEP + "Іван"
        )
        conf = conf.replace(f"udp={ca.UDP_PORT}", f"udp={port}") + f"keys={self.keys}\ntakeover_ms={takeover_ms}\n"
        (tmp_path / "conf").write_text(conf, encoding="utf-8")
        self.proc = subprocess.Popen([str(binary), str(tmp_path / "conf")])
        self.addr = ("127.0.0.1", port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(1)
        self.seq = {PILOT_KEY: 0, READER_KEY: 0, STRANGER_KEY: 0}
        time.sleep(0.3)

    def next(self, key):
        self.seq[key] += 1
        return self.seq[key]

    def add_reader(self, key=READER_KEY, ident=READER_ID, name="ПК Б"):
        (self.keys / ident).write_text(f"id={ident}\nkey={key.hex()}\nname={name}\n", encoding="utf-8")
        deadline = time.monotonic() + 3
        while (self.keys / ident).exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not (self.keys / ident).exists(), "the agent reads a station's key and deletes it"

    def status(self, key, control=False):
        self.sock.sendto(ca.build_status_request(self.next(key), 0, key, control=control), self.addr)
        return ca.parse_status(self.sock.recv(4096), key)

    def frame(self, key):
        self.sock.sendto(ca.build_frame(self.next(key), [1500] * 8, key), self.addr)

    def send(self, packet):
        self.sock.sendto(packet, self.addr)

    def close(self):
        self.proc.kill()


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
        with pytest.raises(socket.timeout):
            agent.sock.recv(4096)  # no key of the reader's yet: nothing answers it
        agent.add_reader()
        st = agent.status(READER_KEY)
        assert st is not None and st["slots"]["pilot"]["id"] == PILOT_ID, "a reader reads the state with its own key"
        frames = agent.status(PILOT_KEY)["frames"]
        for _ in range(5):
            agent.frame(READER_KEY)
        agent.send(ca.build_claim(agent.next(READER_KEY), ca.TAKE_KIND, READER_KEY))
        st = agent.status(PILOT_KEY)
        assert st["frames"] == frames, "a reader's channels are never taken"
        assert st["slots"]["pilot"]["id"] == PILOT_ID, "no takeover while the pilot is alive"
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


def test_the_real_agent_gives_the_drone_away_only_after_the_pilots_silence(tmp_path, agent_binary):
    agent = Real(tmp_path, agent_binary, takeover_ms=1500)
    try:
        agent.add_reader()
        agent.status(PILOT_KEY)
        time.sleep(0.8)
        agent.send(ca.build_claim(agent.next(READER_KEY), ca.TAKE_KIND, READER_KEY))
        assert agent.status(READER_KEY)["slots"]["pilot"]["id"] == PILOT_ID, "silent 0.8 s < 1.5 s: refused"
        time.sleep(1.0)  # the pilot says nothing for 1.8 s (the reader's own asks do not count)
        st = agent.status(READER_KEY)
        assert st["slots"]["pilot"]["silentMs"] >= 1500
        agent.send(ca.build_claim(agent.next(READER_KEY), ca.TAKE_KIND, READER_KEY))
        st = agent.status(READER_KEY)
        assert st["slots"]["pilot"]["id"] == READER_ID and st["slots"]["changes"] == 1
        back = agent.status(PILOT_KEY)
        assert back["slots"]["pilot"]["id"] == READER_ID, "the old pilot, back, only reads"
        agent.send(ca.build_claim(agent.next(PILOT_KEY), ca.TAKE_KIND, PILOT_KEY))
        assert (
            agent.status(PILOT_KEY)["slots"]["pilot"]["id"] == READER_ID
        ), "and cannot take it back: the new pilot talks"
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
        assert st["fec"]["pct"] == 0 and not st["fc"]["reading"], "no spares, no flight controller data for a reader"
    finally:
        agent.close()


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
        self.offer = None
        self.changes = 0
        self.frames = {}  # id -> channels frames taken

    def add(self, ident, key, name):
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
        elif kind == ca.TAKE_KIND and who != self.pilot and now - self.slots[self.pilot]["heard"] >= ca.TAKEOVER_S:
            self._to(who)
        elif kind == 1 and who == self.pilot:
            self.frames[who] = self.frames.get(who, 0) + 1
        elif kind == 2:
            return status_bytes(seq, metrics=self._lines(now).encode(), key=slot["key"], fec=(0, 16, 0, 0, 0, 0))
        return None

    def _to(self, who):
        self.pilot, self.offer = who, None
        self.slots[who]["heard"] = self.clock()
        self.changes += 1

    def _lines(self, now):
        name = lambda s: urllib.parse.quote(s["name"]) or "-"  # noqa: E731
        p = self.slots[self.pilot]
        out = [f"uh_pilot {self.pilot} {int((now - p['heard']) * 1000)} {name(p)}"]
        out += [
            f"uh_reader {i} {int((now - s['heard']) * 1000)} {name(s)}"
            for i, s in self.slots.items()
            if i != self.pilot
        ]
        if self.offer and now < self.offer[1]:
            out.append(f"uh_offer {self.offer[0]} {int((self.offer[1] - now) * 1000)}")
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

    def clock(self):
        return self.now


class CamShell(Shell):
    """The camera over SSH: the agent's start, its session file, a station's key, the new owner."""

    def __init__(self, world):
        super().__init__()
        self.world = world

    def run(self, command):
        self.ran.append(command)
        if command == ca.READ_SESSION:
            return (0, self.world.session_file + "started=0\nnow=5\n" if self.world.session_file else "now=5\n")
        if command.startswith(f"[ -d {ca.KEYS_DIR} ]"):
            text = shlex.split(command.split("printf %s ", 1)[1].split(" > ", 1)[0])[0]
            values = dict(line.split("=", 1) for line in text.splitlines())
            self.world.agent.add(values["id"], bytes.fromhex(values["key"]), values["name"])
            return (0, "")
        if "start-stop-daemon" in command:
            conf = self.files[ca.CONF][0].decode()
            self.world.agent = FakeAgent(conf, self.world.clock)
            self.world.session_file = self.files[ca.SESSION][0].decode()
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
    agent = ca.CameraAgent(
        Obj(activeId="cam"),
        Obj(control_host=lambda d: "10.1.1.2"),
        lambda h: shell,
        Fc("MSP"),
        actions,
        Obj(telemetry={"armed": False}),
        settings_path=tmp_path / name / "agent.json",
        binary=exe,
        run_async=False,
        socket_factory=lambda h: link,
        random=lambda n: bytes([fill]) * n,
        vault=vault,
    )
    agent._station_name = name
    agent.pilot_name = lambda: "Пілот " + name[-1]
    agent.reports = Reports()
    return agent, shell, link


def pilot_and_reader(tmp_path):
    world = World()
    a, shell_a, link_a = station(tmp_path, world, "ПК А", b"a" * 32, 0x11)
    a._ensure()  # nothing on the camera: A starts its agent and is its pilot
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


def test_a_station_takes_the_drone_only_after_the_pilot_was_silent_10_s(tmp_path):
    world, (a, _sa, link_a), (b, _sb, link_b) = pilot_and_reader(tmp_path)
    actions_b = b._actions
    world.cut[id(link_a)] = True  # A's PC lost its internet
    world.now += 6
    b._ask_status()
    b._read_answers()
    assert not b.canTakeOver and 5 <= b.pilotSilentS < 10
    b._claim_now(ca.TAKE_KIND)  # even forced: the agent refuses while the pilot may still be there
    b._claim["until"] = time.monotonic() - 1
    b._ask_status()
    b._read_answers()
    assert b.controlRole == "reader" and not b.enabled and "знову на зв’язку" in b.message
    world.now += 6
    b._ask_status()
    b._read_answers()
    assert b.canTakeOver and b.pilotSilentS >= 10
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
