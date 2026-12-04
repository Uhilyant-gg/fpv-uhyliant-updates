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
