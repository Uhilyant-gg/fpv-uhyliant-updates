"""The camera whose flight screen is open stays the active one until the pilot leaves (review of #942, 2026-12-24).

Leaving the flight screen ends the controls at once, armed or not; the agent sees it by devices.activeId. So nothing else may
empty or change activeId in the air: not a record archived, deleted, flashed or renamed by a search, a preparation that began
before the flight, the group or another PC. Each of these waits, or is stored and seen after «Вийти»."""

import pytest

import devices as devices_module
import devices_routeaware

IDENTITY = {"firmware": "Uhiles 2.1.52", "sensor": "imx335"}


@pytest.fixture
def flown(tmp_path, monkeypatch):
    """Two ready cameras, the first in flight; every activeId the station ever says is kept."""
    monkeypatch.setattr(devices_module, "DB", tmp_path / "station.db")
    monkeypatch.setattr(devices_module, "DATA", tmp_path)
    d = devices_routeaware.RouteAwareDevices()
    ids = []
    for host in ("192.168.1.10", "192.168.1.11"):
        did = d.saveDiscoveredCamera("", host, dict(IDENTITY), [], "ready")
        d.set_onboarding(did, "ready")
        ids.append(did)
    d.did, d.other = ids
    d.setActive(d.did)
    d.said = []
    d.changed.connect(lambda: d.said.append(d.activeId))
    return d


def record(d, did, **values):
    return dict(next(r for r in d.group_records() if r["id"] == did), **values)


def snapshot(d, without="", archived=""):
    value = d.exportSnapshot()
    value["activeDeviceId"] = ""  # as cloud_station._apply_devices
    if without:
        value["devices"] = [x for x in value["devices"] if x["id"] != without]
        value["streams"] = [x for x in value["streams"] if x["device_id"] != without]
        value["openipcIdentities"] = [x for x in value["openipcIdentities"] if x["device_id"] != without]
    if archived:
        value["archivedDeviceIds"] = [archived]
    return value


WAITS = {
    "archived in ⚙": lambda d: d.archiveDevice(d.did),
    "archived by the group": lambda d: d.archive(d.did, "group"),
    "deleted": lambda d: d.forgetDevice(d.did),
    "removed from the group": lambda d: d.drop_from_group(d.did),
    "removed": lambda d: d.removeDevice(d.did),
    "another station's id": lambda d: d.adopt_id(d.did, "abcdef0123456789abcdef0123456789"),
    "the group's record archived": lambda d: d.apply_group_record(record(d, d.did, archived=True)),
    "the cloud without it": lambda d: d.mergeSnapshot(snapshot(d, without=d.did)),
    "the cloud: archived": lambda d: d.mergeSnapshot(snapshot(d, archived=d.did)),
    "a copy without it": lambda d: d.restoreSnapshot(snapshot(d, without=d.did)),
}


@pytest.mark.parametrize("name", WAITS)
def test_what_takes_the_record_away_waits_for_the_end_of_the_flight(flown, name):
    d, change = flown, WAITS[name]
    assert not change(d) and d.activeId == d.did and set(d.said) <= {d.did}
    d.clearActive()  # «Вийти»
    change(d)
    assert d.did not in [x["id"] for x in d.homeItems], "the same change is taken after the flight"


STORED = {
    "a preparation that began before the flight": lambda d: d.set_onboarding(d.did, "found"),
    "a search that ended in the air": lambda d: d.saveDiscoveredCamera(
        "", "192.168.1.10", {"firmware": "OpenIPC", "sensor": "imx335"}, [], "pending-firmware", d.did
    ),
}


@pytest.mark.parametrize("name", STORED)
def test_a_camera_no_longer_ready_leaves_the_home_screen_only_after_the_flight(flown, name):
    d = flown
    assert STORED[name](d) and d.activeId == d.did and set(d.said) == {d.did}
    d.clearActive()
    assert d.did not in [x["id"] for x in d.homeItems]
    d.setActive(d.did)
    assert d.activeId == ""


def test_the_cloud_changes_the_other_cameras_in_flight_and_the_flown_one_stays(flown):
    d = flown
    assert d.mergeSnapshot(snapshot(d, without=d.other))
    assert d.activeId == d.did and set(d.said) == {d.did} and len(d.items) == 1


def test_lost_said_by_the_pilot_here_ends_the_flight_at_once(flown):
    """«Дрон втрачено? … зупинить керування дроном через станцію»: the pilot's own answer, not a change of a record."""
    assert flown.archive(flown.did, "lost") and flown.activeId == ""


def test_the_controls_thread_never_sees_an_empty_list_while_it_is_read_again(flown, monkeypatch):
    """_frames_allowed asks activeId for every frame, in its own thread: a reload must not skip one."""
    seen = []
    real = devices_module.device_center_fields
    monkeypatch.setattr(devices_module, "device_center_fields", lambda x: seen.append(flown.activeId) or real(x))
    flown.markObserved("192.168.1.11")
    assert seen and set(seen) == {flown.did}


def test_another_camera_is_chosen_by_the_pilot_as_before(flown):
    flown.setActive(flown.other)
    assert flown.activeId == flown.other
    assert flown.archiveDevice(flown.did)
