import QtQuick
import QtQuick.Controls

// A window at the right edge of the flight screen, under the flight bar; the video stays usable.
Popup {
    property color fill: theme.glassDense
    modal: false
    x: w.width - width - 12
    y: (flightBar.visible ? flightBar.height : 0) + 8
    width: Math.min(theme.sideSheet, w.width - 40)
    height: Math.min(900, w.height - (flightBar.visible ? flightBar.height : 0) - 20)
    background: Rectangle {
        color: fill
        border.color: theme.lineStrong
        radius: 14
    }
}
