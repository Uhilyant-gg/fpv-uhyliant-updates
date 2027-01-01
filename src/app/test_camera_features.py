import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QCoreApplication

import camera_features as cf
import devices as devices_module
import firmware_pin

APP = QCoreApplication.instance() or QCoreApplication([])

LITE_RELEASE = 'NAME="OpenIPC"\nBUILD_OPTION="lite"\n'
UHILES_RELEASE = 'NAME=Uhiles\nBUILD_OPTION=uhyliant\nUHYLIANT_VERSION="{}"\n'.format(
    firmware_pin.OWN["ssc30kq"]["version"]
)


def answers(**over):
    base = {"release": (0, UHILES_RELEASE), "usbDevices": (1, ""), "videoService": (0, "812")}
    base.update(over)
    return base


class ParseTests(unittest.TestCase):
    def test_usb_device_is_named(self):
        features = cf.parse_features(answers(usbDevices=(0, "USB Camera: P2 Pro\n")))
        self.assertTrue(features["usb"]["thermal"])
        self.assertEqual(cf.usb_text(features), "USB Camera: P2 Pro")
        self.assertEqual(cf.usb_text(cf.parse_features(answers())), "не підключено")

    def test_only_plain_commands_are_read(self):
        """Uhiles has no majestic and no `cli` (2026-12-08): no audio, second stream or USB encoder settings."""
        self.assertFalse([c for c in cf.READ_COMMANDS.values() if c.startswith("cli ") or "api/v1" in c])
        for gone in ("audio_commands", "streams_for", "usb_needs_enabling", "audio_text"):
            self.assertFalse(hasattr(cf, gone), gone)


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
        self.session = FakeSession(answers(temp=(0, "55.0")))
        self.runtime = cf.CameraFeaturesRuntime(
            self.devices,
            FakeConnections(),
            lambda host: FakeShell(self.session),
            run_async=False,
        )

    def tearDown(self):
        devices_module.interfaces = self.orig
        self.temp.cleanup()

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

    def test_a_camera_another_station_flies_is_not_asked(self):
        """Bench, 2027-01-01: a viewer's login and its eight commands cost the pilot's second video its frames."""
        there = {self.did}
        self.runtime.flown_elsewhere = lambda device: device in there
        self.runtime._timer.start()
        self.runtime.poll()
        self.runtime.ask_lost()
        self.runtime._again.timeout.emit()
        self.assertEqual(self.session.sent, [])
        self.assertFalse(self.runtime.video_service_down() or self.runtime.warning())
        there.clear()  # this station flies it now: the timer's next tick asks
        self.runtime._timer.timeout.emit()
        self.assertTrue(self.session.sent and self.runtime.features)

    def test_a_camera_is_not_asked_before_it_is_known_who_flies_it(self):
        unknown = {self.did}
        self.runtime.flyer_unknown = lambda device: device in unknown
        self.runtime.start()
        self.assertEqual(self.session.sent, [])
        self.assertTrue(self.runtime._who.isActive())
        unknown.clear()
        self.runtime._who.timeout.emit()
        self.assertTrue(self.session.sent and self.runtime.features)

    def test_a_station_that_watches_still_shows_the_heat_the_agent_tells(self):
        report = {"tempC": 71, "cpuBusy": 40}
        self.runtime.take_agent_report(report)
        self.assertFalse(self.runtime.features, "a pilot's features come whole")
        self.runtime.flown_elsewhere = lambda device: True
        self.runtime.take_agent_report(report)
        self.assertEqual(self.runtime.features["health"]["tempC"], 71)
        self.assertEqual(self.runtime.usbText, "ще не перевірено")
        self.assertEqual(self.session.sent, [])

    def test_a_no_of_the_video_service_goes_away_with_the_controls(self):
        self.session.replies["videoService"] = (1, "")
        self.runtime.poll()
        self.assertTrue(self.runtime.video_service_down())
        self.runtime.flown_elsewhere = lambda device: True
        self.runtime.poll()
        self.assertFalse(self.runtime.video_service_down(), "nobody corrects it here any more")
        self.assertIn("usb", self.runtime.features, "the rest is as it was read")

    def test_a_no_of_the_video_service_is_asked_again_soon(self):
        """Bench 2.1.53, F1: «відеосервіс камери впав» stood in red for a minute while the video ran."""
        import camera_journal

        now, orig = [100.0], camera_journal.agent_alive
        self.runtime._clock = lambda: now[0]
        camera_journal.agent_alive = lambda host, *a, **k: True
        self.runtime._timer.start()
        try:
            self.session.replies["videoService"] = (1, "")
            self.runtime.poll()
            self.assertTrue(self.runtime.video_service_down())
            self.assertTrue(self.runtime._again.isActive() and self.runtime._again.interval() <= 5000)
            now[0] += 5
            self.session.replies["videoService"] = (0, "812")
            self.runtime._again.timeout.emit()
            self.assertFalse(self.runtime.video_service_down(), "asked again, not in a minute")
            sent = len(self.session.sent)
            now[0] += 5
            self.runtime.poll()
            self.assertEqual(len(self.session.sent), sent, "it runs: once a minute as before")
            now[0] += 6
            self.assertGreater(self.runtime.answer_age(), 10)
            self.runtime.ask_lost()
            self.runtime.ask_lost()
            self.assertEqual(self.runtime.answer_age(), 0, "the video is lost: asked at once")
            self.assertEqual(len(self.session.sent), sent + len(cf.READ_COMMANDS), "…and once")
        finally:
            camera_journal.agent_alive = orig
            self.runtime.stop()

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

    def test_failed_read_changes_nothing(self):
        self.runtime.poll()
        before = self.runtime.features
        self.session.run = lambda command: (_ for _ in ()).throw(OSError("gone"))
        self.runtime.poll()
        self.assertEqual(self.runtime.features, before)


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


