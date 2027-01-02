"""Two «PCs» of one pilot over the real worker on this PC (conftest.local_cloud): real accounts, cameras, passwords."""

import base64
import json
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication

import cloud_groups
import devices as devices_module
import meet
from account import AccountRuntime
from camera_passwords import CameraPasswords
from cloud_runtime import CloudAccount
from cloud_station import StationData
from flash_mark import FlashRegistry
from group_runtime import GroupRuntime
from key_rotation import KeyRotation
from station_ssh_key import PC_KEY_NAME, StationSshKey
from test_cloud_groups import FakeHub
from pairing import SecretStoreUnavailable
from windows_secret_store import WindowsCredentialSecretStore

EMAIL = "pilot@example.com"
PASSWORD = "very secret words"


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QCoreApplication.instance() or QCoreApplication([])


class CredentialApi:
    """Windows Credential Manager in memory: what the station's real key store writes to."""

    def __init__(self):
        self.items = {}

    def put(self, target, value):
        self.items[target] = bytes(value)

    def get(self, target):
        return self.items.get(target)

    def delete(self, target):
        self.items.pop(target, None)


class Vault(WindowsCredentialSecretStore):
    """The station's real key store (its rules on the keys) over the in-memory Credential Manager: a key the real
    one refuses fails here too (2026-12-22: «cloud/…» was refused, so no PC ever kept its cloud session)."""

    def __init__(self):
        super().__init__(api=CredentialApi(), platform="win32")


class Station:
    def __init__(self):
        self.settings = {"osd": {"scale": 1.0}}

    def exportSettings(self):
        return json.loads(json.dumps(self.settings))

    def applySettings(self, value):
        self.settings = json.loads(json.dumps(value))
        return True


class Pc:
    """A station PC: its own folders, key store and cameras. ``boot()`` is a (re)start of the program."""

    def __init__(self, root, url, monkeypatch):
        self.root, self.url, self.monkeypatch = root, url, monkeypatch
        self.vault, self.station = Vault(), Station()
        self.idle, self.restarts = True, 0
        root.mkdir(parents=True)
        self.boot()

    def use(self):
        """The camera database is a module's global: point it at this PC."""
        self.monkeypatch.setattr(devices_module, "DATA", self.root)
        self.monkeypatch.setattr(devices_module, "DB", self.root / "station.db")

    def server_dir(self, server_id):
        path = self.root / "servers" / server_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def personal_dir(self, person_id):
        path = self.root / "people" / person_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def boot(self):
        self.use()
        self.devices = devices_module.Devices()
        self.account = AccountRuntime(self.root / "accounts.json", self.devices, vault=self.vault)
        self.passwords = CameraPasswords(self.vault, self.devices, None, None)
        data = StationData(
            self.account,
            self.devices,
            self.station,
            self.passwords,
            self.vault,
            folders=(self.server_dir, self.personal_dir),
        )
        self.cloud = CloudAccount(
            self.account,
            data,
            self.vault,
            self.url,
            self.root / "cloud-pc.json",
            idle=lambda: self.idle,
            folder=self.personal_dir,
            run_async=False,
        )
        self.cloud.restartRequested.connect(self._restart)
        self.rotation = KeyRotation(
            self.vault,
            self.root / "key-rotation.json",
            self.devices,
            self.passwords,
            StationSshKey(self.vault),
            FlashRegistry(self.vault, self.root / "flash-marks.json"),
        )
        self.cloud.on_logout_others, self.cloud.sign_out = self.rotation.start, self.rotation
        self.node = getattr(self, "node", "")
        self.cloud.this_station = lambda: self.node

    def _restart(self):
        self.restarts += 1

    def sync(self):
        """Sync, and restart as the program would, until nothing asks for a restart."""
        self.use()
        for _ in range(4):
            before = self.restarts
            self.cloud.syncNow()
            assert self.cloud.message == ""
            if self.cloud._soon.isActive():  # a camera arrived: its password comes at the next pass (3 s later)
                self.cloud._soon.stop()
                self.cloud.syncNow()
            if self.restarts == before:
                return
            self.boot()
        raise AssertionError("the station restarts again and again")

    def camera(self, name, host="192.168.1.10"):
        self.use()
        return self.devices.addDevice(name, "openipc", host, 554, "local", "")

    def names(self):
        return sorted(x["name"] for x in self.devices.items)

    def marks(self):
        return self.personal_dir(self.account.personId) / "map-marks.json"


@pytest.fixture
def pcs(tmp_path, local_cloud, monkeypatch):
    def make(name):
        return Pc(tmp_path / name, local_cloud.url, monkeypatch)

    return SimpleNamespace(make=make, cloud=local_cloud)


def camera_id(pc, name="Ніс"):
    return next(x["id"] for x in pc.devices.items if x["name"] == name)


def camera_password(pc, name="Ніс"):
    """The camera's own hidden password on this PC ('' when it has none)."""
    return pc.passwords.target(camera_id(pc, name), create=False)


def first_pc(pcs):
    one = pcs.make("one")
    one.camera("Ніс")
    assert one.account.createPerson("Сокіл", EMAIL, PASSWORD) == ""
    one.boot()
    one.marks().write_text('[{"name": "База"}]', encoding="utf-8")
    one.vault.put("station/ssh-key", b"k" * 32)
    assert len(one.passwords.target(camera_id(one))) == 20, "the camera's own hidden password"
    turn_on(one, pcs.cloud)
    assert one.vault.get("cloud/token-" + one.account.personId), "this PC stays signed in"
    one.sync()
    return one


def turn_on(pc, cloud):
    """«Увімкнути»: a new cloud account exists only once the letter's code is given."""
    pc.use()
    pc.cloud.enable(PASSWORD)
    assert pc.cloud.confirming and "Лист із кодом" in pc.cloud.message
    assert pc.cloud.state == "off", "no account before the code"
    pc.cloud.confirm("AAAAAAAA")
    assert "Код із листа" in pc.cloud.message and pc.cloud.confirming
    pc.cloud.confirm(cloud.mail_code())
    assert pc.cloud.message == "" and pc.cloud.state == "on" and not pc.cloud.confirming


def test_a_new_pc_gets_everything_and_neither_restarts_for_nothing(pcs):
    one = first_pc(pcs)
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    assert two.cloud.message == "" and two.restarts == 1
    two.boot()
    two.sync()
    assert two.account.callsign == "Сокіл" and two.account.email == EMAIL
    assert two.names() == ["Ніс"]
    assert [s["mode"] for s in two.account.servers] == ["local"]
    assert json.loads(two.marks().read_text(encoding="utf-8")) == [{"name": "База"}]
    assert two.vault.get("station/ssh-key") == b"k" * 32
    assert camera_password(two) == camera_password(one) != ""
    assert two.account.server_key() == one.account.server_key()
    before = one.restarts, two.restarts
    one.sync()
    two.sync()
    one.sync()
    assert (one.restarts, two.restarts) == before


def test_changes_spread_both_ways_and_deletions_too(pcs):
    one = first_pc(pcs)
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()

    one.camera("Хвіст", "192.168.1.11")
    two.camera("Крило", "192.168.1.12")
    one.sync()
    two.sync()
    one.sync()
    assert one.names() == two.names() == ["Крило", "Ніс", "Хвіст"]

    two.use()
    two.station.settings = {"osd": {"scale": 1.4}}
    lost = next(x["id"] for x in two.devices.items if x["name"] == "Крило")
    assert two.devices.archive(lost) and two.devices.deleteArchived(lost)
    two.sync()
    one.sync()
    assert one.station.settings == {"osd": {"scale": 1.4}}
    assert one.names() == two.names() == ["Ніс", "Хвіст"]


