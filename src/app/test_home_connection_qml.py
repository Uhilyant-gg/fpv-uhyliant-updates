"""Full app: a camera card enables "Fly" only after a reachable connection type is chosen."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = r"""
import json, sqlite3, sys, time
from pathlib import Path
from PySide6.QtCore import QObject, QSettings, QTimer
from PySide6.QtGui import QGuiApplication

root = Path(sys.argv[1])
db = root / 'FPV-Uhyliant' / 'station.db'
db.parent.mkdir(parents=True)
c = sqlite3.connect(db)
c.execute('CREATE TABLE devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,host TEXT NOT NULL,port INTEGER NOT NULL,connection TEXT NOT NULL,notes TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 0,identity_json TEXT NOT NULL DEFAULT "{}",last_observed_at INTEGER NOT NULL DEFAULT 0)')
c.execute('CREATE TABLE streams(id TEXT PRIMARY KEY,device_id TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,port INTEGER NOT NULL,path TEXT NOT NULL,protocol TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1)')
c.execute('INSERT INTO devices VALUES(?,?,?,?,?,?,?,?,?,?)', ('c1', 'Квадрик', 'OpenIPC', '192.168.1.10', 80, 'Network', '', 0, json.dumps({'onboardingState': 'ready', 'prepared': {'v': 1, 'password': 'own', 'agent': True, 'guard': True, 'video': True}}), 0))
c.execute('INSERT INTO streams VALUES(?,?,?,?,?,?,?,?)', ('s1', 'c1', 'Основний', 'main', 554, '/stream=0', 'rtsp', 1))
c.commit(); c.close()

import backend, updater_engine, connections_runtime, station_backup, traceback
# The firmware catalog is never read from the internet here; the card's «Оновити» follows the rows.
import types, openipc_firmware_acquisition as ofa
ofa.threading = types.SimpleNamespace(Thread=lambda **k: types.SimpleNamespace(start=lambda: None))
firmware_rows = []
ofa.device_rows = lambda devices, catalog, ready: list(firmware_rows)
# Changing a camera first makes an automatic backup, which needs the Windows secret store.
station_backup.StationBackup._protect_change = lambda self: True
original_station = backend.Station
backend.Station = lambda: original_station(QSettings(str(root / 'settings.ini'), QSettings.IniFormat))
updater_engine.Updater.check = lambda self: None
reachable = {'192.168.1.10': 7, '2001:db8::10': 55, 'fd80:56c2:e21c:0:199:9389:e92c:eee5': 41}
class FakeZeroTier:
    def snapshot(self):
        return {'service': 'ok', 'nodeId': 'a1b2c3d4e5', 'networks': {'8056c2e21c000001': {'status': 'OK', 'name': ''}},
                'peers': {'89e92ceee5': {'latency': 41, 'direct': True}}}
    def join(self, network):
        return True
runtimes = []
original_init = connections_runtime.ConnectionsRuntime.__init__
def init(self, *args, **kwargs):
    kwargs['prober'] = lambda host, port: reachable.get(host)
    kwargs['run_async'] = False
    kwargs['zerotier'] = FakeZeroTier()
    kwargs['listen'] = False
    kwargs['camera_setup'] = None
    kwargs['camera_inspect'] = None
    kwargs['binder'] = lambda port: {'state': 'grey', 'message': 'сіра адреса'}
    original_init(self, *args, **kwargs)
    runtimes.append(self)
connections_runtime.ConnectionsRuntime.__init__ = init

def find_all(item, name, found):
    if item.objectName() == name:
        found.append(item)
    for child in item.childItems():
        find_all(child, name, found)
    return found

def one(window, name):
    items = find_all(window.contentItem(), name, [])
    assert len(items) == 1, (name, len(items))
    return items[0]

