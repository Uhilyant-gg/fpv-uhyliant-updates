import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QCoreApplication

import camera_features as cf
import devices as devices_module

APP = QCoreApplication.instance() or QCoreApplication([])

FPV_RELEASE = 'NAME="OpenIPC"\nBUILD_OPTION="fpv"\n'
LITE_RELEASE = 'NAME="OpenIPC"\nBUILD_OPTION="lite"\n'


def answers(**over):
    base = {
        "release": (0, LITE_RELEASE),
        "video1": (0, "false"),
        "usbEnabled": (1, ""),
        "usbCodec": (1, ""),
        "usbDevices": (1, ""),
        "audioEnabled": (0, "false"),
        "audioRate": (0, "8000"),
        "audioVolume": (0, "30"),
    }
    base.update(over)
    return base


class ParseTests(unittest.TestCase):
    def test_empty_majestic_yaml_answers_come_from_majestic_itself(self):
        """Official firmware 2026-12: /etc/majestic.yaml empty, cli -g answers nothing; sound is still there (Lite)."""
        import json

        import majestic_config

        class Session:
            def run(self, command):
                if command == majestic_config.COMMAND:
                    return 0, json.dumps({"audio": {"enabled": False, "srate": 8000, "volume": 30}})
                if command == cf.READ_COMMANDS["release"]:
                    return 0, LITE_RELEASE
                return 1, ""

        features = cf.parse_features(cf.read_answers(Session()))
        self.assertTrue(features["audio"]["supported"])
        self.assertFalse(features["audio"]["enabled"])

    def test_second_stream_appears_when_on(self):
        self.assertEqual(cf.streams_for(cf.parse_features(answers())), [])
        streams = cf.streams_for(cf.parse_features(answers(video1=(0, "true"))))
        self.assertEqual([(s["path"], s["kind"]) for s in streams], [("/stream=1", "sub")])

    def test_usb_device_on_a_firmware_that_encodes_it(self):
        features = cf.parse_features(answers(usbEnabled=(0, "false"), usbDevices=(0, "USB Camera: P2 Pro\n")))
        self.assertTrue(cf.usb_needs_enabling(features))
        self.assertEqual(cf.streams_for(features), [])
        self.assertIn("увімкну", cf.usb_text(features))
        features["usb"]["enabled"] = True
        stream = cf.streams_for(features)[0]
        self.assertEqual((stream["name"], stream["kind"], stream["path"]), ("Тепловізор", "thermal", "/stream=3"))

    def test_usb_capture_card_is_named_usb_camera(self):
        features = cf.parse_features(answers(usbEnabled=(0, "true"), usbDevices=(0, "UVC Capture HDMI")))
        self.assertEqual(cf.streams_for(features)[0]["name"], "USB-камера")
        self.assertFalse(cf.usb_needs_enabling(features))

    def test_usb_device_on_a_firmware_without_usbcam(self):
        features = cf.parse_features(answers(usbDevices=(0, "UVC Camera")))
        self.assertFalse(features["usb"]["supported"])
        self.assertFalse(cf.usb_needs_enabling(features))
        self.assertIn("не вміє кодувати", cf.usb_text(features))

    def test_fpv_firmware_has_no_sound(self):
        features = cf.parse_features(answers(release=(0, FPV_RELEASE), audioEnabled=(0, "true")))
        self.assertFalse(features["audio"]["supported"])
        self.assertIn("FPV", cf.audio_text(features))

    def test_lite_firmware_microphone(self):
        features = cf.parse_features(answers(audioEnabled=(0, "true"), audioRate=(0, "16000")))
        self.assertTrue(features["audio"]["enabled"])
        self.assertEqual(features["audio"]["rate"], 16000)
        self.assertEqual(features["audio"]["volume"], 30)
        self.assertIn("16 кГц", cf.audio_text(features))

    def test_audio_commands_take_only_checked_values(self):
        self.assertEqual(
            cf.audio_commands(enabled=True, volume=250),
            ["cli -s .audio.enabled true", "cli -s .audio.volume 100", cf.RELOAD],
        )
        self.assertEqual(cf.audio_commands(rate=16000), ["cli -s .audio.srate 16000", cf.RELOAD])
        with self.assertRaises(ValueError):
            cf.audio_commands(rate=12345)
        self.assertEqual(cf.audio_commands(), [])


class FakeSession:
    def __init__(self, replies):
        self.replies = replies
        self.sent = []

    def run(self, command):
        self.sent.append(command)
        for key, line in cf.READ_COMMANDS.items():
            if line == command:
                return self.replies.get(key, (1, ""))
        return (0, "")


class FakeShell:
    def __init__(self, session):
        self.session = session

    def __enter__(self):
        return self.session

    def __exit__(self, *exc):
        return False


