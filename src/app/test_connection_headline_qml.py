"""«Зв’язок»: the top line (owner 2026-12-10, point 1), «зв’язок погіршується» on the bar (point 5) and the
hover hints on the chain's links (point 6). Same fake station as test_connection_chain_qml, plus link_watch."""

import os
import subprocess
import sys
from pathlib import Path

from test_connection_chain_qml import SCRIPT as CHAIN

_head, _rest = CHAIN.split("engine = QQmlEngine()", 1)
_setup = _rest.split("# 1. All well", 1)[0]

SCRIPT = (
    _head
    + "Watch = make('Watch', {'worsening': bool, 'trendText': str})\n"
    + "props['linkWatch'] = Watch(worsening=False, trendText='')\n"
    + "engine = QQmlEngine()"
    + _setup
    + r"""
def head():
    h = check.property('headline').toVariant()
    return h['level'], h['text']

# All well: green, the channel and its delay.
assert head() == ('ok', 'Усе гаразд · Локальна · 4 мс'), head()

# Loss: what is wrong → what the station does.
doctor(lossPct=6.0)
assert head() == ('warn', 'Втрати 6 % → станція вмикає захист від втрат; не мине — знизьте пресет'), head()
doctor(lossPct=0.0)

# The camera gone: first the station looks for it, after 10 s the pilot is told what to check.
put('connectionsRuntime', statuses={'c1': {'local': {'state': 'unavailable', 'latencyMs': None, 'label': 'недоступно'}}})
put('linkMonitor', lost=True, lostSeconds=4, fps=0)
put('linkDoctor', code='camera-unreachable', level='lost', text='Камера не відповідає в локальній мережі')
assert head() == ('bad', 'Відео немає: камера не відповідає в локальній мережі → шукаю камеру й перепідключаю відео'), head()
put('linkMonitor', lostSeconds=12)
assert head() == ('bad', 'Відео немає: камера не відповідає в локальній мережі → шукаю камеру й перепідключаю відео'), head()

# The firewall: only the pilot can give Windows' «Так».
put('videoFirewall', state='blocked')
level, text = head()
assert level == 'bad' and text.startswith('Відео немає: брандмауер Windows не пропускає відео по UDP → потрібен дозвіл Windows'), head()
put('videoFirewall', state='ok')
put('connectionsRuntime', statuses={'c1': {'local': {'state': 'available', 'latencyMs': 4, 'label': '4 мс'}}})
put('linkMonitor', lost=False, lostSeconds=0, fps=30)
put('linkDoctor', code='ok', level='ok', text='')
assert head()[0] == 'ok', head()

# «Зв’язок погіршується»: amber on the bar and the top line, before any link is amber of its own.
put('linkWatch', worsening=True, trendText='втрати ростуть 0,5 → 2,5 %')
assert check.property('level') == 'attention' and check.property('reason') == 'зв’язок погіршується'
assert head() == ('warn', 'Зв’язок погіршується: втрати ростуть 0,5 → 2,5 % → тримайте дрон ближче, станція стежить'), head()
# A real amber link outranks the trend in the top line.
doctor(lossPct=4.0)
assert head()[1].startswith('Втрати 4 %'), head()
doctor(lossPct=0.0)
# Not during an outage: the outage itself is said.
put('linkMonitor', lost=True, lostSeconds=2, fps=0)
assert not check.property('worsening')
put('linkMonitor', lost=False, lostSeconds=0, fps=30)
put('linkWatch', worsening=False, trendText='')
assert check.property('level') == 'ready'

# Audit E2: the video lost and no link to blame (the PC's network notice only) — never «✓» or «Усе гаразд».
put('linkDoctor', code='pc-offline', level='lost', text='')
put('linkMonitor', lost=True, lostSeconds=7, fps=0)
assert check.property('level') == 'problem', (check.property('level'), head())
assert check.property('reason') != '' and head()[0] == 'bad' and 'Відео немає' in head()[1], head()
put('linkDoctor', code='ok', level='ok', text='')
put('linkMonitor', lost=False, lostSeconds=0, fps=30)

# Hover hints: what the link is and what can break there.
from PySide6.QtCore import QMetaObject, Q_RETURN_ARG, Q_ARG
for key, words in (('drone', 'Польотник'), ('camera', 'живлення камери'), ('channel', 'брандмауер'),
                   ('internet', 'роутер'), ('pc', 'Wi-Fi')):
    hint = QMetaObject.invokeMethod(check, 'hintFor', Q_RETURN_ARG('QVariant'), Q_ARG('QVariant', key))
    assert words in hint and hint.endswith('Натисніть — цифри цієї ланки.'), (key, hint)

# No drone: grey, no advice.
put('setupScreen', active=True)
assert head() == ('off', 'Дрона немає — налаштування екрана'), head()
print('ok')
"""
)


def test_headline_trend_and_hints():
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
