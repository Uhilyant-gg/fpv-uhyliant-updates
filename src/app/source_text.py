"""Layout-insensitive source text for policy tests that assert code fragments.

Several safety-policy tests assert that a specific code fragment exists in a
module (for example a fixed ``sysupgrade`` argv). Those checks must survive
automatic formatting, so containment ignores whitespace, statement separators
and trailing commas while still requiring the exact tokens in order.
"""

from __future__ import annotations

import re
from pathlib import Path

_TRAILING_COMMA = re.compile(r",(?=[)\]}])")


def compact(text: str) -> str:
    return _TRAILING_COMMA.sub("", re.sub(r"[\s;]+", "", text))


class SourceText(str):
    """``str`` whose ``in`` checks compare compacted code."""

    def __new__(cls, text: str):
        obj = super().__new__(cls, text)
        obj._compact = compact(text)
        return obj

    def __contains__(self, fragment: object) -> bool:
        if not isinstance(fragment, str):
            return False
        return compact(fragment) in self._compact

    # Positions (including start/end arguments) are offsets in the compacted text:
    # only compare them with each other, never slice the original string with them.
    def count(self, fragment, *args):  # type: ignore[override]
        return self._compact.count(compact(fragment), *args)

    def find(self, fragment, *args):  # type: ignore[override]
        return self._compact.find(compact(fragment), *args)

    def index(self, fragment, *args):  # type: ignore[override]
        return self._compact.index(compact(fragment), *args)


def read_source(path: str | Path) -> SourceText:
    return SourceText(Path(path).read_text(encoding="utf-8"))


# The station's start: main.py and the parts it builds the runtimes in (startup_objects → startup_cameras →
# startup_flight → startup_context). Policy tests about the start read them together.
STARTUP_FILES = ('main.py', 'startup_objects.py', 'startup_cameras.py', 'startup_flight.py', 'startup_context.py')


def startup_text(root: Path | None = None) -> str:
    root = root or Path(__file__).resolve().parent
    return '\n'.join((root / name).read_text(encoding='utf-8') for name in STARTUP_FILES)


# The main window: Main.qml and the parts moved out of it into their own files (code audit 2026-12-08, item 8).
# Policy tests about the main window read them together.
MAIN_QML_FILES = (
    'Main.qml',
    'PrimaryVideoWindow.qml',
    'SecondaryVideoWindow.qml',
    'FlightMessages.qml',
    'FlightLogsPopup.qml',
    'QuitConfirm.qml',
    'LostConfirmDialog.qml',
    'AskPopup.qml',
    'FlightSummaryPopup.qml',
    'HardwareSheet.qml',
    'VideoDelayPopup.qml',
    'ConnectionSheet.qml',
    'StreamChartsSheet.qml',
    'DevicesPopup.qml',
    'StationSettingsPopup.qml',
    'FlashPopup.qml',
    'CameraAddPopup.qml',
    'InstructionsPopup.qml',
    'WhatsNewPopup.qml',
    'HotkeysPopup.qml',
    'AccountSettingsPopup.qml',
    'ServerSettingsPopup.qml',
    'OsdSettingsPopup.qml',
    'VideoPresetsPopup.qml',
    'ControllerSidePopup.qml',
    'StarlinkPopup.qml',
    'UpdatePopup.qml',
    'BackupFailurePopup.qml',
    'RestartNotice.qml',
)


def main_qml_text(root: Path | None = None) -> str:
    root = root or Path(__file__).resolve().parent
    return '\n'.join((root / name).read_text(encoding='utf-8') for name in MAIN_QML_FILES)
