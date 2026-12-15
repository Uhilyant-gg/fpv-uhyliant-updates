"""Side-by-side check of the station's windows against the approved mockups (docs/design/windows-concept, 2026-12-15).

Renders a window's QML panel offscreen with the mockup's sample data injected (fake runtimes, see SCENARIOS) and puts it
next to the mockup's own screenshot, one PNG per window:

    python tools/window_shots.py <out-folder> [window ...]      # windows: connection hardware controller starlink

The mockup screenshots are made with Chrome headless from the HTML files (needs the Tabler webfont from jsdelivr).
Windows only (Segoe UI from C:/Windows/Fonts). A developer tool: nothing here runs in the station.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src" / "app"
CONCEPT = ROOT / "docs" / "design" / "windows-concept"
CHROME = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]

# window → (mockup file, viewport width, the window's index among the mockup's windows, panel QML, panel width)
WINDOWS = {
    "connection": ("1-windows-compact.html", 1152, 0, "ConnectionPanel.qml", 360),
    "connection-expanded": ("2-windows-expanded.html", 1152, 0, "ConnectionPanel.qml", 546),
    "hardware": ("1-windows-compact.html", 1152, 1, "HardwarePanel.qml", 360),
    "hardware-expanded": ("2-windows-expanded.html", 1152, 1, "HardwarePanel.qml", 546),
    "controller": ("1-windows-compact.html", 1152, 2, "ControllerPanel.qml", 360),
    "starlink": ("3-starlink-full.html", 700, 0, "StarlinkPanel.qml", 640),
}


def wave(n, base, amp, shift):
    return [base + amp * math.sin(i * 0.7 + shift) + amp * 0.6 * math.sin(i * 1.9 + shift * 2) for i in range(n)]


def stretch(points, n=180):
    """The mockup's 30 points spread over the station's 180 (15 min in 5-s points)."""
    return [points[min(len(points) - 1, i * len(points) // n)] for i in range(n)]


def mockup_shot(name: str, out: Path) -> Path:
    html, width, _, _, _ = WINDOWS[name]
    shot = out / ("mockup-" + html.replace(".html", ".png"))
    if not shot.exists():
        chrome = next((c for c in CHROME if Path(c).exists()), None)
        if chrome is None:
            raise SystemExit("Chrome or Edge is needed for the mockup screenshots")
        url = (CONCEPT / html).resolve().as_uri()
        subprocess.run(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                f"--window-size={width},1600",
                "--virtual-time-budget=8000",
                f"--screenshot={shot}",
                url,
            ],
            check=False,
            capture_output=True,
            timeout=120,
        )
    return shot


def crop_window(shot: Path, index: int):
    """The index-th window of the mockup: the boxes painted in the window colour #1b2027."""
    from PIL import Image

    image = Image.open(shot).convert("RGB")
    w, h = image.size
    px = image.load()
    target = (0x1B, 0x20, 0x27)

    def near(p):
        return all(abs(a - b) <= 2 for a, b in zip(p, target))

    # Columns where a window starts: scan a row near the top of the windows.
    boxes = []
    for y in range(10, min(h, 200)):
        xs = [x for x in range(w) if near(px[x, y])]
        if len(xs) > 100:
            runs, start = [], xs[0]
            for a, b in zip(xs, xs[1:] + [None]):
                if b is None or b != a + 1:
                    if a - start > 100:
                        runs.append((start, a))
                    start = b
            if runs:
                for x0, x1 in runs:
                    col = [yy for yy in range(h) if near(px[(x0 + x1) // 2, yy])]
                    boxes.append((x0 - 1, y - 1, x1 + 2, col[-1] + 2))
                break
    x0, y0, x1, y1 = boxes[index]
    return image.crop((x0, y0, x1, y1))


SCRIPT = r"""
import json, math, sys
from pathlib import Path
from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle

app = QGuiApplication(sys.argv)
QQuickStyle.setStyle('Basic')
spec = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))

def make(cls_name, fields, slots):
    attrs = {'changed': Signal()}
    for name, value in fields.items():
        kind = bool if isinstance(value, bool) else int if isinstance(value, int) else float if isinstance(value, float) \
            else str if isinstance(value, str) else 'QVariantList' if isinstance(value, list) else 'QVariantMap'
        attrs[name] = Property(kind, (lambda n: lambda self: self._v[n])(name), notify=attrs['changed'])
    for name, (args, result, value) in slots.items():
        def fn(self, *a, _v=value):
            return _v
        fn.__name__ = name
        types = [{'str': str, 'int': int, 'bool': bool, 'var': 'QVariant'}[a] for a in args]
        kind = {'str': str, 'int': int, 'bool': bool, 'map': 'QVariantMap', 'list': 'QVariantList', None: None}[result]
        attrs[name] = Slot(*types, result=kind)(fn) if kind is not None else Slot(*types)(fn)
    attrs['__init__'] = lambda self, **v: (QObject.__init__(self), setattr(self, '_v', v))[0]
    return type(cls_name, (QObject,), attrs)

engine = QQmlEngine()
objs = {}
for name, body in spec['context'].items():
    cls = make(name[0].upper() + name[1:], body.get('props', {}), body.get('slots', {}))
    objs[name] = cls(**body.get('props', {}))
    engine.rootContext().setContextProperty(name, objs[name])
win = QQuickWindow()
win.setColor('#11151a')
qml = '''
import QtQuick
Item {
  width: %(w)d + 48; height: 1600
  Rectangle {
    id: frame
    x: 24; y: 24; width: %(w)d
    height: panel.fitHeight + 26
    radius: 12; color: "#1b2027"; border.color: Qt.rgba(1, 1, 1, 0.08)
    %(panel)s { id: panel; anchors.fill: parent; anchors.margins: 12; %(init)s }
  }
  readonly property real shotHeight: frame.height + 48
}
''' % {'w': spec['width'], 'panel': spec['panel'], 'init': spec.get('init', '')}
component = QQmlComponent(engine)
component.setData(qml.encode('utf-8'), QUrl.fromLocalFile(str(Path('shot.qml').resolve())))
root = component.create()
assert root is not None, [e.toString() for e in component.errors()]
root.setParentItem(win.contentItem())
for i in range(20):
    app.processEvents()
win.resize(int(root.property('width')), int(root.property('shotHeight')))
win.show()
import time
for i in range(40):
    app.processEvents(); time.sleep(0.02)
win.resize(int(root.property('width')), int(root.property('shotHeight')))
for i in range(20):
    app.processEvents(); time.sleep(0.02)
win.grabWindow().save(sys.argv[2])
print('ok')
"""


def render(name: str, scenario: dict, out: Path) -> Path:
    spec_path = out / f"{name}.json"
    spec_path.write_text(json.dumps(scenario, ensure_ascii=False), encoding="utf-8")
    shot = out / f"station-{name}.png"
    env = dict(
        os.environ,
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_BACKEND="software",
        QT_QPA_FONTDIR="C:/Windows/Fonts",
        PYTHONIOENCODING="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, str(spec_path), str(shot)],
        cwd=APP,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0 or not shot.exists():
        raise SystemExit(f"{name}: render failed\n{result.stdout}\n{result.stderr}")
    return shot


def side_by_side(name: str, mock, station: Path, out: Path) -> Path:
    from PIL import Image, ImageDraw

    right = Image.open(station).convert("RGB")
    gap, top = 24, 28
    width = mock.width + right.width + gap * 3
    height = max(mock.height, right.height) + top + gap
    canvas = Image.new("RGB", (width, height), (17, 21, 26))
    draw = ImageDraw.Draw(canvas)
    from PIL import ImageFont

    try:
        font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 13)
    except OSError:
        font = None
    draw.text((gap, 7), "Макет (затверджено 2026-12-15)", fill=(154, 164, 178), font=font)
    draw.text((gap * 2 + mock.width, 7), "Станція (QML, ті самі дані)", fill=(154, 164, 178), font=font)
    canvas.paste(mock, (gap, top))
    canvas.paste(right.crop((24 - 1, 24 - 1, right.width - 23, right.height - 23)), (gap * 2 + mock.width, top))
    path = out / f"compare-{name}.png"
    canvas.save(path)
    return path


def main(argv) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    out = Path(argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import importlib

    from window_shot_scenarios import SCENARIOS

    # One scenario module per window may live next to it: tools/window_shot_scenarios_<window>.py with its own SCENARIOS.
    for extra in sorted(Path(__file__).resolve().parent.glob("window_shot_scenarios_*.py")):
        SCENARIOS = {**SCENARIOS, **importlib.import_module(extra.stem).SCENARIOS}

    for name in argv[2:] or list(SCENARIOS):
        html, _, index, panel, width = WINDOWS[name]
        scenario = dict(SCENARIOS[name](), panel=panel.replace(".qml", ""), width=width)
        mock = crop_window(mockup_shot(name, out), index)
        print(side_by_side(name, mock, render(name, scenario, out), out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
