"""Full app: a camera card enables "Fly" only after a reachable connection type is chosen."""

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
from PySide6.QtQml import QQmlEngine
import shiboken6

root = Path(sys.argv[1])
db = root / 'FPV-Uhyliant' / 'station.db'
db.parent.mkdir(parents=True)
c = sqlite3.connect(db)
c.execute('CREATE TABLE devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,host TEXT NOT NULL,port INTEGER NOT NULL,connection TEXT NOT NULL,notes TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 0,identity_json TEXT NOT NULL DEFAULT "{}",last_observed_at INTEGER NOT NULL DEFAULT 0)')
c.execute('CREATE TABLE streams(id TEXT PRIMARY KEY,device_id TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,port INTEGER NOT NULL,path TEXT NOT NULL,protocol TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1)')
import firmware_pin  # a camera on Uhiles prepared by this station: nothing to wait for
PREPARED = {'v': 3, 'password': 'key', 'agent': True, 'guard': True, 'video': True, 'flash': {'trust': 'own'}, 'fw': firmware_pin.TAG}
c.execute('INSERT INTO devices VALUES(?,?,?,?,?,?,?,?,?,?)', ('c1', 'Квадрик', 'OpenIPC', '192.168.1.10', 80, 'Network', '', 0, json.dumps({'onboardingState': 'ready', 'prepared': PREPARED}), 0))
c.execute('INSERT INTO streams VALUES(?,?,?,?,?,?,?,?)', ('s1', 'c1', 'Основний', 'main', 554, '/stream=0', 'rtsp', 1))
c.commit(); c.close()

import backend, camera_prepare, updater_engine, connections_runtime, station_backup, traceback
# Changing a camera first makes an automatic backup, which needs the Windows secret store.
station_backup.StationBackup._protect_change = lambda self: True
original_station = backend.Station
backend.Station = lambda: original_station(QSettings(str(root / 'settings.ini'), QSettings.IniFormat))
updater_engine.Updater.check = lambda self: None
# The station's own look at the camera (3 s after the start, half a second after a change) took the camera over in the middle
# of the test when the runner was slow (windows runs 52295046513 and later): here the test itself plays its answers.
camera_prepare.CameraPreparation.check = lambda self: None
reachable = {'192.168.1.10': 7, '2001:db8::10': 55}
runtimes = []
original_init = connections_runtime.ConnectionsRuntime.__init__
def init(self, *args, **kwargs):
    kwargs['prober'] = lambda host, port: reachable.get(host)
    kwargs['run_async'] = False
    kwargs['listen'] = False
    kwargs['camera_setup'] = None
    kwargs['camera_inspect'] = None
    kwargs['binder'] = lambda port: {'state': 'grey', 'message': 'сіра адреса'}
    original_init(self, *args, **kwargs)
    self._knocks._keep_s = 0  # every look knocks: the test turns the camera off and on between looks
    runtimes.append(self)
