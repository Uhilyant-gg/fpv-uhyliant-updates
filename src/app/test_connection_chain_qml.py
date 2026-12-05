"""«Зв’язок» as a chain (owner, 2026-12-05, option «В»): Дрон → Камера → канал → Інтернет → ПК.

Each state the virtual camera's scenarios make (tools/virtual_camera/scenarios.py: обрив, втрати, затримка,
камера вимкнулась, Starlink) and the PC's own troubles colour the right link, name the reason in plain words and
say what the station does; with no drone everything is grey «не підключено»."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = r"""
import sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

app = QGuiApplication(sys.argv)

def make(cls_name, fields):
    attrs = {'changed': Signal()}
    for name, kind in fields.items():
        attrs[name] = Property(kind, (lambda n: lambda self: self._v[n])(name), notify=attrs['changed'])
    attrs['__init__'] = lambda self, **v: (QObject.__init__(self), setattr(self, '_v', v))[0]
    return type(cls_name, (QObject,), attrs)

Devices = make('Devices', {'activeId': str})
Connections = make('Connections', {'selected': 'QVariantMap', 'statuses': 'QVariantMap', 'types': 'QVariantList',
                                   'zerotierText': str, 'zerotierState': str, 'ipv6': 'QVariantMap', 'addressNotes': 'QVariantMap'})
Doctor = make('Doctor', {'details': 'QVariantMap', 'code': str, 'text': str, 'level': str, 'delaySplit': 'QVariantMap'})
Monitor = make('Monitor', {'lost': bool, 'lostSeconds': int, 'fps': int, 'frameSize': str, 'held': bool})
Dish = make('Dish', {'available': bool, 'status': 'QVariantMap', 'reason': str, 'lastOutageCause': str})
Dns = make('Dns', {'results': 'QVariantList', 'running': bool})
Pc = make('Pc', {'state': 'QVariantMap'})
Fec = make('Fec', {'status': 'QVariantMap'})
Fc = make('Fc', {'streaming': bool, 'text': str})
Alerts = make('Alerts', {'telemetrySeen': bool})
Setup = make('Setup', {'active': bool})
Follow = make('Follow', {'notes': 'QVariantMap'})
Firewall = make('Firewall', {'state': str})

dns_ok = [{'name': 'Cloudflare', 'host': '1.1.1.1', 'ms': 23, 'answered': 3, 'tries': 3},
          {'name': 'Google', 'host': '8.8.8.8', 'ms': 31, 'answered': 3, 'tries': 3}]
props = dict(
    devicesModel=Devices(activeId='c1'),
    connectionsRuntime=Connections(selected={'c1': 'local'}, statuses={'c1': {'local': {'state': 'available', 'latencyMs': 4, 'label': '4 мс'}}},
                                   types=[{'key': 'local', 'label': 'Локальна мережа'}, {'key': 'cloud', 'label': 'Через ZeroTier'},
                                          {'key': 'static', 'label': 'Адреса станції'}, {'key': 'starlink', 'label': 'Адреса камери'}],
                                   zerotierText='на зв’язку', zerotierState='ok', ipv6={}, addressNotes={}),
    linkDoctor=Doctor(details={'internet': True, 'hasStream': True, 'lossPct': 0.0, 'jitterMs': 3, 'kbps': 4000, 'codec': 'H.265'},
                      code='ok', text='', level='ok', delaySplit={'channel': 20, 'pc': 70, 'total': 90, 'measured': False, 'words': ''}),
    linkMonitor=Monitor(lost=False, lostSeconds=0, fps=30, frameSize='1280×720', held=False),
    starlinkDish=Dish(available=False, status={}, reason='', lastOutageCause=''),
    dnsPing=Dns(results=dns_ok, running=False),
    pcNetwork=Pc(state={'state': 'ready', 'text': 'до камери через Wi-Fi 192.168.31.15 · 468 Мбіт/с', 'detail': ''}),
    videoFec=Fec(status={'state': 'ok', 'text': 'Авто · запас не потрібен: втрат немає'}),
    fcLink=Fc(streaming=True, text='дані надходять · MAVLink'),
    flightAlerts=Alerts(telemetrySeen=True),
    setupScreen=Setup(active=False),
    cameraFollow=Follow(notes={}),
    videoFirewall=Firewall(state='ok'),
)
engine = QQmlEngine()
for name, obj in props.items():
    engine.rootContext().setContextProperty(name, obj)
