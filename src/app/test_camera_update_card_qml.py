"""Full app: a camera of ours on an older pinned-family build stays on the home card with an amber ⚙ and flight waits
(owner, 2026-12-07 «Б»; the update only in the camera's settings, owner 2026-12-16)."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = r"""
import json, os, sqlite3, sys, time
from pathlib import Path
from PySide6.QtCore import QObject, QPointF, QSettings, QTimer
from PySide6.QtGui import QGuiApplication

root = Path(sys.argv[1])
db = root / 'FPV-Uhyliant' / 'station.db'
db.parent.mkdir(parents=True)
c = sqlite3.connect(db)
c.execute('CREATE TABLE devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,host TEXT NOT NULL,port INTEGER NOT NULL,connection TEXT NOT NULL,notes TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 0,identity_json TEXT NOT NULL DEFAULT "{}",last_observed_at INTEGER NOT NULL DEFAULT 0)')
c.execute('CREATE TABLE streams(id TEXT PRIMARY KEY,device_id TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,port INTEGER NOT NULL,path TEXT NOT NULL,protocol TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1)')
import firmware_pin  # a camera on Uhiles prepared by this station: nothing to wait for
PREPARED = {'v': 3, 'ours': True, 'password': 'key', 'agent': True, 'guard': True, 'video': True, 'flash': {'trust': 'own'}, 'fw': firmware_pin.TAG}
c.execute('INSERT INTO devices VALUES(?,?,?,?,?,?,?,?,?,?)', ('c1', 'Квадрик', 'OpenIPC', '192.168.1.10', 80, 'Network', '', 0, json.dumps({'onboardingState': 'ready', 'prepared': PREPARED}), 0))
c.execute('INSERT INTO streams VALUES(?,?,?,?,?,?,?,?)', ('s1', 'c1', 'Основний', 'main', 554, '/stream=0', 'rtsp', 1))
c.commit(); c.close()

