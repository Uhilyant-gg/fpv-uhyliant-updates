"""Crash reports the station collects by itself (owner, 2026-12-05: «дам доступ до ПК, а ти все перевірятимеш сам»).

No button and no window: every report is a small JSON file in DATA/crash-reports, read by the developer on the
pilot's PC. What is caught: an error in the program (also in a background thread), a hard crash of the process
(Python's faulthandler writes the stacks; the next start turns them into a report), the station closing without
its normal exit, errors on the screens (QML), and a frozen screen (no answer for FREEZE_S: the stacks of every
thread are written while it hangs). Passwords and keys never go in (diagnostics_bundle's sanitising); only the
newest KEEP files stay.
"""

from __future__ import annotations

import faulthandler
import json
import os
import sys
import threading
import time
import traceback
from collections import deque
from pathlib import Path

from diagnostics_bundle import _sanitize
from json_store import read_json, write_json_atomic

KEEP = 50  # report files kept, newest first
FREEZE_S = 5.0  # the screen not answering this long is a freeze
BEAT_MS = 500
QML_REPORTS_MAX = 30  # distinct screen errors written per run (the same error is written once)
RUNNING = 'running.json'
FATAL = 'fatal.log'


class CrashReporter:
    def __init__(self, folder, version, clock=time.monotonic, wall=time.time):
        self.folder = Path(folder)
        self.version = version
        self._clock = clock
        self._wall = wall
        self._log = deque(maxlen=200)  # the newest messages of this run, for the context of a report
        self._qml_seen = set()
        # None until the screen's first beat: loading the screen (QML compiled afresh after an update, ≈5 s)
        # happens before the event loop runs and is not a freeze.
        self._beat = None
        self._frozen = False
        self._lock = threading.Lock()
        self._fatal = None
        self._stop = threading.Event()
        self.written = []  # paths of the reports of this run (tests)

    # --- reports ------------------------------------------------------------------------------------------
    def write(self, kind, text, extra=None):
        """One report file; never raises."""
        try:
            import flight_recorder

            flight_recorder.event("error", str(text or "")[:400], kind=kind)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(self._wall()))
            with self._lock:
                n = len(self.written)
                path = self.folder / f'{stamp}-{n:02d}-{kind}.json'
                report = {
                    'kind': kind,
                    'version': self.version,
                    'time': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self._wall())),
                    'platform': sys.platform,
                    'text': text,
                    'recent': list(self._log)[-60:],
                    **(extra or {}),
                }
                write_json_atomic(path, _sanitize(report), ensure_ascii=False, indent=2)
                self.written.append(path)
            self._prune()
            return path
        except Exception:  # noqa: BLE001 - a report must never take the station down
            return None

    def _prune(self):
        files = sorted(self.folder.glob('*.json'), reverse=True)
        for old in [f for f in files if f.name != RUNNING][KEEP:]:
            try:
                old.unlink()
            except OSError:
                pass

    def note(self, line):
        self._log.append(f'{time.strftime("%H:%M:%S", time.localtime(self._wall()))} {line}')

    # --- start and exit -----------------------------------------------------------------------------------
    def start(self):
        """At the start: a report of how the last run ended, then this run is watched."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        running = self.folder / RUNNING
        fatal = self.folder / FATAL
        crashed = fatal.exists() and fatal.stat().st_size > 0
        if running.exists() or crashed:
            before = read_json(running, {}) if running.exists() else {}
            stacks = fatal.read_text(encoding='utf-8', errors='replace')[-20000:] if crashed else ''
            self.write(
                'crash' if crashed else 'abnormal-exit',
                (fatal_summary(stacks) + '\n\n' + stacks if stacks else '')
                or 'Станція минулого разу закрилася без звичайного виходу (зависла, її зупинили або вимкнулося живлення).',
                {'previousRun': before},
            )
        try:
            running.write_text(
                json.dumps(
                    {'version': self.version, 'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'pid': os.getpid()}
                ),
                encoding='utf-8',
            )
            self._fatal = open(fatal, 'w', encoding='utf-8')  # noqa: SIM115 - kept open for faulthandler
            faulthandler.enable(file=self._fatal, all_threads=True)
        except OSError:
            self._fatal = None

    def finish(self):
        """The normal exit: nothing to report next time."""
        self._stop.set()
        try:
            if self._fatal is not None:
                faulthandler.disable()
                self._fatal.close()
                (self.folder / FATAL).unlink(missing_ok=True)
            (self.folder / RUNNING).unlink(missing_ok=True)
        except OSError:
            pass

    # --- errors -------------------------------------------------------------------------------------------
    def install_hooks(self):
        previous = sys.excepthook

        def on_error(kind, value, tb):
            self.write('error', ''.join(traceback.format_exception(kind, value, tb)))
            previous(kind, value, tb)

        sys.excepthook = on_error
        previous_thread = threading.excepthook

        def on_thread_error(args):
            if args.exc_type is not SystemExit:
                name = args.thread.name if args.thread else '?'
                text = ''.join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
                self.write('thread-error', f'Потік «{name}»:\n{text}')
            previous_thread(args)

        threading.excepthook = on_thread_error

    def qt_message(self, level, context, message):
        """Qt's messages: kept for context; a screen error (QML) is written once per distinct text."""
        text = str(message)
        self.note(f'[{level}] {text}')
        screen = '.qml' in text or (getattr(context, 'file', '') or '').endswith('.qml')
        if level in ('warning', 'critical', 'fatal') and screen and ('Error' in text or level != 'warning'):
            key = text.split(': ', 1)[-1]
            if key not in self._qml_seen and len(self._qml_seen) < QML_REPORTS_MAX:
                self._qml_seen.add(key)
                self.write('screen-error', text)

    def install_qt(self):
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler

        names = {
            QtMsgType.QtDebugMsg: 'debug',
            QtMsgType.QtInfoMsg: 'info',
            QtMsgType.QtWarningMsg: 'warning',
            QtMsgType.QtCriticalMsg: 'critical',
            QtMsgType.QtFatalMsg: 'fatal',
        }

        def handler(kind, context, message):
            self.qt_message(names.get(kind, 'warning'), context, message)
            try:
                sys.stderr.write(str(message) + '\n')
            except Exception:  # noqa: BLE001 - no console in the packaged app
                pass

        qInstallMessageHandler(handler)

    # --- freezes ------------------------------------------------------------------------------------------
    def beat(self):
        self._beat = self._clock()
        self._frozen = False

    def check_freeze(self, main_thread_id=None):
        """From the watching thread: a report once per freeze, with what every thread was doing."""
        if self._beat is None:
            return False
        idle = self._clock() - self._beat
        if idle < FREEZE_S or self._frozen:
            return False
        self._frozen = True
        frames = sys._current_frames()
        parts = []
        for tid, frame in frames.items():
            name = next((t.name for t in threading.enumerate() if t.ident == tid), str(tid))
            mark = ' (екран)' if tid == main_thread_id else ''
            parts.append(f'--- {name}{mark}\n' + ''.join(traceback.format_stack(frame)))
        self.write('freeze', f'Екран не відповідає {idle:.1f} с.\n' + '\n'.join(parts), {'idleS': round(idle, 1)})
        return True

    def watch(self, app):
        """Beats on the screen's thread, watched from a background thread."""
        from PySide6.QtCore import QTimer

        timer = QTimer(app)
        timer.timeout.connect(self.beat)
        timer.start(BEAT_MS)
        main_id = threading.main_thread().ident

        def loop():
            while not self._stop.wait(1.0):
                self.check_freeze(main_id)

        threading.Thread(target=loop, name='freeze-watch', daemon=True).start()
        return timer


