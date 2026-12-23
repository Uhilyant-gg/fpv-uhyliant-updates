"""«Зв’язок» → «Мережа ПК» (owner, 2.0.43 tests): real data, read off the GUI thread."""

from PySide6.QtCore import QCoreApplication

from pc_network import PcNetwork, describe

ETH = {"name": "Ethernet", "address": "192.168.1.10", "network": "192.168.1.0/24", "speedMbps": 1000, "wifi": False}
WIFI = {"name": "Wi-Fi", "address": "10.0.0.5", "network": "10.0.0.0/24", "speedMbps": 0, "wifi": True}


def test_no_network_is_a_problem():
    assert describe([])["state"] == "problem"


def test_names_the_adapter_that_reaches_the_camera():
    line = describe([WIFI, ETH], "192.168.1.50")
    assert line["state"] == "ready" and "Ethernet 192.168.1.10" in line["text"] and not line["fix"]


def test_camera_in_another_network_offers_a_search():
    line = describe([WIFI], "192.168.1.50")
    assert line["state"] == "attention" and line["fix"] is True


def test_runtime_reads_in_the_background_and_fix_searches():
    app = QCoreApplication.instance() or QCoreApplication([])
    searched = []
    runtime = PcNetwork(
        camera_host=lambda: "192.168.1.50", rediscover=lambda: searched.append(1), reader=lambda: [WIFI]
    )
    runtime.refresh()
    for _ in range(200):
        app.processEvents()
        if runtime.state["state"] != "unknown":
            break
        import time

        time.sleep(0.01)
    assert runtime.state["fix"] is True
    runtime.fix()
    assert searched == [1]


def _settle(runtime):
    import time

    app = QCoreApplication.instance() or QCoreApplication([])
    runtime.refresh()
    for _ in range(300):
        app.processEvents()
        if not runtime._busy:
            return runtime.state
        time.sleep(0.01)
    raise AssertionError("no answer")


def test_the_network_that_reached_the_camera_is_said_when_it_goes():
    # ★1 (owner, 2026-12-05): «Wi-Fi ПК вимкнувся / кабель від’єднано», not just «камера не відповідає».
    adapters = [ETH, WIFI]
    runtime = PcNetwork(camera_host=lambda: "192.168.1.50", reader=lambda: list(adapters))
    assert _settle(runtime)["state"] == "ready"
    assert "reaching" not in runtime.state
    adapters.remove(ETH)
    line = _settle(runtime)
    assert (
        line["state"] == "problem"
        and line["text"] == "кабель від’єднано або мережу вимкнено: Ethernet (був 192.168.1.10)"
    )
    adapters.append(ETH)
    assert _settle(runtime)["state"] == "ready", "back: fine again"


def test_wifi_gone_is_named():
    line = describe([], "10.0.0.9", reached={"name": "Wi-Fi", "address": "10.0.0.5", "wifi": True})
    assert line["state"] == "problem" and line["text"] == "Wi-Fi ПК відключився (був 10.0.0.5)"


def test_adapters_named_in_any_windows_language_are_seen(monkeypatch):
    # Audit 2.1.48, U12: «Local Area Connection» was skipped by the prefix «lo» and «Мережа ПК» said «no network».
    import socket
    from types import SimpleNamespace as NS

    import psutil

    import pc_network

    def addr(ip):
        return [NS(family=socket.AF_INET, address=ip, netmask="255.255.255.0")]

    names = {
        "Local Area Connection": "192.168.1.10",
        "Local Network 2": "192.168.2.10",
        "Підключення по локальній мережі": "192.168.3.10",
        "Беспроводная сеть": "192.168.4.10",
        "Drahtlosnetzwerkverbindung": "192.168.5.10",
        "lo": "10.9.9.9",
        "lo0": "10.9.9.8",
        "Loopback Pseudo-Interface 1": "10.9.9.7",
        "vEthernet (WSL)": "172.20.0.1",
    }
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: {n: addr(ip) for n, ip in names.items()})
    monkeypatch.setattr(psutil, "net_if_stats", lambda: {n: NS(isup=True, speed=100) for n in names})
    seen = {a["name"]: a for a in pc_network.read_adapters()}
    assert sorted(seen) == sorted(list(names)[:5])
    assert seen["Беспроводная сеть"]["wifi"] and seen["Drahtlosnetzwerkverbindung"]["wifi"]
    assert not seen["Local Area Connection"]["wifi"]