component = QQmlComponent(engine, QUrl.fromLocalFile(str(Path('ConnectionCheck.qml').resolve())))
check = component.createWithInitialProperties({'video': {'state': 'playing'}})
assert check is not None, [e.toString() for e in component.errors()]

def put(name, **values):
    props[name]._v.update(values)
    props[name].changed.emit()
    app.processEvents()

def doctor(**details):
    put('linkDoctor', details=dict(props['linkDoctor']._v['details'], **details))

def links():
    return {l['key']: l for l in check.property('links').toVariant()}

def state(key):
    l = links()[key]
    return l['level'], l['value']

def actions():
    return check.property('actions').toVariant()

def numbers(key):
    from PySide6.QtCore import QMetaObject, Q_RETURN_ARG, Q_ARG
    out = QMetaObject.invokeMethod(check, 'numbersFor', Q_RETURN_ARG('QVariant'), Q_ARG('QVariant', key))
    return {r['k']: r['v'] for r in (out.toVariant() if hasattr(out, 'toVariant') else out)}

# 1. All well over the local network: green chain, no «Інтернет» link, nothing the station has to do.
assert [l['level'] for l in links().values()] == ['ok', 'ok', 'ok', 'off', 'ok'], links()
assert links()['channel']['name'] == 'Локальна мережа' and links()['internet']['hidden']
assert state('channel') == ('ok', '4 мс') and state('camera') == ('ok', '30 к/с') and state('pc') == ('ok', '≈ 90 мс до екрана')
assert actions() == [] and check.property('level') == 'ready'
assert numbers('pc')['DNS Cloudflare'] == '23 мс', 'the DNS ping is in «ПК» for a local flight'

# 2. «Втрати відео 5 %» (virtual camera): the channel is amber with the loss, the station adds spares.
doctor(lossPct=6.0)
put('videoFec', status={'state': 'ready', 'text': 'Авто · запас 18 % бітрейту · відновлено 120 пак.'})
assert state('channel') == ('warn', 'втрати 6 %'), state('channel')
assert actions() == ['захист від втрат 18 %'], actions()
assert check.property('level') == 'attention' and check.property('reason') == 'втрати 6 %'
nums = numbers('channel')
assert nums['Втрати'] == '6 %' and nums['Захист від втрат'].startswith('Авто · запас 18 %'), nums
# Heavy loss is red.
doctor(lossPct=20.0)
assert state('channel') == ('bad', 'втрати 20 %')
doctor(lossPct=0.0)
put('videoFec', status={'state': 'ok', 'text': 'Авто · запас не потрібен: втрат немає'})

# 3. «Затримка 300 мс»: the «ПК» link carries the whole delay; over 300 ms it is red.
put('linkDoctor', delaySplit={'channel': 230, 'pc': 70, 'total': 300, 'measured': False, 'words': ''})
assert state('pc') == ('warn', 'затримка відео 300 мс')
put('linkDoctor', delaySplit={'channel': 330, 'pc': 70, 'total': 400, 'measured': False, 'words': ''})
assert state('pc') == ('bad', 'затримка відео 400 мс') and check.property('reason') == 'затримка відео 400 мс'
put('linkDoctor', delaySplit={'channel': 20, 'pc': 70, 'total': 90, 'measured': False, 'words': ''})

# 4. «Камера вимкнулась» on the local network: the channel is the broken link, the camera beyond it unknown.
put('linkMonitor', lost=True, lostSeconds=4, fps=0)
put('linkDoctor', code='camera-unreachable', level='lost', text='Камера не відповідає в локальній мережі')
assert state('channel') == ('bad', 'камера не відповідає в локальній мережі'), state('channel')
assert state('camera') == ('unknown', 'невідомо')
assert actions() == ['шукаю камеру кожні 2 с і перепідключаю відео'], actions()
assert check.property('reason') == 'немає відео 4 с · камера не відповідає в локальній мережі', check.property('reason')
# ★3: the station looks for the camera by its MAC; not found is the reason, found is said.
put('cameraFollow', notes={'c1': {'state': 'working', 'text': 'камера не відповідає за адресою 192.168.1.10: шукаю її за MAC у мережі ПК'}})
assert 'камера не відповідає за адресою 192.168.1.10: шукаю її за MAC у мережі ПК' in actions(), actions()
put('cameraFollow', notes={'c1': {'state': 'failed', 'text': 'камера не відповідає за адресою 192.168.1.10 і в мережі ПК її не видно'}})
assert state('channel') == ('bad', 'камера не відповідає за адресою 192.168.1.10 і в мережі ПК її не видно'), state('channel')
put('cameraFollow', notes={})
# The camera answers but sends nothing: the camera is the red link.
put('linkDoctor', code='camera-silent')
assert state('camera') == ('bad', 'камера на зв’язку, але не надсилає відео') and state('channel')[0] == 'unknown'
# Cause not known yet: the camera says how long there is no video.
put('linkDoctor', code='checking')
assert state('camera') == ('bad', 'немає відео 4 с') and check.property('reason') == 'немає відео 4 с'

