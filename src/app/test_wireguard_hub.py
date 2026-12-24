import base64
import json
import os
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
        self.requests = []
        self.setups = []

    def installed(self):
        return self._installed

    def wireguard_present(self):
        return self._installed

    def public_key(self):
        return HUB

    def apply(self, text):
        self.requests.append(text)
        return self.ok, "ok" if self.ok else "error"

    def setup(self, msi, run=None):
        self.setups.append(msi)
        self._installed = True
        return 0


def hub(tmp_path, backend=None, member=False, reach=None, **kw):
    reach = reach or (lambda: {"state": "upnp", "ok": True, "endpoints": ["203.0.113.5:51847", "192.168.1.10:51847"]})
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
    request.mkdir(parents=True)
    (request / "hub.pub").write_text(HUB + "\n")
    (tmp_path / "pf" / "WireGuard").mkdir(parents=True)
    (tmp_path / "pf" / "WireGuard" / "wireguard.exe").write_bytes(b"")
    calls = []

    def run(args, **kw):
        calls.append(args)
        (request / "state.txt").write_text("ok 1")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    backend = wh.WindowsHub(env={"ProgramFiles": str(tmp_path / "pf"), "ProgramData": str(tmp_path / "data")}, run=run)
    assert not backend.installed()  # scripts of an older station: set up again (one «Так»)
    (request / "version.txt").write_text(wh.SCRIPT_VERSION + "\n")
    assert backend.installed() and backend.public_key() == HUB
    assert backend.apply(f"peer {key(1)} 10.47.1.0\n") == (True, "ok 1")
    assert (request / "peers.txt").read_text() == f"peer {key(1)} 10.47.1.0\n"
    assert calls == [["schtasks", "/run", "/tn", wh.TASK]]


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("powershell"), reason="Windows PowerShell")
@pytest.mark.parametrize("script", [wh.ELEVATED_SCRIPT, wh.APPLY_SCRIPT])
def test_powershell_scripts_parse(script):
    check = (
        "$e = $null; [void][System.Management.Automation.Language.Parser]::ParseInput($env:S, [ref]$null, [ref]$e);"
        " if ($e.Count) { $e | ForEach-Object { $_.Message }; exit 1 }"
    )
    done = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", check],
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "S": script},
        timeout=60,
    )
    assert done.returncode == 0, done.stdout + done.stderr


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
    assert "-LocalPort 47600 -RemoteAddress 10.46.0.0/15" in wh.ELEVATED_SCRIPT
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


def test_a_hub_set_up_before_the_installer_only_changed_stays_working(tmp_path):
    """Bench 2.1.51: «WireGuard ще не налаштовано» over a live tunnel. 2.1.48 changed one check of the one-time
    installer (work/school Windows accounts); nothing it installs differs, so that hub is not «absent»."""
    request = tmp_path / "data" / "FPV-Uhyliant" / "wireguard" / "request"
    request.mkdir(parents=True)
    (request / "hub.pub").write_text(HUB + "\n")
    (tmp_path / "pf" / "WireGuard").mkdir(parents=True)
    (tmp_path / "pf" / "WireGuard" / "wireguard.exe").write_bytes(b"")
    (request / "version.txt").write_text("af9abfb69be3e47e\n")  # what 2.1.37–2.1.47 wrote
    backend = wh.WindowsHub(env={"ProgramFiles": str(tmp_path / "pf"), "ProgramData": str(tmp_path / "data")})
    assert backend.installed()
    runtime = hub(tmp_path, backend)
    assert runtime.state == "ready" and "не налаштовано" not in runtime.message
    (request / "version.txt").write_text("724d79f8d0076f89\n")  # an older apply script: set up again
    assert not backend.installed()


def test_a_change_of_the_installed_scripts_is_decided_on_purpose():
    """Changed scripts? If the installed hub still works as before (only the installer's own checks changed), add the
    previous version to COMPATIBLE_VERSIONS; then put the new one here."""
    assert wh.SCRIPT_VERSION == "d016cbe16dbb658d"
