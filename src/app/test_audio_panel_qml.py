"""«Звук з камери» → «Підсилення» (owner 2026-12-17: «в звук додай підсилення, бо тихо чути»): «Авто» on by default
(the slider shows what it chose and is locked), by hand when «Авто» is off."""

import os
import subprocess
import sys
from pathlib import Path

import test_flight_bar_panels_qml as base

PANEL = r"""
import os
calls = []
Gain = make('Gain', {'state': str, 'text': str, 'available': bool, 'playing': bool, 'muted': bool, 'volume': int,
                     'level': float, 'clipping': bool, 'gainAuto': bool, 'gainDb': int, 'gainNow': int, 'gainMax': int},
            {'toggleMute': ((), None, lambda self: None),
             'setVolume': ((int,), None, lambda self, v: None),
             'setGainAuto': ((bool,), None, lambda self, v: calls.append(('auto', v))),
             'setGainDb': ((int,), None, lambda self, v: calls.append(('db', v)))})
auto = os.environ['GAIN_AUTO'] == '1'
audio = Gain(state='playing', text='звук грає', available=True, playing=True, muted=False, volume=80, level=-20.0,
             clipping=False, gainAuto=auto, gainDb=9, gainNow=17, gainMax=24)
ctx.setContextProperty('cameraAudio', audio)
Link = make('LinkSound', {'sound': bool}, {'setSound': ((bool,), None, lambda self, v: calls.append(('tones', v)))})
link = Link(sound=True)
ctx.setContextProperty('linkPanel', link)
panel = load('AudioPanel.qml')
app.processEvents()
def find(name):
    return [o for o in panel.findChildren(QObject) if o.objectName() == name][0]
slider, text, tick = find('audioGain'), find('audioGainText'), find('audioGainAuto')
shot = os.environ.get('UH_SHOT')
if shot:
    from PySide6.QtQuick import QQuickWindow
    win = QQuickWindow(); win.resize(320, 300); win.setColor('#14181d')
    panel.setProperty('parent', win.contentItem()); panel.setProperty('width', 320)
    win.show()
    for _ in range(40): app.processEvents()
    win.grabWindow().save(shot)
assert slider.property('to') == 24 and slider.property('from') == 0
assert tick.property('checked') == auto
if auto:
    assert not slider.property('enabled') and slider.property('value') == 17, 'shows what «Авто» chose, locked'
    assert text.property('text') == '+17 дБ', text.property('text')
    tick.toggle(); tick.toggled.emit()
    assert calls == [('auto', False)], calls
else:
    assert slider.property('enabled') and slider.property('value') == 9
    assert text.property('text') == '+9 дБ', text.property('text')
    slider.setProperty('value', 15); slider.moved.emit()
    assert calls == [('db', 15)], calls
# The one switch for the link's tones (owner 2026-12-23), with the sound settings, on by default.
tones = find('audioLinkTones')
assert tones.property('checked') and tones.property('text') == 'Сигнал, коли зв’язок погіршується', tones.property('text')
del calls[:]
tones.toggle(); tones.toggled.emit()
assert calls == [('tones', False)], calls
print('ok')
"""


def run(auto):
    script = base.SCRIPT[: base.SCRIPT.index("bar = load(")] + PANEL
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", GAIN_AUTO="1" if auto else "0")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout


def test_auto_gain_is_on_and_the_slider_shows_what_it_chose():
    run(True)


def test_by_hand_the_slider_sets_the_gain():
    run(False)
