from pathlib import Path


ROOT = Path(__file__).resolve().parent
PANEL = (ROOT / "BroadcastSettingsPanel.qml").read_text(encoding="utf-8")
STATION = (ROOT / "StationPanel.qml").read_text(encoding="utf-8")
RECORDING = (ROOT / "RecordingPanel.qml").read_text(encoding="utf-8")


def test_station_settings_exposes_separate_video_broadcast_tab():
    assert 'objectName: "stationBroadcastTab"' in STATION
    assert 'text: "Трансляція відео"' in STATION
    assert 'BroadcastSettingsPanel { objectName: "broadcastSettingsPanel" }' in STATION


def test_broadcast_panel_is_configuration_only():
    assert "Запуск, зупинка й поточний стан — на польотному екрані" in PANEL
    assert "startBroadcast" not in PANEL
    assert "stopBroadcast" not in PANEL


def test_broadcast_and_recording_settings_are_independent():
    assert 'category: "video-broadcast"' in PANEL
    assert "dvrRuntime" not in PANEL
    assert "broadcastSettings" not in RECORDING


def test_broadcast_destination_has_human_validation():
    assert 'objectName: "broadcastDestination"' in PANEL
    assert "rtsp:// або rtsps://" in PANEL
    assert "Адресу не задано" in PANEL
    assert "rtsp://сервер/потік" in PANEL


def test_broadcast_panel_states_what_is_sent():
    assert "Чисте відео камери" in PANEL
    assert "без перекодування" in PANEL
    assert "OSD станції та додаткові вікна залишаються на станції" in PANEL
    assert "Станція передає" in PANEL
    assert "SRT ще не підтримується" in PANEL


def test_broadcast_panel_does_not_promise_unsupported_composition():
    for unavailable in ("Як на екрані", "Вікна потоків", "includeOsd", "includeWindows", "srt://"):
        assert unavailable not in PANEL