original_single_shot = QTimer.singleShot
def single_shot(delay, callback):
    name = getattr(callback, '__name__', '')
    if name == 'quit' and delay == 0:
        return
    if name != 'show_home':
        return original_single_shot(delay, callback)
    def verify():
        try:
            check()
        except Exception:
            traceback.print_exc()
            QGuiApplication.instance().exit(1)
    def check():
        callback()
        app = QGuiApplication.instance()
        window = next(w for w in app.topLevelWindows() if w.objectName() == '' and w.property('connected') is not None and w.property('primaryDetached') is not None)
        app.processEvents()
        runtime = runtimes[0]
        runtime.refresh()
        app.processEvents()
        fly = one(window, 'cameraFly')
        update = one(window, 'cameraUpdate')
        assert not update.property('visible'), 'no «Оновити» while nothing newer is known'
        firmware_rows.append({'id': 'c1', 'state': 'needed', 'text': 'Є новіша: 2026-11-20'})
        from PySide6.QtQml import QQmlEngine
        acquisition = QQmlEngine.contextForObject(update).contextProperty('firmwareAcquisition')
        acquisition.changed.emit()
        app.processEvents()
        assert update.property('visible') and update.property('text') == 'Оновити', 'a newer firmware lights the card'
        no_zt = one(window, 'cameraNoZeroTier')
        assert not no_zt.property('visible'), 'nothing said while the camera was not looked at'
        runtime._addresses.setdefault('c1', {})['facts'] = {'ztInstalled': False}
        runtime.changed.emit()
        app.processEvents()
        assert no_zt.property('visible') and 'немає ZeroTier' in no_zt.property('text'), 'said, never a silent failure'
        runtime._addresses['c1'].pop('facts')
        runtime.changed.emit()
        app.processEvents()
        no_fc = one(window, 'cameraNoFc')
        assert no_fc.property('visible') and no_fc.property('text').startswith('⚠ Польотник не видно'), 'a warning, not a block'
        firmware_rows.clear()
        acquisition.changed.emit()
        app.processEvents()
        assert runtime.selected == {'c1': 'local'}, 'the connection that answers is chosen by itself'
        assert fly.property('enabled')
        assert one(window, 'connection-static').property('visible'), 'every kind is always shown'
        assert window.findChild(QObject, 'connectionMore') is None and not find_all(window.contentItem(), 'connectionMore', [])
        one(window, 'connection-static').clicked.emit()
        app.processEvents()
        assert not window.findChild(QObject, 'cameraSettingsDialog').property('visible'), 'no form: the station binds by itself'
        assert runtime.bindStatus['state'] == 'grey'
        assert runtime.statuses['c1']['static']['label'] == 'сіра адреса'

        cloud = one(window, 'connection-cloud')
        assert cloud.property('enabled')
        assert runtime.statuses['c1']['cloud']['label'] == 'вказати мережу'
        cloud.clicked.emit()
        app.processEvents()
        dialog = window.findChild(QObject, 'cameraSettingsDialog')
        assert dialog.property('visible'), 'ZeroTier IDs are asked for in the camera settings'
        window.findChild(QObject, 'cameraZtNetworkField').setProperty('text', '8056c2e21c000001')
        window.findChild(QObject, 'cameraZtNodeField').setProperty('text', 'bad')
        window.findChild(QObject, 'cameraSettingsSave').clicked.emit()
        app.processEvents()
        assert dialog.property('visible') and window.findChild(QObject, 'cameraSettingsError').property('text') != ''
        window.findChild(QObject, 'cameraZtNodeField').setProperty('text', '89e92ceee5')
        window.findChild(QObject, 'cameraSettingsSave').clicked.emit()
        app.processEvents()
        assert not dialog.property('visible')
        assert runtime.statuses['c1']['cloud']['label'] == '41 мс · напряму'
        one(window, 'connection-cloud').clicked.emit()
        app.processEvents()
        assert runtime.selected == {'c1': 'cloud'}
        assert one(window, 'cameraFly').property('enabled'), 'ZeroTier camera is reachable'
        fly = one(window, 'cameraFly')
        one(window, 'connection-local').clicked.emit()
        app.processEvents()
        assert runtime.selected == {'c1': 'local'}
        assert fly.property('enabled'), 'reachable local connection enables Fly'

        reachable.pop('192.168.1.10')
        runtime.refresh()
        app.processEvents()
        assert not fly.property('enabled'), 'unreachable selection disables Fly'

        one(window, 'connection-starlink').clicked.emit()
        app.processEvents()
        dialog = window.findChild(QObject, 'cameraSettingsDialog')
        assert dialog.property('visible'), 'an address is asked for first, in the camera settings'
        field = window.findChild(QObject, 'cameraStarlinkField')
        field.setProperty('text', 'not an address')
        window.findChild(QObject, 'cameraSettingsSave').clicked.emit()
        app.processEvents()
        assert dialog.property('visible')
        assert window.findChild(QObject, 'cameraSettingsError').property('text') != ''
        field.setProperty('text', '2001:db8::10')
        window.findChild(QObject, 'cameraNameField').setProperty('text', 'Квадрик 7')
        window.findChild(QObject, 'cameraSettingsSave').clicked.emit()
        app.processEvents()
        assert not dialog.property('visible')
        saved = json.loads((root / 'FPV-Uhyliant' / 'connections.json').read_text())
        assert saved['c1'].pop('chosen') in ('local', 'starlink', 'cloud'), 'the chosen connection is remembered'
        assert saved == {
            'c1': {'starlink': '2001:db8::10', 'starlinkSource': 'manual', 'ztNetwork': '8056c2e21c000001',
                   'ztNode': '89e92ceee5', 'ztSource': 'manual', 'pushPort': 5600}}
        names = [d['name'] for d in runtime._devices.items]
        assert names == ['Квадрик 7'], names
        assert runtime.statuses['c1']['starlink']['state'] == 'available'
        one(window, 'connection-starlink').clicked.emit()
        app.processEvents()
        assert runtime.selected == {'c1': 'starlink'}
        assert one(window, 'cameraFly').property('enabled'), 'the renamed card is rebuilt; look it up again'

        # The ⚙ of a camera that is not online (owner, 2026-12-05): when/where it was seen, the name, «В архів»,
        # «Видалити»; the rest comes back by itself when the camera answers again, also while the window is open.
        one(window, 'cameraSettings').clicked.emit()
        app.processEvents()
        visible = lambda name: window.findChild(QObject, name).property('visible')
        assert visible('cameraOnlineSettings') and not visible('cameraOfflineState')
        saved_reachable = dict(reachable)
        reachable.clear()
        runtime.refresh()
        app.processEvents()
        assert dialog.property('visible') and not visible('cameraOnlineSettings'), 'addresses, firmware, maintenance hidden'
        state = window.findChild(QObject, 'cameraOfflineState').property('text')
        assert state.startswith('Не в мережі · востаннє бачили ') and ' за адресою ' in state, state
        assert visible('cameraOfflineActions') and visible('cameraNameField')
        window.findChild(QObject, 'cameraDelete').clicked.emit()
        app.processEvents()
        assert visible('cameraDeleteRow') and not visible('cameraOfflineActions'), 'delete asks first'
        dialog.setProperty('confirmDelete', False)
        reachable.update(saved_reachable)
        runtime.refresh()
        app.processEvents()
        assert visible('cameraOnlineSettings') and not visible('cameraOfflineState'), 'back online: everything again'
        reachable.clear()
        runtime.refresh()
        app.processEvents()
        window.findChild(QObject, 'cameraNameField').setProperty('text', 'Квадрик 8')
        window.findChild(QObject, 'cameraSettingsSave').clicked.emit()
        app.processEvents()
        assert not dialog.property('visible') and [d['name'] for d in runtime._devices.items] == ['Квадрик 8']
        reachable.update(saved_reachable)
        runtime.refresh()
        app.processEvents()

        one(window, 'cameraSettings').clicked.emit()
        app.processEvents()
        assert dialog.property('visible')
        # «Обслуговування» (owner, 2026-12-05 «менше кнопок»): what is rarely needed, in the camera's ⚙.
        assert visible('cameraCheck') and visible('cameraReboot'), 'check and restart are here'
        assert not visible('cameraPrepareAgain'), 'only when «Підготовка» has ✗'
        assert visible('fcUartAudit') and visible('fcLinkManualToggle'), 'no flight controller found for this camera yet'
        window.findChild(QObject, 'cameraReboot').clicked.emit()
        app.processEvents()
        assert visible('cameraRebootRow'), 'it asks first'
        window.findChild(QObject, 'cameraArchive').clicked.emit()
        app.processEvents()
        assert not dialog.property('visible')
        devices = runtime._devices
        assert devices.homeItems == [] and [d['id'] for d in devices.archivedItems] == ['c1']
        assert find_all(window.contentItem(), 'cameraCard', []) == [], 'archived camera leaves the home screen'
        archive_button = one(window, 'homeArchive')
        archive_button.clicked.emit()
        app.processEvents()
        archive = window.findChild(QObject, 'archiveDialog')
        assert archive.property('visible')
        rows = find_all(archive.property('contentItem'), 'archiveRestore', [])
        assert len(rows) == 1
        rows[0].clicked.emit()
        app.processEvents()
        assert [d['id'] for d in devices.homeItems] == ['c1'] and devices.archivedItems == []
        assert len(find_all(window.contentItem(), 'cameraCard', [])) == 1

        # «Втрачено»: one confirmation, the archive opens with who/when; taking it back asks first.
        archive.close()
        devices.setActive('c1')
        lost_dialog = window.findChild(QObject, 'lostConfirm')
        assert lost_dialog.property('title') == 'Дрон втрачено?'
        lost_dialog.ask('c1', 'Кам')  # from «Підсумок польоту» (owner, 2026-12-08)
        app.processEvents()
        window.findChild(QObject, 'lostConfirmYes').clicked.emit()
        app.processEvents()
        assert [d['id'] for d in devices.archivedItems] == ['c1'] and devices.archivedItems[0]['lost']
        assert archive.property('visible'), 'the archive shows what was done'
        who = find_all(archive.property('contentItem'), 'archiveWho', [])[0].property('text')
        assert who.startswith('Втрачено'), who
        find_all(archive.property('contentItem'), 'archiveRestore', [])[0].clicked.emit()
        app.processEvents()
        assert devices.archivedItems != [], 'a lost camera is taken back only after a question'
        find_all(archive.property('contentItem'), 'archiveRestoreLostConfirm', [])[0].clicked.emit()
        app.processEvents()
        assert devices.archivedItems == []

        devices.archiveDevice('c1')
        app.processEvents()
        find_all(archive.property('contentItem'), 'archiveDelete', [])[0].clicked.emit()
        app.processEvents()
        assert devices.archivedItems != [], 'delete asks for confirmation first'
        find_all(archive.property('contentItem'), 'archiveDeleteConfirm', [])[0].clicked.emit()
        app.processEvents()
        assert devices.items == [], 'camera deleted from the archive'

        # «Підсумок польоту» (owner, 2026-12-08): verdict, causes, four tiles, «Втрачено» on the left; green = notice.
        archive.close()
        box = QQmlEngine.contextForObject(lost_dialog).contextProperty('blackBox')
        summary_popup = window.findChild(QObject, 'flightSummaryPopup')
        notice = window.findChild(QObject, 'flightOkNotice')
        import flight_verdict
        samples = [{'t': i, 'fps': 30, 'lost': False, 'armed': True} for i in range(60)]
        for i in range(20, 45):
            samples[i] = {'t': i, 'fps': 0, 'lost': True, 'armed': True, 'verdictCode': 'camera-unreachable'}
        events = [{'t': 31, 'time': '21:11:31', 'kind': 'camera-lost', 'data': {'host': 'h'}},
                  {'t': 50, 'time': '21:11:50', 'kind': 'camera-back', 'data': {'host': 'h', 'restarted': True, 'reason': 'watchdog'}}]
        verdict = flight_verdict.build(samples, events, '2026-12-08 21:11:00', 60)
        box._summary = {'camera': 'Кам', 'cameraId': 'c9', 'started': '2026-12-08 21:11:00', 'durationS': 60,
                        'outages': 1, 'lostS': 25, 'fpsAvg': 29.7, 'fpsMin': 7, 'latencyMaxMs': 16,
                        'verdict': {k: verdict[k] for k in ('level', 'title', 'causes', 'notice')}}
        box.changed.emit()
        box.finished.emit()
        app.processEvents()
        assert summary_popup.property('visible') and not notice.property('visible')
        content = summary_popup.property('contentItem')
        def item_texts(item, out):
            if isinstance(item.property('text'), str):
                out.append(item.property('text'))
            for sub in item.childItems():
                item_texts(sub, out)
            return out
        texts = item_texts(content, [])
        assert '⚠ Серйозні збої' in texts, texts
        assert '21:11 — камера зависла і перезапустилась сама (без відео 25 с)' in texts, texts
        assert len(find_all(content, 'flightSummaryTile', [])) == 4
        assert not any('Найбільші втрати' in t or 'Де обривався' in t for t in texts), texts
        lost_btn, close_btn = find_all(content, 'flightSummaryLost', [])[0], find_all(content, 'flightSummaryClose', [])[0]
        assert lost_btn.property('visible')
        x = lambda item: item.mapToItem(content, 0, 0).x()
        assert x(lost_btn) < x(find_all(content, 'flightSummaryOpen', [])[0]) < x(close_btn), '«Втрачено» left, «Закрити» right'
        assert find_all(content, 'flightSummaryJournal', []), 'both log buttons stay'
        close_btn.clicked.emit()
        app.processEvents()
        ok = flight_verdict.build(samples[:20], [], '2026-12-08 21:11:00', 480)
        box._summary = dict(box._summary, verdict={k: ok[k] for k in ('level', 'title', 'causes', 'notice')})
        box.changed.emit()
        box.finished.emit()
        app.processEvents()
        assert not summary_popup.property('visible') and notice.property('visible'), 'green: no window, a notice'
        assert window.findChild(QObject, 'flightOkNoticeText').property('text') == 'Політ 8 хв · без проблем'
        (root / 'home-connection-tested').write_text('ok')
        app.quit()
    return original_single_shot(delay, verify)
QTimer.singleShot = single_shot
import main
sys.argv = ['main.py', '--first-run-acceptance-smoke']
main.main()
assert (root / 'home-connection-tested').is_file(), 'interaction did not complete'
print('ok', flush=True)
import os; os._exit(0)
"""


def test_fly_needs_a_reachable_connection_choice():
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=temp)
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT, temp],
            cwd=str(Path(__file__).parent),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
