import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication

import wireguard_hub as wh


def key(n: int) -> str:
    return base64.b64encode(bytes([n]) * 32).decode()


HUB = key(200)


class FakeBackend:
    def __init__(self, installed=True, ok=True):
        self._installed, self.ok = installed, ok
        self.requests = []  # the hub's part of each request, as before the direct tunnels
        self.direct = []  # its «self» and «cam» lines (direct tunnels), apart
        self.setups = []

    def installed(self):
        return self._installed

    def wireguard_present(self):
        return self._installed

    def public_key(self):
        return HUB

    def apply(self, text):
        lines = text.splitlines(keepends=True)
        self.requests.append("".join(x for x in lines if not x.startswith(("self ", "cam "))))
        self.direct.append("".join(x for x in lines if x.startswith(("self ", "cam "))))
        return self.ok, "ok" if self.ok else "error"

    def setup(self, msi, run=None):
        self.setups.append(msi)
        self._installed = True
        return 0


def hub(tmp_path, backend=None, member=False, reach=None, **kw):
    reach = reach or (lambda: {"state": "upnp", "ok": True, "endpoints": ["203.0.113.5:51847", "192.168.1.10:51847"]})
    kw.setdefault("trial", False)  # (the tests' own data folder is not Windows' one: a trial by itself)
    return wh.WireGuardHub(
        peers_path=tmp_path / "wg-peers.json",
        backend=backend if backend is not None else FakeBackend(),
        member=lambda: member,
        reach=reach,
        run_async=False,
        timer=False,
        platform="win32",
        **kw,
    )


def test_peer_book_gives_each_camera_its_own_address_and_keeps_it(tmp_path):
    book = wh.PeerBook(tmp_path / "p.json")
    a = book.put("cam-a", key(1))
    b = book.put("cam-b", key(2))
    assert a == "10.47.1.0" or a.startswith("10.47.")
    assert a != b and wh.HUB_IP not in (a, b)
    assert book.put("cam-a", key(3)) == a  # a new key (reflashed camera) keeps its address
    again = wh.PeerBook(tmp_path / "p.json")
    assert again.address_of("cam-a") == a and again.items()["cam-a"]["key"] == key(3)
    with pytest.raises(ValueError):
        book.put("cam-c", key(2))  # another camera's key
    with pytest.raises(ValueError):
        book.put("cam-c", "not a key")
    assert book.remove("cam-a") and not book.remove("cam-a")
    assert book.request_text() == f"peer {key(2)} {b}\n"


