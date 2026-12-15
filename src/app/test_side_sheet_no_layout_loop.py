"""Station 2.1.26 hung on the owner's PC (2026-12-15 21:06, flight screen, side windows open): the GUI thread spun in
Qt's layout for minutes. The side sheets are as tall as their content (fitHeight, #643); a content 1 px taller than the
sheet showed the scroll bar, the bar took its width from the content (availableWidth / a gutter only while it shows),
a text wrapped onto one more line, the sheet grew, the bar went, the text unwrapped, the sheet shrank — for ever.
A scrolled column's width must never follow the scroll bar."""

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
PANELS = (
    "ConnectionPanel.qml",
    "StarlinkPanel.qml",
    "HardwarePanel.qml",
    "ControllerPanel.qml",
    "CameraSettingsDialog.qml",
)


def test_no_scrolled_width_follows_the_scroll_bar():
    for name in PANELS:
        for line in (HERE / name).read_text(encoding="utf-8").splitlines():
            code = line.split("//", 1)[0]
            assert "availableWidth" not in code, f"{name}: availableWidth shrinks while the bar shows: {line.strip()}"
            if re.search(r"\bwidth\s*:", code) and "contentHeight" in code:
                raise AssertionError(f"{name}: a width that depends on the content's height: {line.strip()}")


def test_a_side_sheet_height_follows_its_content_only_through_the_event_loop():
    """Even if some content still feeds its own height, the sheet takes a new height on a timer (not in the same layout
    pass) and never shrinks by one line and back: a loop costs one step, the screen keeps answering."""
    text = (HERE / "SideSheet.qml").read_text(encoding="utf-8")
    height = [line for line in text.splitlines() if line.strip().startswith("height:")]
    assert len(height) == 1 and "heldHeight" in height[0] and "Math.max(160, fitHeight)" not in height[0], height
    assert "fitTimer.restart()" in text and "sheet.heldHeight - 28" in text
