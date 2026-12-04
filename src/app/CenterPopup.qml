import QtQuick
import QtQuick.Controls

// A modal window in the middle of the station: never larger than the main window minus a margin.
Popup {
    property int maxWidth: 760
    property int maxHeight: 640
    property color fill: theme.glass
    property color edge: theme.lineStrong
    modal: true
    anchors.centerIn: Overlay.overlay
    width: Math.min(maxWidth, w.width - 40)
    height: Math.min(maxHeight, w.height - 48)
    background: Rectangle {
        color: fill
        border.color: edge
        radius: 14
    }
}
