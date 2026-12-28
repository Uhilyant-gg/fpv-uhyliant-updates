import json

import app_paths
import account as account_module
from account import AccountRuntime, valid_email
from changelog import HISTORY, Changelog
from version import VERSION

HUB_KEY = 'q8EDPH4Fs00QNRRzSdlsETdFkqaL6m0c5E7Qngyr4DA='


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
    assert (a.activeId, a.callsign, a.stationName) == ('main', 'Сокіл 7', 'Станція Схід')
    saved = json.loads(path.read_text(encoding='utf-8'))
    person = saved['accounts'][0]
    assert saved['active'] == person['id'] and person['email'] == 'sokil@example.com'
    assert [s['id'] for s in person['servers']] == ['main']


def test_an_account_is_a_pilot_with_a_password_and_its_own_servers(tmp_path):
    path = tmp_path / 'accounts.json'
    a = AccountRuntime(path)
    assert a.createPerson('Сокіл', 's@x.com', 'short') == 'Пароль має бути щонайменше з 8 символів.'
    assert a.createPerson('Сокіл', 's@x.com', 'sokil-pass') == ''
    assert a.lastCreatedId == a.personId
    assert a.activeId == 'main', 'the first account keeps the station data as its local server'
    assert [s['mode'] for s in a.servers] == ['local']
    assert a.createPerson('сокіл', '', 'other-pass') == 'Акаунт з таким позивним уже є на цій станції.'
    assert a.createPerson('Орел', 'o@x.com', 'orel-pass') == ''
    orel = a.lastCreatedId
    assert [x['callsign'] for x in a.accounts] == ['Сокіл', 'Орел'] and a.accounts[0]['active']
    assert next(x for x in a.accounts if x['id'] == orel)['serverCount'] == 0, 'a new account has no server'
    saved = path.read_text(encoding='utf-8')
    assert 'orel-pass' not in saved and 'sokil-pass' not in saved, 'only a hash is kept'
    restarts = []
    a.restartRequested.connect(lambda: restarts.append(1))
    assert a.switchAccount(orel, 'wrong-pass') == 'Пароль неправильний.' and restarts == []
    assert a.switchAccount(orel, 'orel-pass') == '' and restarts == [1]
    b = AccountRuntime(path)
    assert b.personId == orel and b.callsign == 'Орел' and b.servers == [] and not b.hasServer
    assert b.activeId == orel, 'an account without servers works in its own empty folder'
    assert b.createServer('local', '') == ''
    local = b.lastCreatedId
    assert [s['id'] for s in b.servers] == [local], 'the other account keeps its own list'
    assert not b.switchTo('main'), "another pilot's server needs that pilot's password"
    assert b.switchTo(local) and AccountRuntime(path).activeId == local


def test_group_servers_need_the_account_password_and_e_mail(tmp_path):
    import invite_code

    a = AccountRuntime(tmp_path / 'accounts.json')
    assert a.createLocal('Сокіл', '', '') == ''  # an account of 2.0.26: no password yet
    code = invite_code.make_wireguard(invite_code.new_wireguard_secret(), HUB_KEY, ['203.0.113.5:51847'])
    assert 'пошту' in a.createServer('member', code)
    a.save('Сокіл', 's@x.com', '')
    assert 'пароль' in a.createServer('member', code)
    assert a.setPassword('', 'sokil-pass') == ''
    key = a.server_key()
    assert len(key) == 32 and key == account_module.server_key('sokil-pass', 'S@x.com'), 'the same on every PC'
    assert a.createServer('member', code) == ''
    assert a.setPassword('wrong', 'new-pass-1') == 'Поточний пароль неправильний.'
    assert a.setPassword('sokil-pass', 'new-pass-1') == ''


def test_leaving_servers_keeps_the_account(tmp_path):
    path = tmp_path / 'accounts.json'
    a = AccountRuntime(path)
    a.createPerson('Сокіл', 's@x.com', 'sokil-pass')
    a.createServer('local', '')
    assert len(a.servers) == 2
    assert a.leave_all() and a.servers == []
    b = AccountRuntime(path)
    assert b.callsign == 'Сокіл' and b.servers == [] and b.personId != ''
    assert b.removePerson(b.personId, 'wrong') == 'Пароль неправильний.'
    assert b.removePerson(b.personId, 'sokil-pass') == ''
    assert AccountRuntime(path).needsSetup