def test_video_service_is_waybeam():
    """Uhiles' encoder is Waybeam (no majestic, 2026-12-08)."""
    assert cf.READ_COMMANDS["videoService"] == "pidof waybeam"


def test_waybeams_audio_switch_is_read():
    """«Звук» tells «вимкнено в прошивці» from «немає мікрофона» by Waybeam's audio.enabled (live test 2026-12-09)."""
    assert ".audio.enabled" in cf.READ_COMMANDS["audio"]
    assert cf.parse_features(answers(audio=(0, "false" + chr(10))))["audio"] == {"enabled": False}
    assert cf.parse_features(answers(audio=(0, "true")))["audio"] == {"enabled": True}
    assert cf.parse_features(answers(audio=(1, "")))["audio"] == {"enabled": None}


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
    assert "pidof waybeam" in asked and cf.camera_temp.COMMAND in asked
    assert features["ours"] and features["audio"] == {"enabled": None}  # only Waybeam's json, never majestic's


def test_our_firmware_version_in_software_line():
    import firmware_pin

    pinned = firmware_pin.OWN["ssc30kq"]["version"]
    now = cf.parse_features(answers(release=(0, OURS_RELEASE.format(v=pinned))))
    assert cf.software_text(now) == f"Uhiles {pinned.split('-')[0]} · перевірена"
    old = cf.parse_features(answers(release=(0, OURS_RELEASE.format(v="0.1.0-abc"))))
    assert cf.software_text(old).startswith("Uhiles 0.1.0 · є нова v")
    newer = cf.parse_features(answers(release=(0, OURS_RELEASE.format(v="99.0.1"))))
    assert cf.software_text(newer) == "Uhiles 99.0.1 · новіша, ніж знає станція: оновіть станцію"
    official = cf.parse_features(answers(release=(0, LITE_RELEASE)))
    assert cf.software_text(official) == "", "another firmware: «Додати» flashes Uhiles"


def test_a_build_that_is_no_release_is_named_as_it_reports_itself():
    """Bench 2.1.50: «Uhiles 0.0.0» in «Обладнання» for the test build «0.0.0-dev-7378eac»."""
    assert cf.version_words("2.1.49") == "2.1.49" and cf.version_words("0.2.0-a1261e7") == "0.2.0"
    assert cf.version_words("2.1.54-rc2") == "2.1.54-rc2", "a trial build is not called the release"
    assert cf.version_words("0.0.0-dev-7378eac") == "пробна збірка 7378eac"
    assert cf.version_words("0.0.0") == "пробна збірка" and cf.version_words("") == ""
    soft = {"version": "0.0.0-dev-7378eac", "trusted": False, "update": "", "newer": False}
    assert cf.software_text({"software": soft}) == "Uhiles пробна збірка 7378eac · не перевірена"
