import QtQuick
import QtQuick.Layouts

// A folded part of a window (approved design 2026-12-15): «› Для діагностики»; a click unfolds what is inside.
// `heading`: the bold section title of the unfolded window («⌄ Шлях сигналу»), otherwise the small grey link.
// `foldable: false` keeps the content always shown (a plain section title).
ColumnLayout {
    id: fold
    property string title: ""
    property bool open: false
    property bool heading: false
    property bool foldable: true
    property bool showTitle: true
    property string headerName: ""
    property int bodySpacing: 8      // 0 for a list of ListRows (their own lines part them)
    readonly property string text: (open || !foldable ? "▾ " : "▸ ") + title
    default property alias content: body.data
    Theme { id: theme }
    spacing: 8
    Layout.fillWidth: true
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
            Text {
                text: fold.title
                color: fold.heading ? theme.winText : theme.winText2
                font.family: theme.font; font.pixelSize: 12; font.weight: fold.heading ? Font.DemiBold : Font.Normal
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
