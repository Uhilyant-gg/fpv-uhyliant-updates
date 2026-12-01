import json

from PySide6.QtCore import QCoreApplication

import account as account_module
from data_transfer import DataTransfer, when_text
from station_backup import StationBackup, apply_pending
from test_station_backup import Devices

APP = QCoreApplication.instance() or QCoreApplication([])


class Account:
    def __init__(self, email='s@x.com', password='sokil-pass', station='Схід'):
        self.email, self.stationName, self.inFlight = email, station, False
        self.key = account_module.backup_key(password, email) if password else ''
        self.restarts = []
        self.restartRequested = type('S', (), {'emit': lambda s: self.restarts.append(1)})()

    def backup_key(self):
        return self.key

    def server_key(self):
        return account_module.server_key('sokil-pass', self.email)


class Presets:
    def load(self):
        return {'active': None, 'presets': [{'id': 'p1'}]}


class Clock:
    def __init__(self):
        self.now = 1_800_000_000

    def __call__(self):
        return self.now


def make(tmp, account=None, drives=lambda: []):
    server, personal = tmp / 'server', tmp / 'personal'
    server.mkdir(parents=True, exist_ok=True)
    personal.mkdir(parents=True, exist_ok=True)
    devices = Devices()
    devices.items = [{'id': 'camera'}, {'id': 'old', 'archived': 5}]
    backup = StationBackup(devices, server_dir=server, personal_dir=personal)
    clock = Clock()
    transfer = DataTransfer(
        backup,
        account or Account(),
        devices,
        Presets(),
        server,
        personal,
        drives=drives,
        documents=lambda: tmp / 'docs',
        clock=clock,
        restart_delay_ms=0,
    )
    return transfer, devices, server, personal, clock


def test_saving_needs_no_password_and_checks_the_file(tmp_path):
    transfer, _, server, personal, _ = make(tmp_path)
    (server / 'video-presets.json').write_text(json.dumps({'camera': {'a': 1}}), encoding='utf-8')
    (personal / 'extra-windows.json').write_text('{"w": [1, 2]}', encoding='utf-8')
    assert transfer.summary == [
        'Пристрої: 1',
        'Пресети дрона: 1',
        'OSD і попередження',
        'Відеопресети камер',
        'Розташування вікон',
    ]
    transfer.save()
    assert transfer.ok, transfer.message
    saved = list((tmp_path / 'docs' / 'FPV-Uhyliant').glob('FPV-Uhyliant-*.fub'))
    assert len(saved) == 1 and 'Схід' in saved[0].name
    text = saved[0].read_text(encoding='utf-8')
    assert 'video-presets' not in text and 's@x.com' in text, 'the content is encrypted; the e-mail is open'


def test_a_flash_drive_is_used_when_plugged_in(tmp_path):
    drive = tmp_path / 'usb'
    drive.mkdir()
    transfer, *_ = make(tmp_path, drives=lambda: [drive])
    assert transfer.suggestedFolder == str(drive / 'FPV-Uhyliant')
    transfer.save()
    assert transfer.ok and list((drive / 'FPV-Uhyliant').glob('*.fub'))


def test_no_key_means_a_plain_reason(tmp_path):
    transfer, *_ = make(tmp_path, account=Account(password=''))
    transfer.save()
    assert not transfer.ok and 'пароль' in transfer.message


def test_restore_shows_the_copy_keeps_the_current_state_and_restarts(tmp_path):
    me = Account()
    transfer, devices, server, personal, clock = make(tmp_path, account=me)
    (personal / 'controller-actions.json').write_text('{"arm": 5}', encoding='utf-8')
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    (personal / 'controller-actions.json').write_text('{"arm": 7}', encoding='utf-8')
    clock.now += 3600
    transfer.chooseFile(path.as_uri())
    assert transfer.plan['title'].startswith('Копія від') and 'станція «Схід»' in transfer.plan['title']
    assert transfer.plan['items'] == ['Пристрої: 1', 'Кнопки пульта']
    assert devices.restored is None, 'nothing changes before the pilot confirms'
    transfer.restore()
    APP.processEvents()
    assert transfer.ok and devices.restored is not None and me.restarts == [1]
    assert transfer.undoAvailable, 'the state before the restore can be put back'
    assert apply_pending(server, personal) == 1
    assert json.loads((personal / 'controller-actions.json').read_text(encoding='utf-8')) == {'arm': 5}
    clock.now += 8 * 24 * 3600
    assert not transfer.undoAvailable, 'for 7 days'


