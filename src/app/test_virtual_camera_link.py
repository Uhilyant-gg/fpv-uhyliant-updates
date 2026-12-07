"""«Сценарії» on the flight screen: only for the virtual camera, which answers on its own port 8099."""

from __future__ import annotations

import io
import json
import unittest

from PySide6.QtCore import QCoreApplication

import virtual_camera_link as v

app = QCoreApplication.instance() or QCoreApplication([])

STATE = {
    "virtual": True,
    "scenarios": [
        {"key": "flight", "label": "Політ", "hint": "", "on": False},
        {"key": "noGps", "label": "Немає GPS", "hint": "", "on": True},
    ],
    "fc": {"drone": {"mode": "RTL", "armed": True, "altM": 30.0, "homeM": 412}},
}


class Tests(unittest.TestCase):
    def test_only_private_ipv4_cameras_are_asked(self):
        self.assertEqual(v.admin_url("192.168.1.10", "/vcam/state"), "http://192.168.1.10:8099/vcam/state")
        for host in ("", "8.8.8.8", "127.0.0.1", "fe80::1", "camera.local"):
            self.assertEqual(v.admin_url(host, "/x"), "", host)

    def test_a_real_camera_is_not_a_virtual_one(self):
        def opener(url, timeout):
            return io.BytesIO(json.dumps({"powered": True}).encode())

        self.assertIsNone(v.fetch_state("192.168.1.10", opener))

        def refused(url, timeout):
            raise OSError("refused")

        self.assertIsNone(v.fetch_state("192.168.1.10", refused))
        self.assertEqual(
            v.fetch_state("192.168.1.10", lambda u, timeout: io.BytesIO(json.dumps(STATE).encode())), STATE
        )

    def test_panel_shows_scenarios_and_switches_them_on_the_camera(self):
        host = ["192.168.1.10"]
        sent = []
        state = json.loads(json.dumps(STATE))
        r = v.VirtualCameraRuntime(
            lambda: host[0],
            run_async=False,
            fetch=lambda h: state if h == "192.168.1.10" else None,
            send=lambda h, text: sent.append((h, text)) or "Сценарій «Політ»: увімкнено",
        )
        r.refresh()
        self.assertTrue(r.available)
        self.assertEqual(r.activeCount, 1)
        self.assertIn("RTL", r.summary)
        self.assertIn("412", r.summary)
        r.toggle("flight")
        r.toggle("noGps")
        self.assertEqual(sent, [("192.168.1.10", "сценарій flight"), ("192.168.1.10", "сценарій noGps вимк")])
        self.assertIn("Політ", r.message)
        r.clearAll()
        self.assertEqual(sent[-1][1], "сценарій усі вимк")
        r.toggle("unknown")
        self.assertEqual(len(sent), 3)
        host[0] = "192.168.1.20"  # another camera, not a virtual one: the panel goes
        r.refresh()
        self.assertFalse(r.available)
        self.assertEqual(r.scenarios, [])
        r.stop()


if __name__ == "__main__":
    unittest.main()


def test_the_test_firmware_comes_only_from_the_virtual_camera_itself(tmp_path):
    """«Додавання камери» testable end to end: the virtual camera's own package, checked, for it only."""
    import hashlib

    package = b"virtual firmware"
    offer = {"path": "/vcam/firmware.tgz", "size": len(package), "sha256": hashlib.sha256(package).hexdigest()}
    asked = []

    def opener(url, timeout):
        asked.append(url)
        if url.endswith("/vcam/state"):
            return io.BytesIO(json.dumps({"virtual": True, "testFirmware": offer}).encode())
        return io.BytesIO(package)

    path = v.test_package("192.168.1.10", tmp_path, opener)
    assert open(path, "rb").read() == package
    assert asked == ["http://192.168.1.10:8099/vcam/state", "http://192.168.1.10:8099/vcam/firmware.tgz"]

    def real(url, timeout):  # a real camera: nothing on port 8099
        raise OSError("refused")

    assert v.test_package("192.168.1.10", tmp_path, real) == ""
    assert v.test_package("8.8.8.8", tmp_path, opener) == "", "never outside a private network"

    def tampered(url, timeout):
        if url.endswith("/vcam/state"):
            return io.BytesIO(json.dumps({"virtual": True, "testFirmware": offer}).encode())
        return io.BytesIO(b"something else!!")

    assert v.test_package("192.168.1.10", tmp_path, tampered) == ""


def test_the_virtual_camera_s_image_of_ours_is_taken_only_when_ours_is_chosen(tmp_path):
    import hashlib

    official, ours = b"virtual official", b"virtual ours"
    offers = {
        "testFirmware": {
            "path": "/vcam/firmware.tgz",
            "size": len(official),
            "sha256": hashlib.sha256(official).hexdigest(),
        },
        "testFirmwareOwn": {
            "path": "/vcam/firmware-uhyliant.tgz",
            "size": len(ours),
            "sha256": hashlib.sha256(ours).hexdigest(),
        },
    }
    asked = []

    def opener(url, timeout):
        asked.append(url.rsplit("/", 1)[-1])
        if url.endswith("/vcam/state"):
            return io.BytesIO(json.dumps(dict(offers, virtual=True)).encode())
        return io.BytesIO(ours if url.endswith("firmware-uhyliant.tgz") else official)

    assert open(v.test_package("192.168.1.10", tmp_path, opener, ours=True), "rb").read() == ours
    assert open(v.test_package("192.168.1.10", tmp_path, opener), "rb").read() == official
    assert asked == ["state", "firmware-uhyliant.tgz", "state", "firmware.tgz"]

    def old_camera(url, timeout):  # a virtual camera without an image of ours: nothing (never the official one)
        return io.BytesIO(json.dumps({"virtual": True, "testFirmware": offers["testFirmware"]}).encode())

    assert v.test_package("192.168.1.10", tmp_path, old_camera, ours=True) == ""