def test_nothing_is_applied_away_from_the_home_screen(pcs):
    one = first_pc(pcs)
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()
    one.camera("Хвіст", "192.168.1.11")
    one.sync()
    two.idle = False
    two.sync()
    assert two.names() == ["Ніс"] and "головному екрані" in two.cloud.status
    two.idle = True
    two.sync()
    assert two.names() == ["Ніс", "Хвіст"]


def test_offline_changes_nothing(pcs):
    one = first_pc(pcs)
    one.url = "http://127.0.0.1:1"
    one.boot()
    one.camera("Хвіст", "192.168.1.11")
    one.cloud.syncNow()
    assert one.cloud.state == "offline" and one.names() == ["Ніс", "Хвіст"]
    one.url = pcs.cloud.url
    one.boot()
    one.sync()
    assert one.cloud.state == "on"


def test_a_password_changed_on_one_pc_is_asked_on_the_other(pcs):
    one = first_pc(pcs)
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()
    assert one.cloud.changePassword(PASSWORD, "another long one") == ""
    assert one.account.password_ok("another long one")
    two.use()
    two.cloud.syncNow()
    assert two.cloud.state == "password"
    two.cloud.enable("another long one")
    assert two.cloud.message == "" and two.cloud.state == "on"
    assert two.account.password_ok("another long one")
    assert two.account.server_key() == one.account.server_key()


def test_a_key_store_that_is_empty_or_unreadable_is_not_called_a_new_password(pcs):
    """Bench 2.1.54: both said «Вхід на цьому ПК завершено з іншого ПК (новий пароль)»."""
    one = first_pc(pcs)
    one.boot()
    for name in [n for n in one.vault._api.items if "cloud/token-" in n]:
        del one.vault._api.items[name]
    assert one.cloud.state == "password"
    assert "іншого ПК" not in one.cloud.status and "немає збереженого входу" in one.cloud.status, one.cloud.status
    assert "пароль" in one.cloud.note

    def broken(target):
        raise SecretStoreUnavailable("Windows Credential Manager read failed (1312)")

    one.vault._api.get = broken
    assert one.cloud.state == "password"
    for said in (one.cloud.status, one.cloud.note):
        assert "сховище паролів" in said and "іншого ПК" not in said, said


def _no_sign_in(one):
    for name in [n for n in one.vault._api.items if "cloud/token-" in n]:
        del one.vault._api.items[name]


def _broken(*a):
    raise SecretStoreUnavailable("Windows Credential Manager failed (1312)")


def test_a_key_store_that_only_cannot_be_written_keeps_the_sign_in_until_the_station_closes(pcs):
    """The cloud took the right password, nothing was said and it was asked for ever."""
    one = first_pc(pcs)
    one.boot()
    _no_sign_in(one)
    one.vault._api.put = _broken
    one.cloud.enable(PASSWORD)
    assert one.cloud.state == "on" and one.cloud.current_session() is not None, one.cloud.status
    for said in (one.cloud.status, one.cloud.note):
        assert "не дає зберегти вхід" in said and "перезапуску" in said, said
    one.boot()  # the station started again: nothing was kept
    assert one.cloud.state == "password"


def test_a_key_store_that_cannot_be_read_or_written_answers_the_press(pcs):
    one = first_pc(pcs)
    one.boot()
    _no_sign_in(one)
    one.vault._api.put = one.vault._api.get = _broken
    one.cloud.enable(PASSWORD)
    assert one.cloud.state == "password" and one.cloud.current_session() is None
    assert "не дає зберегти вхід" in one.cloud.message and not one.cloud.busy, one.cloud.message


def test_a_broken_key_store_is_named_also_after_another_pc_ended_the_sign_in(pcs):
    one = first_pc(pcs)
    one.boot()
    one.cloud._session_over = True
    one.vault._api.get = one.vault._api.put = _broken
    for said in (one.cloud.status, one.cloud.note):
        assert "сховище паролів" in said, said


@pytest.mark.parametrize("broken, words", [(True, "сховище паролів"), (False, "введіть пароль акаунта")])
def test_a_password_is_not_changed_on_this_pc_alone_when_it_has_no_sign_in(pcs, broken, words):
    one = first_pc(pcs)
    if broken:
        one.vault._api.get = one.vault._api.put = _broken
    else:
        one.vault.delete("cloud/token-" + one.account.personId)
    said = one.cloud.changePassword(PASSWORD, "another long one")
    assert words in said and "Пароль не змінено" in said, said
    assert one.account.password_ok(PASSWORD), "the cloud still has this one"


@pytest.mark.parametrize("when", ["from the start", "after the keys were read", "no WireGuard yet"])
def test_joining_a_group_with_a_broken_key_store_says_so(pcs, when):
    """The station's own parts: CloudAccount's session, StationSshKey, HubToken, GroupRuntime's word of itself."""
    one = first_pc(pcs)
    one.boot()
    hub = FakeHub()
    if when == "no WireGuard yet":
        hub.own_key = lambda: ""
    pc_key, token = StationSshKey(one.vault, PC_KEY_NAME), meet.HubToken(one.vault)
    hub.direct_box = lambda: "b" * 32 if token.get() else ""
    runtime = SimpleNamespace(wireguard_hub=hub, _account=one.account, pc_key=pc_key, ssh_key=None)
    runtime._pc_ssh_key = lambda: GroupRuntime._pc_ssh_key(runtime)
    runtime._own_ssh_key = lambda: GroupRuntime._own_ssh_key(runtime)
    if when == "after the keys were read":
        assert pc_key.public_line() and token.get()
    one.vault._api.get = one.vault._api.put = _broken
    group = cloud_groups.CloudGroup("", one.cloud.current_session, None, run_async=False)
    group.this_station = lambda: GroupRuntime._this_station(runtime)
    reports = []
    assert group.joiner(hub).run("UH-ABCD-EFGH-JKLM", {}, lambda *a: reports.append(a)) == {"status": "failed"}
    assert reports[-1][1] == cloud_groups.TEXT["key store"], reports


def test_a_forgotten_password_by_letter_on_a_new_pc_brings_everything_back(pcs):
    one = first_pc(pcs)
    two = pcs.make("two")  # the old PC is gone: only the e-mail is left
    two.use()
    two.cloud.forgot(EMAIL)
    assert two.cloud.codeSent
    two.cloud.resetPassword(EMAIL, "AAAAAAAA", "brand new words")
    assert "Код із листа" in two.cloud.message and two.account.personId == ""
    two.cloud.resetPassword(EMAIL, pcs.cloud.mail_code(), "brand new words")
    assert two.cloud.message == "" and two.restarts == 1
    two.boot()
    two.sync()
    assert two.account.callsign == "Сокіл" and two.names() == ["Ніс"]
    assert camera_password(two) == camera_password(one) != ""
    assert two.vault.get("station/ssh-key") == b"k" * 32
    assert two.account.password_ok("brand new words")


def test_wrong_password_and_no_email(pcs):
    one = pcs.make("one")
    assert one.account.createPerson("Сокіл", "", PASSWORD) == ""
    one.cloud.enable(PASSWORD)
    assert "пошту" in one.cloud.message
    other = pcs.make("two")
    other.use()
    other.cloud.signIn(EMAIL, PASSWORD)
    assert other.cloud.message == "Пошта або пароль неправильні." and other.account.personId == ""


