"""The station's last words and its restart (fault O2, 2026-12-31 and 2027-01-01).

Twice a station was gone with no crash: it had left by its normal exit, and nothing said why it quit or whether the new
process of a restart had come up. Now ``startup-stages.jsonl`` (startup_harness: append-only, 2 MB and one old part)
has, beside the ``main-entry`` of every start:

    exit            reason (REASONS below or ``restart-account`` / ``-group`` / ``-cloud``), code, restart due or not
    restart-child   what Windows answered to the start of the new process: started, childPid, attempt
    main-entry      of the new process: its own pid = childPid, and restartedFrom = the old one's

``restart-child`` with no ``main-entry`` of that pid = the new process died before its first line. Nothing of the pilot's
is written here (no arguments, folders, accounts)."""

from __future__ import annotations

import os
import sys
import threading
import time

RESTARTED_FROM = "UH_RESTARTED_FROM"  # the old process's pid, for the new one only
WRITE_S = 2.0  # a disk that hangs must not hold the exit
AGAIN_S = 1.0
SESSION_END_S = 60.0
REASONS = ("window-closed", "update", "windows-ending", "check", "unknown")
NOT_STARTED = "Станція мала перезапуститися, але Windows не відкрила її знову. Відкрийте станцію самі."
STILL_CLOSING = "Попередня станція ще не закрилася. Зачекайте хвилину й відкрийте станцію самі."


def last_words(harness, stage, status="ok", detail=None, wait_s=WRITE_S):
    """A line of the journal that can neither stop nor hold the exit."""

    def write():
        try:
            harness.mark(stage, status, detail)
        except Exception:  # noqa: BLE001 - only the record is lost
            pass

    try:
        writer = threading.Thread(target=write, name="last-words", daemon=True)
        writer.start()
        writer.join(wait_s)
    except RuntimeError:  # no thread can be started any more
        pass


class SessionEnd:
    """Windows asked the programs to end (sign-out, shutdown, restart)."""

    def __init__(self, app, clock=time.monotonic):
        self._clock, self._at = clock, None
        app.commitDataRequest.connect(self._asked)

    def _asked(self, *_):
        self._at = self._clock()

    def now(self) -> bool:
        # The pilot may have called it off («Іде політ»): a question of long ago explains nothing.
        return self._at is not None and self._clock() - self._at < SESSION_END_S


def reason(restart, updater, root, session_end=None, check=False) -> str:
    """Why app.exec() returned. ``restart``: watch_restart's list (arguments, who asked)."""
    try:
        if restart:
            return f"restart-{restart[1]}"
        if check:
            return "check"
        if updater.state == "installing":
            return "update"
        if session_end is not None and session_end.now():
            return "windows-ending"
        if root.property("closingDown"):  # Main.qml onClosing, QuitConfirm
            return "window-closed"
    except Exception:  # noqa: BLE001 - the exit goes on
        pass
    return "unknown"


def restarted_from(env=os.environ) -> int:
    """The pid of the station that started this one in its place, 0 = an ordinary start. Taken out of the environment:
    what this station starts later must not inherit it."""
    value = env.pop(RESTARTED_FROM, "")
    return int(value) if value.isascii() and value.isdigit() else 0


def tell(text) -> None:
    """A plain window of Windows' own: the station's windows are gone already."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        topmost_to_the_front_warning = 0x40000 | 0x10000 | 0x30
        ctypes.windll.user32.MessageBoxW(None, text, "FPV Uhyliant", topmost_to_the_front_warning)
    except Exception:  # noqa: BLE001 - no desktop
        pass


def start_again(args, harness, start=None, sleep=time.sleep, say=tell) -> bool:
    """The new process in place of this one, called when this one let the data go. Refused = once more, then the person is
    told: until 2.1.54 the answer was not looked at, and the station was simply gone."""
    if start is None:
        from PySide6.QtCore import QProcess

        start = QProcess.startDetached
    os.environ[RESTARTED_FROM] = str(os.getpid())
    for attempt in (1, 2):
        try:
            started, pid = start(sys.executable, args)
        except Exception:  # noqa: BLE001 - as a refusal
            started, pid = False, 0
        answer = {"started": bool(started), "childPid": int(pid) if started else 0, "attempt": attempt}
        last_words(harness, "restart-child", "ok" if started else "error", answer)
        if started:
            return True
        if attempt == 1:
            sleep(AGAIN_S)
    say(NOT_STARTED)
    return False
