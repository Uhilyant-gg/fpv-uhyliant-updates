import QtQuick
import QtQuick.Layouts

// Facts as a two-column table (approved 2026-12-17, «варіант 1», for ALL windows): the label column at the left in the
// secondary colour, ONE width per table (the longest label, at most 62 %), the values all start on the same vertical line
// (left-aligned) with equal-width digits. An explanation inside a value («12 м · з антени») is the part after « · »: it
// follows the main value in the secondary colour and wraps inside the value column, the main part is never cut.
// rows: [{k, v, tip, obj, level, action}] (level colours the value amber/red; action: the value is a link, clicked()); `boxed` puts them on the grey background.
Rectangle {
    id: kv
    property var rows: []
    property bool boxed: false
    property int rowObjects: 0
    property string rowName: ""       // objectName of every row (tests count them)
    // The label column width: the longest label of this table, at most 62 % of the table.
    readonly property real labelWidth: Math.min(measured, Math.max(0, kv.width * 0.62))
    property real measured: 0
    readonly property string separator: " · "
    signal clicked(var row)
    Theme { id: theme }
    function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;") }
    // «main · explanation» → the explanation in the secondary colour (rich text), the main part first.
    function rich(text, mainColor) {
        var i = text.indexOf(separator)
        if (i < 0) return esc(text)
        return esc(text.substring(0, i)) + "<font color=\"" + Qt.alpha(theme.winText2, 0.72) + "\">" + esc(text.substring(i)) + "</font>"
    }
    function remeasure() {
        var w = 0
        for (var i = 0; i < measurer.count; ++i) {
            var it = measurer.itemAt(i)
            if (it && it.implicitWidth > w) w = it.implicitWidth
        }
        measured = Math.ceil(w)
    }
    Layout.fillWidth: true
    implicitHeight: grid.implicitHeight + (boxed ? 16 : 0)
    radius: boxed ? 10 : 0
    color: boxed ? theme.winTile : "transparent"
    // Invisible copies of the labels: their widest one sets the column.
    Item {
        visible: false
        Repeater {
            id: measurer
            model: kv.rows
            PlainText {
                required property var modelData
                text: modelData.k || ""
                font.family: theme.font; font.pixelSize: 13
                onImplicitWidthChanged: kv.remeasure()
            }
            onCountChanged: kv.remeasure()
        }
    }
    ColumnLayout {
        id: grid
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.leftMargin: kv.boxed ? 10 : 0; anchors.rightMargin: kv.boxed ? 10 : 0; anchors.topMargin: kv.boxed ? 8 : 0
        spacing: 5
        Repeater {
            model: kv.rows
            // The row is a plain Item (not a layout) so that HoverHint may anchor to it.
            Item {
                required property var modelData
                objectName: modelData.obj || kv.rowName
                readonly property string label: modelData.k || ""
                readonly property string text: modelData.v === undefined || modelData.v === null || modelData.v === "" ? "—" : String(modelData.v)
                readonly property color valueColor: modelData.action === true ? theme.winAccentText : modelData.level === "warn" || modelData.level === "bad" ? theme.winTextOf(modelData.level) : (label !== "" ? theme.winText : theme.winText2)
                Layout.fillWidth: true
                implicitHeight: line.implicitHeight
                RowLayout {
                    id: line
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    spacing: 12
                    PlainText {
                        visible: parent.parent.label !== ""
                        text: parent.parent.label
                        color: theme.winText2
                        font.family: theme.font; font.pixelSize: 13
                        wrapMode: Text.Wrap
                        Layout.preferredWidth: kv.labelWidth
                        Layout.maximumWidth: kv.labelWidth
                        Layout.alignment: Qt.AlignTop
                    }
                    Text {
                        text: kv.rich(parent.parent.text)
                        textFormat: Text.StyledText
                        color: parent.parent.valueColor
                        font.family: theme.font; font.pixelSize: 13
                        font.features: { "tnum": 1 }
                        horizontalAlignment: Text.AlignLeft
                        wrapMode: Text.Wrap
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignTop
                        HoverHandler { enabled: modelData.action === true; cursorShape: Qt.PointingHandCursor }
                        TapHandler { enabled: modelData.action === true; onTapped: kv.clicked(modelData) }
                    }
                }
                HoverHint { text: modelData.tip || ""; delay: 600 }
            }
        }
    }
}
