"""«Вийти на всіх інших ПК» (owner 2026-12-21, plan step 2): new station keys and cameras' password at once, the old
ones taken off every camera at its next contact on the ground (never while armed); cameras not reached are listed."""

import pytest
from PySide6.QtCore import QCoreApplication, QObject, Signal

import camera_prepare
import firmware_pin
import flash_mark
import key_history
import station_ssh_key
from camera_passwords import CameraPasswords
from camera_prepare import CameraPreparation
from flash_mark import FlashRegistry
from key_rotation import FLASH_KEY, SSH_KEY, KeyRotation
from station_ssh_key import StationSshKey

MAC = "00:11:22:33:44:55"
OTHER = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOtherStationOfTheGroupXXXXXXXXXXXXXXXXXXXX other"


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QCoreApplication.instance() or QCoreApplication([])


class Vault:
    available = True

    def __init__(self):
        self.items = {}

    def put(self, key, value):
        self.items[key] = bytes(value)

    def get(self, key):
        return self.items.get(key)

    def delete(self, key):
        self.items.pop(key, None)


class Devices(QObject):
    changed = Signal()

    def __init__(self, items):
        super().__init__()
        self.items = items

    def mark_prepared(self, device_id, prepared):
        for item in self.items:
            if item["id"] == device_id:
                item["openipcIdentity"] = dict(item.get("openipcIdentity") or {}, prepared=prepared)

    def unprepare(self, device_id):
        raise AssertionError("a reached camera is never prepared again")


class Camera:
    """A Uhiles camera's shell: its flash mark and its list of station keys."""

    def __init__(self, mark):
        self.mark = flash_mark.text_of(mark)
        self.keys = ""
        self.ran = []
        self.code, self.applied = 0, 0  # what `uhkeys apply` answers

    def shell(self, host, user, password):
        camera = self

        class Session:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def run(self, command):
                camera.ran.append(command)
                if command == flash_mark.READ_COMMAND:
                    return 0, f"mark {camera.mark}\nflashing no"
                if command.startswith("printf '%s\\n' '{"):
                    camera.mark = command.split("'")[3]
                    return 0, ""
                if command == station_ssh_key.READ_CAMERA_KEYS:
                    return 0, camera.keys
                if command == station_ssh_key.APPLY_KEYS:
                    camera.applied += 1
                    return camera.code, ""
                if "/usr/bin/uhkeys apply" in command:
                    camera.keys = "\n".join(command.split("'")[3::2])
                    return camera.code, ""
                return 0, ""

        return Session()


def station(tmp_path, armed=False, group=None, keys=None):
    vault = Vault()
    marks = FlashRegistry(vault, tmp_path / "flash-marks.json")
    ssh = StationSshKey(vault)
    old_line = ssh.public_line()
    old_flash = marks.public()
    mark = marks.make([MAC])
    camera = Camera(mark)
    camera.keys = old_line
    prepared = {
        "v": camera_prepare.VERSION,
        "flash": {"trust": "own", "by": flash_mark.station_id(old_flash)},
        "fw": firmware_pin.TAG,
        "ours": True,
    }
    item = {
        "id": "c1",
        "name": "Ніс",
        "host": "192.168.1.10",
        "deviceGroup": "01",
        "onboardingState": "ready",
        "openipcIdentity": {"prepared": prepared},
    }
    devices = Devices([item, {"id": "c2", "name": "Хвіст", "archived": True}])
    passwords = CameraPasswords(vault, devices, None, None)
    passwords.ssh_key = ssh
    assert passwords.target("c1") and passwords.target("c2"), "each camera's own hidden password"
    rotation = KeyRotation(vault, tmp_path / "key-rotation.json", devices, passwords, ssh, marks)
    state = {"armed": armed}
    prep = CameraPreparation(
        devices,
        passwords,
        camera.shell,
        armed=lambda: state["armed"],
        group_active=lambda _device_id="": group is not None,
        station_keys=lambda: keys() if keys else None,
        run_async=False,
        timer=False,
        marks=marks,
        rotation=rotation,
    )
    return dict(
        vault=vault,
        marks=marks,
        ssh=ssh,
        camera=camera,
        devices=devices,
        passwords=passwords,
        rotation=rotation,
        prep=prep,
        state=state,
        old_line=old_line,
        old_flash=old_flash,
        mark=mark,
    )