# 5. Over ZeroTier: the PC loses its internet → «Інтернет» is red with that reason.
put('connectionsRuntime', selected={'c1': 'cloud'}, statuses={'c1': {'cloud': {'state': 'unavailable', 'latencyMs': None, 'label': 'недоступно'}}})
put('linkDoctor', code='pc-offline', text='Пропав інтернет на ПК пілота')
doctor(internet=False)
assert links()['channel']['name'] == 'ZeroTier'
assert state('internet') == ('bad', 'Інтернет ПК: немає'), state('internet')
assert state('channel')[0] == 'unknown'
# ZeroTier itself down is the channel's fault.
put('connectionsRuntime', zerotierState='off', zerotierText='ZeroTier вимкнено')
assert state('channel') == ('bad', 'ZeroTier: ZeroTier вимкнено')
put('connectionsRuntime', zerotierState='ok', zerotierText='на зв’язку')
# Back: the internet is there but slow (the DNS ping every 30 s).
put('linkMonitor', lost=False, lostSeconds=0, fps=30)
put('linkDoctor', code='ok', text='')
put('connectionsRuntime', statuses={'c1': {'cloud': {'state': 'available', 'latencyMs': 80, 'label': '80 мс'}}})
doctor(internet=True)
put('dnsPing', results=[dict(r, ms=220) for r in dns_ok])
assert state('internet') == ('warn', 'Інтернет ПК повільний: 220 мс')
put('dnsPing', results=[dict(r, ms=None, answered=0) for r in dns_ok])
assert state('internet')[0] == 'bad'
put('dnsPing', results=dns_ok)
assert state('internet') == ('ok', '✓ 23 мс') and state('channel') == ('ok', '80 мс')

# 6. Starlink (the dish answers through the camera): its obstruction names the break.
put('connectionsRuntime', selected={'c1': 'starlink'}, statuses={'c1': {'starlink': {'state': 'available', 'latencyMs': 60, 'label': '60 мс'}}})
put('starlinkDish', available=True, status={'stateText': 'на зв’язку', 'latencyMs': 38, 'obstructedPct': 4.2, 'currentlyObstructed': True, 'alerts': []})
assert links()['channel']['name'] == 'Starlink'
assert state('channel') == ('warn', 'Starlink: перешкода в небі')
put('linkMonitor', lost=True, lostSeconds=3, fps=0)
put('linkDoctor', code='camera-unreachable', level='lost')
assert state('channel') == ('bad', 'Starlink: перешкода в небі')
assert numbers('channel')['Starlink'].startswith('на зв’язку · 38 мс · небо закрите 4,2 %')
put('linkMonitor', lost=False, lostSeconds=0, fps=30)
put('linkDoctor', code='ok')
put('starlinkDish', available=False, status={})

