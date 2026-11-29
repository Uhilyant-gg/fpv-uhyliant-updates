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