def test_an_account_made_before_the_cloud_goes_up_with_the_stations_own_password(pcs):
    """2026-12-22, the owner's station: an account made before the cloud (a password, no cloud link) and «Увійти» in
    «Акаунт». A password that is not the station's is said plainly; the station's own one asks for the letter's code,
    and the session is kept in the real key store's rules (it refused «cloud/…» before), so the PC stays signed in."""
    one = pcs.make("one")
    assert one.account.createPerson("Сокіл", EMAIL, PASSWORD) == ""
    assert one.cloud.state == "off" and one.cloud.note != ""
    one.cloud.enable("not the station's password")
    assert one.cloud.message.startswith("Це не пароль акаунта на цьому ПК") and not one.cloud.confirming
    one.cloud.enable(PASSWORD)
    assert one.cloud.confirming and one.vault.get("cloud/pending-" + one.account.personId)
    one.cloud.confirm(pcs.cloud.mail_code())
    assert one.cloud.message == "" and one.cloud.state == "on"
    one.boot()
    assert one.cloud.state == "on" and one.vault.get("cloud/token-" + one.account.personId)


def test_the_group_on_my_pc_is_joined_by_the_other_pc_and_stays_after_switching(pcs):
    import invite_code

    one = first_pc(pcs)
    hub_key = base64.b64encode(bytes(range(32))).decode("ascii")
    code = invite_code.make_wireguard(invite_code.new_wireguard_secret(), hub_key, ["192.0.2.7:51847"])
    assert one.account.createServer("owner", "Схід") == ""
    group_id = one.account.lastCreatedId
    one.cloud.data._invite = lambda: code
    assert one.account.switchTo(group_id)
    one.boot()
    one.cloud.data._invite = lambda: code
    one.sync()
    assert one.account.switchTo("main")
    one.boot()
    one.sync()
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()
    assert {s["id"]: s["mode"] for s in two.account.servers} == {"main": "local", group_id: "member"}
    one.sync()
    two.sync()
    assert {s["id"]: s["mode"] for s in one.account.servers} == {"main": "local", group_id: "owner"}


def test_a_forgotten_password_on_the_same_pc_keeps_its_data(pcs):
    one = first_pc(pcs)
    one.cloud.forgot(EMAIL)
    one.cloud.resetPassword(EMAIL, pcs.cloud.mail_code(), "brand new words")
    assert one.cloud.message == "" and one.cloud.state == "on" and one.restarts == 0
    assert one.account.password_ok("brand new words")
    one.sync()
    assert one.account.callsign == "Сокіл" and one.names() == ["Ніс"]


def joined(pcs, one=None):
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()
    return two


def test_a_station_with_its_own_keys_and_password_loses_none_of_them(pcs):
    one = first_pc(pcs)
    two = pcs.make("two")
    two.camera("Крило", "192.168.1.12")
    assert two.account.createPerson("Сокіл", EMAIL, PASSWORD) == ""
    two.boot()
    two.vault.put("station/ssh-key", b"m" * 32)
    wing = two.passwords.target(camera_id(two, "Крило"))
    two.marks().write_text('[{"name": "Своя"}]', encoding="utf-8")
    two.cloud.enable(PASSWORD)
    two.sync()
    assert two.vault.get("station/ssh-key") == b"k" * 32
    assert b"m" * 32 in two.vault.get("station/ssh-key-old")
    assert camera_password(two, "Крило") == wing
    assert (two.marks().parent / "map-marks.json.before-cloud").exists()
    one.sync()
    assert b"m" * 32 in one.vault.get("station/ssh-key-old")
    assert camera_password(one, "Крило") == wing
    assert one.names() == two.names() == ["Крило", "Ніс"]


def test_a_server_made_a_group_is_not_deleted_and_nobody_restarts_in_a_loop(pcs):
    one = first_pc(pcs)
    two = joined(pcs)
    one.use()
    main = one.account.cloud_entries()[0]["id"]
    one.account._person()["servers"][0].update(mode="owner", server={"name": "Група"})
    one.account._save()
    one.sync()  # no invite code yet: nothing is said about the server
    two.sync()
    assert [s["id"] for s in two.account.cloud_entries()] == [main]
    one.use()
    one.account.update_server_for(main, invite="ABC123")
    one.sync()
    two.sync()
    one.sync()
    two.sync()
    assert two.account.cloud_entries()[0]["mode"] == "member"
    assert one.account.cloud_entries()[0]["mode"] == "owner"


def test_after_a_reset_elsewhere_the_old_pc_asks_the_new_password_and_loses_nothing(pcs):
    one = first_pc(pcs)
    two = pcs.make("two")
    two.use()
    two.cloud.forgot(EMAIL)
    two.cloud.resetPassword(EMAIL, pcs.cloud.mail_code(), "brand new words")
    two.boot()
    two.sync()
    one.use()
    one.cloud.syncNow()
    assert one.cloud.state == "password"
    one.cloud.enable("brand new words")
    assert one.cloud.message == "" and one.cloud.state == "on"
    one.sync()
    assert one.vault.get("station/ssh-key") == b"k" * 32
    assert one.account.callsign == "Сокіл" and one.names() == ["Ніс"]
    two.sync()
    assert two.account.callsign == "Сокіл" and two.names() == ["Ніс"]


def test_syncing_a_camera_leaves_what_this_pc_knows_of_the_others(pcs):
    one = first_pc(pcs)
    two = joined(pcs)
    two.use()
    with two.devices._connect() as db:
        db.execute("UPDATE devices SET last_seen_address='10.0.0.7'")
    two.devices._load()
    one.camera("Хвіст", "192.168.1.11")
    one.sync()
    two.sync()
    two.use()
    with two.devices._connect() as db:
        rows = dict(db.execute("SELECT name,last_seen_address FROM devices"))
    assert rows == {"Ніс": "10.0.0.7", "Хвіст": ""}


def test_a_cloud_that_lost_the_account_gets_this_pcs_whole_copy_back(pcs):
    """Plan step 1: the cloud holds nothing for the account (a new worker, lost storage): the station makes the
    account again with its own password and the letter's code, and its whole copy goes up by itself."""
    from conftest import start_local_cloud

    one = first_pc(pcs)
    with start_local_cloud() as empty:
        one.url = empty.url
        one.boot()
        one.cloud.syncNow()
        assert one.cloud.state == "password" and "більше не має" in one.cloud.status
        one.cloud.enable("a wrong password")
        assert one.cloud.message.startswith("Це не пароль акаунта на цьому ПК") and not one.cloud.confirming
        one.cloud.enable(PASSWORD)
        assert one.cloud.confirming
        one.cloud.confirm(empty.mail_code())
        assert one.cloud.message == "" and one.cloud.state == "on"
        one.sync()
        two = Pc(one.root.parent / "two", empty.url, one.monkeypatch)
        two.use()
        two.cloud.signIn(EMAIL, PASSWORD)
        assert two.cloud.message == ""
        two.boot()
        two.sync()
        assert two.account.callsign == "Сокіл" and two.names() == ["Ніс"]
        assert camera_password(two) == camera_password(one) != ""
        assert json.loads(two.marks().read_text(encoding="utf-8")) == [{"name": "База"}]


def test_an_old_station_is_told_to_update(pcs, monkeypatch):
    import cloud_api

    one = first_pc(pcs)
    monkeypatch.setattr(cloud_api, "API", 0)
    one.cloud.syncNow()
    assert one.cloud.message == "Оновіть станцію: хмара вже не працює з цією версією."


def letters(cloud):
    with urllib.request.urlopen(cloud.url + "/__mail", timeout=10) as response:
        return len(json.load(response))


