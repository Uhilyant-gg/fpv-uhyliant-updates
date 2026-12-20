"""The camera ⚙ for our firmware Uhiles (owner «Б», 2026-12-08): what the station shows instead of typed fields."""

import camera_agent
import camera_inspect
import connection_profiles as cp
from connections_runtime import ConnectionsRuntime
from test_connections import Clock, FakeDevices, FakeHub, Prober


def _ours_runtime(tmp_path, hub, pc_ipv6=""):
    prober = Prober()
    prober.reachable = {"192.168.1.10": 4, "10.47.1.0": 40}
    devices = FakeDevices()
    devices.items[0]["openipcIdentity"] = {"prepared": {"ours": True}}
    rt = ConnectionsRuntime(
        devices,
        cp.ConnectionStore(tmp_path / "c.json"),
        prober=prober,
        run_async=False,
        listen=False,
        clock=Clock(),
        camera_setup=lambda host, address, port: {"state": "configured", "target": f"udp://{address}:{port}"},
        lan_for=lambda host: "192.168.1.5",
        wireguard=hub,
        pc_ipv6=lambda: pc_ipv6,
    )
    return rt


def test_links_show_every_address_and_where_the_video_goes(tmp_path):
    rt = _ours_runtime(tmp_path, FakeHub({"c1": "10.47.1.0"}))
    rt.select("c1", "local")
    rt.refresh()
    links = rt.linksFor("c1")
    assert links["chosen"] == "local"
    assert links["local"]["address"] == "192.168.1.10" and links["local"]["ok"]
    assert links["cloud"]["address"] == "10.47.1.0" and links["cloud"]["ok"]
    assert not links["starlink"]["address"] and links["starlink"]["reason"] == "у камери немає IPv6"
    port = rt.pushPortFor("c1")
    assert links["video"] == "Локальна мережа → цей ПК · відео поки не надходить"
    assert links["videoWhere"] == f"192.168.1.5:{port}", "the address only for the hover hint (2026-12-12)"
    rt.select("c1", "cloud")
    assert rt.linksFor("c1")["video"].startswith("Через WireGuard → цей ПК")
    assert rt.linksFor("c1")["videoWhere"] == f"10.47.0.1:{port}"


def test_wireguard_reason_when_the_camera_has_no_tunnel_yet(tmp_path):
    rt = _ours_runtime(tmp_path, FakeHub({}))
    links = rt.linksFor("c1")
    assert not links["cloud"]["ok"] and links["cloud"]["reason"] == "WireGuard: камеру ще не підготовлено"
    assert links["video"] == "Тип підключення не вибрано: відео не йде"
    assert links["videoWhere"] == ""


def test_health_line_with_and_without_the_agent():
    report = {"tempC": 47.4, "cpuBusy": 12, "uptimeS": 7500, "sent": {"0": 3900}}
    assert (
        camera_agent.health_line(True, report, {"fps": 60, "bitrateKbps": 4096})
        == "На зв’язку · чип 47 °C · процесор 12 % · працює 2 год 5 хв · 3,9 Мбіт/с · 60 к/с"
    )
    assert (
        camera_agent.health_line(True, {}, {}, "агент камери не відповідає")
        == "На зв’язку · агент камери не відповідає"
    ), "nothing known: one short reason, never a row of dashes (2.1.13)"
    assert camera_agent.health_line(True, {"tempC": 50}, {}).split(" · ")[2] == "процесор —", "unknown values are «—»"
    # An agent without the CPU figure: «—», never the load average (12–13 on the SSC30KQ with the CPU 90 % idle).
    assert camera_agent.health_line(True, {"load": 12.93}, {"bitrateKbps": 2048}).split(" · ")[2:5] == [
        "процесор —",
        "працює —",
        "2,0 Мбіт/с",
    ]


def test_summary_has_no_zerotier():
    ours = {"firmware": "Uhiles", "variant": "uhyliant", "version": "0.2.6"}
    assert "ZeroTier" not in camera_inspect.summary(ours)
    assert "ZeroTier" not in camera_inspect.summary({"firmware": "OpenIPC", "variant": "lite"})


class _Devices:
    activeId = "c1"


def test_fc_line_found_streaming_and_not_found(tmp_path):
    import fc_link

    fc = fc_link.FcLinkRuntime.__new__(fc_link.FcLinkRuntime)
    fc._devices = _Devices()
    fc._store = {"c1": {"found": {"port": "/dev/ttyS3", "baud": 115200, "protocol": "MSP", "detail": "Betaflight"}}}
    fc._state, fc._via_agent = "streaming", True
    line = fc_link.FcLinkRuntime.lineFor(fc, "c1")
    assert line == {"text": "Betaflight (MSP) · ttyS3 · 115200 ✓ · через агента камери", "ok": True}
    assert fc_link.FcLinkRuntime.plainFor(fc, "c1") == {
        "plain": "Betaflight · працює",
        "tech": "ttyS3 · 115200 · через агента камери",
    }
    fc._state = "idle"
    assert fc_link.FcLinkRuntime.plainFor(fc, "c1")["plain"] == "Betaflight · знайдено автоматично"
    fc._state = "none"
    fc._store = {"c1": {"streams": ["/dev/ttyS2"]}}
    line = fc_link.FcLinkRuntime.lineFor(fc, "c1")
    assert line["ok"] is False and line["text"].startswith("не знайдено: на ttyS2 невідомий потік")
    assert fc_link.FcLinkRuntime.lineFor(fc, "c2")["text"].startswith("не знайдено: станція ще не шукала")
