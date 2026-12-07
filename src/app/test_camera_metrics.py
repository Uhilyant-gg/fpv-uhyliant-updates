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


class _Connections:
    def control_host(self, device):
        return "10.0.0.5"


def test_polls_the_active_camera_and_forgets_after_silence():
    now = [100.0]
    answers = [{"0": 4000}, {}, {}]
    hosts = []

    def fetcher(host):
        hosts.append(host)
        return answers.pop(0)

    metrics = CameraMetrics(_Devices(), _Connections(), fetcher=fetcher, run_async=False, clock=lambda: now[0])
    metrics.poll()
    assert hosts == ["10.0.0.5"] and metrics.sent == {"0": 4000}
    now[0] += 3
    metrics.poll()
    assert metrics.sent == {"0": 4000}, "one missed answer keeps the number"
    now[0] += 10
    metrics.poll()
    assert metrics.sent == {}


def test_another_camera_starts_afresh_and_late_answers_are_dropped():
    class Conn:
        host = "10.0.0.5"

        def control_host(self, device):
            return self.host

    conn = Conn()
    metrics = CameraMetrics(
        _Devices(), conn, fetcher=lambda h: {"0": 4000 if h == "10.0.0.5" else 2000}, run_async=False
    )
    metrics.poll()
    assert metrics.sent == {"0": 4000}
    conn.host = "10.0.0.9"
    metrics._on_fetched("10.0.0.5", {"0": 4000})  # still in flight from the old camera
    metrics.poll()
    assert metrics.sent == {"0": 2000}
    metrics._on_fetched("10.0.0.5", {"0": 4000})
    assert metrics.sent == {"0": 2000}, "the old camera's late answer is dropped"


def test_the_camera_agent_gives_the_numbers_and_the_polling_waits():
    now = [100.0]
    hosts = []
    metrics = CameraMetrics(
        _Devices(), _Connections(), fetcher=lambda h: hosts.append(h) or {"0": 1}, run_async=False, clock=lambda: now[0]
    )
    metrics.take_agent_report({"metricsOk": True, "sent": {"0": 3900}})
    assert metrics.sent == {"0": 3900}
    metrics.poll()
    assert not hosts, "no /metrics over the network while the agent gives them"
    metrics.take_agent_report({"metricsOk": False, "sent": {}})
    now[0] += 4
    metrics.poll()
    assert hosts == ["10.0.0.5"], "the agent stopped giving them: the station reads /metrics again"


def test_our_firmware_is_never_polled_over_the_network():
    """Waybeam listens on 127.0.0.1 only: the agent counts the bitrate, the station never asks port 80."""
    import camera_metrics as cm

    asked = []
    devices = type(
        "D", (), {"activeId": "cam", "items": [{"id": "cam", "openipcIdentity": {"prepared": {"ours": True}}}]}
    )()
    connections = type("C", (), {"control_host": lambda self, d: "10.1.1.2"})()
    metrics = cm.CameraMetrics(devices, connections, fetcher=lambda h: asked.append(h) or {}, run_async=False)
    metrics.poll()
    assert asked == []


def test_our_agents_own_count_and_other_encoder_names_are_kbit_per_second():
    """Our firmware: Waybeam has no /metrics, the agent sends «venc0_bitrate_kbps N» it counted itself (bytes × 8 /
    ms = kbit/s). A byte counter or a bits-per-second line never shows as kbit/s ×8 or ×1000."""
    from camera_metrics import parse_sent

    assert parse_sent("venc0_bitrate_kbps 4012\n") == {"0": 4012}
    assert parse_sent("venc_bitrate_bps{chn=\"0\"} 4096000\n") == {"0": 4096}
    assert parse_sent("venc0_bitrate_mbps 4.1\n") == {"0": 4100}
    assert parse_sent("venc0_bytes_total 26100000\nvenc0_frames_total 9000\n") == {}, "counters are not a bitrate"