def test_offline_first_run_works_on_and_joins_the_cloud_by_itself(pcs):
    """Plan step 2: no internet at the first start — the account is made, the station works, and once online the
    letter's code is asked quietly; a restart in between sends no second letter."""
    one = pcs.make("one")
    one.url = "http://127.0.0.1:1"
    one.boot()
    one.camera("Ніс")
    assert one.account.createPerson("Сокіл", EMAIL, PASSWORD) == ""
    one.cloud.join(PASSWORD)
    assert one.cloud.state == "off" and one.cloud.message == "", "no internet is not an error"
    assert "Немає інтернету" in one.cloud.status and one.cloud.note == "", "quiet: nothing for the pilot to do"
    assert not one.cloud.confirming
    one.url = pcs.cloud.url
    one.boot()
    one.cloud.syncNow()  # the PC is online: the station goes on by itself
    assert one.cloud.confirming and "код із листа" in one.cloud.note
    sent = letters(pcs.cloud)
    one.boot()  # restarted before the code was typed
    one.cloud.syncNow()
    assert one.cloud.confirming and letters(pcs.cloud) == sent, "the same letter's code, no second letter"
    one.cloud.confirm(pcs.cloud.mail_code())
    assert one.cloud.state == "on" and one.cloud.note == "" and one.cloud.message == ""
    assert one.vault.get("cloud/pending-" + one.account.personId) is None, "the password is kept no longer"
    one.sync()
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()
    assert two.account.callsign == "Сокіл" and two.names() == ["Ніс"]
    for _ in range(2):  # signed in once: nothing is asked again after restarts
        two.boot()
        two.sync()
        assert two.cloud.state == "on" and two.cloud.note == ""


def test_an_account_that_exists_with_the_same_password_is_simply_joined(pcs):
    first_pc(pcs)
    two = pcs.make("two")
    assert two.account.createPerson("Інший", EMAIL, PASSWORD) == ""
    sent = letters(pcs.cloud)
    two.cloud.join(PASSWORD)
    assert two.cloud.state == "on" and letters(pcs.cloud) == sent, "no letter: the address is known"
    two.sync()
    assert two.account.callsign == "Сокіл", "the account's call sign"


def test_another_password_in_the_cloud_stops_and_asks(pcs):
    first_pc(pcs)
    two = pcs.make("two")
    assert two.account.createPerson("Інший", EMAIL, "not the same one") == ""
    two.cloud.join("not the same one")
    assert "з іншим паролем" in two.cloud.message and "пароль" in two.cloud.note
    two.cloud.syncNow()
    assert not two.cloud.busy and two.cloud.state == "off", "not retried by itself"


def create(pc, callsign, email, password):
    """«Створити акаунт» in the wizard: how it ended."""
    said = []
    pc.use()
    pc.cloud.created.connect(lambda *a: said.append(a))
    pc.cloud.create(callsign, email, password)
    assert len(said) == 1, "the window waits for exactly one answer"
    return said[0]


def test_a_used_email_is_said_at_once_and_nothing_is_made(pcs):
    """Owner 2026-12-31: the wizard asks the cloud before it makes an account on this PC."""
    first_pc(pcs)
    sent = letters(pcs.cloud)
    two = pcs.make("two")
    result, why = create(two, "Інший", EMAIL, "not the same one")
    assert result == "taken" and "вже є акаунт" in why and "У мене вже є акаунт" in why
    assert two.account.personId == "" and letters(pcs.cloud) == sent and not two.cloud.busy
    # the same password: that account comes here instead of a second one
    assert create(two, "Інший", EMAIL.upper(), PASSWORD) == ("arrived", "")
    assert two.restarts == 1 and letters(pcs.cloud) == sent
    two.boot()
    two.sync()
    assert two.account.callsign == "Сокіл" and two.names() == ["Ніс"]


def test_a_free_email_gets_one_letter_and_a_wrong_form_none(pcs):
    one = pcs.make("one")
    sent = letters(pcs.cloud)
    assert create(one, "", EMAIL, PASSWORD) == ("error", "Вкажіть позивний.")
    assert letters(pcs.cloud) == sent and one.account.personId == ""
    assert create(one, "Сокіл", EMAIL, PASSWORD) == ("made", "")
    assert one.cloud.confirming and "Лист із кодом" in one.cloud.message
    assert letters(pcs.cloud) == sent + 1, "one letter, not two"
    one.cloud.confirm(pcs.cloud.mail_code())
    assert one.cloud.state == "on" and one.cloud.message == ""


def test_a_second_account_with_a_free_or_a_used_email(pcs):
    """«＋ Додати акаунт» beside another account: the code of the one letter is asked after the restart into it."""
    one = first_pc(pcs)
    first = one.account.personId
    result, why = create(one, "Яструб", EMAIL, "not the same one")
    assert result == "taken" and "іншу пошту" in why, "signing in there brings only the first account of a station"
    assert one.account.personId == first and one.cloud.state == "on"
    assert one.account.person_problem("Яструб", EMAIL, PASSWORD) == "", "no such account was made"
    sent = letters(pcs.cloud)
    assert create(one, "Яструб", "two@example.com", PASSWORD) == ("made", "")
    assert one.account.personId == first and one.cloud.state == "on" and not one.cloud.confirming
    assert letters(pcs.cloud) == sent + 1
    assert not one.account.switchAccount(one.account.lastCreatedId, PASSWORD)
    one.boot()
    one.cloud.syncNow()
    assert one.account.callsign == "Яструб" and one.cloud.confirming and letters(pcs.cloud) == sent + 1
    one.cloud.confirm(pcs.cloud.mail_code())
    assert one.cloud.state == "on"


def test_a_new_account_without_internet_is_made_here_as_before(pcs):
    one = pcs.make("one")
    one.url = "http://127.0.0.1:1"
    one.boot()
    assert create(one, "Сокіл", EMAIL, PASSWORD) == ("made", "")
    assert one.account.callsign == "Сокіл" and not one.cloud.confirming and one.cloud.message == ""
    assert "Немає інтернету" in one.cloud.status
    one.url = pcs.cloud.url
    one.boot()
    one.cloud.syncNow()
    assert one.cloud.confirming, "it goes to the cloud by itself once online"


def refuse_with(monkeypatch, pc, action, failure):
    """The cloud refuses ``action`` so; the list grows with every try."""
    import cloud_api

    tries = []

    def refuse(*_):
        tries.append(1)
        raise failure if isinstance(failure, Exception) else cloud_api.CloudError(failure)

    monkeypatch.setattr(pc.cloud._client, action, refuse)
    return tries


@pytest.mark.parametrize("action", ["login", "signup"])
@pytest.mark.parametrize("failure", [ValueError("not an answer"), "server", "closed", "mail"])
def test_a_cloud_that_fails_never_holds_a_new_account(pcs, monkeypatch, action, failure):
    one = pcs.make("one")
    tries = refuse_with(monkeypatch, one, action, failure)
    assert create(one, "Сокіл", EMAIL, PASSWORD) == ("made", "")
    assert one.account.callsign == "Сокіл" and not one.cloud.busy and one.cloud.message
    assert len(tries) == 1, "not asked the same twice in a row"


@pytest.mark.parametrize("action", ["login", "signup"])
def test_too_many_tries_make_no_account(pcs, monkeypatch, action):
    """The cloud does not say then whether the e-mail is used: a wrong password typed ten times made a second one."""
    one = pcs.make("one")
    refuse_with(monkeypatch, one, action, "too many")
    result, why = create(one, "Сокіл", EMAIL, PASSWORD)
    assert result == "error" and "пізніше" in why and one.account.personId == ""


