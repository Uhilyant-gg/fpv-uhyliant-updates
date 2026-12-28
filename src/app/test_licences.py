"""licences.py: what the station asks before a camera is written, against the real worker on this PC (serve_local)."""

from pathlib import Path
from types import SimpleNamespace

import threading
import pytest
from PySide6.QtCore import QCoreApplication

import cloud_api
import licences as lic
from conftest import start_local_cloud

OWNER, PILOT = "owner@example.com", "pilot@example.com"
MAC_A, MAC_B = "AA:BB:CC:00:00:01", "aa-bb-cc-00-00-02"


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QCoreApplication.instance() or QCoreApplication([])


def devices(*items):
    return SimpleNamespace(items=list(items))


def camera(device_id, mac, name="Камера"):
    return {"id": device_id, "displayName": name, "openipcIdentity": {"mac": mac}}


def station(url, session, path, items=()):
    made = lic.Licences(url, lambda: session, devices(*items), path, run_async=False)
    made.refresh()
    return made


@pytest.fixture
def cloud(monkeypatch):
    monkeypatch.setattr(cloud_api, "SCRYPT_N", 2**4)
    with start_local_cloud("--licences", "--developers=" + OWNER) as running:
        client = cloud_api.CloudClient(running.url)

        def account(email):
            client.signup(email)
            return client.register(email, running.mail_code(), "very secret words")

        running.owner, running.pilot = account(OWNER), account(PILOT)
        yield running


def test_device_key_is_a_hash_of_the_mac():
    assert lic.device_key("aa-bb-cc-00-00-01") == "mac:aa:bb:cc:00:00:01"
    assert lic.device_key("") == ""
    hashed = lic.device_hash(lic.device_key(MAC_A))
    assert len(hashed) == 64 and "aa" not in lic.device_key("") and MAC_A.lower() not in hashed


def test_grant_flash_spends_one_reflash_free_developer_takes_back(cloud, tmp_path):
    owner = station(cloud.url, cloud.owner, tmp_path / "owner.json")
    assert owner.developer and owner.label == "Ліцензії: без обмежень"
    pilot = station(
        cloud.url, cloud.pilot, tmp_path / "pilot.json", [camera("c1", MAC_A, "Перша"), camera("c2", MAC_B)]
    )
    assert not pilot.developer and pilot.on and pilot.label == "Ліцензії: 0"

    # 0 licences: the one question says why and the button is off; the flash itself is refused too.
    assert pilot.questionFor("c1", False) == {"text": lic.TEXT["none"], "blocked": True}
    assert pilot.use("c1", [MAC_A]) == lic.TEXT["none"]

    # The developer grants 2.
    owner.adminGrant(PILOT, 2)
    assert owner.adminMessage.startswith("Видано 2")
    assert any(a["email"] == PILOT and a["balance"] == 2 for a in owner.adminAccounts)
    pilot.refresh()
    assert pilot.label == "Ліцензії: 2"
    assert pilot.questionFor("c1", False)["text"] == "Прошивка використає 1 ліцензію (залишиться 1)."
    # An update asks nothing, whatever the balance.
    assert pilot.questionFor("c1", True) == {"text": "", "blocked": False}

    # Flashing a new camera spends 1; the same camera again is free (here and on a PC that never saw it).
    assert pilot.use("c1", [MAC_A]) == ""
    pilot.refresh()
    assert pilot.balance == 1
    assert pilot.questionFor("c1", False) == {"text": lic.TEXT["bound"], "blocked": False}
    assert pilot.use("c1", [MAC_A]) == ""
    other_pc = station(cloud.url, cloud.pilot, tmp_path / "other.json", [camera("c9", MAC_A)])
    assert other_pc.questionFor("c9", False)["text"] == lic.TEXT["bound"], "the account's cameras come with it"
    assert other_pc.use("c9", []) == ""
    pilot.refresh()
    assert pilot.balance == 1
    assert pilot.history[0]["kind"] == "spend" and pilot.history[0]["label"] == "Перша"
    # A camera that already runs Uhiles (an update) never asks the cloud.
    assert pilot.use("c2", [MAC_B], ours=True) == ""
    pilot.refresh()
    assert pilot.balance == 1

    # The developer takes the rest back: a new camera is refused, the bound one still flashes.
    owner.adminTake(PILOT, 5)
    pilot.refresh()
    assert pilot.balance == 0
    assert pilot.use("c2", [MAC_B]) == lic.TEXT["none"]
    assert pilot.use("c1", [MAC_A]) == ""
    owner.adminShow(PILOT)
    assert [h["kind"] for h in owner.adminHistory] == ["take", "spend", "grant"]

    # The developer flashes free; a tester («безкоштовно») too.
    assert owner.use("", [MAC_B]) == ""
    owner.adminFree(PILOT, True)
    pilot.refresh()
    assert pilot.free and pilot.questionFor("c2", False)["text"] == lic.TEXT["free"]

    # Prices from the developer's station; buying says the payment is not connected yet.
    owner.adminPrices("uah", [{"licences": 1, "price": 400}, {"licences": 5, "price": None}])
    pilot.refresh()
    assert pilot.packs == [{"licences": 1, "price": 400}, {"licences": 5, "price": None}] and pilot.currency == "UAH"
    assert pilot.buy(1) == lic.TEXT["payment"]


