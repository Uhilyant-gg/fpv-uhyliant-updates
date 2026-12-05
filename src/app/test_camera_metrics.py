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


def test_simulation_gives_its_own():
    metrics = CameraMetrics(_Devices(), _Connections(), fetcher=lambda h: {"0": 1}, run_async=False)
    metrics.simulate(lambda: {"sent": {"0": 2048}})
    metrics.poll()
    assert metrics.sent == {"0": 2048}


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
