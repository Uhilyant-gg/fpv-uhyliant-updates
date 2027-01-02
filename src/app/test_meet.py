"""The rendezvous uh-meet (meet.py) and the hub's use of it (wireguard_hub): a PC that changed network is found."""

import os
import re
import shutil
import subprocess
import sys

import pytest
from PySide6.QtCore import QCoreApplication

import meet
import wireguard_hub as wh
from test_wireguard_hub import FakeBackend, HUB, key

app = QCoreApplication.instance() or QCoreApplication([])
URL = "https://meet.example.test"


class FakeMeet:
    """The worker (tools/meet_worker/worker.js): first token pins an id; records hold the writer's address."""

    def __init__(self):
        self.records, self.tokens, self.writes, self.puts = {}, {}, 0, 0
        self.ip = "198.51.100.7"
        self.up = True

    def my_ip(self):
        return self.ip if self.up else ""

    def get(self, record_id):
        if not self.up:
            return 0, None
        if record_id not in self.records:
            return 404, None
        rec, ip = self.records[record_id]
        return 200, {"rec": rec, "ip": ip, "at": 1}

    def put(self, record_id, token, record, ip=None):
        if not self.up:
            return 0
        self.puts += 1
        if self.tokens.setdefault(record_id, token) != token:
            return 403
        value = (record, ip or self.ip)
        if self.records.get(record_id) != value:
            self.writes += 1
        self.records[record_id] = value
        return 200


class Vault:
    def __init__(self):
        self.data = {}

    def get(self, k):
        return self.data.get(k)

    def put(self, k, v):
        self.data[k] = bytes(v)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make_hub(tmp_path, server, alive, reach=None, clock=None, gather=None, vault=None):
    reach = reach or (
        lambda: {"state": "manual", "ok": False, "endpoints": ["198.51.100.7:51847", "192.168.1.10:51847"]}
    )
    backend = FakeBackend()
    h = wh.WireGuardHub(
        peers_path=tmp_path / "wg-peers.json",
        backend=backend,
        reach=reach,
        run_async=False,
        timer=False,
        platform="win32",
        meet_url=URL,
        meet_client=server,
        vault=vault or Vault(),
        alive=alive,
        gather=gather or (lambda: ("192.168.1.10", "")),
        clock=clock or Clock(),
    )
    h.checkReach()
    return h, backend


def test_base_url_comes_from_the_build_not_the_source(tmp_path):
    path = tmp_path / "meet.url"
    assert meet.base_url({}, path) == ""
    path.write_text("https://uh-meet.example.workers.dev/\n")
    assert meet.base_url({}, path) == "https://uh-meet.example.workers.dev"
    assert meet.base_url({"FPV_MEET_URL": "http://127.0.0.1:8787"}, path) == "http://127.0.0.1:8787"
    path.write_text("https://x.test/a b")
    assert meet.base_url({}, path) == ""
    # nothing in the repository names the worker (the owner's account)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for folder in ("src/app",):
        for name in os.listdir(os.path.join(root, folder)):
            if name.endswith((".py", ".qml")) and name != "test_meet.py":
                with open(os.path.join(root, folder, name), encoding="utf-8", errors="ignore") as f:
                    assert ".workers.dev" not in f.read().replace("uh-meet.example.workers.dev", ""), name


def test_ids_match_the_camera_side():
    # uhwg: wg pubkey | tr -d '\n' | sha256sum | cut -c1-32
    assert meet.id_for(HUB) == __import__("hashlib").sha256(HUB.encode()).hexdigest()[:32]
    assert re.fullmatch(r"[0-9a-f]{32}", meet.id_for(key(1)))


def test_records_carry_only_plain_addresses():
    assert meet.hub_record(51847, ["2001:db8::1", "bad"], ["192.168.1.10", "x;y"]) == {
        "v": 1,
        "port": 51847,
        "v6": ["2001:db8::1"],
        "lan": ["192.168.1.10"],
    }
    answer = {"rec": {"v": 1, "port": 51848, "v6": ["2001:db8::9", "$(reboot)"]}, "ip": "203.0.113.9"}
    assert meet.camera_endpoints(answer) == ["203.0.113.9:51848"]
    assert meet.camera_endpoints(answer, ipv6_here=True) == ["[2001:db8::9]:51848", "203.0.113.9:51848"]
    for bad in ({"rec": {"port": 0}, "ip": "1.2.3.4"}, {"rec": {"port": "1"}, "ip": "1.2.3.4"}, {"rec": []}, None):
        assert meet.camera_endpoints(bad) == []


