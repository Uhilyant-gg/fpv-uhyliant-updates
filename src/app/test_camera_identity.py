"""One camera = one ID whatever its address (owner, 2026-12-05, option 1): id on the camera, then MAC, then IP."""

import tempfile
from pathlib import Path

import pytest

import camera_identity as ci
import devices as devices_module
import devices_routeaware

A, B = "00:11:22:33:44:55", "00:11:22:33:44:66"


def cam(did, host, macs=(), archived=False):
    identity = {"macs": list(macs)} if macs else {}
    return {"id": did, "host": host, "deviceGroup": "01", "archived": archived, "openipcIdentity": identity}


def test_neighbour_table_windows_any_language_and_linux():
    windows = (
        "\nІнтерфейс: 192.168.1.2 --- 0x7\n  Адреса в Інтернеті   Фізична адреса     Тип\n"
        "  192.168.1.10          00-11-22-33-44-55     динамічний\n"
        "  192.168.1.255         ff-ff-ff-ff-ff-ff     статичний\n"
        "  224.0.0.22            01-00-5e-00-00-16     статичний\n"
    )
    assert ci.parse_neighbours(windows) == {"192.168.1.10": A}
    linux = (
        "IP address       HW type     Flags       HW address            Mask     Device\n"
        "192.168.1.11     0x1         0x2         00:11:22:33:44:66     *        eth0\n"
        "192.168.1.12     0x1         0x0         00:00:00:00:00:00     *        eth0\n"
    )
    assert ci.parse_neighbours(linux) == {"192.168.1.11": B}
    assert ci.neighbour_macs(run=lambda *a, **k: 1 / 0, proc=Path("/no/such")) == {}


def test_read_answer_gives_id_and_every_mac_eth0_first():
    text = "id 0123456789abcdef0123456789abcdef\nmac wlan0 00:11:22:33:44:77\nmac eth0 00:11:22:33:44:55\n"
    assert ci.parse_read(text) == {
        "cameraId": "0123456789abcdef0123456789abcdef",
        "mac": A,
        "macs": ["00:11:22:33:44:77", A],
        "chip": "",
    }
    assert ci.parse_read("id \nmac eth0 \n") == {"cameraId": "", "mac": "", "macs": [], "chip": ""}
    with pytest.raises(ValueError):
        ci.write_command("x; reboot")


def test_a_camera_with_a_new_address_keeps_its_record():
    items = [cam("c1", "192.168.1.10", [A])]
    assert ci.match_saved(items, "192.168.1.77", A)["id"] == "c1"


def test_two_cameras_that_swapped_addresses_are_not_mixed_up():
    items = [cam("c1", "192.168.1.10", [A]), cam("c2", "192.168.1.11", [B])]
    assert ci.match_saved(items, "192.168.1.10", B)["id"] == "c2"
    assert ci.match_saved(items, "192.168.1.11", A)["id"] == "c1"
    # A new camera on a saved camera's old address is not given that camera's record.
    assert ci.match_saved(items, "192.168.1.10", "00:11:22:33:44:99") is None


def test_id_first_then_mac_then_address_and_an_archived_one_is_still_found():
    items = [cam("c1", "192.168.1.10"), cam("c2", "192.168.1.11", [A], archived=True)]
    assert ci.match_saved(items, "192.168.1.11", A, camera_id="c1")["id"] == "c1"
    assert ci.match_saved(items, "192.168.1.50", A)["id"] == "c2", "a search never re-adds an archived camera"
    assert ci.match_saved(items, "192.168.1.10")["id"] == "c1", "no MAC, no id: the address, as before"
    assert ci.match_saved(items, "192.168.1.10", B)["id"] == "c1", "a record that knows no MAC yet"


def test_what_preparation_does_with_the_id_on_the_camera():
    items = [cam("c1", "192.168.1.10"), cam("c2", "192.168.1.11")]
    assert ci.decide("c1", "", items) == ("write", "")
    assert ci.decide("c1", "c1", items) == ("ok", "")
    assert ci.decide("c1", "c2", items) == ("other", "c2")
    assert ci.decide("c1", "farid", items) == ("adopt", "farid")
    assert ci.decide("c1", "farid", items, has_own=True) == ("write", "")
    assert ci.decide("c1", "farid", items, prepared=True) == ("write", "")


