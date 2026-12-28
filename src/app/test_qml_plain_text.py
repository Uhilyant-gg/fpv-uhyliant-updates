"""Every text of the windows is plain text (PlainText.qml): a name from outside is shown as it is written.

A new bare ``Text {`` fails here: write ``PlainText {``. A text that needs markup says its ``textFormat`` itself, is listed
in MARKUP and holds no words from outside."""

import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Files whose own fixed words are marked up (bold, colour); KeyValueGrid escapes what it shows (esc).
MARKUP = {'InstructionsPanel.qml': 2, 'KeyValueGrid.qml': 1, 'OsdSettingsPanel.qml': 1}
CONTROLS = 'Button|CheckBox|RadioButton|Switch|ComboBox|MenuItem|ItemDelegate|ToolButton|TabButton'
# Choices whose names are the station's own words (target_look.py), and a line with a PlainText of its own.
OWN_WORDS = ('"targetMode_"', '"targetShape_"', 'switchName:')
NAME = re.compile(r'\.(name|callsign|email|stationName|serverName|serverOwner|ssid|hostname)\b')


def sources():
    return {p.name: p.read_text(encoding='utf-8') for p in sorted(HERE.glob('[!_]*.qml'))}


def block(text, start):
    """The {…} that opens at ``start`` (strings and // comments skipped)."""
    depth, quote, i = 0, '', start
    while i < len(text):
        c = text[i]
        if quote:
            if c == '\\':
                i += 1
            elif c == quote:
                quote = ''
        elif c in '"\'`':
            quote = c
        elif text.startswith('//', i):
            i = text.find('\n', i)
            continue
        elif c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if not depth:
                return text[start : i + 1]
        i += 1
    raise AssertionError('no end of a block')


def own(body):
    """A block without the blocks inside it: only its own properties."""
    out, depth = [], 0
    for c in body[1:-1]:
        depth += c == '{'
        if not depth:
            out.append(c)
        depth -= c == '}'
    return ''.join(out)


def where(name, text, at):
    return '%s:%d' % (name, text.count('\n', 0, at) + 1)


def test_no_bare_text():
    bare, marked = [], {}
    for name, text in sources().items():
        if name == 'PlainText.qml':
            continue
        for found in re.finditer(r'(?<![\w.])(?:component\s+\w+\s*:\s*)?(?:Text|Label)\s*\{', text):
            if re.match(r'\s*property\b|.*\bkey:', block(text, found.end() - 1)[1:60]):
                continue  # the picture boxes' own «component Label», not a control
            if re.search(r'textFormat:\s*Text\.(StyledText|RichText)', own(block(text, found.end() - 1))):
                marked[name] = marked.get(name, 0) + 1
            else:
                bare.append(where(name, text, found.start()))
    assert not bare, 'write PlainText { instead of Text {: ' + ', '.join(bare)
    assert marked == MARKUP, 'a text with markup is listed in MARKUP and shows no words from outside'


def test_a_name_on_a_button_or_in_a_hint_is_plain_too():
    """Qt's own label of a button and its attached hint guess markup: a name goes there through PlainText / HoverHint."""
    bad = []
    for name, text in sources().items():
        for found in re.finditer(r'(?<!\w)\w*(?:%s)\s*\{' % CONTROLS, text):
            body = block(text, found.end() - 1)
            shown = re.search(r'(?:^|[\s;])text:\s*([^\n;]*)', own(body))
            if any(word in own(body) for word in OWN_WORDS):
                continue
            if shown and 'contentItem' not in own(body) and NAME.search(re.sub(r'"[^"]*"', '', shown.group(1))):
                bad.append(where(name, text, found.start()))
        for found in re.finditer(r'(?<!\w)ComboBox\s*\{', text):
            if not re.search(r'\bdelegate:', own(block(text, found.end() - 1))):
                bad.append(where(name, text, found.start()))
        for found in re.finditer(r'ToolTip\.text:\s*([^\n;}]*)', text):
            if not re.fullmatch(r'\s*("[^"]*"|Accessible\.name)\s*', found.group(1)):
                bad.append(where(name, text, found.start()))
        for found in re.finditer(r'(?<!\w)ToolTip\s*\{', text):
            if 'contentItem' not in own(block(text, found.end() - 1)):
                bad.append(where(name, text, found.start()))
    assert not bad, 'a name needs its own contentItem: PlainText {…} (a hint: HoverHint): ' + ', '.join(bad)


SHOWN = r"""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
engine = QQmlEngine()
component = QQmlComponent(engine)
component.setData(b'''import QtQuick
Item {
 property alias lines: shown.lineCount
 property alias wide: shown.implicitWidth
 property alias same: escaped.implicitWidth
 PlainText { id: shown; text: "<b>A</b><br>B" }
 Text { id: escaped; textFormat: Text.StyledText; text: "&lt;b&gt;A&lt;/b&gt;&lt;br&gt;B" }
}''', QUrl.fromLocalFile(os.path.abspath('Probe.qml')))
item = component.create()
assert item is not None, component.errors()
assert item.property('lines') == 1 and abs(item.property('wide') - item.property('same')) < 1
print('ok')
"""


def test_plain_text_shows_the_signs_themselves():
    done = subprocess.run(
        [sys.executable, '-c', SHOWN], cwd=HERE, capture_output=True, text=True, timeout=60, check=False
    )
    assert done.returncode == 0 and 'ok' in done.stdout, done.stdout + done.stderr
