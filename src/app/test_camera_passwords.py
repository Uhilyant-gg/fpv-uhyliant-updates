"""A password of its own for every camera: set on the ground, never locking the station out."""

import json

import pytest
from PySide6.QtCore import QCoreApplication

import camera_setup
from camera_passwords import ALPHABET, PREFIX, CameraPasswords, change_command, new_password


class Vault:
    available = True

    def __init__(self):
        self.items = {}

    def put(self, key, value):
        assert key.startswith(PREFIX)
        self.items[key] = bytes(value)

    def get(self, key):
        return self.items.get(key)

    def delete(self, key):
        self.items.pop(key, None)


class Camera:
    """The camera's SSH: one root password; a change may be cut off before it is checked."""

    def __init__(self, password="12345"):
        self.password = password
        self.commands = []
        self.fail_change = False

    def shell(self, host, user, password):
        camera = self

        class Session:
            def __enter__(self):
                if host.endswith(".250"):
                    raise camera_setup.SetupError("unreachable")
                if user != "root" or password != camera.password:
                    raise camera_setup.SetupError("no-access")
                return self

            def __exit__(self, *a):
                return False

            def run(self, command):
                camera.commands.append(command)
                if "chpasswd" in command:
                    if camera.fail_change:
                        return 1, ""
                    camera.password = command.split("'")[3]
                return 0, ""

        return Session()


class Devices:
    def __init__(self, items):
        self.items = items

    @property
    def homeItems(self):
        return [x for x in self.items if not x.get("archived")]


class Connections:
    def __init__(self, hosts):
        self.hosts = hosts

    def control_host(self, device_id):
        return self.hosts.get(device_id, "")

    def _host(self, device_id, kind):
        return "fd00::1" if kind == "cloud" and device_id == "c1" else ""


APP = QCoreApplication.instance() or QCoreApplication([])
HOST = "192.168.1.10"


def make(camera):
    vault = Vault()
    devices = Devices([{"id": "c1", "host": HOST}, {"id": "c2", "host": "192.168.1.11"}])
    changes = []
    runtime = CameraPasswords(vault, devices, Connections({"c1": HOST}), camera.shell, on_change=changes.append)
    return runtime, vault, changes


def record(vault, device_id="c1"):
    raw = vault.get(PREFIX + device_id)
    return json.loads(raw) if raw else {}


def test_the_station_sets_a_password_of_its_own_and_logs_in_only_with_it():
    camera = Camera()
    runtime, vault, changes = make(camera)
    assert runtime.logins(HOST) == [("root", "12345")]

    assert runtime.ensure_now("c1", HOST)
    APP.processEvents()

    new = record(vault)["current"]
    assert camera.password == new and new != "12345" and len(new) == 20
    assert "pending" not in record(vault) and changes == ["c1"]
    assert runtime.logins(HOST) == [("root", new)], "no factory password tried any more"
    assert runtime.http_logins(HOST) == [("root", new), ("root", "12345")], "the web API keeps the old one after"
    assert runtime.logins("fd00::1") == [("root", new)], "the ZeroTier address is the same camera"
    assert runtime.first_login(HOST) == ("root", new)
    assert runtime.logins("192.168.1.99") == [("root", "12345")], "another camera never gets this password"
    assert runtime.export() == {"c1": new} and runtime.has_own("c1")
    camera.commands.clear()
    assert runtime.ensure_now("c1", HOST)
    assert not any("chpasswd" in c for c in camera.commands), "set once"


def test_a_failed_change_keeps_the_old_login_and_the_pending_password():
    camera = Camera()
    camera.fail_change = True
    runtime, vault, changes = make(camera)
    assert not runtime.ensure_now("c1", HOST)
    assert camera.password == "12345" and changes == []
    pending = record(vault)["pending"]
    assert runtime.logins(HOST) == [("root", pending), ("root", "12345")]
    assert runtime.first_login(HOST) == ("root", "12345")

    camera.fail_change = False
    assert runtime.ensure_now("c1", HOST)
    assert camera.password == pending == record(vault)["current"], "the same new password is tried again"


