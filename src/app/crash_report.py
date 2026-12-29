"""Crash reports the station collects by itself (owner, 2026-12-05: «дам доступ до ПК, а ти все перевірятимеш сам»).

No button and no window: every report is a small JSON file in DATA/crash-reports, read by the developer on the
pilot's PC. What is caught: an error in the program (also in a background thread), a hard crash of the process
(Python's faulthandler writes the stack of the thread that died, Windows' own journal names the library; the next start
turns them into a report), the station closing without
its normal exit, errors on the screens (QML), and a frozen screen (no answer for FREEZE_S: the stacks of every
thread are written while it hangs). Passwords and keys never go in (diagnostics_bundle's sanitising); only the
newest KEEP files stay.
"""

from __future__ import annotations

import faulthandler
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter, deque
from datetime import datetime
from pathlib import Path

from diagnostics_bundle import _sanitize
from json_store import read_json, write_json_atomic

KEEP = 50  # report files kept, newest first
FREEZE_S = 5.0  # the screen not answering this long is a freeze
BEAT_MS = 500
QML_REPORTS_MAX = 30  # distinct screen errors written per run (the same error is written once)
RUNNING = 'running.json'
FATAL = 'fatal.log'
TRAIL = 'trail.log'  # which threads ran and the newest messages, second by second: what a hard crash cannot tell
TRAIL_BYTES = 200_000  # then it starts anew
TRAIL_LINES = 80  # its end goes into the crash report


