import QtQuick
import QtQuick.Layouts

// A row of pill chips, one of them chosen (approved design 2026-12-15): «● Авто · ● WireGuard · ● LAN · …». Each chip
// has a status dot; the chosen one is blue. A chip that cannot be chosen now is dimmed and says why on hover.
// items: [{key, label, level, available, reason, obj, hint}]; `current` is the chosen key; chosen(key) on a click.
Flow {
    id: chips
    property var items: []
    property string current: ""
    signal chosen(string key)
    Theme { id: theme }
    spacing: 4
    Layout.fillWidth: true
    Repeater {
        model: chips.items
        Rectangle {
            id: chip
            required property var modelData
            objectName: modelData.obj || ("chip_" + modelData.key)
            readonly property string key: modelData.key
            readonly property bool active: chips.current === modelData.key
            readonly property bool available: modelData.available !== false
            readonly property string reason: modelData.reason || ""
            height: chipRow.implicitHeight + 8
            width: chipRow.implicitWidth + 16
            radius: height / 2
            opacity: available || active ? 1 : 0.55
            color: active ? theme.winAccentBg : (chipHover.hovered && available ? theme.winTile : "transparent")
            border.width: 1
            border.color: active ? theme.winAccentBorder : theme.winBorderStrong
            Row {
                id: chipRow
                anchors.centerIn: parent
                spacing: 5
                Rectangle {
                    width: 8; height: 8; radius: 4
                    anchors.verticalCenter: parent.verticalCenter
                    color: theme.winFill(chip.modelData.level || "off")
                }
                Text {
                    text: chip.modelData.label
                    color: chip.active ? theme.winAccentText : theme.winText2
                    font.family: theme.font; font.pixelSize: 11
                }
            }
            HoverHandler { id: chipHover; cursorShape: chip.available ? Qt.PointingHandCursor : Qt.ArrowCursor }
            TapHandler { enabled: chip.available && !chip.active; onTapped: chips.chosen(chip.key) }
            HoverHint { text: !chip.available && chip.reason !== "" ? chip.reason : (chip.modelData.hint || ""); delay: 400 }
        }
    }
}