def test_a_pc_that_cannot_save_still_answers_the_window(pcs, monkeypatch):
    first_pc(pcs)

    def full(*_):
        raise OSError("disk full")

    two = pcs.make("two")
    monkeypatch.setattr(two.cloud, "_new_link", full)
    assert create(two, "Інший", EMAIL, PASSWORD) == ("arrived", "") and two.restarts == 1
    three = pcs.make("three")
    monkeypatch.setattr(three.cloud, "_arrive", full)
    result, why = create(three, "Інший", EMAIL, PASSWORD)
    assert result == "error" and "Не вдалося зберегти" in why and three.account.personId == ""


def test_a_cloud_that_hangs_lets_the_window_go_and_a_late_answer_changes_nothing(pcs, monkeypatch):
    import time

    import cloud_runtime

    one, jobs, said = pcs.make("one"), [], []
    one.use()
    monkeypatch.setattr(cloud_runtime, "ASK_MS", 50)
    monkeypatch.setattr(one.cloud, "_run_async", True)
    monkeypatch.setattr(one.cloud, "_worker", SimpleNamespace(submit=lambda job, gave_up=None: jobs.append(job)))
    one.cloud.created.connect(lambda *a: said.append(a))
    one.cloud.create("Сокіл", EMAIL, PASSWORD)
    assert said == [] and one.cloud.busy
    until = time.monotonic() + 5
    while not said and time.monotonic() < until:
        QCoreApplication.processEvents()
    assert said == [("made", "")] and not one.cloud.busy and one.account.callsign == "Сокіл"
    person = one.account.personId
    sent = letters(pcs.cloud)
    jobs[0]()  # the thread comes back
    assert letters(pcs.cloud) == sent, "no letter whose code would soon be replaced"
    QCoreApplication.processEvents()
    assert said == [("made", "")] and one.account.personId == person and not one.cloud.busy


def test_logout_on_all_other_pcs(pcs):
    """«Вийти на всіх інших ПК»: the other PC is signed out, a new password, new station keys and cameras' password
    for every PC of the account (the other PC gets them after the new password)."""
    one = first_pc(pcs)
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()
    old_key = one.vault.get("station/ssh-key")
    before_password = camera_password(one)
    assert one.cloud.logoutOthers("wrong one!", "brand new words") == "Поточний пароль неправильний."
    one.account.setInFlight(True)
    assert one.cloud.logoutOthers(PASSWORD, "brand new words") == "Під час польоту недоступно."
    one.account.setInFlight(False)
    assert one.cloud.logoutOthers(PASSWORD, "brand new words") == ""
    assert one.cloud.message.startswith("✓ Інші ПК вийшли")
    assert one.account.password_ok("brand new words") and one.cloud.state == "on"
    assert one.vault.get("station/ssh-key") != old_key
    assert one.rotation.state["left"] == ["Ніс"]
    one.sync()
    two.use()
    two.cloud.syncNow()
    assert two.cloud.state == "password" and "пароль" in two.cloud.note
    two.cloud.enable(PASSWORD)
    assert two.cloud.state == "password", "the old password opens nothing"
    two.cloud.enable("brand new words")
    assert two.cloud.state == "on"
    two.sync()
    assert two.vault.get("station/ssh-key") == one.vault.get("station/ssh-key")
    assert camera_password(two) == camera_password(one) != before_password, "a new one, on both PCs"


def in_the_group(pcs, monkeypatch):
    """The account on two PCs, both stations in its cloud group, the group's server on the second one."""
    import cloud_api
    import test_wireguard_hub as twh
    from cloud_groups import GroupClient
    from group_server import wg_node

    one, two = first_pc(pcs), pcs.make("two")
    one.node = wg_node(twh.key(1))
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    import meet

    client, session = GroupClient(pcs.cloud.url), one.cloud.current_session()
    # the test's own calls come as the first PC: the cloud gives a group only to a station that says which one it is
    secret = "s" * 40
    client.station = lambda: f"{wg_node(twh.key(1))}.{secret}"
    gid = client.create(session, "Альфа", "Сокіл")["id"]
    for n in (1, 2):
        said = {"node": wg_node(twh.key(n)), "wgKey": twh.key(n), "name": "ПК %d" % n}
        if n == 1:
            said.update(
                ssh="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "K" * 43, meet=meet.hub_id_for(twh.key(1), secret)
            )
        client.act(session, gid, "station", said)
    hub = {"node": wg_node(twh.key(9)), "key": twh.key(9), "endpoints": ["203.0.113.5:51847"], "addresses": {}}
    client.act(session, gid, "hub", hub)

    def nodes():
        session = one.cloud.current_session()
        return [s["node"] for m in client.read(session, gid)[1]["members"] for s in m["stations"]]

    assert len(nodes()) == 2 and cloud_api.API == 3
    return one, two, client, gid, hub, nodes


def test_logout_on_all_other_pcs_takes_their_stations_off_the_groups_first(pcs, monkeypatch):
    one, two, client, gid, hub, nodes = in_the_group(pcs, monkeypatch)
    asked = []
    one.rotation.follow(lambda groups, done: asked.append((groups, done)), lambda: False, lambda: "me")
    old_key = one.vault.get("station/ssh-key")
    one.use()
    assert one.cloud.logoutOthers(PASSWORD, "brand new words") == ""
    assert one.cloud.message.startswith("✓ Інші ПК вийшли")
    assert nodes() == [one.node], "only this PC's station stays"
    assert one.vault.get("station/ssh-key") == old_key, "the keys wait for the group's server"
    one.rotation._look()
    groups, done = asked[0]
    assert [(g["id"], g["name"], g["mine"], g["here"]) for g in groups] == [(gid, "Альфа", True, False)]
    done([])
    assert one.vault.get("station/ssh-key") != old_key and one.rotation.state["waits"] == ""


def test_a_new_password_by_letter_takes_the_other_stations_off_too(pcs, monkeypatch):
    one, two, client, gid, hub, nodes = in_the_group(pcs, monkeypatch)
    one.use()
    one.cloud.forgotPassword()
    one.cloud.newPassword(pcs.cloud.mail_code(), "brand new words")
    assert "✓ Новий пароль задано." in one.cloud.message and "вийшли з груп" in one.cloud.message
    assert nodes() == [one.node]


def test_a_pilot_with_a_group_code_registers_and_the_code_files_the_join(tmp_path, monkeypatch):
    """Owner 2026-12-22: the cloud keeps a list of e-mails (ACCOUNT_EMAILS), yet a pilot with a live group code makes
    an account (the letter's code still needed) and the same code then files the join request by itself."""
    import cloud_api
    from cloud_groups import GroupClient
    from conftest import start_local_cloud

    monkeypatch.setattr(cloud_api, "SCRYPT_N", 2**4)
    with start_local_cloud("--emails=owner@example.com") as cloud:
        owner = GroupClient(cloud.url)
        owner.signup("owner@example.com")
        session = owner.register("owner@example.com", cloud.mail_code(), PASSWORD)
        code = owner.create(session, "Альфа", "Сокіл")["code"]

        pilot = Pc(tmp_path / "pilot", cloud.url, monkeypatch)
        filed = []
        pilot.cloud.on_invite = filed.append
        assert pilot.account.createPerson("Грім", EMAIL, PASSWORD) == ""
        assert pilot.cloud.setInvite("UH-1") != "", "a code of a wrong shape is said at once"
        assert pilot.cloud.setInvite(code.lower()) == ""
        pilot.cloud.join(PASSWORD)
        assert pilot.cloud.confirming and "Лист із кодом" in pilot.cloud.message, "the list did not refuse him"
        pilot.boot()  # restarted before the letter's code: the invitation waits with the account
        pilot.cloud.on_invite = filed.append
        pilot.cloud.syncNow()
        pilot.cloud.confirm(cloud.mail_code())
        assert pilot.cloud.state == "on" and pilot.cloud.message == ""
        assert filed == [code], "the same code files the join request, once"

        stranger = Pc(tmp_path / "stranger", cloud.url, monkeypatch)
        assert stranger.account.createPerson("Чужий", "stranger@example.com", PASSWORD) == ""
        assert stranger.cloud.setInvite("UH-2222-3333-4444") == ""
        stranger.cloud.join(PASSWORD)
        assert "Код запрошення неправильний або вже не діє" in stranger.cloud.message
        assert stranger.cloud.state == "off"


