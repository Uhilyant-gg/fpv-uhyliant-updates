from camera_metrics import CameraMetrics, parse_sent


def test_reads_the_bitrate_whatever_the_name():
    text = """# HELP venc0_bitrate_kbps encoder
venc0_bitrate_kbps 4012
venc1_bitrate_kbps 812.4
isp_again 1024
"""
    assert parse_sent(text) == {"0": 4012, "1": 812}
    assert parse_sent('venc_bitrate_kbps{chn="2"} 1500') == {"2": 1500}
    assert parse_sent("venc_bitrate_bps 3000000") == {"0": 3000}
    assert parse_sent("<html>not metrics</html>") == {}


class _Devices:
    activeId = "cam"


def test_the_agent_gives_the_numbers_and_a_silent_agent_drops_them():
    now = [100.0]
    devices = _Devices()
    metrics = CameraMetrics(devices, None, clock=lambda: now[0])
    metrics.take_agent_report({"metricsOk": True, "sent": {"0": 3900}})
    assert metrics.sent == {"0": 3900}
    metrics.take_agent_report({"metricsOk": False, "sent": {}})
    now[0] += 3
    metrics.poll()
    assert metrics.sent == {"0": 3900}, "one missed report keeps the number"
    now[0] += 10
    metrics.poll()
    assert metrics.sent == {}


def test_another_camera_starts_afresh():
    devices = _Devices()
    metrics = CameraMetrics(devices, None)
    metrics.take_agent_report({"metricsOk": True, "sent": {"0": 3900}})
    devices.activeId = "other"
    metrics.poll()
    assert metrics.sent == {}


def test_our_agents_own_count_and_other_encoder_names_are_kbit_per_second():
    """Our firmware: Waybeam has no /metrics, the agent sends «venc0_bitrate_kbps N» it counted itself (bytes × 8 /
    ms = kbit/s). A byte counter or a bits-per-second line never shows as kbit/s ×8 or ×1000."""
    from camera_metrics import parse_sent

    assert parse_sent("venc0_bitrate_kbps 4012\n") == {"0": 4012}
    assert parse_sent("venc_bitrate_bps{chn=\"0\"} 4096000\n") == {"0": 4096}
    assert parse_sent("venc0_bitrate_mbps 4.1\n") == {"0": 4100}
    assert parse_sent("venc0_bytes_total 26100000\nvenc0_frames_total 9000\n") == {}, "counters are not a bitrate"
