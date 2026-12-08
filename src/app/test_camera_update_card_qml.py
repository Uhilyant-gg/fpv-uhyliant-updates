"""Full app: a camera of ours on an older pinned-family build stays on the home card with «Оновити» and flight waits
(owner, 2026-12-07 «Б»)."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = r"""
import json, os, sqlite3, sys, time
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
        from PySide6.QtQml import QQmlEngine
        fly = one(window, 'cameraFly')
        context = QQmlEngine.contextForObject(fly)
        prep = context.contextProperty('cameraPrepare')
        add = context.contextProperty('cameraAdd')
        agent = root / 'uhagent'
        agent.write_bytes(b'agent')
        prep._binary = agent  # the agent's build may be missing here: the card only needs «there is one»
        prep._note_update('c1', {'family': 'uhyliant', 'from': '0.2.0-a1261e7', 'to': '0.2.1-b', 'label': 'Uhiles v0.2.1'})
        prep.changed.emit()
        app.processEvents()
        update = one(window, 'cameraUpdate')
        state = one(window, 'cameraPrepareState')
        assert state.property('visible') and state.property('text') == 'Є нова прошивка Uhiles v0.2.1 · Оновити', state.property('text')
        assert update.property('visible'), '«Оновити» on the card'
        assert not one(window, 'cameraFly').property('enabled'), 'flight waits for the update'
        shot = os.environ.get('UH_SCREENSHOT')
        if shot:
            window.resize(1100, 420)
            for _ in range(20):
                app.processEvents(); time.sleep(0.05)
            window.grabWindow().save(shot)
        update.clicked.emit()
        app.processEvents()
        assert add.property('updating') and add.property('phase') == 'confirm', add.property('phase')
        assert add.property('question') == 'Оновити прошивку камери до Uhiles v0.2.1?'
        assert window.findChild(QObject, 'cameraAddDialog') is not None
        add.close()
        app.processEvents()
        (root / 'home-connection-tested').write_text('ok')
        app.quit()
    return original_single_shot(delay, verify)
QTimer.singleShot = single_shot
import main
sys.argv = ['main.py', '--first-run-acceptance-smoke']
main.main()
assert (root / 'home-connection-tested').is_file(), 'interaction did not complete'
print('ok')
"""


def test_an_older_firmware_of_ours_offers_one_update_and_blocks_flight():
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"), LOCALAPPDATA=temp)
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