def test_deleting_the_account_for_good_asks_the_password_and_clears_the_cloud_and_this_pc(pcs):
    import cloud_api

    one = first_pc(pcs)
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()
    client, left = cloud_api.CloudClient(pcs.cloud.url), []
    one.use()
    one.cloud.on_delete = lambda: lambda: left.append("groups")
    person = one.account.personId

    # Refused: nothing changes anywhere.
    assert one.cloud.deleteAccount("not the password") == "Пароль неправильний."
    one.account.setInFlight(True)
    assert one.cloud.deleteAccount(PASSWORD) == "Під час польоту недоступно."
    one.account.setInFlight(False)
    one.idle = False
    assert "завершіть" in one.cloud.deleteAccount(PASSWORD)
    one.account.othersFly = lambda: "Орел"  # over this PC, the group's server
    assert "летить Орел" in one.cloud.deleteAccount(PASSWORD), "before the cloud deletes anything"
    one.account.othersFly = lambda: ""
    one.idle = True
    one.cloud._client.url, url = "http://127.0.0.1:1", one.cloud._client.url
    assert one.cloud.deleteAccount(PASSWORD) == "" and "Немає зв’язку з хмарою" in one.cloud.message
    one.cloud._client.url = url
    assert one.account.personId == person and left == [] and client.login(EMAIL, PASSWORD)

    order, one.cloud.before_delete = [], lambda: "Зараз летить Орел."  # another group of the account
    assert one.cloud.deleteAccount(PASSWORD) == "" and one.cloud.message == "Зараз летить Орел."
    assert one.account.personId == person and left == [] and client.login(EMAIL, PASSWORD)
    one.cloud.before_delete = lambda: order.append("asked") or ""
    delete, one.cloud._client.delete_account = one.cloud._client.delete_account, lambda *a: order.append("deleted")
    one.cloud.before_leave = lambda: order.append("looked") or "Зараз летить Орел."  # began in those seconds
    token = one.vault.get("cloud/token-" + person)
    assert one.cloud.deleteAccount(PASSWORD) == "" and order == ["asked", "deleted", "looked"]
    assert one.cloud.message == "Акаунт у хмарі видалено, а з цього ПК ще ні. Зараз летить Орел."
    assert one.account.personId == person and left == [], "his network on this PC stays until he lands"
    one.cloud.before_leave, one.cloud.on_delete = lambda: "", lambda: lambda: "Станції ще не зняті."
    one.vault.put("cloud/token-" + person, token)
    assert one.cloud.deleteAccount(PASSWORD) == "" and one.account.personId == person, "the hub did not let them go"
    assert one.cloud.message == "Акаунт у хмарі видалено, а з цього ПК ще ні. Станції ще не зняті."
    one.cloud._client.delete_account, one.cloud.on_delete = delete, lambda: lambda: left.append("groups")
    one.vault.put("cloud/token-" + person, token)

    restarts = one.restarts
    asked = []
    one.account.restartRequested.connect(lambda: asked.append(1))
    assert one.cloud.deleteAccount(PASSWORD) == ""
    assert one.cloud.message == "✓ Акаунт видалено." and left == ["groups"] and asked == [1]
    assert one.vault.get("cloud/token-" + person) is None and one.restarts == restarts
    with pytest.raises(cloud_api.CloudError) as gone:
        client.login(EMAIL, PASSWORD)
    assert gone.value.code == "auth"
    one.boot()
    assert one.account.personId == "", "this PC has no account: the wizard"
    # The other PC keeps its copy and is told.
    two.use()
    two.cloud.syncNow()
    assert two.cloud.state == "password" and "більше не має цього акаунта" in two.cloud.status
    assert two.names() == ["Ніс"]


# --- «Забули пароль?» in «Акаунт» (2026-12-22): a letter's code and a new password in one step ------------------------
NEW = "brand new words"


def letter_kinds(pcs):
    with urllib.request.urlopen(pcs.cloud.url + "/__mail", timeout=10) as response:
        return [x["text"].split(" ")[2] for x in json.load(response)]  # «Код для нового…» / «Код для вашого…»


def test_a_forgotten_password_in_the_account_window_of_an_account_in_the_cloud(pcs):
    one = first_pc(pcs)
    two = joined(pcs)
    one.use()
    one.cloud.forgotPassword()
    assert one.cloud.forgotten and letter_kinds(pcs)[-1] == "нового" and EMAIL in one.cloud.status
    old = pcs.cloud.mail_code()
    one.cloud.newPassword(old, "short")
    assert "8 символів" in one.cloud.message
    one.cloud.newPassword("AAAAAAAA", NEW)
    assert "Код із листа" in one.cloud.message and one.cloud.forgotten
    one.cloud.forgotPassword()  # «Надіслати ще раз»: the old letter's code is no longer any good
    assert "не більше трьох на годину" in one.cloud.message
    one.cloud.newPassword(old, NEW)
    assert "Код із листа" in one.cloud.message
    assert one.account.password_ok(PASSWORD) and one.cloud.state == "on", "nothing changes before the cloud says yes"
    said = []
    one.cloud.passwordSet.connect(lambda: said.append(1))
    one.cloud.newPassword(pcs.cloud.mail_code(), NEW)
    assert not one.cloud.forgotten and said == [1] and "Новий пароль" in one.cloud.message
    assert one.account.password_ok(NEW) and not one.account.password_ok(PASSWORD)
    one.sync()
    assert one.cloud.state == "on" and one.names() == ["Ніс"] and one.restarts == 0
    two.use()
    two.cloud.syncNow()
    assert two.cloud.state == "password", "the other PC asks for the new password"
    two.cloud.enable(NEW)
    assert two.cloud.state == "on" and two.account.password_ok(NEW)


def test_a_forgotten_password_of_an_account_only_on_this_pc_puts_it_in_the_cloud(pcs):
    one = pcs.make("one")
    one.camera("Ніс")
    assert one.account.createPerson("Сокіл", EMAIL, PASSWORD) == ""
    one.boot()
    one.cloud.enable("not the station's password")
    assert one.cloud.message.startswith("Це не пароль акаунта на цьому ПК") and letter_kinds(pcs) == []
    one.cloud.forgotPassword()
    assert one.cloud.forgotten and not one.cloud.confirming and letter_kinds(pcs) == ["вашого"]
    one.cloud.newPassword("AAAAAAAA", NEW)
    assert "Код із листа" in one.cloud.message and one.cloud.state == "off" and one.account.password_ok(PASSWORD)
    one.cloud.newPassword(pcs.cloud.mail_code(), NEW)
    assert one.cloud.state == "on" and one.account.password_ok(NEW) and not one.cloud.forgotten
    one.sync()
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, NEW)
    two.boot()
    two.sync()
    assert two.names() == ["Ніс"]


def test_forgotten_while_the_first_letter_is_awaited_one_code_stays_good(pcs):
    one = pcs.make("one")
    assert one.account.createPerson("Сокіл", EMAIL, PASSWORD) == ""
    one.cloud.join(PASSWORD)
    assert one.cloud.confirming and "пароль лишається той" in one.cloud.status, "what the code is for is said"
    one.cloud.forgotPassword()
    assert one.cloud.forgotten and not one.cloud.confirming
    one.cloud.syncNow()  # the waiting account's own try sends no letter of its own meanwhile
    assert len(letter_kinds(pcs)) == 2
    one.cloud.cancelForgotten()
    assert one.cloud.confirming and not one.cloud.forgotten
    one.cloud.confirm(pcs.cloud.mail_code())
    assert one.cloud.state == "on" and one.account.password_ok(PASSWORD), "remembered after all"


