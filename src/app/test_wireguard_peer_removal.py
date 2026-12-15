"""Peer removal and failures on the WireGuard hub, with the wg/Windows calls faked (audit E5): our own logic only."""

import wireguard_hub as wh
from test_wireguard_hub import FakeBackend, hub, key


class RaisingBackend(FakeBackend):
    """The apply step itself fails (the SYSTEM task could not be run)."""

    def apply(self, text):
        self.requests.append(text)
        return False, "task failed"


def test_removing_one_camera_keeps_the_others_peer_line(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    runtime.checkReach()
    runtime.camera_config("cam-a", key(1))
    runtime.camera_config("cam-b", key(2))
    address_b = runtime.address_of("cam-b")
    assert runtime.remove("cam-a")
    assert backend.requests[-1] == f"peer {key(2)} {address_b}\n"
    assert runtime.address_of("cam-a") == "" and runtime.address_of("cam-b") == address_b


def test_removing_an_unknown_camera_changes_nothing(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    runtime.checkReach()
    runtime.camera_config("cam-a", key(1))
    count = len(backend.requests)
    assert not runtime.remove("cam-x")
    assert len(backend.requests) == count, "no needless apply for a camera the hub never had"


def test_removal_is_remembered_across_a_restart(tmp_path):
    runtime = hub(tmp_path, FakeBackend())
    runtime.checkReach()
    runtime.camera_config("cam-a", key(1))
    runtime.camera_config("cam-b", key(2))
    runtime.remove("cam-a")
    again = hub(tmp_path, FakeBackend())
    assert again.address_of("cam-a") == "" and again.address_of("cam-b") != ""


def test_a_removed_cameras_address_goes_to_the_next_camera(tmp_path):
    book = wh.PeerBook(tmp_path / "p.json")
    first = book.put("cam-a", key(1))
    book.put("cam-b", key(2))
    book.remove("cam-a")
    assert book.put("cam-c", key(3)) == first, "the lowest free address is used again"


def test_a_removed_cameras_key_can_be_used_by_another_camera(tmp_path):
    book = wh.PeerBook(tmp_path / "p.json")
    book.put("cam-a", key(1))
    book.remove("cam-a")
    book.put("cam-b", key(1))  # no longer «key of another camera»
    assert book.items()["cam-b"]["key"] == key(1)


def test_removal_without_an_installed_hub_is_only_the_book(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    runtime.checkReach()
    runtime.camera_config("cam-a", key(1))
    backend._installed = False  # WireGuard was uninstalled meanwhile
    count = len(backend.requests)
    assert runtime.remove("cam-a")
    assert len(backend.requests) == count and runtime.address_of("cam-a") == ""


def test_a_failing_apply_is_reported_but_the_camera_is_forgotten(tmp_path):
    backend = FakeBackend()
    runtime = hub(tmp_path, backend)
    runtime.checkReach()
    runtime.camera_config("cam-a", key(1))
    backend.ok = False
    assert not runtime.remove("cam-a"), "the caller learns the hub could not take the key off"
    assert runtime.address_of("cam-a") == "", "the book no longer lists it, so the next apply drops it"
    backend.ok = True
    runtime.camera_config("cam-b", key(2))
    assert f"peer {key(1)}" not in backend.requests[-1]


def test_a_failing_apply_gives_a_camera_no_config(tmp_path):
    runtime = hub(tmp_path, RaisingBackend())
    runtime.checkReach()
    assert runtime.camera_config("cam-a", key(1)) == ""


def test_station_peers_are_removed_like_cameras(tmp_path):
    runtime = hub(tmp_path, FakeBackend())
    runtime.checkReach()
    assert runtime.add_station("node-1", key(9)) != ""
    assert runtime.remove_station("node-1") and not runtime.remove_station("node-1")
    assert runtime.station_of(wh.HUB_IP) == ""
