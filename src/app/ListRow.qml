import QtQuick
import QtQuick.Layouts

// One line of a window's list (approved design 2026-12-15): [dot] [icon] name ……… value [● status] [›/⌄], a thin line
// above it. A click unfolds its details under it on the grey background (put them inside the ListRow) or, with
// `opens`, asks for another window (activated()).
ColumnLayout {
    id: row
    property string icon: ""
    property string leadLevel: ""     // a status dot before the name (the signal path: «● Камера → Starlink»)
    property string name: ""
    property string value: ""
    property var dots: []             // status dots after the value: ["ok"], ["off", "ok", "off"] (a switch's positions)
    property bool wrap: false         // a long name goes onto the next line instead of being cut
    property bool opens: false        // › : opens another window
    property bool expanded: false
    property bool topLine: true
    property string hint: ""
    property string valueName: ""
    // false: a click only says toggled() and the owner decides `expanded` (one open row at a time).
    property bool selfToggle: true
    // The ⌄/› at the right (a compact list shows it only on the unfolded row).
    property bool showChevron: true
    readonly property bool expandable: details.children.length > 0
    default property alias details: details.data
    signal activated()
    signal toggled()
    Theme { id: theme }
    spacing: 0
    Layout.fillWidth: true
    Rectangle { visible: row.topLine; color: theme.winBorder; implicitHeight: 1; Layout.fillWidth: true }
    Item {
        Layout.fillWidth: true
        implicitHeight: Math.max(36, line.implicitHeight + 14)
        RowLayout {
            id: line
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: 1; anchors.rightMargin: 1
            spacing: 7
            Rectangle { visible: row.leadLevel !== ""; width: 10; height: 10; radius: 5; color: theme.winFill(row.leadLevel) }
            Icon { visible: row.icon !== ""; name: row.icon; size: 18; color: theme.winText2 }
            PlainText { text: row.name; color: theme.winText; font.family: theme.font; font.pixelSize: 14; elide: row.wrap ? Text.ElideNone : Text.ElideRight; wrapMode: row.wrap ? Text.Wrap : Text.NoWrap; Layout.fillWidth: true; Layout.minimumWidth: 48 }
            PlainText {
                objectName: row.valueName
                visible: text !== ""
                text: row.value
                color: theme.winText2
                font.family: theme.font; font.pixelSize: 13
                horizontalAlignment: Text.AlignRight
                elide: Text.ElideLeft
                Layout.maximumWidth: Math.max(60, row.width * 0.62)
            }
            Repeater {
                model: row.dots
                Rectangle { required property var modelData; width: 10; height: 10; radius: 5; color: theme.winFill(modelData) }
            }
            Icon {
                visible: (row.opens || row.expandable) && row.showChevron
                name: row.opens ? "chevron-right" : (row.expanded ? "chevron-down" : "chevron-right")
                size: 18
                color: theme.winText2
            }
        }
        HoverHandler { id: rowHover; cursorShape: row.opens || row.expandable ? Qt.PointingHandCursor : Qt.ArrowCursor }
        TapHandler {
            enabled: row.opens || row.expandable
            onTapped: {
                if (row.opens) { row.activated(); return }
                if (row.selfToggle) row.expanded = !row.expanded
                row.toggled()
            }
        }
        HoverHint { text: row.hint; delay: 700 }
    }
    Rectangle {
        visible: row.expanded && row.expandable
        Layout.fillWidth: true
        Layout.topMargin: 3
        Layout.bottomMargin: 5
        implicitHeight: details.implicitHeight + 16
        radius: 10
        color: theme.winTile
        ColumnLayout {
            id: details
            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
            anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.topMargin: 8
            spacing: 6
        }
    }
}
