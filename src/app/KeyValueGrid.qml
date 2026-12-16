import QtQuick
import QtQuick.Layouts

// Facts as «name ……… value» pairs, small (approved design 2026-12-15): the name grey at the left, the value at the right.
// rows: [{k, v, tip, obj, level, action}] (level colours the value amber/red; action: the value is a link, clicked()); `boxed` puts them on the grey background.
Rectangle {
    id: kv
    property var rows: []
    property bool boxed: false
    property int rowObjects: 0
    property string rowName: ""       // objectName of every row (tests count them)
    signal clicked(var row)
    Theme { id: theme }
    Layout.fillWidth: true
    implicitHeight: grid.implicitHeight + (boxed ? 16 : 0)
    radius: boxed ? 10 : 0
    color: boxed ? theme.winTile : "transparent"
    ColumnLayout {
        id: grid
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.leftMargin: kv.boxed ? 10 : 0; anchors.rightMargin: kv.boxed ? 10 : 0; anchors.topMargin: kv.boxed ? 8 : 0
        spacing: 3
        Repeater {
            model: kv.rows
            RowLayout {
                required property var modelData
                objectName: modelData.obj || kv.rowName
                readonly property string label: modelData.k || ""
                readonly property string text: modelData.v === undefined || modelData.v === null || modelData.v === "" ? "—" : String(modelData.v)
                Layout.fillWidth: true
                spacing: 10
                Text {
                    visible: parent.label !== ""
                    text: parent.label
                    color: theme.winText2
                    font.family: theme.font; font.pixelSize: 11
                    wrapMode: Text.Wrap
                    Layout.maximumWidth: kv.width * 0.5
                    Layout.alignment: Qt.AlignTop
                }
                Text {
                    text: parent.text
                    color: modelData.action === true ? theme.winAccentText : modelData.level === "warn" || modelData.level === "bad" ? theme.winTextOf(modelData.level) : (parent.label !== "" ? theme.winText : theme.winText2)
                    font.family: theme.font; font.pixelSize: 11
                    horizontalAlignment: parent.label !== "" ? Text.AlignRight : Text.AlignLeft
                    wrapMode: Text.Wrap
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignTop
                    HoverHandler { enabled: modelData.action === true; cursorShape: Qt.PointingHandCursor }
                    TapHandler { enabled: modelData.action === true; onTapped: kv.clicked(modelData) }
                }
                HoverHint { text: modelData.tip || ""; delay: 600 }
            }
        }
    }
}
