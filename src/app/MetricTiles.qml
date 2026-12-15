import QtQuick
import QtQuick.Layouts

// The key numbers of a window (approved design 2026-12-15): a grid of 3 (or 4) small grey tiles, each a label, the
// value and its unit, e.g. «Затримка / 42 мс». items: [{obj, valueObj, label, value, unit, trend, alert, level, hint}]
// - trend: "↑" / "↓" next to the unit; alert: true paints the unit and the arrow red (the mockup's «79 ↑ °C»);
// - level: bad paints the value red (the mockup keeps every other value white).
// «—» for a value the station does not know.
GridLayout {
    id: grid
    property var items: []
    property int cols: 3
    Theme { id: theme }
    columns: cols
    columnSpacing: 5
    rowSpacing: 5
    Layout.fillWidth: true
    Repeater {
        model: grid.items
        Rectangle {
            id: tile
            required property var modelData
            objectName: modelData.obj || ""
            readonly property string valueText: String(modelData.value === undefined || modelData.value === null || modelData.value === "" ? "—" : modelData.value)
            readonly property string label: modelData.label || ""
            readonly property string level: modelData.level || ""
            // Equal columns (the mockup's minmax(0, 1fr)): every tile exactly a share of the width, whatever its text.
            Layout.preferredWidth: Math.max(0, (grid.width - (grid.cols - 1) * grid.columnSpacing) / grid.cols)
            Layout.minimumWidth: 0
            implicitHeight: tileCol.implicitHeight + 10
            radius: 8
            color: theme.winTile
            Column {
                id: tileCol
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                anchors.leftMargin: 7; anchors.rightMargin: 7; anchors.topMargin: 5
                spacing: 1
                Text {
                    objectName: "tileTitle"
                    width: parent.width
                    text: tile.label
                    color: theme.winText2
                    font.family: theme.font; font.pixelSize: 11
                    elide: Text.ElideRight
                }
                Row {
                    width: parent.width
                    spacing: 3
                    Text {
                        id: valueLabel
                        objectName: tile.modelData.valueObj || "tileValue"
                        text: tile.valueText
                        color: tile.level === "bad" || tile.level === "problem" ? theme.winBadText : theme.winText
                        font.family: theme.font; font.pixelSize: 14; font.weight: Font.DemiBold
                        elide: Text.ElideRight
                        width: Math.min(implicitWidth, parent.width - (unitLabel.visible ? unitLabel.implicitWidth + 3 : 0))
                    }
                    Text {
                        id: unitLabel
                        visible: text !== ""
                        anchors.baseline: valueLabel.baseline
                        text: (tile.modelData.trend ? tile.modelData.trend + (tile.modelData.unit ? " " : "") : "") + (tile.modelData.unit || "")
                        color: tile.modelData.alert ? theme.winBadText : theme.winText2
                        font.family: theme.font; font.pixelSize: 11
                        elide: Text.ElideRight
                        width: Math.min(implicitWidth, Math.max(0, parent.width - valueLabel.implicitWidth - 3))
                    }
                }
            }
            HoverHint { text: tile.modelData.hint || "" }
        }
    }
}
