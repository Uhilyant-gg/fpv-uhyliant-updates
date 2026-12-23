"""The station's window fits any screen (audit 2.1.48, U9; universality rule 10: «any scale»).

The screens are drawn for at least 1024×640 points (Main.qml's minimum size). Windows' scale makes a display smaller
in points than in pixels: 1366×768 at 125 % is 1093×614, 1920×1080 at 175 % is 1097×617, at 200 % 960×540; the taskbar
takes 40-48 more. The frameless window then stuck out under the taskbar and past the right edge, and its lowest
buttons could not be reached.

Before Qt starts, each display is asked for its free area in pixels and its scale. A display that has fewer points
than the station needs gets a smaller scale of its own, just enough for the whole window to fit (everything on it is a
little smaller; nothing is cut off). The other displays keep the scale Windows gave them. Nothing is asked from the
pilot and nothing is kept: it is worked out at every start, so another monitor or another scale needs no setting.

Qt takes the per-display scale from QT_SCREEN_SCALE_FACTORS (name=factor pairs). It names a display by its monitor's
own name when Windows knows one («DELL P2417H») and by the device name otherwise («\\\\.\\DISPLAY1»): both are given.
An environment that already sets a Qt scale (a developer's, a test's) is left alone.
"""

from __future__ import annotations

import math
import os
import sys

DESIGN = (1024, 640)  # Main.qml: the smallest size the screens are laid out for, in points
ENV = "QT_SCREEN_SCALE_FACTORS"
OWN_ENV = ("QT_SCALE_FACTOR", ENV, "QT_ENABLE_HIGHDPI_SCALING", "QT_AUTO_SCREEN_SCALE_FACTOR")


def factor_for(width_px: int, height_px: int, scale: float, design=DESIGN) -> float | None:
    """The scale a display needs for the station to fit its free area (pixels), or None when Windows' own scale
    already leaves room. Never larger than Windows' scale and never under 1; two decimals, rounded down so that the
    window always fits."""
    if width_px <= 0 or height_px <= 0 or scale <= 0:
        return None
    if width_px / scale >= design[0] and height_px / scale >= design[1]:
        return None
    fits = min(width_px / design[0], height_px / design[1], scale)
    # Qt never takes a display's own factor under 1 (it does not draw right below it): a display with fewer real
    # pixels than the station needs (1024×600, say) gets 1, and Main.qml lets the window shrink to that display.
    factor = max(1.0, math.floor(fits * 100) / 100)
    return factor if factor < scale else None


def scale_factors(monitors, design=DESIGN) -> dict[str, float]:
    """{display name: factor} for the displays that are too small in points ({} = nothing to change). ``monitors``:
    [{"names": [...], "width", "height" (free area, pixels), "scale"}]. Two displays of one name take the smaller."""
    out: dict[str, float] = {}
    for monitor in monitors or ():
        factor = factor_for(monitor.get("width", 0), monitor.get("height", 0), monitor.get("scale", 0), design)
        if factor is None:
            continue
        for name in monitor.get("names") or ():
            if name and ";" not in name and "=" not in name:
                out[name] = min(factor, out.get(name, factor))
    return out


def apply(environ=None, monitors=None, design=DESIGN) -> str:
    """Sets QT_SCREEN_SCALE_FACTORS for the too-small displays; returns what it set ("" = nothing). Call before
    QGuiApplication is made. Never raises: a display that cannot be asked keeps Windows' scale."""
    environ = os.environ if environ is None else environ
    if any(environ.get(name) for name in OWN_ENV):
        return ""
    try:
        found = windows_monitors() if monitors is None else monitors
        factors = scale_factors(found, design)
    except Exception:  # noqa: BLE001 - the window then opens as before
        return ""
    if not factors:
        return ""
    value = ";".join(f"{name}={factor:g}" for name, factor in factors.items())
    environ[ENV] = value
    return value