connections_runtime.ConnectionsRuntime.__init__ = init
# «Just started» is a state, not a speed: the window of real seconds a camera stays «checking» ran out before the first
# look on a busy Windows runner (the card said «offline»). The test turns the camera on and off by itself.
connections_runtime.PRESENCE_WINDOW_S = 600.0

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
def single_shot(delay, *call):  # with or without the object it belongs to
    callback = call[-1]
    name = getattr(callback, '__name__', '')
    if name == 'quit' and delay == 0:
        return
    if name != 'show_home':
        return original_single_shot(delay, *call)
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
        # Just started (2.1.31 bug: every camera looked online): not heard yet = grey, no ▶, not folded away.
        runtime.changed.emit()
        app.processEvents()
        assert runtime.presence == {'c1': 'checking'}
        assert not one(window, 'cameraFly').property('enabled'), 'no flight before the camera answers'
        assert one(window, 'cameraDot') and not one(window, 'homeOfflineToggle').property('visible')
        runtime.refresh()
        app.processEvents()
        assert runtime.presence == {'c1': 'online'}
        # A camera 2 that is not seen any more: the card's gear turns amber, the words are in the camera's settings; no
        # line at home (owner 2026-12-23).
        gear = one(window, 'cameraSettings')
        assert window.findChild(QObject, 'homeSecondCameraGone') is None
        second = [r for r in app._runtime_refs if type(r).__name__ == 'SecondCamera'][0]
        ticks = [0.0]
        second._clock = lambda: ticks[0]
        assert not gear.property('secondGone')
        second.look('c1', {'usb': ['T2S Plus'], 'uptimeS': 100})
        for ticks[0] in (10.0, 20.0):
            second.look('c1', {'usb': [], 'uptimeS': 100})
        app.processEvents()
        assert gear.property('secondGone'), 'the gear is amber'
        from PySide6.QtCore import QMetaObject as _Meta
        _Meta.invokeMethod(gear, 'clicked')
        app.processEvents()
        _dialog = window.findChild(QObject, 'cameraSettingsDialog')
        _card = _dialog.findChild(QObject, 'cameraSecondGone')
        assert _card.property('visible') and _card.property('title') == 'Камера 2 не відповідає', 'the words are in the settings'
        _Meta.invokeMethod(_dialog.findChild(QObject, 'cameraSecondForget'), 'clicked')
        app.processEvents()
        assert not _card.property('visible') and not gear.property('secondGone'), '«Не нагадувати» ends it'
        _dialog.close()
        app.processEvents()
        for ticks[0] in (30.0, 40.0, 50.0):
            second.look('c1', {'usb': ['T2S Plus'] if ticks[0] == 30.0 else [], 'uptimeS': 100})
        app.processEvents()
        assert gear.property('secondGone')
        second.forget('c1')
        app.processEvents()
        assert not gear.property('secondGone')

        fly = one(window, 'cameraFly')
        assert fly.property('mode') == 'fly' and fly.property('text') == '▶  Політ', 'no «Оновити» while nothing newer is known'
        assert not find_all(window.contentItem(), 'cameraNoFc', []), 'the flight controller is not the card’s matter'
        # Owner 2026-12-20: the card's info is ONLY the name and the firmware version: no ID, no status word.
        card_text = one(window, 'cameraCodeLine').property('text')
        for word in ('Готова', 'Не в мережі', 'Перевіряю', 'c1', ' · '):
            assert word not in card_text, (word, card_text)
        assert runtime.selected == {'c1': 'local'}, 'the connection that answers is chosen by itself'
        # 2.1.45 (owner: «▶» was green on an outdated camera): it answers, but its firmware is not checked yet — grey, and
        # the card says why; free as soon as the check is done.
        prep = QQmlEngine.contextForObject(fly).contextProperty('cameraPrepare')
        assert not fly.property('enabled') and not fly.property('live'), 'no flight before the check'
        line = one(window, 'cameraPrepareState')
        assert line.property('visible') and line.property('text') == 'Перевіряю прошивку…', line.property('text')
        shot = os.environ.get('UH_SCREENSHOT_CHECKING')
        if shot:
            window.resize(780, 420)
            for _ in range(20):
                app.processEvents(); time.sleep(0.05)
            window.grabWindow().save(shot)
        prep._settle('c1'); prep.changed.emit()
        app.processEvents()
        assert not one(window, 'cameraPrepareState').property('visible')
        assert fly.property('enabled')
        # A flight opened and left, and the same news of the connections: the very same card stays, it is not built anew.
        cameras = QQmlEngine.contextForObject(fly).contextProperty('devicesModel')
        cameras.setActive('c1'); cameras.clearActive(); runtime.changed.emit()
        app.processEvents()
        assert shiboken6.isValid(fly) and one(window, 'cameraFly') == fly, (shiboken6.isValid(fly), 'the same cameras keep their cards')
        # Audit 2.1.48, A1: an added camera that refuses the station: the card offers a place for its password.
        prep._updates['c1'] = {'label': 'Uhiles'}; prep._driven.add('c1')  # it has to be prepared again…
        prep._states['c1'] = 'no-access'; prep.changed.emit()  # …and no password the station knows lets it in
        app.processEvents()
        assert prep.blockFor('c1').get('state') == 'no-access', prep.blockFor('c1')
        assert line.property('visible') and line.property('text') == 'Ввести пароль ›', line.property('text')
        assert not line.property('truncated'), 'read whole on the card'
        assert line.property('asksPassword') is True and not fly.property('enabled')
        # Fourth review of PR 1089: outdated, and a station outside the group flies it: «▶» opens it to watch; an old word =
        # a press asks first, and the card says so meanwhile.
        prep._driven.discard('c1')
        for word in ('fresh', 'old'):
            prep.flown_word = lambda d, word=word: word
            prep.changed.emit()
            app.processEvents()
            assert fly.property('enabled') and fly.property('mode') == 'fly' and not fly.property('waitsUpdate'), word
        prep.ask_who_flies = lambda d: True
        assert prep.askFirst('c1')
        app.processEvents()
        assert not fly.property('enabled') and line.property('text') == 'Перевіряю прошивку…', line.property('text')
        prep.flown_word = lambda d: ''
        prep.flyer_told('c1')
        app.processEvents()
        prep._states['c1'] = 'needs-flash'; prep.changed.emit()
        app.processEvents()
        assert fly.property('waitsUpdate'), 'landed: the update first'
        prep._updates.pop('c1'); prep._driven.discard('c1')
        prep._states.pop('c1'); prep._settle('c1'); prep.changed.emit()
        app.processEvents()
        assert not line.property('visible')
        assert one(window, 'connection-static').property('visible'), 'every kind is always shown'
        assert window.findChild(QObject, 'connectionMore') is None and not find_all(window.contentItem(), 'connectionMore', [])
        # Owner 2026-12-20: a click on an icon CHOOSES that kind and never opens the ⚙; a kind that does not work
        # is not taken silently (2.1.36 bench).
        dialog = window.findChild(QObject, 'cameraSettingsDialog')
        static = one(window, 'connection-static')
        assert not static.property('answers'), 'this kind does not answer in the test'
        static.clicked.emit()
        app.processEvents()
        assert not dialog.property('visible'), 'the click never opens the ⚙'
        assert runtime.selected == {'c1': 'local'} and runtime.bindStatus.get('state') != 'grey', 'a kind that does not work is not taken'
        saved_starlink = dict(runtime._statuses['c1'].get('starlink', {}))
        runtime._statuses['c1']['starlink'] = {**saved_starlink, 'state': 'available'}
        runtime.changed.emit()
        app.processEvents()
        starlink = one(window, 'connection-starlink')
        assert starlink.property('answers') and starlink.property('selectable'), 'an available kind can be chosen'
        starlink.clicked.emit()
        app.processEvents()
        assert runtime.selected == {'c1': 'starlink'} and not dialog.property('visible'), 'an available kind is chosen at once'
        assert one(window, 'connection-starlink').property('chosen'), 'the chosen one is framed'
        starlink.clicked.emit()
        app.processEvents()
        assert runtime.selected == {'c1': 'starlink'}, 'the chosen one again: nothing changes'
        runtime.select('c1', 'local')
        runtime._statuses['c1']['starlink'] = saved_starlink
        runtime.changed.emit()
        app.processEvents()
        assert runtime.selected == {'c1': 'local'}

        cloud = one(window, 'connection-cloud')
        assert runtime.statuses['c1']['cloud']['label'].startswith('WireGuard'), 'every camera is on Uhiles: its tunnel'
        # The card lists the kinds in the camera's own order, as its ⚙ does (2.1.30 tests: they differed).
        x = lambda kind: one(window, 'connection-' + kind).property('x')
        assert x('local') < x('starlink') < x('cloud') < x('static'), [x(k) for k in ('local', 'starlink', 'cloud', 'static')]
        assert runtime.linkPrefsFor('c1')['order'] == ['local', 'starlink', 'cloud', 'static']
        runtime.moveKind('c1', 'static', -1)
        app.processEvents(); window.grabWindow()
        assert runtime.linkPrefsFor('c1')['order'] == ['local', 'starlink', 'static', 'cloud']
        assert x('static') < x('cloud'), ('↑ in the ⚙ moves it on the card too', [x(k) for k in ('local', 'starlink', 'cloud', 'static')])
        runtime.moveKind('c1', 'static', 1)
        app.processEvents(); window.grabWindow()
        assert x('cloud') < x('static')
        fly = one(window, 'cameraFly')
        runtime.select('c1', 'local')
        app.processEvents()
        assert runtime.selected == {'c1': 'local'}
        assert fly.property('enabled'), 'reachable local connection enables Fly'

        reachable.pop('192.168.1.10')
        runtime.refresh()
        app.processEvents()
        flies = find_all(window.contentItem(), 'cameraFly', [])
        assert not flies or not flies[0].property('enabled'), 'unreachable selection disables Fly'
        assert runtime.presence == {'c1': 'offline'} and one(window, 'homeOfflineToggle').property('visible')
        # The restart the station itself ordered (bench 2.1.44, bug 3): calm, no «Не в мережі», no remove buttons.
        import camera_journal
        camera_journal.restart_begins('c1', ('192.168.1.10',)); camera_journal.restart_ends('c1')
        runtime.changed.emit()
        app.processEvents()
        assert runtime.presence == {'c1': 'restarting'} and not one(window, 'homeOfflineToggle').property('visible')
        assert one(window, 'cameraRestarting').property('visible')
        assert not one(window, 'cameraFly').property('enabled')
        one(window, 'cameraSettings').clicked.emit()
        app.processEvents()
        dialog = window.findChild(QObject, 'cameraSettingsDialog')
        state = dialog.findChild(QObject, 'cameraOfflineState')
        assert state.property('visible') and state.property('text') == 'Камера перезапускається', state.property('text')
        assert not dialog.findChild(QObject, 'cameraOfflineActions').property('visible')
        assert not dialog.findChild(QObject, 'cameraOnlineSettings').property('visible')
        camera_journal._restarts['c1']['ended'] -= camera_journal.RESTART_CALM_S + 1
        runtime._restart_timer.timeout.emit()
        app.processEvents()
        assert one(window, 'homeOfflineToggle').property('visible'), 'it did not come back: «Не в мережі»'
        assert dialog.findChild(QObject, 'cameraOfflineActions').property('visible')
        dialog.close()
        app.processEvents()
        reachable['192.168.1.10'] = 7  # back on the network: the card is live again
        runtime.refresh()
        app.processEvents()
        assert not one(window, 'cameraFly').property('enabled'), 'off and on again: checked first'
        prep._settle('c1'); prep.changed.emit()
        app.processEvents()

        # Uhiles' ⚙: nothing typed but the name (owner «Б», 2026-12-08).
        one(window, 'cameraSettings').clicked.emit()
        app.processEvents()
        dialog = window.findChild(QObject, 'cameraSettingsDialog')
        assert dialog.property('visible')
        assert window.findChild(QObject, 'cameraStarlinkField') is None and window.findChild(QObject, 'cameraStaticField') is None
        window.findChild(QObject, 'cameraNameField').setProperty('text', 'Квадрик 7')
        dialog.close()  # the name is kept when the window closes (no «Зберегти»)
        app.processEvents()
        assert not dialog.property('visible')
        names = [d['name'] for d in runtime._devices.items]
        assert names == ['Квадрик 7'], names
        assert one(window, 'cameraFly').property('enabled'), 'the renamed card is rebuilt; look it up again'

        # The ⚙ of a camera that is not online (owner, 2026-12-05): when/where it was seen, the name, «Прибрати пристрій»;
        # the rest comes back by itself when the camera answers again, also while the window is open.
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
        # Audit E1: one red button «Прибрати пристрій», no second «Видалити».
        assert window.findChild(QObject, 'cameraDelete') is None and window.findChild(QObject, 'cameraDeleteRow') is None
        reachable.update(saved_reachable)
        runtime.refresh()
        app.processEvents()
        assert visible('cameraOnlineSettings') and not visible('cameraOfflineState'), 'back online: everything again'
        reachable.clear()
        runtime.refresh()
        app.processEvents()
        window.findChild(QObject, 'cameraNameField').setProperty('text', 'Квадрик 8')
        dialog.close()  # the name is kept when the window closes (no «Зберегти»)
        app.processEvents()
        assert not dialog.property('visible') and [d['name'] for d in runtime._devices.items] == ['Квадрик 8']
        reachable.update(saved_reachable)
        runtime.refresh()
        app.processEvents()

        one(window, 'cameraSettings').clicked.emit()
        app.processEvents()
        assert dialog.property('visible')
        # «Обслуговування» (owner, 2026-12-05 «менше кнопок»): what is rarely needed, in the camera's ⚙.
        assert visible('cameraReboot'), 'the restart is here'
        for gone in ('cameraCheck', 'cameraPrepareAgain', 'fcUartAudit', 'fcLinkManualToggle'):
            assert window.findChild(QObject, gone) is None, gone + ': the station does it by itself (owner 2026-12-10)'
        window.findChild(QObject, 'cameraReboot').clicked.emit()
        app.processEvents()
        assert visible('cameraRebootRow'), 'it asks first'
        window.findChild(QObject, 'cameraArchive').clicked.emit()
        app.processEvents()
        assert dialog.property('visible'), 'asks first'
        window.findChild(QObject, 'cameraArchiveYes').clicked.emit()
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
        assert lost_dialog.property('heading') == 'Дрон втрачено?'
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

        # «Підсумок польоту» (owner, 2026-12-08): verdict, causes, four tiles, «Втрачено» on the left;
        # 2026-12-11: the window after every flight, green «✓ Політ без проблем» with no cause lines.
        archive.close()
        box = QQmlEngine.contextForObject(lost_dialog).contextProperty('blackBox')
        summary_popup = window.findChild(QObject, 'flightSummaryPopup')
        import flight_verdict
        samples = [{'t': i, 'fps': 30, 'lost': False, 'armed': True} for i in range(60)]
        for i in range(20, 45):
            samples[i] = {'t': i, 'fps': 0, 'lost': True, 'armed': True, 'verdictCode': 'camera-unreachable'}
        events = [{'t': 31, 'time': '21:11:31', 'kind': 'camera-lost', 'data': {'host': 'h'}},
                  {'t': 50, 'time': '21:11:50', 'kind': 'camera-back', 'data': {'host': 'h', 'restarted': True, 'reason': 'watchdog'}}]
        verdict = flight_verdict.build(samples, events, '2026-12-08 21:11:00', 60)
        box._summary = {'camera': 'Кам', 'cameraId': 'c9', 'started': '2026-12-08 21:11:00', 'durationS': 60,
                        'outages': 1, 'lostS': 25, 'fpsAvg': 29.7, 'fpsMin': 7, 'latencyMaxMs': 16,
                        'verdict': {k: verdict[k] for k in ('level', 'title', 'causes')}}
        box.changed.emit()
        box.finished.emit()
        app.processEvents()
        assert summary_popup.property('visible')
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
        assert x(lost_btn) < x(find_all(content, 'flightSummaryOpen', [])[0]) < x(close_btn), '«Втрачено» left, «✕» right'
        assert find_all(content, 'flightSummaryJournal', []), 'both log buttons stay'
        close_btn.clicked.emit()
        app.processEvents()
        ok = flight_verdict.build(samples[:20], [], '2026-12-08 21:11:00', 480)
        box._summary = dict(box._summary, verdict={k: ok[k] for k in ('level', 'title', 'causes')})
        box.changed.emit()
        box.finished.emit()
        app.processEvents()
        assert summary_popup.property('visible'), 'green: the window opens too (owner 2026-12-11)'
        texts = item_texts(summary_popup.property('contentItem'), [])
        assert '✓ Політ без проблем' in texts, texts
        assert not find_all(summary_popup.property('contentItem'), 'flightSummaryCause', []), 'no cause lines'
        assert len(find_all(summary_popup.property('contentItem'), 'flightSummaryTile', [])) == 4
        summary_popup.close()
        (root / 'home-connection-tested').write_text('ok')
        window.setProperty('closingDown', True)  # a programmatic quit never asks «Вийти?»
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