def test_new_keys_and_password_at_once_old_ones_kept_as_logins(tmp_path):
    s = station(tmp_path)
    old_ssh, old_flash_raw = s["vault"].get(SSH_KEY), s["vault"].get(FLASH_KEY)
    before = s["passwords"].target("c1")
    other = s["passwords"].target("c2")
    assert "камери отримають" in s["rotation"].rotate()
    assert s["vault"].get(SSH_KEY) != old_ssh and s["vault"].get(FLASH_KEY) != old_flash_raw
    assert old_ssh in key_history.old_keys(s["vault"], SSH_KEY), "a camera not reached yet still lets us in"
    assert old_flash_raw in key_history.old_keys(s["vault"], FLASH_KEY)
    assert s["ssh"].public_line() != s["old_line"], "read again from the key store, not the old one in memory"
    assert s["marks"].public() != s["old_flash"]
    assert s["passwords"].target("c1") not in ("", before), "the other PCs knew every camera's password"
    assert s["passwords"].target("c2") not in ("", other), "an archived camera too (it may be taken back)"
    assert ("root", before) in s["passwords"].own("c1"), "the old one stays a login"
    assert s["rotation"].state["left"] == ["Ніс"], "an archived camera is not waited for"
    assert s["marks"].trust(s["mark"], [MAC]) == "own", "cameras flashed before stay trusted"


def test_each_camera_gets_the_new_keys_on_the_ground_only(tmp_path):
    s = station(tmp_path, armed=True)
    s["rotation"].rotate()
    s["prep"].check()
    assert s["camera"].ran == [], "never while armed"
    s["state"]["armed"] = False
    s["prep"].check()
    assert s["camera"].keys == s["ssh"].public_line(), "the old key is off the camera"
    new_mark = flash_mark.parse(s["camera"].mark)
    assert new_mark["pub"] == s["marks"].public() and new_mark["macs"] == [MAC]
    assert s["marks"].trust(new_mark, [MAC]) == "own"
    by = s["devices"].items[0]["openipcIdentity"]["prepared"]["flash"]["by"]
    assert by == flash_mark.station_id(s["marks"].public())
    assert s["rotation"].state == {"at": s["rotation"].state["at"], "left": [], "waits": ""}
    ran = len(s["camera"].ran)
    s["prep"].check()
    assert not any(c == flash_mark.READ_COMMAND for c in s["camera"].ran[ran:]), "done once"


def test_a_group_camera_waits_for_the_groups_list_and_never_gets_the_old_key_back(tmp_path):
    lists = {"keys": None}
    s = station(tmp_path, group="net", keys=lambda: lists["keys"])
    s["rotation"].rotate()
    s["prep"].check()
    assert s["rotation"].state["left"] == ["Ніс"], "no list from the group's server yet: nothing written"
    assert s["camera"].keys == s["old_line"]
    # The group's server still names this station's old key beside another station's.
    lists["keys"] = [s["old_line"], OTHER]
    s["prep"]._rekey_next.clear()
    s["prep"].check()
    written = s["camera"].keys.splitlines()
    assert written == [s["ssh"].public_line(), OTHER]
    assert s["rotation"].state["left"] == []


def test_nothing_without_a_key_store(tmp_path):
    vault = Vault()
    vault.available = False
    rotation = KeyRotation(vault, tmp_path / "key-rotation.json", Devices([]))
    assert rotation.rotate() == "" and rotation.state == {"at": 0, "left": [], "waits": ""}


def waiting(tmp_path, groups):
    """A station whose account just left ``groups`` on its other PCs; the groups' servers answer by ``w``."""
    s = station(tmp_path)
    now = [1000]
    s["rotation"]._clock = lambda: now[0]
    w = {"now": now, "left": [g["id"] for g in groups], "flying": False, "asked": 0, "who": "me"}

    def ask(asked, done):
        w["asked"] += 1
        done([g for g in asked if g["id"] in w["left"]])

    s["rotation"].follow(ask, lambda: w["flying"], lambda: w["who"])
    return s, w


ONE = {"id": "g1", "name": "Альфа", "gen": 3, "mine": False, "here": False}


def test_the_keys_change_once_the_groups_server_took_the_others_off(tmp_path):
    s, w = waiting(tmp_path, [ONE])
    old = s["vault"].get(SSH_KEY)
    assert "зміняться самі" in s["rotation"].start([ONE])
    s["rotation"]._look()
    assert s["vault"].get(SSH_KEY) == old and "прибирає" in s["rotation"].state["waits"]
    w["left"] = []
    w["flying"] = True
    s["rotation"]._look()
    assert w["asked"] == 1 and s["vault"].get(SSH_KEY) == old, "nothing in flight"
    w["flying"] = False
    s["rotation"]._look()
    assert s["vault"].get(SSH_KEY) != old and s["rotation"].state["waits"] == ""
    assert not s["rotation"]._timer.isActive()