@pytest.fixture
def station(monkeypatch):
    temp = tempfile.TemporaryDirectory()
    monkeypatch.setattr(devices_module, "DATA", Path(temp.name))
    monkeypatch.setattr(devices_module, "DB", Path(temp.name) / "devices.sqlite3")
    monkeypatch.setattr(devices_module, "interfaces", lambda: [])
    yield devices_routeaware.Devices()
    temp.cleanup()


def found(host, mac="", firmware="v1"):
    identity = {
        "verified": True,
        "platform": "ssc30kq",
        "soc": "ssc338q",
        "sensor": "imx335",
        "firmware": firmware,
        "majestic": "",
        "evidence": ["observed"],
    }
    streams = [{"name": "Основний", "port": 554, "path": "/", "protocol": "rtsp"}]
    item = {"host": host, "camera": True, "openipc": True, "identityVerified": True, "identity": identity}
    return dict(item, evidence=["observed"], streams=streams, mac=mac)


def test_search_keeps_the_record_when_the_address_changes(station):
    station._on_done([found("192.168.1.10", A)], False, "")
    first = station.items[0]
    assert first["openipcIdentity"]["macs"] == [A]
    station._on_done([found("192.168.1.77", A)], False, "")
    assert [(x["id"], x["host"]) for x in station.items] == [(first["id"], "192.168.1.77")]


def test_search_after_a_swap_gives_each_record_its_camera(station):
    station._on_done([found("192.168.1.10", A), found("192.168.1.11", B)], False, "")
    ids = {x["openipcIdentity"]["macs"][0]: x["id"] for x in station.items}
    station._on_done([found("192.168.1.10", B), found("192.168.1.11", A)], False, "")
    hosts = {x["id"]: x["host"] for x in station.items}
    assert len(station.items) == 2
    assert hosts == {ids[A]: "192.168.1.11", ids[B]: "192.168.1.10"}


def test_reflashed_camera_is_known_by_its_mac_and_prepared_again(station):
    station._on_done([found("192.168.1.10", A)], False, "")
    did = station.items[0]["id"]
    station.mark_prepared(did, {"v": 1, "id": True})
    station._on_done([found("192.168.1.20", A, firmware="v2")], False, "")
    item = station.items[0]
    assert (item["id"], item["host"]) == (did, "192.168.1.20")
    assert "prepared" not in item["openipcIdentity"], "another build: the id is written again by preparation"


def test_no_mac_falls_back_to_the_address(station):
    station._on_done([found("192.168.1.10")], False, "")
    did = station.items[0]["id"]
    station._on_done([found("192.168.1.10")], False, "")
    assert [x["id"] for x in station.items] == [did]


def test_archived_camera_is_never_changed_by_a_search(station):
    station._on_done([found("192.168.1.10", A)], False, "")
    did = station.items[0]["id"]
    station.archive(did, "lost")
    station._on_done([found("192.168.1.30", A)], False, "")
    assert [(x["id"], x["host"], x["archived"]) for x in station.items] == [(did, "192.168.1.10", True)]


def test_the_cameras_own_macs_replace_what_a_search_saw_and_hosts_swap(station):
    station._on_done([found("192.168.1.10", A), found("192.168.1.11", B)], False, "")
    one, two = sorted(station.items, key=lambda x: x["host"])
    station.mark_prepared(one["id"], {"v": 1})
    station.note_camera_identity(one["id"], A, [A, "00:11:22:33:44:77"], {"id": True})
    item = next(x for x in station.items if x["id"] == one["id"])
    assert item["openipcIdentity"]["mac"] == A and item["openipcIdentity"]["prepared"]["id"] is True
    # The camera at .10 said it is «two»: «two» takes .10, «one» takes .11.
    assert station.take_host(two["id"], "192.168.1.10", one["id"])
    assert {x["id"]: x["host"] for x in station.items} == {one["id"]: "192.168.1.11", two["id"]: "192.168.1.10"}