def test_offline_bound_flashes_new_needs_the_cloud(cloud, tmp_path):
    path = tmp_path / "pilot.json"
    owner = station(cloud.url, cloud.owner, tmp_path / "owner.json")
    owner.adminGrant(PILOT, 1)
    pilot = station(cloud.url, cloud.pilot, path, [camera("c1", MAC_A), camera("c2", MAC_B)])
    assert pilot.use("c1", [MAC_A]) == ""
    # The same PC with no answer from the cloud (its port closed).
    offline = lic.Licences(
        "http://127.0.0.1:9",
        lambda: cloud.pilot,
        devices(camera("c1", MAC_A), camera("c2", MAC_B)),
        path,
        run_async=False,
    )
    offline.refresh()
    offline._who = PILOT  # the key store still has the session
    assert offline.use("c1", [MAC_A]) == ""
    assert offline.use("c2", [MAC_B]) == lic.TEXT["offline"]


def test_a_camera_is_bound_by_its_chip_serial_and_old_mac_bindings_still_count(cloud, tmp_path):
    chip = "1a2b3c4d5e6f"
    assert lic.chip_key("0x1A2B3C4D5E6F") == "chip:" + chip and lic.chip_key("000000000000") == ""
    with_chip = dict(camera("c1", MAC_A), openipcIdentity={"mac": MAC_A, "chip": chip})
    assert lic.camera_hashes(with_chip)[0] == lic.device_hash("chip:" + chip), "the chip first"
    owner = station(cloud.url, cloud.owner, tmp_path / "owner.json")
    owner.adminGrant(PILOT, 2)
    # A camera bound before by its MAC (no chip known then) stays bound once its chip is known.
    pilot = station(cloud.url, cloud.pilot, tmp_path / "p.json", [camera("old", MAC_B)])
    assert pilot.use("old", [MAC_B]) == ""
    pilot = station(
        cloud.url,
        cloud.pilot,
        tmp_path / "p.json",
        [dict(camera("old", MAC_B), openipcIdentity={"mac": MAC_B, "chip": "99aa99aa99aa"}), with_chip],
    )
    assert pilot.questionFor("old", False)["text"] == lic.TEXT["bound"]
    # A new camera binds its chip: erased later with a new MAC, it is still the same camera, free.
    assert pilot.use("c1", [MAC_A], chip=chip) == ""
    pilot.refresh()
    assert pilot.balance == 0
    other_pc = station(cloud.url, cloud.pilot, tmp_path / "o.json")
    assert other_pc.use("", ["02:00:00:00:00:09"], chip=chip) == "", "the chip, whatever the MAC"
    assert other_pc.use("", ["02:00:00:00:00:0a"], chip="77aa77aa77aa") == lic.TEXT["none"], "another chip: new"


