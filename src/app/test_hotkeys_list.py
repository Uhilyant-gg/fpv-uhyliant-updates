"""«Гарячі клавіші» (owner 2026-12-11): the window lists every key of the station from ONE list, HotkeyList.qml.
Every Shortcut in the station's QML must be in that list and everything in the list must be a real Shortcut, so the
window never goes stale when a key is added or removed."""

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
# Standard keys written by name in a Shortcut: what the pilot presses.
STANDARD = {"StandardKey.Undo": "Ctrl+Z"}


def handled_sequences():
    found = {}
    for qml in sorted(HERE.glob("[!_]*.qml")):
        if qml.name == "HotkeyList.qml":
            continue
        text = qml.read_text(encoding="utf-8")
        for block in re.finditer(r"Shortcut\s*\{(.*?)\n\s*\}", text, re.S):
            body = block.group(1)
            one = re.search(r"\bsequence:\s*\"([^\"]+)\"", body)
            many = re.search(r"\bsequences:\s*\[([^\]]*)\]", body)
            seqs = [one.group(1)] if one else []
            if many:
                for part in many.group(1).split(","):
                    part = part.strip()
                    seqs.append(STANDARD.get(part, part.strip('"')))
            assert seqs, f"{qml.name}: a Shortcut without a sequence the test can read: {body[:120]}"
            for seq in seqs:
                found.setdefault(seq, qml.name)
    return found


def listed_sequences():
    text = (HERE / "HotkeyList.qml").read_text(encoding="utf-8")
    out = set()
    for match in re.finditer(r"\bseq:\s*\[([^\]]*)\]", text):
        out.update(s for s in re.findall(r"\"([^\"]+)\"", match.group(1)))
    return out


def test_no_key_restarts_the_video():
    """Removed (owner 2026-12-25): one stray press broke the picture in flight; the station brings the video back itself."""
    assert "F2" not in handled_sequences() and "F2" not in listed_sequences()
    main = (HERE / "Main.qml").read_text(encoding="utf-8")
    recover = main[main.index("function recoverPrimary()") :][:900]
    assert "startSelected();" in recover and "videoRuntime.reconnect()" in recover, "its own recovery is as it was"


def test_every_key_the_station_handles_is_in_the_list_and_back():
    handled, listed = handled_sequences(), listed_sequences()
    missing = {seq: where for seq, where in handled.items() if seq not in listed}
    assert not missing, f"keys handled but not in HotkeyList.qml (add a line there): {missing}"
    stale = listed - set(handled)
    assert not stale, f"keys in HotkeyList.qml that nothing handles: {sorted(stale)}"
    for key in ("M", "O", "R", "T", "H", "S", "Esc", "F1", "?"):
        assert key in listed, key
    assert "Z" not in listed, "«Зона» is gone (owner 2026-12-16)"


SCRIPT = r"""
import os, sys
from pathlib import Path
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow

app = QGuiApplication(sys.argv)
here = Path(os.environ['APP_DIR'])
engine = QQmlEngine()
engine.addImportPath(str(here))
component = QQmlComponent(engine, QUrl.fromLocalFile(str(here / 'HotkeysPanel.qml')))
panel = component.create()
assert panel is not None, component.errorString()
panel.setProperty('flight', True)
window = QQuickWindow()
window.resize(720, 900)
window.setColor('#0d131a')
panel.setParentItem(window.contentItem())
panel.setProperty('x', 16)
panel.setProperty('y', 16)
panel.setProperty('width', 688)
panel.setProperty('height', 868)
window.show()
for _ in range(30):
    app.processEvents()
def titles():
    return [g['title'] for g in panel.property('ordered').toVariant()]


assert titles()[:2] == ['Політ', 'Відео і супровід'], titles()
panel.setProperty('flight', False)
assert titles()[0] == 'Головний екран', titles()
panel.setProperty('flight', True)
for _ in range(10):
    app.processEvents()
if len(sys.argv) > 1 and sys.argv[1]:
    window.grabWindow().save(sys.argv[1])
print('OK')
"""


def test_the_window_shows_the_flight_keys_first():
    env = dict(os.environ, APP_DIR=str(HERE), QT_QPA_PLATFORM=os.environ.get("QT_QPA_PLATFORM", "offscreen"))
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, os.environ.get("HOTKEYS_SHOT", "")],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0 and "OK" in done.stdout, done.stdout + done.stderr