def test_one_drone_one_id_and_a_short_code_clash_is_said(station):
    station._on_done([found("192.168.1.10", A)], False, "")
    did = station.items[0]["id"]
    other = did[:6] + "f" * 26 if did[6] != "f" else did[:6] + "e" * 26
    station._on_done([found("192.168.1.11", B)], False, "")
    second = next(x["id"] for x in station.items if x["id"] != did)
    assert station.adopt_id(second, other)
    assert {x["id"] for x in station.items} == {did, other}
    clash = {x["id"]: x["codeClash"] for x in station.items}
    assert clash[did] and clash[other], "same short code: said on the ⚙, not renamed"
    station.mark_prepared(other, {"v": 1})
    assert not station.adopt_id(other, "zzzzzz"), "a camera prepared here keeps its id"


def test_search_reads_the_mac_once_from_the_neighbour_table():
    import route_discovery

    calls = []
    items = [{"host": "192.168.1.10"}, {"host": "10.0.0.5"}]

    def read():
        calls.append(1)
        return {"192.168.1.10": A}

    route_discovery.attach_macs(items, read)
    assert [x["mac"] for x in items] == [A, ""] and calls == [1]


def test_a_camera_deleted_from_the_archive_is_found_again_as_a_new_one(station):
    """Owner, 2026-12-05, option «Б»: «Видалити» in «Архів пристроїв» forgets the camera completely."""
    station._on_done([found("192.168.1.10", A)], False, "")
    old = station.items[0]["id"]
    station.mark_prepared(old, {"v": 1, "id": True})
    station.note_camera_identity(old, A, [A], {"id": True})
    station.archive(old, "lost")
    forgotten = []
    station.deviceForgotten.connect(forgotten.append)
    assert station.deleteArchived(old) and forgotten == [old] and station.items == []
    station._on_done([found("192.168.1.10", A)], False, "")
    assert len(station.items) == 1
    new = station.items[0]
    assert new["id"] != old and not new["archived"], "no list of deleted cameras: a new record"
    assert "prepared" not in new["openipcIdentity"] and "archiveHistory" not in new["openipcIdentity"]
    # Preparation then reads the old id off the camera: no record knows it, no own password, not prepared here.
    assert ci.decide(new["id"], old, station.items) == ("adopt", old)


def test_the_chip_serial_first_valid_source_wins_zeros_mean_none():
    text = "id c1\nmac eth0 00:11:22:33:44:55\nchip 000000000000\nchip 0x1A2B3C4D5E6F\nchip 99999999\n"
    assert ci.parse_read(text)["chip"] == "1a2b3c4d5e6f", "ipcinfo all zeros: the next source"
    assert ci.parse_read("chip 1a2b 3c4d\n")["chip"] == "1a2b3c4d"
    for bad in ("", "ffffffff", "xyz12345", "1234", "0" * 8, "a" * 65, None):
        assert ci.normalize_chip(bad) == "", bad
    assert ci.parse_read("chip \nchip \nchip \n")["chip"] == "", "no source: MAC as before"
    assert "ipcinfo -i" in ci.READ_COMMAND and "/proc/cpuinfo" in ci.READ_COMMAND, "SigmaStar first, any chip after"


def test_the_chip_serial_finds_a_camera_whatever_its_mac_and_address():
    items = [cam("c1", "192.168.1.10", [A]), cam("c2", "192.168.1.11", [B])]
    items[0]["openipcIdentity"]["chip"] = "1a2b3c4d5e6f"
    assert ci.chip_of(items[0]) == "1a2b3c4d5e6f" and ci.chip_of(items[1]) == ""
    found = ci.match_saved(items, "192.168.1.11", "02:00:00:00:00:01", chip="1A2B3C4D5E6F")
    assert found["id"] == "c1", "a new MAC on another address: the chip says who it is"
    assert ci.match_saved(items, "192.168.1.11", B, chip="ffeeddccbbaa")["id"] == "c2", "unknown chip: MAC as before"
    assert ci.match_saved(items, "192.168.1.50", "", camera_id="c2", chip="1a2b3c4d5e6f")["id"] == "c2", "id first"


