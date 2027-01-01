"""«Повернути стандартну прошивку» frees the camera in the cloud (camera_release, owner 2026-12-22)."""

import json

import cloud_api
from camera_release import TEXT, CameraRelease, account_of
from licences import camera_hashes, chip_key, device_hash, device_key

MAC = "aa:bb:cc:dd:ee:ff"
CHIP = "0123456789abcdef"
OWNER = cloud_api.Session("owner@example.com", "a" * 32 + "." + "1" * 64)
OTHER = cloud_api.Session("other@example.com", "b" * 32 + "." + "2" * 64)


class Devices:
    items = [{"id": "c1", "openipcIdentity": {"mac": MAC}}]


class Client:
    def __init__(self):
        self.sent, self.answer = [], None

    def release(self, session, hashes):
        self.sent.append((account_of(session), list(hashes)))
        if self.answer is not None:
            raise self.answer
        return {"ok": True}


def make(tmp_path, session, client=None, group=None):
    box = {"s": session}
    release = CameraRelease(
        "https://m",
        lambda: box["s"],
        Devices(),
        tmp_path / "camera-release.json",
        group or (lambda: {}),
        client or Client(),
    )
    return release, box


def test_the_camera_s_cloud_keys_are_its_chip_first_then_its_mac():
    """One camera, one id (#852): the chip serial when known, the MAC too; the cloud ties them (group.js)."""
    keys = camera_hashes({"openipcIdentity": {"mac": MAC}}, chip=CHIP)
    assert keys == [device_hash(chip_key(CHIP)), device_hash(device_key(MAC))]
    assert camera_hashes({"openipcIdentity": {"mac": MAC}}) == [
        device_hash(device_key(MAC))
    ], "first seen by its MAC only"


def test_after_the_stock_firmware_the_owner_s_station_frees_the_camera(tmp_path):
    release, _ = make(tmp_path, OWNER)
    assert release.stock_written("c1", [MAC], CHIP) == ""
    assert release._client.sent == [("a" * 32, camera_hashes({"openipcIdentity": {"mac": MAC}}, chip=CHIP))]
    assert release.pending() == []


def test_a_group_member_who_does_not_own_the_camera_is_told_the_owner_must_free_it(tmp_path):
    client = Client()
    client.answer = cloud_api.CloudError("owned")
    release, _ = make(tmp_path, OTHER, client)
    assert release.stock_written("c1", [MAC], CHIP) == TEXT["not-owner"]
    assert release.pending() == [], "nothing more this station can do"


def test_offline_or_signed_out_it_waits_across_restarts_and_goes_at_the_next_sign_in(tmp_path):
    client = Client()
    client.answer = cloud_api.Offline()
    release, box = make(tmp_path, OWNER, client)
    assert release.stock_written("c1", [MAC], CHIP) == ""
    assert release.pending()[0]["account"] == "a" * 32
    saved = json.loads((tmp_path / "camera-release.json").read_text(encoding="utf-8"))
    assert saved["pending"][0]["hashes"] == camera_hashes({"openipcIdentity": {"mac": MAC}}, chip=CHIP)

    client.answer = None
    box["s"] = None
    again, box = make(tmp_path, None, client)  # the station restarted, nobody signed in yet
    again.flush()
    assert again.pending() and len(client.sent) == 1
    box["s"] = OTHER
    again.flush()
    assert len(client.sent) == 1, "another account never sends this account's release"
    box["s"] = OWNER
    again.flush()
    assert again.pending() == [] and client.sent[-1][0] == "a" * 32


def test_signed_out_at_the_flash_it_goes_with_whoever_signs_in_and_the_cloud_decides(tmp_path):
    release, box = make(tmp_path, None)
    release.stock_written("c1", [MAC], CHIP)
    assert release.pending()[0]["account"] == "" and release._client.sent == []
    box["s"] = OTHER
    release._client.answer = cloud_api.CloudError("owned")
    release.flush()
    assert release.pending() == [], "not this account's: dropped, the owner frees it"


def test_uhiles_back_on_the_camera_before_the_release_went_drops_it(tmp_path):
    client = Client()
    client.answer = cloud_api.Offline()
    release, box = make(tmp_path, OWNER, client)
    release.stock_written("c1", [MAC], CHIP)
    release.uhiles_written("", [MAC], "")  # the adapter knows only the MAC: still that camera
    assert release.pending() == []
    release.stock_written("c1", [MAC], CHIP)
    box["s"] = OTHER
    release.uhiles_written("c1", [MAC], CHIP)
    assert release.pending(), "another account's flash does not drop the owner's release"


def test_the_dialog_says_beforehand_when_the_cloud_keeps_the_camera_another_account_s(tmp_path):
    mine = camera_hashes({"openipcIdentity": {"mac": MAC}})[0]
    view = {"cameras": [{"id": mine, "owner": "a" * 32}]}
    release, box = make(tmp_path, OWNER, group=lambda: view)
    assert release.note_for("c1") == TEXT["leaves"]
    box["s"] = OTHER
    assert release.note_for("c1") == TEXT["before"].format(who="")
    assert release.note_for("nope") == "", "the cloud does not know it: nothing is promised"


def test_the_release_says_which_pc_of_the_account_asks():
    """While another PC of the account is taken out of the group the cloud frees a camera only for a PC that proves
    itself (or right after the password): the station names itself, as in every call about its group."""
    from camera_release import ReleaseClient

    sent = []

    def http(method, url, body=None, token="", headers=None):
        sent.append(headers)
        return 200, {"ok": True}

    client = ReleaseClient("https://meet.example")
    client._http = http
    session = type("S", (), {"token": "a" * 32 + "." + "b" * 64})()
    client.release(session, ["c" * 64])
    client.station = lambda: "0123456789." + "s" * 24
    client.release(session, ["c" * 64])
    client.station = lambda: "not a station"
    client.release(session, ["c" * 64])
    assert sent == [None, {"X-Uh-Station": "0123456789." + "s" * 24}, None]
