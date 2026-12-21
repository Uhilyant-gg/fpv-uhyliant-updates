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
                if command.startswith("mkdir -p /etc/uhyliant && printf"):
                    camera.keys = "\n".join(command.split("'")[3::2])
                    return 0, ""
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
    assert s["rotation"].state == {"at": s["rotation"].state["at"], "left": []}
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
    assert rotation.rotate() == "" and rotation.state == {"at": 0, "left": []}