def test_hub_publishes_on_a_change_and_every_six_hours_only(tmp_path):
    server, clock = FakeMeet(), Clock()
    vault = Vault()
    h, _ = make_hub(tmp_path, server, alive=lambda ip: True, clock=clock, vault=vault)
    h.meetTick()
    hub_id = h.meet_id()
    assert hub_id != meet.id_for(HUB) and meet.id_for(HUB) not in server.records, "the secret id only"
    assert server.records[hub_id] == ({"v": 1, "port": 51847, "lan": ["192.168.1.10"]}, "198.51.100.7")
    token = vault.data[meet.TOKEN_KEY].decode()
    assert len(token) == 48 and token not in repr(h.__dict__.get("_reach"))
    puts = server.puts
    for _ in range(30):  # half an hour, nothing changed: not even sent
        h.meetTick()
    assert server.puts == puts
    server.ip = "203.0.113.50"  # the PC moved to Starlink
    h.meetTick()
    assert server.records[hub_id][1] == "203.0.113.50" and server.writes == 2
    h._publisher._clock = lambda: clock.now + meet.REFRESH_S + 1
    h.meetTick()
    assert server.puts == puts + 2  # the 6-hour refresh
    # the same token after a restart (Credential Manager), so the id stays ours
    h2, _ = make_hub(tmp_path, server, alive=lambda ip: True, vault=vault)
    h2.meetTick()
    assert h2._publisher.state == "ok" and h2.meet_id() == hub_id


def test_hub_points_at_a_silent_camera_and_lets_go_when_it_answers(tmp_path):
    server, clock = FakeMeet(), Clock()
    answering = {"on": False}
    # reached over IPv6 only (no open IPv4 port): the hub points at the camera itself
    reach = lambda: {"state": "ipv6", "ok": True, "endpoints": ["198.51.100.7:51847", "192.168.1.10:51847"]}  # noqa: E731
    h, backend = make_hub(tmp_path, server, alive=lambda ip: answering["on"], clock=clock, reach=reach)
    camera_key = key(7)
    config = h.camera_config("cam-1", camera_key)
    assert f"meet={URL}" in config and f"meet_hub={h.meet_id()}" in config and "listen=51848" in config
    assert h.meet_id() != meet.id_for(HUB), "not the id anyone with an invitation code can work out"
    assert wh.plain_config(config) == wh.camera_config(h.address_of("cam-1"), HUB, h.endpoints())
    # the camera has not published yet: «Зв’язок» says why
    h.meetTick()
    assert "не повідомила" in h.meetReason("cam-1")
    # it published from a SIM card
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.20.3")
    clock.now += meet.CAMERA_EVERY_S
    h.meetTick()
    assert backend.requests[-1].splitlines()[0] == f"peer {camera_key} {h.address_of('cam-1')} 100.64.20.3:51848"
    assert "з’єднуюся" in h.meetReason("cam-1")
    applied = len(backend.requests)
    clock.now += meet.CAMERA_EVERY_S
    h.meetTick()
    assert len(backend.requests) == applied  # the same place: nothing applied again
    answering["on"] = True
    h.meetTick()
    assert h.meetReason("cam-1") == ""
    h.remove("cam-1")
    assert "cam-1" not in h._hints


def test_cgnat_pc_says_so_in_plain_words(tmp_path):
    server, clock = FakeMeet(), Clock()
    h, _ = make_hub(
        tmp_path,
        server,
        alive=lambda ip: False,
        clock=clock,
        reach=lambda: {"state": "cgnat", "ok": False, "message": wh.REACH_TEXT["cgnat"], "endpoints": []},
    )
    assert h.reach["message"] == wh.CGNAT_MEET_TEXT
    camera_key = key(8)
    h._book.put("cam-2", camera_key)
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.20.3")
    h.meetTick()
    assert (
        h.meetReason("cam-2") == "Інтернет ПК не приймає з’єднань (Starlink/SIM): пряме з’єднання з камерою не вдалося."
    )
    server.up = False
    h._publisher._sent = {}
    h.meetTick()
    assert h.meetReason("cam-2").startswith("Довідник недоступний")


def test_without_the_rendezvous_nothing_changes(tmp_path):
    h = wh.WireGuardHub(
        peers_path=tmp_path / "p.json",
        backend=FakeBackend(),
        reach=lambda: {"state": "public", "ok": True, "endpoints": ["198.51.100.7:51847"]},
        run_async=False,
        timer=False,
        platform="win32",
        meet_url="",
    )
    h.checkReach()
    config = h.camera_config("cam-1", key(9))
    assert "meet" not in config and "listen" not in config
    h.meetTick()
    assert h.meetReason("cam-1") == ""


def test_member_station_does_not_publish(tmp_path):
    server = FakeMeet()
    h = wh.WireGuardHub(
        peers_path=tmp_path / "p.json",
        backend=FakeBackend(),
        member=lambda: True,
        run_async=False,
        timer=False,
        platform="win32",
        meet_url=URL,
        meet_client=server,
        vault=Vault(),
    )
    h.meetTick()
    assert server.puts == 0


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="Windows PowerShell")
def test_apply_script_takes_an_endpoint_on_a_peer_line_and_nothing_else():
    pattern = re.search(r"\$line -notmatch '([^']+)'", wh.APPLY_SCRIPT).group(1)
    lines = {
        f"peer {key(1)} 10.47.1.0": True,
        f"peer {key(1)} 10.47.1.0 100.64.20.3:51848": True,
        f"peer {key(1)} 10.47.1.0 [2001:db8::9]:51848": True,
        f"peer {key(1)} 10.47.1.0 1.2.3.4:51848; calc": False,
        f"peer {key(1)} 10.47.1.0 host.example:51848": False,
    }
    for line, ok in lines.items():
        done = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "if ($env:L -match $env:P) { 'yes' } else { 'no' }",
            ],
            capture_output=True,
            text=True,
            env={**os.environ, "L": line, "P": pattern},
            timeout=60,
        )
        assert done.stdout.strip() == ("yes" if ok else "no"), line