def test_a_groups_server_that_is_off_is_said_and_finished_later_by_itself(tmp_path):
    s, w = waiting(tmp_path, [ONE])
    old = s["vault"].get(SSH_KEY)
    s["rotation"].start([ONE])
    w["now"][0] += 60
    s["rotation"]._look()
    first = s["vault"].get(SSH_KEY)
    assert first != old, "this PC's keys do not wait for a PC that is off"
    assert "«Альфа» ще не прибрав" in s["rotation"].state["waits"]
    s["rotation"]._look()
    assert s["vault"].get(SSH_KEY) == first, "not again for nothing"

    # After a restart it goes on; another account on this PC neither sees nor finishes it.
    again = KeyRotation(s["vault"], tmp_path / "key-rotation.json", s["devices"], s["passwords"], s["ssh"], s["marks"])
    again.follow(lambda asked, done: done([]), lambda: False, lambda: "somebody else")
    again._look()
    assert again.state["waits"] == "" and s["vault"].get(SSH_KEY) == first
    again.follow(lambda asked, done: done([]), lambda: False, lambda: "me")
    assert again._timer.isActive() and "ще не прибрав" in again.state["waits"]
    again._look()
    assert s["vault"].get(SSH_KEY) != first and again.state["waits"] == "", "once more, now without the other PC"


def test_the_groups_server_on_the_accounts_other_pc_needs_the_new_password_there(tmp_path):
    mine = dict(ONE, mine=True)
    s, w = waiting(tmp_path, [mine])
    said = s["rotation"].start([mine])
    # (review 4) said at once and never «done»: that PC keeps its access to the group's cameras
    assert "ваш інший ПК" in said and "далі має доступ" in said and "видаліть групу" in said
    w["now"][0] += 60
    s["rotation"]._look()
    assert "ваш інший ПК" in s["rotation"].state["waits"] and "новий пароль" in s["rotation"].state["waits"]


def test_an_unconfirmed_sign_out_belongs_to_its_account_and_waits_for_the_ground(tmp_path):
    s, w = waiting(tmp_path, [ONE])
    r, old = s["rotation"], s["vault"].get(SSH_KEY)
    said = {"groups": None, "more": False}
    r.follow(r._ask, lambda: w["flying"], lambda: w["who"], lambda done: done(said["groups"], said["more"]))
    assert r.expect() and not r.expect(), "the second one knows that the first is open"
    w["who"] = "somebody else"
    r.signed_in(False)
    r._look()
    assert r.state["waits"] == "" and not r._timer.isActive()
    w["who"] = "me"
    r.signed_in(False)
    assert "Завершую" in r.state["waits"]
    r.nothing()
    assert not r.still_in() and "Завершую" in r.state["waits"], "known to be done: no later word undoes it"
    r._look()
    assert s["vault"].get(SSH_KEY) == old and r._timer.isActive(), "no answer: asked again"
    said.update(groups=[], more=True)
    r._look()
    assert s["vault"].get(SSH_KEY) == old, "a group that does not let this PC in yet"
    w["flying"], said["more"] = True, False
    r._look()
    assert s["vault"].get(SSH_KEY) == old
    w["flying"], said["more"] = False, True
    w["now"][0] += 60
    r._look()
    assert s["vault"].get(SSH_KEY) != old, "not for ever"
    assert r.state["waits"] == "" and not r._timer.isActive()


def test_a_file_that_cannot_be_written_never_makes_the_keys_change_over_and_over(tmp_path, monkeypatch):
    import key_rotation

    write = key_rotation.write_json_atomic
    fails = [True]

    def writing(path, data):
        if fails[0]:
            raise OSError
        write(path, data)

    s, w = waiting(tmp_path, [ONE])
    r, old = s["rotation"], s["vault"].get(SSH_KEY)
    r.follow(r._ask, lambda: False, lambda: "me", lambda done: done([], False))
    r.expect()
    r.signed_in(False)
    monkeypatch.setattr(key_rotation, "write_json_atomic", writing)
    for _ in range(5):
        r._look()
    assert s["vault"].get(SSH_KEY) == old and r._timer.isActive(), "nothing changes before it is noted"
    fails[0] = False
    r._look()
    first = s["vault"].get(SSH_KEY)
    assert first != old and r.state["waits"] == ""
    # … and when only the last word of the change does not get written
    r.expect()
    r.signed_in(False)
    rotate_own = s["passwords"].rotate_own

    def then_full(cameras=None):
        fails[0] = True
        return rotate_own(cameras)

    monkeypatch.setattr(s["passwords"], "rotate_own", then_full)
    r._look()
    second = s["vault"].get(SSH_KEY)
    assert second != first
    for _ in range(5):
        r._look()
    assert s["vault"].get(SSH_KEY) == second and r._timer.isActive()
    fails[0] = False
    r._look()
    assert not r._timer.isActive() and "again" not in key_rotation.read_json_dict(tmp_path / "key-rotation.json")


