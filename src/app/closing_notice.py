"""«Станція закривається…»: a small window while the station's closing takes longer than a moment (audit 2.1.48, L17).

The closing runs on the screen's thread after the station's own windows are gone, and some steps wait: the recording is
finished, the router gives its ports back, the camera's agent is parked. Each wait is bounded, but together they could
last many seconds with nothing on the screen, and the pilot started the station again or switched the PC off.

The window is Windows' own (no Qt: the screen's thread stands in those waits and could not draw it) and lives in its
own thread. It appears only after AFTER_S, so an ordinary closing shows nothing. Nothing here ever stops the closing."""

from __future__ import annotations

import sys
import threading

AFTER_S = 1.0
TITLE = "FPV Uhyliant закривається…"
# The step (main.make_shutdown) → what the pilot reads. Only the steps that can wait.
LINES = {
    "recording": "Завершується запис відео. Не вимикайте комп’ютер.",
    "thermal recording": "Завершується запис відео. Не вимикайте комп’ютер.",
    "camera agent": "Прощаємося з камерою.",
    "ports given back": "Закриваються порти на роутері.",
    "radio card": "Завершується запис скрипта на пульт. Не відключайте кабель.",
    "updater": "Зупиняється перевірка оновлень.",
}
OTHER = "Зберігаються налаштування."


def line(step: str) -> str:
    return f"{TITLE}\n{LINES.get(step, OTHER)}"


class ClosingNotice:
    def __init__(self, after_s: float = AFTER_S, window=None):
        self._after = after_s
        self._make = window or (Win32Window if sys.platform == "win32" else None)
        self._text = line("")
        self._stop = threading.Event()
        self._thread = None

    def start(self) -> None:
        if self._make is None or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="closing-notice", daemon=True)
        self._thread.start()

    def say(self, step: str) -> None:
        self._text = line(step)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(1)

    def _run(self) -> None:
        if self._stop.wait(self._after):
            return
        try:
            window = self._make()
            shown = self._text
            window.show(shown)
            try:
                while not self._stop.wait(0.05):
                    window.pump()
                    if self._text != shown:
                        shown = self._text
                        window.text(shown)
            finally:
                window.close()
        except Exception:  # noqa: BLE001 - only a notice: the closing goes on without it
            pass


class Win32Window:
    """A small text window in the middle of the main display. Made, pumped and closed in one thread."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self._user = user = ctypes.WinDLL("user32", use_last_error=True)
        self._gdi = gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        self._msg = wintypes.MSG
        self._byref = ctypes.byref
        user.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]  # fmt: skip
        user.CreateWindowExW.restype = wintypes.HWND
        user.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user.DestroyWindow.argtypes = [wintypes.HWND]
        user.PeekMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        user.TranslateMessage.argtypes = user.DispatchMessageW.argtypes = [ctypes.c_void_p]
        gdi.CreateFontW.restype = wintypes.HFONT
        gdi.CreateFontW.argtypes = [ctypes.c_int] * 5 + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
        gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        self._window = self._font = None

    def show(self, text):
        user = self._user
        screen_w, screen_h = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
        scale = max(1.0, screen_h / 1080)
        width, height = int(480 * scale), int(112 * scale)  # an empty line, two of text, the same below
        popup, visible, border, centred = 0x80000000, 0x10000000, 0x00800000, 0x1
        topmost, tool, no_activate = 0x8, 0x80, 0x08000000
        self._window = user.CreateWindowExW(
            topmost | tool | no_activate, "Static", "\n" + text, popup | visible | border | centred,
            (screen_w - width) // 2, (screen_h - height) // 2, width, height, None, None, None, None,
        )  # fmt: skip
        if not self._window:
            raise OSError("no window")
        self._font = self._gdi.CreateFontW(int(-20 * scale), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        if self._font:
            user.SendMessageW(self._window, 0x0030, self._font, 1)  # WM_SETFONT
        self.pump()

    def text(self, text):
        self._user.SetWindowTextW(self._window, "\n" + text)

    def pump(self):
        message = self._msg()
        while self._user.PeekMessageW(self._byref(message), None, 0, 0, 1):
            self._user.TranslateMessage(self._byref(message))
            self._user.DispatchMessageW(self._byref(message))

    def close(self):
        if self._window:
            self._user.DestroyWindow(self._window)
        if self._font:
            self._gdi.DeleteObject(self._font)