class Session:
    """The camera over SSH: an old uhwg (before the rendezvous) refuses the new keys."""

    def __init__(self, knows_meet):
        self.knows_meet, self.conf, self.sets = knows_meet, "", 0

    def run(self, command):
        if command == wh.PUBKEY_COMMAND:
            return 0, key(11) + "\n"
        if command.startswith("cat "):
            return 0, self.conf
        if "uhwg set" in command:
            self.sets += 1
            lines = re.findall(r"'([^']*)'", command)[1:]  # after printf's format
            if any(line.startswith(wh.MEET_KEYS) for line in lines) and not self.knows_meet:
                return 2, "bad config"
            self.conf = "\n".join(lines) + "\n"
            return 0, ""
        return 1, ""


@pytest.mark.parametrize("knows_meet", [True, False])
def test_preparation_writes_the_rendezvous_only_where_uhwg_knows_it(tmp_path, knows_meet):
    import camera_prepare
    from types import SimpleNamespace

    h, _ = make_hub(tmp_path, FakeMeet(), alive=lambda ip: True)
    session = Session(knows_meet)
    step = camera_prepare.CameraPreparation._wireguard_step
    station = SimpleNamespace(_wireguard=h, _touch=camera_prepare.CameraTouch())
    out = step(station, session, "cam-1")
    assert out["state"] == "ok"
    assert ("meet_hub=" in session.conf) == knows_meet and "endpoint=" in session.conf
    sets = session.sets
    step(station, session, "cam-1")  # nothing new: an old camera is not rewritten
    assert session.sets - sets == (0 if knows_meet else 1)


def test_pc_moved_is_seen_in_2_s_and_published_at_once(tmp_path):
    """Owner, 2026-12-08: video back in under 10 s after the PC changed network. The PC's network is looked at every
    2 s; a change publishes the new place at once (a KV write only for a real change) and looks for the cameras every
    2 s for a minute."""
    server, clock = FakeMeet(), Clock()
    place = {"net": ("192.168.1.10", "", "192.168.1.1/7/aa:bb:cc:00:00:01")}
    h, _ = make_hub(tmp_path, server, alive=lambda ip: False, clock=clock)
    h._net_look = lambda: place["net"]
    moved = []
    h.networkChanged.connect(lambda: moved.append(clock.now))
    h.meetTick()
    writes = server.writes
    h.netLook()
    h.netLook()
    assert moved == [] and server.writes == writes, "the same network: nothing"
    # Another Wi-Fi with the same addresses: only its router's MAC differs.
    place["net"] = ("192.168.1.10", "", "192.168.1.1/7/aa:bb:cc:00:00:02")
    server.ip = "203.0.113.50"
    h.netLook()
    assert moved == [clock.now] and server.records[h.meet_id()][1] == "203.0.113.50"
    assert server.writes == writes + 1
    assert h._meet_timer.interval() == meet.FAST_EVERY_S * 1000
    # a silent camera's record is read every 2 s now, not every 30 s
    camera_key = key(7)
    h.camera_config("cam-1", camera_key, has="")  # a new camera: it never held the older id
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.20.3")
    h.meetTick()
    clock.now += meet.FAST_EVERY_S
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.20.9")
    h.meetTick()
    assert h._hints["cam-1"] == "100.64.20.9:51848"
    clock.now += meet.FAST_S
    h.meetTick()
    assert h._meet_timer.interval() == meet.EVERY_S * 1000, "a minute later: the usual pace"
    assert server.writes == writes + 1, "reads only while looking"


def test_heartbeat_goes_to_each_camera_through_the_tunnel(tmp_path):
    sent = []
    h, _ = make_hub(tmp_path, FakeMeet(), alive=lambda ip: True)
    h._heartbeat_send = sent.append
    h.camera_config("cam-1", key(7))
    h.camera_config("cam-2", key(8))
    h.heartbeat()
    assert sorted(sent) == sorted([h.address_of("cam-1"), h.address_of("cam-2")])


