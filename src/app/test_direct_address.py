"""The tunnel addresses of the direct path: one rule for the station and the Worker (shared vectors)."""

import base64
import ipaddress
import json
from pathlib import Path

import direct_address

VECTORS = Path(__file__).resolve().parents[2] / "tools" / "meet_worker" / "address_vectors.json"


def _key(n: int) -> str:
    return base64.b64encode(bytes([n]) * 32).decode()


def test_the_shared_vectors():
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))["vectors"]
    assert len(vectors) >= 30
    for one in vectors:
        assert direct_address.address(one["key"], one["kind"], one["n"]) == one["address"], one


def test_stations_and_cameras_have_their_own_halves():
    for n in range(40):
        station = ipaddress.ip_address(direct_address.address(_key(n), "station"))
        camera = ipaddress.ip_address(direct_address.address(_key(n), "camera"))
        assert station in ipaddress.ip_network("10.64.0.0/13")
        assert camera in ipaddress.ip_network("10.72.0.0/13")
        assert direct_address.kind_of(str(station)) == "station"
        assert direct_address.kind_of(str(camera)) == "camera"


def test_outside_today_s_networks():
    for other in ("10.46.0.0/16", "10.47.0.0/16", "100.64.0.0/10", "192.168.0.0/16"):
        assert not direct_address.NETWORK.overlaps(ipaddress.ip_network(other))
    for value in ("10.47.0.5", "10.64.0.0", "10.79.255.255", "fd00::1", "", "x"):
        assert direct_address.kind_of(value) == ""


def test_the_edges_of_the_network_are_never_given(monkeypatch):
    values = iter([direct_address.BASE["station"], direct_address.BASE["station"] + 7])
    monkeypatch.setattr(direct_address, "_candidate", lambda *_: next(values))
    assert direct_address.address(_key(1), "station") == "10.64.0.7"


def test_a_clash_gets_the_next_address():
    key = _key(3)
    first = direct_address.address(key, "camera")
    assert direct_address.first_free(key, "camera", []) == (first, 0)
    assert direct_address.first_free(key, "camera", [first]) == (direct_address.address(key, "camera", 1), 1)
    assert direct_address.address(key, "camera", 1) != first


def test_bad_input_gives_nothing():
    assert direct_address.address("not a key", "station") == ""
    assert direct_address.address(_key(1), "hub") == ""
    assert direct_address.address(_key(1), "station", -1) == ""
    assert direct_address.address(_key(1), "station", 65) == ""
    assert direct_address.address(" " + _key(1) + "\n", "station") == direct_address.address(_key(1), "station")
