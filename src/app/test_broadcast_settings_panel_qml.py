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


def test_broadcast_destination_accepts_the_ways_a_publisher_speaks():
    assert 'objectName: "broadcastDestination"' in PANEL
    assert "rtsp:// або rtsps://" not in PANEL  # the message names every accepted scheme
    assert "rtsp://, srt:// або rtmp://" in PANEL
    assert "Адресу не задано" in PANEL
    assert "rtsp://сервер/потік" in PANEL


def test_broadcast_choices_match_the_recording_tab():
    for label in ("Вміст", "Розмір", "Кадри", "Якість"):
        assert 'label: "%s"' % label in PANEL, label
    for value in ("Чисте відео", "Як на екрані", "Вибрати", "1080p", "720p", "480p", "Висока", "Середня", "Економна"):
        assert value in PANEL, value
    assert 'objectName: "broadcastOption-content-clean"' not in PANEL  # objectNames are built at run time
    assert 'broadcastRuntime.setOption(choice.key, modelData.value)' in PANEL
    assert 'broadcastRuntime.setOption(modelData.key, on ? "0" : "1")' in PANEL
    assert "OSD станції" in PANEL and "Вікна потоків" in PANEL


def test_broadcast_options_are_locked_while_streaming():
    assert PANEL.count("enabled: !broadcastRuntime.streaming") >= 2


def test_broadcast_panel_explains_the_clean_and_composed_ways():
    assert "без перекодування" in PANEL and "за будь-якого з'єднання" in PANEL
    assert "Кодується на станції" in PANEL
    assert "потрібен кодувальник у комплекті станції" in PANEL
    assert 'objectName: "broadcastEncoderNote"' in PANEL


def test_broadcast_panel_does_not_promise_unsupported_things():
    for stale in ("SRT ще не підтримується", "includeOsd", "includeWindows"):
        assert stale not in PANEL
