"""The station's side of its watchdog (station_watchdog.py; owner 2026-12-11 «станція не має зникати під час польоту»).

* ``start()``: the watchdog process is started once (the same program with ``--watchdog``; a station the watchdog
  itself started again already has one: ``--watched-by``), then a heartbeat every ``BEAT_MS`` from the screen's
  thread: a hung screen stops it.
* ``setFlight(flying, camera, armed)`` from Main.qml: in flight = the flight screen open (not «Налаштування екрана») or
  the drone armed; the watchdog brings back only a station that was in flight.
* ``exit()``: the normal end (also the pilot's confirmed close in flight): the watchdog ends too.
* A station the watchdog started again (``station-restart.json`` names this process) goes straight back to the flight
  screen of the same camera (``resumeFlight`` → Main.qml connectDevice: its presets, OSD and windows come with it,
  the camera agent is taken back by camera_agent), then writes a crash report and the «Звіти» line «Станцію
  перезапущено під час польоту, відновлено за N с» (N = from the moment the watchdog saw the failure).
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import station_watchdog as wd

BEAT_MS = 500
RESUME_GIVE_UP_S = 45.0  # back on the flight screen by then, else the report says it was not
REASONS = {'crash': 'аварійно закрилась або її зупинили', 'hang': 'зависла'}


def watchdog_command(argv: list[str], frozen: bool, executable: str, pid: int, data: Path) -> list[str]:
    """The watchdog's own start: the same program with ``--watchdog``, the station's next start after ``--``."""
    if frozen:
        prog = [executable]
        station = [executable] + wd.restart_args(list(argv[1:]))
    else:
        script = str(Path(argv[0]).resolve())
        prog = [executable, script]
        station = [executable, script] + wd.restart_args(list(argv[1:]))
    cwd = str(Path(executable).resolve().parent) if frozen else str(Path(argv[0]).resolve().parent)
    return prog + ['--watchdog', '--pid', str(pid), '--data', str(data), '--cwd', cwd, '--'] + station


class StationWatch(QObject):
    resumeFlight = Signal(str)
    resumeChanged = Signal()

    def __init__(
        self,
        data,
        crashes=None,
        reports=None,
        watched_by=None,
        pid=None,
        wall=time.time,
        clock=time.monotonic,
        spawn=wd.spawn,
        parent=None,
    ):
        super().__init__(parent)
        self.data = Path(data)
        self._crashes = crashes
        self._reports = reports
        self._watched_by = watched_by
        self._pid = int(pid or os.getpid())
        self._wall, self._clock, self._spawn = wall, clock, spawn
        self._seq = 0
        self._flying = False
        self._armed = None
        self._camera = ''
        self._state = 'run'
        self._timer = QTimer(self)
        self._timer.setInterval(BEAT_MS)
        self._timer.timeout.connect(self.beat)
        self.watchdog_pid = None
        self.restart = self._take_restart()
        self._resume = 'pending' if self.restart.get('camera') else ('none' if not self.restart else 'ground')
        self._resume_started = None
        self.reported = None  # (summary, seconds) once written (tests)

    # --- the restart this process came from -------------------------------------------------------------
    def _take_restart(self) -> dict:
        path = self.data / wd.RESTART
        info = wd.read_json(path)
        if not info or info.get('newPid') != self._pid:
            return {}
        try:
            path.unlink()
        except OSError:
            pass
        return info

    @Property(str, notify=resumeChanged)
    def resume(self):
        """none (an ordinary start) / pending / done / failed / ground (started again, no camera to go back to)."""
        return self._resume

    @Property(str, notify=resumeChanged)
    def resumeCamera(self):
        return self.restart.get('camera', '') if self._resume == 'pending' else ''

    # --- start and the heartbeat ------------------------------------------------------------------------
    def start(self, argv=None, frozen=None, executable=None):
        """The watchdog (unless one already watches this station), then the heartbeat."""
        if self._watched_by is None:
            argv = list(sys.argv if argv is None else argv)
            frozen = bool(getattr(sys, 'frozen', False)) if frozen is None else frozen
            cmd = watchdog_command(argv, frozen, executable or sys.executable, self._pid, self.data)
            try:
                self.watchdog_pid = self._spawn(cmd, None)
            except OSError:
                self.watchdog_pid = None
        else:
            self.watchdog_pid = self._watched_by
        self.beat()
        self._timer.start()

    @Slot()
    def beat(self):
        self._seq += 1
        wd.write_json(
            self.data / wd.BEAT,
            {
                'pid': self._pid,
                'seq': self._seq,
                'wall': self._wall(),
                'state': self._state,
                'flying': self._flying,
                'armed': self._armed,
                'camera': self._camera,
                'resume': self._resume,
            },
        )
        if self._resume == 'pending' and self._resume_started is not None:
            if self._clock() - self._resume_started >= RESUME_GIVE_UP_S:
                self._finish(False)

    def beginResume(self):
        """After the home screen is shown: back to the flight screen of the camera that flew."""
        if self._resume != 'pending':
            if self._resume == 'ground':
                self._report(None, back=False, note='камери в польоті не було')
            return
        self._resume_started = self._clock()
        self.resumeFlight.emit(self.restart.get('camera', ''))

    @Slot(bool, str, 'QVariant')
    def setFlight(self, flying, camera, armed=None):
        self._flying = bool(flying)
        self._camera = str(camera or '') if flying else ''
        self._armed = armed if isinstance(armed, bool) else None
        if self._flying and self._resume == 'pending' and self._camera == self.restart.get('camera'):
            self._finish(True)
        if self._timer.isActive():
            self.beat()  # the watchdog knows at once (a crash right after «Почати політ» is brought back too)

    def exit(self):
        """The normal end: the watchdog ends with it."""
        self._timer.stop()
        self._state = 'exit'
        self._flying = False
        for _ in range(5):  # the watchdog may be reading the file this very moment
            if self.beat_written():
                return
            time.sleep(0.05)

    def beat_written(self) -> bool:
        self._seq += 1
        return wd.write_json(
            self.data / wd.BEAT,
            {'pid': self._pid, 'seq': self._seq, 'wall': self._wall(), 'state': self._state, 'flying': False},
        )

    # --- the report -------------------------------------------------------------------------------------
    def _finish(self, back: bool):
        self._resume = 'done' if back else 'failed'
        self.resumeChanged.emit()
        self._report(self._wall() - float(self.restart.get('detected') or self._wall()), back=back)

    def _report(self, seconds, back, note=''):
        why = REASONS.get(self.restart.get('reason'), 'зникла')
        if back:
            summary = f'Станцію перезапущено під час польоту (вона {why}), відновлено за {seconds:.1f} с.'
        else:
            summary = f'Станцію перезапущено під час польоту (вона {why}); до екрана польоту не повернулась' + (
                f': {note}.' if note else ' сама — відкрийте камеру кнопкою «▶ Політ».'
            )
        self.reported = (summary, seconds)
        extra = {'restart': dict(self.restart), 'recoveredSeconds': seconds, 'backInFlight': back}
        if self._crashes is not None:
            self._crashes.write('flight-restart', summary + ' ' + str(self.restart.get('text') or ''), extra)
        if self._reports is not None:
            self._reports.write('station-restart', summary, extra, problem=True)
        try:
            import flight_recorder

            flight_recorder.event('station-restart', summary, seconds=seconds, reason=self.restart.get('reason'))
        except Exception:  # noqa: BLE001
            pass