def test_forgotten_on_a_pc_whose_account_is_in_the_cloud_from_another_one(pcs):
    first_pc(pcs)
    two = pcs.make("two")
    assert two.account.createPerson("Сокіл", EMAIL, "this one's own words") == ""
    two.boot()
    two.cloud.forgotPassword()
    assert two.cloud.forgotten and letter_kinds(pcs)[-1] == "нового"
    two.cloud.newPassword(pcs.cloud.mail_code(), NEW)
    two.sync()
    assert two.cloud.state == "on" and two.account.password_ok(NEW) and two.names() == ["Ніс"]


def test_forgotten_with_no_internet_or_in_flight_changes_nothing(pcs):
    one = first_pc(pcs)
    one.account.setInFlight(True)
    one.cloud.forgotPassword()
    assert not one.cloud.forgotten and "польоту" in one.cloud.message
    one.account.setInFlight(False)
    one.cloud.forgotPassword()
    code, client = pcs.cloud.mail_code(), one.cloud._client.url
    one.account.setInFlight(True)
    one.cloud.newPassword(code, NEW)
    assert "польоту" in one.cloud.message and one.account.password_ok(PASSWORD)
    one.account.setInFlight(False)
    one.cloud._client.url = "http://127.0.0.1:1"
    one.cloud.newPassword(code, NEW)
    assert one.cloud.message.startswith("Немає зв’язку з хмарою, тому пароль не змінено")
    assert one.cloud.forgotten and one.account.password_ok(PASSWORD)
    one.cloud._client.url = client
    one.cloud.newPassword(code, NEW)
    assert one.account.password_ok(NEW), "the same code, once the internet is back"
    one.cloud._client.url = "http://127.0.0.1:1"
    one.cloud.forgotPassword()
    assert not one.cloud.forgotten and "пароль не змінено" in one.cloud.message, "no letter: no form"


def test_an_e_mail_changed_after_the_password_opens_no_way_in(pcs):
    """The e-mail of an account outside the cloud is changed freely in «Акаунт»: a letter to it proves nothing."""
    one = pcs.make("one")
    assert one.account.createPerson("Сокіл", EMAIL, PASSWORD) == ""
    assert one.account.save("Сокіл", "stranger@example.com", "")
    one.cloud.forgotPassword()
    assert not one.cloud.forgotten and letter_kinds(pcs) == [] and "Пошту змінено" in one.cloud.message
    assert one.account.save("Сокіл", EMAIL, "")
    one.cloud.forgotPassword()
    assert one.cloud.forgotten
    assert one.account.save("Сокіл", "stranger@example.com", "")
    one.cloud.newPassword(pcs.cloud.mail_code(), NEW)
    assert one.account.password_ok(PASSWORD) and one.cloud.state == "off", "changed while the letter was awaited"


def test_forgotten_after_the_cloud_lost_the_account_makes_it_again(pcs):
    one = first_pc(pcs)
    client = one.cloud._client
    client.delete_account(client.login(EMAIL, PASSWORD), PASSWORD)
    one.cloud.forgotPassword()
    assert letter_kinds(pcs)[-1] == "вашого"
    one.cloud.newPassword(pcs.cloud.mail_code(), NEW)
    one.sync()
    assert one.cloud.state == "on" and one.account.password_ok(NEW) and one.names() == ["Ніс"]


# --- a lost or damaged local file is never the pilot's deletion (audit 2.1.48, S2) ------------------------------
def two_pcs(pcs):
    one = first_pc(pcs)
    one.camera("Хвіст", "192.168.1.11")
    one.sync()
    two = pcs.make("two")
    two.use()
    two.cloud.signIn(EMAIL, PASSWORD)
    two.boot()
    two.sync()
    assert one.names() == two.names() == ["Ніс", "Хвіст"]
    return one, two


@pytest.mark.parametrize("damage", ["missing", "empty", "garbage", "replaced by an empty database"])
def test_a_lost_database_never_deletes_the_cameras_on_the_other_pc(pcs, damage):
    import sqlite3

    one, two = two_pcs(pcs)
    db = one.root / "station.db"
    Path(str(db) + ".good").unlink(missing_ok=True)  # the worst case: no good copy either
    if damage == "missing":
        db.unlink()
    elif damage == "empty":
        db.write_bytes(b"")
    elif damage == "garbage":
        db.write_bytes(b"not a database" * 300)
    else:  # a healthy file with no cameras, as a tool or a hand could leave it: only the sudden drop gives it away
        with sqlite3.connect(db) as d:
            d.execute("DELETE FROM streams")
            d.execute("DELETE FROM devices")
        d.close()
    one.boot()
    assert one.names() == []
    one.sync()
    two.sync()
    assert two.names() == ["Ніс", "Хвіст"], "the other PC keeps its cameras"
    assert one.names() == ["Ніс", "Хвіст"], "and they come back here from the cloud"
    assert not one.devices.cloud_unsynced()
    one.sync()
    two.sync()
    assert one.names() == two.names() == ["Ніс", "Хвіст"]


def test_a_database_put_back_from_an_old_copy_takes_the_clouds_newer_state(pcs):
    import station_db

    one, two = two_pcs(pcs)
    db = one.root / "station.db"
    assert station_db.save_good(db)  # the copy: Ніс, Хвіст
    two.camera("Крило", "192.168.1.12")
    gone = camera_id(two, "Хвіст")
    assert two.devices.archive(gone) and two.devices.deleteArchived(gone)
    two.sync()
    one.sync()
    assert one.names() == ["Крило", "Ніс"]
    db.write_bytes(b"damaged" * 400)
    one.boot()
    assert one.devices.storage == "restored" and one.names() == ["Ніс", "Хвіст"]
    one.sync()
    two.sync()
    assert one.names() == two.names() == ["Крило", "Ніс"], "the old copy never undoes what the pilot did since"


def test_the_pilots_own_deletion_still_reaches_the_other_pc(pcs):
    one, two = two_pcs(pcs)
    gone = camera_id(one, "Хвіст")
    assert one.devices.archive(gone) and one.devices.deleteArchived(gone)
    one.sync()
    two.sync()
    assert one.names() == two.names() == ["Ніс"]


@pytest.mark.parametrize("text", ["", "[{\"name\": \"Ба", "\x00" * 40, "{}"])
def test_a_damaged_settings_file_is_not_sent_and_the_clouds_copy_comes_back(pcs, text):
    one, two = two_pcs(pcs)
    one.marks().write_text(text, encoding="utf-8")
    one.sync()
    two.sync()
    assert json.loads(two.marks().read_text(encoding="utf-8")) == [{"name": "База"}]
    assert json.loads(one.marks().read_text(encoding="utf-8")) == [{"name": "База"}]
    one.marks().unlink()
    one.sync()
    two.sync()
    assert json.loads(one.marks().read_text(encoding="utf-8")) == [{"name": "База"}]
    assert json.loads(two.marks().read_text(encoding="utf-8")) == [{"name": "База"}]


def lose(monkeypatch, name, arrives=True):
    """From now on this request's answer does not come. arrives: the cloud did it. → put it back as it was."""
    import cloud_api

    real = getattr(cloud_api.CloudClient, name)

    def lost(self, *a, **k):
        if arrives:
            real(self, *a, **k)
        raise cloud_api.Offline()

    monkeypatch.setattr(cloud_api.CloudClient, name, lost)
    return lambda: monkeypatch.setattr(cloud_api.CloudClient, name, real)


