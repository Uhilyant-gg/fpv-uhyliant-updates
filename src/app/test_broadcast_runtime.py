from broadcast_runtime import BroadcastRuntime


class FakeSettings:
    NoError = 0

    def __init__(self, values=None):
        self.values = dict(values or {})

    def value(self, key, default=""):
        return self.values.get(key, default)


def test_start_requires_live_video():
    runtime = BroadcastRuntime(FakeSettings({"video-broadcast/destination": "rtsp://example/live"}))
    assert runtime.start() is False
    assert runtime.streaming is False
    assert "Спочатку підключіть камеру" in runtime.status


def test_start_requires_saved_destination():
    runtime = BroadcastRuntime(FakeSettings())
    runtime.setVideoAvailable(True)
    assert runtime.start() is False
    assert runtime.streaming is False
    assert "Не задано адресу трансляції" in runtime.status


def test_runtime_does_not_claim_streaming_without_transport():
    runtime = BroadcastRuntime(FakeSettings({"video-broadcast/destination": "rtsp://example/live"}))
    runtime.setVideoAvailable(True)
    assert runtime.canStart is True
    assert runtime.start() is False
    assert runtime.streaming is False
    assert "транспортного модуля" in runtime.status


def test_recording_is_not_part_of_broadcast_runtime_contract():
    runtime = BroadcastRuntime(FakeSettings({"video-broadcast/destination": "rtsp://example/live"}))
    assert not hasattr(runtime, "recording")
    assert not hasattr(runtime, "setRecordingActive")
