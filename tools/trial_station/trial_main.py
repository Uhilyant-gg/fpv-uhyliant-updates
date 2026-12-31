"""The start of the TRIAL station: the station itself (src/app/main.py) and, beside it, the test mode.

Only the trial build is made from this file (.github/workflows/trial-build.yml); a release is made from src/app/main.py
and has nothing of this folder inside (tools/check_no_test_mode.py looks into the built package). From the source:

    python tools/trial_station/trial_main.py
"""

import os
import re
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "app"))

if __name__ == "__main__" and sys.argv[1:] == ["--recorder-helper"]:
    # As in src/app/main.py: the spare recorder's own process, before anything of the station is loaded.
    import recorder_helper

    recorder_helper.main()


def own_folder(env=os.environ):
    """The trial's data never lie in the folder of the station installed on this computer, also after a double click.
    Before the station is loaded: it reads LOCALAPPDATA at once. tools/trial_ctl.py looks in the same place. The station
    restarts itself (another account, a restored copy) and the new one inherits the folder already changed."""
    base = Path(env.get("LOCALAPPDATA", Path.home()))
    env["LOCALAPPDATA"] = str(base if base.name == "FPV-Uhyliant-Trial" else base / "FPV-Uhyliant-Trial")


if __name__ == "__main__":
    own_folder()
import main as station  # noqa: E402

TRIAL = re.compile(r"\d+\.\d+\.\d+-rc\d+")


def allowed(version, frozen) -> bool:
    """A built program with a release's version never gets the test mode, whatever it was built from."""
    return not frozen or TRIAL.fullmatch(version) is not None


def with_test_mode(schedule_start):
    def started(rt, x, harness, app, root):
        schedule_start(rt, x, harness, app, root)
        if x.first_run_acceptance_smoke:
            return
        try:
            from trial_driver import Driver
            from trial_server import Server

            server = Server(Driver(root, rt), station.DATA, app)
            if server.start():
                app.aboutToQuit.connect(server.stop)
        except Exception:  # noqa: BLE001 - the station goes on without the test mode
            station.log_startup()

    return started


def own_settings():
    """What is switched here never reaches the station installed on this computer: its settings are in Windows' registry
    and in Windows' own folder, and a data folder of the trial's own moves neither. Nor does a second start of one
    station bring the other to the front."""
    import app_paths
    import single_instance
    import window_memory
    from PySide6.QtCore import QStandardPaths

    app_paths.ORGANIZATION = "FPV-Uhyliant-Trial"
    QStandardPaths.setTestModeEnabled(True)
    name = single_instance.server_name()
    single_instance.server_name = lambda: name + "-trial"
    window_memory.restore = beside_the_owner(window_memory.restore)


def beside_the_owner(restore):
    """A first start would cover the main display: the trial opens on another one, or as a plain window when it is alone."""

    def restored(window, path):
        import window_memory
        from PySide6.QtGui import QGuiApplication

        if not Path(path).exists():
            main = QGuiApplication.primaryScreen()
            other = next((s for s in QGuiApplication.screens() if s is not main and s.name() != main.name()), None)
            mode = window_memory.MAXIMIZED if other is not None else window_memory.WINDOWED
            window_memory.write(path, {"mode": mode, "screen": other.name() if other is not None else ""})
        return restore(window, path)

    return restored


def run():
    if not allowed(station.VERSION, getattr(sys, "frozen", False)):
        raise SystemExit("not a trial version: " + station.VERSION)
    own_settings()
    station.schedule_start = with_test_mode(station.schedule_start)
    return station.main()


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except SystemExit:
        raise
    except BaseException:
        station.log_startup()
        raise
