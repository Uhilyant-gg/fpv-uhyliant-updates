import json
import os

from PySide6.QtCore import QCoreApplication

import account as account_module
from data_transfer import DataTransfer, when_text
from station_backup import StationBackup, apply_pending
from test_station_backup import Devices

APP = QCoreApplication.instance() or QCoreApplication([])


class Account:
    def __init__(self, email='s@x.com', password='sokil-pass', station='Схід', servers=()):
        self.email, self.stationName, self.inFlight = email, station, False
        self.password = password
        self.key = account_module.backup_key(password, email) if password else ''
        self.restarts = []
        self.restartRequested = type('S', (), {'emit': lambda s: self.restarts.append(1)})()
        self._servers = [dict(x) for x in servers]

    @property
    def servers(self):
        return [{'id': x['id'], 'mode': x['mode'], 'name': x.get('name', '')} for x in self._servers]

    def entry(self, server_id):
        x = next(x for x in self._servers if x['id'] == server_id)
        return {'server': {'code': x.get('code', ''), 'name': x.get('name', '')}}

    def createServer(self, mode, code):
        self._servers.append({'id': 'n%d' % len(self._servers), 'mode': mode, 'code': code})
        return ''

    def rememberPassword(self, password):
        if password != 'right-pass':
            return False
        self.key = account_module.backup_key(password, self.email)
        return True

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
    (server / 'connections.json').write_text(json.dumps({'camera': {}}), encoding='utf-8')
    (personal / 'extra-windows.json').write_text('{"w": [1, 2]}', encoding='utf-8')
    assert transfer.summary == ['Пресети дрона: 1', 'OSD і попередження', 'Відеопресети станції', 'Розташування вікон']
    assert transfer.lockedSummary == ['🔒 Пристрої: 1']
    transfer.save()
    assert transfer.ok, transfer.message
    saved = list((tmp_path / 'docs' / 'FPV-Uhyliant').glob('FPV-Uhyliant-*.fub'))
    assert len(saved) == 1 and 'Схід' in saved[0].name
    wrapper = json.loads(saved[0].read_text(encoding='utf-8'))
    assert 'video-presets.json' in wrapper['settings']['files']['server'], 'settings are open'
    text = saved[0].read_text(encoding='utf-8')
    assert 'connections.json' not in text and '"camera"' not in json.dumps(wrapper['locked']), '🔒 part is locked'


def test_a_flash_drive_is_used_when_plugged_in(tmp_path):
    drive = tmp_path / 'usb'
    drive.mkdir()
    transfer, *_ = make(tmp_path, drives=lambda: [drive])
    transfer.save()
    assert transfer.ok and list((drive / 'FPV-Uhyliant').glob('*.fub'))


def test_without_the_key_the_password_is_asked_once(tmp_path):
    me = Account(password='')
    transfer, *_ = make(tmp_path, account=me)
    transfer.save()
    assert transfer.needsPassword and not transfer.ok
    transfer.saveWithPassword('wrong')
    assert not transfer.ok and 'неправильний' in transfer.message
    transfer.saveWithPassword('right-pass')
    assert transfer.ok and not transfer.needsPassword and me.key


def test_restore_shows_the_copy_keeps_the_current_state_and_restarts(tmp_path):
    me = Account(servers=[{'id': 'g', 'mode': 'member', 'code': 'AAAAA-BBBBB', 'name': 'Група Схід'}])
    transfer, devices, server, personal, clock = make(tmp_path, account=me)
    (personal / 'controller-actions.json').write_text('{"arm": 5}', encoding='utf-8')
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    (personal / 'controller-actions.json').write_text('{"arm": 7}', encoding='utf-8')
    me._servers = []
    clock.now += 3600
    transfer.chooseFile(path.as_uri())
    plan = transfer.plan
    assert plan['title'].startswith('Копія від') and 'станція «Схід»' in plan['title']
    assert plan['items'] == ['Кнопки пульта'] and plan['lock'] == 'open'
    assert plan['lockedItems'] == ['🔒 Пристрої: 1', '🔒 Сервери: Група Схід']
    assert devices.restored is None, 'nothing changes before the pilot confirms'
    transfer.restore()
    APP.processEvents()
    assert transfer.ok and devices.restored is not None and me.restarts == [1]
    assert [x['code'] for x in me._servers] == ['AAAAA-BBBBB'], 'the joined server comes back'
    assert transfer.undoAvailable, 'the state before the restore can be put back'
    assert apply_pending(server, personal) == 1
    assert json.loads((personal / 'controller-actions.json').read_text(encoding='utf-8')) == {'arm': 5}
    clock.now += 8 * 24 * 3600
    assert not transfer.undoAvailable, 'for 7 days'


