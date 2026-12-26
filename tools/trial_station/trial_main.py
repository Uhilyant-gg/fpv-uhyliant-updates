"""The start of the TRIAL station: the station itself (src/app/main.py) and, beside it, the test mode.

Only the trial build is made from this file (.github/workflows/trial-build.yml); a release is made from src/app/main.py
and has nothing of this folder inside (tools/check_no_test_mode.py looks into the built package). From the source:

    python tools/trial_station/trial_main.py
"""

import re
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src" / "app"))

if __name__ == "__main__" and sys.argv[1:] == ["--recorder-helper"]:
    # As in src/app/main.py: the spare recorder's own process, before anything of the station is loaded.
    import recorder_helper

    recorder_helper.main()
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

            server = Server(Driver(root), station.DATA, app)
            if server.start():
                app.aboutToQuit.connect(server.stop)
        except Exception:  # noqa: BLE001 - the station goes on without the test mode
            station.log_startup()

    return started


def own_settings():
    """What is switched here never reaches the station installed on this computer: its settings are in Windows' registry
    and in Windows' own folder, and a data folder of the trial's own (LOCALAPPDATA) moves neither."""
    import app_paths
    from PySide6.QtCore import QStandardPaths

    app_paths.ORGANIZATION = "FPV-Uhyliant-Trial"
    QStandardPaths.setTestModeEnabled(True)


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