def test_peer_book_ignores_anything_odd_in_its_file(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(
        json.dumps({"peers": {"a": {"key": key(1), "ip": "10.47.0.1"}, "b": {"key": "x", "ip": "10.47.1.9"}}})
    )
    assert wh.PeerBook(path).items() == {}


def test_camera_config_and_command_are_plain_and_checked():
    text = wh.camera_config("10.47.1.4", HUB, ["203.0.113.5:51847", "[2001:db8::1]:51847"])
    assert text.splitlines() == [
        "address=10.47.1.4/16",
        "allowed=10.47.0.0/24",  # the hub PC and the group's stations, never another camera
        f"hub_key={HUB}",
        "endpoint=203.0.113.5:51847",
        "endpoint=[2001:db8::1]:51847",
        "keepalive=15",
    ]
    command = wh.set_command(text)
    assert command.startswith("printf '%s\\n' 'address=10.47.1.4/16'") and command.endswith(
        "| /usr/bin/uhwg set && /usr/bin/uhwg restart"
    )
    for bad in (("10.47.1.4", "x", ["1.2.3.4:5"]), ("8.8.8.8", HUB, ["1.2.3.4:5"]), ("10.47.1.4", HUB, ["a;b:1"])):
        with pytest.raises(ValueError):
            wh.camera_config(*bad)
    with pytest.raises(ValueError):
        wh.camera_config("10.47.1.4", HUB, [])
    with pytest.raises(ValueError):
        wh.set_command("address=1'; reboot; '")


def test_parse_status():
    out = wh.parse_status("pub=K\naddress=10.47.1.4/16\nstate=up\nendpoint=1.2.3.4:51847\nhandshake=7\nrx=10\ntx=x\n")
    assert out == {
        "pub": "K",
        "address": "10.47.1.4/16",
        "state": "up",
        "endpoint": "1.2.3.4:51847",
        "handshake": 7,
        "rx": 10,
    }


class Opener:
    """station_reach.PortOpener's face: the router's own address and a UDP mapping (UPnP / PCP / NAT-PMP)."""

    def __init__(self, router="", forwards=True, method="upnp", external=51847):
        self.router, self.forwards, self.method, self.external, self.calls = router, forwards, method, external, []

    def router_ip(self):
        return self.router

    def open(self, port, lease):
        self.calls.append((port, lease))
        if not self.forwards:
            return {"ok": False, "answered": bool(self.router), "code": 0}
        return {"ok": True, "method": self.method, "lease": lease, "externalPort": self.external}


def reach(seen="", router="", lan="192.168.1.10", v6="", forwards=True, probe=None, **kw):
    opener = Opener(router, forwards, **kw)
    out = wh.reachability(51847, opener, lambda: seen, lambda: lan, lambda: v6, probe, "192.168.1.1")
    return out, opener


def test_reachability_says_how_drones_reach_this_pc():
    out, opener = reach("93.184.216.34", "93.184.216.34")
    assert out["state"] == "upnp" and out["ok"] and opener.calls == [(51847, wh.LEASE_S)]
    assert out["endpoints"] == ["93.184.216.34:51847", "192.168.1.10:51847"] and out["verified"] is None
    assert out["map"] == {"method": "upnp", "externalPort": 51847} and out["steps"] == []
    # No router answered and nothing checked from outside: unknown, never «open»; the steps say how to forward it.
    out, _ = reach("93.184.216.34", "", forwards=False)
    assert out["state"] == "manual" and not out["ok"] and "UDP" not in out["message"]
    assert any("UDP, порт 51847" in s and "192.168.1.10" in s for s in out["steps"])
    assert any("Starlink або SIM" in s for s in out["steps"]) and out["gateway"] == "192.168.1.1"
    out, opener = reach("93.184.216.34", lan="93.184.216.34")
    assert out["state"] == "public" and not opener.calls
    # A shared (CGNAT) address: never any port forwarding advice.
    out, opener = reach("198.51.100.7", "100.64.3.2")
    assert out["state"] == "cgnat" and not out["ok"] and not opener.calls and out["steps"] == []
    assert out["endpoints"] == ["192.168.1.10:51847"] and "Польоти в локальній мережі" in out["cgnatHelp"]
    out, _ = reach("198.51.100.7", "100.64.3.2", v6="2001:db8::5")
    assert out["state"] == "ipv6" and out["ok"] and out["endpoints"] == ["[2001:db8::5]:51847", "192.168.1.10:51847"]
    out, _ = reach("198.51.100.7", "192.168.100.1")
    assert out["state"] == "double-nat" and any("режим моста" in s for s in out["steps"])
    out, _ = reach("", "")
    assert out["state"] == "no-internet" and out["endpoints"] == ["192.168.1.10:51847"]


def test_reachability_is_checked_from_outside():
    asked = []

    def probe(answer):
        return lambda ip, port: asked.append((ip, port)) or answer

    out, _ = reach("93.184.216.34", "93.184.216.34", probe=probe(True))
    assert out["state"] == "open" and out["ok"] and out["verified"] is True and asked == [("93.184.216.34", 51847)]
    assert "Перевірено ззовні" in out["message"]
    # The router said yes, but nothing came from outside: another router in front of it.
    out, _ = reach("93.184.216.34", "93.184.216.34", probe=probe(False))
    assert out["state"] == "closed-mapped" and not out["ok"] and out["steps"]
    # No router answered, but the port was forwarded by hand: green, checked.
    out, _ = reach("93.184.216.34", "", forwards=False, probe=probe(True))
    assert out["state"] == "open" and out["ok"]
    out, _ = reach("93.184.216.34", "", forwards=False, probe=probe(False))
    assert out["state"] == "closed" and not out["ok"] and out["message"] == wh.REACH_TEXT["closed"]
    # PCP / NAT-PMP may give another outside port: the camera dials that one and the probe checks it.
    asked.clear()
    out, _ = reach("93.184.216.34", "93.184.216.34", method="pcp", external=61000, probe=probe(True))
    assert asked == [("93.184.216.34", 61000)] and out["endpoints"][0] == "93.184.216.34:61000"
    assert out["method"] == "pcp"
    out, _ = reach("93.184.216.34", lan="93.184.216.34", probe=probe(False))
    assert out["state"] == "closed-public"
    out, _ = reach("93.184.216.34", "", forwards=False, probe=lambda ip, port: 1 / 0)
    assert out["state"] == "manual" and out["verified"] is None  # a broken check is «not checked»
    # Behind CGNAT the probe is never sent (it could only fail).
    asked.clear()
    reach("198.51.100.7", "100.64.3.2", probe=probe(True))
    assert asked == []


def test_runtime_gives_a_camera_its_config_and_takes_it_off_when_lost(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    assert runtime.state == "ready"
    runtime.checkReach()
    config = runtime.camera_config("cam-a", key(1))
    address = runtime.address_of("cam-a")
    assert f"address={address}/16" in config and f"hub_key={HUB}" in config
    assert "endpoint=203.0.113.5:51847" in config
    assert backend.requests[-1] == f"peer {key(1)} {address}\n"
    sig = runtime.signature()
    runtime._reach_done({"endpoints": ["198.51.100.1:51847"]})
    assert runtime.signature() != sig  # the hub's address changed: cameras are told again
    assert runtime.remove("cam-a") and backend.requests[-1] == ""
    assert runtime.address_of("cam-a") == ""


def test_runtime_without_a_hub_gives_nothing(tmp_path):
    runtime = hub(tmp_path, FakeBackend(installed=False))
    assert runtime.state == "absent" and "лише в локальній мережі" in runtime.message
    assert runtime.camera_config("cam-a", key(1)) == ""
    member = hub(tmp_path, FakeBackend(), member=True)
    assert member.state == "joining" and member.camera_config("cam-a", key(1)) == ""
    refused = hub(tmp_path, FakeBackend(ok=False))
    refused.checkReach()
    assert refused.camera_config("cam-b", key(2)) == ""


def test_install_downloads_only_a_signed_installer(tmp_path):
    backend = FakeBackend(installed=False)
    got = []
    runtime = hub(
        tmp_path, backend, download=lambda url, target: got.append(url) or target.write_bytes(b"x"), verify=lambda p: 1
    )
    runtime.install()
    assert got == [wh.INSTALLER_URL] and len(backend.setups) == 1 and runtime.state == "ready"
    unsigned = hub(
        tmp_path, FakeBackend(installed=False), download=lambda u, t: t.write_bytes(b"x"), verify=lambda p: False
    )
    unsigned.install()
    assert unsigned.state == "failed" and "не підписаний" in unsigned.message


def test_windows_backend_writes_public_keys_and_runs_the_task(tmp_path):
    request = tmp_path / "data" / "FPV-Uhyliant" / "wireguard" / "request"
    state = request.with_name("state")  # the SYSTEM task's own folder: the station only reads it
    request.mkdir(parents=True)
    state.mkdir()
    (state / "hub.pub").write_text(HUB + "\n")
    (tmp_path / "pf" / "WireGuard").mkdir(parents=True)
    (tmp_path / "pf" / "WireGuard" / "wireguard.exe").write_bytes(b"")
    calls, lists = [], []

    def run(args, **kw):
        calls.append(args)
        # as the task does: its answer ends with the hash of the list it read
        lists.append((request / "peers.txt").read_text())
        (state / "state.txt").write_text("ok 1 " + hashlib.sha256((request / "peers.txt").read_bytes()).hexdigest())
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    backend = wh.WindowsHub(env={"ProgramFiles": str(tmp_path / "pf"), "ProgramData": str(tmp_path / "data")}, run=run)
    assert not backend.installed()  # scripts of an older station: set up again (one «Так»)
    (state / "version.txt").write_text(wh.SCRIPT_VERSION + "\n")
    assert backend.installed() and backend.public_key() == HUB
    assert backend.apply(f"peer {key(1)} 10.47.1.0\n") == (True, "ok 1")
    first = lists[0]
    assert re.fullmatch(rf"peer {re.escape(key(1))} 10\.47\.1\.0\nid [0-9a-f]{{16}}\n", first)
    assert calls == [["schtasks", "/run", "/tn", wh.TASK]]
    # The same list once more is a list of its own: the answer to the first one is never taken for the second.
    backend._run = lambda args, **kw: SimpleNamespace(returncode=0, stdout="", stderr="")  # the task did not run
    clock = iter(range(0, 1000, 5))
    backend._clock, backend._sleep = (lambda: next(clock)), (lambda s: None)
    assert backend.apply(f"peer {key(1)} 10.47.1.0\n") == (False, "no answer")
    assert (request / "peers.txt").read_text() != first


@pytest.fixture(scope="module")
def parse_errors():
    """What Windows PowerShell says about each script. One start for all: the first start on a fresh CI machine once took
    more than a minute (run 52363643743), so the limit is only for one that hangs (conftest's watchdog does not
    look at a module's fixture)."""
    if sys.platform != "win32" or not shutil.which("powershell"):
        pytest.skip("Windows PowerShell")
    scripts = {"ELEVATED": wh.ELEVATED_SCRIPT, "APPLY": wh.APPLY_SCRIPT, "BROKEN": wh.APPLY_SCRIPT + "\nif ("}
    check = (
        "foreach ($n in 'ELEVATED', 'APPLY', 'BROKEN') { $e = $null; [void][System.Management.Automation.Language.Parser]"
        "::ParseInput([Environment]::GetEnvironmentVariable('UH_' + $n), [ref]$null, [ref]$e);"
        " \"$n $($e.Count)\"; $e | ForEach-Object { \"$n $($_.Message)\" } }"
    )
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", check],
        capture_output=True,
        text=True,
        env={**os.environ, **{f"UH_{name}": text for name, text in scripts.items()}},
        timeout=170,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    said = {
        name: [x.split(" ", 1)[1] for x in done.stdout.splitlines() if x.startswith(name + " ")] for name in scripts
    }
    assert all(said.values()), f"every script was looked at: {done.stdout}{done.stderr}"
    return said


@pytest.mark.parametrize("script", ["ELEVATED", "APPLY"])
def test_powershell_scripts_parse(script, parse_errors):
    assert parse_errors[script] == ["0"]


def test_a_broken_powershell_script_is_seen(parse_errors):
    assert int(parse_errors["BROKEN"][0]) > 0 and len(parse_errors["BROKEN"]) > 1


def test_apply_script_takes_only_peer_lines():
    # the SYSTEM side checks the same shapes the station writes
    assert r"'^peer ([A-Za-z0-9+/]{43}=) 10\.47\.(\d{1,3})\.(\d{1,3})( (?<e>" in wh.APPLY_SCRIPT
    assert "PrivateKey" not in wh.PeerBook(None).request_text()


class Server:
    """group_runtime's wireguard_* calls, answered by a real hub (the group's server station)."""

    def __init__(self, owner):
        self.owner, self.removed = owner, []

    def wireguard_station(self, key):
        return self.owner.station_join("abcdef0123", key)

    def wireguard_camera(self, camera_id, key, has=None):
        return self.owner.camera_join(camera_id, key, has=has)

    def wireguard_hub_endpoint(self):
        return "[fd00::1]:51847"

    def remove_camera_wireguard(self, camera_id):
        self.removed.append(camera_id)
        return "closed" if self.owner.remove(camera_id) else "failed"


class MemberBackend(FakeBackend):
    def public_key(self):
        return key(150)


def test_member_station_flies_its_cameras_through_the_groups_hub(tmp_path):
    owner_backend = FakeBackend()
    (tmp_path / "o").mkdir()
    owner = hub(tmp_path / "o", owner_backend)
    owner.checkReach()
    member_backend = MemberBackend()
    server = Server(owner)
    member = hub(tmp_path, member_backend, member=True, server=server)
    assert member.state == "joining" and member.own_address() == ""
    member.checkReach()  # joins the hub: a client tunnel to the server's ZeroTier address
    assert member.state == "ready"
    address = member.own_address()
    assert wh.station_address(address) and address != wh.HUB_IP
    assert member_backend.requests[-1] == f"hub {HUB} [fd00::1]:51847 {address}\n"
    assert f"peer {key(150)} {address}\n" in owner_backend.requests[-1]
    assert member.reach["state"] == "upnp" and member.reach["ok"]  # the hub PC's own reach is what counts
    # its camera: address on the hub, the hub's key and public addresses in the camera's config
    config = member.camera_config("cam-m", key(7))
    camera = member.address_of("cam-m")
    assert camera == owner.address_of("cam-m") and camera.startswith("10.47.1.")
    assert f"hub_key={HUB}" in config and "endpoint=203.0.113.5:51847" in config
    assert f"allowed={wh.CAMERA_ALLOWED}" in config
    assert member.signature() == owner.signature() and member.hub_key() == HUB
    assert f"peer {key(7)} {camera}\n" in owner_backend.requests[-1]
    # joining again changes nothing on the PC (no second SYSTEM task run)
    count = len(member_backend.requests)
    member.checkReach()
    assert len(member_backend.requests) == count
    # «Втрачено» on the member's station: the server takes the camera off its hub
    assert member.remove("cam-m") and server.removed == ["cam-m"] and owner.address_of("cam-m") == ""
    # remembered across a restart
    again = hub(tmp_path, MemberBackend(), member=True, server=server)
    assert again.state == "ready" and again.own_address() == address


def test_member_without_its_server_says_so(tmp_path):
    class Silent(Server):
        def wireguard_station(self, key):
            return None

    member = hub(tmp_path, MemberBackend(), member=True, server=Silent(None))
    member.checkReach()
    assert member.state == "joining" and "Сервер групи не відповідає" in member.reach["message"]

    class NotSetUp(Server):
        def wireguard_station(self, key):
            return {"error": "hub", "hub": "absent"}

    member = hub(tmp_path, MemberBackend(), member=True, server=NotSetUp(None))
    member.checkReach()
    assert member.reach["state"] == "server-setup" and "(«Так»)" in member.reach["message"]


def test_a_member_asking_starts_the_hub_setup_on_the_server_pc(tmp_path):
    app = QCoreApplication.instance() or QCoreApplication([])
    owner = hub(tmp_path, FakeBackend(installed=False), download=lambda u, t: t.write_bytes(b"x"), verify=lambda p: 1)
    assert owner.state == "absent" and owner.station_join("n1", key(3)) is None
    app.processEvents()
    assert owner.state == "ready", "installed on the member's request (the queued install ran)"


def test_hub_refuses_odd_member_requests(tmp_path):
    owner = hub(tmp_path, FakeBackend())
    assert owner.station_join("n1", "not a key") is None
    assert owner.camera_join(wh.STATION_PREFIX + "n1", key(3)) is None
    first = owner.station_join("n1", key(3))["address"]
    assert first == "10.47.0.2" and owner.station_join("n1", key(3))["address"] == first
    with pytest.raises(ValueError):
        wh.client_request(HUB, "x:1", first)
    with pytest.raises(ValueError):
        wh.client_request(HUB, "1.2.3.4:5", "10.47.1.0")


# --- a WireGuard group (owner, 2026-12-07) -------------------------------------------------------------------------
def test_group_reach_is_checked_before_anything_is_installed(tmp_path):
    runtime = hub(tmp_path, FakeBackend(installed=False))
    assert runtime.groupReach == {}
    runtime.checkGroupReach()
    assert runtime.groupReach["ok"] and runtime.groupReach["state"] == "upnp"
    assert runtime.endpoints() == ["203.0.113.5:51847", "192.168.1.10:51847"], "the same answer serves the cameras"
    cgnat = hub(
        tmp_path, reach=lambda: {"state": "cgnat", "ok": False, "message": wh.REACH_TEXT["cgnat"], "endpoints": []}
    )
    cgnat.checkGroupReach()
    assert not cgnat.groupReach["ok"] and "не дістатися" in cgnat.groupReach["message"]

    def broken():
        raise OSError("no network")

    offline = hub(tmp_path, reach=broken)
    offline.checkGroupReach()
    assert offline.groupReach["state"] == "no-internet" and not offline.groupReach["ok"]
    linux = hub(tmp_path)
    linux._platform, linux._backend = "linux", None
    linux.checkGroupReach()
    assert linux.groupReach["state"] == "unsupported" and not linux.groupReach["ok"]


def test_hub_keeps_the_groups_lobby_and_member_stations(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    runtime.camera_config("cam-a", key(1), ["203.0.113.5:51847"])
    assert runtime.set_lobby(key(90))
    assert backend.requests[-1] == f"peer {key(1)} 10.47.1.0\nlobby {key(90)}\n"
    assert runtime.add_station("abcdef0123", key(2)) == "10.47.0.2"
    assert backend.requests[-1].endswith(f"peer {key(2)} 10.47.0.2\nlobby {key(90)}\n")
    assert runtime.station_of("10.47.0.2") == "abcdef0123" and runtime.station_of("10.47.1.0") == ""
    assert runtime.add_station("bad", "nope") == ""
    # kept across a restart of the station
    again = hub(tmp_path, backend)
    assert again.lobby() == key(90) and again.station_of("10.47.0.2") == "abcdef0123"
    assert again.remove_station("abcdef0123") and again.station_of("10.47.0.2") == ""
    assert again.set_lobby("") is True and "lobby" not in backend.requests[-1]
    assert not again.set_lobby("not a key")


def test_a_station_enters_the_lobby_and_then_its_own_place(tmp_path):
    backend = MemberBackend()
    runtime = hub(tmp_path, backend, member=True)
    assert runtime.state == "joining"
    assert runtime.enter_lobby(key(91), HUB, "203.0.113.5:51847")
    assert backend.requests[-1] == f"join {key(91)} {HUB} 203.0.113.5:51847\n"
    assert not runtime.enter_lobby(key(91), HUB, "nowhere")
    wg = {"address": "10.47.0.2", "hubKey": HUB, "endpoints": ["203.0.113.5:51847"], "endpoint": "203.0.113.5:51847"}
    assert runtime.connect_group(wg)
    assert backend.requests[-1] == f"hub {HUB} 203.0.113.5:51847 10.47.0.2\n"
    assert runtime.state == "ready" and runtime.own_address() == "10.47.0.2" and runtime.own_key() == key(150)
    runtime.leave_group_tunnel()
    assert runtime.state == "joining" and runtime.own_address() == ""


def test_apply_script_knows_the_lobby_lines():
    assert r"'^lobby (?<k>[A-Za-z0-9+/]{43}=)$'" in wh.APPLY_SCRIPT
    assert "'^join (?<p>[A-Za-z0-9+/]{43}=) (?<k>[A-Za-z0-9+/]{43}=)" in wh.APPLY_SCRIPT
    assert "AllowedIPs = 10.46.0.2/32" in wh.APPLY_SCRIPT and "$allowed = '10.47.0.1/32'" in wh.APPLY_SCRIPT
    # the group server's port is the task's to open and close: only while this PC is a hub (no «Так» when it stops)
    assert "-LocalPort 47600 -RemoteAddress 10.46.0.0/15" in wh.APPLY_SCRIPT
    assert "LocalPort 47600" not in wh.ELEVATED_SCRIPT and "$rule | Remove-NetFirewallRule" in wh.APPLY_SCRIPT
    with pytest.raises(ValueError):
        wh.lobby_request(key(1), HUB, "1.2.3.4")


def test_ensure_ready_sets_the_hub_up_once(tmp_path):
    backend = FakeBackend(installed=False)
    runtime = hub(tmp_path, backend, download=lambda u, t: t.write_bytes(b"x"), verify=lambda p: True)
    assert runtime.ensure_ready(sleep=lambda s: None) and len(backend.setups) == 1
    assert runtime.ensure_ready() and len(backend.setups) == 1, "already set up: nothing asked again"

    class Refused(FakeBackend):
        def setup(self, msi, run=None):
            return -1

    refused = hub(
        tmp_path / "r", Refused(installed=False), download=lambda u, t: t.write_bytes(b"x"), verify=lambda p: True
    )
    ticks = iter(range(10_000))
    assert not refused.ensure_ready(sleep=lambda s: None, clock=lambda: next(ticks))
    assert refused.state == "failed" and "дозволу" in refused.message


def test_only_the_hubs_addresses_changed_needs_no_restart():
    """uhwg reads endpoint= / meet= / meet_hub= from wg.conf at every try: a change of only these is written without
    restarting the link the video goes over (owner's drone 2026-12-11)."""
    key = "A" * 43 + "="
    old = wh.camera_config("10.47.1.0", key, ["192.168.1.2:51847"], "https://uh-meet.example.workers.dev")
    moved = wh.camera_config(
        "10.47.1.0", key, ["93.184.216.34:51847", "192.168.1.3:51847"], "https://uh-meet.example.workers.dev"
    )
    assert not wh.restart_needed(old, moved)
    assert wh.restart_needed("", moved)  # no config yet: the link is started
    assert wh.restart_needed(old, wh.camera_config("10.47.1.0", "B" * 43 + "=", ["192.168.1.2:51847"]))
    assert wh.restart_needed(old, wh.camera_config("10.47.1.7", key, ["192.168.1.2:51847"]))
    assert wh.set_command(moved, restart=False).endswith("| /usr/bin/uhwg set")
    assert wh.set_command(moved).endswith("| /usr/bin/uhwg set && /usr/bin/uhwg restart")
    # A camera prepared before the audit of 2026-12-18 holds allowed=10.47.0.0/16: the narrower range is written
    # without dropping the link (it may be the one the video goes over) and counts from the camera's next start.
    wide = old.replace("allowed=10.47.0.0/24", "allowed=10.47.0.0/16")
    assert wide != old and not wh.restart_needed(wide, moved)


def test_a_camera_takes_nothing_from_another_camera_and_the_hub_pins_every_peer():
    """Audit 2026-12-18: the hub gives each peer only its own address (/32), a camera listens only to the hub PC and
    the group's stations; a removed camera or station is off the hub's list at once."""
    import ipaddress

    allowed = ipaddress.ip_network(wh.CAMERA_ALLOWED)
    assert ipaddress.ip_address(wh.HUB_IP) in allowed
    assert all(wh.station_address(str(a)) for a in allowed if int(a) & 0xFF >= 2)
    book = wh.PeerBook(None)
    camera = book.put("cam-a", key(1))
    station = book.put(wh.STATION_PREFIX + "n1", key(2), station=True)
    assert ipaddress.ip_address(station) in allowed and ipaddress.ip_address(camera) not in allowed
    assert "AllowedIPs = $($p[1])/32" in wh.APPLY_SCRIPT and "0.0.0.0/0" not in wh.APPLY_SCRIPT
    book.remove("cam-a")
    assert key(1) not in book.request_text()


def test_elevated_command_carries_the_hashes_of_both_scripts(tmp_path):
    """B8 (audit 2.1.26): a same-user process cannot swap the scripts the administrator's PowerShell runs."""
    import base64
    import hashlib

    script, apply = tmp_path / "setup.ps1", tmp_path / "apply.ps1"
    script.write_text(wh.ELEVATED_SCRIPT, encoding="utf-8-sig")
    apply.write_text(wh.APPLY_SCRIPT, encoding="utf-8-sig")
    args = wh.elevated_arguments(script, apply, tmp_path / "it's.msi", "S-1-5-21-1-2-3")
    assert args[:4] == ["-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand"] and "-File" not in args
    command = base64.b64decode(args[4]).decode("utf-16-le")
    assert hashlib.sha256(script.read_bytes()).hexdigest().upper() in command
    assert hashlib.sha256(apply.read_bytes()).hexdigest().upper() in command
    assert "it''s.msi" in command and "-ApplySha" in command
    # the elevated script checks apply.ps1 as bytes read once, and the installer's signature where only admins write
    assert "$ApplySha" in wh.ELEVATED_SCRIPT and "ReadAllBytes($Apply)" in wh.ELEVATED_SCRIPT
    assert "Get-AuthenticodeSignature" in wh.ELEVATED_SCRIPT


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="Windows PowerShell")
def test_elevated_bootstrap_parses(tmp_path):
    import base64

    script, apply = tmp_path / "setup.ps1", tmp_path / "apply.ps1"
    script.write_text(wh.ELEVATED_SCRIPT, encoding="utf-8-sig")
    apply.write_text(wh.APPLY_SCRIPT, encoding="utf-8-sig")
    text = base64.b64decode(wh.elevated_arguments(script, apply, None, "S-1-5-21-1")[4]).decode("utf-16-le")
    check = (
        "$e = $null; [void][System.Management.Automation.Language.Parser]::ParseInput($env:S, [ref]$null, [ref]$e);"
        " if ($e.Count) { $e | ForEach-Object { $_.Message }; exit 1 }"
    )
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", check],
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "S": text},
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_work_or_school_account_is_a_user_too():
    # Audit 2.1.48, U13: Microsoft Entra accounts have S-1-12-1-…: «не вдалося визначити користувача Windows».
    def whoami(sid):
        return lambda *a, **kw: subprocess.CompletedProcess(a, 0, f'"azuread\\ivan","{sid}"\n', "")

    entra = "S-1-12-1-1234567890-1234567890-1234567890-1234567890"
    assert wh.current_user_sid(whoami(entra)) == entra
    assert wh.current_user_sid(whoami("S-1-5-21-1-2-3-1001")) == "S-1-5-21-1-2-3-1001"
    assert wh.current_user_sid(whoami("S-1-5-18")) == ""  # the system account is no person
    assert "'^S-1-(5-21|12-1)-[0-9-]+$'" in wh.ELEVATED_SCRIPT


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="Windows PowerShell")
def test_a_curly_apostrophe_in_the_user_name_does_not_break_the_command(tmp_path):
    # U18: PowerShell closes '…' with ’ too; the folder of user «O’Brien» ended the string early.
    import base64

    folder = tmp_path / "O\u2019Brien \u2018x\u201a"
    folder.mkdir()
    script, apply = folder / "setup.ps1", folder / "apply.ps1"
    script.write_text(wh.ELEVATED_SCRIPT, encoding="utf-8-sig")
    apply.write_text(wh.APPLY_SCRIPT, encoding="utf-8-sig")
    text = base64.b64decode(wh.elevated_arguments(script, apply, None, "S-1-5-21-1")[4]).decode("utf-16-le")
    check = (
        "$e = $null; $a = [System.Management.Automation.Language.Parser]::ParseInput($env:S, [ref]$null, [ref]$e);"
        " if ($e.Count) { $e | ForEach-Object { $_.Message }; exit 1 };"
        " $a.FindAll({ $args[0] -is [System.Management.Automation.Language.StringConstantExpressionAst] }, $true)"
        " | ForEach-Object { $_.Value } | Where-Object { $_ -like '*setup.ps1' }"
    )
    done = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + check,
        ],
        capture_output=True,
        encoding="utf-8",
        env=dict(os.environ, S=text),
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip() == str(script), "PowerShell reads back exactly this path"