def test_what_is_left_to_change_waits_for_its_own_account(tmp_path):
    s, w = waiting(tmp_path, [ONE])
    r = s["rotation"]
    r._put("again", {"keys": [], "cameras": ["c1"]})
    password, ssh = s["passwords"].target("c1"), s["vault"].get(SSH_KEY)
    w["who"] = "somebody else"
    r.start([ONE])  # that account waits for a server: it does not hold back this one's
    r._look()
    r.expect()
    assert s["passwords"].target("c1") == password
    w["who"] = "me"
    assert "спробує ще раз сама" in r.state["waits"]
    r._look()
    assert s["passwords"].target("c1") != password and s["vault"].get(SSH_KEY) == ssh and r.state["waits"] == ""


def test_an_answer_that_comes_in_flight_changes_the_keys_after_it(tmp_path):
    s, w = waiting(tmp_path, [ONE])
    r, old = s["rotation"], s["vault"].get(SSH_KEY)
    w["flying"] = True
    assert "після польоту" in r.start([])
    r._look()
    assert s["vault"].get(SSH_KEY) == old
    w["flying"] = False
    r._look()
    assert s["vault"].get(SSH_KEY) != old and r.state["waits"] == ""


def test_what_the_key_store_refused_is_tried_again_by_itself(tmp_path):
    """… also when it was the change after the groups' servers; what did change is not made anew."""
    s, w = waiting(tmp_path, [ONE])
    r, vault = s["rotation"], s["vault"]
    old_flash, password = vault.get(FLASH_KEY), s["passwords"].target("c1")
    put, refuses = vault.put, [FLASH_KEY]

    def refusing(key, value):
        if key in refuses:
            raise OSError
        put(key, value)

    vault.put = refusing
    r.start([ONE])
    w["left"] = []
    r._look()
    ssh, now = vault.get(SSH_KEY), s["passwords"].target("c1")
    assert vault.get(FLASH_KEY) == old_flash and now != password
    assert "спробує ще раз сама" in r.state["waits"] and r._timer.isActive()
    w["flying"] = True
    r._look()
    w["flying"] = False
    refuses.clear()
    again = KeyRotation(vault, tmp_path / "key-rotation.json", s["devices"], s["passwords"], s["ssh"], s["marks"])
    again.follow(r._ask, lambda: False, lambda: "me")
    again._look()
    assert vault.get(FLASH_KEY) != old_flash and again.state["waits"] == "" and not again._timer.isActive()
    assert vault.get(SSH_KEY) == ssh and s["passwords"].target("c1") == now


@pytest.mark.parametrize("code", (1, 5, 77, 127))
def test_a_camera_is_done_only_when_it_says_so(tmp_path, code):
    """The new list is there from the first time on, and the camera is asked again until its 0."""
    s = station(tmp_path)
    s["rotation"].rotate()
    s["camera"].code = code
    for _ in range(3):
        s["prep"]._rekey_next.clear()
        s["prep"].check()
        assert s["rotation"].state["left"] == ["Ніс"]
    assert s["camera"].keys == s["ssh"].public_line() and s["camera"].applied == 2, "the same list: only asked again"
    s["camera"].code = 0
    s["prep"]._rekey_next.clear()
    s["prep"].check()
    assert s["rotation"].state["left"] == [] and s["camera"].keys == s["ssh"].public_line()


def test_another_accounts_cameras_go_on_waiting_and_are_not_said_to_be_done(tmp_path):
    s, w = waiting(tmp_path, [])
    r, mine = s["rotation"], s["devices"].items
    r.rotate()
    assert r.state["left"] == ["Ніс"] and r.state["at"]
    w["who"], s["devices"].items = "somebody else", [{"id": "c9", "name": "Чужа"}]
    assert r.state["at"] == 0, "«Усі камери вже мають нові ключі» is not about this account"
    r.rotate()
    assert r.state["left"] == ["Чужа"] and r.state["at"]
    w["who"], s["devices"].items = "me", mine
    assert r.pending("c1") and r.state["left"] == ["Ніс"], "the first account's camera still has the old keys"