def test_the_record_keeps_the_chip_the_camera_told(station):
    did = station.saveDiscoveredCamera("Cam", "192.168.1.10", {"name": "OpenIPC"}, [], "ready")
    assert station.note_camera_identity(did, A, [A], chip="0x1A2B3C4D5E6F")
    assert station.items[0]["openipcIdentity"]["chip"] == "1a2b3c4d5e6f"
    # A search afterwards keeps it, and a search never writes one itself.
    station.saveDiscoveredCamera("Cam", "192.168.1.77", {"name": "OpenIPC", "chip": "bad"}, [], "ready", did)
    assert ci.chip_of(station.items[0]) == "1a2b3c4d5e6f"
    station.note_camera_identity(did, A, [A], chip="000000000000")
    assert ci.chip_of(station.items[0]) == "1a2b3c4d5e6f", "an unreadable chip never wipes a known serial"


def ours_at(host, camera_id):
    return dict(found(host), cameraId=camera_id, ours=True)


def saved_uhiles(station):
    station._on_done([found("192.168.1.10", A)], False, "")
    return station.items[0]["id"]


def test_the_tunnel_answer_of_a_search_never_takes_the_record_from_the_lan(station):
    """Trial 2.1.54-rc1: every start searches, and the same camera answers at its LAN and at its tunnel address. The
    last answer took the record, so the LAN address belonged to nobody until the search ended: passwords refused."""
    did = saved_uhiles(station)
    host = lambda: station.items[0]["host"]  # noqa: E731
    station._scanning = True
    for tunnel in ("10.47.1.1", "10.64.3.9"):
        for order in ((tunnel, "192.168.1.10"), ("192.168.1.10", tunnel)):
            for answered in order:
                station._on_found_one(ours_at(answered, did))
                assert host() == "192.168.1.10", "during the search"
    station._on_done([ours_at("10.47.1.1", did), ours_at("192.168.1.10", did)], False, "")
    assert host() == "192.168.1.10"
    station._on_done([ours_at("192.168.1.10", did), ours_at("10.47.1.1", did)], False, "")
    assert host() == "192.168.1.10" and len(station.items) == 1


def test_a_new_lan_address_is_still_followed_at_once(station):
    did = saved_uhiles(station)
    station._scanning = True
    station._on_found_one(ours_at("192.168.1.44", did))
    assert station.items[0]["host"] == "192.168.1.44"


def test_a_camera_found_only_in_the_tunnel_is_reached_there(station):
    did = saved_uhiles(station)
    station._on_done([ours_at("10.47.1.1", did)], True, "")
    assert station.items[0]["host"] == "192.168.1.10", "a cancelled search did not look everywhere"
    station._on_done([ours_at("10.47.1.1", did)], False, "")
    assert station.items[0]["host"] == "10.47.1.1"


def test_a_login_that_failed_in_the_lan_does_not_send_the_record_to_the_tunnel(station, monkeypatch):
    """The camera is at its LAN address and only did not let the search in there this time (busy, a cut login)."""
    import threading

    import devices_routeaware as module
    import route_discovery

    did = saved_uhiles(station)
    asked = []
    table = {"192.168.1.10": A}
    monkeypatch.setattr(ci, "neighbour_macs", lambda: table)
    monkeypatch.setattr(route_discovery, "_tcp_open", lambda host, port, _c: asked.append((host, port)) or door[0])
    monkeypatch.setattr(module, "discover_targets", lambda *_a: [ours_at("10.47.1.1", did)])

    def search():
        worker = module.DiscoveryWorker([], saved={did: ("192.168.1.10", ci.known_macs(station.items[0]))})
        worker.cancel = threading.Event()
        station._worker = worker
        worker.done.connect(station._on_done)
        worker.run()
        return station.items[0]["host"]

    door = [True]
    assert search() == "192.168.1.10" and asked == [("192.168.1.10", 22)]
    table["192.168.1.10"] = B  # the router gave the address to another device
    assert search() == "10.47.1.1"
    station.take_host(did, "192.168.1.10", "")
    table["192.168.1.10"], door[0] = A, False  # the camera has left the LAN
    assert search() == "10.47.1.1"


def test_another_camera_at_the_old_lan_address_does_not_hold_the_record(station):
    """Our camera is reached only through the tunnel and the router gave its old LAN address to another one."""
    did = saved_uhiles(station)
    station._on_done([dict(found("192.168.1.10", B), cameraId="other"), ours_at("10.47.1.1", did)], False, "")
    assert {x["id"]: x["host"] for x in station.items}[did] == "10.47.1.1"