import backend, updater_engine, connections_runtime, station_backup, traceback
# Changing a camera first makes an automatic backup, which needs the Windows secret store.
station_backup.StationBackup._protect_change = lambda self: True
original_station = backend.Station
backend.Station = lambda: original_station(QSettings(str(root / 'settings.ini'), QSettings.IniFormat))
updater_engine.Updater.check = lambda self: None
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
        runtime.refresh()
        app.processEvents()
        from PySide6.QtQml import QQmlEngine
        fly = one(window, 'cameraFly')
        context = QQmlEngine.contextForObject(fly)
        prep = context.contextProperty('cameraPrepare')
        add = context.contextProperty('cameraAdd')
        agent = root / 'uhagent'
        agent.write_bytes(b'agent')
        prep._note_update('c1', {'family': 'uhyliant', 'from': '0.2.0-a1261e7', 'to': '0.2.1-b', 'label': 'Uhiles v0.2.1'})
        prep.changed.emit()
        app.processEvents()
        state = one(window, 'cameraPrepareState')
        assert not state.property('visible'), 'no text under the name, the button says it'
        # Owner 2026-12-16: the card says name, then «ID · прошивка»; an older camera gets an amber ⚙ and a grey
        # «▶ Політ»; the update itself is ONLY in the camera's settings.
        fly = one(window, 'cameraFly')
        assert not find_all(window.contentItem(), 'cameraUpdate', []), 'no «↑ Оновити» on the card'
        assert not find_all(window.contentItem(), 'cameraPreflight', []), 'no ☑ on the card'
        assert one(window, 'cameraNameLine').property('text') == 'Квадрик'
        code_line = one(window, 'cameraCodeLine')
        # Owner 2026-12-20: under the name ONLY the firmware version (no ID, no status word).
        card_text = code_line.property('text')
        assert code_line.property('visible') and card_text != 'Квадрик' and ' · ' not in card_text and 'Оновіть' not in card_text and 'Готова' not in card_text, card_text
        assert fly.property('mode') == 'fly' and fly.property('text') == '▶  Політ', fly.property('text')
        assert fly.property('waitsUpdate'), 'flight waits for the update: grey'
        gear = one(window, 'cameraSettings')
        assert gear.property('updatePending'), 'the ⚙ is amber'
        assert fly.property('height') == 32 and fly.property('width') == 36
        home = fly
        while home.metaObject().indexOfSignal('connectDevice(QString)') < 0:
            home = home.parentItem()
        flights = []
        home.connectDevice.connect(flights.append)
        shot = os.environ.get('UH_SCREENSHOT')
        if shot:
            window.resize(780, 420)
            for _ in range(20):
                app.processEvents(); time.sleep(0.05)
            window.grabWindow().save(shot)
        # The home menu (owner 2026-12-16): no flight-screen item; «нове» on «Що нового» until it is opened.
        def menu():
            home.setProperty('menuOpen', True)
            for _ in range(10):
                app.processEvents()
            window.grabWindow()
        menu()
        assert not find_all(window.contentItem(), 'menu-flightscreen', [])
        assert one(window, 'menuBadge-whatsnew').property('visible'), 'never opened: «нове»'
        assert not one(window, 'menuBadge-flights').property('visible')
        for name in ('whatsnew', 'flights', 'station', 'instructions', 'hotkeys'):
            assert one(window, 'menu-' + name).property('height') >= 40, name
        shot = os.environ.get('UH_SCREENSHOT_MENU')
        if shot:
            grabbed = one(window, 'menu-whatsnew').parentItem().grabToImage()
            for _ in range(20):
                app.processEvents(); time.sleep(0.02)
            grabbed.saveToFile(shot)
        one(window, 'menu-whatsnew').clicked.emit()
        app.processEvents()
        window.findChild(QObject, 'whatsNewPopup').close()
        menu()
        assert not one(window, 'menuBadge-whatsnew').property('visible'), 'opened: the badge is gone'
        prefs = QQmlEngine.contextForObject(fly).contextProperty('uiPreferences')
        seen = prefs.property('ui')
        seen = seen.toVariant() if hasattr(seen, 'toVariant') else seen
        assert seen['whatsNewSeen'] == home.property('newestVersion'), seen
        prefs.remember('whatsNewSeen', '0.0.1')
        menu()
        assert one(window, 'menuBadge-whatsnew').property('visible'), 'a release not opened yet'
        home.setProperty('menuOpen', False)
        app.processEvents()
        # Owner 2026-12-16: no «Польотний екран» in «Налаштування станції»; «OSD» and «Відеопотоки» in its place.
        from PySide6.QtCore import Q_ARG, QMetaObject
        setup = QQmlEngine.contextForObject(fly).contextProperty('setupScreen')
        def settle():
            for _ in range(30):
                app.processEvents(); time.sleep(0.01)
            window.grabWindow()
        def everything(name):
            # The popups live in the window's overlay; a child Python cannot wrap comes as None.
            found, rest = [], [window.contentItem().parentItem() or window.contentItem()]
            while rest:
                item = rest.pop(0)
                if item.objectName() == name:
                    found.append(item)
                rest[:0] = [child for child in item.childItems() if child is not None]
            return found
        def open_settings(key, shot_name):
            QMetaObject.invokeMethod(window, 'openStationSettings', Q_ARG('QVariant', key))
            settle()
            shot = os.environ.get(shot_name)
            if shot:
                window.grabWindow().save(shot)
        hub = window.findChild(QObject, 'stationSettingsPopup')
        if os.environ.get('UH_SCREENSHOT_STREAMS'):
            window.showNormal(); window.resize(1360, 900)
            settle()
        open_settings('streams', 'UH_SCREENSHOT_STREAMS')
        tabs = everything('tabbedHub')[0].property('tabs')
        tabs = tabs.toVariant() if hasattr(tabs, 'toVariant') else tabs
        assert [t['key'] for t in tabs] == ['controller', 'osd', 'streams', 'recording', 'broadcast', 'station']
        assert [t['label'] for t in tabs][1:3] == ['OSD', 'Відеопотоки']
        assert not everything('hubTab-screen') and not window.findChild(QObject, 'openFlightScreenSettings')
        assert everything('videoPresetsAutoCard2') and len(everything('videoPresetEdit')) == 8
        assert not everything('closeVideoPresets')[0].property('visible'), 'the hub has the one ×'
        # Owner 2026-12-17: one set for every drone and camera; here it is only set up — no cameras, no choice.
        video = QQmlEngine.contextForObject(fly).contextProperty('videoPresets')
        assert not everything('streamCamera_c1') and not everything('streamCard1') and not everything('streamPreset1_1')
        top2 = everything('autoMax2')[0]
        assert top2.property('text') == '1,2', top2.property('text')
        top2.setProperty('text', '0,6')
        top2.editingFinished.emit()
        settle()
        assert video.autoKbpsAll['2']['maxKbps'] == 614 and top2.property('text') == '0,6'
        assert everything('autoMax1')[0].property('text') == '6'
        # Either stream's «Налаштування пресетів» on the flight bar: this same window.
        hub.close()
        settle()
        QMetaObject.invokeMethod(window, 'openPresetsOf', Q_ARG('QVariant', 2))
        settle()
        assert hub.property('opened') and everything('videoPresetsSteps')
        for name in ('autoMin1', 'autoMax2', 'auto1Delay_150', 'auto2Reaction_fast', 'auto2Fec_auto'):
            assert everything(name), name
        for key, variable in (('recording', 'UH_SCREENSHOT_RECORDING'), ('broadcast', 'UH_SCREENSHOT_BROADCAST')):
            open_settings(key, variable)
            assert everything(key + 'Verdict'), key
        # «OSD»: the OSD settings themselves, with their warnings; «Розставити» opens the flight screen for it.
        open_settings('osd', 'UH_SCREENSHOT_OSD')
        assert everything('osdPreview') and everything('osdVerdict')
        assert not everything('osdClose')[0].property('visible'), 'the hub has the one ×'
        QMetaObject.invokeMethod(window, 'arrangeOsdOnScreen')
        hub.close()
        settle()
        assert setup.property('active') is True, 'the flight screen without a drone'
        QMetaObject.invokeMethod(window, 'finishOsdMove', Q_ARG('QVariant', True))
        setup.stop()
        settle()
        dialog = window.findChild(QObject, 'cameraSettingsDialog')
        fly.clicked.emit()
        app.processEvents()
        assert flights == [], 'flight is not possible with an outdated camera'
        assert dialog.property('visible') and dialog.property('deviceId') == 'c1', 'a click opens the camera settings'
        assert not add.property('updating'), 'nothing is updated from the card'
        dialog.close()
        app.processEvents()
        gear.clicked.emit()
        app.processEvents()
        assert dialog.property('visible'), 'the amber ⚙ opens the settings'
        dialog.close()
        app.processEvents()
        # «Оновити прошивку» in the settings: one question, then the station flashes the camera by itself.
        add.update('c1')
        app.processEvents()
        assert add.property('updating') and add.property('phase') == 'confirm', add.property('phase')
        assert add.property('question') == 'Оновити прошивку камери до Uhiles v0.2.1?'
        assert window.findChild(QObject, 'cameraAddDialog') is not None
        add.close()
        app.processEvents()
        # The update running (owner 2026-12-09 «Б»): only a spinner on the card, no step text; a click shows the window.
        add._updating = True; add._phase = 'flash'; add._shown = False; add.changed.emit()
        app.processEvents()
        assert one(window, 'cameraUpdating').property('visible'), 'spinner while updating'
        assert not one(window, 'cameraPrepareState').property('visible'), 'no step text on the card'
        assert one(window, 'cameraFly').property('mode') == 'busy' and not one(window, 'cameraFly').property('enabled')
        add.show()
        assert add.property('shown')
        add._phase = 'failed'; add._action = 'retry'; add._reason = 'Немає файлу прошивки 0.2.1 — підключіться до інтернету'; add.changed.emit()
        app.processEvents()
        assert not one(window, 'cameraUpdating').property('visible')
        assert one(window, 'cameraPrepareState').property('visible'), 'a failure keeps its reason'
        fly = one(window, 'cameraFly')
        assert fly.property('text') == 'Спробувати ще раз' and fly.property('enabled'), fly.property('text')
        assert fly.property('mode') == 'update', 'flight stays blocked after a failed update'
        add.close()
        app.processEvents()
        # The update went through: the same button is «▶ Політ» again, and it starts the flight at once.
        add._phase = ''; add._updating = False; add._action = ''; add.changed.emit()
        prep._updates.pop('c1', None); prep._states.pop('c1', None); prep._flash.pop('c1', None)
        prep._settle('c1')
        prep.changed.emit()
        app.processEvents()
        fly = one(window, 'cameraFly')
        assert fly.property('mode') == 'fly' and fly.property('text') == '▶  Політ', (fly.property('mode'), fly.property('text'))
        assert fly.property('enabled'), 'flight is possible again'
        # Owner 2026-12-16 («активний!!!»): a Starlink update or a pending reboot never touches «▶» on the card — the
        # flight screen opens as usual; only arming is blocked there (arm_block), the text is in the flight messages.
        dish = context.contextProperty('starlinkDish')
        for state in ({'stateText': 'на зв’язку', 'softwareUpdateState': 3, 'softwareUpdateProgress': 42},
                      {'stateText': 'на зв’язку', 'updateRequiresReboot': True}):
            dish._safety = dict(dish._gate.observe(True, state))
            dish._safety_device = 'c1'
            dish.changed.emit()
            app.processEvents()
            fly = one(window, 'cameraFly')
            assert dish.safety['blocked'] and 'ARM заборонено' in dish.safety['message']
            assert fly.property('enabled') and fly.property('live'), 'the card’s «▶» stays active'
            assert fly.property('text') == '▶  Політ'
        dish._safety = {'blocked': False}; dish._safety_device = ''
        dish.changed.emit()
        app.processEvents()
        shot = os.environ.get('UH_SCREENSHOT_FLY')
        if shot:
            window.resize(780, 420)
            for _ in range(20):
                app.processEvents(); time.sleep(0.05)
            window.grabWindow().save(shot)
        fly.clicked.emit()
        app.processEvents()
        assert flights == ['c1'], flights
        assert window.findChild(QObject, 'preflightGate') is None, 'no «Перед польотом» window (owner 2026-12-16)'
        # Owner 2026-12-16: the card never changes size, nothing on it moves, whatever its words and states are.
        def layout():
            for _ in range(10):
                app.processEvents()
            window.grabWindow()
            card = one(window, 'cameraCard')
            found = {'card': (card.width(), card.height())}
            for name in ('cameraSettings', 'cameraFly', 'connection-local', 'connection-starlink', 'connection-static', 'connection-cloud'):
                part = one(window, name)
                at = part.mapToItem(card, QPointF(0, 0))
                found[name] = (round(at.x()), round(at.y()), part.width(), part.height())
            return found
        before = layout()
        assert one(window, 'cameraCodeLine').property('height') >= 18
        assert before['card'][1] == 54 and before['card'][0] <= 362, before['card']  # compact (owner 2026-12-16)
        assert before['cameraSettings'][3] >= 32 and before['connection-local'][3] >= 32, before
        def same(state):
            assert layout() == before, (state, before, layout())
        # Audit 2.10: the firewall warning on a 362 px card stays whole: one compact button, its words in the hint.
        ctx = QQmlEngine.contextForObject(one(window, 'cameraFly'))
        firewall = ctx.contextProperty('videoFirewall')
        if ctx.contextProperty('devicesModel').activeId == 'c1':
            firewall._state = 'blocked'; firewall.changed.emit()
            for _ in range(10):
                app.processEvents()
            allow = one(window, 'cameraUdpAllow')
            slot = one(window, 'cameraStatusSlot')
            assert allow.property('text') == '⚠ Дозволити відео' and slot.property('udp'), allow.property('text')
            assert allow.property('width') <= slot.property('width'), (allow.property('width'), slot.property('width'))
            same('firewall blocked')
            firewall._state = 'ok'; firewall.changed.emit()
        runtime._addresses['c1']['facts'] = {'firmware': 'Uhiles 2.1.28 довга назва прошивки камери'}
        runtime.changed.emit()
        same('a long version')
        runtime._addresses['c1'].pop('facts'); runtime.changed.emit()
        same('no version yet')
        for kind in ('local', 'starlink', 'static', 'cloud'):
            runtime._selected['c1'] = kind; runtime.changed.emit()
            same('chosen ' + kind)
        add._updating = True; add._phase = 'flash'; add.changed.emit()
        same('updating')
        add._phase = 'failed'; add._action = 'retry'; add._reason = 'Дуже довгий текст причини ' * 5; add.changed.emit()
        same('update failed')
        add._phase = ''; add._updating = False; add._action = ''; add.changed.emit()
        one(window, 'cameraSettings').clicked.emit()
        app.processEvents()
        window.findChild(QObject, 'cameraNameField').setProperty('text', 'Квадрик з дуже довгою назвою для перевірки ширини картки')
        window.findChild(QObject, 'cameraSettingsDialog').close()
        app.processEvents()
        assert one(window, 'cameraNameLine').property('text').startswith('Квадрик з дуже'), 'the name is kept'
        same('a long name')
        # The side windows keep their 12 px: nothing lies on the window's edge (owner 2026-12-16).
        for popup in ('hardwarePopup', 'connectionPopup', 'controllerSidePopup', 'starlinkPopup'):
            sheet = window.findChild(QObject, popup)
            assert sheet is not None, popup
            sheet.open()
            for _ in range(10):
                app.processEvents(); time.sleep(0.02)
            inner, outer = sheet.property('contentItem'), sheet.property('background')
            at = inner.mapToItem(outer, QPointF(0, 0))
            assert at.x() >= 12 and at.y() >= 12, (popup, at)
            assert at.x() + inner.width() <= outer.width() - 12, (popup, at.x(), inner.width(), outer.width())
            sheet.close()
            app.processEvents()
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
# Skip Qt's teardown: on Linux CI it sometimes segfaults (-11) after «ok» (verify 49728436609, 49721803167).
import os; os._exit(0)
"""


def test_an_older_firmware_of_ours_marks_the_gear_and_blocks_flight():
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