class FakeConnections:
    def control_host(self, device_id):
        return "192.168.1.10"


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        devices_module.DATA = root
        devices_module.DB = root / "devices.sqlite3"
        devices_module.LEGACY_DB = root / "devices.json"
        self.orig = devices_module.interfaces
        devices_module.interfaces = lambda: []
        self.devices = devices_module.Devices()
        self.did = self.devices.addDevice("Cam", "OpenIPC", "192.168.1.10", 80, "Network", "")
        with self.devices._connect() as db:
            db.execute("UPDATE devices SET active=1 WHERE id=?", (self.did,))
        self.devices._load()
        self.session = FakeSession(answers(video1=(0, "true")))
        self.armed = False
        self.runtime = cf.CameraFeaturesRuntime(
            self.devices,
            FakeConnections(),
            lambda host: FakeShell(self.session),
            may_restart_video=lambda: not self.armed,
            run_async=False,
        )

    def tearDown(self):
        devices_module.interfaces = self.orig
        self.temp.cleanup()

    def paths(self):
        return sorted(s["path"] for s in self.devices.activeStreams)

    def test_while_the_agent_answers_the_camera_is_read_once_a_minute(self):
        # Owner's camera 2026-12-08: ten SSH commands every 15 s; health comes from the agent 2×/s anyway.
        import camera_journal

        now = [100.0]
        self.runtime._clock = lambda: now[0]
        alive = [True]
        orig = camera_journal.agent_alive
        camera_journal.agent_alive = lambda host, *a, **k: alive[0]
        try:
            self.runtime.poll()
            first = len(self.session.sent)
            now[0] += 15
            self.runtime.poll()
            self.assertEqual(len(self.session.sent), first, "agent answers: not read again after 15 s")
            self.assertTrue(self.runtime._fresh(), "still counts as fresh for the warnings")
            now[0] += 46
            self.runtime.poll()
            second = len(self.session.sent)
            self.assertGreater(second, first, "read again after a minute")
            alive[0] = False
            now[0] += 15
            self.runtime.poll()
            self.assertGreater(len(self.session.sent), second, "agent silent: every 15 s as before")
        finally:
            camera_journal.agent_alive = orig

    def test_the_agent_keeps_the_temperature_live(self):
        self.runtime.take_agent_report({"tempC": 80.0, "cpuBusy": 30})
        self.assertEqual(self.runtime.features, {}, "nothing before the first reading")
        self.runtime.poll()
        self.runtime.take_agent_report({"tempC": 81.5, "cpuBusy": 42})
        health = self.runtime.features["health"]
        self.assertEqual((health["tempC"], health["cpuBusy"]), (81.5, 42))
        self.assertIn("процесор 42 %", self.runtime.healthText)
        self.runtime.take_agent_report({})
        self.assertEqual(self.runtime.features["health"]["tempC"], 81.5)

    def test_overloaded_only_on_real_cpu_held_for_seconds(self):
        """The SSC30KQ's load average sits at 12–13 with the CPU 40 % idle (vendor kernel threads in D state):
        no banner from it; the banner only after the real CPU busy % stays ≥ 90 % for 5 s."""
        now = [100.0]
        self.runtime._clock = lambda: now[0]
        self.runtime.poll()
        self.runtime._features = dict(self.runtime._features, health={"tempC": 47.0, "load": 13.03})
        self.runtime._fresh = lambda: True  # the SSH reading's age is another test
        self.runtime.take_agent_report({"tempC": 47.0, "load": 13.03})  # an older agent: no CPU figure
        self.assertEqual(self.runtime.warning(), "")
        self.assertNotIn("навантаження", self.runtime.healthText)
        self.runtime.take_agent_report({"tempC": 47.0, "cpuBusy": 95})
        now[0] += 3
        self.runtime.take_agent_report({"tempC": 47.0, "cpuBusy": 96})
        self.assertEqual(self.runtime.warning(), "", "a short peak is no overload")
        now[0] += 1
        self.runtime.take_agent_report({"tempC": 47.0, "cpuBusy": 60})
        now[0] += 1
        self.runtime.take_agent_report({"tempC": 47.0, "cpuBusy": 92})
        now[0] += 4
        self.runtime.take_agent_report({"tempC": 47.0, "cpuBusy": 93})
        self.assertEqual(self.runtime.warning(), "", "the dip started the count again")
        now[0] += 1.5
        self.runtime.take_agent_report({"tempC": 47.0, "cpuBusy": 94})
        self.assertEqual(self.runtime.warning(), "Камера перевантажена · можливі посмикування відео")
        self.runtime.take_agent_report({"tempC": 47.0, "cpuBusy": 50})
        self.assertEqual(self.runtime.warning(), "")

    def test_streams_come_and_go_by_themselves(self):
        self.runtime.poll()
        self.assertEqual(self.paths(), ["/stream=1"])
        self.session.replies["video1"] = (0, "false")
        self.runtime.poll()
        self.assertEqual(self.paths(), [])
        self.session.replies["video1"] = (0, "true")
        self.runtime.poll()
        self.assertEqual(self.paths(), ["/stream=1"])
        self.assertEqual(len([s for s in self.devices.streams if s["path"] == "/stream=1"]), 1)

    def test_usb_is_switched_on_only_when_not_armed(self):
        self.session.replies.update(usbEnabled=(0, "false"), usbDevices=(0, "UVC Camera"))
        self.armed = True
        self.runtime.poll()
        self.assertNotIn("cli -s .usbcam.enabled true", self.session.sent)
        self.armed = False
        self.runtime._usb_tried_at = -1e9
        self.runtime.poll()
        self.assertIn("cli -s .usbcam.enabled true", self.session.sent)
        self.assertIn("cli -s .usbcam.codec transcode", self.session.sent)

    def test_failed_read_changes_nothing(self):
        self.runtime.poll()
        self.session.run = lambda command: (_ for _ in ()).throw(OSError("gone"))
        self.runtime.poll()
        self.assertEqual(self.paths(), ["/stream=1"])

    def test_microphone_switch(self):
        self.runtime.poll()
        self.runtime.setMicEnabled(True)
        self.assertIn("cli -s .audio.enabled true", self.session.sent)


