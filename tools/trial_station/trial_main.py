"""The start of the TRIAL station: the station itself (src/app/main.py) and, beside it, the test mode.

Only the trial build is made from this file (.github/workflows/trial-build.yml); a release is made from src/app/main.py
and has nothing of this folder inside (tools/check_no_test_mode.py looks into the built package). From the source:

    python tools/trial_station/trial_main.py
"""

import hashlib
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

            server = Server(Driver(root, rt, station.DATA), station.DATA, app)
            if server.start():
                app.aboutToQuit.connect(server.stop)
        except Exception:  # noqa: BLE001 - the station goes on without the test mode
            station.log_startup()

    return started


class OwnKeys:
    """Windows' store as the camera's agent sees it here: the same store, every name with this trial's own mark in it."""

    def __init__(self, vault, mark):
        self._vault, self._mark = vault, mark

    def _own(self, key):
        kind, _, name = key.partition("/")
        return f"{kind}/{self._mark}/{name}"

    def get(self, key):
        return self._vault.get(self._own(key))

    def put(self, key, value):
        self._vault.put(self._own(key), value)

    def delete(self, key):
        self._vault.delete(self._own(key))


def another_station(make, folder):
    """The camera knows a station by a secret in Windows' store, one for the whole Windows user: a trial with the same one
    WAS the installed station to it and could take the session, and with it the controls, from the station that flies
    (found by the review of #1066, owner's yes 2026-12-31). So the agent's secrets are the trial's own, others for
    another data folder, and it says it is the trial wherever it is named. The cameras' passwords and the station's SSH
    keys stay shared: without them it could not log in to a camera at all."""
    place = os.path.normcase(os.path.abspath(folder))
    mark = "trial-" + hashlib.sha256(place.encode("utf-8", "surrogatepass")).hexdigest()[:16]

    def made(*args, vault=None, **more):
        agent = make(*args, vault=OwnKeys(vault, mark) if vault is not None else None, **more)
        # Short and Latin: the camera keeps 60 bytes of a name.
        agent._station_name = agent._station_name[:30] + "-trial"
        return agent

    return made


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
    import camera_agent

    camera_agent.CameraAgent = another_station(camera_agent.CameraAgent, os.environ.get("LOCALAPPDATA", Path.home()))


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
        station.fell_while_starting()
        raise
