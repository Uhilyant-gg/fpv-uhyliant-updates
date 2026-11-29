import json

from account import AccountRuntime
from changelog import HISTORY, Changelog
from version import VERSION


class Devices:
    changed = None

    def __init__(self, items):
        self.items = items


def test_account_is_local_and_kept(tmp_path):
    path = tmp_path / 'account.json'
    a = AccountRuntime(path, Devices([{'id': 'c1'}, {'id': 'c2', 'archived': 123}]))
    assert a.displayName == 'Пілот' and a.deviceCount == 1
    assert a.save('  Сокіл  7 ', 'Станція   Схід')
    b = AccountRuntime(path)
    assert (b.callsign, b.stationName) == ('Сокіл 7', 'Станція Схід')
    assert json.loads(path.read_text(encoding='utf-8'))['id'] == a._data['id']
    assert not b.cloudAvailable


def test_long_names_are_cut_and_broken_files_ignored(tmp_path):
    path = tmp_path / 'account.json'
    path.write_text('not json', encoding='utf-8')
    a = AccountRuntime(path)
    a.save('x' * 100, '')
    assert len(a.callsign) == 40


def test_whats_new_starts_with_this_version():
    assert HISTORY[0]['version'] == VERSION, 'add this version to changelog.py'
    assert Changelog().versions[0]['items']
