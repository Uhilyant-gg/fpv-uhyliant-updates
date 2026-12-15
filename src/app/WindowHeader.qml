import QtQuick
import QtQuick.Layouts

// The top line of every window (approved design 2026-12-15, docs/design/windows-concept): icon · title · a short
// grey subtitle at the right (the drone, the remote, the flight time) · ×. Stands still; the content under it scrolls.
RowLayout {
    id: header
    property string icon: ""
    property string title: ""
    property string subtitle: ""
    // The × (objectName for tests and the window's own close); hidden when the window has no close of its own.
    property string closeName: ""
    property bool closable: true
    // The title's own objectName (tests read the text).
    property string titleName: ""
    signal closeRequested()
    Theme { id: theme }
    spacing: 8
    Layout.fillWidth: true
    Icon { name: header.icon; size: 18; color: theme.winText2; visible: header.icon !== ""; Layout.preferredWidth: 18 }
    Text {
        objectName: header.titleName
        text: header.title
        color: theme.winText
        font.family: theme.font; font.pixelSize: 15; font.weight: Font.DemiBold
        elide: Text.ElideRight
        Layout.fillWidth: true
    }
    Text {
        visible: header.subtitle !== ""
        text: header.subtitle
        color: theme.winText2
        font.family: theme.font; font.pixelSize: 11
        elide: Text.ElideLeft
        Layout.maximumWidth: header.width * 0.55
    }
    Item {
        objectName: header.closeName
        visible: header.closable
        implicitWidth: 24; implicitHeight: 24
        Layout.rightMargin: -3
        signal clicked()
        onClicked: header.closeRequested()
        Rectangle { anchors.fill: parent; radius: 6; color: closeHover.hovered ? theme.winTile : "transparent" }
        Icon { anchors.centerIn: parent; name: "x"; size: 18; color: closeHover.hovered ? theme.winText : theme.winText2 }
        HoverHandler { id: closeHover; cursorShape: Qt.PointingHandCursor }
        TapHandler { onTapped: parent.clicked() }
    }
}
