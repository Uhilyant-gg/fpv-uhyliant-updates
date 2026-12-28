"""Broadcast settings: its own tab in the station settings, three choices of picture, a secret
address, and an interface that only uses what the real runtime has."""

import re
import subprocess
import sys
import os
from pathlib import Path

from source_text import SourceText, main_qml_text

ROOT = Path(__file__).resolve().parent
PANEL = (ROOT / "BroadcastSettingsPanel.qml").read_text(encoding="utf-8")
MAIN = SourceText(main_qml_text(ROOT))
STATION = (ROOT / "DataTransferPanel.qml").read_text(encoding="utf-8")
RECORDING = (ROOT / "RecordingPanel.qml").read_text(encoding="utf-8")


def test_broadcast_is_its_own_tab_in_the_station_settings():
    assert '{key:"broadcast",label:"Трансляція"' in MAIN
    assert "broadcast:broadcastPage" in MAIN
    assert "Component{id:broadcastPage;BroadcastSettingsPanel{}}" in MAIN
    assert "BroadcastSettingsPanel" not in STATION


def test_three_choices_of_what_goes_on_air():
    for value, label in (("clean", "Чисте відео"), ("osd", "Відео з OSD"), ("screen", "Усе як на екрані")):
        assert '{value: "%s", text: "%s"' % (value, label) in PANEL
    assert 'broadcastRuntime.setOption("content", value)' in PANEL
    assert "всі вікна додаткових потоків" in PANEL
    assert 'objectName: "broadcastOption-map"' in PANEL and "Глядачі побачать, де дрон і дім" in PANEL
    assert 'objectName: "broadcastSecondNote"' in PANEL and "камера 2 вже є в трансляції" in PANEL


def test_quality_size_and_frames_are_the_pilots_choice():
    for label in ("Розмір", "Кадри", "Бітрейт"):
        assert 'label: "%s"' % label in PANEL, label
    for value in ("1080p", "720p", "480p", "60", "30", "25", "4 Мбіт/с", "2,5 Мбіт/с", "1,2 Мбіт/с"):
        assert value in PANEL, value


def test_any_kind_of_address_is_accepted_and_kept_secret():
    for scheme in ("rtsp://", "rtsps://", "rtmp://", "rtmps://", "srt://"):
        assert scheme in PANEL, scheme
    assert "echoMode: TextInput.Password" in PANEL
    assert "broadcastRuntime.destinationMasked" in PANEL
    assert "broadcastRuntime.saveDestination(destinationField.text)" in PANEL
    # The address never goes to plain settings from QML.
    assert "Settings {" not in PANEL and 'category: "video-broadcast"' not in PANEL


def test_broadcast_panel_is_configuration_only_and_locked_while_on_air():
    assert "Запуск, зупинка й поточний стан — на польотному екрані" in PANEL
    assert "readonly property bool locked: broadcastRuntime.active" in PANEL
    assert PANEL.count("enabled: !root.locked") >= 4
    assert "dvrRuntime" not in PANEL and "broadcastRuntime" not in RECORDING


def test_the_interface_uses_only_what_the_real_runtime_has():
    """A fake runtime once hid a missing toggle(): the LIVE button did nothing in the real app."""
    used = set()
    for path in ROOT.glob("[!_]*.qml"):
        used |= set(re.findall(r"broadcastRuntime\.([A-Za-z_]\w*)", path.read_text(encoding="utf-8")))
    assert {"toggle", "active", "streaming", "destinationSet"} <= used
    script = (
        "import sys, json\n"
        "from PySide6.QtCore import QCoreApplication\n"
        "app = QCoreApplication([])\n"
        "from broadcast_runtime import BroadcastRuntime\n"
        "runtime = BroadcastRuntime(settings=type('S', (), {'value': lambda s, k, d='': d, 'setValue': lambda s, k, v: None})())\n"
        "meta = runtime.metaObject()\n"
        "names = {meta.property(i).name() for i in range(meta.propertyCount())}\n"
        "names |= {bytes(meta.method(i).name()).decode() for i in range(meta.methodCount())}\n"
        "print(json.dumps(sorted(names)))\n"
    )
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    exposed = set(__import__("json").loads(out.stdout.strip().splitlines()[-1]))
    missing = sorted(used - exposed)
    assert not missing, f"QML uses broadcastRuntime members that do not exist: {missing}"


def test_state_on_top_and_every_option_keeps_its_control():
    """Owner 2026-12-16: the concept style — a verdict card, grouped rows, «Камера 2 · USB»."""
    from broadcast_runtime import OPTIONS

    for title in ("Адресу не задано", "Готово до трансляції", "Йде трансляція"):
        assert title in PANEL, title
    for key in OPTIONS:
        control = "broadcastContent" if key == "content" else "broadcastOption-" + key
        assert control in PANEL, key
        assert 'setOption("%s",' % key in PANEL, key
    assert '"Камера 2 · USB"' in PANEL and "USB-відео" not in PANEL