def test_a_change_cut_off_before_its_check_is_found_working():
    camera = Camera()
    runtime, vault, _ = make(camera)
    vault.put(PREFIX + "c1", json.dumps({"pending": "abcDEF234"}).encode())
    camera.password = "abcDEF234"
    assert runtime.ensure_now("c1", HOST)
    assert record(vault)["current"] == "abcDEF234"
    assert not any("chpasswd" in c for c in camera.commands)


def test_a_reflashed_camera_refuses_its_own_password_and_gets_a_new_one():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    first = record(vault)["current"]
    assert runtime.own_state("c1", HOST) == "ok"
    camera.password = "12345"  # reflashed: the factory password again
    assert runtime.own_state("c1", HOST) == "refused"
    assert runtime.own_state("c1", "192.168.1.250") == "unreachable"
    assert runtime.ensure_now("c1", HOST)
    assert record(vault)["current"] not in (first, "12345") and camera.password == record(vault)["current"]


def test_a_copy_adds_passwords_beside_the_own_ones_and_rotate_gives_a_new_one():
    camera = Camera()
    runtime, vault, _ = make(camera)
    runtime.ensure_now("c1", HOST)
    current = record(vault)["current"]
    assert runtime.restore({"c1": "Wxder2345", "c2": "Wther2345", "c3": "bad pass;"}) == 2
    assert record(vault)["current"] == current and record(vault)["previous"] == "Wxder2345"
    assert record(vault, "c2")["current"] == "Wther2345"
    assert runtime.restore({"c1": current}) == 0

    runtime.rotate("c1")
    assert record(vault) == {"previous": current}
    assert runtime.ensure_now("c1", HOST)
    assert record(vault)["current"] not in (current, "Wxder2345") and camera.password == record(vault)["current"]


def test_passwords_are_safe_in_a_shell():
    password = new_password()
    assert all(c in ALPHABET for c in password)
    assert f"'{password}'" in change_command(password)
    with pytest.raises(ValueError):
        change_command("a'; reboot")


def test_without_credential_manager_nothing_changes():
    camera = Camera()
    runtime, vault, _ = make(camera)
    vault.available = False
    assert not runtime.ensure_now("c1", HOST)
    assert camera.password == "12345" and runtime.logins(HOST) == [("root", "12345")]


def test_a_camera_deleted_from_the_archive_leaves_no_password_behind():
    runtime, vault, _ = make(Camera())
    vault.put(PREFIX + "c1", json.dumps({"current": "a" * 20, "pending": "b" * 20}).encode())
    vault.put(PREFIX + "c2", json.dumps({"current": "c" * 20}).encode())
    runtime.forget("c1")
    assert record(vault) == {} and record(vault, "c2")["current"] == "c" * 20
    assert runtime.logins(HOST) == [("root", "12345")], "found again: only the factory login is tried"


def test_a_new_camera_s_first_setup_password_is_stored_before_it_is_shown_and_becomes_current():
    """Official OpenIPC 2026-12+: no factory password; a person types the station's password on the camera's page."""
    camera = Camera()
    runtime, vault, changes = make(camera)
    first = runtime.claim_password("c1")
    assert len(first) == 20 and record(vault) == {"pending": first}
    assert runtime.claim_password("c1") == first, "the same one until the camera takes it"
    assert runtime.logins(HOST)[0] == ("root", first)
    camera.password = first  # the person saved it on the camera's page
    assert runtime.ensure_now("c1", HOST)
    assert record(vault)["current"] == first and not any("chpasswd" in c for c in camera.commands)
    # Wiped again later (a new flash): a new one, the old kept beside.
    again = runtime.claim_password("c1")
    assert again != first and record(vault) == {"pending": again, "previous": first}
