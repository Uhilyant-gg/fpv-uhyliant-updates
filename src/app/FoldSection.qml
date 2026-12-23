import QtQuick
import QtQuick.Layouts

// A folded part of a window (approved design 2026-12-15): «› Для діагностики»; a click unfolds what is inside.
// `heading`: the bold section title of the unfolded window («⌄ Шлях сигналу»), otherwise the small grey link.
// `foldable: false` keeps the content always shown (a plain section title).
Rectangle {
    id: fold
    property string title: ""
    property bool open: false
    property bool heading: false
    property bool foldable: true
    property bool showTitle: true
    property string headerName: ""
    // A card around the section (owner 2026-12-16: nothing lies loose in a window).
    property bool framed: false
    property int bodySpacing: 8      // 0 for a list of ListRows (their own lines part them)
    readonly property string text: (open || !foldable ? "▾ " : "▸ ") + title
    default property alias content: body.data
    Theme { id: theme }
    Layout.fillWidth: true
    implicitHeight: column.implicitHeight + (framed ? 16 : 0)
    radius: 10
    color: "transparent"
    border.width: framed ? 1 : 0
    border.color: theme.winBorder
    ColumnLayout {
    id: column
    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
    anchors.leftMargin: fold.framed ? 10 : 0; anchors.rightMargin: fold.framed ? 10 : 0; anchors.topMargin: fold.framed ? 8 : 0
    spacing: 8
    Item {
        objectName: fold.headerName
        readonly property string text: fold.text
        visible: fold.showTitle
        Layout.fillWidth: true
        implicitHeight: headRow.implicitHeight + (fold.heading ? 2 : 0)
        Row {
            id: headRow
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            spacing: fold.heading ? 6 : 4
            Icon {
                anchors.verticalCenter: parent.verticalCenter
                name: fold.open || !fold.foldable ? "chevron-down" : "chevron-right"
                size: 12
                color: fold.heading ? theme.winText : theme.winText2
            }
            PlainText {
                text: fold.title
                color: fold.heading ? theme.winText : theme.winText2
                font.family: theme.font; font.pixelSize: 14; font.weight: fold.heading ? Font.DemiBold : Font.Normal
            }
        }
        HoverHandler { cursorShape: fold.foldable ? Qt.PointingHandCursor : Qt.ArrowCursor }
        TapHandler { enabled: fold.foldable; onTapped: fold.open = !fold.open }
    }
    ColumnLayout {
        id: body
        visible: (fold.open || !fold.foldable) && children.length > 0
        Layout.fillWidth: true
        spacing: fold.bodySpacing
    }
    }
}