def test_another_account_restores_the_settings_or_opens_the_lock_with_its_password(tmp_path):
    other = tmp_path / 'other'
    other.mkdir()
    source, *_ = make(other, account=Account('o@x.com', 'orel-pass-1', 'Захід'))
    source.save()
    path = next((other / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    transfer, devices, *_ = make(tmp_path)
    transfer.chooseFile(str(path))
    assert transfer.plan['lock'] == 'closed' and transfer.plan['email'] == 'o@x.com'
    transfer.unlock('wrong-password')
    assert transfer.plan['lock'] == 'closed' and 'не підходить' in transfer.message
    transfer.unlock('orel-pass-1')
    assert transfer.plan['lock'] == 'open' and 'Захід' in transfer.plan['title']


def test_only_the_settings_are_restored_without_the_password(tmp_path):
    other = tmp_path / 'other'
    other.mkdir()
    source, _, _, source_personal, _ = make(other, account=Account('o@x.com', 'orel-pass-1'))
    (source_personal / 'map-marks.json').write_text('[]', encoding='utf-8')
    source.save()
    path = next((other / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    transfer, devices, server, personal, _ = make(tmp_path)
    (server / 'connections.json').write_text('{"keep": {}}', encoding='utf-8')
    transfer.chooseFile(str(path))
    transfer.restore()
    assert transfer.ok and devices.restored is None, 'devices stay as they are'
    apply_pending(server, personal)
    assert (personal / 'map-marks.json').exists() and (server / 'connections.json').exists()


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
    assert me.backup_key() != me.server_key()
    assert transfer._backup.inspect_file(str(path), me.server_key())['lock'] == 'closed'


def test_an_older_copy_with_its_own_password_still_opens(tmp_path):
    transfer, devices, *_ = make(tmp_path)
    old = tmp_path / 'old.fub'
    assert StationBackup(Devices()).exportEncrypted(str(old), 'old-copy-pass')
    transfer.chooseFile(str(old))
    assert transfer.locked
    transfer.unlock('old-copy-pass')
    assert transfer.plan['items'][0] == 'Пристрої: 1' and transfer.plan['lock'] == 'none'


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


def test_a_damaged_settings_file_is_left_out_and_a_copy_of_a_wrong_shape_is_refused(tmp_path):
    transfer, devices, server, personal, _ = make(tmp_path)
    (personal / 'map-marks.json').write_text('[]', encoding='utf-8')
    # Cut short by a power loss: it is left out of the copy, saving (and so updates) still works.
    (personal / 'controller-actions.json').write_text('{broken', encoding='utf-8')
    transfer.save()
    assert transfer.ok, 'a damaged file never blocks a copy'
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    wrapper = json.loads(path.read_text(encoding='utf-8'))
    assert 'controller-actions.json' not in wrapper['settings']['files']['personal']
    assert 'controller-actions.json' not in wrapper['settings']['covered'], 'nor removed by its restore'
    # A file of a shape its module cannot read is refused on export as on restore.
    (personal / 'controller-actions.json').write_text('[]', encoding='utf-8')
    (personal / 'osd-presets.json').write_text('{"presets": null}', encoding='utf-8')
    path.unlink()
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    wrapper = json.loads(path.read_text(encoding='utf-8'))
    assert set(wrapper['settings']['files']['personal']) == {'map-marks.json'}
    wrapper['settings']['files']['personal']['controller-actions.json'] = []
    path.write_text(json.dumps(wrapper), encoding='utf-8')
    transfer.chooseFile(str(path))
    assert not transfer.plan, 'a copy a module could not read is refused as a whole'


def test_a_full_copy_removes_settings_it_does_not_have(tmp_path):
    from station_backup import stage_files

    server, personal = tmp_path / 's', tmp_path / 'p'
    personal.mkdir()
    (personal / 'controller-actions.json').write_text('{}', encoding='utf-8')
    (personal / 'extra-windows.json').write_text('{}', encoding='utf-8')
    stage_files(
        {'server': {}, 'personal': {'map-marks.json': []}},
        server,
        covered=['map-marks.json', 'controller-actions.json'],
    )
    apply_pending(server, personal)
    assert not (personal / 'controller-actions.json').exists() and (personal / 'map-marks.json').exists()
    assert (personal / 'extra-windows.json').exists(), 'a file the copy does not cover stays'


def test_an_interrupted_restore_never_removes_a_file_it_already_put_in_place(tmp_path):
    from station_backup import PENDING, stage_files

    server, personal = tmp_path / 's', tmp_path / 'p'
    stage_files(
        {'server': {'connections.json': {'restored': True}}, 'personal': {'map-marks.json': [1]}},
        server,
        covered=['connections.json', 'map-marks.json'],
    )
    # Power lost after the first file was moved.
    os.replace(server / PENDING / 'server' / 'connections.json', server / 'connections.json')
    apply_pending(server, personal)
    assert json.loads((server / 'connections.json').read_text(encoding='utf-8')) == {'restored': True}
    assert (personal / 'map-marks.json').exists() and not (server / PENDING).exists()


def test_a_locked_file_postpones_only_itself_and_never_stops_the_start(tmp_path, monkeypatch):
    import station_backup
    from station_backup import PENDING, stage_files

    server, personal = tmp_path / 's', tmp_path / 'p'
    stage_files({'server': {'connections.json': {'a': 1}}, 'personal': {'map-marks.json': [1]}}, server)
    real = os.replace

    def locked(src, dst):
        if str(dst).endswith('connections.json'):
            raise PermissionError('locked')
        return real(src, dst)

    monkeypatch.setattr(station_backup.os, 'replace', locked)
    assert apply_pending(server, personal) == 1
    assert (server / PENDING / 'server' / 'connections.json').exists(), 'tried again at the next start'
    monkeypatch.setattr(station_backup.os, 'replace', real)
    assert apply_pending(server, personal) == 1 and not (server / PENDING).exists()


def test_an_older_copy_never_removes_files_it_did_not_know(tmp_path):
    transfer, devices, server, personal, _ = make(tmp_path)
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    wrapper = json.loads(path.read_text(encoding='utf-8'))
    wrapper['settings'].pop('covered')  # a copy made before the copy said what it covers
    path.write_text(json.dumps(wrapper), encoding='utf-8')
    (personal / 'map-marks.json').write_text('[]', encoding='utf-8')
    transfer.chooseFile(str(path))
    transfer.restore()
    apply_pending(server, personal)
    assert (personal / 'map-marks.json').exists()


def test_saving_while_a_plan_is_shown_clears_the_plan(tmp_path):
    transfer, *_ = make(tmp_path)
    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    transfer.chooseFile(str(path))
    assert transfer.plan
    transfer.save()
    assert transfer.ok and not transfer.plan


class Passwords:
    """camera_passwords.CameraPasswords as the copy sees it."""

    def __init__(self):
        self.own = {'camera': 'Own23456'}
        self.restored = []
        self.changed_at = 0

    @property
    def count(self):
        return len(self.own)

    def export(self):
        return {'station': [{'p': 'Own23456', 'at': 1}], 'cameras': dict(self.own)}

    def restore(self, passwords):
        self.restored.append(dict(passwords))
        return len(passwords)

    def newest_change(self):
        return self.changed_at


def test_camera_passwords_only_in_the_locked_part_and_back_from_it(tmp_path):
    transfer, _, server, _, clock = make(tmp_path)
    passwords = Passwords()
    transfer.camera_passwords = transfer._backup.camera_secrets = passwords
    assert transfer.lockedSummary == ['🔒 Пристрої: 1', '🔒 Паролі камер: 1']

    transfer.make_automatic('daily')
    copy = next((server / 'automatic-backups' / 'full').glob('*.fub')).read_text(encoding='utf-8')
    assert 'Own23456' not in copy, 'a copy without the key never holds a password'

    transfer.save()
    path = next((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*.fub'))
    assert 'Own23456' not in path.read_text(encoding='utf-8'), 'encrypted'
    transfer.chooseFile(path.as_uri())
    transfer.restore()
    APP.processEvents()
    assert passwords.restored == [{'station': [{'p': 'Own23456', 'at': 1}], 'cameras': {'camera': 'Own23456'}}]


def test_a_new_password_makes_an_encrypted_copy_by_itself_or_a_reminder(tmp_path):
    transfer, _, _, _, clock = make(tmp_path)
    passwords = Passwords()
    transfer.camera_passwords = transfer._backup.camera_secrets = passwords
    assert not transfer.passwordsUnsaved
    passwords.changed_at = clock.now
    clock.now += 5
    transfer.passwords_changed()
    copies = list((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*автокопія.fub'))
    assert len(copies) == 1 and 'Own23456' not in copies[0].read_text(encoding='utf-8')
    assert not transfer.passwordsUnsaved

    passwords.changed_at = clock.now + 10
    clock.now += 20
    transfer._account.key = ''
    transfer.passwords_changed()
    assert transfer.passwordsUnsaved, 'no key on this PC: the home screen asks for a copy'
    transfer._account.key = transfer._account.server_key() and account_module.backup_key('sokil-pass', 's@x.com')
    transfer.save()
    assert transfer.ok and not transfer.passwordsUnsaved


def test_the_account_window_shows_the_copy_and_makes_one_on_request(tmp_path):
    # «Акаунт» → «Копія даних»: «немає» + a reminder while a password is in no copy; «Зробити копію» writes it.
    transfer, _, _, _, clock = make(tmp_path)
    passwords = Passwords()
    transfer.camera_passwords = transfer._backup.camera_secrets = passwords
    assert transfer.lockedCopy['needed'] and transfer.lockedCopy['at'] == 0, 'a password and never a copy'
    key = transfer._account.key
    transfer._account.key = ''
    assert 'пароль акаунта' in transfer.saveLockedCopy()
    assert transfer.lockedCopy['needed']
    transfer._account.key = key
    assert transfer.saveLockedCopy() == ''
    copy = transfer.lockedCopy
    assert not copy['needed'] and copy['at'] and copy['when']
    assert list((tmp_path / 'docs' / 'FPV-Uhyliant').glob('*автокопія.fub'))


def test_a_clock_set_back_does_not_stop_the_daily_copies(tmp_path):
    # Audit 2.1.48, L11: copies dated «in the future» stopped the daily copy until the clock caught up with them.
    transfer, _, server, _, clock = make(tmp_path)
    folder = server / 'automatic-backups' / 'full'
    for _ in range(7):
        transfer.dailyCheck()
        clock.now += 24 * 3600
    assert len(list(folder.glob('*.fub'))) == 7
    clock.now -= 30 * 24 * 3600  # the PC's battery died: the clock is a month back
    stamp = int(clock.now)
    transfer.dailyCheck()
    assert (folder / ('auto-%d-daily.fub' % stamp)).exists(), 'a copy is made today'
    transfer.dailyCheck()
    assert len(list(folder.glob('*.fub'))) == 7, 'once a day, the last seven kept'
    clock.now += 24 * 3600
    transfer.dailyCheck()
    assert (folder / ('auto-%d-daily.fub' % stamp)).exists(), 'and the new ones are not the first to go'
    assert (folder / ('auto-%d-daily.fub' % int(clock.now))).exists()
