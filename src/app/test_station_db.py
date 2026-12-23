"""A missing, empty or damaged station.db never stops the start (audit 2.1.48, S3)."""

import sqlite3
from contextlib import closing

import pytest

import devices as devices_module
import station_db


@pytest.fixture
def db(tmp_path, monkeypatch):
    folder = tmp_path / 'Користувач'  # a Cyrillic user folder
    folder.mkdir()
    monkeypatch.setattr(devices_module, 'DATA', folder)
    monkeypatch.setattr(devices_module, 'DB', folder / 'station.db')
    return folder / 'station.db'


def station(names=()):
    d = devices_module.Devices()
    for i, name in enumerate(names):
        d.addDevice(name, 'openipc', '192.168.1.%d' % (10 + i), 554, 'local', '')
    return d


def names(d):
    return sorted(x['name'] for x in d.items)


def with_good_copy(db):
    """A station that ran once with two cameras and was started again (the start keeps the good copy)."""
    station(['Ніс', 'Хвіст'])
    assert station_db.save_good(db)


DAMAGE = {
    'garbage': lambda db: db.write_bytes(b'this is not a database' * 100),
    'zero-filled': lambda db: db.write_bytes(bytes(db.stat().st_size)),
    'cut': lambda db: db.write_bytes(db.read_bytes()[:1500]),
    'empty': lambda db: db.write_bytes(b''),
    'missing': lambda db: db.unlink(),
}


def test_the_first_start_makes_a_database_and_says_nothing(db):
    d = station()
    assert d.storage == 'new' and d.storageNotice == '' and names(d) == []
    assert d.cloud_unsynced(), 'what a new file lacks is not a deletion'
    d = station()
    assert d.storage == 'ok' and d.storageNotice == ''


@pytest.mark.parametrize('kind', sorted(DAMAGE))
def test_a_damaged_database_is_put_back_from_the_last_good_copy(db, kind):
    with_good_copy(db)
    station_db.synced(db)
    DAMAGE[kind](db)
    d = station()
    assert d.storage == 'restored'
    assert names(d) == ['Ніс', 'Хвіст']
    assert 'справну копію' in d.storageNotice and d.cloud_unsynced()
    kept = [p.name for p in db.parent.glob('station.db.damaged-*')]
    assert bool(kept) == (kind not in ('missing',)), 'the damaged file is kept aside, never deleted'
    d.addDevice('Крило', 'openipc', '192.168.1.30', 554, 'local', '')
    again = station()
    assert again.storage == 'ok' and again.storageNotice == '', 'said once'
    assert names(again) == ['Крило', 'Ніс', 'Хвіст']


@pytest.mark.parametrize('kind', ['garbage', 'zero-filled', 'cut'])
def test_a_damaged_database_without_a_copy_starts_empty_and_says_so(db, kind):
    station(['Ніс', 'Хвіст'])
    DAMAGE[kind](db)
    d = station()
    assert d.storage == 'empty' and names(d) == []
    assert 'справної копії немає' in d.storageNotice and d.cloud_unsynced()
    assert list(db.parent.glob('station.db.damaged-*'))
    assert d.addDevice('Ніс', 'openipc', '192.168.1.10', 554, 'local', ''), 'the station works on'


def test_a_damaged_good_copy_is_not_used(db):
    with_good_copy(db)
    station_db.good_path(db).write_bytes(b'x' * 4096)
    db.write_bytes(b'y' * 4096)
    assert station().storage == 'empty'


def test_a_file_another_program_holds_does_not_stop_the_start(db, monkeypatch):
    with_good_copy(db)
    db.write_bytes(b'broken' * 500)
    monkeypatch.setattr(station_db, 'set_aside', lambda path, now=None: False)
    d = station()
    assert d.storage == 'restored' and names(d) == ['Ніс', 'Хвіст']
    assert db.read_bytes().startswith(b'broken'), 'the held file is left alone'


def test_only_the_newest_damaged_files_are_kept(db):
    for i in range(6):
        db.write_bytes(b'bad')
        assert station_db.set_aside(db, now=1_800_000_000 + i * 60)
    assert len(list(db.parent.glob('station.db.damaged-*'))) == station_db.KEEP_DAMAGED


def test_the_good_copy_is_whole_while_the_station_writes(db):
    d = station(['Ніс'])
    assert station_db.save_good(db)
    with closing(sqlite3.connect(station_db.good_path(db))) as copy:
        assert copy.execute('SELECT name FROM devices').fetchall() == [('Ніс',)]
    assert d.storage == 'new'


def test_the_home_screen_says_it_once_with_the_existing_message_window():
    from pathlib import Path

    text = (Path(__file__).parent / 'Main.qml').read_text(encoding='utf-8')
    at = text.index('running: (devicesModel.storageNotice || "") !== ""')
    assert 'backupFailurePopup.message = devicesModel.storageNotice;' in text[at : at + 300]
    for line in (station_db.RESTORED_TEXT, station_db.EMPTY_TEXT):
        assert line.endswith('.') and 'station.db' not in line and 'SQLite' not in line