class CrashReporter:
    def __init__(self, folder, version, clock=time.monotonic, wall=time.time, windows_crash=None):
        self.folder = Path(folder)
        self.version = version
        self._clock = clock
        self._wall = wall
        self._windows_crash = windows_crash or read_windows_crash
        self._log = deque(maxlen=200)  # the newest messages of this run, for the context of a report
        self._qml_seen = set()
        # None until the screen's first beat: loading the screen (QML compiled afresh after an update, ≈5 s)
        # happens before the event loop runs and is not a freeze.
        self._beat = None
        self._frozen = False
        self._lock = threading.Lock()
        self._fatal = None
        self._stop = threading.Event()
        self._trail = None
        self._trail_lock = threading.Lock()
        self._unwritten = deque(maxlen=200)
        self._newest = deque(maxlen=TRAIL_LINES)
        self._threads = Counter()
        self.written = []  # paths of the reports of this run (tests)

    # --- reports ------------------------------------------------------------------------------------------
    def write(self, kind, text, extra=None):
        """One report file; never raises."""
        try:
            import flight_recorder

            if kind != 'stall':  # gui_stall has told the recorder itself
                whole = _sanitize(str(text or '').strip())  # before any cut: a cut «password=» hides nothing
                # The chart shows the first 200 characters: of a traceback the error is its LAST line.
                first = whole[whole.rfind('\n') + 1 :] if 'Traceback (most recent' in whole else whole[:400]
                # «report», not «kind»: that is event()'s own argument, and the call failed in silence until 2.1.54.
                flight_recorder.event('error', first[:400], report=kind, detail=whole[-400:])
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
        line = f'{time.strftime("%H:%M:%S", time.localtime(self._wall()))} {line}'
        self._log.append(line)
        self._unwritten.append(line)

    # --- the trail ----------------------------------------------------------------------------------------
    def follow(self):
        """Every second from a thread of its own: the threads that came and went, the new messages. Not the screen's
        and not the freeze watch's: a disk that hangs would stop them too.

        A hard crash leaves only the stack of the thread that died; in 2.1.54-rc4 that was the event loop alone, and
        that a decoder was just ending had to be worked out from file times (2026-12-28)."""
        now = Counter(t.name for t in threading.enumerate())
        came, went = now - self._threads, self._threads - now
        self._threads = now
        if came or went:
            names = [f'+{n}' if k == 1 else f'+{n}×{k}' for n, k in sorted(came.items())]
            names += [f'-{n}' if k == 1 else f'-{n}×{k}' for n, k in sorted(went.items())]
            self._unwritten.append(
                f'{time.strftime("%H:%M:%S", time.localtime(self._wall()))} потоки: {" ".join(names)}'
            )
        lines = []
        while self._unwritten:
            lines.append(_sanitize(self._unwritten.popleft()))
        with self._trail_lock:
            trail = self._trail
            if not lines or trail is None:
                return
            self._newest.extend(lines)
            try:
                if trail.tell() > TRAIL_BYTES:
                    trail.seek(0)
                    trail.truncate()
                    lines = list(self._newest)  # a crash right now must not find an empty trail
                trail.write('\n'.join(lines) + '\n')
                trail.flush()  # to Windows: it survives the station's crash
            except (OSError, ValueError):
                self._trail = None  # a full disk: the station goes on without it

    # --- start and exit -----------------------------------------------------------------------------------
    def start(self):
        """At the start: a report of how the last run ended, then this run is watched."""
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        running = self.folder / RUNNING
        fatal = self.folder / FATAL
        stacks = ''
        if fatal.exists():
            try:
                stacks = fatal.read_text(encoding='utf-8', errors='replace')[-20000:]
            except OSError:
                pass
        trail = []
        try:
            trail = (self.folder / TRAIL).read_text(encoding='utf-8', errors='replace').splitlines()[-TRAIL_LINES:]
        except OSError:
            pass
        ran = running.exists()
        before = (read_json(running, {}) or {}) if ran else {}
        windows = self._windows_crash(before) if ran else ''
        real = bool(last_real_fault(stacks))
        if ran or real:
            if real or windows:
                parts = [fatal_summary(stacks) if real else '', windows, stacks]
            else:
                parts = [
                    'Станція минулого разу закрилася без звичайного виходу '
                    '(зависла, її зупинили або вимкнулося живлення).',
                    'До того Windows позначала безпечні винятки (вони станцію не закривають):\n' + stacks
                    if stacks.strip()
                    else '',
                ]
            self.write(
                'crash' if real or windows else 'abnormal-exit',
                '\n\n'.join(p for p in parts if p.strip()),
                {'previousRun': before, 'trail': trail},
            )
        try:
            self._trail = open(  # noqa: SIM115 - kept open for follow()
                self.folder / TRAIL, 'w', encoding='utf-8', errors='replace'
            )
        except OSError:
            self._trail = None
        try:
            running.write_text(
                json.dumps(
                    {'version': self.version, 'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'pid': os.getpid()}
                ),
                encoding='utf-8',
            )
            self._fatal = open(fatal, 'w', encoding='utf-8')  # noqa: SIM115 - kept open for faulthandler
            # Only the thread that faulted. faulthandler also runs on exceptions Windows raises and handles itself (any
            # program that reads the screen makes Qt's window raise 0x8001010d, handled inside rpcrt4), and with all
            # threads it reads their stacks without the GIL: a frame just freed = a second fault, which ends the
            # station (2.1.51, owner's drone, 2026-12-24 19:09; test_crash_report reproduces it).
            faulthandler.enable(file=self._fatal, all_threads=False)
        except OSError:
            self._fatal = None

    def finish(self):
        """The normal exit: nothing to report next time."""
        self._stop.set()
        trail, self._trail = self._trail, None
        if trail is not None and self._trail_lock.acquire(timeout=0.5):  # a disk that hangs must not hold the exit
            try:
                trail.close()
                (self.folder / TRAIL).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
            finally:
                self._trail_lock.release()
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
        import main_thread_gc  # here: the launcher's checks read this module without Qt

        parts = []
        for tid, stack in main_thread_gc.stacks().items():
            name = next((t.name for t in threading.enumerate() if t.ident == tid), str(tid))
            mark = ' (екран)' if tid == main_thread_id else ''
            lines = [traceback.FrameSummary(*line) for line in stack]
            parts.append(f'--- {name}{mark}\n' + ''.join(traceback.format_list(lines)))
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

        def trail():
            while not self._stop.wait(1.0):
                try:
                    self.follow()
                except Exception:  # noqa: BLE001 - the trail only helps, it must not end or report itself
                    pass

        threading.Thread(target=trail, name='crash-trail', daemon=True).start()
        threading.Thread(target=loop, name='freeze-watch', daemon=True).start()
        return timer


FAULT = re.compile(r'(?=Windows fatal exception: |Fatal Python error: )')
HANDLED_CODE = re.compile(r'Windows fatal exception: code 0x([0-9a-fA-F]+)')


def last_real_fault(log: str) -> str:
    """The part of fatal.log from the last fault that can end a program; '' when there is none.

    faulthandler sees every exception first, also those Windows raises and handles itself (COM and RPC results such as
    0x8001010d). A fault of the processor or of Windows has the code 0xC…… or a name («access violation»)."""
    for part in reversed(FAULT.split(log)):
        code = HANDLED_CODE.match(part)
        if FAULT.match(part) and not (code and int(code[1], 16) >> 30 != 3):
            return part
    return ''


def fatal_summary(stacks: str) -> str:
    """The first line of a hard crash's report: which thread died and where it stood.

    faulthandler writes the stack of the thread that faulted («Stack», in logs up to 2.1.51 «Current thread» among all
    the others) only when that thread runs Python; a fault in a thread without Python (Qt, the sound or video
    libraries) has none, and the other threads' lines of an old log are only where they stood then, not the cause
    (2.1.34, 2026-12-17: «camera_audio.py 745» was read as the cause)."""
    lines = (last_real_fault(stacks) or stacks).splitlines()
    head = next((x.strip() for x in lines if 'fatal exception' in x or x.startswith('Fatal Python error')), '')
    kind = head.split(':', 1)[-1].strip() if head else 'аварія'

    for i, line in enumerate(lines):
        if not line.startswith(('Current thread ', 'Stack (')):
            continue
        frames = []
        for frame in lines[i + 1 :]:
            if not frame.strip().startswith('File '):
                break
            frames.append(frame.strip())
        if line.startswith('Current thread '):
            who = f'потоці Python {line.split()[2]}'
        elif frames and frames[-1].endswith(' in <module>'):
            who = 'потоці екрана'
        else:
            who = 'фоновому потоці Python'
        return f'Аварія ({kind}) у {who}: {frames[0] if frames else "без рядка Python"}'
    text = f'Аварія ({kind}) не в потоці Python: у бібліотеці (Qt, звук, відео)'
    if any(line.startswith('Thread 0x') for line in lines):
        text += ' або у сторожі Python; рядки нижче — лише де стояли потоки Python у ту мить, не причина'
    return text


def windows_crash_line(events: str, previous: dict) -> str:
    """The last run's crash in Windows' own journal («Application Error» records as XML): the code, the library and
    the place in it; '' when the journal has none for that process."""
    try:
        pid = int(previous['pid'])
        started = time.mktime(time.strptime(previous['started'], '%Y-%m-%d %H:%M:%S'))
    except (KeyError, TypeError, ValueError, OverflowError):
        return ''
    for event in re.findall(r'<Event .*?</Event>', events, re.S):
        data = dict(re.findall(r"<Data Name=['\"](\w+)['\"]>([^<]*)</Data>", event))
        at = re.search(r"SystemTime=['\"](\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", event)
        try:
            if at is None or int(data['ProcessId'], 16) != pid:
                continue
            if datetime.fromisoformat(at[1] + '+00:00').timestamp() < started - 5:
                continue  # the same process number, long ago
            place = f'{data["ModuleName"]}+0x{int(data["FaultingOffset"], 16):x}'
            return f'Windows: аварія {data["ExceptionCode"]} у {place}'
        except (KeyError, ValueError):
            continue
    return ''


def read_windows_crash(previous: dict) -> str:
    """Read once, at the start after a run that did not close normally (≈0.1 s)."""
    if sys.platform != 'win32' or not previous.get('pid'):
        return ''
    query = "/q:*[System[Provider[@Name='Application Error'] and (EventID=1000)]]"
    try:
        out = subprocess.run(
            ['wevtutil', 'qe', 'Application', query, '/c:20', '/rd:true', '/f:xml'],
            capture_output=True,
            timeout=3,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ''
    return windows_crash_line(out.decode('utf-8', errors='replace'), previous)


def install(app, folder, version):
    reporter = CrashReporter(folder, version)
    reporter.start()
    reporter.install_hooks()
    reporter.install_qt()
    reporter._timer = reporter.watch(app)
    return reporter