def follow(pc, client):
    """The key change over the station's real reading of its groups, as startup_cameras wires it."""
    from cloud_groups import CloudGroup

    pc.groups = CloudGroup(pc.url, pc.cloud.current_session, pc.root / "cloud-group.json", run_async=False)
    pc.groups._client = client
    pc.groups.this_station = lambda: {"node": pc.node}
    pc.rotation.follow(
        pc.groups.settled, lambda: pc.account.inFlight, lambda: pc.account.personId, pc.groups.unfinished
    )


def test_a_lost_answer_to_the_sign_out_is_finished_by_the_station_itself(pcs, monkeypatch):
    """The cloud signed the other PCs out and its answer did not come; the program is even started anew. The person
    only signs in with the new password: the keys change by themselves, once, after the group's server did its part."""
    one, two, client, gid, hub, nodes = in_the_group(pcs, monkeypatch)
    one.use()
    follow(one, client)
    old_key = one.vault.get("station/ssh-key")
    back = lose(monkeypatch, "change_password")
    assert one.cloud.logoutOthers(PASSWORD, "brand new words") == ""
    back()
    said = one.cloud.message
    assert "невідомо, чи змінився пароль" in said and "вона змінить сама" in said and "ще раз" not in said
    assert "brand" not in (one.root / "key-rotation.json").read_text(encoding="utf-8"), "no password is kept"
    one.boot()
    follow(one, client)
    assert "введіть новий пароль" in one.rotation.state["waits"]
    one.cloud.syncNow()
    assert one.cloud.state == "password"
    one.cloud.enable(PASSWORD)
    assert one.cloud.state == "password" and "введіть новий пароль" in one.rotation.state["waits"], "it is not that one"
    one.cloud.enable("brand new words")
    assert one.cloud.state == "on"
    QCoreApplication.processEvents()
    one.rotation._look()
    assert one.vault.get("station/ssh-key") == old_key and "прибирає" in one.rotation.state["waits"]
    assert nodes() == [one.node]
    # The group's server says it did its part. (Only that PC itself may say so: test_group_worker.mjs checks its word.)
    read = client.read

    def done(session, gid, since=-1):
        version, group = read(session, gid)
        group["hub"]["applied"] = group["passwordGen"]
        return version, group

    monkeypatch.setattr(client, "read", done)
    one.rotation._look()
    new_key = one.vault.get("station/ssh-key")
    assert new_key != old_key and one.rotation.state["waits"].startswith("УВАГА"), "its server is an own PC elsewhere"
    one.rotation._look()
    assert one.vault.get("station/ssh-key") == new_key and not one.rotation._timer.isActive(), "once"


def test_a_sign_out_that_never_reached_the_cloud_changes_nothing(pcs, monkeypatch):
    one = first_pc(pcs)
    old_key = one.vault.get("station/ssh-key")
    now = [1000]
    one.rotation._clock = lambda: now[0]
    back = lose(monkeypatch, "change_password", arrives=False)
    assert one.cloud.logoutOthers(PASSWORD, "brand new words") == ""
    back()
    one.cloud.syncNow()
    assert one.rotation.state["waits"], "the request may still be on its way"
    now[0] += 200
    one.cloud.syncNow()
    assert "не змінився" in one.cloud.message and one.rotation.state["waits"] == ""
    # … or the old password still opens the account
    back = lose(monkeypatch, "change_password", arrives=False)
    one.cloud.logoutOthers(PASSWORD, "brand new words")
    back()
    one.cloud.enable(PASSWORD)
    QCoreApplication.processEvents()
    assert one.rotation.state["waits"] == "" and one.vault.get("station/ssh-key") == old_key


def test_a_refused_sign_out_leaves_no_mark(pcs, monkeypatch):
    import cloud_api

    one = first_pc(pcs)
    for error in (cloud_api.CloudError("auth"), cloud_api.Offline(sent=False)):

        def refuse(self, *a, error=error, **k):
            assert one.rotation.state["waits"], "noted before the request goes out"
            raise error

        monkeypatch.setattr(cloud_api.CloudClient, "change_password", refuse)
        one.cloud.logoutOthers(PASSWORD, "brand new words")
        assert one.rotation.state["waits"] == ""


@pytest.mark.parametrize("letter_here", (True, False))
def test_the_old_password_set_anew_does_not_hide_a_done_sign_out(pcs, monkeypatch, letter_here):
    """The cloud signed the others out, its answer was lost, and the person sets the old password again by a letter."""
    import cloud_api

    one = first_pc(pcs)
    old_key = one.vault.get("station/ssh-key")
    back = lose(monkeypatch, "change_password")
    one.cloud.logoutOthers(PASSWORD, "brand new words")
    back()
    one.cloud.syncNow()
    assert one.cloud.state == "password"
    if letter_here:
        one.cloud.forgotPassword()
        one.cloud.newPassword(pcs.cloud.mail_code(), PASSWORD)
    else:
        client = cloud_api.CloudClient(pcs.cloud.url)
        client.forgot(EMAIL)
        client.reset(EMAIL, pcs.cloud.mail_code(), PASSWORD, "")
        one.cloud.enable(PASSWORD)
    QCoreApplication.processEvents()
    assert one.cloud.state == "on" and one.vault.get("station/ssh-key") != old_key
    assert one.rotation.state["waits"] == ""


def test_a_lost_letter_answer_with_the_known_password_is_finished_when_the_session_was_over(pcs, monkeypatch):
    import cloud_api

    one = first_pc(pcs)
    old_key = one.vault.get("station/ssh-key")
    client = cloud_api.CloudClient(pcs.cloud.url)
    client.change_password(client.login(EMAIL, PASSWORD), PASSWORD, "set on another pc")
    one.cloud.syncNow()
    assert one.cloud.state == "password"
    one.cloud.forgotPassword()
    back = lose(monkeypatch, "reset")
    one.cloud.newPassword(pcs.cloud.mail_code(), PASSWORD)
    back()
    one.cloud.enable(PASSWORD)
    QCoreApplication.processEvents()
    assert one.cloud.state == "on" and one.vault.get("station/ssh-key") != old_key


def test_a_lost_answer_to_a_password_by_letter_is_finished_too(pcs, monkeypatch):
    one = first_pc(pcs)
    old_key = one.vault.get("station/ssh-key")
    one.cloud.forgotPassword()
    back = lose(monkeypatch, "reset")
    one.cloud.newPassword(pcs.cloud.mail_code(), "brand new words")
    back()
    assert "невідомо, чи змінився пароль" in one.cloud.message
    one.cloud.enable("brand new words")
    QCoreApplication.processEvents()
    assert one.cloud.state == "on" and one.vault.get("station/ssh-key") != old_key
    # An answer that came with no group to leave changes no keys, as before.
    key = one.vault.get("station/ssh-key")
    one.cloud.forgotPassword()
    one.cloud.newPassword(pcs.cloud.mail_code(), "newer words here")
    QCoreApplication.processEvents()
    assert one.cloud.message.startswith("✓") and one.vault.get("station/ssh-key") == key
    assert one.rotation.state["waits"] == ""


def test_a_lost_answer_to_a_changed_password_is_not_said_as_nothing_changed(pcs, monkeypatch):
    one = first_pc(pcs)
    lose(monkeypatch, "change_password")
    assert one.cloud.changePassword(PASSWORD, "newer words here") == ""
    assert "невідомо, чи змінився пароль" in one.cloud.message and one.rotation.state["waits"] == ""
