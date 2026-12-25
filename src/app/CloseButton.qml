import QtQuick
import QtQuick.Layouts

// The one × of every window (owner 2026-12-25): the same size and the same distance from the window's right edge,
// whatever space the window leaves around its content (`pad`).
Item {
    id: button
    property int pad: 16
    readonly property int edge: 10
    signal clicked()
    Theme { id: theme }
    implicitWidth: 32; implicitHeight: 32
    Layout.alignment: Qt.AlignTop
    Layout.rightMargin: edge - pad
    Accessible.role: Accessible.Button
    Accessible.name: "Закрити"
    Accessible.onPressAction: button.clicked()
    Rectangle { anchors.fill: parent; radius: 6; color: hover.hovered ? theme.winTile : "transparent" }
    Icon { anchors.centerIn: parent; name: "x"; size: 22; color: hover.hovered ? theme.winText : theme.winText2 }
    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: button.clicked() }
}