def test_each_account_gets_its_personal_folder_from_its_last_server(tmp_path):
    path = tmp_path / 'accounts.json'
    sokil = {'id': 'p1', 'callsign': 'Сокіл', 'email': 's@x.com', 'kind': 'local', 'activeServer': 'b1'}
    sokil['servers'] = [{'id': 'main', 'mode': 'local'}, {'id': 'b1', 'mode': 'owner', 'server': {'name': 'Схід'}}]
    path.write_text(json.dumps({'active': 'p1', 'stationName': 'Ноутбук', 'accounts': [sokil]}), encoding='utf-8')
    (tmp_path / 'accounts' / 'b1').mkdir(parents=True)
    (tmp_path / 'accounts' / 'b1' / 'osd-presets.json').write_text('{"x": 1}', encoding='utf-8')
    registry = app_paths.prepare(path, tmp_path)
    assert app_paths.active_id(registry) == 'b1', 'the station opens where it was'
    a = AccountRuntime(path)
    assert [s['id'] for s in a.servers] == ['main', 'b1'] and a.activeId == 'b1'
    assert (tmp_path / 'people' / 'p1' / 'osd-presets.json').read_text(encoding='utf-8') == '{"x": 1}'
    assert (tmp_path / 'accounts' / 'b1' / 'osd-presets.json').exists(), 'copied, the old file stays'
    assert a.stationName == 'Ноутбук'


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
    assert a.createLocal('Сокіл', 'sokil@example.com', '') == ''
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
    assert saved['accounts'][0]['servers'][0]['deviceCount'] == 2


def test_a_joined_server_shows_its_owner_and_state(tmp_path):
    import invite_code

    path = tmp_path / 'accounts.json'
    a = AccountRuntime(path)
    a.createLocal('Орел', 'orel@example.com', '')
    code = invite_code.make_wireguard(invite_code.new_wireguard_secret(), HUB_KEY, ['203.0.113.5:51847'])
    assert a.createAccount('member', 'Орел', 'orel@example.com', '', code) == ''
    member = next(s for s in a.servers if s['mode'] == 'member')
    assert member['statusLabel'] == 'ще не під’єднано на цьому ПК' and member['owner'] == '', 'nobody was asked yet'
    a.update_server_for(member['id'], asked=True)
    assert next(s for s in a.servers if s['mode'] == 'member')['statusLabel'] == 'чекає схвалення власника'
    a.update_server_for(member['id'], status='approved', name='Захід', owner='Беркут')
    member = next(s for s in a.servers if s['mode'] == 'member')
    assert (member['name'], member['owner'], member['mine'], member['statusLabel']) == ('Захід', 'Беркут', False, '')


def test_the_backup_key_is_separate_from_the_group_key(tmp_path):
    a = AccountRuntime(tmp_path / 'accounts.json')
    assert a.createPerson('Сокіл', 's@x.com', 'sokil-pass') == ''
    assert a.backup_key() == account_module.backup_key('sokil-pass', 's@x.com')
    assert a.backup_key() != a.server_key() and a.server_key() not in a.backup_key()
    a.save('Сокіл', 'new@x.com', '')
    assert a.backup_key() == '', 'a key made for the old e-mail is not used'


def test_the_email_is_kept_in_lower_case_and_older_records_are_mended(tmp_path):
    path = tmp_path / 'accounts.json'
    a = AccountRuntime(path)
    assert a.createLocal('Сокіл', '  Sokil@Example.COM ', '') == ''
    assert a.email == 'sokil@example.com'
    assert a.save('Сокіл', 'Other@X.com', '')
    assert a.email == 'other@x.com'
    saved = json.loads(path.read_text(encoding='utf-8'))
    saved['accounts'][0]['email'] = ' Old@X.Com'
    path.write_text(json.dumps(saved), encoding='utf-8')
    assert AccountRuntime(path).email == 'old@x.com'
    assert account_module.norm_email(None) == ''
