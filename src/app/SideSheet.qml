import QtQuick
import QtQuick.Controls

// A window at the right edge of the flight screen, under the flight bar; the video stays usable.
// Two may be open side by side (owner, 2026-12-05: «Обладнання» and «Зв’язок» together): the one opened last
// is at the right edge, the other to its left; closing one moves the other back to the edge. Main keeps the
// order (w.sideSheets) and closes the oldest when a third opens or when two do not fit.
Popup {
    id: sheet
    property color fill: theme.glassDense
    readonly property int slot: { var o = w.sideSheets || []; var i = o.indexOf(sheet); return i < 0 ? 0 : o.length - 1 - i }
    readonly property int shown: Math.max(1, (w.sideSheets || []).length)
    modal: false
    // Closed by «Закрити», by Esc or by a click on the flight screen outside it (owner 2.1.14), both through Main.qml's
    // flightCatcher (FlightCatcher.qml): the click closes it and does nothing else. The flight bar and the other side
    // window still take their clicks (two side by side, toggled from the bar). A popup's own Esc would take the key
    // from the flight screen's Esc and do nothing (not focused): never set here.
    closePolicy: Popup.NoAutoClose
    width: Math.min(theme.sideSheet, shown > 1 ? Math.floor((w.width - 32) / 2) : w.width - 40)
    x: w.width - 12 - (slot + 1) * width - slot * 8
    y: (flightBar.visible ? flightBar.height : 0) + 8
    // fitHeight > 0: the sheet is as tall as its content, no empty space at the bottom (owner 2026-12-15); a taller content
    // scrolls inside the panel.
    property real fitHeight: 0
    readonly property real maxHeight: Math.min(900, w.height - (flightBar.visible ? flightBar.height : 0) - 20)
    // The height follows fitHeight through the event loop, never in the same layout pass, and does not shrink by less than
    // a line: the station hung on 2.1.26 (2026-12-15) when a sheet's height, its scroll bar and a wrapped text fed each
    // other in a loop inside one layout pass (the GUI thread spun for minutes). A loop now costs at most one step.
    property real heldHeight: 0
    onFitHeightChanged: fitTimer.restart()
    Timer {
        id: fitTimer
        interval: 60
        onTriggered: {
            var want = sheet.fitHeight;
            if (want > sheet.heldHeight + 0.5 || want < sheet.heldHeight - 28)
                sheet.heldHeight = want;
        }
    }
    height: fitHeight > 0 ? Math.min(maxHeight, Math.max(160, heldHeight)) : maxHeight
    onAboutToShow: {
        heldHeight = fitHeight;
        w.sideSheetOpened(sheet);
    }
    onClosed: w.sideSheetClosed(sheet)
    background: Rectangle {
        color: fill
        border.color: theme.lineStrong
        radius: 14
    }
}