def test_reconnect_from_the_camera_window_looks_fast_and_cuts_nothing(tmp_path):
    """The camera ⚙ «Перепідключити тунель» (owner 2026-12-16): fast looks for a minute, a heartbeat, no relay dropped,
    no «network changed» for the rest of the station (the cameras are not re-pointed)."""
    sent, moved = [], []
    h, _ = make_hub(tmp_path, FakeMeet(), alive=lambda ip: True)
    h._heartbeat_send = sent.append
    h.networkChanged.connect(lambda: moved.append(1))
    h.camera_config("cam-1", key(7))
    h.reconnect()
    assert h._fast() and h._meet_timer.interval() == int(meet.FAST_EVERY_S * 1000)
    assert sent == [h.address_of("cam-1")] and moved == [] and not h._drop_relays


def test_the_hub_knocks_on_an_answering_camera_rarely_and_never_while_its_agent_answers(tmp_path):
    """Owner's camera, 2026-12-08: knocks on its SSH port from the hub's tunnel address too. Its agent answering there
    = alive with no packet; otherwise one knock per look (once a minute)."""
    import camera_journal

    camera_journal.clear()
    knocks, clock = [], Clock()
    h, _ = make_hub(tmp_path, FakeMeet(), alive=lambda ip: knocks.append(ip) or True, clock=clock)
    h.camera_config("cam-1", key(7))
    ip = h.address_of("cam-1")
    h.meetTick()
    assert knocks == [ip], "no agent there: one knock per look"
    knocks.clear()
    camera_journal.heard(ip, agent=True)
    for _ in range(6):
        h.meetTick()
        clock.now += 10
    assert knocks == []
    camera_journal.clear()


def test_a_gateway_mac_that_could_not_be_read_is_no_move():
    # SendARP fails now and then: «moved» every few seconds kept the hub knocking every 2 s for ever.
    a = ("192.168.0.20", "", "192.168.0.1/19/b0:19:21:0d:f0:a0")
    assert wh.same_place(a, ("192.168.0.20", "", "192.168.0.1/19/"))
    assert not wh.same_place(a, ("192.168.0.20", "", "192.168.0.1/19/aa:bb:cc:dd:ee:ff"))
    assert not wh.same_place(a, ("10.0.0.5", "", "10.0.0.1/7/"))


def test_the_hub_never_knocks_a_camera_whose_agent_answers_over_the_lan(tmp_path):
    """Owner's camera, 2026-12-09: the rendezvous look knocked the tunnel address once a minute while the agent answered
    over the LAN. The camera is there: its own uhwg keeps the tunnel."""
    import camera_journal

    camera_journal.clear()
    knocks, clock = [], Clock()
    h, _ = make_hub(tmp_path, FakeMeet(), alive=lambda ip: knocks.append(ip) or True, clock=clock)
    h.camera_config("cam-1", key(7))
    for _ in range(6):
        camera_journal.heard("192.168.1.10", agent=True, device="cam-1")
        h.meetTick()
        clock.now += 60
    assert knocks == []
    camera_journal.clear()


class TurnMeet(FakeMeet):
    """The worker's POST /v1/turn/<id>: TURN credentials only for the owner of a record (501 without a TURN key)."""

    def __init__(self, has_turn=True):
        super().__init__()
        self.has_turn, self.turns = has_turn, 0

    def turn(self, record_id, token):
        self.turns += 1
        if record_id not in self.records or self.tokens.get(record_id) != token:
            return 403, None
        if not self.has_turn:
            return 501, None
        return 200, {"urls": ["turn:turn.example.test:3478?transport=udp"], "username": "u", "credential": "c"}


def test_the_hub_is_checked_from_outside_through_a_turn_relay(tmp_path, monkeypatch):
    import hub_probe

    server, clock, vault = TurnMeet(), Clock(), Vault()
    sent = []

    def fake_probe(ip, port, hub_key, private, ice, **kw):
        sent.append((ip, port, hub_key, hub_probe.public_of(private), ice["username"]))
        return True

    monkeypatch.setattr(hub_probe, "probe", fake_probe)
    h, backend = make_hub(tmp_path, server, alive=lambda ip: True, clock=clock, vault=vault)
    assert h._probe("198.51.100.7", 51847) is True
    probe_pub = hub_probe.public_of(vault.data[wh.PROBE_KEY].decode())
    # The probe's own peer is on the hub (outside the cameras' range); the hub's record was published first.
    assert backend.requests[-1].endswith(f"peer {probe_pub} {wh.PROBE_IP}\n")
    assert sent == [("198.51.100.7", 51847, HUB, probe_pub, "u")] and server.turns == 2
    # Credentials are reused for a few minutes; the peer is not applied again.
    applied = len(backend.requests)
    assert h._probe("198.51.100.7", 51847) is True and server.turns == 2 and len(backend.requests) == applied
    clock.now += wh.TURN_REUSE_S
    h._probe("198.51.100.7", 51847)
    assert server.turns == 3
    # The same probe key next run (kept in Credential Manager).
    h2, _ = make_hub(tmp_path, server, alive=lambda ip: True, vault=vault)
    assert h2._probe_public() == probe_pub


