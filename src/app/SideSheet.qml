import QtQuick
import QtQuick.Controls

// A window at the right edge of the flight screen, under the flight bar; the video stays usable.
// Two may be open side by side (owner, 2026-12-05: «Обладнання» and «Зв’язок» together): the one opened last
// is at the right edge, the other to its left; closing one moves the other back to the edge. Main keeps the
// order (w.sideSheets) and closes the oldest when a third opens or when two do not fit.
Popup {
    id: sheet
    property color fill: theme.glassDense
    // Opened from the flight bar: stays open while the bar or the video is clicked (closed by «Закрити» or Esc).
    property bool stays: false
    readonly property int slot: { var o = w.sideSheets || []; var i = o.indexOf(sheet); return i < 0 ? 0 : o.length - 1 - i }
    readonly property int shown: Math.max(1, (w.sideSheets || []).length)
    modal: false
    closePolicy: stays ? Popup.CloseOnEscape : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
    width: Math.min(theme.sideSheet, shown > 1 ? Math.floor((w.width - 32) / 2) : w.width - 40)
    x: w.width - 12 - (slot + 1) * width - slot * 8
    y: (flightBar.visible ? flightBar.height : 0) + 8
    height: Math.min(900, w.height - (flightBar.visible ? flightBar.height : 0) - 20)
    onAboutToShow: w.sideSheetOpened(sheet)
    onClosed: w.sideSheetClosed(sheet)
    background: Rectangle {
        color: fill
        border.color: theme.lineStrong
        radius: 14
    }
}