# 7. The camera pushes to the station's address over a SIM: named «SIM / інтернет»; TCP and held frames are said.
put('connectionsRuntime', selected={'c1': 'static'}, statuses={'c1': {'static': {'state': 'available', 'latencyMs': None, 'label': 'камера надсилає'}}})
assert links()['channel']['name'] == 'SIM / інтернет' and state('channel') == ('ok', 'відео надходить')
check.setProperty('transport', 'tcp')
put('linkMonitor', held=True)
assert state('channel') == ('warn', 'відео по TCP: UDP не проходить')
assert actions() == ['показую відео по TCP, кожні 30 с пробую UDP', 'тримаю останній чистий кадр і попросила в камери новий'], actions()
check.setProperty('transport', 'udp')
put('linkMonitor', held=False)
put('linkMonitor', lost=True, lostSeconds=2, fps=0)
put('linkDoctor', code='no-packets')
assert state('channel') == ('bad', 'від камери не приходить жодного пакета відео')
assert actions() == ['чекаю відео від камери й перепідключаю його'], actions()
# ★2: the PC's address changed — what the station does is said; a camera left on the old address is the break.
put('connectionsRuntime', addressNotes={'c1': {'state': 'working', 'text': 'IP ПК змінилась (93.170.12.5 → 93.170.99.1): переналаштовую роутер і камеру'}})
assert 'IP ПК змінилась (93.170.12.5 → 93.170.99.1): переналаштовую роутер і камеру' in actions(), actions()
put('connectionsRuntime', addressNotes={'c1': {'state': 'failed', 'text': 'IP ПК змінилась, а камеру не вдалося переналаштувати: вона шле на стару адресу'}})
assert state('channel') == ('bad', 'IP ПК змінилась, а камеру не вдалося переналаштувати: вона шле на стару адресу'), state('channel')
put('connectionsRuntime', addressNotes={})
# ★8: the camera's test UDP packet did not reach this PC: the firewall is the broken link.
put('videoFirewall', state='blocked')
assert state('channel') == ('bad', 'брандмауер Windows не пропускає відео по UDP'), state('channel')
put('videoFirewall', state='ok')
# Packets come but no picture: this PC is the broken link.
put('linkDoctor', code='no-picture')
assert state('pc') == ('bad', 'відео приходить, але не показується: чекаю повного кадру')
put('linkMonitor', lost=False, lostSeconds=0, fps=30)
put('linkDoctor', code='ok')

# 8. The PC's own network gone; the flight controller silent after it was seen.
put('pcNetwork', state={'state': 'problem', 'text': 'немає жодної підключеної мережі', 'detail': ''})
assert state('pc') == ('bad', 'Мережа ПК: немає жодної підключеної мережі')
put('pcNetwork', state={'state': 'ready', 'text': 'Wi-Fi 192.168.31.15', 'detail': ''})
put('fcLink', streaming=False)
assert state('drone') == ('bad', 'польотник: немає даних')
assert check.property('level') == 'ready', 'the flight controller is «Обладнання»’s, not the bar’s «Зв’язок»'
put('flightAlerts', telemetrySeen=False)
assert state('drone') == ('off', 'польотника не видно')

# ★1: the PC's own Wi-Fi gone while the video is lost: «ПК» is the break, the channel beyond it unknown.
put('connectionsRuntime', selected={'c1': 'local'}, statuses={'c1': {'local': {'state': 'unavailable', 'latencyMs': None, 'label': 'недоступно'}}})
put('linkMonitor', lost=True, lostSeconds=3, fps=0)
put('linkDoctor', code='camera-unreachable', level='lost')
put('pcNetwork', state={'state': 'problem', 'text': 'Wi-Fi ПК відключився (був 192.168.31.15)', 'detail': ''})
assert state('pc') == ('bad', 'Мережа ПК: Wi-Fi ПК відключився (був 192.168.31.15)') and state('channel')[0] == 'unknown'
assert check.property('reason') == 'немає відео 3 с · Мережа ПК: Wi-Fi ПК відключився (був 192.168.31.15)', check.property('reason')
put('pcNetwork', state={'state': 'ready', 'text': 'Wi-Fi 192.168.31.15', 'detail': ''})
# ★4: ZeroTier's own reason for this camera; a lost network is joined again by the station.
put('connectionsRuntime', selected={'c1': 'cloud'}, statuses={'c1': {'cloud': {'state': 'unavailable', 'latencyMs': None, 'label': 'станцію не пускають у мережу групи'}}})
assert state('channel') == ('bad', 'ZeroTier: станцію не пускають у мережу групи'), state('channel')
put('connectionsRuntime', statuses={'c1': {'cloud': {'state': 'unavailable', 'latencyMs': None, 'label': 'ПК не в мережі камери: входжу знову'}}})
assert 'повертаю ПК у мережу ZeroTier камери' in actions(), actions()
put('linkMonitor', lost=False, lostSeconds=0, fps=30)
put('linkDoctor', code='ok')

# 9. No drone (setting up the flight screen): the whole chain grey «не підключено», nothing to do.
put('setupScreen', active=True)
assert all(l['level'] == 'off' and l['value'] == 'не підключено' for l in links().values()), links()
assert actions() == [] and check.property('level') == 'unknown' and check.property('reason') == 'дрона немає'
print('ok')
"""


def test_chain_states():
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