def test_every_powershell_quote_is_doubled():
    assert (
        wh._ps_quote("O\u2019Brien's \u2018a\u201a\u201b")
        == "'O\u2019\u2019Brien''s \u2018\u2018a\u201a\u201a\u201b\u201b'"
    )


# --- direct tunnels: this station's own end (plan «прямі тунелі», PR 4) ------------------------------------------------
import direct_address  # noqa: E402
import direct_tunnels  # noqa: E402
import meet  # noqa: E402

BOX = "c" * 32


class Mailbox:
    def __init__(self):
        self.letters, self.asked = {}, []

    def look(self, box_id, secret, body):
        self.asked.append(body)
        return 200, {"ip": "203.0.113.9", "letters": [dict(v, **{"from": k}) for k, v in self.letters.items()]}

    def my_ip(self):
        return "203.0.113.9"

    def put(self, *a):
        return 200

    def get(self, *a):
        return 404, None


def test_every_station_has_its_own_address_and_its_cameras_as_its_own_peers(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    own = direct_address.address(HUB, "station")
    assert runtime.direct_address() == own and direct_address.kind_of(own) == "station"
    camera = runtime.direct_camera("cam-1", key(1), BOX)
    assert camera == direct_address.address(key(1), "camera") == runtime.direct_of("cam-1")
    assert backend.direct[-1] == f"self {own}\ncam {key(1)} {camera}\n"
    assert backend.requests[-1] == "", "nothing of the hub's changes"
    assert (
        direct_tunnels.Book(tmp_path / "direct-tunnels.json").items()["cam-1"]["box"] == BOX
    ), "kept for the next start"
    assert runtime.direct_camera("cam-2", "not a key") == "" and runtime.direct_of("cam-2") == ""
    assert re.fullmatch(r"[0-9a-f]{32}", runtime.direct_box())


def test_the_hubs_own_camera_is_one_peer_not_two(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    runtime.checkReach()
    assert runtime.camera_config("cam-1", key(1))
    runtime.direct_camera("cam-1", key(1), BOX)
    runtime.direct_camera("cam-2", key(2), BOX)
    own = direct_address.address(HUB, "station")
    # one key is one WireGuard peer: camera ↔ hub PC is direct as it is, the hub's line stays the only one
    assert backend.requests[-1] == f"peer {key(1)} {runtime.address_of('cam-1')}\n"
    assert backend.direct[-1] == f"self {own}\ncam {key(2)} {runtime.direct_of('cam-2')}\n"


def test_a_members_tunnel_keeps_its_place_on_the_hub_and_its_own_cameras(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend, member=True)
    assert runtime.connect_group({"hubKey": key(50), "endpoint": "203.0.113.5:51847", "address": "10.47.0.2"})
    own = direct_address.address(HUB, "station")
    assert (backend.requests[-1], backend.direct[-1]) == (
        f"hub {key(50)} 203.0.113.5:51847 10.47.0.2\n",
        f"self {own}\n",
    )
    camera = runtime.direct_camera("cam-1", key(1), BOX)
    assert (
        camera and backend.requests[-1] == f"hub {key(50)} 203.0.113.5:51847 10.47.0.2\n"
    ), "its place on the hub stays"
    assert backend.direct[-1] == f"self {own}\ncam {key(1)} {camera}\n"
    sent = []
    runtime._heartbeat_send = sent.append
    runtime.heartbeat()
    assert sent == [camera], "a member is no longer passive: its own cameras see it within 3 s"
    assert runtime.remove("cam-1") is False  # not a camera of the group's hub; its direct peer goes all the same
    assert backend.direct[-1] == f"self {own}\n" and runtime.direct_of("cam-1") == ""


def test_the_hub_pc_beats_each_camera_once(tmp_path):
    backend = FakeBackend()
    sent = []
    runtime = hub(tmp_path, backend, heartbeat_send=sent.append)
    runtime.checkReach()
    runtime.camera_config("cam-1", key(1))
    runtime.direct_camera("cam-1", key(1), BOX)
    runtime.direct_camera("cam-2", key(2), BOX)
    runtime.heartbeat()
    assert sent == [runtime.address_of("cam-1"), runtime.direct_of("cam-2")]


def test_a_look_into_the_mailbox_points_the_tunnel_at_a_silent_camera(tmp_path):
    backend, cloud = FakeBackend(), Mailbox()
    runtime = hub(tmp_path, backend, meet_url="https://meet.example", meet_client=cloud, alive=lambda ip: False)
    camera = runtime.direct_camera("cam-1", key(1), BOX)
    cloud.letters = {BOX: {"rec": {"v": 1, "port": 51848}, "ip": "198.51.100.7", "at": 1}}
    applied = len(backend.direct)
    runtime.directTick()
    assert (
        cloud.asked[-1]["want"] == [BOX] and cloud.asked[-1]["key"] == HUB and cloud.asked[-1]["rec"]["port"] == wh.PORT
    )
    assert backend.direct[-1].splitlines()[1] == f"cam {key(1)} {camera} 198.51.100.7:51848"
    assert runtime.directReason("cam-1").startswith("Камеру знайдено") and runtime.directReason("cam-9") == ""
    runtime.directTick()
    assert len(backend.direct) == applied + 1, "not due yet: nothing asked, nothing applied"


def test_the_port_told_to_the_cloud_is_the_one_the_router_gave(tmp_path):
    reach = {"state": "upnp", "ok": True, "endpoints": ["203.0.113.5:51849"], "externalPort": 51849}
    runtime = hub(tmp_path, reach=lambda: dict(reach, map={"method": "upnp", "externalPort": 51849}))
    assert runtime.outside_port() == wh.PORT, "before the first check"
    runtime.checkReach()
    assert runtime.outside_port() == 51849
    plain = hub(tmp_path / "x", reach=lambda: dict(reach, map=None, externalPort=51847))
    plain.checkReach()
    assert plain.outside_port() == wh.PORT


class MarkBackend(FakeBackend):
    """A tunnel that says which addresses it has now, as the SYSTEM task does (state\\address.txt)."""

    current = ""
    key_now = HUB

    def mark(self):
        return self.current

    def public_key(self):
        return self.key_now

    def apply(self, text):
        self.current = wh.request_mark(text)
        return super().apply(text)


JOINED = {"address": "10.47.0.7", "hubKey": key(50), "endpoints": [], "sig": "", "endpoint": "203.0.113.5:51847"}


def test_the_addresses_a_list_asks_for(tmp_path):
    assert wh.request_mark(f"peer {key(1)} 10.47.1.0\n") == "10.47.0.1"
    assert wh.request_mark(f"peer {key(1)} 10.47.1.0\nself 10.65.2.3\nid 0123456789abcdef\n") == "10.47.0.1 10.65.2.3"
    assert wh.request_mark(f"hub {key(50)} 203.0.113.5:51847 10.47.0.7\nself 10.65.2.3\n") == "10.47.0.7 10.65.2.3"
    assert wh.request_mark(f"join {key(2)} {key(50)} 203.0.113.5:51847\n") == "10.46.0.2"
    assert wh.request_mark("") == "10.47.0.1"


def test_a_member_that_has_not_joined_yet_in_this_run_keeps_a_members_tunnel(tmp_path):
    """The station just started (or its group's PC is off): what it knows of its place is on disk. Its own cameras
    change; the list is the member's all the same, never this PC's own hub's (the tunnel would be built anew)."""
    (tmp_path / "wireguard-group.json").write_text(json.dumps(JOINED))
    backend = MarkBackend()
    runtime = hub(tmp_path, backend, member=True)
    camera = runtime.direct_camera("cam-1", key(1), BOX)
    assert camera and backend.requests == [f"hub {key(50)} 203.0.113.5:51847 10.47.0.7\n"]
    assert backend.current == f"10.47.0.7 {runtime.direct_address()}"
    assert runtime.remove("cam-1") is False and backend.requests[-1].startswith("hub ")
    runtime.directTick()
    assert all(text.startswith("hub ") for text in backend.requests)


def test_a_member_that_never_joined_sends_nothing(tmp_path):
    backend = MarkBackend()
    runtime = hub(tmp_path, backend, member=True)
    assert runtime.direct_camera("cam-1", key(1), BOX) == ""
    assert backend.requests == [], "no place on a hub yet: nothing, and never the hub's own list"
    assert runtime.connect_group({"hubKey": key(50), "endpoint": "203.0.113.5:51847", "address": "10.47.0.2"})
    assert backend.direct[-1] == f"self {runtime.direct_address()}\ncam {key(1)} {runtime.direct_of('cam-1')}\n"


def test_nothing_that_builds_the_tunnel_anew_is_sent_while_a_drone_is_flown(tmp_path):
    backend = MarkBackend()
    runtime = hub(tmp_path, backend)
    camera = runtime.direct_camera("cam-1", key(1), BOX)
    mark = backend.current
    assert mark == f"10.47.0.1 {runtime.direct_address()}"
    runtime.flying = lambda: True
    sent = len(backend.requests)
    # hub -> member, the lobby, a member's way back: each would change the tunnel's own address
    assert runtime.connect_group({"hubKey": key(50), "endpoint": "203.0.113.5:51847", "address": "10.47.0.2"}) is False
    assert runtime.enter_lobby(key(60), key(50), "203.0.113.5:51847") is False
    assert len(backend.requests) == sent and backend.current == mark
    # what leaves the addresses alone goes through in flight as before: a camera's new place, another camera
    second = runtime.direct_camera("cam-2", key(2), "d" * 32)
    assert second and len(backend.requests) == sent + 1 and backend.current == mark
    assert camera == runtime.direct_of("cam-1")
    # a list that had to wait is sent after the landing, by itself
    runtime._held = True
    runtime.directTick()
    assert len(backend.requests) == sent + 1, "still flown"
    runtime.flying = lambda: False
    runtime.directTick()
    assert len(backend.requests) == sent + 2 and runtime._held is False


def test_nothing_that_builds_the_tunnel_anew_is_sent_while_another_pc_of_the_group_flies(tmp_path):
    """The group's server PC after an update: its own address is new, and another PC's drone flies over this hub."""
    backend = MarkBackend()
    runtime = hub(tmp_path, backend)
    backend.current, who = "10.47.0.1", ["?"]  # as 2.1.53 left it; just started, nobody was heard yet
    runtime.others_fly = lambda: who[0]
    for who[0] in ("?", "Орел"):
        assert not runtime._apply()[0] and backend.requests == [] and runtime._held
        assert runtime.direct_own_n(1) is False
        runtime.directTick()
        assert backend.requests == [] and backend.current == "10.47.0.1"
    who[0] = ""
    runtime.directTick()
    assert (
        backend.current == f"10.47.0.1 {runtime.direct_address()}" and not runtime._held
    ), "after the landing, by itself"


def test_the_setup_waits_for_the_landing_of_whoever_flies(tmp_path):
    backend, naps, who = OthersHub(), [], ["Орел"]
    runtime = hub(tmp_path, backend)
    runtime.others_fly, runtime._pause = lambda: who[0], naps.append
    runtime.install()
    assert backend.setups == [] and runtime.state == "absent" and "Зараз летить Орел" in runtime.message
    assert not runtime.ensure_ready(sleep=lambda s: None) and "Орел" in runtime.why_not_ready() and naps == []
    who[0], runtime.flying = "", lambda: True
    runtime.install()
    assert backend.setups == [] and "Після посадки" in runtime.message, "nor in this PC's own flight"
    who[0], runtime.flying = "?", lambda: False
    runtime.install()
    assert backend.setups == [] and "Ще не відомо" in runtime.message and len(naps) == wh.SETUP_ASKS
    who[0] = ""
    runtime.directTick()
    assert "Ще не відомо" not in runtime.message, "said only as long as it is true"
    who[0], runtime._pause = "?", lambda s: who.__setitem__(0, "")  # heard: nobody
    runtime.setUpAlone()
    assert len(backend.setups) == 1 and runtime.state == "ready"


def test_a_refused_setup_leaves_a_working_hub_working(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    runtime.others_fly = lambda: "Орел"
    runtime.install()
    assert backend.setups == [] and runtime.state == "ready" and "Орел" in runtime.message


def test_a_members_own_hub_never_comes_back_in_flight(tmp_path):
    """The group is left (or the member's place is lost) in the air: the tunnel stays the member's until the landing."""
    (tmp_path / "wireguard-group.json").write_text(json.dumps(JOINED))
    backend = MarkBackend()
    state = {"member": True}
    runtime = wh.WireGuardHub(
        peers_path=tmp_path / "wg-peers.json",
        backend=backend,
        member=lambda: state["member"],
        reach=lambda: {"state": "upnp", "ok": True, "endpoints": []},
        run_async=False,
        timer=False,
        platform="win32",
    )
    runtime.direct_camera("cam-1", key(1), BOX)
    mark, sent = backend.current, len(backend.requests)
    runtime.flying = lambda: True
    state["member"] = False
    runtime.leave_group_tunnel()
    assert backend.current == mark and len(backend.requests) == sent
    runtime.flying = lambda: False
    runtime.directTick()
    assert backend.current.startswith("10.47.0.1 "), "on the ground: this PC's own hub again"


def test_a_key_that_cannot_be_read_for_a_moment_never_drops_the_own_address(tmp_path):
    backend = MarkBackend()
    runtime = hub(tmp_path, backend)
    runtime.direct_camera("cam-1", key(1), BOX)
    sent = len(backend.requests)
    backend.key_now = ""
    assert runtime.direct_camera("cam-2", key(2), "d" * 32) == ""
    runtime.directTick()
    assert len(backend.requests) == sent, "no list without this station's own address"
    # the Windows side keeps the key it read once (it changes only with a setup)
    state = tmp_path / "data" / "FPV-Uhyliant" / "wireguard" / "state"
    state.mkdir(parents=True)
    (state / "hub.pub").write_text(HUB + "\n")
    real = wh.WindowsHub(env={"ProgramFiles": str(tmp_path / "pf"), "ProgramData": str(tmp_path / "data")})
    assert real.public_key() == HUB and real.mark() == ""
    (state / "hub.pub").unlink()
    (state / "address.txt").write_text("10.47.0.1 10.65.2.3\r\n")
    assert real.public_key() == HUB and real.mark() == "10.47.0.1 10.65.2.3"


def test_the_hubs_record_names_the_port_the_router_gave(tmp_path):
    """Two PCs behind one router: this one's tunnel is reached at the router's next port. The cameras read the hub's
    record, so it says that port, and the PC's own one for its own addresses."""

    class Records(Mailbox):
        def __init__(self):
            super().__init__()
            self.records = []

        def put(self, record_id, token, record):
            self.records.append(record)
            return 200

    reach = {"state": "upnp", "ok": True, "endpoints": ["203.0.113.5:51849"], "externalPort": 51849}
    cloud = Records()
    runtime = hub(
        tmp_path,
        reach=lambda: dict(reach, map={"method": "upnp", "externalPort": 51849}),
        meet_url="https://meet.example",
        meet_client=cloud,
        gather=lambda: ("192.168.1.10", ""),
    )
    runtime.checkReach()
    runtime.meetTick()
    assert cloud.records and cloud.records[-1]["port"] == 51849 and cloud.records[-1]["in"] == wh.PORT
    plain = Records()
    alone = hub(tmp_path / "x", meet_url="https://meet.example", meet_client=plain, gather=lambda: ("192.168.1.10", ""))
    alone.checkReach()
    alone.meetTick()
    assert plain.records[-1]["port"] == wh.PORT and "in" not in plain.records[-1]


def test_a_new_key_is_made_only_when_the_pilot_presses_again_and_is_said(tmp_path):
    class Unsure(FakeBackend):
        def __init__(self):
            super().__init__(installed=False)
            self.asked = []

        def setup(self, msi, run=None, renew=False):
            self.asked.append(renew)
            if not renew:
                return 18
            self._installed = True
            return 19

    backend = Unsure()
    runtime = hub(tmp_path, backend, download=lambda url, target: target.write_bytes(b"x"), verify=lambda path: True)
    runtime.install()
    assert backend.asked == [False] and runtime.state == "failed"
    assert runtime.message == wh.KEY_UNSURE_TEXT, "nothing changed; what the next press does is said"
    runtime.install()
    assert backend.asked == [False, True] and runtime.state == "ready"
    assert runtime.message == wh.KEY_NEW_TEXT, "said until the station is closed"
    runtime.install()
    assert backend.asked[-1] is False, "asked for once only"


def test_a_network_of_the_pc_on_the_drones_addresses_is_said(tmp_path, monkeypatch):
    lan = [("Ethernet", "192.168.1.20", "255.255.255.0"), ("uhhub", "10.65.2.3", "255.240.0.0")]
    assert wh.direct_net_clash(lan) == ""
    for address, mask in (("10.20.30.40", "255.0.0.0"), ("10.70.1.5", "255.255.255.0"), ("10.64.0.9", "255.252.0.0")):
        assert "10.64.0.0" in wh.direct_net_clash(lan + [("Work", address, mask)]), address
    assert wh.direct_net_clash([("Work", "10.80.0.5", "255.255.0.0"), ("x", "bad", "mask")]) == ""
    assert wh.direct_net_clash([("VPN", "10.1.2.3", "0.0.0.0")]) == "", "a default route is no network of the PC"
    # the station says it in «Зв’язок» as soon as it sees such a network, and takes it back when it is gone
    seen = {"nets": lan + [("Work", "10.20.30.40", "255.0.0.0")], "place": ("192.168.1.20", "", "192.168.1.1")}
    monkeypatch.setattr(wh, "_own_networks", lambda: seen["nets"])
    runtime = hub(tmp_path, net_look=lambda: seen["place"])
    runtime.netLook()
    assert runtime.state == "ready" and runtime.message.startswith("Мережа цього ПК (10.0.0.0/8)")
    seen["nets"], seen["place"] = lan, ("192.168.1.21", "", "192.168.1.1")
    runtime.netLook()
    assert runtime.message == ""


def test_the_own_address_is_never_changed_while_a_drone_is_flown(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    first = runtime.direct_address()
    runtime.flying = lambda: True
    assert runtime.direct_own_n(1) is False and runtime.direct_address() == first, "the tunnel would be re-created"
    assert runtime.direct_own_n(0) is True, "nothing to change is never refused"
    runtime.flying = lambda: False
    assert runtime.direct_own_n(1) is True and runtime.direct_address() == direct_address.address(HUB, "station", 1)
    assert backend.direct[-1] == f"self {runtime.direct_address()}\n"
    assert runtime.direct_own_n(-1) is False and runtime.direct_own_n(True) is False


def test_a_station_without_wireguard_has_no_direct_end(tmp_path):
    runtime = hub(tmp_path, FakeBackend(installed=False))
    assert runtime.direct_camera("cam-1", key(1), BOX) == ""
    runtime.directTick()  # nothing to do, nothing breaks


def test_the_tunnel_folder_is_set_up_whole(tmp_path):
    """What the administrator's script promises (its text; the script itself needs an administrator to run)."""
    script = wh.ELEVATED_SCRIPT
    assert "'O:BAG:SYD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)' + $Extra" in script, "owner and rights set whole"
    assert "/grant" not in script, "never added to what was there"
    assert script.index("if ($look.code) { exit $look.code }") < script.index(
        "if ($Msi) {"
    ), "looked at before any change"
    assert "if ($fresh) { Clear-Folder $hub @() }" in script, "a stranger's folder keeps no key"
    assert "Set-Rights $d ''" in script and "0x1301bf;;;$_" in script and "0x1200a9;;;$_" in script
    assert "/setowner '*S-1-5-32-544' /L /q" in script and "/reset /L /q" in script, "never through a link"
    assert script.rstrip().endswith("if ($renewed) { exit 19 }\nexit 0"), "a new key is said, never silent"
    # the task writes only where the pilot cannot: its answer, the public key, the version, the tunnel's addresses
    assert "Join-Path $st 'state.txt'" in wh.APPLY_SCRIPT and "Join-Path $req 'state.txt'" not in wh.APPLY_SCRIPT
    assert "Join-Path $st 'address.txt'" in wh.APPLY_SCRIPT
    assert "Join-Path $st 'hub.pub'" in script and "Join-Path $st 'version.txt'" in script
    assert {17, 18, 19} <= set(wh.SETUP_RESULTS)
    assert wh.SETUP_RESULTS[18][0] == "failed" and "підготувати" in wh.SETUP_RESULTS[18][1]
    assert wh.SETUP_RESULTS[19][0] == "ready"
    # the firewall is asked only when «hub or member» changed
    assert wh.APPLY_SCRIPT.count("Get-NetFirewallRule") == 1 and "if ($was -ne $kind) {" in wh.APPLY_SCRIPT


LOOK = re.search(r"#region look\n(.*?)#endregion look", wh.ELEVATED_SCRIPT, re.S).group(1)
ME = "S-1-5-21-1-2-3-1001"


def look(tmp_path, renew="", trusted=("S-1-5-18", "S-1-5-32-544"), user=ME):
    """Get-Look of the administrator's script, run as it is on a folder of the test (it changes nothing)."""
    script = tmp_path / "look.ps1"
    data = tmp_path / "data"
    listed = ", ".join(f"'{sid}'" for sid in trusted)
    script.write_text(
        LOOK + f"\nGet-Look '{data}' '{user}' '{renew}' @({listed}) | ConvertTo-Json\n",
        encoding="utf-8-sig",
    )
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def own_sid():
    return subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout.split('"')[3]


def owner_of(path):
    """The owner's SID as Windows itself says it (not by the script under test)."""
    # (.NET and not Get-Acl: started from PowerShell 7, as on the CI's runner, Windows PowerShell finds no such module)
    command = f"[IO.Directory]::GetAccessControl('{path}').GetOwner([Security.Principal.SecurityIdentifier]).Value"
    done = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def tree(tmp_path, key=True, ordinary=True):
    """The tunnel's folders with a key, as an ordinary account makes them: they belong to it. What an elevated
    administrator makes (UAC off, the CI's runner) belongs to «Administrators», so there they are given to the account.
    ordinary=False: whoever Windows gave them to. (Only a wrong owner is changed: a change, even to the same one, drops
    the «owner rights» of pytest's folder and with them the account's own way in.)"""
    base = tmp_path / "data" / "FPV-Uhyliant" / "wireguard"
    for name in ("hub", "state", "request"):
        (base / name).mkdir(parents=True)
        if ordinary and owner_of(base / name) != own_sid():
            command = ["icacls", str(base / name), "/setowner", f"*{own_sid()}", "/q"]
            subprocess.run(command, capture_output=True, check=True)
            assert owner_of(base / name) == own_sid()
    if key:
        (base / "hub" / "hub.key").write_text("PRIVATE")
    return base


windows = pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="Windows PowerShell")


@windows
def test_a_first_setup_finds_nothing_to_worry_about(tmp_path):
    assert look(tmp_path) == {"code": 0, "fresh": False, "renewed": False, "users": [ME]}


@windows
def test_a_key_in_a_folder_no_administrator_made_is_never_replaced_without_being_asked(tmp_path):
    base = tree(tmp_path)  # made by this test's own (ordinary) account
    assert own_sid() not in ("S-1-5-18", "S-1-5-32-544")
    first = look(tmp_path)
    assert first["code"] == 18, "nothing is done: the pilot is told what a second press means"
    assert (base / "hub" / "hub.key").read_text() == "PRIVATE"
    again = look(tmp_path, renew="1")
    assert again["code"] == 0 and again["fresh"] is True and again["renewed"] is True
    # made by an administrator (here: this account stands in for one): kept, nothing to say
    kept = look(tmp_path, trusted=(own_sid(),))
    assert kept["code"] == 0 and kept["fresh"] is False and kept["renewed"] is False


@windows
def test_a_strangers_empty_key_folder_costs_nobody_anything(tmp_path):
    tree(tmp_path, key=False)
    seen = look(tmp_path)
    assert seen["code"] == 0 and seen["fresh"] is True and seen["renewed"] is False


@windows
def test_folders_made_with_administrators_rights_are_kept_and_nothing_is_asked(tmp_path):
    """UAC off, or a station started as administrator: Windows gives such folders to «Administrators», and the pilot's
    key stays with no question. The same folders of an ordinary account are asked about (this test runs as either)."""
    base = tree(tmp_path, ordinary=False)
    owner = owner_of(base / "hub")
    assert owner in ("S-1-5-32-544", own_sid())
    seen = look(tmp_path)
    assert (seen["code"], seen["fresh"]) == ((0, False) if owner == "S-1-5-32-544" else (18, True)), owner
    assert (base / "hub" / "hub.key").read_text() == "PRIVATE"


@windows
def test_a_link_in_the_tunnels_folders_stops_the_setup(tmp_path):
    base = tree(tmp_path)
    (base / "request").rmdir()
    target = tmp_path / "elsewhere"
    target.mkdir()
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(base / "request"), str(target)], capture_output=True)
    assert made.returncode == 0
    assert look(tmp_path, trusted=(own_sid(),))["code"] == 17


@windows
def test_a_second_windows_account_of_the_pc_stays_let_in(tmp_path):
    base = tree(tmp_path)
    mine = own_sid()
    # the list of today names this account (as the setup writes it: its own entry, not one from the folder above)
    subprocess.run(["icacls", str(base / "request"), "/grant", f"*{mine}:(OI)(CI)M"], capture_output=True, check=True)
    # … and the setup is run for another one
    seen = look(tmp_path, trusted=(mine,), user=ME)
    assert seen["users"][0] == ME and mine in seen["users"], seen
    # a list no administrator made names nobody
    assert look(tmp_path, renew="1", user=ME)["users"] == [ME]
    assert base.exists()


PLAN = re.search(r"#region plan\n(.*?)#endregion plan", wh.APPLY_SCRIPT, re.S).group(1)


def plan(tmp_path, *lines):
    """Get-Plan of the SYSTEM task's script, run as it is (it has no side effects): the tunnel's config or the error."""
    script = tmp_path / "plan.ps1"
    quoted = ", ".join("'" + line + "'" for line in lines) or "''"
    script.write_text(
        PLAN
        + f"\ntry {{ Get-Plan @({quoted}) 'PRIVATE' | ConvertTo-Json }} catch {{ 'ERROR ' + $_.Exception.Message }}\n",
        encoding="utf-8-sig",
    )
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = done.stdout.strip()
    return out if out.startswith("ERROR") else json.loads(out)


SELF, CAM1, CAM2 = "10.65.2.3", "10.72.9.9", "10.79.255.254"


@windows
def test_the_task_builds_a_members_tunnel_with_its_own_cameras(tmp_path):
    made = plan(
        tmp_path,
        f"hub {HUB} 203.0.113.5:51847 10.47.0.7",
        f"self {SELF}",
        f"cam {key(1)} {CAM1} 198.51.100.4:51848",
        f"cam {key(2)} {CAM2}",
        "id 0123456789abcdef",
    )
    assert made["hub"] is False and made["count"] == 2 and made["mark"] == f"10.47.0.7 {SELF}"
    full = made["full"].replace("\r\n", "\n")
    assert f"Address = 10.47.0.7/16, {SELF}/12\nListenPort = 51847\n" in full, "both networks; it always listens"
    assert f"PublicKey = {HUB}\nEndpoint = 203.0.113.5:51847\nAllowedIPs = 10.47.0.0/16\n" in full
    assert (
        f"PublicKey = {key(1)}\nAllowedIPs = {CAM1}/32\nEndpoint = 198.51.100.4:51848\nPersistentKeepalive = 15\n"
        in full
    )
    assert full.endswith(f"PublicKey = {key(2)}\nAllowedIPs = {CAM2}/32\n"), "a camera takes and sends only its address"
    assert "Address" not in made["strip"] and made["strip"].count("[Peer]") == 3


@windows
def test_the_task_builds_the_hubs_tunnel_with_direct_cameras_beside_its_peers(tmp_path):
    made = plan(tmp_path, f"peer {key(1)} 10.47.1.0", f"lobby {key(90)}", f"self {SELF}", f"cam {key(2)} {CAM1}")
    full = made["full"].replace("\r\n", "\n")
    assert made["hub"] is True and made["mark"] == f"10.47.0.1 {SELF}" and made["count"] == 2
    assert f"Address = 10.47.0.1/16, {SELF}/12\nListenPort = 51847\n" in full
    assert f"PublicKey = {key(1)}\nAllowedIPs = 10.47.1.0/32\n" in full and f"AllowedIPs = {CAM1}/32" in full
    assert "AllowedIPs = 10.46.0.2/32" in full
    old = plan(tmp_path, f"peer {key(1)} 10.47.1.0")  # a list written before the direct tunnels: as it always was
    assert old["mark"] == "10.47.0.1" and "Address = 10.47.0.1/16\r\n" in old["full"]
    assert plan(tmp_path)["mark"] == "10.47.0.1", "an empty list is this PC's own hub"


@windows
def test_the_task_refuses_anything_odd_about_the_direct_lines(tmp_path):
    hub_line = f"hub {HUB} 203.0.113.5:51847 10.47.0.7"
    for lines, why in (
        ((f"cam {key(1)} {CAM1}",), "cam without self"),
        ((f"self {SELF}", f"self {SELF}"), "mixed lines"),
        ((f"self {SELF}", f"cam {key(1)} {CAM1}", f"cam {key(1)} 10.72.9.10"), "same key twice"),
        ((f"peer {key(1)} 10.47.1.0", f"self {SELF}", f"cam {key(1)} {CAM1}"), "same key twice"),
        ((hub_line, f"self {SELF}", f"cam {HUB} {CAM1}"), "same key twice"),
        (("self 10.72.0.1",), "bad address"),  # a camera's address is not a station's
        (("self 10.64.0.0",), "bad address"),
        ((f"self {SELF}", f"cam {key(1)} 10.65.0.1"), "bad address"),  # nor a station's a camera's
        ((f"self {SELF}", f"cam {key(1)} 10.79.255.255"), "bad address"),
        ((f"self {SELF}", f"cam {key(1)} 10.72.0.300"), "bad address"),
        ((f"self {SELF}", f"cam {key(1)} 10.47.1.0"), "bad address"),  # nor the hub's network
        ((f"self {SELF}", f"cam {key(1)} {CAM1} example.com:51848"), "bad line"),
        ((f"join {key(3)} {HUB} 203.0.113.5:51847", f"self {SELF}"), "mixed lines"),
        ((f"self {SELF}", f"join {key(3)} {HUB} 203.0.113.5:51847"), "mixed lines"),
        (("id XYZ",), "bad line"),
    ):
        assert plan(tmp_path, *lines) == "ERROR " + why, lines


@windows
def test_the_lobby_tunnel_is_as_it_was(tmp_path):
    made = plan(tmp_path, f"join {key(3)} {HUB} 203.0.113.5:51847")
    full = made["full"].replace("\r\n", "\n")
    assert f"PrivateKey = {key(3)}\nAddress = 10.46.0.2/32\n\n[Peer]" in full and "ListenPort" not in full
    assert "AllowedIPs = 10.47.0.1/32" in full and made["mark"] == "10.46.0.2"


def test_a_member_finds_a_hub_that_moved_to_an_address_it_was_never_told(tmp_path):
    """The hub publishes its place in the rendezvous at every move; a member whose hub is silent reads it there."""

    class Group:
        points, current, told = ["203.0.113.5:51847"], "203.0.113.5:51847", []

        def wireguard_station(self, own_key):  # /v1/wg/info over the tunnel did not answer: no «reach» in it
            return {"address": "10.47.0.2", "hubKey": key(50), "endpoints": list(self.points)}

        def wireguard_hub_endpoint(self):
            return self.current

        def wireguard_hub_found(self, points):
            self.told.append(list(points))
            fresh = [p for p in points if p not in self.points]
            if fresh:
                self.points, self.current = fresh + self.points, fresh[0]

    class Rendezvous(Mailbox):
        record = None

        def get(self, record_id):
            self.asked.append(record_id)
            return (200, self.record) if self.record else (404, None)

    backend, cloud, group = FakeBackend(), Rendezvous(), Group()
    member = hub(tmp_path, backend, member=True, server=group, meet_url="https://meet.example", meet_client=cloud)
    member.checkReach()
    assert backend.requests[-1] == f"hub {key(50)} 203.0.113.5:51847 10.47.0.2\n"
    assert cloud.asked == [meet.id_for(key(50))] and group.told == [], "asked, nothing published: nothing changes"
    cloud.record = {"rec": {"v": 1, "port": 51847}, "ip": "198.51.100.77", "at": 1}
    member.checkReach()
    assert group.told == [["198.51.100.77:51847"]]
    assert backend.requests[-1] == f"hub {key(50)} 198.51.100.77:51847 10.47.0.2\n", "the tunnel dials the new address"
    applied = len(backend.requests)
    member.checkReach()
    assert len(backend.requests) == applied, "the same place: nothing applied again"


def test_one_connection_two_hosts_direct_while_it_answers_else_the_hub(tmp_path):
    """«Через WireGuard» of a member's camera: its direct address while it answers there, its place on the group's hub
    when it does not; while a drone is flown nothing is moved unless the present host is silent and the other answers."""
    (tmp_path / "o").mkdir()
    owner = hub(tmp_path / "o", FakeBackend())
    owner.checkReach()
    member = hub(tmp_path, MemberBackend(), member=True, server=Server(owner))
    member.checkReach()
    member.camera_config("cam-m", key(7))
    on_hub = member.address_of("cam-m")
    assert member.way_of("cam-m") == "hub" and member.camera_host("cam-m") == on_hub
    assert member.own_address_for("cam-m") == member.own_address()
    direct = member.direct_camera("cam-m", key(7), BOX)
    heard, flying, moved = {direct}, [False], []
    member._agent_alive = lambda ip: ip in heard
    member.flying = lambda: flying[0]
    member.wayChanged.connect(moved.append)
    member.waysTick()
    assert member.way_of("cam-m") == "direct" and moved == ["cam-m"]
    assert (member.camera_host("cam-m"), member.own_address_for("cam-m")) == (direct, member.direct_address())
    # in flight: the direct path went silent, the hub's is not known to answer → nothing moves
    flying[0] = True
    heard.clear()
    member._direct.silent.add("cam-m")
    member._direct._ever = True
    member.waysTick()
    assert member.way_of("cam-m") == "direct" and moved == ["cam-m"]
    # the camera answers through the hub: the way changes once the direct one has been silent for a moment (a few
    # lost packets on a poor link are not a dead path), and back only when the hub's falls silent
    clock = [100.0]
    member._way_clock = lambda: clock[0]
    member._way_down.clear()
    heard.add(on_hub)
    member.waysTick()
    assert member.way_of("cam-m") == "direct", "silent just now: not moved yet"
    clock[0] += 1.0
    heard.add(direct)
    member.waysTick()
    heard.discard(direct)
    clock[0] += 1.5
    member.waysTick()
    assert member.way_of("cam-m") == "direct", "it answered in between: the silence counts from anew"
    clock[0] += 2.1
    member.waysTick()
    assert member.way_of("cam-m") == "hub" and moved == ["cam-m"] * 2 and member.camera_host("cam-m") == on_hub
    heard.add(direct)
    member._direct.silent.clear()
    member.waysTick()
    assert member.way_of("cam-m") == "hub", "a flight that works is not moved"
    flying[0] = False
    member.waysTick()
    assert member.way_of("cam-m") == "direct", "on the ground: the direct path whenever it answers"
    # the camera is taken off: no way is kept for it
    member.remove("cam-m")
    member.waysTick()
    assert member.way_of("cam-m") == "" and member.camera_host("cam-m") == ""


def test_the_hub_pc_talks_to_its_own_camera_through_the_hub_only(tmp_path):
    runtime = hub(tmp_path, FakeBackend())
    runtime.checkReach()
    runtime.camera_config("cam-1", key(1))
    runtime.direct_camera("cam-1", key(1), BOX)
    runtime._agent_alive = lambda ip: True
    runtime.waysTick()
    assert runtime.way_of("cam-1") == "hub" and runtime.camera_host("cam-1") == runtime.address_of("cam-1")
    # a camera that is only this station's own peer (no hub place): direct, there is nothing else
    runtime.direct_camera("cam-2", key(2), BOX)
    assert runtime.way_of("cam-2") == "direct" and runtime.camera_host("cam-2") == runtime.direct_of("cam-2")


def test_a_hub_set_up_by_a_compatible_version_stays_working_and_one_from_before_the_direct_tunnels_does_not(tmp_path):
    """Bench 2.1.51: «WireGuard ще не налаштовано» over a live tunnel, because a change of the installer's own checks
    counted a working hub «absent». The rule stays (COMPATIBLE_VERSIONS); a hub from before the direct tunnels has
    other scripts (no end of this PC's own, answers in another folder): that one is set up again."""
    state = tmp_path / "data" / "FPV-Uhyliant" / "wireguard" / "state"
    state.mkdir(parents=True)
    (state / "hub.pub").write_text(HUB + "\n")
    (tmp_path / "pf" / "WireGuard").mkdir(parents=True)
    (tmp_path / "pf" / "WireGuard" / "wireguard.exe").write_bytes(b"")
    backend = wh.WindowsHub(env={"ProgramFiles": str(tmp_path / "pf"), "ProgramData": str(tmp_path / "data")})
    for version in wh.COMPATIBLE_VERSIONS:
        (state / "version.txt").write_text(version + "\n")
        assert backend.installed()
    runtime = hub(tmp_path, backend)
    assert runtime.state == "ready" and "не налаштовано" not in runtime.message
    for before in ("d016cbe16dbb658d", "af9abfb69be3e47e", "724d79f8d0076f89"):  # 2.1.48–2.1.52, 2.1.37–2.1.47, older
        (state / "version.txt").write_text(before + "\n")
        assert not backend.installed()


def test_a_change_of_the_installed_scripts_is_decided_on_purpose():
    """Changed scripts? If the installed hub still works as before (only the installer's own checks changed), add the
    previous version to COMPATIBLE_VERSIONS; then put the new one here."""
    assert wh.SCRIPT_VERSION == "fdb8fd92600c83cf"


class UnseenBackend(FakeBackend):
    """The setup ends well, and the hub is not where the station looks (second PC, 2026-12-28)."""

    def setup(self, msi, run=None):
        self.setups.append(msi)
        return 0


def test_a_setup_that_ended_with_no_hub_to_be_seen_is_said_at_once_and_tried_again(tmp_path):
    backend = UnseenBackend(installed=False)
    runtime = hub(tmp_path, backend, download=lambda u, t: t.write_bytes(b"x"), verify=lambda p: True)
    waited = []
    assert not runtime.ensure_ready(sleep=waited.append, clock=lambda: sum(waited))
    assert sum(waited) < 15, "not the whole quarter of an hour"
    assert runtime.state == "failed" and runtime.why_not_ready() == runtime.message == wh.UNSEEN_TEXT
    backend.setup = lambda msi, run=None: FakeBackend.setup(backend, msi)
    assert runtime.ensure_ready(sleep=waited.append, clock=lambda: sum(waited)), "the next try is a whole one"


def test_a_setup_of_the_installer_thread_that_ended_unseen_does_not_keep_the_join_waiting(tmp_path):
    """The same with the setup in its own thread: seen running, then ended, whatever state it left."""
    runtime = hub(tmp_path, UnseenBackend(installed=False))
    runtime._busy = True
    waited = []

    def sleep(seconds):
        waited.append(seconds)
        if len(waited) == 4:
            runtime._busy, runtime._state = False, ""  # «ready» said, and no hub

    assert not runtime.ensure_ready(sleep=sleep, clock=lambda: sum(waited))
    assert len(waited) == 4


def test_the_hub_that_appears_just_as_the_setup_ends_is_ready(tmp_path):
    backend = FakeBackend(installed=False)
    runtime = hub(tmp_path, backend)
    runtime._busy = True
    looks = []

    def installed():
        looks.append(1)
        if len(looks) == 3:  # looked at while it still ran; it ends right after this look
            runtime._busy, backend._installed = False, True
            return False
        return backend._installed

    backend.installed = installed
    assert runtime.ensure_ready(sleep=lambda s: None, clock=lambda: 0)


def test_why_there_is_no_wireguard_is_the_true_reason(tmp_path):
    runtime = hub(tmp_path, FakeBackend(installed=False))
    runtime._busy = True
    assert "ще триває" in runtime.why_not_ready()
    runtime._busy, runtime._message = False, "Не вдалося завантажити WireGuard. Перевірте інтернет."
    assert runtime.why_not_ready() == "Не вдалося завантажити WireGuard. Перевірте інтернет."


@pytest.mark.skipif(sys.platform != "win32", reason="the known folders of Windows")
def test_the_hub_is_looked_for_where_windows_keeps_it_whatever_this_process_was_told(monkeypatch, tmp_path):
    """The elevated setup and the SYSTEM task never see this process's environment."""
    monkeypatch.setenv("ProgramData", str(tmp_path))
    assert wh.program_data() != tmp_path and wh.program_data().is_dir()
    assert wh.program_data({"ProgramData": str(tmp_path)}) == tmp_path
    assert tmp_path not in wh.WindowsHub()._answers.parents


class OthersHub(FakeBackend):
    """The hub an installed station of another version set up (PC 1, 2026-12-28: 2.1.53 beside a trial station)."""

    def __init__(self):
        super().__init__(installed=False)

    def of_another_station(self):
        return not self._installed

    def wireguard_present(self):
        return True  # the program is there: nothing to download


def test_a_trial_station_sets_up_anothers_hub_only_after_a_told_yes(tmp_path):
    backend = OthersHub()
    runtime = hub(tmp_path, backend, trial=True)
    runtime.setUpAlone()  # a camera flashed, a way chosen, a member that asks for a place
    runtime.agree("Немає зв’язку з хмарою.")  # «Спробувати ще» of something else: nothing was told there
    assert not runtime.ensure_ready(sleep=lambda s: None) and backend.setups == []
    assert "інша станція" in runtime.why_not_ready() and "«Спробувати ще»" in runtime.why_not_ready()
    assert "«Налаштувати WireGuard»" in runtime.message
    assert not runtime.ensure_ready(sleep=lambda s: None) and backend.setups == [], "tried again by itself: still no"
    runtime.agree(runtime.why_not_ready())
    runtime.agree("")  # that attempt ended before the hub was needed
    assert not runtime.ensure_ready(sleep=lambda s: None) and backend.setups == [], "the yes was for that one attempt"
    assert runtime.kept
    runtime.agree(runtime.why_not_ready() + " Станція спробує ще раз сама.")
    assert runtime.ensure_ready(sleep=lambda s: None) and len(backend.setups) == 1


def test_a_released_station_sets_an_older_hub_up_as_before(tmp_path):
    for go in ("setUpAlone", "ensure_ready"):
        backend = OthersHub()
        getattr(hub(tmp_path, backend, trial=False), go)()
        assert len(backend.setups) == 1


def test_no_station_writes_its_list_to_a_hub_that_is_not_its_own(tmp_path):
    for trial in (True, False):
        backend = OthersHub()
        runtime = hub(tmp_path, backend, trial=trial)
        assert not runtime.connect_group({"hubKey": key(9), "endpoint": "203.0.113.5:51847", "address": "10.47.0.6"})
        assert not runtime._apply()[0] and backend.requests == []


def test_whose_hub_this_pc_has(tmp_path):
    base = tmp_path / "FPV-Uhyliant" / "wireguard"
    backend = wh.WindowsHub(env={"ProgramData": str(tmp_path), "ProgramFiles": str(tmp_path)})
    assert not backend.of_another_station(), "no hub at all"
    for name in ("request", "state"):
        (base / name).mkdir(parents=True)
    (base / "request" / "version.txt").write_text("af9abfb69be3e47e\n")  # as 2.1.53 leaves it
    assert backend.of_another_station() and not backend.installed()
    wireguard = tmp_path / "WireGuard"
    wireguard.mkdir()
    (wireguard / "wireguard.exe").write_text("")
    (base / "state" / "hub.pub").write_text(HUB)
    (base / "state" / "version.txt").write_text(wh.SCRIPT_VERSION)
    # 2.1.53 set it up again after this one: it writes only «request» and leaves «state»
    assert backend.of_another_station() and not backend.installed()
    (base / "request" / "version.txt").unlink()  # this one's setup clears «request»
    assert backend.installed() and not backend.of_another_station()
    # its setup stopped on this one's list («bad line», exit 12): no version.txt, but its task is in place already
    for name in ("hub.pub", "state.txt"):
        (base / "request" / name).write_text(HUB)
        assert backend.of_another_station() and not backend.installed(), name
        (base / "request" / name).unlink()
    (base / "request" / "peers.txt").write_text("")  # the only file of this station's there
    assert backend.installed()
    (base / "state" / "version.txt").write_text("d016cbe16dbb658d")
    assert backend.of_another_station() and not backend.installed()


def test_the_setup_is_given_the_folders_the_station_looks_in(tmp_path):
    seen = {}

    def run(args, **kw):
        seen.update(kw.get("env") or {})
        return SimpleNamespace(returncode=0, stdout='"x","S-1-5-21-1-2-3-1001"')

    wh.WindowsHub(env={"ProgramData": str(tmp_path / "d"), "ProgramFiles": str(tmp_path / "p")}).setup(None, run=run)
    assert (seen["PROGRAMDATA"], seen["PROGRAMFILES"]) == (str(tmp_path / "d"), str(tmp_path / "p"))


def test_a_hub_folder_closed_to_this_windows_account_is_anothers(tmp_path, monkeypatch):
    """2.1.53 opens «request» only to the Windows account that set the hub up."""

    def closed(path, **kw):
        raise PermissionError(13, "denied", str(path))

    backend = wh.WindowsHub(env={"ProgramData": str(tmp_path), "ProgramFiles": str(tmp_path)})
    monkeypatch.setattr(wh.os, "lstat", closed)
    assert backend.of_another_station() and not backend.installed()


def test_a_program_folder_closed_to_this_windows_account_is_no_hub(tmp_path, monkeypatch):
    """Path.is_file() raises for a folder that is closed: the station's window asks this and must not fall."""
    backend = wh.WindowsHub(env={"ProgramData": str(tmp_path), "ProgramFiles": str(tmp_path)})

    def closed(self, *a, **kw):
        raise PermissionError(13, "denied", str(self))

    monkeypatch.setattr(wh.Path, "is_file", closed)
    assert backend.installed() is False


# --- the way back to 2.1.53 ------------------------------------------------------------------------------------------
# What the SYSTEM task of 2.1.53 does with «request\\peers.txt», word for word (its setup runs that task and stops with 12
# when the answer is not «ok»).
TASK_2153 = r"""
  $peers = @()
  $seen = @{}
  $client = $null
  $lobby = $null
  $file = Join-Path $req 'peers.txt'
  if (Test-Path -LiteralPath $file) {
    foreach ($line in (Get-Content -LiteralPath $file -TotalCount 2000)) {
      if (-not $line.Trim()) { continue }
      if ($line -match '^join (?<p>[A-Za-z0-9+/]{43}=) (?<k>[A-Za-z0-9+/]{43}=) (?<e>(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:]+\]):\d{1,5})$') {
        if ($client -or $peers.Count -or $lobby) { throw 'mixed lines' }
        $client = @($Matches['k'], $Matches['e'], '10.46.0.2')
        $key = $Matches['p']
        continue
      }
      if ($line -match '^lobby (?<k>[A-Za-z0-9+/]{43}=)$') {
        if ($client -or $lobby) { throw 'mixed lines' }
        $lobby = $Matches['k']
        continue
      }
      if ($line -match '^hub (?<k>[A-Za-z0-9+/]{43}=) (?<e>(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:]+\]):\d{1,5}) 10\.47\.0\.(?<c>\d{1,3})$') {
        if ($client -or $peers.Count -or $lobby) { throw 'mixed lines' }
        $c = [int]$Matches['c']
        if ($c -lt 2 -or $c -gt 255) { throw 'bad address' }
        $client = @($Matches['k'], $Matches['e'], "10.47.0.$c")
        continue
      }
      if ($client) { throw 'mixed lines' }
      if ($line -notmatch '^peer ([A-Za-z0-9+/]{43}=) 10\.47\.(\d{1,3})\.(\d{1,3})( (?<e>(\d{1,3}(\.\d{1,3}){3}|\[[0-9A-Fa-f:]+\]):\d{1,5}))?$') { throw 'bad line' }
      $a = [int]$Matches[2]; $b = [int]$Matches[3]
      if ($a -gt 255 -or $b -gt 255 -or ($a -eq 0 -and $b -lt 2)) { throw 'bad address' }
      if ($seen.ContainsKey($Matches[1])) { throw 'same key twice' }
      $seen[$Matches[1]] = 1
      $peers += , @($Matches[1], "10.47.$a.$b", $Matches['e'])
    }
  }
  $bits = 16
  if ($client) {
    $address = $client[2]
    $allowed = '10.47.0.0/16'
    if ($address -eq '10.46.0.2') { $allowed = '10.47.0.1/32'; $bits = 32 }
    $wgconf = "[Interface]`r`nPrivateKey = $key`r`n`r`n[Peer]`r`nPublicKey = $($client[0])`r`nEndpoint = $($client[1])`r`nAllowedIPs = $allowed`r`nPersistentKeepalive = 25`r`n"
  } else {
    $address = '10.47.0.1'
    $wgconf = "[Interface]`r`nPrivateKey = $key`r`nListenPort = 51847`r`n"
    foreach ($p in $peers) {
      $wgconf += "`r`n[Peer]`r`nPublicKey = $($p[0])`r`nAllowedIPs = $($p[1])/32`r`n"
      # The rendezvous' address of a camera that does not answer: the hub sends toward it (punching both NATs).
      if ($p[2]) { $wgconf += "Endpoint = $($p[2])`r`nPersistentKeepalive = 15`r`n" }
    }
    if ($lobby) {
      if ($seen.ContainsKey($lobby)) { throw 'same key twice' }
      $wgconf += "`r`n[Peer]`r`nPublicKey = $lobby`r`nAllowedIPs = 10.46.0.2/32`r`n"
    }
  }
"""


def task_2153(tmp_path, request):
    """The answer 2.1.53's task writes and the config it makes, from the list in ``request`` (a temporary folder)."""
    script = tmp_path / "task-2153.ps1"
    script.write_text(
        "$ErrorActionPreference = 'Stop'\n$req = $args[0]\n$key = 'PRIVATE'\ntry {\n"
        + TASK_2153
        + '\n  "ok $($peers.Count)"\n  $wgconf\n} catch { \'error \' + $_.Exception.Message }\n',
        encoding="utf-8-sig",
    )
    done = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            str(request),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    return done.stdout.strip()


def windows_hub(tmp_path):
    """WindowsHub on temporary folders with a task that answers what it is told to; ``task.wait()`` = a minute later."""
    folder = tmp_path / "data" / "FPV-Uhyliant" / "wireguard"
    request, state = folder / "request", folder / "state"
    request.mkdir(parents=True)
    state.mkdir()
    waiting = []
    task = SimpleNamespace(answer="ok 1", wait=lambda: [waiting.pop(0)() for _ in list(waiting)])

    def run(args, **kw):
        if task.answer:
            mark = hashlib.sha256((request / "peers.txt").read_bytes()).hexdigest()
            (state / "state.txt").write_text(f"{task.answer} {mark}")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    clock = iter(range(0, 100000, 5))
    env = {"ProgramFiles": str(tmp_path / "pf"), "ProgramData": str(tmp_path / "data")}
    backend = wh.WindowsHub(env=env, run=run, sleep=lambda s: None, clock=lambda: next(clock), later=waiting.append)
    return backend, request / "peers.txt", task


# (the station's list, what 2.1.53's task makes of it afterwards)
LISTS_2154 = [
    (f"hub {HUB} 203.0.113.5:51847 10.47.0.7\nself 10.65.2.3\ncam {key(1)} 10.72.9.9\n", f"PublicKey = {HUB}"),
    (f"peer {key(1)} 10.47.1.0\nself 10.65.2.3\n", f"PublicKey = {key(1)}"),
    (f"lobby {key(9)}\npeer {key(1)} 10.47.1.0 203.0.113.9:51848\n", f"PublicKey = {key(9)}"),
]


@windows
@pytest.mark.parametrize("text, kept", LISTS_2154, ids=["member", "server", "lobby"])
def test_a_pc_that_goes_back_to_2153_gets_its_wireguard(tmp_path, text, kept):
    backend, peers, task = windows_hub(tmp_path)
    assert backend.apply(text)[0]
    assert task_2153(tmp_path, peers.parent).startswith("error "), "the fault: its setup stopped here, with 12"
    task.wait()
    answer = task_2153(tmp_path, peers.parent)
    assert answer.startswith("ok ") and kept in answer, "and it is no bare hub: the tunnel is as it was"


def test_only_a_list_that_was_read_is_made_plain_and_none_is_ever_deleted(tmp_path):
    backend, peers, task = windows_hub(tmp_path)
    text = LISTS_2154[0][0]
    task.answer = ""  # the task did not get to it (a busy PC): it may still read it
    assert backend.apply(text) == (False, "no answer")
    task.wait()
    assert "self " in peers.read_text() and "cam " in peers.read_text()
    task.answer = "ok 1"
    assert backend.apply(text)[0]
    assert "self " in peers.read_text(), "a late run of the task still finds the whole list"
    newer = b"self 10.65.2.4\n"
    peers.write_bytes(newer)  # another station's, meanwhile
    task.wait()
    assert peers.read_bytes() == newer, "left to its own task"
    assert backend.apply(text)[0]
    task.wait()
    assert peers.read_text() == text.splitlines(keepends=True)[0]


def test_a_list_left_by_a_station_closed_too_early_is_made_plain_at_the_next_start(tmp_path, monkeypatch):
    backend, peers, task = windows_hub(tmp_path)
    text = LISTS_2154[0][0]
    assert backend.apply(text)[0]
    whole = peers.read_bytes()  # and the station is closed before its minute is over
    waiting = []
    env = {"ProgramFiles": str(tmp_path / "pf"), "ProgramData": str(tmp_path / "data")}
    again = wh.WindowsHub(env=env, later=waiting.append)
    again.tidy()
    assert waiting == [], "a hub this station cannot use is never touched"
    monkeypatch.setattr(again, "installed", lambda: True)
    station = wh.WireGuardHub(
        peers_path=tmp_path / "p.json", backend=again, run_async=False, timer=True, platform="win32"
    )
    station.deleteLater()
    assert peers.read_bytes() == whole and len(waiting) == 1, "not at once: a run may be on its way"
    waiting.pop()()
    assert peers.read_text() == text.splitlines(keepends=True)[0]
    # A list the task has not answered for (the PC was switched off meanwhile) may still be read: left whole.
    peers.write_bytes(whole + b"id 00\n")
    again.tidy()
    peers.unlink()
    again.tidy()
    assert waiting == [] and not peers.exists()


@pytest.mark.parametrize("code, sent", [(0, True), (19, False)])
def test_a_member_set_up_again_gets_its_place_back_also_while_the_server_is_off(tmp_path, code, sent):
    """The setup starts a bare hub (no list on the disk): the member's own cameras would wait for the server's PC.
    With a new key the server knows only the old one: the PC joins anew first."""

    class Again(MemberBackend):
        def setup(self, msi, run=None):
            super().setup(msi)
            return code

    class Off(Server):
        def wireguard_station(self, key):
            return None

    (tmp_path / "wg-joined.json").write_text(json.dumps(JOINED))
    backend = Again()
    runtime = hub(tmp_path, backend, member=True, server=Off(None))
    runtime._joined = dict(JOINED)
    runtime.install()
    place = f"hub {JOINED['hubKey']} {JOINED['endpoint']} {JOINED['address']}\n"
    assert (place in backend.requests) is sent


def test_a_group_nobody_is_in_yet_keeps_its_way_in_after_a_setup(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    runtime._lobby = key(9)
    runtime.install()
    assert f"lobby {key(9)}\n" in backend.requests[-1]


# --- two stations on one PC: one hub, two books of cameras -------------------------------------------------------------
class NoRelay(Mailbox):
    def turn(self, hub_id, token):
        return 501, None

    def put(self, *a, **kw):
        return 200


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """One PC: the folders and the SYSTEM task of its only hub (``tunnel``: the lists it took). ``station(folder)`` is a
    station with its data there, made as the program makes it; the elevated setup writes the version it was given."""
    import app_paths

    tunnel = FakeBackend()
    folder = tmp_path / "data" / "FPV-Uhyliant" / "wireguard"
    request, state = folder / "request", folder / "state"
    request.mkdir(parents=True)
    state.mkdir()
    (tmp_path / "pf" / "WireGuard").mkdir(parents=True)
    for name in ("wireguard.exe", "wg.exe"):
        (tmp_path / "pf" / "WireGuard" / name).write_bytes(b"")

    def run(args, **kw):
        if args[0] == "schtasks":
            data = (request / "peers.txt").read_bytes()
            tunnel.apply(data.decode())
            (state / "state.txt").write_text("ok 1 " + hashlib.sha256(data).hexdigest())
        elif args[0] == "powershell" and "FPV_WG_ARGS" in (kw.get("env") or {}):
            command = base64.b64decode(json.loads(kw["env"]["FPV_WG_ARGS"])[-1].strip('"')).decode("utf-16-le")
            tunnel.setups.append(re.search(r"-Version '([^']*)'", command).group(1))
            (state / "hub.pub").write_text(HUB)
            (state / "version.txt").write_text(tunnel.setups[-1] + "\r\n")
        return SimpleNamespace(returncode=0, stdout='"x","S-1-5-21-1-2-3-1001"', stderr="")

    clock, last = wh.time.time, [0.0]

    def moving():  # Windows' clock moves in steps (Python 3.11): here every look at it is later than the one before
        last[0] = max(clock(), last[0] + 0.0001)
        return last[0]

    monkeypatch.setattr(wh.time, "time", moving)
    env = {"ProgramFiles": str(tmp_path / "pf"), "ProgramData": str(tmp_path / "data")}
    real = wh.WindowsHub
    monkeypatch.setattr(
        wh, "WindowsHub", lambda **kw: real(env=env, run=run, sleep=lambda s: None, later=lambda work: None, **kw)
    )

    def station(name=""):
        """ "" the installed one, "second-account" the same for another user of Windows, else a trial with its data in
        the folder ``name``."""
        released = name in ("", "second-account")
        local = tmp_path / (name or "installed") if released else tmp_path / name / "FPV-Uhyliant-Trial"
        base = local / "FPV-Uhyliant"
        base.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(app_paths, "BASE", base)
        made = wh.WireGuardHub(
            peers_path=base / "wireguard-peers.json",
            reach=lambda: {
                "state": "upnp",
                "ok": made._probe("203.0.113.5", 51847),
                "endpoints": ["203.0.113.5:51847"],
            },
            run_async=False,
            timer=False,
            platform="win32",
            meet_url="https://meet.example",
            meet_client=NoRelay(),
            gather=lambda: ("192.168.1.10", ""),
            trial=not released,
        )
        return made

    def set_up(version):
        (state / "hub.pub").write_text(HUB)
        (state / "version.txt").write_text(version + "\r\n")

    return SimpleNamespace(tunnel=tunnel, station=station, set_up=set_up, request=request)


def flying(station, camera="cam", n=1):
    station.checkReach()
    assert station.camera_config(camera, key(n))
    station.flying = lambda: True


def everything(station):
    """Whatever makes a station send its list, by itself or by a press that says nothing of the hub."""
    station.checkReach()
    station.meetTick()
    station.directTick()
    station.camera_config("other", key(7), ["203.0.113.5:51847"])
    station.direct_camera("other", key(7))
    station.add_station("node", key(8))
    station.set_lobby(key(9))
    station.apply_peers()
    station.remove("other")
    station.enter_lobby(key(5), key(6), "203.0.113.7:51847")
    station.connect_group({"hubKey": key(6), "endpoint": "203.0.113.7:51847", "address": "10.47.0.6"})
    station.leave_group_tunnel()
    station.checkReach()


def test_a_trial_beside_the_installed_station_never_takes_its_flown_drone_off_the_tunnel(pc):
    pc.set_up(wh.SCRIPT_VERSION)  # as every version that knows no mark leaves it
    installed = pc.station()
    flying(installed)
    sent = list(pc.tunnel.requests)
    assert key(1) in sent[-1]
    trial = pc.station("T")
    everything(trial)
    trial.setUpAlone()
    assert pc.tunnel.requests == sent and pc.tunnel.setups == []
    assert trial.state == "absent" and trial.kept and "інша станція" in trial.message
    assert installed.state == "ready" and installed.camera_config("cam-2", key(2)), "it goes on as before"
    assert key(1) in pc.tunnel.requests[-1] and key(2) in pc.tunnel.requests[-1]


def test_the_installed_station_never_writes_to_the_hub_a_trial_set_up_nor_one_trial_to_anothers(pc):
    trial = pc.station("T")
    trial.install()
    assert trial.state == "ready" and pc.tunnel.setups == [wh.SCRIPT_VERSION + wh.trial_mark()]
    flying(trial)
    sent = list(pc.tunnel.requests)
    for other in (pc.station(), pc.station("U")):
        everything(other)
        assert pc.tunnel.requests == sent and other.state == "absent"
    # A station out before the marks looks for the bare version: to it this hub is another version's.
    assert pc.tunnel.setups[-1] not in wh.COMPATIBLE_VERSIONS
    again = pc.station("T")  # started again: still its own
    assert again.state == "ready" and again.camera_config("cam-2", key(2))
    assert key(1) in pc.tunnel.requests[-1] and key(2) in pc.tunnel.requests[-1]


def test_the_installed_stations_hub_is_set_up_used_after_a_restart_and_taken_back_as_before(pc):
    first = pc.station()
    first.install()
    assert pc.tunnel.setups == [wh.SCRIPT_VERSION], "nothing new in what it leaves: a version before this reads it"
    flying(first)
    second = pc.station()
    assert second.state == "ready" and second.camera_config("cam-2", key(2))
    assert key(1) in pc.tunnel.requests[-1] and key(2) in pc.tunnel.requests[-1]
    trial = pc.station("T")
    trial.install()  # pressed under the text that says whose hub it is
    assert trial.state == "ready" and second.state == "absent" and second.kept
    second.install()
    assert second.state == "ready" and trial.state == "absent" and key(1) in pc.tunnel.requests[-1]


def test_the_installed_station_takes_a_trials_hub_back_only_by_a_press(pc):
    trial = pc.station("T")
    trial.install()
    flying(trial)
    installed = pc.station()
    setups = len(pc.tunnel.setups)
    installed.setUpAlone()  # a camera flashed, a way chosen
    assert installed.station_join("node", key(8)) is None  # a member asks for a place
    QCoreApplication.processEvents()
    assert not installed.ensure_ready(sleep=lambda s: None)
    assert "інша станція" in installed.why_not_ready() and "«Налаштувати WireGuard»" in installed.message
    assert len(pc.tunnel.setups) == setups
    trial.flying = lambda: False
    installed.agree(installed.why_not_ready())
    assert installed.ensure_ready(sleep=lambda s: None) and pc.tunnel.setups[-1] == wh.SCRIPT_VERSION


@pytest.mark.parametrize("flown, pressed", [("", "T"), ("T", ""), ("", "second-account")])
def test_a_setup_waits_while_another_station_of_the_pc_flies_over_the_hub(pc, flown, pressed):
    flies = pc.station(flown)
    flies.install()
    flying(flies)
    flies.heartbeat()
    other = pc.station(pressed)
    setups, sent = len(pc.tunnel.setups), list(pc.tunnel.requests)
    other.install()
    assert "іншої станції цього ПК" in other.message
    other.directTick()
    assert "іншої станції цього ПК" in other.message, "said until the landing"
    assert len(pc.tunnel.setups) == setups and pc.tunnel.requests == sent and flies.state == "ready"
    flies.flying = lambda: False
    flies.heartbeat()
    other.directTick()
    assert "іншої станції цього ПК" not in other.message
    other.install()
    assert len(pc.tunnel.setups) == setups + 1 and other.state == "ready"


def test_the_sign_of_a_flight_ends_with_its_station_and_is_only_for_a_flight_over_the_hub(pc, monkeypatch):
    installed, trial = pc.station(), pc.station("T")
    installed.install()
    trial.flying = installed.flying = lambda: True
    trial.heartbeat()  # flown some other way: this hub is not its own
    assert not installed._flown_by_another()
    installed.heartbeat()
    assert trial._flown_by_another() and not installed._flown_by_another(), "its own flight is known without the file"
    now = wh.time.time()
    monkeypatch.setattr(wh.time, "time", lambda: now + wh.FLIGHT_FRESH_S + 2)  # closed or crashed in the flight
    installed._backend._flight_mark.take_down()  # Windows drops it with the program
    assert not trial._flown_by_another() and installed._backend._sign.exists()
    monkeypatch.setattr(wh.time, "time", lambda: now + wh.FLIGHT_OLD_S + 60)
    assert not trial._flown_by_another() and not installed._backend._sign.exists()
    installed.flying = lambda: False
    installed.others_fly = lambda: "?"  # nothing heard yet is not a flight
    installed.heartbeat()
    assert not installed._backend._sign.exists()
    installed.others_fly = lambda: "Сокіл"  # a member's drone goes over this hub too
    monkeypatch.undo()
    installed.heartbeat()
    assert installed._backend.installed() and trial._flown_by_another()


def test_two_accounts_of_the_pc_never_touch_the_tunnel_the_other_one_flies_over(pc):
    """One mark, one hub, two books of cameras."""
    first = pc.station()
    first.install()
    flying(first)
    first.heartbeat()
    sent = list(pc.tunnel.requests)
    second = pc.station("second-account")
    assert second.state == "ready"
    everything(second)
    assert pc.tunnel.requests == sent
    second._mapped = {"externalPort": wh.PORT, "method": "upnp"}
    second._opener = SimpleNamespace(close=lambda *a: pytest.fail("the flown drone comes in through that port"))
    assert not second.close_port()
    assert first.camera_config("cam-2", key(2)), "the one that flies goes on as before"
    first.flying = lambda: False
    first.heartbeat()
    second.directTick()  # what waited is sent after the landing
    assert len(pc.tunnel.requests) == len(sent) + 2


def test_who_flew_first_over_the_hub_is_never_held_by_another_account(pc):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    flying(first)
    first.heartbeat()
    second.flying = lambda: True
    second.heartbeat()  # opened later, over the hub too
    assert first.camera_config("cam-2", key(2)), "a drone that moved, a relay: its lists go"
    assert not second.camera_config("cam-3", key(3), ["203.0.113.5:51847"])
    told = []
    second.changed.connect(lambda: told.append(second.message))
    second.heartbeat()
    second.heartbeat()
    assert second.state == "ready" and told == [wh.HELD_TEXT]
    first.flying = lambda: False
    first.heartbeat()
    second.directTick()  # still flying itself, but it waited only for the other one
    second.heartbeat()
    assert key(3) in pc.tunnel.requests[-1] and told[1:] == [""]


def test_a_flight_over_the_local_network_holds_a_setup_but_no_list(pc):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    second.flying, second.over_tunnel = lambda: True, lambda: wh.in_tunnel("192.168.1.20")
    second.heartbeat()
    flying(first)  # opened after it
    first.heartbeat()
    assert first.camera_config("cam-2", key(2)) and first._setup_must_wait()
    second.over_tunnel = lambda: None  # the camera went silent: as it was
    second.heartbeat()
    assert first.camera_config("cam-4", key(4))
    second.over_tunnel = lambda: wh.in_tunnel("10.47.1.0")  # it went over to the tunnel, later than the first
    second.heartbeat()
    assert first.camera_config("cam-5", key(5)) and not second.camera_config("cam-3", key(3), ["203.0.113.5:51847"])


@pytest.mark.parametrize("way", [None, True])
def test_a_station_that_left_the_tunnel_is_not_the_first_over_it(pc, way):
    """The address is not known in the first second, or the camera came home to the LAN."""
    first, second = pc.station(), pc.station("second-account")
    first.install()
    now = [100.0]
    first._clock = lambda: now[0]
    first.flying, first.over_tunnel = lambda: True, lambda: way
    first.heartbeat()
    first.over_tunnel, first.heard_outside = lambda: False, lambda: True
    now[0] += wh.TUNNEL_LEFT_S
    first.heartbeat()
    flying(second)
    second.heartbeat()
    sent = list(pc.tunnel.requests)
    assert not first.camera_config("cam-2", key(2), ["203.0.113.5:51847"]) and pc.tunnel.requests == sent
    first.over_tunnel = lambda: True  # back: the later one now
    first.heartbeat()
    assert not first.camera_config("cam-2", key(2), ["203.0.113.5:51847"]) and second.camera_config("cam-3", key(3))


def test_two_flights_of_one_millisecond_still_have_a_first(pc, monkeypatch):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    start = float(int(wh.time.time()))
    flying(first)
    second.flying = lambda: True
    for station, at in ((first, start + 0.0006), (second, start + 0.0008)):
        with monkeypatch.context() as clock:
            clock.setattr(wh.time, "time", lambda at=at: at)
            station.heartbeat()
    assert second._must_yield() and not first._must_yield()


def test_two_flights_of_the_very_same_moment_have_one_first(pc, monkeypatch):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    flying(first)
    second.flying = lambda: True
    with monkeypatch.context() as clock:
        now = wh.time.time()
        clock.setattr(wh.time, "time", lambda: now)
        first.heartbeat()
        second.heartbeat()
        assert first._must_yield() != second._must_yield()


def test_a_crash_in_a_flight_does_not_lose_the_first_place(pc):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    flying(first)
    first.heartbeat()
    second.flying = lambda: True
    second.heartbeat()
    again = pc.station()
    again.flying = lambda: True
    again.heartbeat()
    assert again.camera_config("cam-2", key(2))
    assert not second.camera_config("cam-3", key(3), ["203.0.113.5:51847"])


def test_a_station_that_crashed_in_a_flight_does_not_wait_for_its_own_sign(pc):
    first = pc.station()
    first.install()
    flying(first)
    first.heartbeat()
    first._backend._flight_mark.take_down()  # Windows drops it with the program
    again = pc.station()
    assert not again._flown_by_another() and again.camera_config("cam-2", key(2))


def test_a_hub_closed_to_this_windows_account_is_not_set_up_without_a_press(pc, monkeypatch):
    station, real = pc.station(), os.listdir

    def closed(path="."):
        if str(path) == str(pc.request):
            raise PermissionError(path)
        return real(path)

    monkeypatch.setattr(wh.os, "listdir", closed)
    station.setUpAlone()
    assert station.kept and pc.tunnel.setups == [] and "спершу посадіть" in station.message


def test_the_press_is_never_offered_without_whose_hub_it_is(pc):
    installed = pc.station()
    installed._finish("failed", "Не вдалося завантажити WireGuard. Перевірте інтернет.")
    assert "інша станція" not in installed.message
    pc.station("T").install()
    assert "Не вдалося завантажити" in installed.message and "інша станція" in installed.message


def test_a_press_under_an_older_text_never_takes_the_hub_set_up_since(pc):
    installed, trial = pc.station(), pc.station("T")
    installed.heartbeat()
    shown, told = installed.message, []
    assert "інша станція" not in shown
    installed.changed.connect(lambda: told.append(installed.message))
    trial.install()
    setups = len(pc.tunnel.setups)
    assert not installed.setUp(shown), "pressed before the next heartbeat"
    assert trial.state == "ready" and len(pc.tunnel.setups) == setups and "інша станція" in told[-1]
    del told[:]
    installed.heartbeat()
    installed.heartbeat()
    assert len(told) == 1 and "інша станція" in told[0], "and the window is told by itself, once"
    assert installed.setUp(told[0]) and installed.state == "ready" and trial.state == "absent"


def test_a_moments_miss_of_the_hub_in_flight_keeps_the_sign_and_the_first_place(pc, monkeypatch):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    now = [100.0]
    first._clock = lambda: now[0]
    flying(first)
    first.heartbeat()
    second.flying = lambda: True
    second.heartbeat()
    with monkeypatch.context() as held:
        held.setattr(first._backend, "installed", lambda: False)  # an antivirus holds version.txt
        now[0] += 1
        first.heartbeat()
        assert second._flown_by_another()
    now[0] += 1
    first.heartbeat()
    assert first.camera_config("cam-2", key(2)) and not second.camera_config("cam-3", key(3), ["203.0.113.5:51847"])
    monkeypatch.setattr(first._backend, "installed", lambda: False)  # taken for good
    now[0] += wh.HUB_GONE_S
    first.heartbeat()
    assert not second._flown_by_another()


def test_a_flight_over_the_stations_address_does_not_hold_the_lists_of_another_account(pc):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    now = [100.0]
    second._clock = lambda: now[0]
    second.flying, second.over_tunnel, second.video_outside = lambda: True, lambda: None, lambda: True
    second.heartbeat()
    flying(first)  # opened after it
    first.heartbeat()
    assert first.camera_config("cam-2", key(2))
    first.flying = lambda: False
    first.heartbeat()
    second.over_tunnel = lambda: True  # its control goes over the tunnel: a moment of silence changes nothing
    second.heartbeat()
    second.over_tunnel = lambda: None
    now[0] += 5
    second.heartbeat()
    assert not first.camera_config("cam-4", key(4), ["203.0.113.5:51847"])
    now[0] += 10 * wh.TUNNEL_LEFT_S  # behind a hill
    second.heartbeat()
    assert not first.camera_config("cam-4", key(4), ["203.0.113.5:51847"])
    second.over_tunnel, second.heard_outside = lambda: False, lambda: True
    second.heartbeat()
    assert first.camera_config("cam-4", key(4))


def test_an_old_check_of_the_lan_never_ends_a_flight_over_the_tunnel(pc):
    """3 s without an answer: the way is guessed from checks that are minutes old (review of PR 1077)."""
    first, second = pc.station(), pc.station("second-account")
    first.install()
    now = [100.0]
    first._clock = lambda: now[0]
    flying(first)
    first.over_tunnel = lambda: True
    first.heartbeat()
    for way, outside, after in ((False, False, 100), (True, False, 1), (False, True, 5)):
        first.over_tunnel, first.heard_outside = lambda way=way: way, lambda outside=outside: outside
        now[0] += after
        first.heartbeat()
        assert not second.camera_config("cam-3", key(3), ["203.0.113.5:51847"])
    now[0] += wh.TUNNEL_LEFT_S  # it does fly on another way now
    first.heartbeat()
    assert second.camera_config("cam-3", key(3)) and key(1) not in pc.tunnel.requests[-1]
    first.over_tunnel = lambda: True  # back in the tunnel: its own list goes again by itself
    first.heartbeat()
    first.directTick()
    assert key(1) in pc.tunnel.requests[-1]


@pytest.mark.parametrize("heard", [1, 2])
@pytest.mark.parametrize("was_in_it", [False, True])
def test_a_drone_that_flies_out_of_the_lan_finds_its_place_in_the_tunnel(pc, was_in_it, heard):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    now = [100.0]
    first._clock = lambda: now[0]
    flying(first)
    first.over_tunnel, first.heard_outside = lambda: was_in_it, lambda: not was_in_it
    first.heartbeat()
    first.over_tunnel, first.heard_outside = lambda: False, lambda: True
    now[0] += wh.TUNNEL_LEFT_S
    for _ in range(heard):
        first.heartbeat()
    assert second.camera_config("cam-3", key(3)) and key(1) not in pc.tunnel.requests[-1]
    first.heard_outside = lambda: False  # out of Wi-Fi range; the last check of the LAN still says «available»
    for _ in range(wh.OUTSIDE_LOST_S):
        now[0] += 1
        first.heartbeat()
        first.directTick()
    assert key(1) in pc.tunnel.requests[-1]
    assert not second.camera_config("cam-4", key(4), ["203.0.113.5:51847"]), "and it keeps it"


def test_a_list_that_the_task_did_not_take_goes_again(pc):
    first = pc.station()
    first.install()
    now = [100.0]
    first._clock = lambda: now[0]
    flying(first)
    sent, apply = [], first._backend.apply
    first._backend.apply = lambda text: sent.append(text) or (False, "task refused")
    first._say_list = True
    for _ in range(wh.LIST_AGAIN_S):
        first.directTick()
        now[0] += 1
    assert len(sent) == 1, "not every second"
    first._backend.apply = lambda text: sent.append(text) or apply(text)
    for _ in range(3 * wh.LIST_AGAIN_S):
        first.directTick()
        now[0] += 1
    assert len(sent) == 2 and key(1) in pc.tunnel.requests[-1]
    first._backend.apply, first._say_list = lambda text: sent.append(text) or (False, "task refused"), True
    for _ in range(600):
        first.directTick()
        now[0] += 1
    assert len(sent) <= 2 + 14, "a task that never takes it is asked ever rarer"
    # The drone leaves the LAN during such a long pause: a new need does not wait for its end.
    first._say_at, first._over_tunnel, first._tunnel_at = now[0] + 50, False, -1e18
    first.over_tunnel, before = lambda: True, len(sent)
    first.heartbeat()
    first.directTick()
    assert len(sent) == before + 1


def test_a_flight_opened_during_a_long_pause_does_not_wait_for_its_list(pc):
    first = pc.station()
    first.install()
    now = [100.0]
    first._clock = lambda: now[0]
    flying(first)
    first.flying = lambda: False  # its camera is in the list already, nobody flies yet
    sent, apply = [], first._backend.apply
    first._backend.apply = lambda text: sent.append(text) or (False, "task refused")
    first._say_list = True
    for _ in range(200):  # nobody flies: refused again and again, ever rarer
        first.directTick()
        now[0] += 1
    before = len(sent)
    assert first._say_list and first._say_at - now[0] > wh.LIST_AGAIN_S
    first._backend.apply = lambda text: sent.append(text) or apply(text)
    first.flying = lambda: True
    first.flight_opened(True)  # said by the flight screen and seen by the heartbeat: still at once
    first.heartbeat()
    first.directTick()
    assert len(sent) == before + 1 and not first._say_list
    for _ in range(wh.LIST_RARE_S):
        first.heartbeat()
        first.directTick()
        now[0] += 1
    assert len(sent) == before + 1, "once, not at every heartbeat"


@pytest.mark.parametrize("before", ("another pilot of the group", "a flight that closed this second"))
def test_a_flight_the_heartbeat_does_not_see_begin_does_not_wait_either(pc, before):
    first = pc.station()
    first.install()
    now = [100.0]
    first._clock = lambda: now[0]
    flying(first)
    if before.startswith("another"):
        first.flying = lambda: False
        first.others_fly = lambda: "Оля"
    else:
        first.flight_opened(True)
    sent = []
    first._backend.apply = lambda text: sent.append(now[0]) or (False, "task refused")
    first._say_list = True

    def seconds(n):
        for _ in range(n):
            first.heartbeat()
            first.directTick()
            now[0] += 1

    seconds(210)
    assert first._say_at - now[0] > wh.LIST_AGAIN_S
    since = first._flight_since
    first.flight_opened(False)
    first.flying = lambda: True
    first.flight_opened(True)
    opened, count = now[0], len(sent)
    seconds(1)
    assert sent[count:] == [opened]
    assert first._flight_since == since, "who flew first stays"
    # A flight that comes and goes every second: no flood.
    for _ in range(60):
        first.flight_opened(False)
        first.flight_opened(True)
        seconds(1)
    assert min(b - a for a, b in zip(sent[count:], sent[count + 1 :])) >= wh.LIST_AGAIN_S


def test_a_flight_whose_sign_cannot_be_written_is_known_by_its_mark(pc):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    flying(first)
    first.heartbeat()
    for sign in pc.request.glob(wh.FLIGHT_SIGN + "*"):  # a full disk
        sign.unlink()
    assert second._setup_must_wait()
    first.flying = lambda: False
    first.heartbeat()
    assert not second._setup_must_wait()


def closed_folder(monkeypatch, pc):
    look = wh.os.listdir

    def listdir(path="."):
        if str(path) == str(pc.request):
            raise PermissionError(13, "closed")
        return look(path)

    monkeypatch.setattr(wh.os, "listdir", listdir)


def test_a_flight_is_known_also_where_the_hubs_folder_is_closed_to_this_windows_account(pc, monkeypatch):
    first, second = pc.station(), pc.station("second-account")
    first.install()
    flying(first)
    first.heartbeat()
    with monkeypatch.context() as held:
        closed_folder(held, pc)
        held.setattr(second._backend, "installed", lambda: False)
        setups = len(pc.tunnel.setups)
        assert second.setUp(second.message) and len(pc.tunnel.setups) == setups and "летить" in second.message
        first.flying = lambda: False
        first.heartbeat()
        second.directTick()
        assert second.setUp(second.message) and len(pc.tunnel.setups) == setups + 1


def test_a_hub_being_set_up_by_another_station_is_not_taken_for_nobodys(pc):
    installed, trial = pc.station(), pc.station("T")
    seen, setup = [], trial._backend.setup

    def slow(msi, **kw):  # the elevated setup says whose hub it is last
        for start in (installed.setUpAlone, lambda: installed.setUp(installed.message)):
            start()
            installed.directTick()
            seen.append((installed.state, installed.message, installed.ensure_ready(timeout=1)))
        return setup(msi, **kw)

    trial._backend.setup = slow
    trial.install()
    assert trial.state == "ready" and len(pc.tunnel.setups) == 1, "only the one that began first"
    assert seen == [("absent", wh.SETUP_ELSEWHERE_TEXT, False)] * 2
    installed.directTick()
    assert "інша станція" in installed.message and installed.kept
    assert not installed._backend.setup_under_way()


def test_a_hub_set_up_by_another_station_during_the_download_is_not_taken(pc):
    installed, trial = pc.station(), pc.station("T")
    installed._backend.wireguard_present = lambda: False
    installed._download, installed._verify = lambda url, target: trial.install(), lambda target: True
    installed.install()
    assert trial.state == "ready" and len(pc.tunnel.setups) == 1
    assert installed.state == "absent" and "інша станція" in installed.message


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' named objects")
def test_a_mark_is_seen_by_another_program_and_goes_with_it():
    name = f"test-{os.getpid()}"
    mine = wh.PcMark(name)
    assert mine.put_up() and mine.up() and not mine.put_up()
    look = f"import wireguard_hub as w; m = w.PcMark({name!r}); print(m.up(), m.put_up())"
    run = [sys.executable, "-c", look]
    here = os.path.dirname(wh.__file__)
    assert subprocess.run(run, cwd=here, capture_output=True, text=True, timeout=60).stdout.split() == ["True", "False"]
    mine.take_down()
    assert not mine.up()
    assert subprocess.run(run, cwd=here, capture_output=True, text=True, timeout=60).stdout.split() == ["False", "True"]
    assert not mine.up()


def test_a_station_shows_that_its_hub_was_taken_but_not_for_a_moments_miss(pc, monkeypatch):
    installed = pc.station()
    installed.install()
    installed.camera_config("cam", key(1))
    now, told = [100.0], []
    installed._clock = lambda: now[0]
    installed.heartbeat()
    installed.changed.connect(lambda: told.append(installed.state))
    pc.station("T").install()
    installed.heartbeat()
    assert told == [] and installed.camera_host("cam")
    now[0] += wh.HUB_GONE_S
    installed.heartbeat()
    installed.heartbeat()
    assert told == ["absent"] and installed.camera_host("cam") == ""


def test_a_trials_own_older_hub_is_not_another_stations(pc):
    trial = pc.station("T")
    pc.set_up("0123456789abcdef" + trial._backend._own_mark)
    assert trial.state == "absent" and not trial.kept
    trial.setUpAlone()
    assert trial.state == "ready"


def test_a_station_never_gives_back_the_routers_port_of_anothers_hub(pc):
    installed = pc.station()
    installed.install()
    trial = pc.station("T")
    opened = []

    class Closing:
        def close(self, *a):
            opened.append(a)
            return True

    for station in (trial, installed):
        station._mapped, station._opener = {"externalPort": wh.PORT, "method": "upnp"}, Closing()
    assert not trial.close_port() and opened == []
    assert installed.close_port() and opened == [(wh.PORT, "upnp")]


def test_a_camera_is_not_talked_to_over_the_tunnel_of_another_station(pc):
    trial = pc.station("T")
    trial.install()
    assert trial.camera_config("cam", key(1), ["203.0.113.5:51847"])
    host = trial.camera_host("cam")
    assert host.startswith("10.47.")
    installed = pc.station()
    installed.install()
    assert trial.camera_host("cam") == "", "that address may be the installed station's drone now"
    assert installed.camera_config("cam-2", key(2), ["203.0.113.5:51847"]) and installed.camera_host("cam-2")
    trial.install()
    assert trial.camera_host("cam") == host and installed.camera_host("cam-2") == ""


def test_whose_mark_a_station_has(tmp_path, monkeypatch):
    import version

    monkeypatch.setattr(version, "DEV_STATION", "")
    monkeypatch.setattr(version, "VERSION", "2.1.54")
    local = tmp_path / "Local"
    env = {"LOCALAPPDATA": str(local)}
    installed = local / "FPV-Uhyliant"
    trial = local / wh.TRIAL_FOLDER / "FPV-Uhyliant"
    installed.mkdir(parents=True)
    assert wh.trial_mark(installed, env) == "", "«Станція (розробка)» too: the same folder, with the same book"
    assert wh.trial_mark(local / "x" / ".." / "FPV-Uhyliant", env) == ""
    mark = wh.trial_mark(trial, env)
    assert re.fullmatch(r"-trial-[0-9a-f]{16}", mark) and mark == wh.trial_mark(trial, env)
    others = {wh.trial_mark(tmp_path / name / "FPV-Uhyliant", env) for name in ("Mine", f"Other/{wh.TRIAL_FOLDER}")}
    assert len(others | {"", mark}) == 4, "started by hand with its data elsewhere: a station of its own"
    import app_paths

    real = wh._known_folder
    monkeypatch.setattr(wh, "_known_folder", lambda csidl, name, default, _env: real(csidl, name, default, env))
    for base, expected in ((installed, False), (trial, True)):  # a trial from the source has a release's number
        monkeypatch.setattr(app_paths, "BASE", base)
        assert wh.is_trial() is expected
