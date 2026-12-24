"""«Графіки потоків» (owner 2026-12-16): the window a click on the flight bar's delay graph opens — seven 15-minute charts,
camera 1 and camera 2 lines, the preset targets dashed, the Starlink and temperature charts only when there is data."""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCRIPT = r"""
import math, os, sys
from PySide6.QtCore import Property, QObject, QUrl, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 — the root is a QQuickWindow

SHOT = sys.argv[1] if len(sys.argv) > 1 else ''
app = QGuiApplication(sys.argv)


def fake(**values):
    attrs = {'changed': Signal()}
    for k, v in values.items():
        attrs[k] = Property('QVariantMap' if isinstance(v, dict) else type(v), (lambda n: lambda self: self.v[n])(k), notify=attrs['changed'])
    obj = type('Fake_' + '_'.join(values), (QObject,), attrs)()
    obj.v = dict(values)
    return obj


N = 180
def wave(base, amp, period=40, phase=0.0):
    return [round(base + amp * math.sin((i + phase) / period * 2 * math.pi), 1) for i in range(N)]
lost = [140 <= i <= 146 for i in range(N)]
def cut(values):
    return [None if lost[i] else v for i, v in enumerate(values)]
hist = {'step': 5, 'span': 900, 'lost': lost,
        'delay': cut(wave(70, 15)), 'delay2': cut(wave(95, 20, phase=8)),
        'loss': cut(wave(0.6, 0.5)), 'loss2': cut(wave(1.4, 1.0, phase=5)),
        'kbps': cut(wave(2300, 250)), 'kbps2': cut(wave(400, 60)),
        'target': [2560] * N, 'target2': [420] * N,
        'fps': cut([30] * N), 'fps2': cut([25] * N),
        'ping': cut(wave(45, 8)), 'server': cut(wave(28, 4)),
        'temp': [None] * N}
watch = fake(history=hist, tempLimit=87)
dish = fake(chartHistory={})
engine = QQmlApplicationEngine()
here = os.environ['APP_DIR']
engine.addImportPath(here)
ctx = engine.rootContext()
ctx.setContextProperty('linkWatch', watch)
ctx.setContextProperty('starlinkDish', dish)
engine.loadData(b'''
import QtQuick
import QtQuick.Controls
ApplicationWindow {
 width: 460; height: 1500; visible: true
 color: "#141a22"
 StreamChartsPanel { objectName: "panel"; anchors.fill: parent; anchors.margins: 12 }
}
''', QUrl.fromLocalFile(here + '/'))
assert engine.rootObjects(), 'QML did not load'
window = engine.rootObjects()[0]


def pump(n=20):
    for _ in range(n):
        app.processEvents()


def find(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find(child, name)
        if hit is not None:
            return hit
    return None


def text_in(item, name):
    return find(item, name).property('text')


pump()
root = window.contentItem()
panel = find(root, 'panel')
charts = {n: find(panel, n) for n in ('streamDelayChart', 'streamLossChart', 'streamBitrateChart', 'streamFpsChart',
                                      'streamStarlinkChart', 'streamPingChart', 'streamTempChart')}
assert all(charts.values()), charts
# Per camera: camera 1 and camera 2 now, «мін · сер · макс» under each.
assert text_in(charts['streamDelayChart'], 'chartNow2').startswith('Кам 2 ')
assert text_in(charts['streamDelayChart'], 'chartStats').startswith('мін ')
assert text_in(charts['streamFpsChart'], 'chartNow') == 'Кам 1 30' and text_in(charts['streamFpsChart'], 'chartNow2') == 'Кам 2 25'
# The bitrate's dashed targets: the scale fits them; the stats stay the lines' own.
bitrate = charts['streamBitrateChart']
assert bitrate.property('plotMax') >= 2.56 and bitrate.property('maxValue') < 2.56, (bitrate.property('plotMax'), bitrate.property('maxValue'))
assert len(bitrate.property('targets').toVariant() if hasattr(bitrate.property('targets'), 'toVariant') else bitrate.property('targets')) == N
# The ping chart: the drone and the server.
assert text_in(charts['streamPingChart'], 'chartNow').startswith('дрон ') and text_in(charts['streamPingChart'], 'chartNow2').startswith('сервер ')
# No dish, no temperature: those charts are left out (no empty axes).
assert not charts['streamStarlinkChart'].property('visible') and not charts['streamTempChart'].property('visible')
# The dish's own history and the camera's temperature come: shown, the dashed line at the camera's easing threshold.
dish.v['chartHistory'] = {'step': 5, 'span': 900, 'lost': lost, 'down': wave(0.4, 0.1), 'up': wave(3.0, 0.6)}
dish.changed.emit()
hist['temp'] = wave(82, 3, period=90)
watch.changed.emit()
pump()
assert charts['streamStarlinkChart'].property('visible') and charts['streamTempChart'].property('visible')
assert text_in(charts['streamStarlinkChart'], 'chartNow').startswith('вниз ') and text_in(charts['streamStarlinkChart'], 'chartNow2').startswith('вгору ')
assert charts['streamTempChart'].property('threshold') == 87 and '87 °C' in text_in(panel, 'streamChartsLegend')
# The link is gone at the newest point: no value «now», never the last one of before (bench 2.1.45, «Вік команд»).
gone = dict(hist)
gone['delay'] = list(hist['delay'][:-1]) + [None]
gone['lost'] = list(hist['lost'][:-1]) + [True]
watch.v['history'] = gone
watch.changed.emit()
pump()
assert text_in(charts['streamDelayChart'], 'chartNow') == 'Кам 1 —', text_in(charts['streamDelayChart'], 'chartNow')
assert text_in(charts['streamDelayChart'], 'chartStats').startswith('мін '), 'the past is still there'
watch.v['history'] = dict(gone, lost=list(hist['lost'][:-1]) + [False])  # only not measured yet: the last one stays
watch.changed.emit()
pump()
assert '—' not in text_in(charts['streamDelayChart'], 'chartNow')
# No video at all: «немає даних», not empty axes.
watch.v['history'] = {'step': 5, 'span': 900, 'lost': [], 'delay': [], 'loss': []}
watch.changed.emit()
pump()
assert text_in(charts['streamDelayChart'], 'chartStats') == 'немає даних'
assert not charts['streamTempChart'].property('visible')
if SHOT:
    watch.v['history'] = hist
    watch.changed.emit()
    pump(40)
    window.grabWindow().save(SHOT)
print('ok')
"""


def run(shot=""):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8", APP_DIR=str(HERE))
    env.setdefault("QT_QUICK_BACKEND", "software")
    return subprocess.run(
        [sys.executable, "-", shot],
        input=SCRIPT,
        cwd=HERE,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )


def test_the_stream_charts_window():
    result = run(os.environ.get("STREAM_CHARTS_SHOT", ""))
    assert result.returncode == 0 and "ok" in result.stdout, result.stdout[-3000:] + result.stderr[-3000:]


def test_the_links_window_opens_it():
    panel = (HERE / "ConnectionPanel.qml").read_text(encoding="utf-8")
    sheet = (HERE / "ConnectionSheet.qml").read_text(encoding="utf-8")
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    assert "onClicked: root.openCharts()" in panel
    assert "onOpenCharts:" in sheet and "streamChartsPopup.open()" in sheet and "streamChartsPopup," in main