def test_a_copy_of_another_account_opens_with_its_password(tmp_path):
    other = tmp_path / 'other'
    other.mkdir()
    source, *_ = make(other, account=Account('o@x.com', 'orel-pass-1', 'Захід'))
    source.save()
    path = next((other / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    transfer, *_ = make(tmp_path)
    transfer.chooseFile(str(path))
    assert transfer.locked and transfer.lockedEmail == 'o@x.com' and not transfer.plan
    transfer.unlock('wrong-password')
    assert not transfer.plan and 'не підходить' in transfer.message
    transfer.unlock('orel-pass-1')
    assert 'Захід' in transfer.plan['title'] and transfer.lockedEmail == ''


def test_automatic_copies_daily_before_update_and_the_last_seven_kept(tmp_path):
    transfer, _, server, _, clock = make(tmp_path)
    assert transfer.lastAuto == {}
    transfer.dailyCheck()
    assert transfer.lastAuto['when'].startswith('сьогодні')
    transfer.dailyCheck()
    assert len(list((server / 'automatic-backups' / 'full').glob('*.fub'))) == 1, 'once a day'
    transfer.before_update()
    assert len(list((server / 'automatic-backups' / 'full').glob('*.fub'))) == 1, 'a fresh one is enough'
    for _ in range(10):
        clock.now += 24 * 3600
        transfer.dailyCheck()
    assert len(list((server / 'automatic-backups' / 'full').glob('*.fub'))) == 7
    transfer.chooseLastAuto()
    assert transfer.plan['source'] == 'auto'


def test_when_text():
    now = 1_800_000_000
    assert when_text(now - 60, now).startswith('сьогодні')
    assert '.' in when_text(now - 10 * 24 * 3600, now)


def test_the_copy_key_is_never_what_group_servers_see(tmp_path):
    me = Account()
    transfer, *_ = make(tmp_path, account=me)
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    backup = transfer._backup
    assert me.backup_key() != me.server_key()
    assert backup.inspectEncryptedImport(str(path), me.server_key()) == {}, 'a group server cannot open it'


def test_an_older_copy_with_its_own_password_still_opens(tmp_path):
    transfer, devices, *_ = make(tmp_path)
    old = tmp_path / 'old.fub'
    assert StationBackup(Devices()).exportEncrypted(str(old), 'old-copy-pass')
    transfer.chooseFile(str(old))
    assert transfer.locked and transfer.lockedEmail == ''
    transfer.unlock('old-copy-pass')
    assert transfer.plan['items'][0] == 'Пристрої: 1'


def test_nothing_is_restored_without_a_copy_of_the_current_state(tmp_path):
    me = Account()
    transfer, devices, server, *_ = make(tmp_path, account=me)
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    transfer.chooseFile(str(path))
    (server / 'automatic-backups').write_text('not a folder', encoding='utf-8')
    transfer.restore()
    assert not transfer.ok and devices.restored is None and transfer.plan, 'the plan stays for another try'
    assert me.restarts == []


def test_an_update_waits_for_its_copy_and_startup_survives_a_bad_folder(tmp_path):
    transfer, _, server, *_ = make(tmp_path)
    (server / 'automatic-backups').write_text('not a folder', encoding='utf-8')
    transfer.dailyCheck()  # never raises
    assert transfer.before_update() is False
    nokey, *_ = make(tmp_path / 'n', account=Account(password=''))
    assert nokey.before_update() is True, 'without the key the update is not held'


def test_the_undo_copy_survives_many_copies(tmp_path):
    transfer, _, server, _, clock = make(tmp_path)
    assert transfer.make_automatic('restore')
    for _ in range(9):
        clock.now += 3600
        transfer.make_automatic('update')
    names = [p.name for p in (server / 'automatic-backups' / 'full').glob('*.fub')]
    assert len(names) == 7 and any(n.endswith('-restore.fub') for n in names) and transfer.undoAvailable


def test_a_settings_file_of_a_wrong_shape_refuses_the_copy_and_a_broken_one_stops_saving(tmp_path):
    transfer, devices, server, personal, _ = make(tmp_path)
    (personal / 'controller-actions.json').write_text('[]', encoding='utf-8')
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    transfer.chooseFile(str(path))
    assert not transfer.plan, 'a copy a module could not read is refused as a whole'
    (personal / 'controller-actions.json').write_text('{broken', encoding='utf-8')
    transfer.save()
    assert not transfer.ok, 'never a partial copy'


def test_a_full_copy_removes_settings_it_does_not_have(tmp_path):
    from station_backup import stage_files

    server, personal = tmp_path / 's', tmp_path / 'p'
    personal.mkdir()
    (personal / 'controller-actions.json').write_text('{}', encoding='utf-8')
    stage_files({'server': {}, 'personal': {'map-marks.json': []}}, server)
    apply_pending(server, personal)
    assert not (personal / 'controller-actions.json').exists() and (personal / 'map-marks.json').exists()


def test_saving_while_a_plan_is_shown_clears_the_plan(tmp_path):
    transfer, *_ = make(tmp_path)
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    transfer.chooseFile(str(path))
    assert transfer.plan
    transfer.save()
    assert transfer.ok and not transfer.plan