def test_without_a_turn_key_the_hub_says_not_checked(tmp_path, monkeypatch):
    import hub_probe

    monkeypatch.setattr(hub_probe, "probe", lambda *a, **k: pytest.fail("no relay to probe from"))
    server, clock = TurnMeet(has_turn=False), Clock()
    h, _ = make_hub(tmp_path, server, alive=lambda ip: True, clock=clock)
    assert h._probe("198.51.100.7", 51847) is None
    turns = server.turns
    clock.now += 60
    assert h._probe("198.51.100.7", 51847) is None and server.turns == turns  # asked again only after 10 min
    # Without the rendezvous at all: no probe peer, nothing checked.
    plain, backend = make_hub(tmp_path, server, alive=lambda ip: True)
    plain._publisher = None
    assert plain._probe("198.51.100.7", 51847) is None and plain._probe_public() == ""


def test_the_video_port_is_sent_to_from_the_same_relay(tmp_path, monkeypatch):
    # «Адреса станції» (station_reach): the hub's TURN credentials, only a send (the listener looks).
    import hub_probe

    sent = []
    monkeypatch.setattr(
        hub_probe, "send_from_outside", lambda ip, port, data, ice: sent.append((ip, port, data)) or True
    )
    h, _ = make_hub(tmp_path, TurnMeet(), alive=lambda ip: True)
    assert h.send_from_outside("198.51.100.7", 5600, b"UHUDPx") is True and sent == [("198.51.100.7", 5600, b"UHUDPx")]
    none, _ = make_hub(tmp_path, TurnMeet(has_turn=False), alive=lambda ip: True)
    assert none.send_from_outside("198.51.100.7", 5600, b"UHUDPx") is None


def test_a_closed_port_is_looked_at_again_soon_and_after_a_network_change(tmp_path):
    server = TurnMeet()
    answers = [{"state": "closed", "ok": False, "message": "x", "endpoints": []}]
    h, _ = make_hub(tmp_path, server, alive=lambda ip: True, reach=lambda: dict(answers[-1]))
    assert h._timer.interval() == wh.CHECK_BAD_S * 1000
    answers.append({"state": "open", "ok": True, "message": "y", "endpoints": []})
    h.networkMoved()
    assert h.reach["state"] == "open" and h._timer.interval() == wh.CHECK_OK_S * 1000


def test_the_routers_port_is_given_back_at_exit(tmp_path):
    class Opener:
        closed = []

        def close(self, port, method):
            self.closed.append((port, method))
            return True

    h, _ = make_hub(tmp_path, TurnMeet(), alive=lambda ip: True)
    assert h.close_port() is False  # nothing opened
    h._opener, h._mapped = Opener(), {"method": "natpmp", "externalPort": 51847}
    h.shutdown()
    assert Opener.closed == [(wh.PORT, "natpmp")] and h._mapped is None