if __name__ == "__main__":
    unittest.main()


def test_camera_health_is_read_and_told():
    features = cf.parse_features(
        answers(temp=(0, "61.4\n"), load=(0, "0.42 0.30 0.25 1/50 123"), videoService=(0, "812"))
    )
    assert features["health"] == {"tempC": 61.4, "load": 0.42, "videoService": True}
    assert cf.health_text(features) == "відеосервіс працює · чип 61,4 °C", "the load average is never shown"
    assert cf.health_warning(features) == ""
    hot = cf.parse_features(answers(temp=(0, "93"), videoService=(1, "")))
    assert hot["health"]["videoService"] is False
    assert cf.health_warning(hot) == "", "the temperature is a flight alert and «Обладнання», never «Зв’язок»"
    assert cf.health_warning({"health": {"tempC": 85}}) == ""
    assert cf.health_warning({"health": {"load": 13.03}}) == "", "the SSC30KQ's load average is no overload"
    assert cf.health_warning({"health": {"cpuOverloaded": True}}).startswith("Камера перевантажена")
    assert cf.health_text(hot).startswith("відеосервіс не працює")
    unknown = cf.parse_features(answers(temp=(127, ""), load=(0, "garbage"), videoService=(127, "")))
    assert unknown["health"] == {"tempC": None, "load": None, "videoService": None}


def test_video_service_is_majestic_or_our_firmwares_waybeam():
    """2.0.62 on our firmware: «відеосервіс не працює» while Waybeam sent the video (no majestic there)."""
    assert "majestic" in cf.READ_COMMANDS["videoService"] and "waybeam" in cf.READ_COMMANDS["videoService"]


def test_our_firmwares_release_names_our_version():
    import camera_inspect as ci

    release = (
        'NAME="Buildroot"\nOPENIPC_VERSION="2.6.12.05"\nBUILD_OPTION="uhyliant"\nUHYLIANT_VERSION="0.2.0-a1261e7"\n'
    )
    facts = ci.parse_release(release)
    assert facts == {"firmware": "Uhiles", "variant": "uhyliant", "version": "0.2.0-a1261e7"}
    assert ci.summary(facts).startswith("Uhiles 0.2.0-a1261e7")
    official = ci.parse_release('NAME="Buildroot"\nOPENIPC_VERSION="2.6.12.05"\nBUILD_OPTION="lite"\n')
    assert official == {"firmware": "OpenIPC", "variant": "lite", "version": "2.6.12.05"}


OURS_RELEASE = 'NAME="Buildroot"\nOPENIPC_VERSION="2.6.12.05"\nBUILD_OPTION="uhyliant"\nUHYLIANT_VERSION="{v}"\n'


def test_our_firmware_gets_no_majestic_cli_reads():
    """2026-12-07, owner's camera on v0.2.1: `cli -g .audio.*`/`.usbcam.*` ran over SSH every 15 s, no majestic there."""
    import firmware_pin

    asked = []

    class Session:
        def run(self, command):
            asked.append(command)
            if command == cf.READ_COMMANDS["release"]:
                return 0, OURS_RELEASE.format(v=firmware_pin.OWN["ssc30kq"]["version"])
            return 1, ""

    features = cf.parse_features(cf.read_answers(Session()))
    assert not [c for c in asked if c.startswith("cli ") or "api/v1" in c], asked
    assert "pidof majestic waybeam" in asked and cf.camera_temp.COMMAND in asked
    assert features["ours"] and not features["audio"]["supported"] and not features["usb"]["supported"]
    assert cf.audio_text(features) == "у прошивці Uhiles звуку немає"


def test_our_firmware_version_in_software_line():
    import firmware_pin

    pinned = firmware_pin.OWN["ssc30kq"]["version"]
    now = cf.parse_features(answers(release=(0, OURS_RELEASE.format(v=pinned))))
    assert cf.software_text(now) == f"Uhiles {pinned.split('-')[0]} · перевірена"
    old = cf.parse_features(answers(release=(0, OURS_RELEASE.format(v="0.1.0-abc"))))
    assert cf.software_text(old).startswith("Uhiles 0.1.0 · є нова v")
    assert cf.software_text(cf.parse_features(answers())) == "", "the official firmware: camera facts name it"