def fatal_summary(stacks: str) -> str:
    """The first line of a hard crash's report: which thread died and where the screen's thread stood.

    faulthandler marks the thread that faulted «Current thread» only when it runs Python; a fault in a thread without
    Python (Qt, the sound or video libraries, Python's own C watchdog) has no such mark, and the screen's line under
    it is only where the screen stood then, not the cause (2.1.34, 2026-12-17: «camera_audio.py 745» was read as the
    cause; the crash was in faulthandler's watchdog thread)."""
    lines = stacks.splitlines()
    head = next((x.strip() for x in lines if 'fatal exception' in x or x.startswith('Fatal Python error')), '')
    kind = head.split(':', 1)[-1].strip() if head else 'аварія'

    def first_frame(marker):
        for i, line in enumerate(lines):
            if line.startswith(marker):
                for frame in lines[i + 1 :]:
                    frame = frame.strip()
                    if frame.startswith('File '):
                        return frame
                    if not frame:
                        break
                return ''
        return None

    current = next((x for x in lines if x.startswith('Current thread ')), None)
    if current is not None:
        where = first_frame(current) or 'без рядка Python'
        return f'Аварія ({kind}) у потоці Python {current.split()[2]}: {where}'
    return (
        f'Аварія ({kind}) не в потоці Python: у бібліотеці (Qt, звук, відео) або у сторожі Python; '
        'рядки нижче — лише де стояли потоки Python у ту мить, не причина'
    )


def install(app, folder, version):
    reporter = CrashReporter(folder, version)
    reporter.start()
    reporter.install_hooks()
    reporter.install_qt()
    reporter._timer = reporter.watch(app)
    return reporter
