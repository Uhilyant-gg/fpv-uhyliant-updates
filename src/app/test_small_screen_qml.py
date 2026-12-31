"""A small screen (PC 2: 14" 1920x1080, about 1536x800 points): what was cut or covered there (audit 2026-12-31, F2, F3,
F6, F7). The scale itself is test_screen_fit.py's."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import test_home_connection_qml as base

HERE = Path(__file__).resolve().parent
HEAD = base.SCRIPT[: base.SCRIPT.index("    def check():")]
TAIL = base.SCRIPT[base.SCRIPT.index("    return original_single_shot(delay, verify)") :]

CHECK = r"""    def check():
        callback()
        from PySide6.QtQml import QQmlEngine, QQmlExpression
        app = QGuiApplication.instance()
        window = next(w for w in app.topLevelWindows() if w.objectName() == '' and w.property('connected') is not None and w.property('primaryDetached') is not None)
        def spin():
            for _ in range(15):
                app.processEvents()
            window.grabWindow()
        def run(code):
            expression = QQmlExpression(QQmlEngine.contextForObject(window), window, code)
            value = expression.evaluate()
            assert not expression.hasError(), expression.error().toString()
            return value[0]
        window.showNormal()
        window.setGeometry(0, 0, 1280, 672)
        spin()
        # F7: one camera takes a wider card than a row of many would give it.
        grid = one(window, 'homeCameraGrid')
        assert grid.property('cellWidth') == 480, (grid.width(), grid.property('cellWidth'))
        # F2: two side windows where each gets the width it needs; else the newer one alone.
        opening = '''(function () {
            var closed = [];
            function sheet(name, need) { return { needWidth: need, close: function () { closed.push(name) }, objectName: name }; }
            w.sideSheets = [];
            w.sideSheetOpened(sheet("first", %d));
            w.sideSheetOpened(sheet("second", %d));
            var kept = w.sideSheets.map(function (s) { return s.objectName });
            w.sideSheets = [];
            return kept.join(",") + "|" + closed.join(",");
        })()'''
        for width, first, second, expected in ((1024, 420, 420, 'first,second|'), (1024, 420, 600, 'second|first'),
                                               (1024, 600, 420, 'second|first'), (1280, 420, 600, 'first,second|')):
            window.setGeometry(0, 0, width, 672)
            spin()
            assert run(opening % (first, second)) == expected, (width, first, second, run(opening % (first, second)))
        # F3: the viewer's strip stands below the OSD's top line.
        strip = one(window, 'controlHandover')
        assert QQmlExpression(QQmlEngine.contextForObject(strip), strip, 'anchors.topMargin').evaluate()[0] >= 80
        (root / 'home-connection-tested').write_text('ok')
        window.setProperty('closingDown', True)  # a programmatic quit never asks «Вийти?»
        app.quit()
"""


def test_cards_side_windows_and_the_viewers_strip():
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=temp, PYTHONIOENCODING="utf-8")
        result = subprocess.run(
            [sys.executable, "-c", HEAD + CHECK + TAIL, temp],
            cwd=str(HERE),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        assert result.returncode == 0 and (Path(temp) / "home-connection-tested").exists(), result.stderr[-3000:]


def test_long_side_windows_always_show_that_there_is_more_below():
    # F6: at 1536x800 points the bottom of these was under the fold with nothing to say so.
    for name in (
        "BroadcastSettingsPanel", "ConnectionPanel", "ControllerPanel", "DataTransferPanel", "HardwarePanel",
        "OsdSettingsPanel", "RecordingSettingsPanel", "StarlinkPanel", "StreamChartsPanel", "VideoPresetsPanel",
    ):  # fmt: skip
        text = (HERE / f"{name}.qml").read_text(encoding="utf-8")
        assert ".contentHeight > " in text and "ScrollBar.AlwaysOn : ScrollBar.AsNeeded" in text, name


def test_the_video_presets_window_asks_for_its_width():
    assert "needWidth: 600" in (HERE / "VideoPresetsPopup.qml").read_text(encoding="utf-8")