def test_signed_out_and_licences_off(tmp_path):
    with start_local_cloud() as off:  # LICENCES not on: everything flashes as before
        nobody = station(off.url, None, tmp_path / "a.json", [camera("c1", MAC_A)])
        assert not nobody.on and nobody.label == ""
        assert nobody.questionFor("c1", False) == {"text": "", "blocked": False}
        assert nobody.use("c1", [MAC_A]) == ""
    with start_local_cloud("--licences") as on:
        nobody = station(on.url, None, tmp_path / "b.json", [camera("c1", MAC_A)])
        assert nobody.questionFor("c1", False) == {"text": lic.TEXT["signin"], "blocked": True}
        assert nobody.use("c1", [MAC_A]) == lic.TEXT["signin"]
    # No cloud in this build: nothing is asked.
    none = lic.Licences("", lambda: None, devices(), tmp_path / "c.json", run_async=False)
    assert none.use("x", [MAC_A]) == "" and none.questionFor("x", False)["text"] == ""


def test_the_adapter_path_asks_before_writing(tmp_path):
    import camera_flash

    flash = camera_flash.CameraFlash(acquisition=None, backup_dir=tmp_path, run_async=False)
    asked = []
    flash.licence = lambda device_id, macs, ours, chip="": asked.append((device_id, macs, ours)) or "немає"
    with pytest.raises(camera_flash.FlashError, match="немає"):
        flash._licence_ok({"ethaddr": "aa:bb:cc:00:00:01"})
    assert asked == [("", ["aa:bb:cc:00:00:01"], False)]


def test_the_network_flash_asks_before_writing_and_a_refusal_writes_nothing(tmp_path, monkeypatch):
    import own_firmware
    import station_ssh_key
    import test_flash_mark as tfm
    from camera_reflash import CameraReflash
    from test_own_firmware import Vault

    monkeypatch.setattr(own_firmware.firmware_pin, "OWN", {"ssc30kq": {"version": "0.1.0-x"}})
    camera = tfm.Camera()
    reflash = CameraReflash(
        tfm.Devices([{"id": "c1", "host": "192.168.1.10", "deviceGroup": "01", "openipcIdentity": {}}]),
        tfm.Passwords(),
        camera.shell,
        tfm.Acquisition(tfm.package(tmp_path)),
        tfm.registry(tmp_path),
        ssh_key=station_ssh_key.StationSshKey(Vault()),
        run_async=False,
        sleep=lambda s: None,
    )
    asked = []
    reflash.licence = lambda device_id, macs, ours, chip="": asked.append((device_id, ours)) or lic.TEXT["none"]
    reflash._acq.fetch_own_bytes = lambda platform: (tmp_path / "pkg").read_bytes()
    (tmp_path / "pkg").write_bytes(Path(reflash._acq.path).read_bytes())
    reflash.start("c1", ground=True)
    assert [a[0] for a in asked] == ["c1"], "asked once, right before writing"
    assert reflash.stateFor("c1") == {"state": "failed", "text": lic.TEXT["none"]}
    assert not any("sysupgrade" in c or "fw_setenv" in c for c in camera.ran), "nothing written"
    # Allowed: the flash goes on as before.
    reflash.licence = lambda device_id, macs, ours, chip="": ""
    reflash.start("c1", ground=True)
    assert reflash.stateFor("c1")["state"] == "done"


def test_asking_the_cloud_never_waits_for_windows_to_start_the_thread(tmp_path, monkeypatch):
    # Thread.start() waits until the new thread runs: 5.2 s of a still screen on a slow PC (2026-12-28).
    monkeypatch.setattr(threading.Thread, "start", lambda _self: pytest.fail("the screen would wait here"))
    made = lic.Licences("", lambda: None, devices(), tmp_path / "c.json")
    ran = threading.Event()
    made._background(ran.set, lambda _outcome: None)
    assert ran.wait(10)
