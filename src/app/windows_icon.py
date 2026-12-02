"""The program's icon on the Windows taskbar, handed to Windows directly (Windows only).

The station's windows have no Windows frame, and Qt's own window icon did not reach the taskbar
(2.0.32: a plain window icon there). So every station window gets the icon straight from the .ico
file: WM_SETICON (big and small) and the window class icon. The result goes to the startup log.
"""

from __future__ import annotations

import sys

# The station's name for Windows: the window and every shortcut carry the same one, so the taskbar
# groups them and takes the icon from the shortcut.
APP_ID = 'Uhilyant.FPVUhyliant.Station'

WM_SETICON = 0x0080
ICON_SMALL, ICON_BIG = 0, 1
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
GCLP_HICON, GCLP_HICONSM = -14, -34
SM_CXICON, SM_CXSMICON = 11, 49
# The taskbar draws the big icon; at high display scaling it needs more than 32 px to stay sharp.
BIG_MIN = 48


def _user32():
    import ctypes
    from ctypes import wintypes

    u = ctypes.WinDLL('user32', use_last_error=True)
    u.LoadImageW.restype = wintypes.HANDLE
    u.LoadImageW.argtypes = (
        wintypes.HINSTANCE,
        wintypes.LPCWSTR,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    )
    u.SendMessageW.restype = ctypes.c_ssize_t
    u.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
    u.GetSystemMetrics.restype = ctypes.c_int
    u.GetSystemMetrics.argtypes = (ctypes.c_int,)
    setter = getattr(u, 'SetClassLongPtrW', None) or u.SetClassLongW
    setter.restype = ctypes.c_size_t
    setter.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
    u.set_class_icon = setter
    return u


class WindowIcons:
    """Loads the icon once and gives it to each station window that has not had it yet."""

    def __init__(self, ico, platform=None, user32=None):
        self.ico = str(ico)
        self.platform = platform or sys.platform
        self._user32 = user32
        self._icons = None
        self.done = set()

    def _load(self):
        if self._icons is None:
            u = self._user32 = self._user32 or _user32()
            big = max(u.GetSystemMetrics(SM_CXICON), BIG_MIN)
            small = u.GetSystemMetrics(SM_CXSMICON) or 16
            self._icons = (
                u.LoadImageW(None, self.ico, IMAGE_ICON, big, big, LR_LOADFROMFILE),
                u.LoadImageW(None, self.ico, IMAGE_ICON, small, small, LR_LOADFROMFILE),
            )
        return self._icons

    def apply(self, hwnd) -> str:
        """Gives the icon to one window; returns what happened, for the log."""
        if self.platform != 'win32':
            return 'not windows'
        hwnd = int(hwnd or 0)
        if not hwnd:
            return 'no window handle'
        if hwnd in self.done:
            return 'already'
        try:
            big, small = self._load()
            if not big or not small:
                return f'icon not loaded from {self.ico}'
            u = self._user32
            u.SendMessageW(hwnd, WM_SETICON, ICON_BIG, big)
            u.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, small)
            u.set_class_icon(hwnd, GCLP_HICON, big)
            u.set_class_icon(hwnd, GCLP_HICONSM, small)
        except (AttributeError, OSError, ValueError) as error:
            return f'failed: {error}'
        self.done.add(hwnd)
        return 'ok'
