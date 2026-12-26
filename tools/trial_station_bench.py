"""A trial station of a test's own (test_trial_station.py, virtual_camera/test_trial_camera.py): started from the source
in another process, on an off-screen window, with its data in the given folder and its passwords only in its memory
(the first line of its stdin). The real data and the passwords kept in Windows are never touched.

What a person would do beside the test mode (a flight, motors on) is given on the child's stdin as Python with ``root``
(the window), ``rt`` (the runtimes) and ``bench``; the test mode itself has no such door.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import trial_ctl

TOOLS = Path(__file__).resolve().parent
APP = TOOLS.parent / "src" / "app"
DEVICES = (
    "CREATE TABLE devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,host TEXT NOT NULL,port INTEGER NOT"
    " NULL,connection TEXT NOT NULL,notes TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 0,identity_json TEXT NOT NULL"
    ' DEFAULT "{}",last_observed_at INTEGER NOT NULL DEFAULT 0)'
)
STREAMS = (
    "CREATE TABLE streams(id TEXT PRIMARY KEY,device_id TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,port INTEGER"
    " NOT NULL,path TEXT NOT NULL,protocol TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1)"
)


class Station:
    """Starts the station; ``ask`` is the test mode's client, ``person`` what is done beside it."""

    def __init__(self, folder, host="127.0.0.1", device="cam1", identity=None, passwords=None, network=False):
        self.folder = Path(folder).resolve()
        self.data = self.folder / "FPV-Uhyliant"
        self.data.mkdir(parents=True)
        self._record(host, device, identity or {})
        self.mark = self.data / trial_ctl.mark_file().name
        self.log = self.folder / "station.log"
        env = dict(
            os.environ,
            LOCALAPPDATA=str(self.folder),
            UH_TEST_DATA=str(self.folder),
            QT_QPA_PLATFORM="offscreen",
            PYTHONUTF8="1",
            TRIAL_BENCH_NETWORK="1" if network else "",
        )
        if sys.platform == "win32":
            env["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
        with self.log.open("w", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                [sys.executable, str(TOOLS / "trial_station_bench.py")],
                env=env,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=log,
            )
        self._tell(passwords or {})
        self.until(self.mark.exists, "the test mode's file", 120)

    def _tell(self, what):
        self.process.stdin.write(json.dumps(what).encode() + b"\n")
        self.process.stdin.flush()

    def _record(self, host, device, identity):
        db = sqlite3.connect(self.data / "station.db")
        db.execute(DEVICES)
        db.execute(STREAMS)
        row = (device, "Квадрик", "OpenIPC", host, 80, "Network", "", 0, json.dumps(identity), 0)
        db.execute("INSERT INTO devices VALUES(?,?,?,?,?,?,?,?,?,?)", row)
        row = ("s1", device, "Основний", "main", 554, "/stream=0", "rtsp", 1)
        db.execute("INSERT INTO streams VALUES(?,?,?,?,?,?,?,?)", row)
        db.commit()
        db.close()

    def ask(self, do, **arguments) -> dict:
        return trial_ctl.ask(do, file=self.mark, timeout=60, **arguments)

    def do(self, command, name=None, **more) -> dict:
        """A command that must be done; its windows have time to open or close."""
        answer = self.ask(command, **({} if name is None else {"name": name}), **more)
        assert answer["ok"], (command, name, answer)
        time.sleep(trial_ctl.SETTLE_S)
        return answer

    def refused(self, command, name=None, **more) -> str:
        answer = self.ask(command, **({} if name is None else {"name": name}), **more)
        assert answer["ok"] is False, (command, name, answer)
        return answer["why"]

    def windows(self) -> list:
        return self.ask("state")["windows"]

    def items(self) -> dict:
        """What is on the screen by its name; nothing while the station refuses (motors not known yet)."""
        return {item["name"]: item for item in self.ask("items").get("items", ()) if item["name"]}

    def person(self, code: str):
        """Runs ``code`` in the station's own thread and gives back ``bench.said``."""
        answer = self.folder / "said.json"
        answer.unlink(missing_ok=True)
        self._tell([code, str(answer)])
        self.until(answer.exists, code, 30)
        said = json.loads(answer.read_text(encoding="utf-8"))
        assert "error" not in said, said
        return said["said"]

    def until(self, ready, what, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if ready():
                return
            assert self.process.poll() is None, f"the station stopped: {self.tail()}"
            time.sleep(0.1)
        raise AssertionError(f"{what}: not in {seconds} s\n{self.tail()}")

    def tail(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")[-3000:]

    def stop(self):
        self.process.kill()  # Qt's own quit waits for the video and network threads
        self.process.wait(30)
        self.process.stdin.close()


class MemoryVault:
    """Windows' Credential Manager stand-in: nothing of it reaches the disk."""

    available = True

    def __init__(self, data):
        self.data = data

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = bytes(value)

    def delete(self, key):
        self.data.pop(key, None)

    def contains(self, key):
        return key in self.data


def child():
    sys.path[:0] = [str(APP), str(TOOLS), str(TOOLS / "trial_station")]
    sys.argv = ["trial"]
    import desktop_shortcut
    import windows_secret_store
    from PySide6.QtCore import QObject, Qt, Signal

    vault = MemoryVault({key: bytes.fromhex(value) for key, value in json.loads(sys.stdin.readline()).items()})
    windows_secret_store.WindowsCredentialSecretStore = lambda: vault
    desktop_shortcut.ensure = lambda *_a, **_k: None
    import trial_main

    class Person(QObject):
        asked = Signal(str)

        def __init__(self, root, rt):
            super().__init__(root)
            self.names = {"root": root, "rt": rt, "bench": self}
            self.said = None
            self.asked.connect(self._do, Qt.ConnectionType.QueuedConnection)
            threading.Thread(target=self._listen, daemon=True).start()

        def _listen(self):
            for text in sys.stdin:
                self.asked.emit(text)

        def _do(self, text):
            code, answer = json.loads(text)
            self.said = None
            try:
                exec(code, self.names)  # noqa: S102 - the test's own words, from its own pipe
                found = {"said": self.said}
            except Exception as error:  # noqa: BLE001 - said to the test
                found = {"error": repr(error)}
            made = Path(answer).with_suffix(".tmp")
            made.write_text(json.dumps(found, default=str), encoding="utf-8")
            os.replace(made, answer)

    start = trial_main.station.schedule_start

    def started(rt, x, harness, app, root):
        root.show()  # off-screen it would be maximised to 800 × 800
        if os.environ["TRIAL_BENCH_NETWORK"]:
            # Only the camera it was given: no search of this network, no group, no cloud, no radio of this computer.
            nothing = lambda *_a, **_k: None  # noqa: E731
            rt.d.discoverOpenIPC = rt.group.start = rt.cloud.start = rt.licences.start = nothing
            rt.controller.startIdleObservation = nothing
            start(rt, x, harness, app, root)
        root.setProperty("width", 1600)
        root.setProperty("height", 900)
        rt.person = Person(root, rt)

    trial_main.station.schedule_start = started
    trial_main.run()


if __name__ == "__main__":
    child()