def test_client_asks_the_worker_for_turn_credentials():
    import io
    import json

    seen = []

    class Answer(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(request, timeout):
        seen.append((request.get_method(), request.full_url, request.get_header("Authorization")))
        body = {"iceServers": {"urls": ["turn:t.test:3478"], "username": "u", "credential": "c"}}
        return Answer(json.dumps(body).encode())

    client = meet.Client(URL, opener)
    status, ice = client.turn("a" * 32, "t" * 30)
    assert status == 200 and ice["username"] == "u"
    assert seen == [("POST", URL + "/v1/turn/" + "a" * 32, "Bearer " + "t" * 30)]
    assert client.turn("bad", "t" * 30) == (404, None)


def test_a_flying_camera_that_went_silent_is_looked_for_every_2_s_without_knocks(tmp_path):
    """Owner 2026-12-11, Starlink proposal 4: the drone's dish restarted (new public address); the station used to read
    the camera's record only every 30 s. Now a camera whose agent was answering is looked for every 2 s, its SSH port
    is never knocked meanwhile, this hub is not published every 2 s, and after LOST_FAST_S the old pace is back."""
    import camera_journal

    camera_journal.clear()
    server, clock, knocks = FakeMeet(), Clock(), []
    h, backend = make_hub(tmp_path, server, alive=lambda ip: knocks.append(ip) or False, clock=clock)
    camera_key = key(7)
    h.camera_config("cam-1", camera_key)
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.20.3")
    camera_journal.heard(h.address_of("cam-1"), agent=True, device="cam-1")
    h.lostLook()  # flying: its agent answers
    assert knocks == [] and "cam-1" not in h._hints
    camera_journal.clear()  # the drone's dish restarts: the agent goes silent
    puts = server.puts
    clock.now += 2
    h.lostLook()
    assert "cam-1" not in h._hints and knocks == [], "2 s of silence (a handover): nothing yet"
    clock.now += 2
    h.lostLook()
    assert h._hints["cam-1"] == "100.64.20.3:51848", "looked for at once, not at the next minute's look"
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.77.5")  # it published its new place
    clock.now += meet.FAST_EVERY_S
    h.lostLook()
    assert h._hints["cam-1"] == "100.64.77.5:51848", "the new place taken 2 s later"
    assert backend.requests[-1].splitlines()[0].endswith("100.64.77.5:51848")
    assert knocks == [] and server.puts == puts, "no knock on the camera, this hub not published every 2 s"
    applied = len(backend.requests)
    for _ in range(10):  # the same record: nothing applied again
        clock.now += meet.FAST_EVERY_S
        h.lostLook()
    assert len(backend.requests) == applied
    clock.now += meet.LOST_FAST_S
    assert not h._just_lost("cam-1")
    h.meetTick()
    assert knocks, "minutes later: the old pace (a knock per look, a record read every 30 s)"
    camera_journal.clear()


def test_a_pc_reachable_from_outside_never_overrides_where_the_camera_dialled_in_from(tmp_path):
    """2026-12-11 bench, PC on a wired white IPv4, drone on Starlink: the camera came back by itself through the PC's
    open port, then the hub set the camera's rendezvous address (its carrier NAT's dead port) as the peer's endpoint
    and the tunnel stood until the camera's next keepalive (18 s instead of 3). Reachable here = no hints."""
    server, clock = FakeMeet(), Clock()
    open_port = lambda: {"state": "upnp", "ok": True, "endpoints": ["198.51.100.7:51847"]}  # noqa: E731
    h, backend = make_hub(tmp_path, server, alive=lambda ip: False, clock=clock, reach=open_port)
    camera_key = key(7)
    h.camera_config("cam-1", camera_key)
    h._reach_done(open_port())
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.20.3")
    h.meetTick()
    assert "cam-1" not in h._hints and all(len(r.split()) == 3 for r in backend.requests[-1].splitlines())
    h._net_seen = ("192.168.5.20", "", "gw-b")  # moved: the old network's answer says nothing about this one
    clock.now += meet.CAMERA_EVERY_S
    h.meetTick()
    assert h._hints["cam-1"] == "100.64.20.3:51848"


def test_a_router_that_went_over_to_its_backup_line_lets_the_hub_point_at_the_camera_again(tmp_path):
    """The router itself switched to its backup line (another provider, a Starlink): this PC's own addresses are the
    same, only the public IPv4 the rendezvous sees changed. The open port of the old line says nothing then."""
    server, clock = FakeMeet(), Clock()
    open_port = lambda: {"state": "upnp", "ok": True, "endpoints": [f"{server.ip}:51847"]}  # noqa: E731
    h, _ = make_hub(tmp_path, server, alive=lambda ip: False, clock=clock, reach=open_port)
    camera_key = key(7)
    h.camera_config("cam-1", camera_key)
    h._reach_done(open_port())
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848, "v6": ["2a0d:3341::5"]}, "100.64.20.3")
    h.meetTick()
    assert "cam-1" not in h._hints
    server.ip = "100.70.1.2"  # the backup Starlink's carrier NAT
    clock.now += meet.CAMERA_EVERY_S
    h.meetTick()
    assert "cam-1" in h._hints


def test_pc_moved_while_a_look_runs_is_published_right_after_it(tmp_path):
    """Owner 2026-12-11 («максимально швидке з’єднання»): the PC moved while the rendezvous' thread was still busy
    with the last look (its publish may have gone out from the old network). The new place goes out right after it,
    not at the next fast look."""
    server, clock = FakeMeet(), Clock()
    h, _ = make_hub(tmp_path, server, alive=lambda ip: False, clock=clock)
    h.meetTick()
    h._meet_busy = True  # a look still running
    server.ip = "203.0.113.77"
    h.networkMoved()
    assert server.records[h.meet_id()][1] != "203.0.113.77", "not while busy"
    h._meet_done(False)
    QCoreApplication.processEvents()
    assert server.records[h.meet_id()][1] == "203.0.113.77"
    assert not h._meet_again


def test_a_camera_with_two_addresses_keeps_each_a_few_seconds():
    """At a 2-s pace each address (IPv4, IPv6) still gets ROTATE_S: the hub's SYSTEM task is never run every 2 s."""
    server, clock = FakeMeet(), Clock()
    camera_key = key(7)
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848, "v6": ["2a0d:3341::5"]}, "100.64.20.3")
    finder = meet.CameraFinder(server, clock)
    seen = []
    for _ in range(8):
        seen.append(finder.next_endpoint("cam-1", camera_key, True, meet.FAST_EVERY_S))
        clock.now += meet.FAST_EVERY_S
    assert seen[0] == "[2a0d:3341::5]:51848", "IPv6 first: no NAT there"
    changes = sum(1 for a, b in zip(seen, seen[1:]) if a != b)
    assert 1 <= changes <= len(seen) * meet.FAST_EVERY_S // meet.ROTATE_S
    server.records[meet.id_for(camera_key)] = ({"v": 1, "port": 51848}, "100.64.9.9")
    assert finder.next_endpoint("cam-1", camera_key, True, meet.FAST_EVERY_S) == "100.64.9.9:51848", "new: at once"


