"""«Камера-симулятор → Запустити»: the station prepares WSL and its own distro and starts the virtual camera; the
pilot adds it the normal way (its address is searched and suggested). WSL itself is faked here."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QCoreApplication

import virtual_camera_launch as v

app = QCoreApplication.instance() or QCoreApplication([])
BASE = b"ubuntu base"


class FakeWsl:
    def __init__(self, status=0, distros=(), install_code=0):
        self.status, self.distros, self.install_code = status, list(distros), install_code
        self.calls = []

    def __call__(self, args, timeout=60):
        self.calls.append(list(args))
        if args[:1] == ["--status"]:
            return self.status, ""
        if args[:2] == ["-l", "-q"]:
            return 0, "\n".join(self.distros) + "\n"
        if args[:1] == ["--import"]:
            self.distros.append(args[1])
            return 0, ""
        if "addr" in args:
            return 0, "2: eth0    inet 172.20.1.5/20 brd 172.20.15.255 scope global eth0\n"
        if "apt-get" in " ".join(args):
            return self.install_code, "E: no network" if self.install_code else ""
        return 0, ""


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.sha = v.BASE_SHA256
        v.BASE_SHA256 = hashlib.sha256(BASE).hexdigest()
        self.spawned = []
        self.camera = None  # /vcam/state, once it "runs"

    def tearDown(self):
        v.BASE_SHA256 = self.sha
        self.tmp.cleanup()

    def launcher(self, wsl, **extra):
        def download(target):
            target.write_bytes(extra.pop("bad", None) or BASE)

        def popen(args, **kwargs):
            self.spawned.append(args)
            kwargs["stdout"].write("Віртуальна камера працює: 172.20.1.5 (MAC 00:15:5d:01:02:03), пароль заводський\n")

        return v.VirtualCameraLauncher(
            available=True,
            run=wsl,
            fetch=lambda host: self.camera,
            send=lambda host, text: f"{host}: {text}",
            data=self.data,
            tools=Path("C:/work/repo/tools"),
            run_async=False,
            popen=popen,
            download=download,
            build=lambda: None,
            port_open=lambda host, port: port in extra.get("busy", ()),
        )

    def test_only_from_the_project_folder(self):
        self.assertFalse(v.VirtualCameraLauncher(available=False).available)
        self.assertEqual(v.VirtualCameraLauncher(available=False).state, "unavailable")
        with tempfile.TemporaryDirectory() as empty:
            self.assertFalse(v.source_checkout(Path(empty)))
        self.assertTrue(v.source_checkout())  # this checkout has tools/virtual_camera

    def test_no_wsl_says_so_and_offers_to_install(self):
        wsl = FakeWsl(status=1)
        launcher = self.launcher(wsl)
        launcher.launch()
        self.assertEqual(launcher.state, "no_wsl")
        self.assertIn("Немає WSL", launcher.line)
        self.assertEqual(self.spawned, [])
        self.assertFalse(any(c[:1] == ["--import"] for c in wsl.calls))

    def test_first_launch_makes_its_own_distro_then_starts_the_camera(self):
        wsl = FakeWsl(distros=["Ubuntu-26.04", "docker-desktop"])
        launcher = self.launcher(wsl)
        launcher.launch()
        imported = next(c for c in wsl.calls if c[:1] == ["--import"])
        self.assertEqual(imported[1], v.DISTRO)  # the owner's Ubuntu is never used
        self.assertTrue(all("Ubuntu-26.04" not in c for c in wsl.calls))
        packages = next(c for c in wsl.calls if "apt-get" in " ".join(c))
        self.assertEqual(packages[:4], ["-d", v.DISTRO, "-u", "root"])
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(self.spawned[0][:5], ["wsl.exe", "-d", v.DISTRO, "-u", "root"])
        self.assertIn("cd '/mnt/c/work/repo/tools' && exec python3 -m virtual_camera --no-console", self.spawned[0][-1])
        self.assertEqual(launcher.state, "starting")
        self.assertEqual(launcher.host, "")  # not added anywhere until it answers

        self.camera = {"virtual": True, "factoryLogin": True}
        launcher.refresh()
        self.assertEqual(launcher.state, "running")
        self.assertEqual(launcher.host, "172.20.1.5")
        self.assertEqual(launcher.running_host(), "172.20.1.5")
        self.assertIn("заводський пароль", launcher.line)

    def test_a_ready_distro_is_not_made_again(self):
        wsl = FakeWsl(distros=[v.DISTRO])
        self.launcher(wsl).launch()
        self.assertFalse(any(c[:1] == ["--import"] for c in wsl.calls))
        self.assertEqual(len(self.spawned), 1)

    def test_a_damaged_download_is_refused(self):
        wsl = FakeWsl()
        launcher = self.launcher(wsl, bad=b"something else")
        launcher.launch()
        self.assertEqual(launcher.state, "error")
        self.assertIn("SHA-256", launcher.line)
        self.assertFalse(any(c[:1] == ["--import"] for c in wsl.calls))

    def test_package_failure_is_said(self):
        launcher = self.launcher(FakeWsl(distros=[v.DISTRO], install_code=100))
        launcher.launch()
        self.assertEqual(launcher.state, "error")
        self.assertIn("no network", launcher.line)
        self.assertEqual(self.spawned, [])

    def test_a_camera_still_running_after_a_station_restart_is_seen(self):
        (self.data / "camera.log").write_text("Віртуальна камера працює: 172.20.1.9 (MAC x)\n", encoding="utf-8")
        self.camera = {"virtual": True, "factoryLogin": False}
        launcher = self.launcher(FakeWsl(distros=[v.DISTRO]))
        launcher.refresh()
        self.assertEqual(launcher.state, "running")
        self.assertEqual(launcher.host, "172.20.1.9")
        self.assertIn("пароль станції", launcher.line)

        self.camera = None  # it stopped
        launcher.refresh()
        self.assertEqual(launcher.state, "idle")
        self.assertEqual(launcher.host, "")

    def test_stop_and_factory_reset(self):
        wsl = FakeWsl(distros=[v.DISTRO])
        launcher = self.launcher(wsl)
        launcher.launch()
        self.camera = {"virtual": True}
        launcher.refresh()
        launcher.factoryReset()
        self.assertIn("172.20.1.5: скинути", launcher.line)
        launcher.halt()
        self.assertIn(
            ["-d", v.DISTRO, "-u", "root", "--", "pkill", "-TERM", "-f", "python3 -m virtual_camera"], wsl.calls
        )
        self.assertEqual(launcher.state, "idle")
        self.assertEqual(launcher.host, "")

    def test_a_camera_started_another_way_is_used_not_doubled(self):
        self.camera = {"virtual": True, "factoryLogin": True}
        launcher = self.launcher(FakeWsl(distros=[v.DISTRO]))
        launcher.launch()
        self.assertEqual(self.spawned, [])
        self.assertEqual(launcher.state, "running")
        self.assertIn("запущена не станцією", launcher.line)
        launcher.halt()  # not ours to stop
        self.assertEqual(launcher.state, "running")
        self.assertIn("«вихід»", launcher.line)

    def test_ports_taken_by_something_else_are_said_before_starting(self):
        launcher = self.launcher(FakeWsl(distros=[v.DISTRO]), busy=(80, 554))
        launcher.launch()
        self.assertEqual(self.spawned, [])
        self.assertEqual(launcher.state, "error")
        self.assertIn("порти 80, 554", launcher.line)

    def test_a_camera_that_quits_at_once_says_why(self):
        launcher = self.launcher(FakeWsl(distros=[v.DISTRO]))
        launcher.launch()
        (self.data / "camera.log").write_text("Traceback ...\nOSError: [Errno 98] Address in use\n", encoding="utf-8")
        launcher.refresh()
        self.assertEqual(launcher.state, "error")
        self.assertIn("Address in use", launcher.line)

    def test_wsl_text_in_utf16_or_utf8(self):
        self.assertEqual(v._text("Ubuntu\r\n".encode("utf-16-le")), "Ubuntu\r\n")
        self.assertEqual(v._text("Ubuntu\n".encode()), "Ubuntu\n")
        self.assertEqual(v.wsl_path(Path("C:/a/b c")), "/mnt/c/a/b c")
        self.assertIn("--fresh", v.camera_command(Path("C:/x"), True))


class DevicesTests(unittest.TestCase):
    """The pilot adds it; the station then labels it «СИМУЛЯТОР» everywhere its name shows."""

    def test_search_asks_the_simulator_and_the_saved_record_is_labelled(self):
        import devices
        import devices_routeaware

        with tempfile.TemporaryDirectory() as home:
            saved = devices.DATA, devices.DB, devices.interfaces
            devices.DATA, devices.DB = Path(home), Path(home) / "d.sqlite3"
            devices.interfaces = lambda: []
            try:
                d = devices_routeaware.Devices()
                d.simulator_host = lambda: "172.20.1.5"
                self.assertIn("172.20.1.5", d._known_hosts())
                did = d.addDevice("", "OpenIPC", "172.20.1.5", 554, "rtsp", "")
                other = d.addDevice("Реальна", "OpenIPC", "192.168.1.10", 554, "rtsp", "")
                self.assertTrue(d.mark_simulator("172.20.1.5"))
                self.assertFalse(d.mark_simulator("172.20.1.5"))  # once
                items = {i["id"]: i for i in d.items}
                self.assertTrue(items[did]["simulator"])
                self.assertTrue(items[did]["displayName"].startswith("СИМУЛЯТОР · "))
                self.assertFalse(items[other]["simulator"])
                self.assertEqual(items[other]["displayName"], "Реальна")
                self.assertIn("simulator", devices.Devices.STATION_KEYS)
            finally:
                devices.DATA, devices.DB, devices.interfaces = saved


if __name__ == "__main__":
    unittest.main()
