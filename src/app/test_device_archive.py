"""Archive: a camera leaves the home screen and use, then is restored or deleted."""

import gc

import pytest

import devices as devices_module
from devices_routeaware import Devices
from snapshot_validation import validate_snapshot


@pytest.fixture
def devices(tmp_path, monkeypatch):
    monkeypatch.setattr(devices_module, "DATA", tmp_path)
    monkeypatch.setattr(devices_module, "DB", tmp_path / "station.db")
    model = Devices()
    yield model
    del model
    gc.collect()


def add(model, name, host):
    return model.addDevice(name, "OpenIPC", host, 80, "Network", "")


def test_archive_hides_restore_returns(devices):
    first = add(devices, "Квадрик", "192.168.1.10")
    second = add(devices, "Крило", "192.168.1.11")
    devices.setActive(first)
    events = []
    devices.changed.connect(lambda: events.append("changed"))

    assert not devices.archiveDevice(first) and devices.activeId == first, "never while it is flown"
    devices.clearActive()
    assert devices.archiveDevice(first)
    assert events
    assert [d["id"] for d in devices.homeItems] == [second]
    assert [d["id"] for d in devices.archivedItems] == [first]
    assert devices.archivedItems[0]["archivedAt"] > 0
    assert devices.activeName == "" and devices.activeId == "", "it cannot be flown"
    devices.setActive(first)
    assert devices.activeName == "", "an archived camera cannot become active"
    assert not devices.archiveDevice(first), "already archived"

    assert devices.restoreDevice(first)
    assert {d["id"] for d in devices.homeItems} == {first, second}
    assert devices.archivedItems == []
    assert not devices.restoreDevice(first), "not archived any more"


def test_archive_survives_reload(devices, tmp_path):
    did = add(devices, "Квадрик", "192.168.1.10")
    devices.archiveDevice(did)
    reloaded = Devices()
    assert [d["id"] for d in reloaded.archivedItems] == [did]
    assert reloaded.homeItems == []


def test_archived_camera_can_be_deleted(devices):
    did = add(devices, "Квадрик", "192.168.1.10")
    devices.archiveDevice(did)
    devices.removeDevice(did)
    assert devices.items == []
    assert devices.archivedItems == []


def test_unknown_camera_is_rejected(devices):
    assert not devices.archiveDevice("nope")
    assert not devices.restoreDevice("nope")


def test_snapshot_keeps_archive_and_old_snapshots_still_restore(devices):
    first = add(devices, "Квадрик", "192.168.1.10")
    second = add(devices, "Крило", "192.168.1.11")
    devices.archiveDevice(first)
    snapshot = devices.exportSnapshot()
    assert snapshot["archivedDeviceIds"] == [first]
    assert devices.validateSnapshot(snapshot)
    assert validate_snapshot(snapshot)

    devices.restoreDevice(first)
    assert devices.restoreSnapshot(snapshot)
    assert [d["id"] for d in devices.archivedItems] == [first]
    assert [d["id"] for d in devices.homeItems] == [second]

    old = {k: v for k, v in snapshot.items() if k != "archivedDeviceIds"}
    assert devices.validateSnapshot(old) and validate_snapshot(old)
    assert devices.restoreSnapshot(old)
    assert devices.archivedItems == []


@pytest.mark.parametrize("bad", [["missing"], "c1", [1]])
def test_snapshot_rejects_bad_archive_lists(devices, bad):
    add(devices, "Квадрик", "192.168.1.10")
    snapshot = dict(devices.exportSnapshot(), archivedDeviceIds=bad)
    assert not devices.validateSnapshot(snapshot)
    assert not validate_snapshot(snapshot)


def test_active_camera_cannot_be_archived_in_a_snapshot(devices):
    did = add(devices, "Квадрик", "192.168.1.10")
    devices.setActive(did)
    snapshot = dict(devices.exportSnapshot(), archivedDeviceIds=[did])
    assert not validate_snapshot(snapshot)


NAMES = ("Квадрик", "Крило", "Розвідник", "Бомбер", "Нічний", "Тренувальний")


def fill_archive(model, count=200, lost_every=7, now=1_780_000_000):
    """~200 archived cameras in one write (owner, 2026-12-05: the archive must stay fast with many devices).
    Every `lost_every`-th one is «Втрачено» with a last point; the rest were moved by hand. Newest = index 0."""
    import json
    import uuid

    rows = []
    for i in range(count):
        lost = i % lost_every == 0
        info = {
            "by": f"Оператор {i % 5 + 1}",
            "pc": f"ПК-{i % 3 + 1}",
            "reason": "lost" if lost else "",
            "at": now - i * 3600,
        }
        if lost:
            info["position"] = {"mgrs": f"37U DQ {10000 + i} {20000 + i}", "ageS": i % 30}
        identity = {"archive": info, "onboardingState": "ready"}
        name = f"{NAMES[i % len(NAMES)]} {i + 1:03d}"
        host = f"10.{i // 250}.{i % 250}.10"
        rows.append((uuid.uuid4().hex, name, "OpenIPC", host, 80, "Network", "", json.dumps(identity), now - i * 3600))
    with model._connect() as d:
        d.executemany(
            "INSERT INTO devices(id,name,type,host,port,connection,notes,identity_json,archived_at) VALUES(?,?,?,?,?,?,?,?,?)",
            rows,
        )
    model._load()
    model.changed.emit()
    return [r[0] for r in rows]


def test_many_archived_restore_and_delete_in_one_go(devices):
    import time

    ids = fill_archive(devices, 200)
    assert len(devices.archivedItems) == 200
    assert [d["id"] for d in devices.archivedItems[:3]] == ids[:3], "newest first"
    assert sum(d["lost"] for d in devices.archivedItems) == 29
    forgotten, changes = [], []
    devices.deviceForgotten.connect(forgotten.append)
    devices.changed.connect(lambda: changes.append(1))

    start = time.perf_counter()
    assert devices.restoreMany(ids[:50] + ids[:5] + ["unknown"]) == 50
    assert devices.deleteManyArchived(ids[50:150] + ["unknown"]) == 100
    took = time.perf_counter() - start
    assert took < 2.0, took
    assert len(changes) == 2, "one reload per action, not one per camera"
    assert len(devices.archivedItems) == 50 and len(devices.homeItems) == 50
    assert forgotten == ids[50:150], "every deleted camera is forgotten everywhere"
    assert devices.deleteManyArchived(ids[:50]) == 0, "only archived cameras are deleted"
    back = next(d for d in devices.items if d["id"] == ids[0])
    assert back["openipcIdentity"]["archiveHistory"][-1]["reason"] == "lost"


def test_a_camera_reaches_the_home_screen_only_when_ready(devices):
    """Owner, 2026-12-07: «на головний екран камера попадає тільки після того як вона вже повністю прошита та
    готова до роботи»."""
    import json

    first = add(devices, "Квадрик", "192.168.1.10")
    with devices._connect() as d:
        d.execute("UPDATE devices SET identity_json=? WHERE id=?", (json.dumps({"onboardingState": "found"}), first))
    devices._load()
    assert devices.homeItems == []
    devices.set_onboarding(first, "adding")
    assert devices.homeItems == []
    devices.set_onboarding(first, "found")
    assert devices.homeItems == []
    devices.set_onboarding(first, "ready")
    assert [d["id"] for d in devices.homeItems] == [first]