def test_the_rendezvous_is_asked_over_ipv4_first_and_any_way_without_it():
    """Owner's Starlink 2026-12-11: a dual-stack PC asked over IPv6 and the hub's record held no IPv4 (a camera without
    IPv6 could not find it). IPv4 first; a PC with no IPv4 way still reaches the worker."""
    import io
    import urllib.error

    client = meet.Client(URL)
    assert len(client._opens) == 2
    tried = []

    class Answer(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def no_v4(request, timeout):
        tried.append("v4")
        raise urllib.error.URLError("no IPv4 route")

    def any_way(request, timeout):
        tried.append("any")
        return Answer(b'{"ip": "203.0.113.9"}')

    client._opens = [no_v4, any_way]
    assert client.my_ip() == "203.0.113.9" and tried == ["v4", "any"]


# --- the hub's secret id (audit 2026-12-18): a record says where the station is, and a GET needs no token --------------
def test_the_hubs_id_cannot_be_worked_out_from_its_public_key():
    token = "t" * 48
    secret = meet.hub_id_for(HUB, token)
    assert meet.ID.fullmatch(secret) and secret != meet.id_for(HUB)
    assert secret == meet.hub_id_for(HUB, token), "the same at every start"
    assert secret != meet.hub_id_for(HUB, "u" * 48) and secret != meet.hub_id_for(key(3), token)
    assert token not in secret
    assert meet.hub_id_for(HUB, "") == meet.id_for(HUB), "no token: the older id"


def test_without_a_kept_token_the_hub_stays_on_the_older_id(tmp_path):
    """A token for this run only would give the cameras an id that is dead at the next start."""

    class NoVault:
        available = False

        def get(self, k):
            raise OSError("no Credential Manager")

        def put(self, k, v):
            raise OSError("no Credential Manager")

    server = FakeMeet()
    h, _ = make_hub(tmp_path, server, alive=lambda ip: True, vault=NoVault())
    h.meetTick()
    assert h.meet_id() == meet.id_for(HUB) and list(server.records) == [meet.id_for(HUB)]
    assert f"meet_hub={meet.id_for(HUB)}" in h.camera_config("cam-1", key(7))


def test_the_older_id_is_published_only_while_a_camera_still_holds_it(tmp_path):
    """A camera prepared by an older station looks for the hub under the public id: it must find the PC after a
    network change until its config is rewritten. Once every camera's config was seen without that id, the hub's
    place is no longer written where anyone with an invitation code could read it."""
    server, clock = FakeMeet(), Clock()
    h, _ = make_hub(tmp_path, server, alive=lambda ip: True, clock=clock)
    old, new = meet.id_for(HUB), h.meet_id()
    h._book.put("cam-1", key(7))  # a camera from before the update: what it holds is not known
    h.meetTick()
    assert server.records[new] == server.records[old], "both: the camera may still ask the older one"
    # «Підготовка» saw the older id in its config (and now writes the new one): still both
    config = h.camera_config("cam-1", key(7), has=old)
    assert f"meet_hub={new}" in config
    server.ip = "203.0.113.50"
    h.meetTick()
    assert server.records[old][1] == server.records[new][1] == "203.0.113.50"
    # the next check saw the new id on the camera: the older record is left alone (it lapses on the worker)
    h.camera_config("cam-1", key(7), has=new)
    server.ip = "203.0.113.77"
    h.meetTick()
    assert server.records[new][1] == "203.0.113.77" and server.records[old][1] == "203.0.113.50"
    # kept across a restart of the station
    again, _ = make_hub(tmp_path, server, alive=lambda ip: True, vault=h._vault)
    assert again.meet_id() == new and not again._legacy_meet()
    # a camera with an older uhwg (no rendezvous in its config) never asks: no older record for it either
    again.camera_config("cam-2", key(8), has="")
    assert not again._legacy_meet()
    # a camera a member's older station prepared (it does not say what the camera holds): the older id again
    again.camera_join("cam-3", key(9))
    assert again._legacy_meet()
    # the same camera flashed anew (another key): not known again
    again.camera_config("cam-1", key(10))
    assert "meet" not in again._book.items()["cam-1"]


def test_a_failed_write_under_the_older_id_does_not_hide_the_hubs_state(tmp_path):
    server = FakeMeet()
    h, _ = make_hub(tmp_path, server, alive=lambda ip: True)
    h._book.put("cam-1", key(7))
    server.tokens[meet.id_for(HUB)] = "someone-else"  # the older id taken by another writer
    h.meetTick()
    assert h._publisher.state == "ok" and h.meet_id() in server.records


def test_a_members_camera_is_told_the_group_hubs_secret_id(tmp_path):
    class Server:
        def __init__(self, owner):
            self.owner, self.has = owner, []

        def wireguard_station(self, k):
            return self.owner.station_join("abcdef0123", k)

        def wireguard_camera(self, camera_id, k, has=None):
            self.has.append(has)
            return self.owner.camera_join(camera_id, k, has=has)

        def wireguard_hub_endpoint(self):
            return "198.51.100.7:51847"

    class MemberBackend(FakeBackend):
        def public_key(self):
            return key(150)

    (tmp_path / "o").mkdir()
    (tmp_path / "m").mkdir()
    owner, _ = make_hub(tmp_path / "o", FakeMeet(), alive=lambda ip: True)
    server = Server(owner)
    member = wh.WireGuardHub(
        peers_path=tmp_path / "m" / "wg-peers.json",
        backend=MemberBackend(),
        member=lambda: True,
        server=server,
        run_async=False,
        timer=False,
        platform="win32",
        meet_url=URL,
    )
    member.checkReach()
    assert member.state == "ready" and member.meet_id() == owner.meet_id() != meet.id_for(HUB)
    config = member.camera_config("cam-m", key(7), has=meet.id_for(HUB))
    assert f"meet_hub={owner.meet_id()}" in config and server.has == [meet.id_for(HUB)]
    assert owner._legacy_meet(), "that camera held the older id a moment ago"
    member.camera_config("cam-m", key(7), has=owner.meet_id())
    assert not owner._legacy_meet()
    assert member.signature() == owner.signature()
    # an older group server gives no id: the member's camera keeps the public one (the only one that hub publishes)
    info = wh.WireGuardHub._clean_info({"hubKey": HUB, "endpoints": ["198.51.100.7:51847"], "meetHub": "x" * 32})
    assert info["meetHub"] == ""
    assert f"meet_hub={meet.id_for(HUB)}" in wh.camera_config("10.47.1.0", HUB, ["198.51.100.7:51847"], URL, "")
    with pytest.raises(ValueError):
        wh.camera_config("10.47.1.0", HUB, ["198.51.100.7:51847"], URL, "not-an-id")


def test_a_record_names_the_inside_port_only_when_the_router_gave_another():
    assert meet.hub_record(51847, lan=["192.168.1.10"], inside=51847) == {
        "v": 1,
        "port": 51847,
        "lan": ["192.168.1.10"],
    }
    assert meet.hub_record(51849, inside=51847) == {"v": 1, "port": 51849, "in": 51847}
    assert "in" not in meet.hub_record(51849)


class Unread:
    """A key store that holds the token but cannot be read for the first ``fails`` times."""

    available = True

    def __init__(self, items, fails):
        self.items, self.fails, self.puts = dict(items), fails, 0

    def get(self, k):
        if self.fails > 0:
            self.fails -= 1
            raise OSError("the key store did not answer")
        return self.items.get(k)

    def put(self, k, v):
        self.puts += 1
        self.items[k] = bytes(v)


def test_a_token_that_could_not_be_read_is_never_answered_with_a_new_one():
    """Audit 2026-12-31: one failed read made a new token over the kept one, and with it another id of this station: its
    group in the cloud did not know the server any more, for good."""
    kept = b"k" * 48
    vault = Unread({meet.TOKEN_KEY: kept}, fails=2)
    token = meet.HubToken(vault)
    assert token.get() == "" and token.get() == "" and not token.kept
    assert token.get() == kept.decode() and token.kept
    assert vault.puts == 0 and vault.items[meet.TOKEN_KEY] == kept
    fresh = Unread({}, fails=1)
    token = meet.HubToken(fresh)
    assert token.get() == "" and not fresh.items
    made = token.get()
    assert made and fresh.items[meet.TOKEN_KEY] == made.encode(), "surely none: made once and kept"


def test_while_the_token_cannot_be_read_the_hub_publishes_nothing_and_tells_no_camera(tmp_path):
    server, vault = FakeMeet(), Unread({meet.TOKEN_KEY: b"k" * 48}, fails=10**6)
    h, _ = make_hub(tmp_path, server, alive=lambda ip: True, vault=vault)
    h.meetTick()
    assert h.meet_id() == "" and not server.records, "not under the older public id either"
    assert h.direct_box() == "" and h.signature() == "" and not h.settled()
    assert h.camera_config("cam-1", key(7)) == ""
    assert h.info()["meetHub"] == "" and h.info()["hubKey"] == HUB
    vault.fails = 0
    h.meetTick()
    right = meet.hub_id_for(HUB, "k" * 48)
    assert h.meet_id() == right and right in server.records and h.settled() and h.signature()
    assert f"meet_hub={right}" in h.camera_config("cam-1", key(7))


@pytest.mark.parametrize(
    "status, text",
    [(200, "прочитано"), (404, "ще не опубліковано"), (0, "не відповів"), (503, "відповів з помилкою")],
)
def test_the_flight_journal_says_what_the_answer_means(monkeypatch, status, text):
    """A camera that never published its record (404) is an expected answer, not a bare «uh-meet 404» like a fault."""
    import flight_recorder

    noted = []
    monkeypatch.setattr(flight_recorder, "event", lambda ev, said="", **more: noted.append((ev, said, more)))
    client = meet.Client(URL)
    monkeypatch.setattr(client, "_call", lambda *a, **k: (status, {}))
    client.get("a" * 32)
    [(ev, said, more)] = noted
    assert ev == "meet" and text in said and more == {"status": status}