def windows_monitors() -> list[dict]:
    """Every display of this PC: its names (the device, and the monitor's own when Windows knows it), free area in
    real pixels and Windows' scale. [] elsewhere than Windows or when it cannot be asked."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    try:
        shcore = ctypes.windll.shcore
        set_context = user32.SetThreadDpiAwarenessContext
    except (AttributeError, OSError):
        return []  # before Windows 10 1607: no per-display scale to ask for
    set_context.restype = ctypes.c_void_p
    set_context.argtypes = [ctypes.c_void_p]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    handles: list = []
    callback = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )(lambda monitor, _dc, _rect, _data: handles.append(monitor) or True)
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p, wintypes.LPARAM]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
    shcore.GetDpiForMonitor.argtypes = [
        wintypes.HMONITOR,
        ctypes.c_int,
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(wintypes.UINT),
    ]
    # Real pixels only for these calls, in this thread: the process's own setting is Qt's to make.
    before = set_context(ctypes.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    if not before:
        return []
    try:
        user32.EnumDisplayMonitors(None, None, callback, 0)
        friendly = _monitor_names()
        out = []
        for handle in handles:
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(info)
            if not user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                continue
            dpi_x, dpi_y = wintypes.UINT(0), wintypes.UINT(0)
            if shcore.GetDpiForMonitor(handle, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) != 0 or not dpi_x.value:
                continue
            device = str(info.szDevice)
            out.append(
                {
                    "names": [n for n in (device, friendly.get(device, "")) if n],
                    "width": info.rcWork.right - info.rcWork.left,
                    "height": info.rcWork.bottom - info.rcWork.top,
                    "scale": dpi_x.value / 96.0,
                }
            )
        return out
    finally:
        set_context(ctypes.c_void_p(before))


def _monitor_names() -> dict[str, str]:
    """{device name («\\\\.\\DISPLAY1»): the monitor's own name («DELL P2417H»)} as Windows' display configuration
    tells it (what Qt names a screen by); {} when it cannot be read."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    paths, modes = wintypes.UINT(0), wintypes.UINT(0)
    active = 2  # QDC_ONLY_ACTIVE_PATHS
    if user32.GetDisplayConfigBufferSizes(active, ctypes.byref(paths), ctypes.byref(modes)) != 0 or not paths.value:
        return {}
    path_size, mode_size = 72, 64  # DISPLAYCONFIG_PATH_INFO, DISPLAYCONFIG_MODE_INFO
    path_buf = ctypes.create_string_buffer(path_size * paths.value)
    mode_buf = ctypes.create_string_buffer(mode_size * max(1, modes.value))
    if user32.QueryDisplayConfig(active, ctypes.byref(paths), path_buf, ctypes.byref(modes), mode_buf, None) != 0:
        return {}

    class HEADER(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.UINT),
            ("size", wintypes.UINT),
            ("adapterLow", wintypes.DWORD),
            ("adapterHigh", wintypes.LONG),
            ("id", wintypes.UINT),
        ]

    class SOURCE(ctypes.Structure):
        _fields_ = [("header", HEADER), ("viewGdiDeviceName", wintypes.WCHAR * 32)]

    class TARGET(ctypes.Structure):
        _fields_ = [
            ("header", HEADER),
            ("flags", wintypes.UINT),
            ("outputTechnology", wintypes.UINT),
            ("edidManufactureId", wintypes.USHORT),
            ("edidProductCodeId", wintypes.USHORT),
            ("connectorInstance", wintypes.UINT),
            ("monitorFriendlyDeviceName", wintypes.WCHAR * 64),
            ("monitorDevicePath", wintypes.WCHAR * 128),
        ]

    def ask(kind, struct, raw, offset):
        item = struct()
        item.header.type, item.header.size = kind, ctypes.sizeof(struct)
        ctypes.memmove(ctypes.byref(item, 8), raw[offset : offset + 12], 12)  # the adapter's LUID and the id
        return item if user32.DisplayConfigGetDeviceInfo(ctypes.byref(item)) == 0 else None

    names: dict[str, str] = {}
    for index in range(paths.value):
        raw = path_buf.raw[index * path_size : (index + 1) * path_size]
        source = ask(1, SOURCE, raw, 0)  # DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME; sourceInfo starts the path
        target = ask(2, TARGET, raw, 20)  # …_GET_TARGET_NAME; targetInfo follows the 20 bytes of sourceInfo
        if source is not None and target is not None and target.monitorFriendlyDeviceName:
            names[str(source.viewGdiDeviceName)] = str(target.monitorFriendlyDeviceName)
    return names
