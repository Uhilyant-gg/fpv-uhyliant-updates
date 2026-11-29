import json

import app_paths
from account import AccountRuntime, valid_email
from changelog import HISTORY, Changelog
from version import VERSION


class Devices:
    changed = None

    def __init__(self, items):
        self.items = items


def test_first_account_keeps_the_station_data_without_restart(tmp_path):
    path = tmp_path / 'accounts.json'
    a = AccountRuntime(path, Devices([{'id': 'c1'}, {'id': 'c2', 'archived': 123}]))
    restarts = []
    a.restartRequested.connect(lambda: restarts.append(1))
    assert a.needsSetup and a.deviceCount == 1
    assert a.createLocal('', '', '') == 'Вкажіть позивний.'
    assert a.createLocal('Сокіл', 'bad', '') == 'Пошта виглядає неправильно.'
    assert a.createLocal('  Сокіл  7 ', 'sokil@example.com', 'Станція  Схід') == ''
    assert not a.needsSetup and restarts == []
    assert (a.activeId, a.callsign, a.stationName, a.modeLabel) == ('main', 'Сокіл 7', 'Станція Схід', 'Локально')
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['active'] == 'main' and saved['accounts'][0]['email'] == 'sokil@example.com'


def test_another_account_gets_its_own_data_and_restarts(tmp_path):
    path = tmp_path / 'accounts.json'
    a = AccountRuntime(path)
    a.createLocal('Сокіл', '', '')
    restarts = []
    a.restartRequested.connect(lambda: restarts.append(1))
    assert a.createLocal('Орел', '', '') == ''
    assert restarts == [] and a.activeId == 'main', 'stays on the current account until switched'
    other = a.lastCreatedId
    assert a.switchTo(other) and restarts == [1]
    registry = app_paths.read_registry(path)
    assert other != 'main' and app_paths.active_id(registry) == other
    assert app_paths.account_data(other, tmp_path) == tmp_path / 'accounts' / other
    assert app_paths.settings_application(other) == 'FPV-Uhyliant-' + other
    b = AccountRuntime(path)
    assert b.activeId == other and b.callsign == 'Орел'
    assert [x['active'] for x in b.accounts] == [False, True]
    assert b.switchTo('main') and restarts == [1]
    assert AccountRuntime(path).activeId == 'main'


def test_unknown_or_bad_active_account_falls_back_to_main(tmp_path):
    assert app_paths.active_id({'active': '../x', 'accounts': [{'id': '../x'}]}) == 'main'
    assert app_paths.active_id({'active': 'abc', 'accounts': []}) == 'main'
    assert app_paths.account_data('main', tmp_path) == tmp_path


def test_email_check():
    assert valid_email('') and valid_email('a.b@mail.com')
    assert not valid_email('a@b') and not valid_email('no at.com')


def test_whats_new_starts_with_this_version():
    assert HISTORY[0]['version'] == VERSION, 'add this version to changelog.py'
    assert Changelog().versions[0]['items']


def test_servers_list_names_owners_and_cameras(tmp_path):
    path = tmp_path / 'accounts.json'
    devices = Devices([{'id': 'c1'}, {'id': 'c2'}, {'id': 'c3', 'archived': 1}])
    a = AccountRuntime(path, devices)
    assert a.createLocal('Сокіл', '', '') == ''
    assert a.createAccount('owner', 'Сокіл', 'sokil@example.com', '', 'Схід') == ''
    owner_id = a.lastCreatedId
    a.update_server_for(owner_id, status='approved')
    a._devices_changed()  # the active account remembers its cameras
    servers = {s['id']: s for s in a.servers}
    assert servers['main']['name'] == 'Локально — лише ця станція'
    assert servers['main']['active'] and servers['main']['deviceCount'] == 2
    assert servers[owner_id]['name'] == 'Схід' and servers[owner_id]['owner'] == 'Сокіл'
    assert servers[owner_id]['mine'] and not servers[owner_id]['active']
    assert servers[owner_id]['deviceCount'] == 0
    saved = json.loads(path.read_text(encoding='utf-8'))
    assert saved['accounts'][0]['deviceCount'] == 2


def test_a_joined_server_shows_its_owner_and_state(tmp_path):
    import invite_code

    path = tmp_path / 'accounts.json'
    a = AccountRuntime(path)
    a.createLocal('Сокіл', '', '')
    code = invite_code.make('8056c2e21c000001', invite_code.new_secret())
    assert a.createAccount('member', 'Орел', 'orel@example.com', '', code) == ''
    member = next(s for s in a.servers if s['mode'] == 'member')
    assert member['statusLabel'] == 'чекає схвалення власника' and member['owner'] == ''
    a.update_server_for(member['id'], status='approved', name='Захід', owner='Беркут')
    member = next(s for s in a.servers if s['mode'] == 'member')
    assert (member['name'], member['owner'], member['mine'], member['statusLabel']) == ('Захід', 'Беркут', False, '')
